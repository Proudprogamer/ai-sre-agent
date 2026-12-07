import subprocess
from pathlib import Path

import psycopg
import pytest

from aisre import states
from aisre.db import init_schema

ROOT = Path(__file__).resolve().parents[2]


TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test"  # DATABASE_URL is ignored on purpose
ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"


@pytest.fixture(scope="session")
def conn():
    subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test'").fetchone():
            admin.execute("CREATE DATABASE aisre_test")
    c = psycopg.connect(TEST_URL, autocommit=True)
    c.execute("DROP SCHEMA public CASCADE")
    c.execute("CREATE SCHEMA public")
    init_schema(c)
    yield c
    c.close()


def new_incident(conn):
    return conn.execute(
        "INSERT INTO incident (symptom, organization) VALUES ('checkout 500s', 'acme') RETURNING id"
    ).fetchone()[0]


def new_entry(conn):
    inc = new_incident(conn)
    return conn.execute(
        "INSERT INTO timeline_entry (incident_id, actor, action, status) "
        "VALUES (%s, 'platform', 'acknowledge', 'ok') RETURNING id",
        (inc,),
    ).fetchone()[0]


def test_schema_applies_twice(conn):
    init_schema(conn)
    init_schema(conn)


def test_incident_defaults(conn):
    inc = new_incident(conn)
    row = conn.execute(
        "SELECT state, environment, source, affected_service, detected_at FROM incident WHERE id=%s", (inc,)
    ).fetchone()
    assert row[0] == "Queued" and row[1] == "production" and row[2] == "manual, dashboard"
    assert row[3] is None and row[4] is not None


def test_incident_requires_symptom(conn):
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute("INSERT INTO incident (organization) VALUES ('acme')")


def test_timeline_insert(conn):
    assert new_entry(conn)


def test_timeline_update_refused(conn):
    e = new_entry(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE timeline_entry SET action='x' WHERE id=%s", (e,))
    assert conn.execute("SELECT action FROM timeline_entry WHERE id=%s", (e,)).fetchone()[0] == "acknowledge"


def test_timeline_delete_refused(conn):
    e = new_entry(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM timeline_entry WHERE id=%s", (e,))
    assert conn.execute("SELECT count(*) FROM timeline_entry WHERE id=%s", (e,)).fetchone()[0] == 1


def test_timeline_truncate_refused(conn):
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("TRUNCATE timeline_entry")


def test_check_constraints(conn):
    inc = new_incident(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE incident SET proposed_priority='P9' WHERE id=%s", (inc,))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO decision (incident_id, checkpoint, choice, person) VALUES (%s, 3, 'x', 'p')", (inc,))


def test_legal_transitions():
    S = states
    for a, b in [
        ("Queued", "Investigating"), ("Investigating", "AwaitingPriority"),
        ("AwaitingPriority", "Stopped"), ("AwaitingPriority", "Fixing"),
        ("Fixing", "Inconclusive"), ("Fixing", "AwaitingApproval"),
        ("AwaitingApproval", "Fixing"), ("AwaitingApproval", "FixApproved"),
        ("AwaitingApproval", "FixRejected"), ("FixApproved", "Recovered"),
        ("FixRejected", "Recovered"), ("Inconclusive", "Recovered"),
        ("Fixing", "Paused"), ("Fixing", "Cancelled"), ("Queued", "Cancelled"),
        ("Paused", "Cancelled"), ("Inconclusive", "Cancelled"),
    ]:
        assert S.transition(a, b) == b


def test_illegal_transitions():
    for a, b in [
        ("Queued", "Fixing"), ("FixApproved", "Cancelled"), ("FixRejected", "Cancelled"),
        ("Recovered", "Cancelled"), ("Cancelled", "Queued"), ("Cancelled", "Paused"), ("Stopped", "Cancelled"),
        ("Stopped", "Fixing"), ("Recovered", "Fixing"), ("FixApproved", "Paused"),
    ]:
        with pytest.raises(states.IllegalTransition):
            states.transition(a, b)


def test_paused_resumes_to_prior_state():
    assert states.transition("Paused", "Fixing", paused_from="Fixing") == "Fixing"
    with pytest.raises(states.IllegalTransition):
        states.transition("Paused", "Investigating", paused_from="Fixing")
    with pytest.raises(states.IllegalTransition):
        states.transition("Paused", "Fixing")


def test_stages():
    assert states.STAGES[0] == "acknowledge" and states.STAGES[-1] == "checkpoint 2" and len(states.STAGES) == 11


def test_all_record_tables_exist(conn):
    names = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    assert {"incident", "job", "checkpoint", "evidence_item", "hypothesis", "hypothesis_test",
            "attempt", "decision", "model_call", "timeline_entry", "notification"} <= names
