import os
from datetime import datetime

import psycopg
from werkzeug.exceptions import HTTPException
from flask import Flask, jsonify, request
from flask.json.provider import DefaultJSONProvider
from psycopg.rows import dict_row

from aisre.db import DEFAULT_URL
from aisre.lifecycle import checkpoints as ck
from aisre.model import TOKEN_CAP_DEFAULT
from aisre.observability import measures, timeline_export

ORG = os.environ.get("AISRE_ORG", "demo-org")
SERVICE = os.environ.get("AISRE_SERVICE", "test-app")
MAX_SYMPTOM = 2000
SOURCES = ("manual, dashboard", "manual, cli", "manual, api")
NOTIFICATION_KINDS = ("received", "checkpoint_waiting", "paused", "escalated", "inconclusive", "token_warning")


class BadInput(Exception):
    def __init__(self, error, field):
        self.error, self.field = error, field


def _conn(dsn=None):
    return psycopg.connect(dsn or os.environ.get("DATABASE_URL", DEFAULT_URL), row_factory=dict_row, autocommit=True)


def _text(value, field):
    """Optional string field: None/blank -> None; non-str or NUL -> BadInput."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise BadInput(f"{field} must be a string", field)
    if "\x00" in value:
        raise BadInput(f"{field} must not contain NUL bytes", field)
    return value.strip() or None


def create_incident(conn, symptom, service=None, detected_at=None, source="manual, dashboard", environment=None):
    """Insert incident + job + timeline + 'received' notification in one transaction. Returns id."""
    symptom = _text(symptom, "symptom")
    if not symptom:
        raise BadInput("symptom is required", "symptom")
    if len(symptom) > MAX_SYMPTOM:
        raise BadInput(f"symptom is longer than {MAX_SYMPTOM} characters", "symptom")
    service, environment = _text(service, "affected_service"), _text(environment, "environment")
    if detected_at is not None and not isinstance(detected_at, str):
        raise BadInput("detected_at must be an ISO time string", "detected_at")
    if source not in SOURCES:
        raise BadInput(f"source must be one of {SOURCES}", "source")
    if isinstance(detected_at, str):
        try:
            detected_at = datetime.fromisoformat(detected_at)
        except ValueError:
            raise BadInput("detected_at must be an ISO time", "detected_at")
    with conn.transaction():
        iid = conn.execute(
            "INSERT INTO incident (symptom, organization, environment, detected_at, source, affected_service, state, current_stage) "
            "VALUES (%s,%s,%s,COALESCE(%s, now()),%s,%s,'Queued','queue') RETURNING id",
            (symptom, ORG, environment or "production", detected_at, source, service or SERVICE),
        ).fetchone()["id"]
        conn.execute("INSERT INTO job (incident_id, status) VALUES (%s,'queued')", (iid,))
        for stage in ("acknowledge", "create record", "queue"):
            conn.execute(
                "INSERT INTO timeline_entry (incident_id, actor, action, stage, status) VALUES (%s,'platform',%s,%s,'ok')",
                (iid, stage, stage))
        conn.execute("INSERT INTO notification (incident_id, kind) VALUES (%s,'received')", (iid,))
    return iid


def raise_incident(symptom, service=None, detected_at=None, dsn=None):
    with _conn(dsn) as conn:
        return create_incident(conn, symptom, service, detected_at, source="manual, cli")


def _decorate(r):
    s = r["state"]
    r["waiting_on"] = {"AwaitingPriority": "checkpoint 1", "AwaitingApproval": "checkpoint 2",
                       "Paused": r.get("paused_reason"), "Queued": "queue"}.get(s)
    r["live"] = s in ("Investigating", "Fixing")
    return r


class _Json(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


def create_app(dsn=None, render=None, release=None, tip=None):
    """render / release / tip are test seams for the Render deploy list, fix.release and the Fix branch tip (T11)."""
    app = Flask(__name__)
    app.json = _Json(app)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

    @app.errorhandler(Exception)
    def any_error(e):
        if isinstance(e, HTTPException):
            return jsonify(error=e.description), e.code
        app.logger.exception("unhandled")
        return jsonify(error="internal error"), 500

    def db():
        return _conn(dsn)

    def q(sql, args=()):
        with db() as c:
            return c.execute(sql, args).fetchall()

    def exists(iid):
        return bool(q("SELECT 1 FROM incident WHERE id=%s", (iid,)))

    @app.errorhandler(BadInput)
    def bad(e):
        return jsonify(error=e.error, field=e.field), 400

    @app.post("/incidents")
    def post_incident():
        b = request.get_json(silent=True)
        if not isinstance(b, dict):
            raise BadInput("body must be a JSON object", "body")
        service = b.get("affected_service")
        if service is None:
            service = b.get("service")
        with _conn(dsn) as c:
            iid = create_incident(c, b.get("symptom"), service,
                                  b.get("detected_at"), b.get("source") or "manual, dashboard", b.get("environment"))
        return jsonify(id=iid, status="accepted"), 202

    @app.get("/incidents")
    def list_incidents():
        st = request.args.get("state") or None
        rows = q("SELECT id, affected_service AS service, symptom, state, proposed_priority, verified_priority, "
                 "current_stage, created_at AS raised_at, paused_reason FROM incident "
                 "WHERE (%s::text IS NULL OR state=%s) ORDER BY id DESC", (st, st))
        return jsonify([_decorate(r) for r in rows])

    @app.get("/incidents/<int:iid>")
    def get_incident(iid):
        rows = q("SELECT * FROM incident WHERE id=%s", (iid,))
        if not rows:
            return jsonify(error="not found"), 404
        return jsonify(_decorate(rows[0]))

    def child(path, sql):
        def view(iid):
            if not exists(iid):
                return jsonify(error="not found"), 404
            return jsonify(q(sql, (iid,)))
        app.add_url_rule(f"/incidents/<int:iid>/{path}", path, view)

    child("evidence", "SELECT * FROM evidence_item WHERE incident_id=%s ORDER BY id")
    child("deploys", "SELECT * FROM evidence_item WHERE incident_id=%s AND source='render_deploys' ORDER BY queried_at DESC, id DESC")
    child("hypotheses", "SELECT * FROM hypothesis WHERE incident_id=%s ORDER BY rank NULLS LAST, id")
    child("model-calls", "SELECT * FROM model_call WHERE incident_id=%s ORDER BY id")
    child("timeline", "SELECT * FROM timeline_entry WHERE incident_id=%s ORDER BY id")

    @app.get("/incidents/<int:iid>/attempts")
    def attempts(iid):
        if not exists(iid):
            return jsonify(error="not found"), 404
        tests = q("SELECT * FROM hypothesis_test WHERE incident_id=%s ORDER BY id", (iid,))
        for t in tests:
            t["attempts"] = q("SELECT * FROM attempt WHERE test_id=%s ORDER BY attempt_number", (t["id"],))
        return jsonify(tests)

    ports = ck.Ports(lambda: psycopg.connect(dsn or os.environ.get("DATABASE_URL", DEFAULT_URL), autocommit=True),
                     render, release, tip)

    @app.errorhandler(ck.Refusal)
    def refused(e):
        return jsonify(e.body), e.status

    def body():
        b = request.get_json(silent=True)
        if not isinstance(b, dict):
            raise BadInput("body must be a JSON object", "body")
        return b

    def post(path, fn, *extra):
        def view(iid):
            b = body()
            with db() as c:
                return jsonify(fn(c, iid, b, *extra))
        for p in path:
            app.add_url_rule(f"/incidents/<int:iid>/{p}", f"post_{p}", view, methods=["POST"])

    post(["checkpoint1"], ck.checkpoint1)
    post(["checkpoint2"], ck.checkpoint2, ports)
    post(["cancel"], ck.cancel, ports)
    post(["recovered", "mark-recovered"], ck.recovered)  # the contract says /recovered; SPEC's API table says /mark-recovered

    @app.get("/incidents/<int:iid>/checkpoint")
    def get_checkpoint(iid):
        with db() as c:
            return jsonify(ck.pending(c, iid, ports))

    @app.get("/incidents/<int:iid>/measures")
    def get_measures(iid):
        with db() as c:
            m = measures(c, iid)
        if not m:
            return jsonify(error="not found"), 404
        # ponytail: aisre.model reads AISRE_TOKEN_CAP inline (no accessor, and model/ is out of T11's scope); same rule repeated here.
        try:
            m["token_cap"] = int(os.environ.get("AISRE_TOKEN_CAP", TOKEN_CAP_DEFAULT))
        except ValueError:  # display only: model/ (out of T11's scope) raises on a non-numeric AISRE_TOKEN_CAP, so the real cap is not this
            m["token_cap"] = TOKEN_CAP_DEFAULT
        return jsonify(m)

    @app.get("/incidents/<int:iid>/timeline/export")
    def export_timeline(iid):
        with db() as c:
            t = timeline_export(c, iid)
        if t is None:
            return jsonify(error="not found"), 404
        r = jsonify(t)
        r.headers["Content-Disposition"] = f'attachment; filename="incident-{iid}-timeline.json"'
        return r

    @app.get("/notifications")
    def notifications():
        unread = request.args.get("unread") in ("1", "true")
        return jsonify(q("SELECT * FROM notification WHERE (NOT %s OR NOT read) ORDER BY id DESC", (unread,)))

    @app.post("/notifications/<int:nid>/read")
    def mark_read(nid):
        rows = q("UPDATE notification SET read=true WHERE id=%s RETURNING *", (nid,))
        return (jsonify(rows[0]), 200) if rows else (jsonify(error="not found"), 404)

    return app
