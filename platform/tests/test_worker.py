import threading
import time

import psycopg
import pytest
from psycopg.rows import dict_row

from aisre import api
from aisre.db import init_schema
from aisre.states import IllegalTransition
from aisre.worker import Worker, run_parallel, sweep

ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_worker"  # DATABASE_URL is ignored on purpose


class Crash(BaseException):
    """Simulated kill -9: not caught by the worker."""


@pytest.fixture(scope="session")
def dsn():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_worker'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_worker")
    return TEST_URL


@pytest.fixture
def db(dsn):
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
        yield c


def connect_to(dsn):
    return lambda: psycopg.connect(dsn, autocommit=True)


def make_worker(dsn, handlers, wid="w1", **kw):
    return Worker(connect_to(dsn), handlers, worker_id=wid, sleep=lambda s: None, **kw)


def claim_as_new_worker(dsn, n=[0]):
    n[0] += 1
    return make_worker(dsn, {}, f"c{n[0]}").claim()


def new_incident(db, priority=None, state=None, org=None):
    with psycopg.connect(TEST_URL, autocommit=True, row_factory=dict_row) as c:
        i = api.create_incident(c, "checkout returns errors")
    if priority or state or org:
        db.execute("UPDATE incident SET verified_priority=%s, organization=COALESCE(%s, organization) WHERE id=%s",
                   (priority, org, i))
    if state:
        db.execute("UPDATE incident SET state=%s WHERE id=%s", (state, i))
    return i


def val(db, sql, *a):
    return db.execute(sql, a).fetchone()[0]


def recorder(log, names=("gather evidence", "hypotheses and priority")):
    def mk(n):
        def h(ctx):
            log.append((ctx.incident_id, n))
            return {"summary": n}
        return h
    return {n: mk(n) for n in names}


def test_happy_path_investigation(db, dsn):
    log = []
    i = new_incident(db)
    assert make_worker(dsn, recorder(log)).step() == "worked"
    assert [s for _, s in log] == ["gather evidence", "hypotheses and priority"]
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s", i) == 2
    assert db.execute("SELECT kind FROM notification WHERE incident_id=%s ORDER BY id", (i,)).fetchall() == [
        ("received",), ("checkpoint_waiting",)]
    tl = [r[0] for r in db.execute("SELECT action FROM timeline_entry WHERE incident_id=%s ORDER BY id", (i,))]
    assert "Queued -> Investigating" in tl and "Investigating -> AwaitingPriority" in tl
    assert make_worker(dsn, {}).step() == "idle"


def test_skip_locked_double_claim(db, dsn):
    new_incident(db)
    a, b = connect_to(dsn)(), connect_to(dsn)()
    wa, wb = Worker(lambda: a, {}, "wa"), Worker(lambda: b, {}, "wb")
    try:
        a.execute("BEGIN")
        # wa holds the row lock on the only queued job; wb must skip it, not block or double-claim
        assert a.execute("SELECT id FROM job WHERE status='queued' FOR UPDATE").fetchone()
        b.execute("SET lock_timeout='2s'")
        assert wb.claim() is None
        a.execute("ROLLBACK")
        assert wa.claim() is not None
        assert wb.claim() is None
        assert val(db, "SELECT count(*) FROM job WHERE status='running'") == 1
    finally:
        a.close(); b.close()


def test_concurrent_claims_never_double(db, dsn):
    for _ in range(4):
        new_incident(db, org="o%d" % _)
    got, lock = [], threading.Lock()

    def go(n):
        w = make_worker(dsn, {}, f"w{n}")
        j = w.claim()
        with lock:
            got.append(j)

    ts = [threading.Thread(target=go, args=(n,)) for n in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    ids = [j[0] for j in got if j]
    assert len(ids) == len(set(ids)) == 4


def test_stale_heartbeat_requeued(db, dsn):
    i = new_incident(db)
    w = make_worker(dsn, {})
    jid = w.claim()[0]
    assert sweep(db, 60) == []  # fresh heartbeat
    db.execute("UPDATE job SET heartbeat_at = now() - interval '5 minutes' WHERE id=%s", (jid,))
    assert sweep(db, 60) == [jid]
    assert db.execute("SELECT status, holder FROM job WHERE id=%s", (jid,)).fetchone() == ("queued", None)
    assert sweep(db, 60) == []


def test_heartbeat_updates_during_stage(db, dsn):
    i = new_incident(db)
    seen = []

    def slow(ctx):
        db.execute("UPDATE job SET heartbeat_at = now() - interval '5 minutes' WHERE incident_id=%s", (i,))
        ctx.heartbeat()
        seen.append(sweep(db, 60))
        return {}

    make_worker(dsn, {"gather evidence": slow, "hypotheses and priority": lambda c: {}}).step()
    assert seen == [[]]


def test_resume_from_checkpoint_after_kill(db, dsn):
    log = []
    i = new_incident(db)
    h = recorder(log)
    boom = {"on": True}

    def second(ctx):
        if boom["on"]:
            raise Crash()
        return h["hypotheses and priority"](ctx)

    with pytest.raises(Crash):
        make_worker(dsn, {"gather evidence": h["gather evidence"], "hypotheses and priority": second}, "dead").step()
    assert log == [(i, "gather evidence")]
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "running"
    db.execute("UPDATE job SET heartbeat_at = now() - interval '5 minutes'")
    assert len(sweep(db, 60)) == 1
    boom["on"] = False
    make_worker(dsn, {"gather evidence": h["gather evidence"], "hypotheses and priority": second}, "alive").step()
    assert log == [(i, "gather evidence"), (i, "hypotheses and priority")]  # stage 1 not repeated
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s", i) == 2
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='checkpoint_waiting'", i) == 1
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"


def test_fix_phase_resumes_without_second_branch(db, dsn):
    i = new_incident(db, priority="P2", state="Fixing")
    branches, crash = [], {"on": True}

    def write_fix(ctx):
        branches.append(ctx.round)
        return {}

    def test_stage(ctx):
        if crash["on"]:
            raise Crash()
        return {}

    hs = {"reproduce": lambda c: {}, "write fix": write_fix, "test": test_stage}
    with pytest.raises(Crash):
        make_worker(dsn, hs, "dead").step()
    db.execute("UPDATE job SET heartbeat_at = now() - interval '5 minutes'")
    sweep(db, 60)
    crash["on"] = False
    make_worker(dsn, hs, "alive").step()
    assert branches == [1]
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingApproval"
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='checkpoint_waiting'", i) == 1


def test_rework_round_skips_first_round_stages(db, dsn):
    i = new_incident(db, priority="P2", state="Fixing")
    log = []
    hs = recorder(log, ("reproduce", "write fix", "test", "rework"))
    make_worker(dsn, hs).step()
    db.execute("UPDATE incident SET state='Fixing' WHERE id=%s", (i,))  # engineer requested changes
    db.execute("INSERT INTO job (incident_id) VALUES (%s)", (i,))
    make_worker(dsn, hs).step()
    assert [s for _, s in log] == ["reproduce", "write fix", "test", "rework", "test"]


def test_db_down_pauses_then_resumes(db, dsn):
    log, down = [], {"on": False}
    i = new_incident(db)
    h = recorder(log)
    def real_connect():
        if down["on"]:
            raise psycopg.OperationalError("db down")
        return psycopg.connect(dsn, autocommit=True)

    def second(ctx):
        log.append((ctx.incident_id, "hypotheses and priority"))
        if log.count((ctx.incident_id, "hypotheses and priority")) > 1:
            return {}
        down["on"] = True
        db.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() "
                   "AND datname='aisre_test_worker'")
        return {}

    w = Worker(real_connect, {"gather evidence": h["gather evidence"], "hypotheses and priority": second},
               worker_id="w1", sleep=lambda s: None)
    assert w.step() == "paused"  # connection died at the checkpoint write: nothing saved for stage 2
    calls = len(log)
    for _ in range(3):
        assert w.step() == "paused"  # still down: no handler runs, no crash
    assert len(log) == calls
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s", i) == 1
    down["on"] = False
    assert w.step() == "worked"
    assert [s for _, s in log].count("gather evidence") == 1  # resumed from checkpoint
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='checkpoint_waiting'", i) == 1


def test_org_cap_two_active(db, dsn):
    ids = [new_incident(db) for _ in range(3)]
    assert claim_as_new_worker(dsn) and claim_as_new_worker(dsn)
    assert claim_as_new_worker(dsn) is None  # third waits in the queue
    assert val(db, "SELECT count(*) FROM job WHERE status='running'") == 2
    other = new_incident(db, org="other-org")
    assert claim_as_new_worker(dsn)[1] == other  # cap is per organization


def test_hypothesis_test_cap_two(db):
    live, peak, lock = 0, 0, threading.Lock()

    def task():
        nonlocal live, peak
        with lock:
            live += 1; peak = max(peak, live)
        time.sleep(0.05)
        with lock:
            live -= 1
        return 1

    assert run_parallel([task] * 6) == [1] * 6
    assert peak == 2


def test_higher_priority_moves_ahead_only_after_checkpoint_1(db, dsn):
    a = new_incident(db, priority="P3")
    b = new_incident(db, priority="P3")
    c = new_incident(db, priority=None)   # no checkpoint 1 yet: cannot jump the queue
    d = new_incident(db, priority="P1")
    assert claim_as_new_worker(dsn)[1] == d              # verified P1 first
    assert claim_as_new_worker(dsn)[1] == a              # then FIFO among P3
    db.execute("UPDATE job SET status='done'")
    db.execute("UPDATE job SET status='queued' WHERE incident_id IN (%s,%s)", (b, c))
    assert claim_as_new_worker(dsn)[1] == b and claim_as_new_worker(dsn)[1] == c


def test_running_incident_pauses_at_checkpoint_for_higher_priority(db, dsn):
    log = []
    low = new_incident(db, priority="P4", state="Fixing")
    fill = new_incident(db, priority="P1", state="Fixing")
    hs = recorder(log, ("reproduce", "write fix", "test"))
    filler = make_worker(dsn, {}, "filler")
    jf = db.execute("SELECT id FROM job WHERE incident_id=%s", (fill,)).fetchone()[0]
    db.execute("UPDATE job SET status='running', holder='filler', heartbeat_at=now() WHERE id=%s", (jf,))

    def reproduce(ctx):
        log.append((ctx.incident_id, "reproduce"))
        # a P2 incident verified at checkpoint 1 arrives while both slots are taken
        if "high" not in state:
            state["high"] = new_incident(db, priority="P2", state="Fixing")
        return {}

    state = {}
    w = make_worker(dsn, {**hs, "reproduce": reproduce}, "w1")
    w.step()
    # low stopped at its checkpoint, Paused for capacity, back at the front of the queue
    assert db.execute("SELECT state, paused_from, paused_reason FROM incident WHERE id=%s", (low,)).fetchone() == (
        "Paused", "Fixing", "capacity")
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", low) == "queued"
    assert [s for i, s in log if i == low] == ["reproduce"]
    # slot goes to the higher priority incident, then low resumes from its checkpoint
    w.step()
    assert val(db, "SELECT state FROM incident WHERE id=%s", state["high"]) == "AwaitingApproval"
    db.execute("UPDATE job SET status='done' WHERE id=%s", (jf,))
    w.step()
    assert [s for i, s in log if i == low] == ["reproduce", "write fix", "test"]
    assert val(db, "SELECT state FROM incident WHERE id=%s", low) == "AwaitingApproval"


def test_illegal_transition_refused(db, dsn):
    i = new_incident(db)
    hs = {"gather evidence": lambda c: {}, "hypotheses and priority": lambda c: {"end_state": "FixApproved"}}
    w = make_worker(dsn, hs)
    w.step()
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "Investigating"  # not moved
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "failed"
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s AND stage='hypotheses and priority'", i) == 0
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='checkpoint_waiting'", i) == 0
    with pytest.raises(IllegalTransition):
        w.move(db, i, "Recovered")


def test_cancelled_incident_job_not_run(db, dsn):
    log = []
    i = new_incident(db, state="Cancelled")
    assert make_worker(dsn, recorder(log)).step() == "idle"
    assert log == []


def test_timeline_stays_append_only(db, dsn):
    i = new_incident(db)
    make_worker(dsn, recorder([])).step()
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("DELETE FROM timeline_entry WHERE incident_id=%s", (i,))


def test_stored_text_is_masked(db, dsn):
    i = new_incident(db)
    secret = "password=hunter2hunter2 token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    make_worker(dsn, {"gather evidence": lambda c: {"summary": secret}, "hypotheses and priority": lambda c: {}}).step()
    stored = val(db, "SELECT result::text FROM checkpoint WHERE incident_id=%s AND stage='gather evidence'", i)
    stored += val(db, "SELECT string_agg(coalesce(output_summary,''), ' ') FROM timeline_entry WHERE incident_id=%s", i)
    assert "hunter2hunter2" not in stored and "ghp_abcdefghij" not in stored


def ids(db, sql, *a):
    return db.execute(sql, a).fetchall()


def test_heartbeat_thread_keeps_long_stage_alive(db, dsn):
    i = new_incident(db)
    seen = []

    def slow(ctx):
        time.sleep(2.5)  # far longer than the 1.5s stale window below
        seen.append(sweep(db, 1.5))
        return {}

    w = Worker(connect_to(dsn), {"gather evidence": slow, "hypotheses and priority": lambda c: {}},
               worker_id="w1", sleep=lambda s: None, hb_interval=0.1)
    w.step()
    assert seen == [[]]
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"


def test_stolen_lease_cannot_checkpoint_or_finish(db, dsn):
    i = new_incident(db)

    def steal(ctx):
        db.execute("UPDATE job SET holder='thief' WHERE incident_id=%s", (i,))
        return {}

    make_worker(dsn, {"gather evidence": steal, "hypotheses and priority": lambda c: {}}).step()
    assert db.execute("SELECT holder, status FROM job WHERE incident_id=%s", (i,)).fetchone() == ("thief", "running")
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s", i) == 0
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "Investigating"
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='checkpoint_waiting'", i) == 0


def test_job_for_stopped_incident_closed_and_unexpected_error_survives(db, dsn):
    i = new_incident(db)
    db.execute("UPDATE job SET status='running', holder='w1', heartbeat_at=now()")
    db.execute("UPDATE incident SET state='Stopped' WHERE id=%s", (i,))
    assert make_worker(dsn, {}, "w1").step() == "worked"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    # an exception outside any stage marks the job failed and the loop carries on
    j = new_incident(db)
    w = make_worker(dsn, {})
    w.move = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    assert w.step() == "worked"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", j) == "failed"
    assert w.step() == "idle"


def test_queued_jobs_of_cancelled_and_stopped_closed(db, dsn):
    a, b = new_incident(db, state="Cancelled"), new_incident(db, state="Stopped")
    assert make_worker(dsn, {}).step() == "idle"
    assert ids(db, "SELECT status FROM job ORDER BY id") == [("done",), ("done",)]


def test_cancel_mid_stage_is_not_a_failure(db, dsn):
    i = new_incident(db)

    def cancel(ctx):
        db.execute("UPDATE incident SET state='Cancelled' WHERE id=%s", (i,))
        return {}

    make_worker(dsn, {"gather evidence": lambda c: {}, "hypotheses and priority": cancel}).step()
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "Cancelled"
    assert val(db, "SELECT count(*) FROM timeline_entry WHERE incident_id=%s AND action='cancelled during hypotheses and priority'", i) == 1
    assert val(db, "SELECT count(*) FROM timeline_entry WHERE incident_id=%s AND status='failed'", i) == 0


def test_cancel_between_stages_closes_job(db, dsn):
    i = new_incident(db)
    log = []

    def first(ctx):
        log.append("first")
        return {}

    def second(ctx):
        log.append("second")
        return {}

    def cancel_after(ctx):
        db.execute("UPDATE incident SET state='Cancelled' WHERE id=%s", (i,))
        return first(ctx)

    make_worker(dsn, {"gather evidence": cancel_after, "hypotheses and priority": second}).step()
    assert log == ["first"] and val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    assert val(db, "SELECT count(*) FROM timeline_entry WHERE incident_id=%s AND action='cancelled before hypotheses and priority'", i) == 1


def test_non_outage_operational_error_fails_stage_not_pause(db, dsn):
    i = new_incident(db)

    def deadlock(ctx):
        raise psycopg.errors.DeadlockDetected("deadlock")

    w = make_worker(dsn, {"gather evidence": deadlock})
    assert w.step() == "worked"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "failed"
    assert w.conn is not None


def test_idempotency_key_passed(db, dsn):
    i = new_incident(db)
    keys = []
    make_worker(dsn, {"gather evidence": lambda c: keys.append(c.key) or {}, "hypotheses and priority": lambda c: {}}).step()
    assert keys == [(i, "gather evidence", 1)]


def test_all_stages_checkpointed_finishes_transition(db, dsn):
    i = new_incident(db, state="Investigating")
    for s in ("gather evidence", "hypotheses and priority"):
        db.execute("INSERT INTO checkpoint (incident_id, stage) VALUES (%s,%s)", (i, s))
    db.execute("UPDATE job SET status='running', holder='w1', heartbeat_at=now()")
    log = []
    make_worker(dsn, recorder(log), "w1").step()
    assert log == []
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"


def test_paused_for_capacity_first_within_band_but_never_ahead_of_higher_priority(db, dsn):
    queued_p3 = new_incident(db, priority="P3")
    paused_p3 = new_incident(db, priority="P3", state="Paused")
    db.execute("UPDATE incident SET paused_from='Fixing', paused_reason='capacity' WHERE id=%s", (paused_p3,))
    p2 = new_incident(db, priority="P2")
    assert claim_as_new_worker(dsn)[1] == p2           # higher Priority takes the freed slot
    assert claim_as_new_worker(dsn)[1] == paused_p3    # then the yielded incident, ahead of its band's queue
    db.execute("UPDATE job SET status='done' WHERE status='running'")
    assert claim_as_new_worker(dsn)[1] == queued_p3


def test_concurrent_claims_one_org_at_most_two_running(db, dsn):
    for _ in range(6):
        new_incident(db)
    got, lock = [], threading.Lock()

    def go(n):
        j = make_worker(dsn, {}, f"t{n}").claim()
        with lock:
            got.append(j)

    ts = [threading.Thread(target=go, args=(n,)) for n in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len([j for j in got if j]) == 2
    assert val(db, "SELECT count(*) FROM job WHERE status='running'") == 2


def test_first_runner_to_checkpoint_yields_only_to_strictly_higher(db, dsn):
    # A (P1) and B (P4) running; P2 arrives. A reaches a checkpoint first and must NOT yield; B then does.
    a = new_incident(db, priority="P1", state="Fixing")
    b = new_incident(db, priority="P4", state="Fixing")
    wa = make_worker(dsn, {}, "wa")
    ja = wa.claim()
    seen = {}

    def reproduce(ctx):
        seen["p2"] = new_incident(db, priority="P2", state="Fixing")
        seen["a_yields"] = wa._maybe_yield(a, ja[0])  # A hits its checkpoint while B is mid-stage
        return {}

    wb = make_worker(dsn, {"reproduce": reproduce, "write fix": lambda c: {}, "test": lambda c: {}}, "wb")
    wb.step()
    assert seen["a_yields"] is False
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", a) == "running"
    assert db.execute("SELECT state, paused_reason FROM incident WHERE id=%s", (b,)).fetchone() == ("Paused", "capacity")
    assert claim_as_new_worker(dsn)[1] == seen["p2"]


# ---- T08b: a model pause (call_model paused the incident, raised Paused) requeues the job ----
def model_stage(dsn, steps, log, tools="none"):
    """Handler that runs the real call_model with FakeModel; it Pauses the incident itself, like production."""
    from aisre.model import FakeModel, call_model
    fake = FakeModel(steps)

    def h(ctx):
        log.append((ctx.incident_id, ctx.stage))
        call_model(ctx.conn, ctx.incident_id, ctx.stage, "p", tools_policy=tools, backend=fake, sleep=lambda s: None)
        return {"summary": ctx.stage}
    return h


def paused_once(db, dsn, steps, spent=0):
    """First stage ok, second stage hits a model pause. Returns (incident, log, handlers)."""
    from aisre.model import ModelTimeout  # noqa: F401
    i = new_incident(db)
    log = []
    if spent:  # tokens already used, so the next call_model gate trips the cap
        db.execute("INSERT INTO model_call (incident_id, stage, tokens, attempts, outcome) VALUES (%s,'x',%s,1,'ok')", (i, spent))
    ok = recorder(log)
    handlers = {"gather evidence": ok["gather evidence"],
                "hypotheses and priority": model_stage(dsn, steps, log)}
    assert make_worker(dsn, handlers, resume_delay=300).step() == "worked"
    return i, log, handlers


def test_model_pause_requeues_without_failing(db, dsn):
    from aisre.model import ModelTimeout
    i, log, _ = paused_once(db, dsn, [ModelTimeout(), ModelTimeout()])
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "queued"
    assert val(db, "SELECT holder FROM job WHERE incident_id=%s", i) is None
    assert db.execute("SELECT state, paused_from, paused_reason FROM incident WHERE id=%s", (i,)).fetchone() == (
        "Paused", "Investigating", "model timeout")
    assert db.execute("SELECT stage FROM checkpoint WHERE incident_id=%s", (i,)).fetchall() == [("gather evidence",)]
    assert val(db, "SELECT count(*) FROM timeline_entry WHERE incident_id=%s AND status='failed'", i) == 0
    assert db.execute("SELECT kind FROM notification WHERE incident_id=%s ORDER BY id", (i,)).fetchall() == [
        ("received",), ("paused",)]  # nothing added by the worker


@pytest.mark.parametrize("reason", ["model login required", "model timeout", "usage limit reached",
                                    "model provider unavailable"])
def test_model_pause_resumes_after_delay_from_last_checkpoint(db, dsn, reason):
    from aisre.model import ModelTimeout
    i, log, handlers = paused_once(db, dsn, [ModelTimeout(), ModelTimeout()])
    db.execute("UPDATE incident SET paused_reason=%s WHERE id=%s", (reason, i))
    handlers["hypotheses and priority"] = model_stage(dsn, ["fine"], log)
    w = make_worker(dsn, handlers, resume_delay=300)
    assert w.step() == "idle"  # too early
    db.execute("UPDATE job SET heartbeat_at = now() - interval '301 seconds'")
    assert w.step() == "worked"
    assert [x[1] for x in log] == ["gather evidence", "hypotheses and priority", "hypotheses and priority"]  # stage 1 not repeated
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    assert val(db, "SELECT count(*) FROM checkpoint WHERE incident_id=%s", i) == 2


def test_token_cap_pause_never_resumed(db, dsn, monkeypatch):
    monkeypatch.setenv("AISRE_TOKEN_CAP", "10")
    i, log, handlers = paused_once(db, dsn, [("again", 1)], spent=50)
    assert val(db, "SELECT paused_reason FROM incident WHERE id=%s", i) == "token cap reached"
    db.execute("UPDATE job SET heartbeat_at = now() - interval '1 day'")
    assert make_worker(dsn, handlers, resume_delay=0).step() == "idle"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "queued"


def test_capacity_pause_still_resumes_immediately(db, dsn):
    i = new_incident(db, state="Paused")
    db.execute("UPDATE incident SET paused_from='Investigating', paused_reason='capacity' WHERE id=%s", (i,))
    assert make_worker(dsn, recorder([]), resume_delay=300).step() == "worked"
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingPriority"


def test_cancel_while_model_paused_closes_job(db, dsn):
    from aisre.model import ModelTimeout
    i, _, handlers = paused_once(db, dsn, [ModelTimeout(), ModelTimeout()])
    db.execute("UPDATE incident SET state='Cancelled' WHERE id=%s", (i,))
    assert make_worker(dsn, handlers).step() == "idle"
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"


def test_transient_reasons_match_model_source():
    import pathlib
    import aisre.model
    from aisre.worker import TRANSIENT_REASONS
    src = pathlib.Path(aisre.model.__file__).read_text(encoding="utf-8")
    for r in (*TRANSIENT_REASONS, "token cap reached"):
        assert f'"{r}"' in src, r


@pytest.mark.parametrize("reason", [None, "token cap reached", "something new"])
def test_unknown_or_null_reason_never_resumes(db, dsn, reason):
    i = new_incident(db, state="Paused")
    db.execute("UPDATE incident SET paused_from='Investigating', paused_reason=%s WHERE id=%s", (reason, i))
    db.execute("UPDATE job SET heartbeat_at = now() - interval '1 day'")
    assert make_worker(dsn, recorder([]), resume_delay=0).step() == "idle"


def test_paused_raised_without_pausing_incident_is_paused_by_worker(db, dsn):
    from aisre.model import Paused
    i = new_incident(db)

    def lazy(ctx):
        raise Paused("model timeout")

    ok = recorder([])
    make_worker(dsn, {"gather evidence": ok["gather evidence"], "hypotheses and priority": lazy}).step()
    assert db.execute("SELECT state, paused_from, paused_reason FROM incident WHERE id=%s", (i,)).fetchone() == (
        "Paused", "Investigating", "model timeout")
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "queued"
    assert val(db, "SELECT count(*) FROM notification WHERE incident_id=%s AND kind='paused'", i) == 1


def test_paused_raised_on_cancelled_incident_closes_job(db, dsn):
    from aisre.model import Paused
    i = new_incident(db)

    def cancel_then_raise(ctx):
        db.execute("UPDATE incident SET state='Cancelled' WHERE id=%s", (i,))
        raise Paused("model timeout")

    ok = recorder([])
    make_worker(dsn, {"gather evidence": ok["gather evidence"], "hypotheses and priority": cancel_then_raise}).step()
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", i) == "done"
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "Cancelled"


def test_model_pause_in_fixing_round_two_resumes_in_round_two(db, dsn):
    from aisre.model import ModelTimeout
    i = new_incident(db, priority="P2", state="Fixing")
    log = []
    hs = recorder(log, ("reproduce", "write fix", "test", "rework"))
    make_worker(dsn, hs).step()
    db.execute("UPDATE incident SET state='Fixing' WHERE id=%s", (i,))  # changes requested: round 2 = rework, test
    db.execute("INSERT INTO job (incident_id) VALUES (%s)", (i,))
    hs2 = dict(hs)
    hs2["test"] = model_stage(dsn, [ModelTimeout(), ModelTimeout(), "ok"], log)
    make_worker(dsn, hs2).step()
    assert val(db, "SELECT paused_reason FROM incident WHERE id=%s", i) == "model timeout"
    db.execute("UPDATE job SET heartbeat_at = now() - interval '301 seconds' WHERE status='queued'")
    n = len(log)
    make_worker(dsn, hs2).step()
    assert [s for _, s in log[n:]] == ["test"]  # rework not repeated, still round 2
    assert val(db, "SELECT state FROM incident WHERE id=%s", i) == "AwaitingApproval"
    assert db.execute("SELECT round FROM checkpoint WHERE incident_id=%s AND stage='test' ORDER BY id", (i,)).fetchall() == [(1,), (2,)]
