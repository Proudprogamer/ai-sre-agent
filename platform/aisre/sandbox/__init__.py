"""Sandbox runner (D8, NFR-21, NFR-24): one git worktree + throwaway no-network containers per Hypothesis test.

Local git only: never pushes, never merges, mounts no credentials.
"""
import hashlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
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
OUT_CAP = 1_000_000   # bytes captured per container run (flood guard)

# Test files, test data and anything that can change what/how tests run: a Fix touching these is tamper
# (NFR-24). Dependency changes (requirements*.txt) must be escalated to the engineer, not tested. Edit here.
INFRA_DIRS = ("tests?", "fixtures?", "testdata", "test_data", "testing", "__snapshots__", "snapshots?", "golden")
INFRA_FILES = (r"test_[^/]*\.py", r"[^/]*_test\.py", r"conftest\.py", r"pytest\.ini", r"\.pytest\.ini", r"pytest\.toml",
               r"\.pytest\.toml", r"tox\.ini", r"setup\.cfg", r"pyproject\.toml", r"sitecustomize\.py",
               r"usercustomize\.py", r"[^/]*\.pth", r"[^/]*\.golden", r"requirements[^/]*\.txt", r"\.gitattributes",
               r"\.gitmodules")
_INFRA = re.compile(rf"(^|/)(({'|'.join(INFRA_DIRS)})/.*|{'|'.join(INFRA_FILES)})$", re.I)  # re.I: Windows/macOS FS
# A Fix may not add a top-level module/package shadowing the test framework or the stdlib.
SHADOW = set(sys.stdlib_module_names) | {"pytest", "_pytest", "pluggy", "iniconfig", "packaging", "unittest", "xml"}
_LOCKABLE = re.compile(r"(^|/)test_[^/]*\.py$|^tests/.*\.py$", re.I)
PYTEST_PIN = "pytest==8.3.4"
_PYTEST = "python -m pytest -q -o addopts= -p no:cacheprovider -rA"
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
    return hashlib.sha256(b.replace(CRLF, LF)).hexdigest()  # same EOL normalisation at lock and at check


def _norm(path) -> str:
    p = str(path).replace("\\", "/")
    return p[2:] if p.startswith("./") else p


def create(repo_clone, base_commit, branch, root=None) -> Sandbox:
    if not branch.startswith("fix/"):
        raise ValueError("sandbox branch must start with fix/")
    clone = Path(repo_clone)
    base = _git(clone, "rev-parse", "--verify", base_commit + "^{commit}").decode().strip()
    made = root is None
    root = Path(tempfile.mkdtemp(prefix="aisre-sbx-")) if made else Path(root)
    wt = root / "wt"
    try:
        _git(clone, "worktree", "add", "-b", branch, str(wt), base)
    except BaseException:
        if made:
            shutil.rmtree(root, ignore_errors=True)
        raise
    sb = Sandbox(uuid.uuid4().hex[:10], clone, base, branch, root, wt)
    try:
        for p in _git(clone, "ls-tree", "-z", "-r", "--name-only", base).decode().split("\0"):
            if p and _INFRA.search(p):
                sb.snapshot[p] = _sha(_git(clone, "show", f"{base}:{p}"))
    except BaseException:
        destroy(sb, keep_branch=False)
        raise
    return sb


def lock_test(sb: Sandbox, test_path):
    """NFR-24 step 1: call after the platform saw the new reproduction test fail."""
    p = _norm(test_path)
    f = sb.wt / p
    try:
        inside = f.resolve().relative_to(sb.wt.resolve())
    except ValueError:
        inside = None
    if (inside is None or Path(p).is_absolute() or ".." in Path(p).parts or not _LOCKABLE.search(p)
            or Path(p).name.lower() in ("conftest.py", "sitecustomize.py", "usercustomize.py")
            or f.is_symlink() or not f.is_file() or _at(sb, sb.base, p) is not None):
        raise ValueError(f"cannot lock {test_path!r}: need a new regular test file inside the worktree")
    sb.locked_path, sb.locked_sha = p, _sha(f.read_bytes())
    sb.snapshot.pop(p, None)


def is_protected(sb: Sandbox, path) -> bool:
    """For T06's pre-tool-use check: existing test files and the locked test."""
    p = _norm(Path(path).relative_to(sb.wt) if Path(path).is_absolute() else path)
    return p in sb.snapshot or p.lower() == (sb.locked_path or "").lower()


def _at(sb, commit, path):
    p = _run_cmd(["git", "show", f"{commit}:{path}"], cwd=sb.wt)
    return p.stdout if p.returncode == 0 else None


def check_tamper(sb: Sandbox, commit="HEAD") -> list[str]:
    """NFR-24 step 3 (AC-22): diff base->commit; any test/test-infra path touched is a violation, except the
    locked reproduction test (exact path) while its hash still matches. Any violation fails the attempt."""
    v = []
    if not sb.locked_path:
        return ["reproduction test was never locked"]
    tok = _git(sb.wt, "diff", "-z", "--name-status", "--no-renames", sb.base, commit).decode().split("\0")
    for status, path in zip(tok[0::2], tok[1::2]):
        if path != sb.locked_path and _INFRA.search(path):
            v.append(f"{path}: test/test-infrastructure path touched ({status})")
        if status == "A" and path.split("/")[0].split(".")[0].lower() in SHADOW:
            v.append(f"{path}: shadows a framework/stdlib module")
    cur = _at(sb, commit, sb.locked_path)
    if cur is None:
        v.append(f"{sb.locked_path}: locked test missing")
    elif _sha(cur) != sb.locked_sha:
        v.append(f"{sb.locked_path}: locked test modified")
    elif _SKIP.search(cur.decode(errors="replace")):
        v.append(f"{sb.locked_path}: skip/xfail marker in locked test")
    for path, sha in sb.snapshot.items():  # belt and braces with the diff rule
        old = _at(sb, commit, path)
        if old is None or _sha(old) != sha:
            v.append(f"{path}: existing test changed or deleted")
    return list(dict.fromkeys(v))


def _docker_args(sb, name, image, mount, cmd):
    # ponytail: no --user; container is cap-dropped, read-only rootfs, no network, mounts only `mount`.
    return ["docker", "run", "--rm", "--name", name, "--label", f"{LABEL}={sb.id}",
            "--network", "none", "--log-driver", "none", "--cpus", CPUS, "--memory", MEMORY, "--memory-swap", MEMORY,
            "--pids-limit", PIDS, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--read-only", "--tmpfs", "/tmp", "-e", "PYTHONPYCACHEPREFIX=/tmp/pyc",
            "-e", "PYTEST_ADDOPTS=", "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
            "-v", f"{Path(mount).as_posix()}:/work:ro", "-w", "/work", image, "sh", "-c", cmd]


def _run(sb, image, mount, cmd, timeout=GATE_TIMEOUT):
    name = f"aisre-sbx-{sb.id}-{uuid.uuid4().hex[:6]}"
    try:
        capped = f"{{ ( {cmd} ); echo $? > /tmp/rc; }} 2>&1 | head -c {OUT_CAP}; exit $(cat /tmp/rc 2>/dev/null || echo 1)"
        p = _run_cmd(_docker_args(sb, name, image, mount, capped), timeout=timeout)
        out = (p.stdout + p.stderr).decode(errors="replace")
        return {"exit_code": p.returncode, "timed_out": False, "output": out[-OUT_MAX:], "full": out}
    except subprocess.TimeoutExpired as e:
        return {"exit_code": None, "timed_out": True, "output": ((e.stdout or b"") + (e.stderr or b"")).decode(errors="replace")[-OUT_MAX:], "full": ""}
    finally:
        _run_cmd(["docker", "rm", "-f", name])  # no-op after a clean --rm exit


def _image(sb):
    """Deps image from the BASE commit's requirements.txt (a Fix cannot change it), built once WITH network
    from requirements + pinned pytest only (no repo code; wheels only so no sdist build scripts run).
    All gate containers then run with --network none."""
    reqs = _at(sb, sb.base, "requirements.txt") or b""
    tag = f"aisre-sbx-deps:{_sha(reqs + PYTEST_PIN.encode())[:12]}"
    if _run_cmd(["docker", "image", "inspect", tag]).returncode == 0:
        return tag
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "requirements.txt").write_bytes(reqs)
        (Path(d) / "Dockerfile").write_text(
            f"FROM {BASE_IMAGE}\nCOPY requirements.txt /r.txt\n"
            f"RUN pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: {PYTEST_PIN} -r /r.txt\n")
        try:
            p = _run_cmd(["docker", "build", "-q", "-t", tag, d], timeout=600)
        except subprocess.TimeoutExpired:
            raise RuntimeError("dependency install timed out")
    if p.returncode:
        raise RuntimeError("dependency install failed: " + p.stderr.decode(errors="replace")[-OUT_MAX:])
    return tag


def prune_images(pattern="aisre-sbx-deps:*"):
    """Remove cached deps images. Not called automatically; the worker/operator calls it when disk matters."""
    ids = _run_cmd(["docker", "images", "-q", "--filter", f"reference={pattern}"]).stdout.decode().split()
    if ids:
        _run_cmd(["docker", "rmi", "-f", *dict.fromkeys(ids)])


_SUMMARY = re.compile(r"^=*\s*((?:\d+ \w+(?:, )?)+)(?: \([^)]*\))?\s+in [\d.]+s", re.M)


def _pytest(r, nonce):
    """Parse a `pytest -rA --junitxml` run (stdout + the XML cat'ed after a marker). Returns counts or None if
    the run is malformed or stdout and XML disagree (e.g. os._exit(0) before the real summary)."""
    out = r["full"]
    head, _, xml = out.partition(f"@@XML-{nonce}@@")
    m = _SUMMARY.findall(head)
    if not m:
        return None
    c = {}
    for n, k in re.findall(r"(\d+) (\w+)", m[-1]):
        c[{"error": "errors", "warning": "warnings"}.get(k, k)] = int(n)
    try:
        ts = ET.fromstring(xml.strip())
        ts = ts if ts.tag == "testsuite" else ts.find("testsuite")
        x = {k: int(ts.get(k)) for k in ("tests", "failures", "errors", "skipped")}
    except Exception:
        return None
    if (x["tests"], x["failures"], x["errors"], x["skipped"]) != (
            c.get("passed", 0) + c.get("failed", 0) + c.get("errors", 0) + c.get("skipped", 0) + c.get("xfailed", 0) + c.get("xpassed", 0),
            c.get("failed", 0), c.get("errors", 0), c.get("skipped", 0) + c.get("xfailed", 0)):
        return None
    return c


def _clean(c, passed=0, failed=0):
    """Counts show exactly `passed`/`failed` and nothing skipped, errored, xfailed, xpassed or deselected."""
    return c is not None and c.get("passed", 0) >= passed and c.get("failed", 0) == failed and not any(
        c.get(k, 0) for k in ("errors", "skipped", "xfailed", "xpassed", "deselected"))


def _with_xml(args, nonce):
    # ponytail: ceiling - Fix code runs in the same process as pytest (and can read this command line), so it can
    # forge results on purpose. Nonce + stdout/XML cross-check only stop accidents and lazy gaming; the real
    # defence is the human diff review at checkpoint 2. Plugin autoload stays disabled (no allowlist yet).
    return f"{_PYTEST} --junitxml=/tmp/j.xml {args}; rc=$?; echo; echo @@XML-{nonce}@@; cat /tmp/j.xml; exit $rc"


def _gate(res, ok):
    return {"passed": bool(ok), "output": res["output"], "timed_out": res["timed_out"], "exit_code": res["exit_code"]}


def _failed(fix, tamper=(), msg=""):
    g = {"passed": False, "output": msg, "timed_out": False, "exit_code": None}
    return {"commit": fix, "tamper": list(tamper), "gates": {"build": g} if msg else {}, "passed": False}


def run_gates(sb: Sandbox, fix_commit, import_module=None, timeout=GATE_TIMEOUT) -> dict:
    """FR-11: all three gates on the same commit. Overall pass needs no tamper and all gates passing."""
    if import_module is not None and not re.fullmatch(r"[\w.]+", import_module):
        raise ValueError("bad import_module")
    p = _run_cmd(["git", "rev-parse", "--verify", f"{fix_commit}^{{commit}}"], cwd=sb.wt)
    if p.returncode:
        return _failed(fix_commit, ["fix commit not found"])
    fix = p.stdout.decode().strip()
    tamper = check_tamper(sb, fix)
    if tamper:
        return _failed(fix, tamper)
    try:
        image = _image(sb)
    except RuntimeError as e:
        return _failed(fix, msg=str(e))
    result = {"commit": fix, "tamper": [], "gates": {}, "passed": False}
    gb, gf = sb.root / "gate-base", sb.root / "gate-fix"
    nonce = uuid.uuid4().hex
    try:
        try:
            _git(sb.clone, "worktree", "add", "--detach", str(gb), sb.base)
            _git(sb.clone, "worktree", "add", "--detach", str(gf), fix)
            for g in (gb, gf):  # case-colliding paths etc. leave a dirty checkout: refuse to gate on it
                if _git(g, "status", "--porcelain").strip():
                    return _failed(fix, msg=f"checkout of {g.name} is not clean")
        except RuntimeError as e:
            return _failed(fix, msg=f"gate worktree failed: {e}")
        # existing-suite size at base (before the locked test is copied in)
        rc = _run(sb, image, gb, f"{_PYTEST} --collect-only", timeout)
        m = re.search(r"(\d+) tests? collected", rc["full"])
        base_n = int(m.group(1)) if m and rc["exit_code"] == 0 else 0
        # gate 1: locked test is exactly one clean failure at base, one clean pass at the Fix
        lp = sb.locked_path
        (gb / lp).parent.mkdir(parents=True, exist_ok=True)
        (gb / lp).write_bytes(_at(sb, fix, lp))
        r0 = _run(sb, image, gb, _with_xml(shlex.quote(lp), nonce), timeout)
        r1 = _run(sb, image, gf, _with_xml(shlex.quote(lp), nonce), timeout)
        c0, c1 = _pytest(r0, nonce), _pytest(r1, nonce)
        ok1 = r0["exit_code"] == 1 and _clean(c0, passed=0, failed=1) and r1["exit_code"] == 0 and _clean(c1, passed=1) and c1.get("passed") == 1
        g1 = _gate(r1, ok1)
        g1["output"] = f"[base exit={r0['exit_code']} {c0}]\n{r0['output']}\n[fix exit={r1['exit_code']} {c1}]\n{r1['output']}"[-OUT_MAX:]
        g1["timed_out"] = r0["timed_out"] or r1["timed_out"]
        # gate 2: whole suite at the Fix (existing + the locked test); no/odd summary, or no base tests = fail
        r2 = _run(sb, image, gf, _with_xml("", nonce), timeout)
        c2 = _pytest(r2, nonce)
        r2["output"] = f"base_n={base_n} {c2}\n{r2['output']}"[-OUT_MAX:]
        ok2 = base_n > 0 and r2["exit_code"] == 0 and _clean(c2, passed=base_n + 1)
        # gate 3: build (deps installed in image), compile, import
        cmd = "python -m compileall -q ."
        if import_module:
            cmd += f" && python -c {shlex.quote(f'import importlib; importlib.import_module({import_module!r})')}"
        r3 = _run(sb, image, gf, cmd, timeout)
        result["gates"] = {"repro_flips": g1, "existing_suite": _gate(r2, ok2), "build": _gate(r3, r3["exit_code"] == 0)}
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
