"""Load the repo-root .env into os.environ. Never logs or returns a value."""
import os
from pathlib import Path


def load(path=None):
    """Set variables from KEY=VALUE lines without overriding existing ones. Returns the names loaded."""
    p = Path(path) if path else Path(__file__).resolve().parents[2] / ".env"
    if not p.is_file():
        return []
    loaded = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = (s.strip() for s in line.split("=", 1))
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k and k not in os.environ:
            os.environ[k] = v
            loaded.append(k)
    return loaded
