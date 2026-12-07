"""T16b: the model is shown its JSON schema; Render gets Z-form times. Offline."""
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
import pytest

from aisre.adapters import collect_evidence
from aisre.adapters.evidence import _iso
from aisre.db import init_schema
from aisre.model import FakeModel, call_model

ROOT = Path(__file__).resolve().parents[2]
TEST_URL = "postgresql://aisre:aisre@localhost:5432/aisre_test_live_fixes"
ADMIN_URL = "postgresql://aisre:aisre@localhost:5432/aisre"
SCHEMA = {"type": "object", "required": ["statement"], "properties": {"statement": {"type": "string"}}}
SCHEMA_JSON = json.dumps(SCHEMA, separators=(",", ":"))
HEAD = "Reply with only a JSON object that matches this JSON Schema:"


@pytest.fixture(scope="session")
def conn():
    subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname='aisre_test_live_fixes'").fetchone():
            admin.execute("CREATE DATABASE aisre_test_live_fixes")
    c = psycopg.connect(TEST_URL, autocommit=True)
    c.execute("DROP SCHEMA public CASCADE")
    c.execute("CREATE SCHEMA public")
    init_schema(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("AISRE_MASK_KEY", "test-key")
    monkeypatch.setenv("AISRE_TOKEN_CAP", "1000000")


@pytest.fixture
def inc(conn):
    return conn.execute("INSERT INTO incident (symptom) VALUES ('checkout 500s') RETURNING id").fetchone()[0]


def go(conn, inc, fake, prompt, **kw):
    return call_model(conn, inc, "hypotheses and priority", prompt, backend=fake, tools_policy="none",
                      sleep=lambda _: None, **kw)


def test_schema_in_first_and_retry_prompt_and_masking_kept(conn, inc):
    secret = "GITHUB_TOKEN=ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0001"
    fake = FakeModel(['{"nope": 1}', '{"statement": "x"}'])
    go(conn, inc, fake, f"incident {secret}", schema=SCHEMA)
    first, retry = (c["prompt"] for c in fake.calls)
    for p in (first, retry):
        assert p.endswith(f"{HEAD}\n{SCHEMA_JSON}")
        assert "ghp_FAKEFAKE" not in p
    assert "Your previous answer was rejected" in retry


def test_no_schema_prompt_unchanged(conn, inc):
    fake = FakeModel(["hi"])
    go(conn, inc, fake, "plain prompt")
    assert fake.calls[0]["prompt"] == "plain prompt"


def test_iso_is_utc_seconds_z():
    t = datetime(2026, 12, 7, 10, 2, 36, 692833, tzinfo=timezone(timedelta(hours=2)))
    assert _iso(t) == "2026-12-07T08:02:36Z"
    assert _iso("2026-01-01T00:00:00Z") == "2026-01-01T00:00:00Z"


def test_collect_evidence_passes_z_times():
    r, g = MagicMock(), MagicMock()
    r.get_service.return_value = {"ownerId": "own-1"}
    r.logs.return_value = {"logs": []}
    t0 = datetime(2026, 12, 7, 8, 0, 0, 5, tzinfo=timezone.utc)
    collect_evidence(1, "svc-1", (t0, t0 + timedelta(hours=1, microseconds=7)), render=r, github=g)
    assert r.logs.call_args.args[2:4] == ("2026-12-07T08:00:00Z", "2026-12-07T09:00:00Z")
    assert r.metrics.call_args.args[2:4] == ("2026-12-07T08:00:00Z", "2026-12-07T09:00:00Z")
