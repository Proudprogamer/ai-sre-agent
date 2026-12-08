"""Live-run verification (T16): read-only checks over incidents the engineer ran by hand. Run with -m live."""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import psycopg
import pytest

from aisre import dotenv
from aisre.db import DEFAULT_URL
from live_checks import run_id

def pytest_configure(config):
    if (config.getoption("-m") or "").strip() == "live":
        dotenv.load()  # repo-root .env, only through aisre.dotenv, only for live runs; values are never printed
    config.addinivalue_line("markers", "live: verifies a recorded live run (needs .env, DB, GitHub); run with -m live")


def pytest_collection_modifyitems(config, items):
    if "live" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="live run check: use -m live")
    for i in items:
        if i.get_closest_marker("live"):
            i.add_marker(skip)


@pytest.fixture(scope="session")
def runs():
    return json.loads((Path(__file__).parent / "runs.json").read_text())


def _inc(name):
    return pytest.fixture(lambda runs: run_id(runs, name))  # listed first in a test: a missing id fails before any connection


inc_a, inc_b, inc_c = _inc("A"), _inc("B"), _inc("C")


@pytest.fixture
def conn():
    with psycopg.connect(os.environ.get("DATABASE_URL", DEFAULT_URL), autocommit=True) as c:
        c.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        yield c


class GitHub:
    """GET only, plain urllib. get(path) -> (status, json or None)."""

    def __init__(self):
        self.repo = os.environ.get("AISRE_GITHUB_REPO")
        if not self.repo:
            pytest.fail("AISRE_GITHUB_REPO is not set (put it in the repo-root .env)")

    def get(self, path):
        h = {"Accept": "application/vnd.github+json", "User-Agent": "aisre-live-check"}
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{self.repo}{path}", headers=h), timeout=30) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, None


@pytest.fixture
def github():
    return GitHub()
