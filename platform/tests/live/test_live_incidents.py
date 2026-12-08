"""AC-1, AC-2, AC-3: read-only verification of the three hand-run live incidents (ids in runs.json). Run with -m live."""
import json
import os

import pytest
from aisre.api import create_app
from aisre.db import DEFAULT_URL
from live_checks import check_approved_fix, check_cites, check_fr01, check_tested_cites, decisions, accepted, fix_branches, rows, state

pytestmark = pytest.mark.live
DEPLOYS = {"render_deploys"}


def test_ac1_incident_a_config_regression(inc_a, conn, github):
    iid = inc_a
    entries = check_fr01(conn, iid, escalated=True)
    # the Inconclusive move does not name the setting; the tested hypothesis shown on the Inconclusive incident does
    check_tested_cites(conn, iid, "TAX_RATE", DEPLOYS)
    assert rows(conn, "SELECT 1 FROM attempt a JOIN hypothesis_test t ON t.id=a.test_id WHERE t.incident_id=%s", iid),         f"incident {iid}: expected at least one fix attempt (the loop gives up after failed attempts), found none"
    ok = rows(conn, "SELECT a.commit_sha FROM attempt a JOIN hypothesis_test t ON t.id=a.test_id "
                    "WHERE t.incident_id=%s AND a.gate_results->>'passed'='true'", iid)
    assert not ok, f"incident {iid}: expected no attempt to pass its gates, found {len(ok)} passing"
    wf = [e["output_summary"] or "" for e in entries if e["stage"] == "write fix" and e["action"] == "write fix"]
    assert wf and wf[0].startswith("every hypothesis refuted or exhausted"),         f"incident {iid}: expected the 'write fix' summary to start 'every hypothesis refuted or exhausted', found {wf[:1]}"
    d1 = [d["choice"] for d in decisions(conn, iid, 1)]
    assert d1 and d1[0] in ("accept", "change"), f"incident {iid}: expected a checkpoint 1 accept/change, found {d1}"
    assert any(e["action"] == "Fixing -> Inconclusive" for e in entries),         f"incident {iid}: expected a 'Fixing -> Inconclusive' move (the Fix loop escalates), found none"
    assert state(conn, iid) == "Recovered", f"incident {iid}: expected final state Recovered (engineer marked it), found {state(conn, iid)}"
    d2 = [d["choice"] for d in decisions(conn, iid, 2)]
    assert "approve" not in d2, f"incident {iid}: expected no approved checkpoint 2 decision, found {d2}"
    assert not [e for e in entries if e["action"] == "fix branch pushed"], f"incident {iid}: expected no 'fix branch pushed' entry, found one"
    mine = fix_branches(github, iid)
    assert not mine, f"incident {iid}: expected no fix/incident-{iid}-* branch on GitHub, found {mine}"


def test_ac2_incident_b_code_regression(inc_b, conn, github):
    iid = inc_b
    entries = check_fr01(conn, iid)
    check_cites(conn, iid, "cart_total|quantity", {"github_diff"})
    check_approved_fix(conn, github, iid)  # includes the repro_flips gate: the new test failed before and passes on the approved commit
    hid = accepted(conn, iid)[2]["hypothesis_id"]
    repro = [e for e in entries if e["action"] == "reproduction confirmed" and (e["output_summary"] or "").startswith(f"hypothesis {hid}: ")]
    assert repro, f"incident {iid}: expected a 'reproduction confirmed' timeline entry for the winning hypothesis {hid}, found none"


def test_ac3_incident_c_inconclusive(inc_c, conn, github):
    iid = inc_c
    entries = check_fr01(conn, iid, through_checkpoint_1=True)
    cp = rows(conn, "SELECT result FROM checkpoint WHERE incident_id=%s AND stage='hypotheses and priority'", iid)
    res = cp[0]["result"] if cp else None
    assert res and res.get("outcome") == "inconclusive", f"incident {iid}: expected checkpoint 1 outcome 'inconclusive', found {res and res.get('outcome')!r}"
    assert "priority" not in res, f"incident {iid}: expected no proposed Priority in the checkpoint result, found one"
    assert rows(conn, "SELECT proposed_priority FROM incident WHERE id=%s", iid)[0]["proposed_priority"] is None,         f"incident {iid}: expected no proposed_priority on the incident row"
    assert res.get("missing") or res.get("needed"), f"incident {iid}: expected a non-empty missing-evidence list (missing/needed), found none"
    d1 = [d["choice"] for d in decisions(conn, iid, 1)]
    assert d1 and d1[0] in ("noise", "not_fixable"), f"incident {iid}: expected checkpoint 1 decided noise or not_fixable (accept is refused), found {d1}"
    assert state(conn, iid) == "Stopped", f"incident {iid}: expected final state Stopped (checkpoint 1 {d1[0]}), found {state(conn, iid)}"
    fixing = [e["action"] for e in entries if e["action"].endswith("-> Fixing")]
    assert not fixing, f"incident {iid}: expected it never to enter Fixing, found moves {fixing}"
    assert not [e for e in entries if e["action"] == "fix branch pushed"], f"incident {iid}: expected no 'fix branch pushed' entry, found one"
    assert not rows(conn, "SELECT 1 FROM hypothesis_test WHERE incident_id=%s", iid), f"incident {iid}: expected zero hypothesis tests / Fix branches"
    mine = fix_branches(github, iid)
    assert not mine, f"incident {iid}: expected no fix/incident-{iid}-* branch on GitHub, found {mine}"
    # what the dashboard renders: the incident timeline from the API (the checkpoint result is only served while waiting)
    c = create_app(os.environ.get("DATABASE_URL", DEFAULT_URL)).test_client()
    marker = [e for e in c.get(f"/incidents/{iid}/timeline").get_json() if e["action"] == "hypotheses recorded"]
    assert marker, f"incident {iid}: expected the 'hypotheses recorded' timeline entry in the API payload, found none"
    shown = json.loads(marker[0]["output_summary"])
    assert shown.get("outcome") == "inconclusive" and (shown.get("missing") or shown.get("needed")),         f"incident {iid}: expected the API timeline to show the escalation and missing evidence, found outcome {shown.get('outcome')!r}"
