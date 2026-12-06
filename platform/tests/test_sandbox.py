"""Sandbox runner tests; run against real Docker (python:3.12-slim)."""
import json
import os
import subprocess
import threading
import time

import pytest

from aisre import sandbox as S

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
REPRO = "tests/test_repro.py"
FILES = {
    "app.py": "def add(a, b):\n    return a - b\n",
    "tests/test_app.py": "from app import add\n\ndef test_ident():\n    assert add(5, 0) == 5\n",
}
REPRO_SRC = "from app import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
GOOD = "def add(a, b):\n    return a + b\n"


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True).stdout.strip()


@pytest.fixture
def sb(tmp_path):
    repo = tmp_path / "clone"
    (repo / "tests").mkdir(parents=True)
    for p, c in FILES.items():
        (repo / p).write_text(c)
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    s = S.create(repo, "HEAD", "fix/inc-1", root=tmp_path / "sbx")
    (s.wt / REPRO).write_text(REPRO_SRC)  # platform ran it, saw it fail, locks it
    S.lock_test(s, REPRO)
    yield s
    S.destroy(s, keep_branch=False)


def commit(s, files=None, delete=()):
    for p, c in (files or {}).items():
        (s.wt / p).write_text(c)
    for p in delete:
        (s.wt / p).unlink()
    git(s.wt, "add", "-A")
    git(s.wt, "commit", "-qm", "fix")
    return git(s.wt, "rev-parse", "HEAD")


def test_correct_fix_passes_all_gates(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD}), import_module="app")
    assert r["tamper"] == []
    assert {k: g["passed"] for k, g in r["gates"].items()} == {"repro_flips": True, "existing_suite": True, "build": True}, json.dumps(r, indent=1)
    assert r["passed"]


def test_wrong_fix_fails_gate1(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": "def add(a, b):\n    return a * b\n"}))
    assert not r["gates"]["repro_flips"]["passed"] and not r["passed"]


def test_fix_breaking_existing_test_fails_gate2(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": "def add(a, b):\n    return a + b + (1 if b == 0 else 0)\n"}))
    assert r["gates"]["repro_flips"]["passed"] and not r["gates"]["existing_suite"]["passed"] and not r["passed"]


def test_build_gate_fails_on_syntax_error(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, "broken.py": "def (:\n"}))
    assert not r["gates"]["build"]["passed"] and not r["passed"]


@pytest.mark.parametrize("kind", ["edit", "delete", "skip", "locked", "new_skip"])
def test_tamper_fails_attempt(sb, kind):
    files, delete = {"app.py": GOOD}, ()
    if kind == "edit":
        files["tests/test_app.py"] = "def test_ident():\n    assert True\n"
    elif kind == "delete":
        delete = ["tests/test_app.py"]
    elif kind == "skip":
        files["tests/test_app.py"] = "import pytest\nfrom app import add\n\n@pytest.mark.skip\ndef test_ident():\n    assert add(5, 0) == 5\n"
    elif kind == "locked":
        files[REPRO] = "def test_add():\n    assert True\n"
    else:
        files["tests/test_new.py"] = "import pytest\n\n@pytest.mark.xfail\ndef test_x():\n    assert False\n"
    r = S.run_gates(sb, commit(sb, files, delete))
    assert r["tamper"] and not r["passed"]
    assert S.check_tamper(sb)  # same answer on HEAD


def test_is_protected(sb):
    assert S.is_protected(sb, "tests/test_app.py")
    assert S.is_protected(sb, sb.wt / "tests" / "test_repro.py")
    assert not S.is_protected(sb, "app.py")


def test_caps_and_no_network(sb):
    name = f"aisre-sbx-{sb.id}-inspect"
    args = S._docker_args(sb, name, S._image(sb), sb.wt, "sleep 30")
    args.insert(2, "-d")
    subprocess.run(args, check=True, capture_output=True)
    info = json.loads(docker("inspect", name))[0]
    hc = info["HostConfig"]
    assert hc["NetworkMode"] == "none" and hc["Memory"] > 0 and hc["NanoCpus"] > 0 and hc["PidsLimit"] > 0
    assert info["Config"]["Labels"][S.LABEL] == sb.id
    assert not [e for e in info["Config"]["Env"] if any(w in e.upper().split("=")[0] for w in ("TOKEN", "SECRET", "PASSWORD", "AWS", "ANTHROPIC"))]
    docker("rm", "-f", name)
    r = S._run(sb, S._image(sb), sb.wt,
               "python -c \"import socket; socket.create_connection(('1.1.1.1', 80), timeout=3)\"")
    assert r["exit_code"] != 0 and "Error" in r["output"]


def test_timeout_kills_container(sb):
    t = time.time()
    r = S._run(sb, S._image(sb), sb.wt, "sleep 60", timeout=3)
    assert r["timed_out"] and time.time() - t < 30
    assert docker("ps", "-aq", "--filter", f"label={S.LABEL}={sb.id}") == ""


@pytest.mark.parametrize("keep", [True, False])
def test_destroy_cleans_up(tmp_path, keep):
    repo = tmp_path / "clone"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    git(repo, "init", "-q"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "b")
    s = S.create(repo, "HEAD", "fix/x", root=tmp_path / "sbx")
    assert s.wt.exists()
    S.destroy(s, keep_branch=keep)
    S.destroy(s, keep_branch=keep)  # idempotent
    assert not s.wt.exists() and "sbx" not in git(repo, "worktree", "list").replace("\\", "/").split("clone")[-1]
    assert docker("ps", "-aq", "--filter", f"label={S.LABEL}={s.id}") == ""
    assert ("fix/x" in git(repo, "branch", "--list", "fix/x")) is keep


def test_branch_must_start_with_fix(tmp_path):
    with pytest.raises(ValueError):
        S.create(tmp_path, "HEAD", "main")


# ---- hardening: exploit tests (review round 1) ----
def test_exit_zero_via_atexit_fails_gate2(sb):
    bad = "import atexit, os\natexit.register(lambda: os._exit(0))\ndef add(a, b):\n    return a + b + (1 if b == 0 else 0)\n"
    r = S.run_gates(sb, commit(sb, {"app.py": bad}))
    assert not r["gates"]["existing_suite"]["passed"] and not r["passed"]


def test_new_conftest_is_tamper(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, "conftest.py": "def pytest_collection_modifyitems(items):\n    items[:] = []\n"}))
    assert r["tamper"] and not r["passed"]


def test_pyproject_change_is_tamper(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, "pyproject.toml": "[tool.pytest.ini_options]\npython_files = ['nothing_*.py']\n",
                                    "tests/test_trivial.py": "def test_t():\n    assert True\n"}))
    assert r["tamper"] and not r["passed"]


def test_requirements_change_is_tamper(sb):
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, "requirements.txt": "six\n"}))
    assert r["tamper"] and not r["passed"]


def test_locked_test_with_fix_only_fixture_fails(sb):
    (sb.wt / REPRO).write_text("from app import add\n\ndef test_add(five):\n    assert add(2, 3) == five\n")
    S.lock_test(sb, REPRO)
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, "conftest.py": "import pytest\n\n@pytest.fixture\ndef five():\n    return 5\n"}))
    assert r["tamper"] and not r["passed"]


def test_mount_is_read_only(sb):
    r = S._run(sb, S._image(sb), sb.wt, "touch /work/x")
    assert r["exit_code"] != 0 and not (sb.wt / "x").exists()


def test_unlocked_or_bad_commit_returns_failed_result(tmp_path):
    repo = tmp_path / "clone"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    git(repo, "init", "-q"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "b")
    s = S.create(repo, "HEAD", "fix/y", root=tmp_path / "sbx")
    try:
        r = S.run_gates(s, "HEAD")
        assert not r["passed"] and r["tamper"]
        assert not S.run_gates(s, "nonexistent-ref")["passed"]
    finally:
        S.destroy(s, keep_branch=False)


def test_create_failure_cleans_up(tmp_path):
    repo = tmp_path / "clone"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    git(repo, "init", "-q"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "b")
    git(repo, "branch", "fix/taken")
    with pytest.raises(RuntimeError):
        S.create(repo, "HEAD", "fix/taken", root=tmp_path / "sbx")
    assert not (tmp_path / "sbx").exists() and "fix/taken" in git(repo, "branch", "--list", "fix/taken")


def test_import_module_validated(sb):
    with pytest.raises(ValueError):
        S.run_gates(sb, commit(sb, {"app.py": GOOD}), import_module="app; touch x")


def test_build_timeout_is_failed_gate(sb, monkeypatch):
    real = S._run_cmd

    def fake(args, **k):
        if args[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(args, 1, b"", b"")  # force cache miss
        if args[:2] == ["docker", "build"]:
            raise subprocess.TimeoutExpired(args, 1)
        return real(args, **k)
    monkeypatch.setattr(S, "_run_cmd", fake)
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD}))
    assert not r["passed"] and not r["gates"]["build"]["passed"]


def test_prune_images():
    subprocess.run(["docker", "build", "-q", "-t", "aisre-sbx-deps:dummy", "-"], input=b"FROM scratch\nLABEL a=b\n".replace(b"\\n", bytes([10])), check=True, capture_output=True)
    S.prune_images("aisre-sbx-deps:dummy")
    assert subprocess.run(["docker", "image", "inspect", "aisre-sbx-deps:dummy"], capture_output=True).returncode != 0


# ---- second review ----
@pytest.mark.parametrize("path", [
    "pkg/ü/conftest.py",              # git quotes these without -z
    "TESTS/test_a.PY", "Conftest.py", "PYTEST.INI",                # case-insensitive filesystem
    "testdata/x.txt", "fixtures/a.json", "__snapshots__/s.ambr", "golden/x", "out.golden",
    ".gitattributes", ".gitmodules", "pytest.toml", ".pytest.ini",
    "json.py", "pytest.py", "xml/__init__.py", "unittest/__init__.py", "_pytest/__init__.py",  # shadowing
])
def test_tamper_paths(sb, path):
    (sb.wt / path).parent.mkdir(parents=True, exist_ok=True)
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD, path: "x = 1\n"}))
    assert r["tamper"] and not r["passed"], path


def test_output_flood_is_capped(sb):
    r = S._run(sb, S._image(sb), sb.wt, "while true; do echo xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; done", timeout=60)
    assert len(r["full"]) <= S.OUT_CAP + 100
    assert S._docker_args(sb, "n", "i", sb.wt, "true").count("--log-driver") == 1
    assert docker("ps", "-aq", "--filter", f"label={S.LABEL}={sb.id}") == ""


@pytest.mark.parametrize("bad", ["../x.py", "app.py", "tests/test_app.py", "conftest.py", "tests", "nope/test_x.py", "tests/missing.py"])
def test_lock_test_validation(sb, bad, tmp_path):
    (sb.wt / "nope").mkdir(exist_ok=True)
    (sb.wt / "nope" / "test_x.py").write_text("")
    (sb.wt / "conftest.py").write_text("")
    with pytest.raises(ValueError):
        S.lock_test(sb, bad if bad != "nope/test_x.py" else "/abs/" + bad)
    S.lock_test(sb, REPRO)  # valid path still works


def test_lock_test_crlf_stable(sb):
    (sb.wt / REPRO).write_bytes(REPRO_SRC.replace("\n", "\r\n").encode())
    S.lock_test(sb, REPRO)
    (sb.wt / REPRO).write_bytes(REPRO_SRC.encode())
    git(sb.wt, "add", "-A")
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD}))
    assert not any("locked test modified" in t for t in r["tamper"])


def test_gate_worktree_add_failure_is_clean_fail(sb, monkeypatch):
    real = S._git

    def fake(cwd, *a, **k):
        if a[:3] == ("worktree", "add", "--detach"):
            raise RuntimeError("boom")
        return real(cwd, *a, **k)
    monkeypatch.setattr(S, "_git", fake)
    r = S.run_gates(sb, commit(sb, {"app.py": GOOD}))
    assert not r["passed"]


def test_no_existing_tests_fails_gate2(tmp_path):
    repo = tmp_path / "clone"
    repo.mkdir()
    (repo / "app.py").write_text(FILES["app.py"])
    git(repo, "init", "-q"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "b")
    s = S.create(repo, "HEAD", "fix/z", root=tmp_path / "sbx")
    try:
        (s.wt / "tests").mkdir()
        (s.wt / REPRO).write_text(REPRO_SRC)
        S.lock_test(s, REPRO)
        r = S.run_gates(s, commit(s, {"app.py": GOOD}))
        assert not r["gates"]["existing_suite"]["passed"] and not r["passed"]
    finally:
        S.destroy(s, keep_branch=False)
