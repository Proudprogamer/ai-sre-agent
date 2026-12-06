"""Fixed evidence step (FR-05, D6): no model-driven fetching. Sources run in parallel, partial results accepted.

Sources: render_logs, render_deploys, render_metrics, github_diff. Bodies are masked before they are returned
(and again at insert). A source that cannot be read comes back in `missing` with a reason; an open breaker or a
failure reads "degraded: <dependency> ..." so the Incident record states the degradation (AC-8).
SHAs: if not given, newest deploy's commit = failing; the next-newest deploy with status live/deactivated whose
commit differs = last good.
"""
import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from datetime import datetime, timezone

from aisre.masking import mask, mask_text

from .core import CircuitOpen, DependencyError, MissingCredentials

SOURCE_TIMEOUT = 45.0  # seconds a whole source may take (several HTTP calls with retries)
_GOOD = ("live", "deactivated")


def _iso(t):
    return t.astimezone(timezone.utc).isoformat() if isinstance(t, datetime) else str(t)


def _reason(dep, e):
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
    if not deploys:
        return None, None
    failing = (deploys[0].get("commit") or {}).get("id")
    good = next((d["commit"]["id"] for d in deploys[1:] if d.get("status") in _GOOD
                 and (d.get("commit") or {}).get("id") not in (None, failing)), None)
    return good, failing


def collect_evidence(incident_id, service_id, window, last_good_sha=None, failing_sha=None, *,
                     render, github, owner_id=None, timeout=SOURCE_TIMEOUT):
    start, end = _iso(window[0]), _iso(window[1])
    kw = {"incident_id": incident_id}
    now = datetime.now(timezone.utc).isoformat()
    dash = f"https://dashboard.render.com/web/{service_id}"

    def logs():
        oid = owner_id or render.get_service(service_id, **kw)["ownerId"]
        r = render.logs(oid, service_id, start, end, **kw)
        lines = r.get("logs", []) if isinstance(r, dict) else []
        return ("render_logs", f"logs {service_id} {start}..{end}", dash + "/logs",
                "\n".join(f"{x.get('timestamp', '')} {x.get('message', '')}" for x in lines) or "(no log lines)")

    def deploys_():
        ds = _deploy_list(render.list_deploys(service_id, **kw))
        body = "\n".join(f"{d.get('id')} status={d.get('status')} commit={(d.get('commit') or {}).get('id')} "
                         f"msg={(d.get('commit') or {}).get('message', '')!r} created={d.get('createdAt')} "
                         f"finished={d.get('finishedAt')}" for d in ds)
        return ds, ("render_deploys", f"deploys {service_id}", dash + "/events", body or "(no deploys)")

    def metrics():
        out, errs = {}, []
        for name in ("cpu", "memory", "http-requests"):
            try:
                out[name] = render.metrics(name, service_id, start, end, **kw)
            except (DependencyError, MissingCredentials) as e:
                errs.append(_reason("render", e))
                out[name] = "unavailable: " + errs[-1]
        if len(errs) == 3:
            raise DependencyError(errs[0].removeprefix("degraded: "))  # all refused -> missing source
        return ("render_metrics", f"metrics {service_id} {start}..{end}", dash + "/metrics", json.dumps(out))

    def diff(deploys_future):
        good, bad = last_good_sha, failing_sha
        if not (good and bad):
            try:
                ds, _ = deploys_future.result(timeout)
            except Exception as e:
                raise DependencyError(f"commits unknown, Render deploys unavailable: {_reason('render', e)}")
            g, b = derive_shas(ds)
            good, bad = good or g, bad or b
        if not (good and bad):
            raise DependencyError("could not determine last good and failing commits")
        c = github.compare(good, bad, **kw)
        files = [{k: f.get(k) for k in ("filename", "status", "additions", "deletions")}
                 | {"patch": (f.get("patch") or "")[:4000]} for f in (c.get("files") or [])[:50]]
        body = json.dumps({"base": good, "head": bad, "ahead_by": c.get("ahead_by"), "files": files})
        return ("github_diff", f"compare {good}...{bad}", f"https://github.com/{github.repo}/compare/{good}...{bad}",
                body[:30000])

    items, missing = [], []
    ex = ThreadPoolExecutor(max_workers=4)
    try:
        fd = ex.submit(deploys_)
        jobs = [("render_logs", "render", ex.submit(logs)), ("render_deploys", "render", fd),
                ("render_metrics", "render", ex.submit(metrics)), ("github_diff", "github", ex.submit(diff, fd))]
        for src, dep, f in jobs:
            try:
                r = f.result(timeout)
                r = r[1] if src == "render_deploys" else r
                items.append({"source": r[0], "query": r[1], "time": now, "link": r[2], "body": mask(r[3])})
            except FutTimeout:
                missing.append({"source": src, "reason": f"degraded: {dep} timed out"})
            except Exception as e:
                missing.append({"source": src, "reason": _reason(dep, e)})
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return items, missing


def store_evidence(conn, incident_id, items, missing):
    for i in items:
        conn.execute("INSERT INTO evidence_item (incident_id, source, query, link, body) VALUES (%s,%s,%s,%s,%s)",
                     (incident_id, i["source"], mask_text(i["query"] or ""), i.get("link"), mask_text(i["body"])))
    for m in missing:
        conn.execute("INSERT INTO evidence_item (incident_id, source, missing, missing_reason) "
                     "VALUES (%s,%s,true,%s)", (incident_id, m["source"], mask_text(m["reason"])))
