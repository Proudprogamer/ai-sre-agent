import os
from pathlib import Path

import psycopg

DEFAULT_URL = "postgresql://aisre:aisre@localhost:5432/aisre"


def connect():
    return psycopg.connect(os.environ.get("DATABASE_URL", DEFAULT_URL))


def init_schema(conn):
    conn.execute((Path(__file__).parent / "schema.sql").read_text())
    if not conn.autocommit:
        conn.commit()
