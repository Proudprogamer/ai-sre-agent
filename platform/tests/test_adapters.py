import json
import subprocess
import time
from pathlib import Path

import pytest

from aisre.adapters import CallLog, GitHubAdapter, RenderAdapter, Refused, collect_evidence, store_evidence
from aisre.adapters.core import Breaker, CircuitOpen, DependencyError, MissingCredentials

ROOT = Path(__file__).resolve().parents[2]
FAKE_RENDER, FAKE_GH = "rnd_FAKEKEYFAKEKEYFAKEKEY0000", "ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0001"
WINDOW = ("2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z")
LEAKS = ["ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000", "fakeuser:fakepass", "fake.person@example.invalid"]
LOGLINES = [{"timestamp": "t1", "message": f"boot GITHUB_TOKEN={LEAKS[0]} db postgres://{LEAKS[1]}@fake-host.invalid:5432/fakedb"},
            {"timestamp": "t2", "message": f"user {LEAKS[2]} hit 500"}]
DEPLOYS = [{"deploy": {"id": "dep-3", "status": "live", "createdAt": "2026-01-03", "commit": {"id": "c3c3c3c", "message": "bad"}}},
           {"deploy": {"id": "dep-2", "status": "build_failed", "createdAt": "2026-01-02", "commit": {"id": "b2b2b2b"}}},
           {"deploy": {"id": "dep-1", "status": "deactivated", "createdAt": "2026-01-01", "commit": {"id": "a1a1a1a"}}}]


class Fake:
    """Fake transport: routes by path suffix; records calls."""
    def __init__(self, delay=0, fail=None, overrides=None):
        self.calls, self.delay, self.fail, self.over = [], delay, fail, overrides or {}

    def __call__(self, method, url, headers, timeout):
        self.calls.append((method, url, headers))
        time.sleep(self.delay)
        if self.fail:
            raise self.fail
        path = url.split("//", 1)[1].split("/", 1)[1].split("?")[0]
        for k, v in self.over.items():
            if path.endswith(k):
                return v if isinstance(v, tuple) else (200, {}, json.dumps(v).encode())
        data = {"v1/services": [], "v1/services/svc-1": {"id": "svc-1", "ownerId": "own-1"},
                "v1/services/svc-1/deploys": DEPLOYS, "v1/services/svc-1/deploys/dep-1": DEPLOYS[2]["deploy"],
                "v1/logs": {"logs": LOGLINES}, "v1/metrics/cpu": [1], "v1/metrics/memory": [2],
                "v1/metrics/http-requests": [3]}.get(path)
        if path.startswith("repos/"):
            if "/compare/" in path:
                data = {"ahead_by": 1, "files": [{"filename": "app.py", "status": "modified", "additions": 1,
                                                  "deletions": 0, "patch": f"+x = '{LEAKS[2]}'"}]}
            else:
                data = {"ok": path}
        return (200, {}, json.dumps(data).encode()) if data is not None else (404, {}, b"{}")


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("RENDER_API_KEY", FAKE_RENDER)
    monkeypatch.setenv("GITHUB_TOKEN", FAKE_GH)


@pytest.fixture
def log(tmp_path):
    return CallLog(tmp_path / "calls.jsonl")


def mk(log, fr=None, fg=None, **kw):
    fr, fg = fr or Fake(), fg or Fake()
    kw = {"sleep": lambda s: None, **kw}
    br = kw.pop("breaker", None)  # breaker applies to Render only; GitHub gets its own (per dependency)
    return (RenderAdapter(transport=fr, log=log, breaker=br, **kw), GitHubAdapter("o/r", transport=fg, log=log, **kw), fr, fg)


def test_render_allowlisted_gets(log):
    r, _, fr, _ = mk(log)
    r.list_services(); r.get_service("svc-1"); r.list_deploys("svc-1"); r.get_deploy("svc-1", "dep-1")
    r.logs("own-1", "svc-1", *WINDOW)
    for m in ("cpu", "memory", "http-requests"):
        r.metrics(m, "svc-1", *WINDOW)
    assert len(fr.calls) == 8 and all(c[0] == "GET" for c in fr.calls)
    assert fr.calls[0][2]["Authorization"] == f"Bearer {FAKE_RENDER}"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", ["/services", "/services/x", "/services/x/deploys", "/services/x/suspend", "/logs"])
def test_render_non_get_refused(log, method, path):
    r, _, fr, _ = mk(log)
    with pytest.raises(Refused):
        r.request(method, path)
    assert fr.calls == [] and log.entries[-1]["outcome"] == "refused" and log.entries[-1]["method"] == method


@pytest.mark.parametrize("path", ["/services/x/env-vars", "/services/x/suspend", "/services/../owners",
                                  "/services/x/deploys/", "/owners", "/services/x/deploys/y/cancel", "/metrics/disk",
                                  "/services/a b", "/v1/services", "//services", "/services?x=1"])
def test_render_non_allowlisted_get_refused(log, path):
    r, _, fr, _ = mk(log)
    with pytest.raises(Refused):
        r.request("GET", path)
    assert fr.calls == [] and log.entries[-1]["outcome"] == "refused"


def test_missing_key_is_missing_source(log, monkeypatch):
    monkeypatch.delenv("RENDER_API_KEY")
    r, g, fr, _ = mk(log)
    items, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)
    assert fr.calls == [] and {m["source"] for m in missing} == {"render_logs", "render_deploys", "render_metrics"}
    assert [i["source"] for i in items] == ["github_diff"]


def test_github_gets_and_non_get_refused(log):
    _, g, _, fg = mk(log)
    g.get_repo(); g.get_commit("abc1234"); g.compare("a1a1a1a", "c3c3c3c"); g.get_contents("src/app.py", "main")
    assert len(fg.calls) == 4 and fg.calls[3][1].endswith("/contents/src/app.py?ref=main")
    for m in ("POST", "PUT", "PATCH", "DELETE"):
        for p in ("/repos/o/r/pulls", "/repos/o/r/merges", "/repos/o/r/git/refs", "/repos/o/r"):
            with pytest.raises(Refused):
                g.request(m, p)
    for p in ("/repos/o/r/pulls", "/repos/o/r/contents/../x", "/repos/o/r/git/refs", "/user", "/repos/o/r/issues"):
        with pytest.raises(Refused):
            g.request("GET", p)
    assert len(fg.calls) == 4


@pytest.fixture
def repo(tmp_path):
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    git = lambda *a, cwd=work: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(work)], check=True, capture_output=True)
    git("remote", "add", "origin", str(bare))
    for b in ("main", "master", "feature/x", "fix/inc-1-h1"):
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-m", "c")
        if b != "main":
            git("branch", "-f", b)
    return bare, work, git


@pytest.mark.parametrize("b", ["main", "master", "feature/x", "fix/../main", "+fix/x", "fix/x:main", "fix/",
                               "fix/a//b", "fix/x.lock", "fix/x y", "--force", "refs/heads/fix/x"])
def test_push_refused(log, repo, b):
    _, work, _ = repo
    _, g, _, _ = mk(log)
    ran = []
    with pytest.raises(Refused):
        g.push_fix_branch(work, b, run=lambda *a, **k: ran.append(a))
    assert ran == [] and log.entries[-1]["outcome"] == "refused"


def test_push_fix_branch(log, repo):
    bare, work, _ = repo
    _, g, _, _ = mk(log)
    seen = []
    real = subprocess.run
    cmd = g.push_fix_branch(work, "fix/inc-1-h1", incident_id=1, run=lambda c, **k: (seen.append(c), real(c, **k))[1])
    assert cmd == ["git", "push", "origin", "refs/heads/fix/inc-1-h1:refs/heads/fix/inc-1-h1"] == seen[0]
    out = subprocess.run(["git", "-C", str(bare), "branch", "--list"], capture_output=True, text=True).stdout
    assert "fix/inc-1-h1" in out and "master" not in out and "main" not in out
    e = log.entries[-1]
    assert (e["method"], e["path"], e["outcome"], e["incident_id"]) == ("PUSH", "refs/heads/fix/inc-1-h1", "ok", 1)


def test_retry_5xx_then_success_and_retry_after(log):
    seq = [(503, {}, b""), (429, {"Retry-After": "2"}, b""), (200, {}, b'{"ok": 1}')]
    sleeps = []
    t = lambda *a: seq.pop(0)
    r = RenderAdapter(transport=t, log=log, sleep=sleeps.append)
    assert r.list_services() == {"ok": 1}
    assert sleeps == [0.5, 2.0] and [e["outcome"] for e in log.entries] == ["http_503", "http_429", "ok"]


def test_4xx_not_retried_and_not_breaker_failure(log):
    fr = Fake(overrides={"v1/metrics/cpu": (402, {}, b"{}")})
    r, *_ = mk(log, fr=fr)
    for _ in range(5):
        with pytest.raises(DependencyError) as e:
            r.metrics("cpu", "s", *WINDOW)
        assert e.value.status == 402 and not isinstance(e.value, CircuitOpen)
    assert len(fr.calls) == 5


def test_timeout_breaker_halfopen(log):
    now = [0.0]
    fr = Fake(fail=TimeoutError())
    r, *_ = mk(log, fr=fr, breaker=Breaker(3, 30, clock=lambda: now[0]))
    for _ in range(3):
        with pytest.raises(DependencyError):
            r.list_services()
    assert len(fr.calls) == 9 and log.entries[0]["outcome"] == "timeout"  # 3 attempts per call
    with pytest.raises(CircuitOpen):
        r.list_services()
    assert len(fr.calls) == 9 and log.entries[-1]["outcome"] == "circuit_open"
    now[0] = 31
    fr.fail = None
    fr.over = {"v1/services": []}
    assert r.list_services() == []          # half-open trial succeeds -> closed
    assert r.list_services() == [] and len(fr.calls) == 11
    # failed trial re-opens
    fr.fail = TimeoutError()
    for _ in range(3):
        with pytest.raises(DependencyError):
            r.list_services()
    now[0] = 100
    with pytest.raises(DependencyError):
        r.list_services()
    with pytest.raises(CircuitOpen):
        r.list_services()


def test_evidence_happy_path_masked_and_shas_derived(log):
    r, g, fr, fg = mk(log)
    items, missing = collect_evidence(7, "svc-1", WINDOW, render=r, github=g)
    assert missing == [] and {i["source"] for i in items} == {"render_logs", "render_deploys", "render_metrics", "github_diff"}
    assert all(set(i) == {"source", "query", "time", "link", "body"} for i in items)
    assert any("compare/a1a1a1a...c3c3c3c" in c[1] for c in fg.calls)  # last good = dep-1 (dep-2 failed), failing = dep-3
    blob = json.dumps(items)
    assert not any(s in blob for s in LEAKS)
    assert all(e["incident_id"] == 7 for e in log.entries)


def test_ac8_slow_render_degrades_github_still_returned(log):
    now = [0.0]
    r, g, fr, fg = mk(log, fr=Fake(fail=TimeoutError()), breaker=Breaker(3, 30, clock=lambda: now[0]))
    collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)  # failures open the breaker
    items, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)
    m = {x["source"]: x["reason"] for x in missing}
    assert set(m) == {"render_logs", "render_deploys", "render_metrics"} and all("degraded" in v for v in m.values())
    assert "circuit open" in m["render_logs"]
    assert [i["source"] for i in items] == ["github_diff"]


def test_diff_missing_when_render_down_and_shas_unknown(log):
    r, g, *_ = mk(log, fr=Fake(fail=TimeoutError()))
    items, missing = collect_evidence(1, "svc-1", WINDOW, render=r, github=g)
    assert [m["source"] for m in missing if m["source"] == "github_diff"] and "degraded" in str(missing)


def test_metrics_refused_is_missing_not_crash(log):
    fr = Fake(overrides={f"v1/metrics/{m}": (403, {}, b"{}") for m in ("cpu", "memory", "http-requests")})
    r, g, *_ = mk(log, fr=fr)
    items, missing = collect_evidence(1, "svc-1", WINDOW, render=r, github=g)
    assert [m["source"] for m in missing] == ["render_metrics"] and "403" in missing[0]["reason"] and len(items) == 3


def test_parallel_not_sequential(log):
    r, g, *_ = mk(log, fr=Fake(delay=0.4), fg=Fake(delay=0.4))
    t = time.time()
    items, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g, owner_id="own-1")
    # render_logs, deploys, 3 metrics (sequential, 1.2s), diff: sum would be 2.4s+; parallel ~= the metrics chain
    assert len(items) == 4 and time.time() - t < 1.8


def test_call_log_file_has_everything_and_no_tokens(log):
    r, g, *_ = mk(log)
    r.list_services()
    with pytest.raises(Refused):
        r.request("DELETE", "/services/x")
    g.get_repo()
    text = log.path.read_text()
    rows = [json.loads(x) for x in text.splitlines()]
    assert [(x["method"], x["host"], x["path"], x["outcome"]) for x in rows] == [
        ("GET", "api.render.com", "/services", "ok"), ("DELETE", "api.render.com", "/services/x", "refused"),
        ("GET", "api.github.com", "/repos/o/r", "ok")]
    assert FAKE_RENDER not in text and FAKE_GH not in text and "Bearer" not in text


# ---- DB: masked rows only ----
def test_store_evidence_masked_rows(log):
    import psycopg
    from aisre.db import init_schema
    admin = "postgresql://aisre:aisre@localhost:5432/aisre"
    subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)
    with psycopg.connect(admin, autocommit=True) as a:
        if not a.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_adapters'").fetchone():
            a.execute("CREATE DATABASE aisre_test_adapters")
    with psycopg.connect("postgresql://aisre:aisre@localhost:5432/aisre_test_adapters", autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
        init_schema(c)
        inc = c.execute("INSERT INTO incident (symptom, organization) VALUES ('x','acme') RETURNING id").fetchone()[0]
        r, g, *_ = mk(log)
        items, missing = collect_evidence(inc, "svc-1", WINDOW, render=r, github=g)
        items.append({"source": "render_logs", "query": "q", "time": "t", "link": None,
                      "body": f"raw {LEAKS[2]} {LEAKS[0]}"})  # defensive masking at insert
        missing.append({"source": "render_metrics", "reason": "degraded: render circuit open"})
        store_evidence(c, inc, items, missing)
        rows = c.execute("SELECT source, body, missing, missing_reason FROM evidence_item WHERE incident_id=%s", (inc,)).fetchall()
        assert len(rows) == len(items) + 1
        assert not any(s in str(rows) for s in LEAKS)
        assert any(r[2] and r[3] == "degraded: render circuit open" and r[1] is None for r in rows)
