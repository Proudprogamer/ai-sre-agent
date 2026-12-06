"""T06 call_model tests (NFR-06/08/15/16/22/24, AC-9, AC-16). Fully offline: FakeModel only, no real model call."""
import os
import subprocess
from pathlib import Path

import psycopg
import pytest

from aisre import model as M
from aisre.db import init_schema
from aisre.model import (Escalate, FakeModel, ModelTimeout, Paused, ProviderError, Step, UsageLimitError,
                         call_model, check_tool_use, scrub_env)

ROOT = Path(__file__).resolve().parents[2]
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_model"
ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
SCHEMA = {"type": "object", "required": ["priority"],
          "properties": {"priority": {"type": "string", "enum": ["P1", "P2"]}}}
GOOD = '{"priority": "P1"}'


@pytest.fixture(scope="session")
def conn():
    subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_model'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_model")
    c = psycopg.connect(TEST_URL, autocommit=True)
    c.execute("DROP SCHEMA public CASCADE")
    c.execute("CREATE SCHEMA public")
    init_schema(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("AISRE_MASK_KEY", "test-key")
    monkeypatch.setenv("AISRE_TOKEN_CAP", "1000000")


@pytest.fixture
def inc(conn):
    return conn.execute("INSERT INTO incident (symptom) VALUES ('checkout 500s') RETURNING id").fetchone()[0]


def no_sleep(_):
    pass


def run(conn, inc, fake, **kw):
    kw.setdefault("tools_policy", "none")
    return call_model(conn, inc, "hypotheses and priority", "p", backend=fake, sleep=no_sleep, **kw)


def rows(conn, sql, inc):
    return conn.execute(sql, (inc,)).fetchall()


def state(conn, inc):
    return conn.execute("SELECT state, paused_from, paused_reason FROM incident WHERE id=%s", (inc,)).fetchone()


def kinds(conn, inc):
    return [r[0] for r in rows(conn, "SELECT kind FROM notification WHERE incident_id=%s ORDER BY id", inc)]


# ---------- AC-9 ----------
def test_timeout_twice_pauses(conn, inc):
    f = FakeModel([ModelTimeout(), ModelTimeout()])
    with pytest.raises(Paused):
        run(conn, inc, f)
    assert len(f.calls) == 2
    assert state(conn, inc) == ("Paused", "Queued", "model timeout")
    assert "paused" in kinds(conn, inc)
    mc = rows(conn, "SELECT attempts, outcome FROM model_call WHERE incident_id=%s", inc)
    assert mc == [(2, "paused: model timeout")]


def test_one_timeout_then_success(conn, inc):
    f = FakeModel([ModelTimeout(), "hello"])
    r = run(conn, inc, f)
    assert r.text == "hello" and r.attempts == 2 and len(f.calls) == 2
    assert state(conn, inc)[0] == "Queued"


def test_provider_error_three_attempts_then_pause(conn, inc):
    f = FakeModel([ProviderError("500")] * 3)
    slept = []
    with pytest.raises(Paused):
        call_model(conn, inc, "s", "p", tools_policy="none", backend=f, sleep=slept.append)
    assert len(f.calls) == 3 and len(slept) == 2
    assert state(conn, inc) == ("Paused", "Queued", "model provider unavailable")


def test_usage_limit_three_attempts_then_pause(conn, inc):
    f = FakeModel([UsageLimitError("limit")] * 3)
    with pytest.raises(Paused):
        run(conn, inc, f)
    assert len(f.calls) == 3
    assert state(conn, inc)[2] == "usage limit reached" and "paused" in kinds(conn, inc)


def test_provider_error_then_success(conn, inc):
    f = FakeModel([ProviderError("503"), "ok"])
    assert run(conn, inc, f).attempts == 2


def test_malformed_twice_escalates_and_retry_names_error(conn, inc):
    f = FakeModel(["not json", '{"priority": "P9"}'])
    with pytest.raises(Escalate):
        run(conn, inc, f, schema=SCHEMA)
    assert len(f.calls) == 2
    assert "not valid JSON" not in f.calls[0]["prompt"]
    assert "not valid JSON" in f.calls[1]["prompt"]
    assert rows(conn, "SELECT attempts, outcome FROM model_call WHERE incident_id=%s", inc) == [(2, "escalated")]
    assert rows(conn, "SELECT status FROM timeline_entry WHERE incident_id=%s AND action='model call'", inc) == [("escalated",)]


def test_malformed_then_valid(conn, inc):
    f = FakeModel(['{"nope": 1}', "```json\n" + GOOD + "\n```"])
    r = run(conn, inc, f, schema=SCHEMA)
    assert r.data == {"priority": "P1"} and r.attempts == 2
    assert "missing required property 'priority'" in f.calls[1]["prompt"]


def test_valid_first_time(conn, inc):
    assert run(conn, inc, FakeModel([GOOD]), schema=SCHEMA).attempts == 1


def test_timeouts_by_kind(conn, inc):
    f = FakeModel(["a", "b"])
    run(conn, inc, f)
    run(conn, inc, f, kind="long")
    assert [c["timeout"] for c in f.calls] == [M.TIMEOUT_SHORT, M.TIMEOUT_LONG] == [60, 300]


def test_every_call_recorded(conn, inc):
    run(conn, inc, FakeModel([("x", 42)]))
    assert rows(conn, "SELECT stage, tokens, attempts, outcome, duration_ms IS NOT NULL FROM model_call WHERE incident_id=%s", inc) \
        == [("hypotheses and priority", 42, 1, "ok", True)]
    assert rows(conn, "SELECT actor, action, stage, status FROM timeline_entry WHERE incident_id=%s", inc) \
        == [("platform", "model call", "hypotheses and priority", "ok")]


# ---------- AC-16 ----------
def test_token_cap_warning_once_then_pause(conn, inc, monkeypatch):
    monkeypatch.setenv("AISRE_TOKEN_CAP", "1000")
    f = FakeModel([("a", 300)] * 4)
    for _ in range(2):
        run(conn, inc, f)
    assert kinds(conn, inc) == []            # 600
    run(conn, inc, f)                        # 900: crosses 800
    assert kinds(conn, inc) == ["token_warning"]
    run(conn, inc, f)                        # 1200: allowed (started under cap), no second warning
    assert kinds(conn, inc) == ["token_warning"]
    with pytest.raises(Paused):              # starts at >= cap: refused
        run(conn, inc, f)
    assert len(f.calls) == 4
    assert state(conn, inc) == ("Paused", "Queued", "token cap reached")
    assert kinds(conn, inc) == ["token_warning", "paused"]
    total = rows(conn, "SELECT SUM(tokens) FROM model_call WHERE incident_id=%s", inc)[0][0]
    assert total <= 1000 + 300
    assert rows(conn, "SELECT count(*) FROM timeline_entry WHERE incident_id=%s AND action='token warning'", inc)[0][0] == 1


def test_stage_cap(conn, inc):
    f = FakeModel([("a", 500), ("b", 10)])
    run(conn, inc, f, stage_caps={"hypotheses and priority": 400})
    with pytest.raises(Paused):
        run(conn, inc, f, stage_caps={"hypotheses and priority": 400})
    assert len(f.calls) == 1


def test_pause_keeps_paused_from(conn):
    i = conn.execute("INSERT INTO incident (symptom, state) VALUES ('x','Fixing') RETURNING id").fetchone()[0]
    with pytest.raises(Paused):
        run(conn, i, FakeModel([ModelTimeout(), ModelTimeout()]))
    assert state(conn, i) == ("Paused", "Fixing", "model timeout")


# ---------- masking (NFR-08, AC-7 shape) ----------
def test_prompt_masked_before_backend(conn, inc):
    secrets = ["ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000", "fakepass", "fake.person@example.invalid"]
    prompt = ("GITHUB_TOKEN=ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000 db "
              "postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb mail fake.person@example.invalid")
    f = FakeModel([GOOD, "my token is ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000", "x"])
    call_model(conn, inc, "s", prompt, system=prompt, tools_policy="none", backend=f, schema=SCHEMA)
    run_retry = FakeModel(["bad", GOOD])
    call_model(conn, inc, "s", prompt, tools_policy="none", backend=run_retry, schema=SCHEMA)
    call_model(conn, inc, "s", "q", tools_policy="none", backend=FakeModel(["my token is ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"]))
    seen = [(c["prompt"], c["system"]) for c in f.calls + run_retry.calls]
    for s in secrets:
        assert not any(s in (p or "") or s in (y or "") for p, y in seen)
    assert "[MASKED:" in f.calls[0]["prompt"] and "[MASKED:" in f.calls[0]["system"]
    dump = str(rows(conn, "SELECT * FROM timeline_entry WHERE incident_id=%s", inc)) + \
        str(rows(conn, "SELECT * FROM model_call WHERE incident_id=%s", inc))
    for s in secrets:
        assert s not in dump


# ---------- env ----------
def test_env_scrubbed(conn, inc, monkeypatch):
    for k in ("RENDER_API_KEY", "GITHUB_TOKEN", "AISRE_MASK_KEY", "DATABASE_URL", "MY_SECRET", "DB_PASSWORD", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(k, "v")
    f = FakeModel(["x"])
    run(conn, inc, f)
    env = f.calls[0]["env"]
    assert {k.upper() for k in env} & {"PATH"}
    bad = {"RENDER_API_KEY", "GITHUB_TOKEN", "AISRE_MASK_KEY", "DATABASE_URL", "MY_SECRET", "DB_PASSWORD", "ANTHROPIC_API_KEY"}
    assert not bad & {k.upper() for k in env}
    assert scrub_env({"A_TOKEN": "t", "OK": "1"}) == {"OK": "1"}


# ---------- tool policy ----------
@pytest.fixture
def wt(tmp_path):
    w = tmp_path / "wt"
    (w / "tests").mkdir(parents=True)
    (w / "app.py").write_text("x = 1\n")
    (w / "tests" / "test_a.py").write_text("def test_a(): pass\n")
    (tmp_path / "outside.py").write_text("y = 1\n")
    return w


def chk(tool, path, wt, policy="fix", protected=None):
    return check_tool_use(tool, {"file_path": str(path) if not isinstance(path, str) else path},
                          policy=policy, worktree=str(wt), protected=protected)[0]


def test_none_policy_refuses_everything(wt):
    assert not chk("Read", wt / "app.py", wt, policy="none")
    assert not chk("Edit", wt / "app.py", wt, policy="none")


def test_fix_allows_read_edit_inside(wt):
    assert chk("Read", wt / "app.py", wt)
    assert chk("Edit", wt / "app.py", wt)
    assert chk("Edit", "app.py", wt)  # relative to the worktree


def test_fix_refuses_other_tools(wt):
    for t in ("Bash", "WebFetch", "WebSearch", "Write", "Glob", "Grep", "NotebookEdit", "mcp__github__create_issue", "Task"):
        ok, why = check_tool_use(t, {"file_path": str(wt / "app.py"), "command": "ls"}, policy="fix", worktree=str(wt))
        assert not ok, t


def test_reproduce_write_only_creates_new_files(wt):
    assert chk("Write", wt / "tests" / "test_new.py", wt, policy="reproduce")
    assert not chk("Write", wt / "app.py", wt, policy="reproduce")
    assert not chk("Write", wt / ".." / "new.py", wt, policy="reproduce")
    assert not chk("Bash", wt / "app.py", wt, policy="reproduce")


def test_refuses_paths_outside_worktree(wt, tmp_path):
    assert not chk("Read", "../outside.py", wt)
    assert not chk("Edit", tmp_path / "outside.py", wt)
    assert not chk("Read", str(wt) + "-sibling/x.py", wt)
    assert not chk("Read", wt / "tests" / ".." / ".." / "outside.py", wt)
    assert not check_tool_use("Read", {}, policy="fix", worktree=str(wt))[0]


def test_refuses_symlink_escape(wt, tmp_path):
    link = wt / "link.py"
    try:
        os.symlink(tmp_path / "outside.py", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    assert not chk("Read", link, wt)


def test_protected_paths(wt):
    prot = lambda p: p.replace("\\", "/").lower().endswith("tests/test_a.py")
    assert not chk("Edit", wt / "tests" / "test_a.py", wt, protected=prot)
    assert not chk("Edit", "tests/test_a.py", wt, protected=prot)
    assert chk("Edit", wt / "app.py", wt, protected=prot)


def test_protected_case_variant(wt):
    prot = lambda p: p.replace("\\", "/") .endswith("tests/test_a.py") or p == "tests/test_a.py"
    if not (wt / "TESTS" / "TEST_A.PY").exists():
        pytest.skip("case-sensitive filesystem: a case variant is a different file")
    assert not chk("Edit", wt / "TESTS" / "TEST_A.PY", wt, protected=prot)


def test_refusals_recorded_in_timeline(conn, inc, wt):
    f = FakeModel([Step("x", 10, [("Bash", {"command": "ls"}), ("Read", {"file_path": str(wt / "app.py")}),
                                  ("Edit", {"file_path": "../outside.py"})])])
    call_model(conn, inc, "write fix", "p", tools_policy="fix", worktree=str(wt), backend=f)
    assert [t[2] for t in f.tool_log] == [False, True, False]
    r = rows(conn, "SELECT input_summary, status FROM timeline_entry WHERE incident_id=%s AND action='tool refused'", inc)
    assert len(r) == 2 and all(x[1] == "refused" for x in r)
    assert f.calls[0]["cwd"] == str(wt) and f.calls[0]["policy"] == "fix"


# ---------- SdkBackend options only (no model call) ----------
def test_sdk_options_fix(wt, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("RENDER_API_KEY", "t")
    o = M.build_options(system="s", policy="fix", cwd=str(wt), env=scrub_env(), model="claude-opus-5-5",
                        tool_check=lambda n, i: (True, ""))
    assert o.allowed_tools == ["Read", "Edit"] and o.tools == ["Read", "Edit"]
    for t in ("Bash", "WebFetch", "WebSearch", "Write"):
        assert t in o.disallowed_tools
    assert "Read" not in o.disallowed_tools and "Edit" not in o.disallowed_tools
    assert o.cwd == str(wt) and o.model == "claude-opus-5-5" and o.system_prompt == "s"
    assert o.permission_mode == "dontAsk" and o.setting_sources == [] and o.mcp_servers == {}
    assert not o.env["GITHUB_TOKEN"] and not o.env["RENDER_API_KEY"]
    assert o.hooks["PreToolUse"][0].hooks


def test_sdk_options_none_and_hook(wt):
    import asyncio
    o = M.build_options(system=None, policy="none", cwd=None, env={}, model="m",
                        tool_check=lambda n, i: (n == "Read", "nope"))
    assert o.tools == [] and o.allowed_tools == [] and "Read" in o.disallowed_tools
    hook = o.hooks["PreToolUse"][0].hooks[0]
    deny = asyncio.run(hook({"tool_name": "Bash", "tool_input": {}}, "id", None))
    assert deny["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert asyncio.run(hook({"tool_name": "Read", "tool_input": {}}, "id", None)) == {}


def test_model_default_and_env(monkeypatch):
    monkeypatch.delenv("AISRE_MODEL", raising=False)
    assert M.SdkBackend().model == "claude-opus-5-5"
    monkeypatch.setenv("AISRE_MODEL", "other")
    assert M.SdkBackend().model == "other"
    assert M.SdkBackend("x").model == "x"
