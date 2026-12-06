"""Per-incident measurements (NFR-11) and timeline export (FR-16), computed from existing tables only.

State history comes from timeline_entry: the worker writes "<from> -> <to>" for every state move and the model
wrapper writes "paused" when it pauses an incident. Pure reads; nothing here writes.
"""
from psycopg.rows import dict_row

# ponytail: stage start is the later of the previous checkpoint and the last move into Investigating/Fixing, so work done
# in a stage before a Pause that never checkpointed is not counted. Add a stage-start row if that matters.
# ponytail: "tool calls" counts only what the DB records: refused tool uses and evidence reads. Allowed model tool uses
# and adapter calls live in the outgoing-call log file (no incident id) and are not read here.
# ponytail: a state change not logged as "<from> -> <to>" (or "paused") is invisible to the time-in-state numbers.

_STATE_TIMES = """
WITH ev AS (
  SELECT 0 AS ord, created_at AS at, 'Queued' AS st FROM incident WHERE id=%(i)s
  UNION ALL
  SELECT id, at, CASE WHEN action='paused' THEN 'Paused' ELSE split_part(action, ' -> ', 2) END
  FROM timeline_entry WHERE incident_id=%(i)s AND (action='paused' OR action LIKE '%% -> %%')
), iv AS (
  SELECT st, at, lead(at, 1, COALESCE(%(now)s, now())) OVER (ORDER BY at, ord) AS until FROM ev
)
SELECT st, count(*) AS n, COALESCE(sum(extract(epoch FROM until - at)), 0)::float8 AS secs FROM iv GROUP BY st
"""

_STAGES = """
SELECT stage, round, started_at, ended_at, extract(epoch FROM ended_at - started_at)::float8 AS seconds FROM (
  SELECT c.stage, c.round, c.created_at AS ended_at, c.id,
    GREATEST(lag(c.created_at) OVER (ORDER BY c.created_at, c.id),
             (SELECT max(at) FROM timeline_entry WHERE incident_id=c.incident_id AND at <= c.created_at
                AND action SIMILAR TO '%% -> (Investigating|Fixing)'),
             (SELECT created_at FROM incident WHERE id=c.incident_id)) AS started_at
  FROM checkpoint c WHERE c.incident_id=%s) s ORDER BY ended_at, id
"""

WORKING, WAITING = ("Investigating", "Fixing"), ("AwaitingPriority", "AwaitingApproval")
WAITING_ON = {"AwaitingPriority": "checkpoint 1 decision", "AwaitingApproval": "checkpoint 2 decision",
              "Queued": "worker capacity"}
STORAGE = ("checkpoint", "timeline_entry", "model_call", "evidence_item")


def measures(conn, incident_id, now=None):
    """NFR-11 numbers for one incident, or None if it does not exist. `now` (a datetime) ends open intervals; default DB now()."""
    with conn.cursor(row_factory=dict_row) as cur:
        inc = cur.execute("SELECT state, current_stage, paused_reason FROM incident WHERE id=%s", (incident_id,)).fetchone()
        if not inc:
            return None
        sts = {r["st"]: r for r in cur.execute(_STATE_TIMES, {"i": incident_id, "now": now})}
        secs = lambda names: sum(sts[s]["secs"] for s in names if s in sts)  # noqa: E731
        mc = cur.execute("SELECT count(*) AS count, COALESCE(sum(tokens),0)::int AS tokens, COALESCE(sum(duration_ms),0)::int AS duration_ms, "
                         "COALESCE(sum(attempts-1),0)::int AS retries FROM model_call WHERE incident_id=%s", (incident_id,)).fetchone()
        mc["by_stage"] = {r["stage"]: {k: r[k] for k in ("count", "tokens", "duration_ms")} for r in cur.execute(
            "SELECT stage, count(*)::int AS count, sum(tokens)::int AS tokens, COALESCE(sum(duration_ms),0)::int AS duration_ms "
            "FROM model_call WHERE incident_id=%s GROUP BY stage", (incident_id,))}
        last = cur.execute("SELECT action FROM timeline_entry WHERE incident_id=%s ORDER BY at DESC, id DESC LIMIT 1",
                           (incident_id,)).fetchone()
        counts = cur.execute(
            "SELECT (SELECT count(*) FROM timeline_entry WHERE incident_id=%(i)s AND action='tool refused')::int AS refused, "
            + ", ".join(f"(SELECT count(*) FROM {t} WHERE incident_id=%(i)s)::int AS {t}" for t in STORAGE),
            {"i": incident_id}).fetchone()
        return {
            "state": inc["state"], "current_stage": inc["current_stage"], "last_action": last and last["action"],
            "waiting_on": inc["paused_reason"] if inc["state"] == "Paused" else WAITING_ON.get(inc["state"]),
            "queue_seconds": secs(["Queued"]), "paused_seconds": secs(["Paused"]),
            "working_seconds": secs(WORKING), "waiting_seconds": secs(WAITING),
            "waits": {s: {"count": sts[s]["n"], "seconds": sts[s]["secs"]} for s in WAITING if s in sts},
            "stages": cur.execute(_STAGES, (incident_id,)).fetchall(),
            "model_calls": mc,
            "tool_calls": {"refused": counts["refused"], "evidence_reads": counts["evidence_item"]},
            "storage_writes": {t: counts[t] for t in STORAGE},
        }


def timeline_export(conn, incident_id):
    """FR-16: every timeline entry plus human decisions, in time order, JSON-safe. None if the incident does not exist."""
    from aisre.masking import mask_text  # decisions are free text typed by a human: mask again on the way out
    with conn.cursor(row_factory=dict_row) as cur:
        if not cur.execute("SELECT 1 FROM incident WHERE id=%s", (incident_id,)).fetchone():
            return None
        rows = cur.execute(
            "SELECT at, id, 'timeline' AS source, actor, action, input_summary, output_summary, evidence_links, stage, reason, status "
            "FROM timeline_entry WHERE incident_id=%(i)s "
            "UNION ALL "
            "SELECT decided_at, id, 'decision', person, choice, NULL, NULL, '[]'::jsonb, "
            "CASE WHEN checkpoint IS NULL THEN NULL ELSE 'checkpoint ' || checkpoint END, reason, 'decided' "
            "FROM decision WHERE incident_id=%(i)s ORDER BY 1, 3 DESC, 2", {"i": incident_id}).fetchall()
    for r in rows:
        r["at"] = r["at"].isoformat()
        if r["source"] == "decision":
            r["actor"], r["reason"] = mask_text(r["actor"]), r["reason"] and mask_text(r["reason"])
        del r["id"]
    return {"incident_id": incident_id, "entries": rows}
