"""Fixed evidence step (FR-05, D6): no model-driven fetching. Sources run in parallel, partial results accepted.

Sources: render_logs, render_deploys, render_metrics, github_diff. Everything returned is masked (bodies before
truncation, plus query/link/reason) and masked again at insert. A source that cannot be read comes back in
`missing` with a reason: "degraded: <dependency> ..." for outages/open breakers/timeouts (AC-8, the Incident
record states the degradation), "refused by allowlist: ..." for refused calls. Partial metrics add a
`render_metrics: degraded: partial (...)` missing entry next to the item.
SHAs: if not given, newest deploy = failing; last good = the next-newest deploy with status live/deactivated, even
if its commit is the same (config-only regression). Equal commits give a github_diff item with an empty diff and
a note instead of a missing source.
One overall deadline (60 s) covers the whole step.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from datetime import datetime, timezone

from aisre.masking import mask_text

from .core import CircuitOpen, DependencyError, MissingCredentials, Refused

TOTAL_TIMEOUT = 60.0  # seconds for the whole evidence step
_GOOD = ("live", "deactivated")


def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(t, datetime) else str(t)


def _reason(dep, e):
    if isinstance(e, Refused):
        return f"refused by allowlist: {e}"
    if isinstance(e, MissingCredentials):
        return f"{dep} credentials not configured"
    if isinstance(e, CircuitOpen):
        return f"degraded: {dep} circuit open"
    if isinstance(e, DependencyError):
        return (f"{dep} refused the request (HTTP {e.status})" if e.status and e.status < 500 and e.status != 429
                else f"degraded: {dep} unavailable ({e})")
    return f"degraded: {dep} failed ({type(e).__name__})"


def _deploy_list(raw):
    out = [d.get("deploy", d) for d in (raw or []) if isinstance(d, dict)]
    return sorted(out, key=lambda d: d.get("createdAt") or "", reverse=True)


def derive_shas(deploys):
    """-> (last_good_sha, failing_sha, failing_trigger)."""
    if not deploys:
        return None, None, None
    f = deploys[0]
    good = next((d for d in deploys[1:] if d.get("status") in _GOOD and (d.get("commit") or {}).get("id")), None)
    return ((good or {}).get("commit", {}).get("id"), (f.get("commit") or {}).get("id"), f.get("trigger"))


def collect_evidence(incident_id, service_id, window, last_good_sha=None, failing_sha=None, *,
                     render, github, owner_id=None, timeout=TOTAL_TIMEOUT):
    start, end = _iso(window[0]), _iso(window[1])
    kw = {"incident_id": incident_id}
    now = datetime.now(timezone.utc).isoformat()
    deadline = time.monotonic() + timeout
    left = lambda: max(0.0, deadline - time.monotonic())  # noqa: E731
    dash = f"https://dashboard.render.com/web/{service_id}"

    def logs():
        oid = owner_id
        if not oid:
            oid = (render.get_service(service_id, **kw) or {}).get("ownerId")
            if not oid:
                raise DependencyError("render service response has no ownerId")
        r = render.logs(oid, service_id, start, end, **kw)
        r = r if isinstance(r, dict) else {}
        lines = [f"{x.get('timestamp', '')} " + " ".join(f"{lb.get('name')}={lb.get('value')}"
                                                         for lb in x.get("labels") or []) + f" {x.get('message', '')}"
                 for x in r.get("logs", [])]
        head = "(hasMore=true: truncated at the 100-line limit)\n" if r.get("hasMore") else ""
        return ("render_logs", f"logs {service_id} {start}..{end} hasMore={bool(r.get('hasMore'))}",
                dash + "/logs", head + ("\n".join(lines) or "(no log lines)"))

    def deploys_():
        ds = _deploy_list(render.list_deploys(service_id, **kw))
        body = "\n".join(f"{d.get('id')} status={d.get('status')} trigger={d.get('trigger')} "
                         f"commit={(d.get('commit') or {}).get('id')} msg={(d.get('commit') or {}).get('message', '')!r} "
                         f"created={d.get('createdAt')} started={d.get('startedAt')} finished={d.get('finishedAt')}"
                         for d in ds)
        return ds, ("render_deploys", f"deploys {service_id}", dash + "/events", body or "(no deploys)")

    def metrics():
        out, errs, first = {}, [], None
        for name in ("cpu", "memory", "http-requests"):
            try:
                out[name] = render.metrics(name, service_id, start, end, **kw)
            except (DependencyError, MissingCredentials) as e:
                first = first or e
                errs.append(name)
                out[name] = "unavailable: " + _reason("render", e)
        if len(errs) == 3:
            raise first  # all failed: keep its type (status / circuit open) for the reason
        return ("render_metrics", f"metrics {service_id} {start}..{end}", dash + "/metrics", json.dumps(out),
                ", ".join(errs))

    def diff(deploys_future):
        good, bad, trigger = last_good_sha, failing_sha, "unknown"
        if not (good and bad):
            try:
                ds, _ = deploys_future.result(left())
            except Exception as e:
                raise DependencyError(f"commits unknown, Render deploys unavailable: {_reason('render', e)}")
            g, b, trigger = derive_shas(ds)
            good, bad = good or g, bad or b
        if not (good and bad):
            raise DependencyError("could not determine last good and failing commits")
        link = f"https://github.com/{github.repo}/compare/{good}...{bad}"
        if good == bad:
            return ("github_diff", f"compare {good}...{bad}", link,
                    f"same commit {good} on both deploys; the change between them is not in git (trigger: {trigger})")
        c = github.compare(good, bad, **kw)
        files = [{k: f.get(k) for k in ("filename", "status", "additions", "deletions")}
                 | {"patch": mask_text(f.get("patch") or "")[:4000]} for f in (c.get("files") or [])[:50]]
        body = json.dumps({"base": good, "head": bad, "ahead_by": c.get("ahead_by"), "files": files})
        return ("github_diff", f"compare {good}...{bad}", link, mask_text(body)[:30000])  # mask, then truncate

    items, missing = [], []
    ex = ThreadPoolExecutor(max_workers=4)
    try:
        fd = ex.submit(deploys_)
        jobs = [("render_logs", "render", ex.submit(logs)), ("render_deploys", "render", fd),
                ("render_metrics", "render", ex.submit(metrics)), ("github_diff", "github", ex.submit(diff, fd))]
        for src, dep, f in jobs:
            try:
                r = f.result(left())
                r = r[1] if src == "render_deploys" else r
                items.append({"source": r[0], "query": mask_text(r[1]), "time": now, "link": mask_text(r[2]),
                              "body": mask_text(r[3])})
                if len(r) > 4 and r[4]:
                    missing.append({"source": src, "reason": mask_text(f"degraded: partial ({r[4]})")})
            except FutTimeout:
                missing.append({"source": src, "reason": f"degraded: {dep} timed out"})
            except Exception as e:
                missing.append({"source": src, "reason": mask_text(_reason(dep, e))})
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return items, missing


def store_evidence(conn, incident_id, items, missing):
    for i in items:
        conn.execute("INSERT INTO evidence_item (incident_id, source, query, link, body) VALUES (%s,%s,%s,%s,%s)",
                     (incident_id, i["source"], mask_text(i["query"] or ""), mask_text(i.get("link") or "") or None,
                      mask_text(i["body"])))
    for m in missing:
        conn.execute("INSERT INTO evidence_item (incident_id, source, missing, missing_reason) "
                     "VALUES (%s,%s,true,%s)", (incident_id, m["source"], mask_text(m["reason"])))
