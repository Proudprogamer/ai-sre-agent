import psycopg
import pytest

from aisre import api
from aisre.db import init_schema

ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_api"  # DATABASE_URL is ignored on purpose


@pytest.fixture(scope="session")
def dsn():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_api'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_api")
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
    return TEST_URL


@pytest.fixture
def db(dsn):
    c = psycopg.connect(dsn, autocommit=True)
    yield c
    c.close()


@pytest.fixture
def client(dsn):
    return api.create_app(dsn).test_client()


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def raise_one(client, symptom="checkout returns errors", **kw):
    r = client.post("/incidents", json={"symptom": symptom, **kw})
    assert r.status_code == 202, r.get_json()
    return r.get_json()["id"]


def test_missing_symptom_rejected(client, db):
    before = [count(db, t) for t in ("incident", "job", "timeline_entry", "notification")]
    for body in ({}, {"symptom": ""}, {"symptom": "   "}, {"symptom": None}, {"service": "x"}):
        r = client.post("/incidents", json=body)
        assert r.status_code == 400
        assert r.get_json()["field"] == "symptom" and r.get_json()["error"]
    assert [count(db, t) for t in ("incident", "job", "timeline_entry", "notification")] == before


def test_symptom_only_prefills(client, db):
    r = client.post("/incidents", json={"symptom": "  checkout returns errors "})
    assert r.status_code == 202 and r.get_json()["status"] == "accepted"
    row = db.execute(
        "SELECT symptom, organization, environment, detected_at, source, affected_service, state, current_stage "
        "FROM incident WHERE id=%s", (r.get_json()["id"],)).fetchone()
    assert row[0] == "checkout returns errors"
    assert row[1] == api.ORG and row[2] == "production" and row[3] is not None
    assert row[4] == "manual, dashboard" and row[5] == api.SERVICE
    assert row[6] == "Queued" and row[7] == "queue"


def test_detected_at_and_source_override(client, db):
    i = raise_one(client, detected_at="2026-01-02T03:04:05+00:00", source="manual, api", affected_service="web")
    d = client.get(f"/incidents/{i}").get_json()
    assert d["detected_at"].startswith("2026-01-02T03:04:05") and d["source"] == "manual, api"
    assert d["affected_service"] == "web"
    assert client.post("/incidents", json={"symptom": "x", "source": "evil"}).status_code == 400
    assert client.post("/incidents", json={"symptom": "x", "detected_at": "nope"}).status_code == 400


def test_enqueue_timeline_notification(client, db):
    i = raise_one(client)
    assert db.execute("SELECT status FROM job WHERE incident_id=%s", (i,)).fetchall() == [("queued",)]
    tl = db.execute("SELECT stage, actor FROM timeline_entry WHERE incident_id=%s ORDER BY id", (i,)).fetchall()
    assert tl == [("acknowledge", "platform"), ("create record", "platform"), ("queue", "platform")]
    assert db.execute("SELECT kind, read FROM notification WHERE incident_id=%s", (i,)).fetchall() == [("received", False)]


def test_list_and_filter(client, db):
    a = raise_one(client, "first")
    b = raise_one(client, "second")
    db.execute("UPDATE incident SET state='AwaitingPriority' WHERE id=%s", (a,))
    rows = client.get("/incidents").get_json()
    ids = [r["id"] for r in rows]
    assert ids.index(b) < ids.index(a)
    ra = next(r for r in rows if r["id"] == a)
    assert ra["waiting_on"] == "checkpoint 1" and ra["live"] is False and ra["service"] == api.SERVICE
    assert next(r for r in rows if r["id"] == b)["waiting_on"] == "queue"
    only = client.get("/incidents?state=AwaitingPriority").get_json()
    assert all(r["state"] == "AwaitingPriority" for r in only) and a in [r["id"] for r in only]
    assert b not in [r["id"] for r in only]
    db.execute("UPDATE incident SET state='Investigating' WHERE id=%s", (b,))
    assert client.get(f"/incidents/{b}").get_json()["live"] is True


def test_detail_404(client):
    assert client.get("/incidents/999999999").status_code == 404


@pytest.mark.parametrize("path", ["evidence", "deploys", "hypotheses", "attempts", "model-calls", "timeline"])
def test_read_endpoints(client, db, path):
    i = raise_one(client)
    r = client.get(f"/incidents/{i}/{path}")
    assert r.status_code == 200
    assert r.get_json() == (r.get_json() if path == "timeline" else [])
    if path == "timeline":
        assert [e["stage"] for e in r.get_json()] == ["acknowledge", "create record", "queue"]
    assert client.get(f"/incidents/999999999/{path}").status_code == 404


def test_deploys_and_attempts(client, db):
    i = raise_one(client)
    db.execute("INSERT INTO evidence_item (incident_id, source, body) VALUES (%s,'render_deploys','d'), (%s,'render_logs','l')", (i, i))
    assert len(client.get(f"/incidents/{i}/evidence").get_json()) == 2
    assert [e["source"] for e in client.get(f"/incidents/{i}/deploys").get_json()] == ["render_deploys"]
    h = db.execute("INSERT INTO hypothesis (incident_id, statement, supporting) VALUES (%s,'s','{1}') RETURNING id", (i,)).fetchone()[0]
    t = db.execute("INSERT INTO hypothesis_test (incident_id, hypothesis_id, branch) VALUES (%s,%s,'b') RETURNING id", (i, h)).fetchone()[0]
    db.execute("INSERT INTO attempt (test_id, attempt_number, diff) VALUES (%s,1,'d')", (t,))
    at = client.get(f"/incidents/{i}/attempts").get_json()
    assert at[0]["branch"] == "b" and at[0]["attempts"][0]["attempt_number"] == 1


def test_notifications(client, db):
    i = raise_one(client)
    n = client.get("/notifications").get_json()
    mine = next(x for x in n if x["incident_id"] == i)
    assert mine["kind"] == "received" and mine["read"] is False
    assert n[0]["id"] >= n[-1]["id"]
    assert mine["id"] in [x["id"] for x in client.get("/notifications?unread=1").get_json()]
    assert client.post(f"/notifications/{mine['id']}/read").status_code == 200
    assert mine["id"] not in [x["id"] for x in client.get("/notifications?unread=1").get_json()]
    assert client.post("/notifications/999999999/read").status_code == 404
    assert set(api.NOTIFICATION_KINDS) >= {"received", "checkpoint_waiting", "paused", "escalated", "inconclusive", "token_warning"}


def test_cli_raise(dsn, db):
    i = api.raise_incident("cli symptom", service="svc", dsn=dsn)
    assert db.execute("SELECT source, affected_service FROM incident WHERE id=%s", (i,)).fetchone() == ("manual, cli", "svc")


def test_create_app_without_dsn_uses_database_url(dsn, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", dsn)
    c = api.create_app().test_client()
    i = raise_one(c, "env dsn")
    assert i in [r["id"] for r in c.get("/incidents").get_json()]
    assert c.get(f"/incidents/{i}").get_json()["symptom"] == "env dsn"
    assert c.get(f"/incidents/{i}/timeline").status_code == 200
    assert c.get("/notifications").status_code == 200


def test_bad_bodies(client, db):
    before = count(db, "incident")
    for raw in ("[1]", '"x"', "null", "not json"):
        r = client.post("/incidents", data=raw, content_type="application/json")
        assert r.status_code == 400 and r.get_json()["field"] in ("body", "symptom")
    assert client.post("/incidents", json=[1]).get_json()["field"] == "body"
    assert client.post("/incidents", json={"symptom": "x" * 2001}).get_json()["field"] == "symptom"
    assert client.post("/incidents", json={"symptom": "a\x00b"}).get_json()["field"] == "symptom"
    for f in ("affected_service", "service", "environment", "detected_at"):
        r = client.post("/incidents", json={"symptom": "x", f: 5})
        assert r.status_code == 400 and r.get_json()["field"] in (f, "affected_service")
    assert count(db, "incident") == before


def test_blank_optionals_use_defaults(client):
    i = raise_one(client, affected_service="  ", environment="")
    d = client.get(f"/incidents/{i}").get_json()
    assert d["affected_service"] == api.SERVICE and d["environment"] == "production"


def test_too_large_and_json_errors(client):
    r = client.post("/incidents", data="x" * 70000, content_type="application/json")
    assert r.status_code == 413 and r.is_json and "error" in r.get_json()
    r = client.get("/nope")
    assert r.status_code == 404 and r.is_json and "error" in r.get_json()


def test_empty_state_filter_means_all(client):
    i = raise_one(client)
    assert i in [r["id"] for r in client.get("/incidents?state=").get_json()]
