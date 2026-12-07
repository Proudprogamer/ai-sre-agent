"""AC-1, AC-2, AC-3: read-only verification of the three hand-run live incidents (ids in runs.json). Run with -m live."""
import json
import os

import pytest
from aisre.api import create_app
from aisre.db import DEFAULT_URL
from live_checks import check_approved_fix, check_cites, check_fr01, rows, state

pytestmark = pytest.mark.live
RENDER = {"render_deploys", "render_logs", "render_metrics"}


def test_ac1_incident_a_config_regression(inc_a, conn, github):
    iid = inc_a
    check_fr01(conn, iid)
    check_cites(conn, iid, r"TAX_RATE|environment|env var|config", RENDER)
    check_approved_fix(conn, github, iid)


def test_ac2_incident_b_code_regression(inc_b, conn, github):
    iid = inc_b
    entries = check_fr01(conn, iid)
    check_cites(conn, iid, r"cart_total|quantity|commit", {"github_diff"})
    sha = check_approved_fix(conn, github, iid)
    repro = [e for e in entries if e["action"] == "reproduction confirmed"]
    assert repro, f"incident {iid}: expected a 'reproduction confirmed' timeline entry (new test failed before the fix), found none"
    gates = rows(conn, "SELECT gate_results->'gates'->'repro_flips'->>'passed' AS p FROM attempt WHERE commit_sha=%s", sha)
    assert gates and gates[-1]["p"] == "true", \
        f"incident {iid}: expected the reproduction test passing on {sha} in the Sandbox (repro_flips gate), found {gates}"


def test_ac3_incident_c_inconclusive(inc_c, conn, github):
    iid = inc_c
    entries = check_fr01(conn, iid, through_checkpoint_1=True)
    cp = rows(conn, "SELECT result FROM checkpoint WHERE incident_id=%s AND stage='hypotheses and priority'", iid)
    res = cp[0]["result"] if cp else None
    assert res and res.get("outcome") == "inconclusive", f"incident {iid}: expected checkpoint 1 outcome 'inconclusive', found {res and res.get('outcome')!r}"
    assert "priority" not in res, f"incident {iid}: expected no proposed Priority, found {res.get('priority')}"
    assert rows(conn, "SELECT proposed_priority FROM incident WHERE id=%s", iid)[0]["proposed_priority"] is None, \
        f"incident {iid}: expected no proposed_priority on the incident row"
    missing = (res.get("missing") or []) + (res.get("needed") or [])
    assert missing, f"incident {iid}: expected a non-empty missing-evidence list (missing/needed), found {res}"
    fixing = [e["action"] for e in entries if e["action"].endswith("-> Fixing")]
    assert not fixing and state(conn, iid) not in ("Fixing", "AwaitingApproval", "FixApproved", "FixRejected", "Recovered"), \
        f"incident {iid}: expected it never to enter Fixing, found state {state(conn, iid)} and moves {fixing}"
    assert not [e for e in entries if e["action"] == "fix branch pushed"], f"incident {iid}: expected no 'fix branch pushed' entry, found one"
    assert not rows(conn, "SELECT 1 FROM hypothesis_test WHERE incident_id=%s", iid), f"incident {iid}: expected zero hypothesis tests / Fix branches"
    code, branches = github.get("/branches?per_page=100")
    assert code == 200, f"expected GitHub to list branches, found HTTP {code}"
    mine = [b["name"] for b in branches if b["name"].startswith(f"fix/incident-{iid}-")]
    assert not mine, f"incident {iid}: expected no fix/incident-{iid}-* branch on GitHub, found {mine}"
    # what the dashboard renders: the incident's timeline marker (always readable) and, while waiting, S3's /checkpoint
    c = create_app(os.environ.get("DATABASE_URL", DEFAULT_URL)).test_client()
    marker = [e for e in c.get(f"/incidents/{iid}/timeline").get_json() if e["action"] == "hypotheses recorded"]
    assert marker, f"incident {iid}: expected the 'hypotheses recorded' timeline entry in the API payload, found none"
    shown = json.loads(marker[0]["output_summary"])
    assert shown.get("outcome") == "inconclusive" and (shown.get("missing") or shown.get("needed")), \
        f"incident {iid}: expected the API timeline to show the escalation and missing evidence, found {shown}"
    if state(conn, iid) == "AwaitingPriority":
        live = c.get(f"/incidents/{iid}/checkpoint").get_json()
        assert live.get("outcome") == "inconclusive" and (live.get("missing") or live.get("needed")), \
            f"incident {iid}: expected /checkpoint to show the escalation and missing evidence, found {live}"
