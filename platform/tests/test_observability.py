"""T12: NFR-11 per-incident measurements, FR-16 timeline export, AC-15 (append-only + complete export)."""
import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from aisre.db import init_schema
from aisre.observability import measures, timeline_export

ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_observability"
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
FAKE_KEY = "sk-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7"  # assembled so no secret literal sits in the repo


def t(s):
    return T0 + timedelta(seconds=s)


@pytest.fixture(scope="session")
def dsn():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_observability'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_observability")
    return TEST_URL


@pytest.fixture
def db(dsn):
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
        yield c


def incident(db, state, stage=None, created=0):
    return db.execute("INSERT INTO incident (symptom, state, current_stage, created_at) VALUES ('boom',%s,%s,%s) RETURNING id",
                      (state, stage, t(created))).fetchone()[0]


def tl(db, i, at, action, stage=None, actor="worker", status="ok", **kw):
    db.execute("INSERT INTO timeline_entry (incident_id, at, actor, action, stage, status, input_summary, output_summary, reason) "
               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
               (i, t(at), actor, action, stage, status, kw.get("inp"), kw.get("out"), kw.get("reason")))


def cp(db, i, at, stage, rnd=1):
    db.execute("INSERT INTO checkpoint (incident_id, stage, round, created_at) VALUES (%s,%s,%s,%s)", (i, stage, rnd, t(at)))


def mc(db, i, stage, tokens, ms, attempts=1):
    db.execute("INSERT INTO model_call (incident_id, stage, tokens, duration_ms, attempts, outcome) VALUES (%s,%s,%s,%s,%s,'ok')",
               (i, stage, tokens, ms, attempts))


def scenario_a(db):
    """Queued 60s, worked, yielded for capacity (Paused 60s), resumed, checkpoint 1 wait 300s, fixing,
    model-paused 60s, resumed, now waiting at checkpoint 2 for 300s. Observed at t=1000."""
    a = incident(db, "AwaitingApproval", "test")
    tl(db, a, 0, "queue", "queue", actor="platform")
    tl(db, a, 60, "Queued -> Investigating")
    cp(db, a, 100, "gather evidence"); tl(db, a, 100, "gather evidence", "gather evidence")
    tl(db, a, 100, "Investigating -> Paused", reason="capacity")
    tl(db, a, 160, "Paused -> Investigating")
    cp(db, a, 190, "hypotheses and priority"); tl(db, a, 190, "hypotheses and priority", "hypotheses and priority")
    tl(db, a, 190, "Investigating -> AwaitingPriority")
    tl(db, a, 490, "AwaitingPriority -> Fixing")
    cp(db, a, 520, "reproduce")
    tl(db, a, 540, "paused", "write fix", actor="platform", status="paused", reason="token cap reached")
    tl(db, a, 600, "Paused -> Fixing")
    cp(db, a, 650, "write fix")
    cp(db, a, 700, "test")
    tl(db, a, 700, "Fixing -> AwaitingApproval")
    mc(db, a, "gather evidence", 100, 2000); mc(db, a, "gather evidence", 50, 1000, attempts=3); mc(db, a, "write fix", 200, 5000)
    for n in (1, 2):
        tl(db, a, 610 + n, "tool refused", "write fix", actor="platform", status="refused", reason="outside worktree")
    db.execute("INSERT INTO evidence_item (incident_id, source, queried_at) VALUES (%s,'render',%s)", (a, t(70)))
    db.execute("INSERT INTO evidence_item (incident_id, source, queried_at, missing, missing_reason) VALUES (%s,'github',%s,true,'down')",
               (a, t(71)))
    return a


NOW = t(1000)


def test_stage_times(db):
    a = scenario_a(db)
    st = [(s["stage"], s["seconds"]) for s in measures(db, a, now=NOW)["stages"]]
    assert st == [("gather evidence", 40), ("hypotheses and priority", 30), ("reproduce", 30), ("write fix", 50), ("test", 50)]
    first = measures(db, a, now=NOW)["stages"][0]
    assert (first["started_at"], first["ended_at"]) == (t(60), t(100))


def test_paused_vs_working_vs_waiting_vs_queue(db):
    a = scenario_a(db)
    m = measures(db, a, now=NOW)
    assert m["queue_seconds"] == 60
    assert m["paused_seconds"] == 120
    assert m["working_seconds"] == 220
    assert m["waiting_seconds"] == 600
    assert m["queue_seconds"] + m["paused_seconds"] + m["working_seconds"] + m["waiting_seconds"] == 1000


def test_waits_at_checkpoints(db):
    a = scenario_a(db)
    w = measures(db, a, now=NOW)["waits"]
    assert w == {"AwaitingPriority": {"count": 1, "seconds": 300}, "AwaitingApproval": {"count": 1, "seconds": 300}}


def test_model_calls_and_tokens(db):
    a = scenario_a(db)
    m = measures(db, a, now=NOW)["model_calls"]
    assert (m["count"], m["tokens"], m["duration_ms"], m["retries"]) == (3, 350, 8000, 2)
    assert m["by_stage"] == {"gather evidence": {"count": 2, "tokens": 150, "duration_ms": 3000},
                             "write fix": {"count": 1, "tokens": 200, "duration_ms": 5000}}


def test_tool_calls_and_storage(db):
    a = scenario_a(db)
    m = measures(db, a, now=NOW)
    assert m["tool_calls"] == {"refused": 2, "evidence_reads": 2}
    assert m["storage_writes"] == {"checkpoint": 5, "timeline_entry": 13, "model_call": 3, "evidence_item": 2}


def test_current_and_waiting_on(db):
    a = scenario_a(db)
    m = measures(db, a, now=NOW)
    assert (m["state"], m["current_stage"], m["last_action"]) == ("AwaitingApproval", "test", "Fixing -> AwaitingApproval")
    assert m["waiting_on"] == "checkpoint 2 decision"


def test_open_pause_counts_until_now_and_waiting_on_reason(db):
    b = incident(db, "Paused", "gather evidence")
    db.execute("UPDATE incident SET paused_from='Investigating', paused_reason='capacity' WHERE id=%s", (b,))
    tl(db, b, 10, "Queued -> Investigating")
    tl(db, b, 50, "Investigating -> Paused", reason="capacity")
    m = measures(db, b, now=t(80))
    assert (m["queue_seconds"], m["working_seconds"], m["paused_seconds"]) == (10, 40, 30)
    assert m["waiting_on"] == "capacity"


def test_incident_isolation(db):
    a = scenario_a(db)
    before = measures(db, a, now=NOW)
    b = incident(db, "Investigating", "gather evidence", created=5)
    tl(db, b, 6, "Queued -> Investigating")
    cp(db, b, 30, "gather evidence"); tl(db, b, 30, "gather evidence", "gather evidence", out="b-only")
    mc(db, b, "gather evidence", 999, 9999, attempts=4)
    tl(db, b, 31, "tool refused", actor="platform", status="refused")
    db.execute("INSERT INTO decision (incident_id, checkpoint, choice, person) VALUES (%s,1,'accept','b-person')", (b,))
    assert measures(db, a, now=NOW) == before
    mb = measures(db, b, now=t(40))
    assert (mb["model_calls"]["tokens"], mb["tool_calls"]["refused"], len(mb["stages"])) == (999, 1, 1)
    assert mb["stages"][0]["seconds"] == 24
    ex = timeline_export(db, a)
    assert ex["incident_id"] == a
    assert all("b-only" not in json.dumps(e) and "b-person" not in json.dumps(e) for e in ex["entries"])
    assert len(ex["entries"]) == 13


def test_unknown_incident_is_empty(db):
    m = measures(db, 12345, now=NOW)
    assert m is None
    assert timeline_export(db, 12345) is None


def test_export_complete_ordered_and_json_safe(db):
    a = scenario_a(db)
    db.execute("INSERT INTO decision (incident_id, checkpoint, choice, person, decided_at, reason) "
               "VALUES (%s,1,'accept','sam',%s,'looks right')", (a, t(480)))
    ex = timeline_export(db, a)
    json.dumps(ex)  # exportable
    entries = ex["entries"]
    assert len(entries) == 14  # 13 timeline entries + 1 human decision
    assert [e["at"] for e in entries] == sorted(e["at"] for e in entries)
    d = [e for e in entries if e["source"] == "decision"]
    assert [(x["actor"], x["action"], x["stage"], x["reason"], x["at"]) for x in d] == [
        ("sam", "accept", "checkpoint 1", "looks right", t(480).isoformat())]
    assert {"at", "actor", "action", "input_summary", "output_summary", "evidence_links", "stage", "status", "reason", "source"} \
        <= set(entries[0])
    assert entries[0]["source"] == "timeline" and entries[0]["action"] == "queue"


def test_export_does_not_leak_secrets(db):
    a = incident(db, "AwaitingPriority")
    db.execute("INSERT INTO decision (incident_id, checkpoint, choice, person, reason) VALUES (%s,1,'accept','sam',%s)",
               (a, f"used key {FAKE_KEY}"))
    assert FAKE_KEY not in json.dumps(timeline_export(db, a))


def test_timeline_entry_cannot_be_edited(db):
    a = scenario_a(db)
    for sql in ("UPDATE timeline_entry SET status='x'", "DELETE FROM timeline_entry"):
        with pytest.raises(psycopg.errors.RaiseException):
            db.execute(sql)
    assert len(timeline_export(db, a)["entries"]) == 13
