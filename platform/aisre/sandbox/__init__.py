"""Sandbox runner (D8, NFR-21, NFR-24): one git worktree + throwaway no-network containers per Hypothesis test.

Local git only: never pushes, never merges, mounts no credentials.
"""
import hashlib
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

BASE_IMAGE = "python:3.12-slim"
CPUS = "1"            # NFR-05 caps; U13 values set here
MEMORY = "512m"
PIDS = "256"
GATE_TIMEOUT = 120    # seconds, per container run
LABEL = "aisre.sandbox"
CRLF, LF = bytes([13, 10]), bytes([10])
OUT_MAX = 4000        # chars of output kept per gate

_TEST_FILE = re.compile(r"(^|/)(tests?/.*|test_[^/]*\.py|[^/]*_test\.py|conftest\.py|pytest\.ini|tox\.ini)$")
_SKIP = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|unittest\.skip|pytest\.skip\(|importorskip|@skip")


@dataclass
class Sandbox:
    id: str
    clone: Path
    base: str          # base commit sha
    branch: str
    root: Path
    wt: Path
    snapshot: dict = field(default_factory=dict)   # existing test path -> sha256 at base
    locked_path: str | None = None
    locked_sha: str | None = None


def _run_cmd(args, cwd=None, input=None, timeout=None):
    return subprocess.run(args, cwd=cwd, input=input, capture_output=True, timeout=timeout)


def _git(cwd, *args, check=True):
    p = _run_cmd(["git", *args], cwd=cwd)
    if check and p.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.decode(errors='replace')}")
    return p.stdout


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _norm(path) -> str:
    p = str(path).replace("\\", "/")
    return p[2:] if p.startswith("./") else p


def create(repo_clone, base_commit, branch, root=None) -> Sandbox:
    if not branch.startswith("fix/"):
        raise ValueError("sandbox branch must start with fix/")
    clone = Path(repo_clone)
    base = _git(clone, "rev-parse", "--verify", base_commit + "^{commit}").decode().strip()
    sid = uuid.uuid4().hex[:10]
    root = Path(root) if root else Path(tempfile.mkdtemp(prefix="aisre-sbx-"))
    wt = root / "wt"
    _git(clone, "worktree", "add", "-b", branch, str(wt), base)
    sb = Sandbox(sid, clone, base, branch, root, wt)
    for p in _git(clone, "ls-tree", "-r", "--name-only", base).decode().splitlines():
        if _TEST_FILE.search(p):
            sb.snapshot[p] = _sha(_git(clone, "show", f"{base}:{p}"))
    return sb


def lock_test(sb: Sandbox, test_path):
    """NFR-24 step 1: call after the platform saw the new reproduction test fail."""
    p = _norm(test_path)
    raw = (sb.wt / p).read_bytes().replace(CRLF, LF)  # git stores LF (autocrlf)
    sb.locked_path, sb.locked_sha = p, _sha(raw)
    sb.snapshot.pop(p, None)


def is_protected(sb: Sandbox, path) -> bool:
    """For T06's pre-tool-use check: existing test files and the locked test."""
    p = _norm(Path(path).relative_to(sb.wt) if Path(path).is_absolute() else path)
    return p in sb.snapshot or p == sb.locked_path


def _at(sb, commit, path):
    p = _run_cmd(["git", "show", f"{commit}:{path}"], cwd=sb.wt)
    return p.stdout if p.returncode == 0 else None


def check_tamper(sb: Sandbox, commit="HEAD") -> list[str]:
    """NFR-24 step 3: any violation fails the attempt (AC-22)."""
    v = []
    for path, sha in sb.snapshot.items():
        cur = _at(sb, commit, path)
        if cur is None:
            v.append(f"{path}: existing test deleted")
        elif _sha(cur) != sha:
            v.append(f"{path}: existing test modified")
    if sb.locked_path:
        cur = _at(sb, commit, sb.locked_path)
        if cur is None:
            v.append(f"{sb.locked_path}: locked test deleted")
        elif _sha(cur) != sb.locked_sha:
            v.append(f"{sb.locked_path}: locked test modified")
    # skip markers anywhere in test files at the commit (new files, or added to old ones)
    for p in _git(sb.wt, "ls-tree", "-r", "--name-only", commit).decode().splitlines():
        if p.endswith(".py") and _TEST_FILE.search(p):
            cur = (_at(sb, commit, p) or b"").decode(errors="replace")
            was = _at(sb, sb.base, p)
            if len(_SKIP.findall(cur)) > len(_SKIP.findall((was or b"").decode(errors="replace"))):
                v.append(f"{p}: skip/xfail marker added")
    return v


def _docker_args(sb, name, image, mount, cmd):
    # ponytail: no --user; container is cap-dropped, read-only rootfs, no network, mounts only `mount`.
    return ["docker", "run", "--rm", "--name", name, "--label", f"{LABEL}={sb.id}",
            "--network", "none", "--cpus", CPUS, "--memory", MEMORY, "--memory-swap", MEMORY,
            "--pids-limit", PIDS, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp", "-e", "PYTHONPYCACHEPREFIX=/tmp/pyc",
            "-v", f"{Path(mount).as_posix()}:/work", "-w", "/work", image, "sh", "-c", cmd]


def _run(sb, image, mount, cmd, timeout=GATE_TIMEOUT):
    name = f"aisre-sbx-{sb.id}-{uuid.uuid4().hex[:6]}"
    try:
        p = _run_cmd(_docker_args(sb, name, image, mount, cmd), timeout=timeout)
        out = (p.stdout + p.stderr).decode(errors="replace")
        return {"exit_code": p.returncode, "timed_out": False, "output": out[-OUT_MAX:]}
    except subprocess.TimeoutExpired as e:
        return {"exit_code": None, "timed_out": True, "output": ((e.stdout or b"") + (e.stderr or b"")).decode(errors="replace")[-OUT_MAX:]}
    finally:
        _run_cmd(["docker", "rm", "-f", name])  # no-op after a clean --rm exit


def _image(sb, commit):
    """Deps image, built once WITH network from requirements.txt + pytest only (no repo code, wheels only
    so no sdist build scripts run). All gate containers then run with --network none."""
    reqs = _at(sb, commit, "requirements.txt") or b""
    tag = f"aisre-sbx-deps:{_sha(reqs)[:12]}"
    if _run_cmd(["docker", "image", "inspect", tag]).returncode == 0:
        return tag
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "requirements.txt").write_bytes(reqs)
        (Path(d) / "Dockerfile").write_text(
            f"FROM {BASE_IMAGE}\nCOPY requirements.txt /r.txt\n"
            "RUN pip install --no-cache-dir --only-binary=:all: pytest -r /r.txt\n")
        p = _run_cmd(["docker", "build", "-q", "-t", tag, d], timeout=600)
    if p.returncode:
        raise RuntimeError("dependency install failed: " + p.stderr.decode(errors="replace")[-OUT_MAX:])
    return tag


def _gate(res, ok):
    return {"passed": ok, "output": res["output"], "timed_out": res["timed_out"], "exit_code": res["exit_code"]}


def run_gates(sb: Sandbox, fix_commit, import_module=None, timeout=GATE_TIMEOUT) -> dict:
    """FR-11: all three gates on the same commit. Overall pass needs no tamper and all gates passing."""
    fix = _git(sb.wt, "rev-parse", "--verify", fix_commit + "^{commit}").decode().strip()
    tamper = check_tamper(sb, fix)
    result = {"commit": fix, "tamper": tamper, "gates": {}, "passed": False}
    if tamper:
        return result
    image = _image(sb, fix)
    gb, gf = sb.root / "gate-base", sb.root / "gate-fix"
    try:
        _git(sb.clone, "worktree", "add", "--detach", str(gb), sb.base)
        _git(sb.clone, "worktree", "add", "--detach", str(gf), fix)
        pytest = "python -m pytest -q -p no:cacheprovider"
        # gate 1: locked reproduction test fails without the Fix (exit 1 = test failure) and passes with it
        lp = sb.locked_path
        (gb / lp).parent.mkdir(parents=True, exist_ok=True)
        (gb / lp).write_bytes(_at(sb, fix, lp))
        r0 = _run(sb, image, gb, f"{pytest} {lp}", timeout)
        r1 = _run(sb, image, gf, f"{pytest} {lp}", timeout)
        g1 = _gate(r1, r0["exit_code"] == 1 and r1["exit_code"] == 0)
        g1["output"] = f"[base exit={r0['exit_code']}]\n{r0['output']}\n[fix exit={r1['exit_code']}]\n{r1['output']}"[-OUT_MAX:]
        g1["timed_out"] = r0["timed_out"] or r1["timed_out"]
        # gate 2: whole existing suite at the Fix commit
        r2 = _run(sb, image, gf, pytest, timeout)
        # gate 3: build (deps installed in image), compile, import
        cmd = "python -m compileall -q ."
        if import_module:
            assert re.fullmatch(r"[\w.]+", import_module)
            cmd += f""" && python -c "import importlib; importlib.import_module('{import_module}')\""""
        r3 = _run(sb, image, gf, cmd, timeout)
        result["gates"] = {"repro_flips": g1, "existing_suite": _gate(r2, r2["exit_code"] == 0),
                           "build": _gate(r3, r3["exit_code"] == 0)}
    finally:
        for g in (gb, gf):
            _git(sb.clone, "worktree", "remove", "--force", str(g), check=False)
    result["passed"] = all(g["passed"] for g in result["gates"].values())
    return result


def destroy(sb: Sandbox, keep_branch=True):
    """Idempotent: containers, worktrees, scratch dir, optionally the branch."""
    ids = _run_cmd(["docker", "ps", "-aq", "--filter", f"label={LABEL}={sb.id}"]).stdout.decode().split()
    if ids:
        _run_cmd(["docker", "rm", "-f", *ids])
    for w in (sb.wt, sb.root / "gate-base", sb.root / "gate-fix"):
        _git(sb.clone, "worktree", "remove", "--force", str(w), check=False)
    _git(sb.clone, "worktree", "prune", check=False)
    shutil.rmtree(sb.root, ignore_errors=True)
    if not keep_branch:
        _git(sb.clone, "branch", "-D", sb.branch, check=False)
