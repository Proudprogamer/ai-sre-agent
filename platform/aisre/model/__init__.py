"""call_model (NFR-22, D10): the one function every model call goes through.

Masks the prompt (NFR-08), enforces the per-Incident token cap with an 80% warning (NFR-06), timeouts with one
retry (NFR-15), schema validation with one retry then escalate (NFR-16), provider/usage-limit retries then Pause,
the per-stage tool policy with a pre-tool-use check (NFR-22/24), and records every call in model_call + timeline.

Backends: SdkBackend (real, Claude Agent SDK, local Claude Code login) and FakeModel (offline tests).
Backend interface: backend.run(prompt, *, system, policy, cwd, env, timeout, tool_check) -> (text, tokens).

ponytail: Write is NOT allowed in the "fix" policy (spec: Read and Edit only). Policy "reproduce" (writing the
failing test, before it is locked) also allows Write, and only to create a file that does not exist yet.
"""
import asyncio
import fnmatch
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from aisre import states
from aisre.masking import _SECRET_KEY, mask_text

TIMEOUT_SHORT = 60    # s, NFR-15
TIMEOUT_LONG = 300    # s, NFR-15
TOKEN_CAP_DEFAULT = 200000  # U17 calibrates later
WARN_AT = 0.8
DEFAULT_MODEL = "claude-opus-5-5"
TIMEOUT_ATTEMPTS = 2
PROVIDER_ATTEMPTS = 3
SCHEMA_ATTEMPTS = 2
BACKOFF = (1, 2)  # seconds before provider attempt 2 and 3
MAX_TURNS = {"none": 1, "fix": 40, "reproduce": 40}

POLICY_TOOLS = {"none": (), "fix": ("Read", "Edit"), "reproduce": ("Read", "Edit", "Write")}
DISALLOWED = ["Read", "Edit", "Bash", "BashOutput", "KillShell", "WebFetch", "WebSearch", "Write", "NotebookEdit", "Glob", "Grep",
              "Task", "Agent", "TodoWrite", "SlashCommand", "Skill", "MultiEdit"]
_SECRET_NAME = re.compile(r"TOKEN|SECRET|KEY|PASSWORD|PASSWD|CREDENTIAL", re.I)
_SECRET_EXACT = {"RENDER_API_KEY", "GITHUB_TOKEN", "AISRE_MASK_KEY", "DATABASE_URL"}


class BackendError(Exception):
    tokens = 0  # usage the SDK reported before the attempt failed (recorded, NFR-06)

    def __init__(self, msg="", tokens=0):
        super().__init__(msg)
        self.tokens = tokens


class ModelTimeout(BackendError): pass
class ProviderError(BackendError): pass
class UsageLimitError(ProviderError): pass
class LoginRequired(BackendError): pass   # authentication failed: no retry, Pause
class MaxTurns(BackendError): pass        # model ran out of turns: Escalate, no provider retry


class Paused(Exception):
    """The Incident was Paused (cap, timeout, provider). The caller stops working on it."""


class Escalate(Exception):
    """Model output stayed malformed: the caller escalates the Incident."""


@dataclass
class ModelResult:
    text: str
    data: object
    tokens: int
    attempts: int


# ---------- env and tool policy ----------
# The SDK needs one of these when the builder authenticates that way; the model has no Bash, so it cannot read env.
AUTH_PASSTHROUGH = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
_DENY_NAMES = {"conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", "sitecustomize.py"}
_DENY_GLOBS = ("requirements*.txt", "*.pth")
_DENY_DIRS = {".git", ".claude", ".github", ".aisre"}
_SECRET_FILES = (".env*", "*.pem", "*.key", "id_rsa*", "*.p12", "credentials*", "secrets*")
_CODE_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rb", ".md", ".html", ".css", ".sql", ".rs", ".c", ".h"}


def _is_secret(name):
    return name.upper() in _SECRET_EXACT or bool(_SECRET_NAME.search(name))


def scrub_env(env=None):
    """Environment for the model process with no credentials (NFR-20 layer 5)."""
    return {k: v for k, v in (os.environ if env is None else env).items() if not _is_secret(k)}


def _syntax_error(path):
    if path.startswith(("~", "\\\\?\\", "\\\\.\\", "//?/", "//./")):
        return "path form not allowed"
    if any(c in path for c in "%$"):
        return "environment expansion characters not allowed"
    if ":" in path and not (path.index(":") == 1 and path[0].isalpha() and path.count(":") == 1):
        return "':' not allowed (drive letter only)"
    if any(c not in (".", "..") and c.endswith((".", " ")) for c in re.split(r"[\\/]", path)):
        return "path component ends with '.' or space"
    return None


def resolve_path(worktree, path):
    return os.path.realpath(path if os.path.isabs(path) else os.path.join(worktree, path))


def _blocked_name(rel, tool_name):
    parts = rel.lower().split("/")
    name = parts[-1]
    if _DENY_DIRS & set(parts[:-1]) or name in _DENY_DIRS:
        return "reserved directory"
    if tool_name != "Read" and (name in _DENY_NAMES or any(fnmatch.fnmatch(name, g) for g in _DENY_GLOBS)):
        return "build/test config is not editable by the model"
    # ponytail: tool OUTPUT cannot be masked for built-in tools (PostToolUse updatedToolOutput must match the tool's
    # own output schema, else the SDK keeps the original), so secret-looking files are refused outright. Residual
    # risk: a secret inside an ordinary source file reaches the model unmasked.
    if any(fnmatch.fnmatch(name, g) for g in _SECRET_FILES):
        return "secret-looking file"
    if os.path.splitext(name)[1] not in _CODE_EXT and _SECRET_KEY.search(name):
        return "secret-looking file name"
    return None


def check_tool_use(tool_name, tool_input, *, policy, worktree=None, protected=None):
    """-> (allowed, reason). Pure decision, usable without the SDK."""
    tools = POLICY_TOOLS.get(policy)
    if tools is None:
        return False, f"unknown tool policy {policy!r}"
    if policy == "fix" and protected is None:
        raise ValueError("the fix policy requires a protected(path) callable")
    if tool_name not in tools:
        return False, f"tool {tool_name} is not allowed under policy {policy!r}"
    if not worktree:
        return False, "no worktree"
    path = (tool_input or {}).get("file_path")
    if not isinstance(path, str) or not path:
        return False, "no file_path"
    if why := _syntax_error(path):
        return False, f"{why}: {path}"
    root = os.path.realpath(worktree)
    full = resolve_path(worktree, path)
    try:
        inside = os.path.commonpath([os.path.normcase(root), os.path.normcase(full)]) == os.path.normcase(root)
    except ValueError:  # different drives
        inside = False
    if not inside:
        return False, f"path outside the worktree: {path}"
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    if why := _blocked_name(rel, tool_name):
        return False, f"{why}: {rel}"
    if protected and (protected(full) or protected(rel)):
        return False, f"protected path (tests are read-only): {rel}"
    if tool_name == "Write" and os.path.exists(full):
        return False, "Write may only create a new file"
    return True, "ok"


# ---------- backends ----------
@dataclass
class Step:
    text: str = ""
    tokens: int = 100
    tool_uses: list = field(default_factory=list)  # [(tool_name, tool_input)] run through tool_check


class FakeModel:
    """Scripted offline backend. Steps: str | (text, tokens) | Step | an exception instance (raised)."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = []       # one dict per run(): prompt, system, policy, cwd, env, timeout
        self.tool_log = []    # (tool_name, tool_input, allowed, reason)

    def run(self, prompt, *, system=None, policy="none", cwd=None, env=None, timeout=None, tool_check=None):
        self.calls.append(dict(prompt=prompt, system=system, policy=policy, cwd=cwd, env=env, timeout=timeout))
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, str):
            step = Step(step)
        elif isinstance(step, tuple):
            step = Step(*step)
        for name, inp in step.tool_uses:
            ok, why = tool_check(name, inp)
            self.tool_log.append((name, inp, ok, why))
        return step.text, step.tokens


def build_options(*, system, policy, cwd, env, model, tool_check):
    """ClaudeAgentOptions for one call (no model call here, so it is unit-testable)."""
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

    async def pre_tool_use(input_data, tool_use_id, context):
        name, inp = input_data.get("tool_name", ""), input_data.get("tool_input") or {}
        ok, why = tool_check(name, inp)
        if not ok:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": why}}
        # act on exactly the path that was checked (PreToolUse updatedInput, types.py)
        new = dict(inp, file_path=resolve_path(cwd, inp["file_path"]))
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                       "updatedInput": new}}

    tools = list(POLICY_TOOLS[policy])
    sdk_env = {k: "" for k in os.environ if _is_secret(k) and k not in AUTH_PASSTHROUGH}  # SDK merges env over ours
    sdk_env.update(scrub_env(env))
    sdk_env.update({k: os.environ[k] for k in AUTH_PASSTHROUGH if k in os.environ})
    return ClaudeAgentOptions(
        tools=tools, allowed_tools=tools,
        disallowed_tools=[t for t in DISALLOWED if t not in tools],
        permission_mode="dontAsk", cwd=cwd, max_turns=MAX_TURNS[policy], system_prompt=system, model=model,
        env=sdk_env, setting_sources=[], strict_mcp_config=True, mcp_servers={},
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool_use], on_failure="block")]},
    )


def _usage_tokens(u):
    # Cache reads are excluded on purpose: every turn re-reads the cached context and would inflate the cap.
    # U17 calibrates AISRE_TOKEN_CAP against this definition (input + output + cache creation).
    u = u or {}
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))


def _classify(last, assistant_err):
    """Map SDK structured failure fields to our exceptions (no message-text guessing)."""
    tokens = _usage_tokens(getattr(last, "usage", None))
    status = getattr(last, "api_error_status", None)
    sub, term = getattr(last, "subtype", None), getattr(last, "terminal_reason", None)
    if sub == "error_max_turns" or term == "max_turns":
        return MaxTurns("model ran out of turns", tokens)
    if assistant_err == "authentication_failed" or status in (401, 403):
        return LoginRequired("model login required", tokens)
    if assistant_err in ("rate_limit", "billing_error") or status == 429:
        return UsageLimitError(f"usage limit ({assistant_err or status})", tokens)
    return ProviderError(f"provider error ({assistant_err or status or sub})", tokens)


class SdkBackend:
    """Real backend. run() uses asyncio.run, so it must be called from a plain synchronous thread (the worker
    threads), never from inside a running event loop."""

    def __init__(self, model=None):
        self.model = model or os.environ.get("AISRE_MODEL", DEFAULT_MODEL)

    def run(self, prompt, *, system=None, policy="none", cwd=None, env=None, timeout=60, tool_check=None):
        opts = build_options(system=system, policy=policy, cwd=cwd, env=env, model=self.model, tool_check=tool_check)
        try:
            return asyncio.run(asyncio.wait_for(self._collect(prompt, opts), timeout))
        except asyncio.TimeoutError:
            raise ModelTimeout(f"no answer in {timeout}s") from None

    async def _collect(self, prompt, opts, query_fn=None):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query
        text, last, aerr = [], None, None
        try:
            async for m in (query_fn or query)(prompt=prompt, options=opts):
                if isinstance(m, AssistantMessage):
                    aerr = m.error or aerr
                    text.append("".join(b.text for b in m.content if isinstance(b, TextBlock)))
                elif isinstance(m, ResultMessage):
                    last = m
        except (BackendError, asyncio.CancelledError):
            raise
        except Exception as e:  # CLI missing, process died, connection lost
            raise ProviderError(f"{type(e).__name__}: {e}") from e
        if last is None:
            raise _classify(None, aerr)
        if last.is_error or aerr == "authentication_failed":
            raise _classify(last, aerr)
        return (last.result if last.result is not None else "".join(text)), _usage_tokens(last.usage)


# ---------- schema (small subset) ----------
def validate(value, schema, path="$"):
    """Return an error string, or None. Supports type, enum, required, properties, items."""
    t = schema.get("type")
    ok = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
          "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
          "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
          "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)}
    if t and not ok[t](value):
        return f"{path}: expected {t}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path}: must be one of {schema['enum']}"
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                return f"{path}: missing required property {k!r}"
        for k, sub in schema.get("properties", {}).items():
            if k in value and (e := validate(value[k], sub, f"{path}.{k}")):
                return e
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            if e := validate(v, schema["items"], f"{path}[{i}]"):
                return e
    return None


def _parse(text):
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        return json.loads(s), None
    except ValueError as e:
        return None, f"not valid JSON ({e})"


# ---------- records ----------
def _x(conn, sql, args=()):
    cur = conn.execute(sql, args)
    if not conn.autocommit:
        conn.commit()
    return cur


@contextmanager
def _locked(conn, inc):
    """Per-incident lock (NFR-18: two parallel calls) held for one short transaction."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", ((0x41495352 << 32) | int(inc),))
        yield


def _timeline(conn, inc, action, stage, inp, out, status, reason=None):
    _x(conn, "INSERT INTO timeline_entry (incident_id, actor, action, stage, input_summary, output_summary, status, reason)"
             " VALUES (%s,'platform',%s,%s,%s,%s,%s,%s)",
       (inc, action, stage, mask_text(inp or "")[:300], mask_text(out or "")[:300], status, reason))


def _pause(conn, inc, stage, reason):
    cur = _x(conn, "SELECT state FROM incident WHERE id=%s", (inc,)).fetchone()[0]
    try:
        states.transition(cur, "Paused")
        changed = _x(conn, "UPDATE incident SET state='Paused', paused_from=%s, paused_reason=%s WHERE id=%s AND state=%s "
                           "RETURNING id", (cur, reason, inc, cur)).fetchone()
    except states.IllegalTransition:
        changed = None
    if changed:  # only the caller that actually paused notifies
        _x(conn, "INSERT INTO notification (incident_id, kind) VALUES (%s,'paused')", (inc,))
        _timeline(conn, inc, "paused", stage, None, reason, "paused", reason)
    raise Paused(reason)


def _total(conn, inc, stage=None):
    q, a = "SELECT COALESCE(SUM(tokens),0) FROM model_call WHERE incident_id=%s", [inc]
    if stage:
        q, a = q + " AND stage=%s", a + [stage]
    return int(conn.execute(q, a).fetchone()[0])


def call_model(conn, incident_id, stage, prompt, *, schema=None, tools_policy, worktree=None, protected=None,
               kind="short", model=None, backend=None, system=None, stage_caps=None, sleep=time.sleep):
    if tools_policy not in POLICY_TOOLS:
        raise ValueError(f"unknown tools_policy {tools_policy!r}")
    if tools_policy == "fix" and protected is None:
        raise ValueError("the fix policy requires a protected(path) callable (NFR-24)")
    backend = backend or SdkBackend(model)
    cap = int(os.environ.get("AISRE_TOKEN_CAP", TOKEN_CAP_DEFAULT))
    timeout = TIMEOUT_LONG if kind == "long" else TIMEOUT_SHORT
    prompt, system = mask_text(prompt), (mask_text(system) if system else None)  # NFR-08: before anything is sent
    # static text, appended after masking so the masker cannot mangle it
    tail = ("\n\nReply with only a JSON object that matches this JSON Schema:\n"
            + json.dumps(schema, separators=(",", ":"))) if schema else ""
    st = {"attempts": 0, "tokens": 0, "outcome": "error"}
    out_text, t0 = "", time.monotonic()
    row = _x(conn, "INSERT INTO model_call (incident_id, stage, tokens, attempts, outcome) VALUES (%s,%s,0,0,'running') "
                   "RETURNING id", (incident_id, stage)).fetchone()[0]

    def tool_check(name, inp):
        ok, why = check_tool_use(name, inp, policy=tools_policy, worktree=worktree, protected=protected)
        if not ok:
            _timeline(conn, incident_id, "tool refused", stage, f"{name} {json.dumps(inp, default=str)}", why, "refused", why)
        return ok, why

    def gate():
        """Cap check before EVERY attempt, under the incident lock (our own earlier attempts are already counted)."""
        with _locked(conn, incident_id):
            over = _total(conn, incident_id) >= cap or bool(
                stage_caps and stage in stage_caps and _total(conn, incident_id, stage) >= stage_caps[stage])
        if over:
            st["outcome"] = "cap refused"
            _pause(conn, incident_id, stage, "token cap reached")

    def record(tokens):
        """Add tokens to this call's row and warn once at 80% (check + insert under the same lock)."""
        st["tokens"] += tokens
        with _locked(conn, incident_id):
            conn.execute("UPDATE model_call SET tokens=%s, attempts=%s WHERE id=%s", (st["tokens"], st["attempts"], row))
            if _total(conn, incident_id) >= WARN_AT * cap and not conn.execute(
                    "SELECT 1 FROM notification WHERE incident_id=%s AND kind='token_warning'", (incident_id,)).fetchone():
                conn.execute("INSERT INTO notification (incident_id, kind) VALUES (%s,'token_warning')", (incident_id,))
                conn.execute("INSERT INTO timeline_entry (incident_id, actor, action, stage, output_summary, status) "
                             "VALUES (%s,'platform','token warning',%s,%s,'warning')",
                             (incident_id, stage, f"{_total(conn, incident_id)} of {cap} tokens used"))

    def attempt(p):
        """One logical backend call: timeout x2, provider error x3 (with backoff); auth failure pauses at once."""
        timeouts = errors = 0
        while True:
            gate()
            st["attempts"] += 1
            try:
                text, tokens = backend.run(p, system=system, policy=tools_policy, cwd=worktree,
                                           env=scrub_env(), timeout=timeout, tool_check=tool_check)
                record(tokens)
                return text
            except BackendError as e:
                record(e.tokens)  # usage the SDK reported on a failed attempt; 0 when it reported none
                if isinstance(e, MaxTurns):
                    st["outcome"] = "escalated"
                    raise Escalate("model ran out of turns") from e
                if isinstance(e, LoginRequired):
                    _pause(conn, incident_id, stage, "model login required")
                if isinstance(e, ModelTimeout):
                    timeouts += 1
                    if timeouts >= TIMEOUT_ATTEMPTS:
                        _pause(conn, incident_id, stage, "model timeout")
                else:
                    errors += 1
                    if errors >= PROVIDER_ATTEMPTS:
                        _pause(conn, incident_id, stage,
                               "usage limit reached" if isinstance(e, UsageLimitError) else "model provider unavailable")
                    sleep(BACKOFF[errors - 1])

    try:
        p, data = prompt + tail, None
        for n in range(SCHEMA_ATTEMPTS if schema else 1):
            out_text = attempt(p)
            if not schema:
                break
            data, err = _parse(out_text)
            err = err or validate(data, schema)
            if not err:
                break
            p = mask_text(f"{prompt}\n\nYour previous answer was rejected: {err}. "
                          "Reply with only JSON that matches the required schema.") + tail
        else:
            st["outcome"] = "escalated"
            raise Escalate(f"malformed model output after {SCHEMA_ATTEMPTS} attempts: {err}")
        st["outcome"] = "ok"
        return ModelResult(out_text, data, st["tokens"], st["attempts"])
    except Paused as e:
        if st["outcome"] != "cap refused":
            st["outcome"] = f"paused: {e}"
        raise
    finally:
        try:  # a DB error here must not mask the exception that is already propagating
            _x(conn, "UPDATE model_call SET duration_ms=%s, attempts=%s, outcome=%s WHERE id=%s",
               (int((time.monotonic() - t0) * 1000), st["attempts"], st["outcome"], row))
            _timeline(conn, incident_id, "model call", stage, prompt, out_text, st["outcome"].split(":")[0],
                      None if st["outcome"] == "ok" else st["outcome"])
        except Exception:
            if sys.exc_info()[0] is None:
                raise
