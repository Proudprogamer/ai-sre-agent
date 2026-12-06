import json
import subprocess
import time
from pathlib import Path

import pytest

from aisre.adapters import CallLog, GitHubAdapter, RenderAdapter, Refused, collect_evidence, store_evidence
from aisre.adapters.core import Breaker, CircuitOpen, DependencyError, MissingCredentials, urllib_transport

ROOT = Path(__file__).resolve().parents[2]
FAKE_RENDER, FAKE_GH = "rnd_FAKEKEYFAKEKEYFAKEKEY0000", "ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0001"
WINDOW = ("2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z")
LEAKS = ["ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000", "fakeuser:fakepass", "fake.person@example.invalid"]
LOGLINES = [{"timestamp": "t1", "labels": [{"name": "level", "value": "error"}], "message": f"boot GITHUB_TOKEN={LEAKS[0]} db postgres://{LEAKS[1]}@fake-host.invalid:5432/fakedb"},
            {"timestamp": "t2", "message": f"user {LEAKS[2]} hit 500"}]
DEPLOYS = [{"deploy": {"id": "dep-3", "status": "live", "createdAt": "2026-01-03", "trigger": "new_commit", "commit": {"id": "c3c3c3c", "message": "bad"}}},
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
                "v1/logs": {"logs": LOGLINES, "hasMore": True}, "v1/metrics/cpu": [1], "v1/metrics/memory": [2],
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


def test_push_fix_branch(log, repo, tmp_path):
    bare, work, _ = repo
    _, g, _, _ = mk(log)
    seen = []
    real = subprocess.run
    def run(c, **k):
        seen.append((c, k["env"]))
        return real(c, **k)
    cmd = g.push_fix_branch(work, "fix/inc-1-h1", incident_id=1, run=run, allowed_push_url=str(bare))
    argv, env = seen[-1]
    assert argv == cmd and cmd[0] == "git" and cmd[-4:] == ["push", "--no-verify", "origin",
                                                          "refs/heads/fix/inc-1-h1:refs/heads/fix/inc-1-h1"]
    assert "credential.helper=" in cmd and any(a.startswith("core.hooksPath=") for a in cmd)
    assert FAKE_GH not in " ".join(cmd) and env["GITHUB_TOKEN"] == FAKE_GH  # token only in child env
    assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_TERMINAL_PROMPT"] == "0"
    assert seen[0][0] == ["git", "remote", "get-url", "--push", "origin"]
    out = subprocess.run(["git", "-C", str(bare), "branch", "--list"], capture_output=True, text=True).stdout
    assert "fix/inc-1-h1" in out and "master" not in out and "main" not in out
    e = log.entries[-1]
    assert (e["method"], e["path"], e["outcome"], e["incident_id"]) == ("PUSH", "refs/heads/fix/inc-1-h1", "ok", 1)
    assert FAKE_GH not in log.path.read_text()


def test_push_env_scrubbed(log, repo, monkeypatch):
    bare, work, _ = repo
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_SSH_COMMAND", "evil")
    _, g, _, _ = mk(log)
    envs = []
    g.push_fix_branch(work, "fix/inc-1-h1", run=lambda c, **k: (envs.append(k["env"]), subprocess.run(c, **k))[1],
                      allowed_push_url=str(bare))
    assert all("GIT_DIR" not in e and "GIT_SSH_COMMAND" not in e for e in envs)


def test_push_wrong_remote_refused(log, repo):
    _, work, _ = repo
    _, g, _, _ = mk(log)
    calls = []
    real = subprocess.run
    with pytest.raises(Refused):
        g.push_fix_branch(work, "fix/a", run=lambda c, **k: (calls.append(c), real(c, **k))[1])
    assert len(calls) == 1 and calls[0][1] == "remote" and log.entries[-1]["outcome"] == "refused"


def test_push_needs_token(log, repo, monkeypatch):
    bare, work, _ = repo
    monkeypatch.delenv("GITHUB_TOKEN")
    _, g, _, _ = mk(log)
    with pytest.raises(MissingCredentials):
        g.push_fix_branch(work, "fix/a", run=lambda *a, **k: pytest.fail("ran"), allowed_push_url=str(bare))


def test_github_url_default_allowed(log):
    class P: returncode, stdout = 0, "https://github.com/o/r.git\n"
    _, g, _, _ = mk(log)
    got = []
    g.push_fix_branch(".", "fix/a", run=lambda c, **k: (got.append(c), P())[1])
    assert len(got) == 2 and got[1][-3:-1] == ["--no-verify", "origin"]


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


# ---- review fixes ----
def test_redirect_not_followed_fake(log):
    calls = []
    def t(m, url, h, to):
        calls.append(url)
        return 302, {"Location": "http://evil.invalid/x"}, b""
    r = RenderAdapter(transport=t, log=log, sleep=lambda s: None)
    with pytest.raises(DependencyError) as e:
        r.list_services()
    assert e.value.status == 302 and len(calls) == 1 and log.entries[-1]["outcome"] == "redirect_refused"


def test_redirect_not_followed_real_urllib():
    import http.server, threading
    hits = {"evil": [], "good": []}
    def handler(kind, loc):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits[kind].append(self.headers.get("Authorization"))
                self.send_response(302 if loc else 200)
                if loc:
                    self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
            def log_message(self, *a): pass
        return H
    evil = http.server.HTTPServer(("127.0.0.1", 0), handler("evil", None))
    good = http.server.HTTPServer(("127.0.0.1", 0), handler("good", f"http://127.0.0.1:{evil.server_port}/x"))
    for sv in (evil, good):
        threading.Thread(target=sv.serve_forever, daemon=True).start()
    status, _, _ = urllib_transport("GET", f"http://127.0.0.1:{good.server_port}/", {"Authorization": "Bearer x"}, 5)
    evil.shutdown(); good.shutdown()
    assert status == 302 and len(hits["good"]) == 1 and hits["evil"] == []


@pytest.mark.parametrize("exc", [__import__("http.client").client.RemoteDisconnected("x"), ValueError("bad url")])
def test_transport_exceptions_are_failures(log, exc):
    br = Breaker(1, 30)
    r, *_ = mk(log, fr=Fake(fail=exc), breaker=br)
    with pytest.raises(DependencyError):
        r.list_services()
    assert log.entries[0]["outcome"] == "error" and br.opened_at is not None


@pytest.mark.parametrize("ra,expect", [("nan", 0.5), ("inf", 0.5), ("-5", 0.0), ("999", 5.0), ("abc", 0.5)])
def test_retry_after_clamped(log, ra, expect):
    seq = [(503, {"Retry-After": ra}, b""), (200, {}, b"{}")]
    sleeps = []
    RenderAdapter(transport=lambda *a: seq.pop(0), log=log, sleep=sleeps.append).list_services()
    assert sleeps == [expect]


def test_partial_metrics_adds_missing_entry(log):
    fr = Fake(overrides={"v1/metrics/memory": (403, {}, b"{}")})
    r, g, *_ = mk(log, fr=fr)
    items, missing = collect_evidence(1, "svc-1", WINDOW, render=r, github=g)
    assert any(i["source"] == "render_metrics" for i in items)
    assert [(m["source"], m["reason"]) for m in missing] == [("render_metrics", "degraded: partial (memory)")]


def test_logs_query_shape_and_hasmore(log):
    r, g, fr, _ = mk(log)
    items, _ = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)
    url = next(c[1] for c in fr.calls if "/logs" in c[1])
    assert "ownerId=own-1" in url and "resource=svc-1" in url and "limit=100" in url
    lg = next(i for i in items if i["source"] == "render_logs")
    assert "hasMore=True" in lg["query"] and "truncated" in lg["body"] and "level=error" in lg["body"]


def test_same_commit_gives_empty_diff_item(log):
    ds = [{"deploy": {"id": "d2", "status": "live", "createdAt": "2", "trigger": "service_updated", "commit": {"id": "c3c3c3c"}}},
          {"deploy": {"id": "d1", "status": "deactivated", "createdAt": "1", "commit": {"id": "c3c3c3c"}}}]
    r, g, fr, fg = mk(log, fr=Fake(overrides={"deploys": ds}))
    items, missing = collect_evidence(1, "svc-1", WINDOW, render=r, github=g)
    d = next(i for i in items if i["source"] == "github_diff")
    assert d["body"] == "same commit c3c3c3c on both deploys; the change between them is not in git (trigger: service_updated)"
    assert missing == [] and fg.calls == []
    assert "trigger=service_updated" in next(i for i in items if i["source"] == "render_deploys")["body"]


def test_refused_and_no_owner_reasons(log):
    r, g, *_ = mk(log)
    r.list_deploys = lambda *a, **k: r.request("POST", "/services/x/deploys")
    _, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)
    assert next(m["reason"] for m in missing if m["source"] == "render_deploys").startswith("refused by allowlist")
    r2, g2, *_ = mk(log, fr=Fake(overrides={"v1/services/svc-1": {"id": "svc-1"}}))
    _, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r2, github=g2)
    assert "ownerId" in next(m["reason"] for m in missing if m["source"] == "render_logs")


def test_overall_deadline(log):
    r, g, *_ = mk(log, fr=Fake(delay=1.5), fg=Fake(delay=1.5))
    t = time.time()
    items, missing = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g,
                                      owner_id="o", timeout=0.4)
    assert time.time() - t < 1.2 and items == [] and all("timed out" in m["reason"] for m in missing) and len(missing) == 4


def test_mask_before_truncate(log):
    secret = "ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"
    patch = "x" * 3990 + f" TOKEN={secret}"  # secret straddles the 4000 cut
    fg = Fake(overrides={"compare/a1a1a1a...c3c3c3c": {"ahead_by": 1, "files": [{"filename": "f", "patch": patch}]}})
    r, g, *_ = mk(log, fg=fg)
    items, _ = collect_evidence(1, "svc-1", WINDOW, "a1a1a1a", "c3c3c3c", render=r, github=g)
    assert "ghp_FAKE" not in next(i for i in items if i["source"] == "github_diff")["body"]


@pytest.mark.parametrize("path", ["/repos/./r", "/repos/o/..", "/repos/../r/commits/abc1234", "/repos/o/r/compare/a..b...c",
                                  "/repos/o/r/compare/a...b...c", "/repos/o/r/compare/a...", "/repos/o/r/compare/...b",
                                  "/repos/o/r/compare/a....b"])
def test_github_regex_tight(log, path):
    _, g, _, fg = mk(log)
    with pytest.raises(Refused):
        g.request("GET", path)
    assert fg.calls == []


def test_github_compare_slash_refs_ok(log):
    _, g, _, fg = mk(log)
    g.compare("fix/x", "main")
    assert len(fg.calls) == 1
