"""Worker: claims jobs, runs FR-01 stages, checkpoints after each (NFR-02), pauses when PostgreSQL is down (NFR-03).

Stage handlers are plain callables: handlers[stage](ctx) -> dict. The dict may carry
"summary" (free text, masked before storing) and "end_state" (state to enter after the last stage).

A stage can run again after a crash, a lost lease or a PostgreSQL outage (its checkpoint is written only after it
returns). Handlers with side effects (Fix branch writes, notifications, Sandbox starts) MUST be idempotent on
ctx.key == (incident_id, stage, round).
"""
import json
import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg

from aisre.db import connect
from aisre.masking import mask
from aisre.model import Paused
from aisre.states import IllegalTransition, transition

log = logging.getLogger("aisre.worker")

ORG_CAP = 2    # NFR-18: active incidents per organization
TEST_CAP = 2   # NFR-18: parallel hypothesis tests per incident
STALE_SECONDS = 60
RESUME_DELAY = 300   # seconds before a model-paused incident (timeout, provider, usage limit, login) is retried
INVESTIGATE = ["gather evidence", "hypotheses and priority"]   # then checkpoint 1
FIX = ["reproduce", "write fix", "test"]                       # then checkpoint 2
REWORK = ["rework", "test"]
PHASES = {"Investigating": (INVESTIGATE, "AwaitingPriority"), "Fixing": (FIX, "AwaitingApproval")}
NOTIFY = {"AwaitingPriority": "checkpoint_waiting", "AwaitingApproval": "checkpoint_waiting",
          "Inconclusive": "inconclusive", "Paused": "paused"}
CLAIMABLE = "(i.state IN ('Queued','Investigating','Fixing') OR (i.state='Paused' AND i.paused_reason='capacity'))"
# Model pauses wait RESUME_DELAY after job.heartbeat_at (stamped on release). Token cap is never auto-resumed (NFR-06: only
# the engineer acts, and the engineer's only action is Cancel).
# Allow-list of model pauses that may resume on their own; these strings come from aisre.model (a test pins them). Token cap,
# NULL and unknown reasons never auto-resume (NFR-06: the engineer's only action is Cancel).
TRANSIENT_REASONS = ("model login required", "model timeout", "usage limit reached", "model provider unavailable")
# ponytail: the delay is measured from job.heartbeat_at, stamped when the job is released. A crash between the pause and the
# release lets the sweeper requeue with an older stamp, shortening the delay to ~60 s; acceptable. Upgrade path: a
# job.resume_after column.
MODEL_RESUME = "(i.state='Paused' AND i.paused_reason = ANY(%s) AND j.heartbeat_at <= now() - make_interval(secs => %s))"
DOWN = (psycopg.OperationalError, psycopg.InterfaceError)
HB_SECONDS = 10
GUARD = "id=%s AND holder=%s AND status='running'"  # the lease: only the current holder may touch its job
LOCK = "SELECT pg_advisory_xact_lock(80080)"
# ponytail: one global advisory lock serializes claims; fine for one organization, revisit past ~dozens of workers.


class LeaseLost(Exception):
    """Another worker took this job (sweeper requeue); abandon without writing anything."""


def _connect():
    c = connect()
    c.autocommit = True
    return c


class Ctx:
    def __init__(self, conn, job_id, incident_id, round_, stage, holder):
        self.conn, self.job_id, self.incident_id, self.round, self.stage = conn, job_id, incident_id, round_, stage
        self.key = (incident_id, stage, round_)  # idempotency key for side effects
        self.holder = holder

    def heartbeat(self):
        self.conn.execute(f"UPDATE job SET heartbeat_at=now() WHERE {GUARD}", (self.job_id, self.holder))


def run_parallel(tasks, cap=TEST_CAP):
    """Run callables with at most `cap` at once (NFR-18 hypothesis tests); results keep order."""
    with ThreadPoolExecutor(max_workers=cap) as pool:
        return [f.result() for f in [pool.submit(t) for t in tasks]]


def sweep(conn, stale_seconds=STALE_SECONDS):
    """Requeue running jobs whose heartbeat is stale. Returns the requeued job ids."""
    rows = conn.execute(
        "UPDATE job SET status='queued', holder=NULL WHERE status='running' "
        "AND heartbeat_at < now() - make_interval(secs => %s) RETURNING id", (stale_seconds,)).fetchall()
    return sorted(r[0] for r in rows)


def _timeline(conn, iid, action, stage=None, status="ok", summary=None, reason=None):
    conn.execute(
        "INSERT INTO timeline_entry (incident_id, actor, action, stage, status, output_summary, reason) "
        "VALUES (%s,'worker',%s,%s,%s,%s,%s)", (iid, action, stage, status, summary, reason))


class Worker:
    # ponytail: claim order is Priority band first, then capacity-Paused, then FIFO. Paused-first overall would let a
    # yielded incident retake the slot it just freed for a higher-Priority one.
    # connect_fn must return a fresh autocommit connection on every call: the heartbeat thread owns and closes its own.
    def __init__(self, connect_fn=_connect, handlers=None, worker_id=None, sleep=time.sleep, hb_interval=HB_SECONDS,
                 resume_delay=RESUME_DELAY):
        self.resume_delay = resume_delay
        self.hb_interval = hb_interval
        self.connect_fn, self.handlers, self.sleep = connect_fn, handlers or {}, sleep
        self.id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.conn = None

    # --- state moves -------------------------------------------------------------------------
    def move(self, conn, iid, target, reason=None):
        """Validated state change + timeline entry. Call inside a transaction."""
        cur, pf = conn.execute("SELECT state, paused_from FROM incident WHERE id=%s FOR UPDATE", (iid,)).fetchone()
        transition(cur, target, pf)  # raises IllegalTransition
        if target == "Paused":
            conn.execute("UPDATE incident SET state='Paused', paused_from=%s, paused_reason=%s WHERE id=%s",
                         (cur, reason, iid))
        else:
            conn.execute("UPDATE incident SET state=%s, paused_from=NULL, paused_reason=NULL WHERE id=%s", (target, iid))
        _timeline(conn, iid, f"{cur} -> {target}", reason=reason)
        if target in NOTIFY:
            conn.execute("INSERT INTO notification (incident_id, kind) VALUES (%s,%s)", (iid, NOTIFY[target]))

    # --- lease helpers -----------------------------------------------------------------------
    def _lease(self, conn, job_id):
        if conn.execute(f"UPDATE job SET heartbeat_at=now() WHERE {GUARD}", (job_id, self.id)).rowcount == 0:
            raise LeaseLost(job_id)

    def _finish(self, conn, job_id, status="done", requeue=False):
        sql = "UPDATE job SET status=%s" + (", holder=NULL, heartbeat_at=now()" if requeue else "") + f" WHERE {GUARD}"
        if conn.execute(sql, (status, job_id, self.id)).rowcount == 0:
            raise LeaseLost(job_id)

    def _start_heartbeat(self, job_id):
        """Heartbeat on its own connection so a long stage cannot look dead (NFR-02)."""
        stop = threading.Event()

        def loop():
            c = None
            while not stop.wait(self.hb_interval):
                try:
                    if c is None:
                        c = self.connect_fn()
                    c.execute(f"UPDATE job SET heartbeat_at=now() WHERE {GUARD}", (job_id, self.id))
                except Exception:
                    log.exception("heartbeat failed")
                    if c is not None:
                        try:
                            c.close()
                        except Exception:
                            pass
                    c = None  # ponytail: a dead heartbeat connection is retried next tick; no escalation
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass

        t = threading.Thread(target=loop, daemon=True)
        t.start()
        return lambda: (stop.set(), t.join(2))

    def _is_down(self, e):
        """PostgreSQL counts as unreachable only if the connection is gone or a fresh SELECT 1 fails."""
        if not isinstance(e, DOWN):
            return False
        c = self.conn
        if c is None or c.closed or c.broken:
            return True
        try:
            c.execute("SELECT 1")
            return False
        except Exception:
            return True

    # --- claim -------------------------------------------------------------------------------
    def claim(self):
        """Returns (job_id, incident_id) or None. SKIP LOCKED + per-org cap, higher verified Priority first."""
        if self.conn is None or self.conn.closed:
            self.conn = self.connect_fn()
        conn = self.conn
        with conn.transaction():
            conn.execute(LOCK)
            conn.execute("UPDATE job SET status='done' WHERE status='queued' AND incident_id IN "
                         "(SELECT id FROM incident WHERE state IN ('Cancelled','Stopped'))")
            own = conn.execute(  # a job this worker already holds (it lost its connection mid-stage)
                "UPDATE job SET heartbeat_at=now() WHERE id=(SELECT id FROM job WHERE holder=%s AND status='running' "
                "ORDER BY id LIMIT 1) RETURNING id, incident_id", (self.id,)).fetchone()
            if own:
                return own
            row = conn.execute(
                f"SELECT j.id, j.incident_id FROM job j JOIN incident i ON i.id=j.incident_id "
                f"WHERE j.status='queued' AND ({CLAIMABLE} OR {MODEL_RESUME}) "
                f"AND (SELECT count(*) FROM job r JOIN incident ri ON ri.id=r.incident_id WHERE r.status='running' "
                f"     AND ri.organization IS NOT DISTINCT FROM i.organization) < %s "
                f"ORDER BY i.verified_priority NULLS LAST, (i.state='Paused') DESC, j.id "
                f"LIMIT 1 FOR UPDATE OF j SKIP LOCKED", (list(TRANSIENT_REASONS), self.resume_delay, ORG_CAP)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE job SET status='running', holder=%s, heartbeat_at=now() WHERE id=%s", (self.id, row[0]))
            return row

    def _maybe_yield(self, iid, job_id):
        """NFR-07: at a checkpoint, yield to a queued incident verified at a strictly higher Priority when the
        org cap is full. The first runner to reach a checkpoint yields; check and yield share one locked transaction."""
        conn = self.conn
        org, prio = conn.execute("SELECT organization, verified_priority FROM incident WHERE id=%s", (iid,)).fetchone()
        with conn.transaction():
            conn.execute(LOCK)
            running = conn.execute(
                "SELECT count(*) FROM job j JOIN incident i ON i.id=j.incident_id WHERE j.status='running' "
                "AND i.organization IS NOT DISTINCT FROM %s", (org,)).fetchone()[0]
            if running < ORG_CAP or not conn.execute(
                    f"SELECT 1 FROM job j JOIN incident i ON i.id=j.incident_id WHERE j.status='queued' AND {CLAIMABLE} "
                    f"AND i.organization IS NOT DISTINCT FROM %s AND i.verified_priority IS NOT NULL "
                    f"AND (%s::text IS NULL OR i.verified_priority < %s) LIMIT 1", (org, prio, prio)).fetchone():
                return False
            self._finish(conn, job_id, "queued", requeue=True)
            self.move(conn, iid, "Paused", "capacity")
            return True

    # --- run ---------------------------------------------------------------------------------
    def _fail(self, iid, job_id, stage, e):
        log.error("stage %s failed for incident %s: %s: %s", stage, iid, type(e).__name__, e)
        with self.conn.transaction():  # ponytail: failed jobs are not retried; escalation policy arrives with T09/T10
            if self.conn.execute(f"UPDATE job SET status='failed' WHERE {GUARD}", (job_id, self.id)).rowcount == 0:
                raise LeaseLost(job_id)
            _timeline(self.conn, iid, f"{stage} failed", stage, "failed", reason=mask(f"{type(e).__name__}: {e}"))

    def run_job(self, job_id, iid):
        conn = self.conn
        state, pf = conn.execute("SELECT state, paused_from FROM incident WHERE id=%s", (iid,)).fetchone()
        with conn.transaction():
            self._lease(conn, job_id)
            if state == "Queued":
                self.move(conn, iid, "Investigating")
            elif state == "Paused":
                self.move(conn, iid, pf)  # resume after waiting for capacity
        state = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
        if state not in PHASES:  # cancelled / stopped / otherwise not ours to work
            self._finish(conn, job_id)
            return
        stages, end = PHASES[state]
        rnd = 1
        if state == "Fixing":
            rnd = 1 + conn.execute("SELECT count(*) FROM checkpoint WHERE incident_id=%s AND stage='test'", (iid,)).fetchone()[0]
            if rnd > 1:
                stages = REWORK
        done = {s for (s,) in conn.execute("SELECT stage FROM checkpoint WHERE incident_id=%s AND round=%s", (iid, rnd))}
        todo = [s for s in stages if s not in done]  # NFR-02: checkpointed stages are skipped
        if not todo:  # every stage saved but the transition never happened
            with conn.transaction():
                self._lease(conn, job_id)
                self.move(conn, iid, end)
                self._finish(conn, job_id)
            return
        for n, stage in enumerate(todo):
            cur = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
            if cur != state:  # cancelled (or otherwise moved) while we worked
                with conn.transaction():
                    _timeline(conn, iid, f"cancelled before {stage}", stage, reason=f"incident is {cur}")
                    self._finish(conn, job_id)
                return
            self._lease(conn, job_id)  # lost lease: abandon before any side effect
            conn.execute("UPDATE incident SET current_stage=%s WHERE id=%s", (stage, iid))
            conn.execute("SELECT 1")  # DB down here -> raises before any side effect starts (NFR-03)
            try:
                result = self.handlers[stage](Ctx(conn, job_id, iid, rnd, stage, self.id)) or {}
                last = n == len(todo) - 1
                with conn.transaction():  # checkpoint, timeline, transition, notification: all or nothing
                    self._lease(conn, job_id)
                    conn.execute("INSERT INTO checkpoint (incident_id, stage, round, result) VALUES (%s,%s,%s,%s) "
                                 "ON CONFLICT DO NOTHING", (iid, stage, rnd, json.dumps(mask(result))))
                    _timeline(conn, iid, stage, stage, summary=mask(result.get("summary")))
                    if last or result.get("end_state"):
                        self.move(conn, iid, result.get("end_state") or end)
                        self._finish(conn, job_id)
                        return
            except LeaseLost:
                raise
            except Paused as e:  # call_model normally paused the incident and notified; release the job, no checkpoint
                with conn.transaction():
                    cur = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
                    if cur in PHASES:  # raised without actually pausing: pause it now so notification and delay apply
                        self.move(conn, iid, "Paused", str(e))
                    # Cancelled/Stopped (or anything else not Paused): nothing to resume, close the job
                    again = cur in PHASES or cur == "Paused"
                    self._finish(conn, job_id, "queued" if again else "done", requeue=again)
                return
            except IllegalTransition as e:
                cur = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
                if cur != state:  # cancelled/stopped mid-stage: not a failure
                    with conn.transaction():
                        _timeline(conn, iid, f"cancelled during {stage}", stage, reason=f"incident is {cur}")
                        self._finish(conn, job_id)
                    return
                self._fail(iid, job_id, stage, e)
                return
            except Exception as e:
                if self._is_down(e):
                    raise
                self._fail(iid, job_id, stage, e)
                return
            try:
                if self._maybe_yield(iid, job_id):
                    return
            except IllegalTransition:  # cancelled between the checkpoint and the yield
                with conn.transaction():
                    _timeline(conn, iid, f"cancelled during {stage}", stage, reason="incident changed before yield")
                    self._finish(conn, job_id)
                return

    def step(self):
        """One unit of work. Returns 'worked', 'idle' or 'paused' (PostgreSQL unreachable; nothing lost)."""
        try:
            job = self.claim()
            if not job:
                return "idle"
            stop = self._start_heartbeat(job[0])
            try:
                self.run_job(*job)
            except LeaseLost:
                log.warning("lease lost on job %s; abandoned", job[0])
            except Exception as e:
                if self._is_down(e):
                    raise
                log.exception("job %s failed", job[0])
                try:
                    with self.conn.transaction():
                        self.conn.execute(f"UPDATE job SET status='failed' WHERE {GUARD}", (job[0], self.id))
                except Exception:
                    pass
            finally:
                stop()
            return "worked"
        except Exception as e:
            if not self._is_down(e):
                raise
            log.warning("PostgreSQL unavailable, pausing: %s", e)
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception:
                    pass
            self.conn = None
            return "paused"

    def run_forever(self, poll=1.0, retry=2.0, sweep_every=15.0, stop=lambda: False):
        last_sweep = 0.0
        while not stop():
            try:
                if self.conn is not None and time.monotonic() - last_sweep > sweep_every:
                    sweep(self.conn)
                    last_sweep = time.monotonic()
                r = self.step()
            except Exception as e:
                if self._is_down(e):
                    self.conn = None
                    r = "paused"
                else:
                    log.exception("worker loop error")
                    r = "paused"
            if r != "worked":
                self.sleep(retry if r == "paused" else poll)
