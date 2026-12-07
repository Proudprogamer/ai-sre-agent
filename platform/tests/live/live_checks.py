"""Helpers for the live-run checks; pure reads. Offline-tested in test_live_checks_offline.py."""
import json
import re
from datetime import datetime

import pytest
from psycopg.rows import dict_row

from aisre.observability import timeline_export
from aisre.states import STAGES

GATES = {"repro_flips", "existing_suite", "build"}
SHA = re.compile(r"[0-9a-f]{40}")


def run_id(runs, name):
    v = runs.get(name)
    if not isinstance(v, int):
        pytest.fail(f"Incident {name} not recorded in runs.json: expected an incident id, found {v!r}. "
                    "Run it through the dashboard and write its id into platform/tests/live/runs.json.")
    return v


def check_fr01(conn, iid, through_checkpoint_1=False):
    """FR-01: the STAGES appear in time order. queue and rework only when they happened; no Sandbox work before checkpoint 1."""
    tl = timeline_export(conn, iid)
    assert tl, f"incident {iid}: expected an incident, found none"
    entries = tl["entries"]
    first, last = {}, {}
    for e in entries:
        if e["stage"] in STAGES:
            at = datetime.fromisoformat(e["at"])
            first.setdefault(e["stage"], at)
            last[e["stage"]] = at
    stages = STAGES[:STAGES.index("checkpoint 1") + 1] if through_checkpoint_1 else STAGES
    need = [s for s in stages if s not in ("queue", "rework")]
    gone = [s for s in need if s not in first]
    assert not gone, f"incident {iid}: expected FR-01 stages {need} in the timeline, found only {sorted(first)}; missing {gone}"
    at = {s: (last if s == "checkpoint 2" else first)[s] for s in stages if s in first}  # a rework round decides checkpoint 2 last
    order = [s for s in stages if s in at]
    bad = [(a, b) for a, b in zip(order, order[1:]) if at[a] > at[b]]
    assert not bad, (f"incident {iid}: expected FR-01 order {order}, found {order and sorted(order, key=at.get)} "
                     f"({bad[0][1]} started before {bad[0][0]}; no Sandbox work may precede checkpoint 1)")
    if through_checkpoint_1:
        after = [s for s in STAGES[STAGES.index("checkpoint 1") + 1:] if s in first]
        assert not after, f"incident {iid}: expected the run to end at checkpoint 1, found later stages {after}"
    return entries


def rows(conn, sql, *args):
    return conn.cursor(row_factory=dict_row).execute(sql, args).fetchall()


def state(conn, iid):
    return rows(conn, "SELECT state FROM incident WHERE id=%s", iid)[0]["state"]


def checkpoint_result(conn, iid, stage, last=True):
    r = rows(conn, f"SELECT result FROM checkpoint WHERE incident_id=%s AND stage=%s ORDER BY round {'DESC' if last else ''} LIMIT 1", iid, stage)
    return r[0]["result"] if r else None


def decisions(conn, iid, cp):
    return rows(conn, "SELECT * FROM decision WHERE incident_id=%s AND checkpoint=%s ORDER BY id", iid, cp)


def accepted(conn, iid):
    """The hypothesis that won the fix loop: statement and the evidence items (id, source) it cites."""
    t = checkpoint_result(conn, iid, "test")
    assert t and t.get("hypothesis_id"), f"incident {iid}: expected a 'test' checkpoint naming the winning hypothesis, found {t!r}"
    h = rows(conn, "SELECT statement, supporting FROM hypothesis WHERE id=%s", t["hypothesis_id"])[0]
    ev = rows(conn, "SELECT id, source, body FROM evidence_item WHERE id = ANY(%s)", h["supporting"])
    return h["statement"], ev, t


def check_approved_fix(conn, github, iid):
    """Checkpoint 1 decided, checkpoint 2 approved on a commit GitHub knows, all three gates passed on that commit."""
    assert state(conn, iid) == "Recovered", f"incident {iid}: expected final state Recovered, found {state(conn, iid)}"
    d1 = decisions(conn, iid, 1)
    assert d1 and d1[0]["choice"] in ("accept", "change"), f"incident {iid}: expected a checkpoint 1 accept/change, found {[d['choice'] for d in d1]}"
    ap = [d for d in decisions(conn, iid, 2) if d["choice"] == "approve"]
    assert ap, f"incident {iid}: expected an approved checkpoint 2 decision, found {[d['choice'] for d in decisions(conn, iid, 2)]}"
    sha = ap[-1]["commit_shown"]
    assert sha and SHA.fullmatch(sha), f"incident {iid}: expected a 40-hex approved commit, found {sha!r}"
    code, _ = github.get(f"/commits/{sha}")
    assert code == 200, f"incident {iid}: expected GitHub to return commit {sha}, found HTTP {code}"
    att = rows(conn, "SELECT gate_results FROM attempt a JOIN hypothesis_test t ON t.id=a.test_id "
                     "WHERE t.incident_id=%s AND a.commit_sha=%s", iid, sha)
    assert att, f"incident {iid}: expected a fix attempt recorded for {sha}, found none"
    g = att[-1]["gate_results"]
    ok = {k: v.get("passed") for k, v in (g.get("gates") or {}).items()}
    assert g.get("passed") is True and set(ok) == GATES and all(ok.values()), \
        f"incident {iid}: expected gates {sorted(GATES)} all passed on {sha}, found {ok} (passed={g.get('passed')}, tamper={g.get('tamper')})"
    return sha


def check_cites(conn, iid, cause, sources):
    """The accepted hypothesis matches the cause regex and cites evidence from one of the sources."""
    stmt, ev, _ = accepted(conn, iid)
    assert re.search(cause, stmt, re.I), f"incident {iid}: expected accepted hypothesis to match /{cause}/, found {stmt!r}"
    got = sorted({e["source"] for e in ev})
    assert any(s in sources for s in got), f"incident {iid}: expected cited evidence from {sorted(sources)}, found sources {got}"
    return ev
