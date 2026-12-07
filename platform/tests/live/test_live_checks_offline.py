"""Offline self-check of the live helpers (runs in the normal suite) against a throwaway DB with hand-inserted rows."""
import psycopg
import pytest
from live_checks import check_fr01, run_id

from aisre.db import init_schema

ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_live_checks"


@pytest.fixture
def db():
    with psycopg.connect(ADMIN_URL, autocommit=True) as a:
        if not a.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_live_checks'").fetchone():
            a.execute("CREATE DATABASE aisre_test_live_checks")
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
        yield c


def run(db, stages):
    i = db.execute("INSERT INTO incident (symptom) VALUES ('x') RETURNING id").fetchone()[0]
    for n, s in enumerate(stages):
        if s.startswith("checkpoint"):
            db.execute("INSERT INTO decision (incident_id, checkpoint, choice, person, decided_at) VALUES (%s,%s,'accept','e',"
                       "'2026-01-01'::timestamptz + %s * interval '1 min')", (i, int(s[-1]), n))
        else:
            db.execute("INSERT INTO timeline_entry (incident_id, at, actor, action, stage, status) VALUES (%s,"
                       "'2026-01-01'::timestamptz + %s * interval '1 min','w',%s,%s,'ok')", (i, n, s, s))
    return i


FULL = ["acknowledge", "create record", "queue", "gather evidence", "hypotheses and priority", "checkpoint 1",
        "reproduce", "write fix", "test", "checkpoint 2"]


def test_fr01_order(db):
    check_fr01(db, run(db, FULL))
    check_fr01(db, run(db, FULL[:2] + FULL[3:]))  # never queued
    check_fr01(db, run(db, FULL[:6]), through_checkpoint_1=True)
    check_fr01(db, run(db, FULL[:9] + ["rework", "test", "checkpoint 2"]))


@pytest.mark.parametrize("stages, msg", [
    (FULL[:5] + ["reproduce", "checkpoint 1"] + FULL[7:], "no Sandbox work"),  # reproduce before checkpoint 1
    (FULL[:8], "missing"),
    (FULL, "end at checkpoint 1"),
])
def test_fr01_failures(db, stages, msg):
    with pytest.raises(AssertionError, match=msg):
        check_fr01(db, run(db, stages), through_checkpoint_1=msg.startswith("end"))


def test_not_recorded_is_a_failure():
    assert run_id({"A": 7}, "A") == 7
    with pytest.raises(pytest.fail.Exception, match="Incident A not recorded in runs.json"):
        run_id({"A": None}, "A")


@pytest.mark.parametrize("table", ["checkpoint", "model_call"])
def test_no_sandbox_rows_before_checkpoint_1(db, table):
    i = run(db, FULL)  # checkpoint 1 decided at minute 5
    ins = lambda minute, rnd: db.execute(  # noqa: E731
        f"INSERT INTO {table} (incident_id, stage, {'round,' if table == 'checkpoint' else ''} created_at) VALUES (%s,'reproduce'," + ("%s," if table == 'checkpoint' else "") +
        "'2026-01-01'::timestamptz + %s * interval '1 min')", (i, *((rnd,) if table == 'checkpoint' else ()), minute))
    ins(6, 1)
    check_fr01(db, i)
    ins(2, 2)
    with pytest.raises(AssertionError, match=f"every {table} row"):
        check_fr01(db, i)


def test_distinct_ids():
    with pytest.raises(AssertionError, match="distinct"):
        run_id({"A": 3, "B": 3, "C": None}, "B")


def test_fr01_escalated(db):
    base = FULL[:9]  # ... reproduce, write fix, test
    check_fr01(db, run(db, FULL[:8]), escalated=True)  # ends after write fix: test and checkpoint 2 optional
    check_fr01(db, run(db, base), escalated=True)
    with pytest.raises(AssertionError, match="missing"):
        check_fr01(db, run(db, FULL[:7]), escalated=True)  # write fix is required
    with pytest.raises(AssertionError, match="missing"):
        check_fr01(db, run(db, FULL[:8]))  # not escalated: test is required
