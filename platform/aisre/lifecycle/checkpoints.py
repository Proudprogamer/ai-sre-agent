"""Checkpoint decisions (FR-12, FR-13, FR-15, FR-18, FR-19, FR-26, NFR-17, NFR-21).

Every decision is one `decision` row plus the state change as a "<from> -> <to>" timeline entry (aisre.observability rebuilds
the timings from those). Free text is masked before it is stored. The platform never merges, deploys or changes Render:
approval only records the decision and shows the branch and commit.

Side effects outside PostgreSQL go through `Ports` so tests can fake them: the read-only Render deploy list (NFR-17), the
Fix branch tip, and the Sandbox release (fix.release, NFR-21).
"""
import logging
import os
import re
import subprocess
from datetime import datetime

from aisre.masking import mask_text
from aisre.states import IllegalTransition, transition

LEVELS = ("P1", "P2", "P3", "P4")
CHOICES1 = ("accept", "change", "noise", "not_fixable")
CHOICES2 = ("approve", "reject", "request_changes")
SHA = re.compile(r"[0-9a-f]{40}")
BRANCH = re.compile(r"fix/[A-Za-z0-9._/-]+")
log = logging.getLogger("aisre.checkpoints")
RECOVERABLE = ("FixApproved", "FixRejected", "Inconclusive")


class Refusal(Exception):
    """A refused request: 400 (bad input, with `field`), 404 or 409 (state / void approval, may carry current_commit)."""

    def __init__(self, status, error, field=None, **extra):
        self.status = status
        self.body = {"error": error, **({"field": field} if field else {}), **extra}


def _bad(msg, field):
    return Refusal(400, msg, field)


class Ports:
    """connect() -> a plain (tuple-row) autocommit connection for fix.release; the rest default to the real thing."""

    def __init__(self, connect, render=None, release=None, tip=None):
        self._connect, self._render, self._release, self._tip = connect, render, release, tip

    def deploys(self, service):
        if not service:
            raise ValueError("no Render service known")
        render = self._render
        if render is None:
            from aisre.adapters import RenderAdapter
            render = RenderAdapter()
        return render.list_deploys(service, limit=5)  # GET only (NFR-20)

    def tip(self, branch):
        if self._tip:
            return self._tip(branch)
        if not BRANCH.fullmatch(branch or ""):
            raise ValueError("not a Fix branch")
        # ponytail: the tip is read from the local clone (AISRE_REPO_CLONE), no network, cheap enough to repeat under the lock.
        # The platform is the only writer to fix/* and pushes exactly its local tip, so a commit someone else pushes to the remote
        # is an accepted limit: approval does not watch the remote (AC-11 says the same); it is recorded as the decision's commit.
        r = subprocess.run(["git", "-C", os.environ["AISRE_REPO_CLONE"], "rev-parse", "--verify", "-q", f"refs/heads/{branch}"],
                           capture_output=True, text=True, check=True, timeout=10)
        sha = r.stdout.strip()
        if not SHA.fullmatch(sha):
            raise ValueError("not a 40-character commit sha")
        return sha

    def release(self, iid, keep_branch):
        with self._connect() as conn:  # fix.release unpacks tuple rows
            if self._release:
                return self._release(conn, iid, keep_branch=keep_branch)
            from aisre.lifecycle import fix  # lazy: importing fix builds the Fixer and pulls in the Sandbox module
            return fix.release(conn, iid, keep_branch=keep_branch)
    # ponytail: keep_branch=false is LOCAL-ONLY by the user's decision: release removes the worktree, container and local fix/*
    # branch. The pushed remote branch is never deleted by the platform; the engineer deletes it themselves.
    # ponytail: fix.release stops at the first failed destroy (fix.py is out of T11's scope), so later Sandboxes of the incident
    # may stay behind; that case shows up as release_error and a failed timeline entry.


# --- input ----------------------------------------------------------------------------------------
def _utf8(v):
    try:
        v.encode("utf-8")
        return True
    except UnicodeEncodeError:  # a lone surrogate from JSON "\\ud800"
        return False


def _str(b, field, required=False):
    v = b.get(field)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise _bad(f"{field} is required", field)
        return None
    if not isinstance(v, str) or "\x00" in v or not _utf8(v):
        raise _bad(f"{field} must be a string without NUL bytes", field)
    return mask_text(v.strip())


def _keep(b):
    if not isinstance(b.get("keep_branch"), bool):
        raise _bad("keep_branch is required (true keeps the Fix branch, false deletes it)", "keep_branch")
    return b["keep_branch"]


def _commit(b, required):
    c = b.get("commit")
    if c is None and not required:
        return None
    if not isinstance(c, str) or not SHA.fullmatch(c.strip().lower()):
        raise _bad("commit is required: full 40-character sha required", "commit")
    return c.strip().lower()


def _choice(b, allowed):
    if b.get("choice") not in allowed:
        raise _bad(f"choice must be one of {list(allowed)}", "choice")
    return b["choice"]


# --- shared writes --------------------------------------------------------------------------------
def _lock(conn, iid):
    """Advisory lock first (the same one fix.test() holds while it checks state and pushes), then the row lock. In a transaction."""
    from aisre.lifecycle.fix import _lock as push_lock  # lazy (importing fix builds the Fixer); same key fix.test() uses
    push_lock(conn, iid)
    row = conn.execute("SELECT state, paused_from, proposed_priority, affected_service FROM incident WHERE id=%s FOR UPDATE",
                       (iid,)).fetchone()
    if not row:
        raise Refusal(404, "not found")
    return row


def _move(conn, iid, row, target, reason=None, stage=None):
    """Validated state change + the "<from> -> <to>" timeline entry. Call inside a transaction."""
    cur = row["state"]
    try:
        transition(cur, target, row["paused_from"])
    except IllegalTransition:
        raise Refusal(409, f"the incident is {cur}; it cannot go to {target}")
    conn.execute("UPDATE incident SET state=%s, paused_from=NULL, paused_reason=NULL WHERE id=%s", (target, iid))
    conn.execute("INSERT INTO timeline_entry (incident_id, actor, action, stage, status, reason) "
                 "VALUES (%s,'engineer',%s,%s,'ok',%s)", (iid, f"{cur} -> {target}", stage, reason))


def _decide(conn, iid, checkpoint, choice, person, reason=None, commit=None, keep=None):
    conn.execute("INSERT INTO decision (incident_id, checkpoint, choice, person, reason, commit_shown, keep_branch) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s)", (iid, checkpoint, choice, person, reason, commit, keep))


def _queue(conn, iid):
    conn.execute("INSERT INTO job (incident_id, status) VALUES (%s,'queued')", (iid,))


def _peek(conn, iid):
    row = conn.execute("SELECT state, affected_service FROM incident WHERE id=%s", (iid,)).fetchone()
    if not row:
        raise Refusal(404, "not found")
    return row


def _release(conn, iid, keep, ports):
    """After the decision is committed (it cannot be undone, a failed release must not undo it). -> error text or None."""
    try:
        ports.release(iid, keep)
        return None
    except Exception as e:
        err = mask_text(f"{type(e).__name__}: {e}")
        try:
            conn.execute("INSERT INTO timeline_entry (incident_id, actor, action, stage, status, reason) "
                         "VALUES (%s,'platform','sandbox release failed','checkpoint 2','failed',%s)", (iid, err))
        except Exception:  # the decision is committed: a DB error here must not turn it into a 500
            log.exception("could not record the failed Sandbox release for incident %s", iid)
        return err


def _done(res, err):
    return {**res, "release_error": err} if err else res


# --- checkpoint 1 ---------------------------------------------------------------------------------
def checkpoint1(conn, iid, b):
    person, choice, reason = _str(b, "person", True), _choice(b, CHOICES1), _str(b, "reason")
    level = b.get("priority")
    if choice == "change" and level not in LEVELS:
        raise _bad(f"priority is required and must be one of {list(LEVELS)}", "priority")
    with conn.transaction():
        row = _lock(conn, iid)
        if row["state"] != "AwaitingPriority":
            raise Refusal(409, f"the incident is {row['state']}, not waiting at checkpoint 1")
        if choice == "accept":
            level = row["proposed_priority"]
            if level is None:  # inconclusive investigation (FR-09): nothing to accept
                raise _bad("no Priority was proposed (inconclusive): choose change, noise or not_fixable", "choice")
        fixing = choice in ("accept", "change")
        _decide(conn, iid, 1, choice, person, reason)
        if fixing:
            conn.execute("UPDATE incident SET verified_priority=%s WHERE id=%s", (level, iid))
        _move(conn, iid, row, "Fixing" if fixing else "Stopped", reason, "checkpoint 1")
        if fixing:
            _queue(conn, iid)  # the worker runs the Fixing stages
    return {"state": "Fixing" if fixing else "Stopped", **({"verified_priority": level} if fixing else {})}


# --- checkpoint 2 ---------------------------------------------------------------------------------
def _tested(conn, iid):
    ck = conn.execute("SELECT id, created_at, result FROM checkpoint WHERE incident_id=%s AND stage='test' "
                      "ORDER BY round DESC LIMIT 1", (iid,)).fetchone()
    if not ck or not (ck["result"] or {}).get("commit"):
        raise Refusal(409, "no tested commit is recorded for this incident")
    return {"id": ck["id"], "at": ck["created_at"], "commit": ck["result"]["commit"], "branch": ck["result"].get("branch"),
            "result": ck["result"]}


def _new_evidence(conn, iid, since):
    return bool(conn.execute("SELECT 1 FROM evidence_item WHERE incident_id=%s AND queried_at > %s LIMIT 1",
                             (iid, since)).fetchone())


def _tip_void(ck, ports):
    try:
        tip = ports.tip(ck["branch"])
    except Exception:
        return "the Fix branch tip cannot be read, so the approval cannot be checked", ck["commit"]
    if tip != ck["commit"]:
        return "stale Fix branch: a newer commit was pushed after this checkpoint", tip
    return None


def _deploy_void(ck, service, ports):
    try:
        deploys = ports.deploys(os.environ.get("AISRE_RENDER_SERVICE_ID") or service)
        newer = any(datetime.fromisoformat((d.get("deploy") or d)["createdAt"]) > ck["at"] for d in deploys)  # naive time -> TypeError
    except Exception:
        return "Render is unreachable or unreadable, so new deploys cannot be ruled out"
    return "the service was deployed after this checkpoint" if newer else None


def _void(conn, iid, service, ck, ports):
    """NFR-17. -> (reason or None, current commit). Anything that cannot be verified counts as void: never approve blindly."""
    if (v := _tip_void(ck, ports)):
        return v
    if _new_evidence(conn, iid, ck["at"]):
        return "new evidence arrived after this checkpoint", ck["commit"]
    return _deploy_void(ck, service, ports), ck["commit"]


def checkpoint2(conn, iid, b, ports):
    person, choice, reason = _str(b, "person", True), _choice(b, CHOICES2), _str(b, "reason")
    commit, keep = _commit(b, choice == "approve"), None
    if choice == "reject":
        reason, keep = _str(b, "reason", True), _keep(b)
    if choice == "request_changes":
        reason = _str(b, "reason", True)
    ck = None
    if choice == "approve":
        row = _peek(conn, iid)  # no lock across the network calls; everything is re-checked under the lock below
        if row["state"] != "AwaitingApproval":
            raise Refusal(409, f"the incident is {row['state']}, not waiting at checkpoint 2")
        ck = _tested(conn, iid)
        if commit != ck["commit"]:
            raise Refusal(409, "the commit shown is not the tested commit", current_commit=ck["commit"])
        why, current = _void(conn, iid, row["affected_service"], ck, ports)
        if why:
            raise Refusal(409, f"approval is void: {why}", current_commit=current, void=why)
    if ck and (why := _deploy_void(ck, row["affected_service"], ports)):  # one more poll just before the lock
        raise Refusal(409, f"approval is void: {why}", current_commit=ck["commit"], void=why)
    # ponytail: a Render deploy landing after that last poll is not caught: no row lock is held across HTTP. The window is one
    # request; the dashboard re-polls on GET /checkpoint. Upgrade path: a deploy webhook that voids the checkpoint.
    with conn.transaction():
        row = _lock(conn, iid)
        if row["state"] != "AwaitingApproval":
            raise Refusal(409, f"the incident is {row['state']}, not waiting at checkpoint 2")
        if ck:  # a rework, a new branch tip or new evidence landed while we were checking
            now = _tested(conn, iid)
            changed = now["id"] != ck["id"] or _new_evidence(conn, iid, ck["at"]) or _tip_void(ck, ports)
            if changed:
                tip = changed[1] if isinstance(changed, tuple) else now["commit"]
                raise Refusal(409, "approval is void: the checkpoint changed while it was being checked", current_commit=tip,
                              void="the checkpoint changed while it was being checked")
        if choice == "approve":
            _decide(conn, iid, 2, choice, person, reason, commit, True)
            _move(conn, iid, row, "FixApproved", reason, "checkpoint 2")
            res = {"state": "FixApproved", "branch": ck["branch"], "commit": ck["commit"]}
        elif choice == "reject":
            _decide(conn, iid, 2, choice, person, reason, commit, keep)
            _move(conn, iid, row, "FixRejected", reason, "checkpoint 2")  # never back to hypotheses (FR-18)
            res = {"state": "FixRejected"}
        else:
            _decide(conn, iid, 2, choice, person, reason, commit)  # T10 reads this reason as the rework comment
            _move(conn, iid, row, "Fixing", reason, "checkpoint 2")
            _queue(conn, iid)
            res = {"state": "Fixing"}
    if choice == "request_changes":
        return res  # the rework needs its Sandbox
    return _done(res, _release(conn, iid, True if choice == "approve" else keep, ports))


# --- cancel / recovered ---------------------------------------------------------------------------
def cancel(conn, iid, b, ports):
    person, reason, keep = _str(b, "person", True), _str(b, "reason", True), _keep(b)
    with conn.transaction():
        row = _lock(conn, iid)
        _move(conn, iid, row, "Cancelled", reason)
        _decide(conn, iid, None, "cancel", person, reason, keep=keep)
    return _done({"state": "Cancelled"}, _release(conn, iid, keep, ports))  # no Sandbox is fine: release is a no-op


def recovered(conn, iid, b):
    person = _str(b, "person", True)
    with conn.transaction():
        row = _lock(conn, iid)
        if row["state"] not in RECOVERABLE:
            raise Refusal(409, f"the incident is {row['state']}; only {list(RECOVERABLE)} can be marked recovered")
        _move(conn, iid, row, "Recovered")
        _decide(conn, iid, None, "recovered", person)
    return {"state": "Recovered"}


# --- the pending checkpoint -----------------------------------------------------------------------
def pending(conn, iid, ports):
    row = conn.execute("SELECT state, proposed_priority, affected_service FROM incident WHERE id=%s", (iid,)).fetchone()
    if not row:
        raise Refusal(404, "not found")
    if row["state"] == "AwaitingPriority":
        r = conn.execute("SELECT result FROM checkpoint WHERE incident_id=%s AND stage='hypotheses and priority' "
                         "ORDER BY round DESC LIMIT 1", (iid,)).fetchone()
        return {**(r["result"] if r else {}), "checkpoint": 1, "proposed_priority": row["proposed_priority"]}
    if row["state"] == "AwaitingApproval":
        try:
            ck = _tested(conn, iid)
        except Refusal as e:  # shown as void rather than an error, so the dashboard can still render the card
            return {"checkpoint": 2, "tested_commit": None, "branch": None, "void": e.body["error"], "current_commit": None}
        why, current = _void(conn, iid, row["affected_service"], ck, ports)
        return {**ck["result"], "checkpoint": 2, "tested_commit": ck["commit"], "branch": ck["branch"], "void": why,
                "current_commit": current}
    return {"checkpoint": None}
