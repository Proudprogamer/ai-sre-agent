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
import json
import os
import re
import time
from dataclasses import dataclass, field

from aisre import states
from aisre.masking import mask_text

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


class ModelTimeout(Exception): pass
class ProviderError(Exception): pass
class UsageLimitError(ProviderError): pass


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
def _is_secret(name):
    return name.upper() in _SECRET_EXACT or bool(_SECRET_NAME.search(name))


def scrub_env(env=None):
    """Environment for the model process with no credentials (NFR-20 layer 5)."""
    return {k: v for k, v in (os.environ if env is None else env).items() if not _is_secret(k)}


def _real(p):
    return os.path.normcase(os.path.realpath(p))


def check_tool_use(tool_name, tool_input, *, policy, worktree=None, protected=None):
    """-> (allowed, reason). Pure decision, usable without the SDK."""
    tools = POLICY_TOOLS.get(policy)
    if tools is None:
        return False, f"unknown tool policy {policy!r}"
    if tool_name not in tools:
        return False, f"tool {tool_name} is not allowed under policy {policy!r}"
    if not worktree:
        return False, "no worktree"
    path = (tool_input or {}).get("file_path")
    if not isinstance(path, str) or not path:
        return False, "no file_path"
    root = _real(worktree)
    full = _real(path if os.path.isabs(path) else os.path.join(worktree, path))
    try:
        inside = os.path.commonpath([root, full]) == root
    except ValueError:  # different drives
        inside = False
    if not inside:
        return False, f"path outside the worktree: {path}"
    rel = os.path.relpath(full, root).replace(os.sep, "/")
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
        ok, why = tool_check(input_data.get("tool_name", ""), input_data.get("tool_input") or {})
        if ok:
            return {}
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": why}}

    tools = list(POLICY_TOOLS[policy])
    sdk_env = {k: "" for k in os.environ if _is_secret(k)}  # SDK merges env over ours: blank inherited secrets
    sdk_env.update(scrub_env(env))
    return ClaudeAgentOptions(
        tools=tools, allowed_tools=tools,
        disallowed_tools=[t for t in DISALLOWED if t not in tools],
        permission_mode="dontAsk", cwd=cwd, max_turns=MAX_TURNS[policy], system_prompt=system, model=model,
        env=sdk_env, setting_sources=[], strict_mcp_config=True, mcp_servers={},
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool_use], on_failure="block")]},
    )


class SdkBackend:
    def __init__(self, model=None):
        self.model = model or os.environ.get("AISRE_MODEL", DEFAULT_MODEL)

    def run(self, prompt, *, system=None, policy="none", cwd=None, env=None, timeout=60, tool_check=None):
        opts = build_options(system=system, policy=policy, cwd=cwd, env=env, model=self.model, tool_check=tool_check)
        try:
            return asyncio.run(asyncio.wait_for(self._collect(prompt, opts), timeout))
        except asyncio.TimeoutError:
            raise ModelTimeout(f"no answer in {timeout}s") from None

    async def _collect(self, prompt, opts):
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query
        text, last = [], None
        try:
            async for m in query(prompt=prompt, options=opts):
                if isinstance(m, AssistantMessage):
                    if m.error:
                        raise (UsageLimitError if m.error in ("rate_limit", "billing_error") else ProviderError)(m.error)
                    text.append("".join(b.text for b in m.content if isinstance(b, TextBlock)))
                elif isinstance(m, ResultMessage):
                    last = m
        except (ProviderError, ModelTimeout, asyncio.CancelledError):
            raise
        except Exception as e:  # CLI missing, process died, connection lost
            raise (UsageLimitError if "limit" in str(e).lower() else ProviderError)(str(e)) from e
        if last is None:
            raise ProviderError("no result message")
        if last.is_error:
            msg = " ".join([str(last.result or ""), *(last.errors or [])])
            if last.api_error_status == 429 or "limit" in msg.lower():
                raise UsageLimitError(msg)
            raise ProviderError(msg or "model error")
        u = last.usage or {}
        tokens = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
        return (last.result if last.result is not None else "".join(text)), tokens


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


def _timeline(conn, inc, action, stage, inp, out, status, reason=None):
    _x(conn, "INSERT INTO timeline_entry (incident_id, actor, action, stage, input_summary, output_summary, status, reason)"
             " VALUES (%s,'platform',%s,%s,%s,%s,%s,%s)",
       (inc, action, stage, mask_text(inp or "")[:300], mask_text(out or "")[:300], status, reason))


def _pause(conn, inc, stage, reason):
    cur = _x(conn, "SELECT state FROM incident WHERE id=%s", (inc,)).fetchone()[0]
    try:
        states.transition(cur, "Paused")
        _x(conn, "UPDATE incident SET state='Paused', paused_from=%s, paused_reason=%s WHERE id=%s", (cur, reason, inc))
    except states.IllegalTransition:
        pass
    _x(conn, "INSERT INTO notification (incident_id, kind) VALUES (%s,'paused')", (inc,))
    _timeline(conn, inc, "paused", stage, None, reason, "paused", reason)
    raise Paused(reason)


def _total(conn, inc, stage=None):
    q, a = "SELECT COALESCE(SUM(tokens),0) FROM model_call WHERE incident_id=%s", [inc]
    if stage:
        q, a = q + " AND stage=%s", a + [stage]
    return int(_x(conn, q, a).fetchone()[0])


def call_model(conn, incident_id, stage, prompt, *, schema=None, tools_policy, worktree=None, protected=None,
               kind="short", model=None, backend=None, system=None, stage_caps=None, sleep=time.sleep):
    if tools_policy not in POLICY_TOOLS:
        raise ValueError(f"unknown tools_policy {tools_policy!r}")
    backend = backend or SdkBackend(model)
    cap = int(os.environ.get("AISRE_TOKEN_CAP", TOKEN_CAP_DEFAULT))
    timeout = TIMEOUT_LONG if kind == "long" else TIMEOUT_SHORT
    prompt, system = mask_text(prompt), (mask_text(system) if system else None)  # NFR-08: before anything is sent
    st = {"attempts": 0, "tokens": 0}
    before, outcome, out_text = _total(conn, incident_id), "error", ""
    t0 = time.monotonic()

    def tool_check(name, inp):
        ok, why = check_tool_use(name, inp, policy=tools_policy, worktree=worktree, protected=protected)
        if not ok:
            _timeline(conn, incident_id, "tool refused", stage, f"{name} {json.dumps(inp, default=str)}", why, "refused", why)
        return ok, why

    def attempt(p):
        """One logical backend call: timeout x2, provider error x3 (with backoff)."""
        timeouts = errors = 0
        while True:
            st["attempts"] += 1
            try:
                text, tokens = backend.run(p, system=system, policy=tools_policy, cwd=worktree,
                                           env=scrub_env(), timeout=timeout, tool_check=tool_check)
                st["tokens"] += tokens
                return text
            except ModelTimeout:
                timeouts += 1
                if timeouts >= TIMEOUT_ATTEMPTS:
                    _pause(conn, incident_id, stage, "model timeout")
            except ProviderError as e:
                errors += 1
                if errors >= PROVIDER_ATTEMPTS:
                    _pause(conn, incident_id, stage,
                           "usage limit reached" if isinstance(e, UsageLimitError) else "model provider unavailable")
                sleep(BACKOFF[errors - 1])

    try:
        if before >= cap or (stage_caps and stage in stage_caps and _total(conn, incident_id, stage) >= stage_caps[stage]):
            outcome = "cap refused"
            _pause(conn, incident_id, stage, "token cap reached")
        p, data = prompt, None
        for n in range(SCHEMA_ATTEMPTS if schema else 1):
            out_text = attempt(p)
            if not schema:
                break
            data, err = _parse(out_text)
            err = err or validate(data, schema)
            if not err:
                break
            p = mask_text(f"{prompt}\n\nYour previous answer was rejected: {err}. "
                          "Reply with only JSON that matches the required schema.")
        else:
            outcome = "escalated"
            raise Escalate(f"malformed model output after {SCHEMA_ATTEMPTS} attempts: {err}")
        outcome = "ok"
        return ModelResult(out_text, data, st["tokens"], st["attempts"])
    except Paused as e:
        outcome = outcome if outcome == "cap refused" else f"paused: {e}"
        raise
    except Escalate:
        raise
    finally:
        _x(conn, "INSERT INTO model_call (incident_id, stage, tokens, duration_ms, attempts, outcome) VALUES (%s,%s,%s,%s,%s,%s)",
           (incident_id, stage, st["tokens"], int((time.monotonic() - t0) * 1000), st["attempts"], outcome))
        _timeline(conn, incident_id, "model call", stage, prompt, out_text, outcome.split(":")[0],
                  None if outcome == "ok" else outcome)
        if before < WARN_AT * cap <= before + st["tokens"] and not _x(
                conn, "SELECT 1 FROM notification WHERE incident_id=%s AND kind='token_warning'", (incident_id,)).fetchone():
            _x(conn, "INSERT INTO notification (incident_id, kind) VALUES (%s,'token_warning')", (incident_id,))
            _timeline(conn, incident_id, "token warning", stage, None, f"{before + st['tokens']} of {cap} tokens used", "warning")
