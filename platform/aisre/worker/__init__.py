"""Worker: claims jobs, runs FR-01 stages, checkpoints after each (NFR-02), pauses when PostgreSQL is down (NFR-03).

Stage handlers are plain callables: handlers[stage](ctx) -> dict. The dict may carry
"summary" (free text, masked before storing) and "end_state" (state to enter after the last stage).
"""
import json
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg

from aisre.db import connect
from aisre.masking import mask
from aisre.states import transition

ORG_CAP = 2    # NFR-18: active incidents per organization
TEST_CAP = 2   # NFR-18: parallel hypothesis tests per incident
STALE_SECONDS = 60
INVESTIGATE = ["gather evidence", "hypotheses and priority"]   # then checkpoint 1
FIX = ["reproduce", "write fix", "test"]                       # then checkpoint 2
REWORK = ["rework", "test"]
PHASES = {"Investigating": (INVESTIGATE, "AwaitingPriority"), "Fixing": (FIX, "AwaitingApproval")}
NOTIFY = {"AwaitingPriority": "checkpoint_waiting", "AwaitingApproval": "checkpoint_waiting",
          "Inconclusive": "inconclusive", "Paused": "paused"}
CLAIMABLE = "(i.state IN ('Queued','Investigating','Fixing') OR (i.state='Paused' AND i.paused_reason='capacity'))"
DOWN = (psycopg.OperationalError, psycopg.InterfaceError)
LOCK = "SELECT pg_advisory_xact_lock(80080)"
# ponytail: one global advisory lock serializes claims; fine for one organization, revisit past ~dozens of workers.


class Ctx:
    def __init__(self, conn, job_id, incident_id, round_):
        self.conn, self.job_id, self.incident_id, self.round = conn, job_id, incident_id, round_

    def heartbeat(self):
        self.conn.execute("UPDATE job SET heartbeat_at=now() WHERE id=%s", (self.job_id,))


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
    def __init__(self, connect_fn=connect, handlers=None, worker_id=None, sleep=time.sleep):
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

    # --- claim -------------------------------------------------------------------------------
    def claim(self):
        """Returns (job_id, incident_id) or None. SKIP LOCKED + per-org cap, higher verified Priority first."""
        if self.conn is None or self.conn.closed:
            self.conn = self.connect_fn()
        conn = self.conn
        with conn.transaction():
            conn.execute(LOCK)
            own = conn.execute(  # a job this worker already holds (it lost its connection mid-stage)
                "UPDATE job SET heartbeat_at=now() WHERE id=(SELECT id FROM job WHERE holder=%s AND status='running' "
                "ORDER BY id LIMIT 1) RETURNING id, incident_id", (self.id,)).fetchone()
            if own:
                return own
            row = conn.execute(
                f"SELECT j.id, j.incident_id FROM job j JOIN incident i ON i.id=j.incident_id "
                f"WHERE j.status='queued' AND {CLAIMABLE} "
                f"AND (SELECT count(*) FROM job r JOIN incident ri ON ri.id=r.incident_id WHERE r.status='running' "
                f"     AND ri.organization IS NOT DISTINCT FROM i.organization) < %s "
                f"ORDER BY i.verified_priority NULLS LAST, (i.state='Paused') DESC, j.id "
                f"LIMIT 1 FOR UPDATE OF j SKIP LOCKED", (ORG_CAP,)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE job SET status='running', holder=%s, heartbeat_at=now() WHERE id=%s", (self.id, row[0]))
            return row

    def _should_yield(self, iid):
        """NFR-07: at a checkpoint, a lower-Priority running incident makes room for a verified higher one."""
        conn = self.conn
        org, prio = conn.execute("SELECT organization, verified_priority FROM incident WHERE id=%s", (iid,)).fetchone()
        with conn.transaction():
            conn.execute(LOCK)
            running = conn.execute(
                "SELECT j.incident_id FROM job j JOIN incident i ON i.id=j.incident_id WHERE j.status='running' "
                "AND i.organization IS NOT DISTINCT FROM %s ORDER BY i.verified_priority DESC NULLS FIRST, i.id DESC",
                (org,)).fetchall()
            if len(running) < ORG_CAP or running[0][0] != iid:  # only the lowest-Priority runner yields
                return False
            return bool(conn.execute(
                f"SELECT 1 FROM job j JOIN incident i ON i.id=j.incident_id WHERE j.status='queued' AND {CLAIMABLE} "
                f"AND i.organization IS NOT DISTINCT FROM %s AND i.verified_priority IS NOT NULL "
                f"AND (%s::text IS NULL OR i.verified_priority < %s) LIMIT 1", (org, prio, prio)).fetchone())

    # --- run ---------------------------------------------------------------------------------
    def run_job(self, job_id, iid):
        conn = self.conn
        state, pf, reason = conn.execute("SELECT state, paused_from, paused_reason FROM incident WHERE id=%s", (iid,)).fetchone()
        with conn.transaction():
            if state == "Queued":
                self.move(conn, iid, "Investigating")
            elif state == "Paused":
                self.move(conn, iid, pf)  # resume after waiting for capacity
        state = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
        stages, end = PHASES[state]
        rnd = 1
        if state == "Fixing":
            rnd = 1 + conn.execute("SELECT count(*) FROM checkpoint WHERE incident_id=%s AND stage='test'", (iid,)).fetchone()[0]
            if rnd > 1:
                stages = REWORK
        done = {s for (s,) in conn.execute("SELECT stage FROM checkpoint WHERE incident_id=%s AND round=%s", (iid, rnd))}
        todo = [s for s in stages if s not in done]  # NFR-02: checkpointed stages are skipped
        for n, stage in enumerate(todo):
            cur = conn.execute("SELECT state FROM incident WHERE id=%s", (iid,)).fetchone()[0]
            if cur != state:  # cancelled (or otherwise moved) while we worked
                conn.execute("UPDATE job SET status='done' WHERE id=%s", (job_id,))
                return
            conn.execute("UPDATE incident SET current_stage=%s WHERE id=%s", (stage, iid))
            conn.execute("UPDATE job SET heartbeat_at=now() WHERE id=%s", (job_id,))
            conn.execute("SELECT 1")  # DB down here -> raises before any side effect starts (NFR-03)
            try:
                result = self.handlers[stage](Ctx(conn, job_id, iid, rnd)) or {}
                last = n == len(todo) - 1
                with conn.transaction():  # checkpoint, timeline, transition, notification: all or nothing
                    summary = mask(result.get("summary"))
                    conn.execute("INSERT INTO checkpoint (incident_id, stage, round, result) VALUES (%s,%s,%s,%s) "
                                 "ON CONFLICT DO NOTHING", (iid, stage, rnd, json.dumps(mask(result))))
                    _timeline(conn, iid, stage, stage, summary=summary)
                    if last or result.get("end_state"):
                        self.move(conn, iid, result.get("end_state") or end)
                        conn.execute("UPDATE job SET status='done' WHERE id=%s", (job_id,))
                        return
            except DOWN:
                raise
            except Exception as e:  # ponytail: failed jobs are not retried; escalation policy arrives with T09/T10
                with conn.transaction():
                    conn.execute("UPDATE job SET status='failed' WHERE id=%s", (job_id,))
                    _timeline(conn, iid, f"{stage} failed", stage, "failed", reason=mask(f"{type(e).__name__}: {e}"))
                return
            if self._should_yield(iid):
                with conn.transaction():
                    self.move(conn, iid, "Paused", "capacity")
                    conn.execute("UPDATE job SET status='queued', holder=NULL WHERE id=%s", (job_id,))
                return

    def step(self):
        """One unit of work. Returns 'worked', 'idle' or 'paused' (PostgreSQL unreachable; nothing lost)."""
        try:
            job = self.claim()
            if not job:
                return "idle"
            self.run_job(*job)
            return "worked"
        except DOWN:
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
            if self.conn is not None and time.monotonic() - last_sweep > sweep_every:
                try:
                    sweep(self.conn)
                    last_sweep = time.monotonic()
                except DOWN:
                    self.conn = None
            r = self.step()
            if r != "worked":
                self.sleep(retry if r == "paused" else poll)
