import json
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from aisre import api
from aisre.lifecycle import checkpoints, fix
from aisre.db import init_schema
from aisre.states import IllegalTransition, TRANSITIONS, transition
from aisre.worker import Worker

ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_checkpoints"  # DATABASE_URL is ignored on purpose
A, B = "a" * 40, "b" * 40
BRANCH = "fix/incident-1-h1"
TOKEN = "ghp_" + "FAKE" * 9  # shaped like a GitHub token; must never reach a table


@pytest.fixture(scope="session")
def dsn():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_checkpoints'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_checkpoints")
    return TEST_URL


@pytest.fixture
def db(dsn):
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
        yield c


class FakeRender:
    def __init__(self):
        self.deploys, self.down, self.calls, self.on_call = [], False, [], None

    def list_deploys(self, service, limit=20, **kw):
        self.calls.append(service)
        if self.on_call:
            self.on_call(len(self.calls))
        if self.down:
            raise OSError("render unreachable")
        return self.deploys


class Rig:
    def __init__(self, dsn):
        self.render, self.tips, self.released, self.release_error = FakeRender(), {}, [], None
        self.dsn = dsn
        self.app = api.create_app(dsn, render=self.render, release=self.release, tip=self.tip)
        self.client = self.app.test_client()

    def tip(self, branch):
        return self.tips[branch]

    def release(self, conn, incident_id, keep_branch):
        assert conn.execute("SELECT 1").fetchone()[0] == 1  # fix.release unpacks tuple rows, so this must not be a dict row
        if self.release_error:
            raise self.release_error
        self.released.append((incident_id, keep_branch))

    def post(self, iid, path, **body):
        return self.client.post(f"/incidents/{iid}/{path}", json=body)


@pytest.fixture
def rig(dsn, db):
    return Rig(dsn)


def mk(db, state, proposed=None, service="svc-1"):
    return db.execute("INSERT INTO incident (symptom, organization, state, proposed_priority, affected_service) "
                      "VALUES ('boom','demo-org',%s,%s,%s) RETURNING id", (state, proposed, service)).fetchone()[0]


def put_tested(db, iid, commit=A, rnd=1, age="1 hour", branch=BRANCH):
    db.execute("INSERT INTO checkpoint (incident_id, stage, round, result, created_at) VALUES (%s,'test',%s,%s, now() - %s::interval)",
               (iid, rnd, json.dumps({"summary": "ok", "commit": commit, "branch": branch}), age))


def at2(db, rig, commit=A):
    """An incident waiting at checkpoint 2 with tested commit `commit`, branch tip at that commit."""
    iid = mk(db, "AwaitingApproval")
    put_tested(db, iid, commit)
    rig.tips[BRANCH] = commit
    return iid


def at1(db, proposed="P2"):
    iid = mk(db, "AwaitingPriority", proposed)
    db.execute("INSERT INTO checkpoint (incident_id, stage, round, result) VALUES (%s,'hypotheses and priority',1,%s)",
               (iid, json.dumps({"outcome": "proposed" if proposed else "inconclusive", "summary": "s"})))
    return iid


def val(db, sql, *a):
    return db.execute(sql, a).fetchone()[0]


def state(db, iid):
    return val(db, "SELECT state FROM incident WHERE id=%s", iid)


def decisions(db, iid):
    return db.execute("SELECT checkpoint, choice, person, reason, commit_shown, keep_branch FROM decision WHERE incident_id=%s ORDER BY id",
                      (iid,)).fetchall()


def moves(db, iid):
    return [r[0] for r in db.execute("SELECT action FROM timeline_entry WHERE incident_id=%s AND action LIKE '%% -> %%' ORDER BY id", (iid,))]


def count(db, table, iid):
    return val(db, f"SELECT count(*) FROM {table} WHERE incident_id=%s", iid)


def untouched(db, iid, st):
    assert state(db, iid) == st and decisions(db, iid) == [] and moves(db, iid) == []


# --- checkpoint 1 (FR-26, FR-17) ----------------------------------------------------------------
def test_accept_uses_proposed_priority_and_queues_fixing(db, rig):
    iid = at1(db, "P2")
    r = rig.post(iid, "checkpoint1", person="ana", choice="accept")
    assert r.status_code == 200 and r.get_json() == {"state": "Fixing", "verified_priority": "P2"}
    assert val(db, "SELECT verified_priority FROM incident WHERE id=%s", iid) == "P2"
    assert val(db, "SELECT count(*) FROM job WHERE incident_id=%s AND status='queued'", iid) == 1
    assert decisions(db, iid) == [(1, "accept", "ana", None, None, None)]
    assert moves(db, iid) == ["AwaitingPriority -> Fixing"]
    assert count(db, "timeline_entry", iid) == 1  # no extra timeline entry per decision


def test_accept_without_proposal_is_400_change_works(db, rig):
    iid = at1(db, None)
    r = rig.post(iid, "checkpoint1", person="ana", choice="accept")
    assert r.status_code == 400 and r.get_json()["field"] == "choice"
    untouched(db, iid, "AwaitingPriority")
    assert count(db, "job", iid) == 0
    r = rig.post(iid, "checkpoint1", person="ana", choice="change", priority="P1", reason="pages are down")
    assert r.status_code == 200 and state(db, iid) == "Fixing"
    assert val(db, "SELECT verified_priority FROM incident WHERE id=%s", iid) == "P1"


def test_change_needs_valid_priority(db, rig):
    iid = at1(db)
    for extra in ({}, {"priority": "P9"}, {"priority": None}, {"priority": 1}):
        r = rig.post(iid, "checkpoint1", person="ana", choice="change", **extra)
        assert r.status_code == 400 and r.get_json()["field"] == "priority"
    untouched(db, iid, "AwaitingPriority")
    assert rig.post(iid, "checkpoint1", person="ana", choice="change", priority="P4").get_json()["verified_priority"] == "P4"
    assert val(db, "SELECT proposed_priority FROM incident WHERE id=%s", iid) == "P2"  # the proposal is kept


@pytest.mark.parametrize("choice", ["noise", "not_fixable"])
def test_noise_and_not_fixable_stop(db, rig, choice):
    iid = at1(db)
    r = rig.post(iid, "checkpoint1", person="ana", choice=choice, reason="just a blip")
    assert r.status_code == 200 and r.get_json() == {"state": "Stopped"}
    assert decisions(db, iid) == [(1, choice, "ana", "just a blip", None, None)]
    assert moves(db, iid) == ["AwaitingPriority -> Stopped"] and count(db, "job", iid) == 0
    assert val(db, "SELECT verified_priority FROM incident WHERE id=%s", iid) is None
    assert rig.post(iid, "checkpoint1", person="ana", choice="accept").status_code == 409  # Stopped is terminal


def test_checkpoint1_errors(db, rig):
    iid = at1(db)
    for body in ({"choice": "accept"}, {"person": "  ", "choice": "accept"}, {"person": "a"}, {"person": "a", "choice": "approve"},
                 {"person": "a", "choice": "accept", "reason": 5}, {"person": 7, "choice": "accept"}):
        r = rig.post(iid, "checkpoint1", **body)
        assert r.status_code == 400 and r.get_json()["field"] and r.get_json()["error"], body
    assert rig.client.post(f"/incidents/{iid}/checkpoint1", data="not json").status_code == 400
    untouched(db, iid, "AwaitingPriority")
    assert rig.post(999999, "checkpoint1", person="a", choice="accept").status_code == 404
    for st in ("Queued", "Investigating", "Fixing", "AwaitingApproval", "Paused"):
        other = mk(db, st)
        assert rig.post(other, "checkpoint1", person="a", choice="noise").status_code == 409
        untouched(db, other, st)


# --- checkpoint 2: approve (FR-12, FR-13, NFR-17, AC-11) ------------------------------------------
def test_approve_records_exact_commit_and_releases_keeping_branch(db, rig):
    iid = at2(db, rig)
    r = rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=A, reason="looks right")
    assert r.status_code == 200 and r.get_json() == {"state": "FixApproved", "branch": BRANCH, "commit": A}
    assert decisions(db, iid) == [(2, "approve", "ana", "looks right", A, True)]
    assert moves(db, iid) == ["AwaitingApproval -> FixApproved"] and count(db, "timeline_entry", iid) == 1
    assert rig.released == [(iid, True)]
    assert rig.render.calls  # the Render deploy list was consulted
    assert rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=A).status_code == 409  # not twice
    assert len(decisions(db, iid)) == 1


def test_approve_needs_a_commit(db, rig):
    iid = at2(db, rig)
    for c in ({}, {"commit": ""}, {"commit": 5}, {"commit": "not-a-sha"}, {"commit": "abc"}):
        r = rig.post(iid, "checkpoint2", person="ana", choice="approve", **c)
        assert r.status_code == 400 and r.get_json()["field"] == "commit"
    untouched(db, iid, "AwaitingApproval")


def test_older_commit_is_refused_and_new_one_shown(db, rig):
    """AC-11: a rework commit lands while the older commit is on screen."""
    iid = at2(db, rig, A)
    put_tested(db, iid, B, rnd=2, age="1 minute")  # the rework round's tested commit
    rig.tips[BRANCH] = B
    r = rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["current_commit"] == B and r.get_json()["error"]
    untouched(db, iid, "AwaitingApproval")
    assert rig.released == []
    ok = rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=B)
    assert ok.status_code == 200 and decisions(db, iid)[0][4] == B and ok.get_json()["commit"] == B


def test_approve_wrong_state_is_409(db, rig):
    for st in ("Queued", "Fixing", "FixApproved", "Cancelled", "Paused"):
        iid = mk(db, st)
        assert rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A).status_code == 409
        untouched(db, iid, st)
    assert rig.post(999999, "checkpoint2", person="a", choice="approve", commit=A).status_code == 404


def test_void_stale_branch(db, rig):
    iid = at2(db, rig, A)
    rig.tips[BRANCH] = B  # a rework commit landed on the branch after the checkpoint
    r = rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["current_commit"] == B and "stale" in r.get_json()["void"]
    untouched(db, iid, "AwaitingApproval")
    assert rig.released == []


def test_void_new_evidence(db, rig):
    iid = at2(db, rig)
    db.execute("INSERT INTO evidence_item (incident_id, source, body, queried_at) VALUES (%s,'render_logs','old', now() - interval '2 hours')", (iid,))
    assert rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A).status_code == 200  # older evidence does not void
    iid = at2(db, rig)
    db.execute("INSERT INTO evidence_item (incident_id, source, body) VALUES (%s,'render_logs','new')", (iid,))
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["current_commit"] == A and "evidence" in r.get_json()["void"]
    untouched(db, iid, "AwaitingApproval")


@pytest.mark.parametrize("shape", ["nested", "flat"])
def test_void_new_render_deploy(db, rig, shape):
    iid = at2(db, rig)
    new = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    wrap = (lambda d: {"deploy": d, "cursor": "x"}) if shape == "nested" else (lambda d: d)
    rig.render.deploys = [wrap({"id": "dep-1", "createdAt": old})]
    assert rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A).status_code == 200  # an older deploy is fine
    iid = at2(db, rig)
    rig.render.deploys = [wrap({"id": "dep-2", "createdAt": new}), wrap({"id": "dep-1", "createdAt": old})]
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and "deployed" in r.get_json()["void"] and r.get_json()["current_commit"] == A
    untouched(db, iid, "AwaitingApproval")
    assert rig.render.calls[-1] == "svc-1"  # the incident's service


@pytest.mark.parametrize("breakage", ["down", "garbage", "no_tip"])
def test_unverifiable_approval_is_refused_not_approved_blindly(db, rig, breakage):
    iid = at2(db, rig)
    if breakage == "down":
        rig.render.down = True
    elif breakage == "garbage":
        rig.render.deploys = [{"deploy": {"createdAt": "yesterday-ish"}}]
    else:
        rig.tips.clear()
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["void"] and r.get_json()["current_commit"] == A
    untouched(db, iid, "AwaitingApproval")
    assert rig.released == []


def test_no_service_means_deploys_cannot_be_checked(db, rig, monkeypatch):
    monkeypatch.delenv("AISRE_RENDER_SERVICE_ID", raising=False)
    iid = mk(db, "AwaitingApproval", service=None)
    put_tested(db, iid)
    rig.tips[BRANCH] = A
    app = api.create_app(rig.dsn, tip=rig.tip, release=rig.release)  # the real Ports.deploys: nothing to ask Render about
    r = app.test_client().post(f"/incidents/{iid}/checkpoint2", json={"person": "a", "choice": "approve", "commit": A})
    assert r.status_code == 409 and "Render" in r.get_json()["void"]


# --- checkpoint 2: reject (FR-18, AC-12) ----------------------------------------------------------
@pytest.mark.parametrize("keep", [True, False])
def test_reject_releases_sandbox_and_never_returns_to_hypotheses(db, rig, keep):
    iid = at2(db, rig)
    db.execute("INSERT INTO evidence_item (incident_id, source, body, queried_at) VALUES (%s,'x','b', now() - interval '2 hours')", (iid,))
    h = db.execute("INSERT INTO hypothesis (incident_id, statement, supporting, status, rank) VALUES (%s,'h',ARRAY[1],'confirmed',1) RETURNING id", (iid,)).fetchone()[0]
    jobs = count(db, "job", iid)
    r = rig.post(iid, "checkpoint2", person="ana", choice="reject", reason="wrong approach", keep_branch=keep)
    assert r.status_code == 200 and r.get_json() == {"state": "FixRejected"}
    assert rig.released == [(iid, keep)]
    assert decisions(db, iid) == [(2, "reject", "ana", "wrong approach", None, keep)]
    assert moves(db, iid) == ["AwaitingApproval -> FixRejected"]
    assert count(db, "job", iid) == jobs  # nothing queued: no rework, no new investigation
    assert val(db, "SELECT status FROM hypothesis WHERE id=%s", h) == "confirmed"
    assert TRANSITIONS["FixRejected"] == {"Recovered"}
    for target in ("Investigating", "Queued", "AwaitingPriority", "Fixing"):
        with pytest.raises(IllegalTransition):
            transition("FixRejected", target)
    for path, body in (("checkpoint2", {"choice": "request_changes", "reason": "r"}), ("checkpoint1", {"choice": "accept"}),
                       ("cancel", {"reason": "r", "keep_branch": True})):
        assert rig.post(iid, path, person="a", **body).status_code == 409
    assert state(db, iid) == "FixRejected"


def test_reject_needs_reason_and_keep_branch(db, rig):
    iid = at2(db, rig)
    for body, field in (({"keep_branch": True}, "reason"), ({"reason": " ", "keep_branch": True}, "reason"),
                        ({"reason": "no"}, "keep_branch"), ({"reason": "no", "keep_branch": "yes"}, "keep_branch")):
        r = rig.post(iid, "checkpoint2", person="a", choice="reject", **body)
        assert r.status_code == 400 and r.get_json()["field"] == field
    untouched(db, iid, "AwaitingApproval")
    assert rig.released == []


def test_release_failure_keeps_the_decision_and_is_reported(db, rig):
    rig.release_error = RuntimeError("docker is gone " + TOKEN)
    iid = at2(db, rig)
    r = rig.post(iid, "checkpoint2", person="a", choice="reject", reason="no", keep_branch=True)
    assert r.status_code == 200 and state(db, iid) == "FixRejected" and TOKEN not in json.dumps(r.get_json())
    assert "docker is gone" in r.get_json()["release_error"]
    row = db.execute("SELECT status, reason FROM timeline_entry WHERE incident_id=%s AND action='sandbox release failed'", (iid,)).fetchone()
    assert row[0] == "failed" and TOKEN not in row[1]
    assert len(decisions(db, iid)) == 1


def test_real_release_is_a_noop_without_a_sandbox(db, rig):
    app = api.create_app(rig.dsn, render=rig.render, tip=rig.tip)  # no fake release: the real aisre.lifecycle.fix.release
    iid = at2(db, rig)
    r = app.test_client().post(f"/incidents/{iid}/checkpoint2", json={"person": "a", "choice": "reject", "reason": "no", "keep_branch": False})
    assert r.status_code == 200 and "release_error" not in r.get_json() and state(db, iid) == "FixRejected"


# --- checkpoint 2: request changes (FR-12) --------------------------------------------------------
def test_request_changes_queues_a_rework_round_the_worker_runs(db, rig, dsn):
    iid = at2(db, rig, A)
    assert rig.post(iid, "checkpoint2", person="a", choice="request_changes").status_code == 400
    r = rig.post(iid, "checkpoint2", person="ana", choice="request_changes", reason="also handle empty carts")
    assert r.status_code == 200 and r.get_json() == {"state": "Fixing"}
    assert state(db, iid) == "Fixing" and moves(db, iid) == ["AwaitingApproval -> Fixing"]
    assert val(db, "SELECT count(*) FROM job WHERE incident_id=%s AND status='queued'", iid) == 1
    assert decisions(db, iid) == [(2, "request_changes", "ana", "also handle empty carts", None, None)]
    assert rig.released == []  # the rework needs its Sandbox
    seen = {}

    def rework(ctx):  # T10 reads the latest checkpoint-2 decision's reason as the rework comment
        seen["round"] = ctx.round
        seen["comment"] = ctx.conn.execute("SELECT reason FROM decision WHERE incident_id=%s AND checkpoint=2 ORDER BY id DESC LIMIT 1", (ctx.incident_id,)).fetchone()[0]
        return {"summary": "reworked"}

    def test_stage(ctx):
        rig.tips[BRANCH] = B
        return {"summary": "tested", "commit": B, "branch": BRANCH}

    w = Worker(lambda: psycopg.connect(dsn, autocommit=True), {"rework": rework, "test": test_stage}, worker_id="w", sleep=lambda s: None)
    assert w.step() == "worked"
    assert seen == {"round": 2, "comment": "also handle empty carts"}
    assert state(db, iid) == "AwaitingApproval"
    # AC-11 end to end: the engineer still has the old commit on screen
    r = rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["current_commit"] == B
    assert rig.post(iid, "checkpoint2", person="ana", choice="approve", commit=B).status_code == 200
    assert decisions(db, iid)[-1][4] == B


# --- cancel (FR-15, AC-13) ------------------------------------------------------------------------
@pytest.mark.parametrize("keep", [True, False])
def test_cancel_mid_investigation_stops_work_and_cannot_resume(db, rig, dsn, keep):
    iid = db.execute("INSERT INTO incident (symptom, organization, state) VALUES ('boom','demo-org','Queued') RETURNING id").fetchone()[0]
    db.execute("INSERT INTO job (incident_id) VALUES (%s)", (iid,))
    ran = []

    def gather(ctx):
        ran.append("gather")
        r = rig.post(iid, "cancel", person="ana", reason="false alarm " + TOKEN, keep_branch=keep)
        assert r.status_code == 200 and r.get_json() == {"state": "Cancelled"}
        return {"summary": "gathered"}

    def hyp(ctx):
        ran.append("hypotheses")
        return {"summary": "never"}

    w = Worker(lambda: psycopg.connect(dsn, autocommit=True), {"gather evidence": gather, "hypotheses and priority": hyp},
               worker_id="w", sleep=lambda s: None)
    assert w.step() == "worked"
    assert ran == ["gather"] and state(db, iid) == "Cancelled"  # the second stage never ran
    assert val(db, "SELECT status FROM job WHERE incident_id=%s", iid) == "done"
    assert rig.released == [(iid, keep)]
    d = decisions(db, iid)
    assert len(d) == 1 and d[0][:3] == (None, "cancel", "ana") and d[0][5] is keep and TOKEN not in d[0][3]
    assert moves(db, iid) == ["Queued -> Investigating", "Investigating -> Cancelled"]
    # a job queued for it later is closed by the worker's claim; nothing resumes it
    db.execute("INSERT INTO job (incident_id) VALUES (%s)", (iid,))
    assert w.claim() is None
    assert val(db, "SELECT count(*) FROM job WHERE incident_id=%s AND status<>'done'", iid) == 0
    for target in ("Queued", "Investigating", "Fixing", "AwaitingPriority"):
        with pytest.raises(IllegalTransition):
            transition("Cancelled", target)
    assert rig.post(iid, "cancel", person="a", reason="again", keep_branch=keep).status_code == 409
    assert rig.post(iid, "checkpoint1", person="a", choice="accept").status_code == 409
    assert rig.post(iid, "recovered", person="a").status_code == 409
    assert state(db, iid) == "Cancelled" and len(decisions(db, iid)) == 1


@pytest.mark.parametrize("st", ["Queued", "Investigating", "AwaitingPriority", "Fixing", "AwaitingApproval", "Inconclusive", "Paused"])
def test_cancel_allowed_states(db, rig, st):
    iid = mk(db, st)
    r = rig.post(iid, "cancel", person="a", reason="why", keep_branch=False)
    assert r.status_code == 200 and state(db, iid) == "Cancelled"
    assert moves(db, iid) == [f"{st} -> Cancelled"] and rig.released == [(iid, False)]
    assert val(db, "SELECT paused_reason FROM incident WHERE id=%s", iid) is None


@pytest.mark.parametrize("st", ["Stopped", "FixApproved", "FixRejected", "Recovered", "Cancelled"])
def test_cancel_refused_states(db, rig, st):
    iid = mk(db, st)
    assert rig.post(iid, "cancel", person="a", reason="why", keep_branch=True).status_code == 409
    untouched(db, iid, st)
    assert rig.released == []


def test_cancel_input_errors(db, rig):
    iid = mk(db, "Fixing")
    for body, field in (({"reason": "r", "keep_branch": True}, "person"), ({"person": "a", "keep_branch": True}, "reason"),
                        ({"person": "a", "reason": "r"}, "keep_branch"), ({"person": "a", "reason": "r", "keep_branch": 1}, "keep_branch")):
        r = rig.client.post(f"/incidents/{iid}/cancel", json=body)
        assert r.status_code == 400 and r.get_json()["field"] == field
    untouched(db, iid, "Fixing")
    assert rig.post(999999, "cancel", person="a", reason="r", keep_branch=True).status_code == 404


# --- mark recovered (FR-19) -----------------------------------------------------------------------
@pytest.mark.parametrize("st", ["FixApproved", "FixRejected", "Inconclusive"])
def test_recovered_allowed(db, rig, st):
    iid = mk(db, st)
    r = rig.post(iid, "recovered", person="ana")
    assert r.status_code == 200 and r.get_json() == {"state": "Recovered"} and state(db, iid) == "Recovered"
    assert decisions(db, iid) == [(None, "recovered", "ana", None, None, None)]
    assert moves(db, iid) == [f"{st} -> Recovered"] and count(db, "timeline_entry", iid) == 1
    assert rig.post(iid, "recovered", person="ana").status_code == 409


@pytest.mark.parametrize("st", ["Queued", "Investigating", "AwaitingPriority", "Fixing", "AwaitingApproval", "Stopped", "Recovered",
                                "Cancelled", "Paused"])
def test_recovered_refused(db, rig, st):
    iid = mk(db, st)
    assert rig.post(iid, "recovered", person="ana").status_code == 409
    untouched(db, iid, st)


def test_recovered_needs_person_and_alias(db, rig):
    iid = mk(db, "FixApproved")
    assert rig.post(iid, "recovered").status_code == 400 and state(db, iid) == "FixApproved"
    assert rig.post(iid, "mark-recovered", person="a").status_code == 200  # SPEC's API table spelling
    assert rig.post(999999, "recovered", person="a").status_code == 404


# --- masking (NFR-08) -----------------------------------------------------------------------------
def test_free_text_is_masked_before_storage(db, rig):
    secret = f"leaked {TOKEN} in the log"
    i1 = at1(db)
    assert rig.post(i1, "checkpoint1", person=f"ana {TOKEN}", choice="noise", reason=secret).status_code == 200
    i2 = at2(db, rig)
    assert rig.post(i2, "checkpoint2", person="a", choice="request_changes", reason=secret).status_code == 200
    i3 = mk(db, "Fixing")
    assert rig.post(i3, "cancel", person="a", reason=secret, keep_branch=True).status_code == 200
    i4 = at2(db, rig)
    assert rig.post(i4, "checkpoint2", person="a", choice="reject", reason=secret, keep_branch=True).status_code == 200
    i5 = at2(db, rig)
    assert rig.post(i5, "checkpoint2", person="a", choice="approve", commit=A, reason=secret).status_code == 200
    dump = json.dumps([db.execute(f"SELECT * FROM {t}").fetchall() for t in ("decision", "timeline_entry")], default=str)
    assert TOKEN not in dump and "FAKEFAKE" not in dump
    assert "leaked" in dump  # the surrounding text survives


# --- GET checkpoint, measures, export -------------------------------------------------------------
def test_get_checkpoint_payloads(db, rig):
    i1 = at1(db, "P3")
    d = rig.client.get(f"/incidents/{i1}/checkpoint").get_json()
    assert d["checkpoint"] == 1 and d["proposed_priority"] == "P3" and d["outcome"] == "proposed"
    assert rig.client.get(f"/incidents/{at1(db, None)}/checkpoint").get_json()["proposed_priority"] is None
    i2 = at2(db, rig)
    d = rig.client.get(f"/incidents/{i2}/checkpoint").get_json()
    assert d["checkpoint"] == 2 and d["tested_commit"] == A and d["branch"] == BRANCH and d["void"] is None
    rig.tips[BRANCH] = B
    d = rig.client.get(f"/incidents/{i2}/checkpoint").get_json()
    assert d["void"] and d["current_commit"] == B and d["tested_commit"] == A
    assert rig.client.get(f"/incidents/{mk(db, 'Fixing')}/checkpoint").get_json() == {"checkpoint": None}
    assert rig.client.get("/incidents/999999/checkpoint").status_code == 404


def test_measures_and_timeline_export(db, rig):
    iid = at2(db, rig)
    rig.post(iid, "checkpoint2", person="ana " + TOKEN, choice="approve", commit=A, reason="ok " + TOKEN)
    m = rig.client.get(f"/incidents/{iid}/measures")
    assert m.status_code == 200 and m.get_json()["state"] == "FixApproved" and "waiting_seconds" in m.get_json()
    e = rig.client.get(f"/incidents/{iid}/timeline/export")
    assert e.status_code == 200 and "attachment" in e.headers["Content-Disposition"]
    entries = e.get_json()["entries"]
    assert [x["action"] for x in entries] == ["AwaitingApproval -> FixApproved", "approve"]  # timeline + merged decision, once each
    assert TOKEN not in e.get_data(as_text=True)
    for path in ("measures", "timeline/export"):
        assert rig.client.get(f"/incidents/999999/{path}").status_code == 404


def test_measures_token_cap(db, rig, monkeypatch):
    from aisre.model import TOKEN_CAP_DEFAULT
    iid = mk(db, "Fixing")
    monkeypatch.delenv("AISRE_TOKEN_CAP", raising=False)
    assert rig.client.get(f"/incidents/{iid}/measures").get_json()["token_cap"] == TOKEN_CAP_DEFAULT
    monkeypatch.setenv("AISRE_TOKEN_CAP", "1234")
    assert rig.client.get(f"/incidents/{iid}/measures").get_json()["token_cap"] == 1234


# --- review round: locks, re-checks, input edges --------------------------------------------------
def test_cancel_waits_for_the_push_guards_advisory_lock(db, rig, dsn):
    iid = mk(db, "Fixing")
    holder = psycopg.connect(dsn, autocommit=True)
    out = {}
    try:
        with holder.transaction():
            fix._lock(holder, iid)  # what fix.test() holds between its state check and the push
            t = threading.Thread(target=lambda: out.update(r=rig.app.test_client().post(
                f"/incidents/{iid}/cancel", json={"person": "a", "reason": "r", "keep_branch": True})))
            t.start()
            time.sleep(0.7)
            assert t.is_alive() and state(db, iid) == "Fixing"  # blocked, nothing committed
        t.join(10)
    finally:
        holder.close()
    assert out["r"].status_code == 200 and state(db, iid) == "Cancelled"


@pytest.mark.parametrize("other", ["approve", "cancel"])
def test_racing_decisions_exactly_one_wins(db, rig, other):
    iid = at2(db, rig)
    bodies = [("checkpoint2", {"person": "a", "choice": "approve", "commit": A}),
              ("checkpoint2", {"person": "b", "choice": "approve", "commit": A}) if other == "approve"
              else ("cancel", {"person": "b", "reason": "r", "keep_branch": True})]
    codes, gate = [], threading.Barrier(2)

    def go(path, body):
        c = rig.app.test_client()
        gate.wait()
        codes.append(c.post(f"/incidents/{iid}/{path}", json=body).status_code)

    ts = [threading.Thread(target=go, args=b) for b in bodies]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sorted(codes) == [200, 409]
    assert len(decisions(db, iid)) == 1 and len(moves(db, iid)) == 1
    assert state(db, iid) in ("FixApproved", "Cancelled")


def test_phase2_catches_evidence_injected_after_the_checks(db, rig):
    iid = at2(db, rig)

    def inject(n):  # the second (pre-lock) Render poll returns, then evidence lands before the locked re-check
        if n == 2:
            db.execute("INSERT INTO evidence_item (incident_id, source, body) VALUES (%s,'render_logs','late')", (iid,))

    rig.render.on_call = inject
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and "changed while" in r.get_json()["error"] and r.get_json()["current_commit"] == A
    untouched(db, iid, "AwaitingApproval")
    assert rig.released == []


def test_phase2_catches_a_tip_change_under_the_lock(db, rig):
    iid = at2(db, rig)
    calls = []
    rig.tip = lambda branch: (calls.append(1), A if len(calls) == 1 else B)[1]  # the push lands after the first read
    app = api.create_app(rig.dsn, render=rig.render, release=rig.release, tip=rig.tip)
    r = app.test_client().post(f"/incidents/{iid}/checkpoint2", json={"person": "a", "choice": "approve", "commit": A})
    assert r.status_code == 409 and r.get_json()["current_commit"] == B and len(calls) == 2
    untouched(db, iid, "AwaitingApproval")


def test_phase2_catches_a_rework_checkpoint(db, rig):
    iid = at2(db, rig)
    rig.render.on_call = lambda n: put_tested(db, iid, B, rnd=2, age="0 seconds") if n == 2 else None
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and r.get_json()["current_commit"] == B
    untouched(db, iid, "AwaitingApproval")


def test_deploy_without_timezone_fails_closed(db, rig):
    iid = at2(db, rig)
    rig.render.deploys = [{"deploy": {"createdAt": "2020-01-01T00:00:00"}}]
    r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=A)
    assert r.status_code == 409 and "Render" in r.get_json()["void"]
    untouched(db, iid, "AwaitingApproval")


def test_default_tip_reads_the_local_branch_and_fails_closed(monkeypatch):
    monkeypatch.setenv("AISRE_REPO_CLONE", "/clone")
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw.get("timeout")))
        if out[0] is None:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0, out[0], "")

    monkeypatch.setattr(checkpoints.subprocess, "run", run)
    ports = checkpoints.Ports(None)
    out = [B + "\n"]
    assert ports.tip(BRANCH) == B
    assert calls[0] == (["git", "-C", "/clone", "rev-parse", "--verify", "-q", f"refs/heads/{BRANCH}"], 10)
    for bad in ("", None, "abc123", B + "0", "g" * 40):  # missing branch, git failure, not exactly 40 hex
        out = [bad]
        with pytest.raises(Exception):
            ports.tip(BRANCH)
    with pytest.raises(ValueError):
        ports.tip("main")  # not a Fix branch: never sent to git
    assert len(calls) == 6


def test_checkpoints_and_fix_use_the_same_advisory_key(db):
    seen = []

    class Spy:
        def execute(self, sql, args=()):
            seen.append((sql, args))
            return self

        def fetchone(self):
            return None

    with pytest.raises(checkpoints.Refusal):
        checkpoints._lock(Spy(), 7)  # takes the advisory lock, then finds no incident
    fix._lock(Spy(), 7)
    assert len(seen) == 3 and seen[0] == seen[2] and "pg_advisory_xact_lock" in seen[0][0]  # same SQL and same key


def test_release_failure_with_a_failing_timeline_insert_is_still_200(db, rig):
    iid = at2(db, rig)
    rig.release_error = RuntimeError("docker gone")
    # make the failure-entry insert fail: the trigger refuses INSERT for this incident only
    db.execute("CREATE FUNCTION no_fail_rows() RETURNS trigger AS $$ BEGIN IF NEW.action='sandbox release failed' THEN "
               "RAISE EXCEPTION 'boom'; END IF; RETURN NEW; END $$ LANGUAGE plpgsql")
    db.execute("CREATE TRIGGER t_nofail BEFORE INSERT ON timeline_entry FOR EACH ROW EXECUTE FUNCTION no_fail_rows()")
    r = rig.post(iid, "checkpoint2", person="a", choice="reject", reason="r", keep_branch=True)
    assert r.status_code == 200 and "docker gone" in r.get_json()["release_error"] and state(db, iid) == "FixRejected"


def test_token_cap_non_numeric_falls_back(db, rig, monkeypatch):
    from aisre.model import TOKEN_CAP_DEFAULT
    iid = mk(db, "Fixing")
    monkeypatch.setenv("AISRE_TOKEN_CAP", "lots")
    r = rig.client.get(f"/incidents/{iid}/measures")
    assert r.status_code == 200 and r.get_json()["token_cap"] == TOKEN_CAP_DEFAULT


def test_commit_must_be_40_hex(db, rig):
    iid = at2(db, rig)
    for c in (A[:39], A[:7], A + "a", "g" * 40):
        r = rig.post(iid, "checkpoint2", person="a", choice="approve", commit=c)
        assert r.status_code == 400 and r.get_json()["field"] == "commit" and "40-character" in r.get_json()["error"]
    untouched(db, iid, "AwaitingApproval")


def test_get_checkpoint_without_tested_commit_is_200_void(db, rig):
    iid = mk(db, "AwaitingApproval")
    r = rig.client.get(f"/incidents/{iid}/checkpoint")
    assert r.status_code == 200 and r.get_json()["checkpoint"] == 2 and r.get_json()["void"] and r.get_json()["tested_commit"] is None


def test_lone_surrogates_are_400(db, rig):
    iid = at1(db)
    for body in ('{"person": "a\\ud800", "choice": "noise"}', '{"person": "a", "choice": "noise", "reason": "\\udfff"}'):
        r = rig.client.post(f"/incidents/{iid}/checkpoint1", data=body, content_type="application/json")
        assert r.status_code == 400 and r.get_json()["field"] in ("person", "reason")
    untouched(db, iid, "AwaitingPriority")


def test_oversized_body_is_413(db, rig):
    iid = at1(db)
    r = rig.client.post(f"/incidents/{iid}/checkpoint1", data=json.dumps({"person": "a", "choice": "noise", "reason": "x" * 70000}),
                        content_type="application/json")
    assert r.status_code == 413
    untouched(db, iid, "AwaitingPriority")
