import importlib
import os

import pytest

from aisre import dotenv
from aisre import worker as w

NEEDED = ["AISRE_REPO_CLONE", "AISRE_BASE_COMMIT", "AISRE_GITHUB_REPO", "AISRE_IMPORT_MODULE"]


def test_dotenv_parses_and_never_leaks(tmp_path, monkeypatch, capsys):
    for k in ("W_A", "W_B", "W_C", "W_D", "W_SET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("W_SET", "keep")
    f = tmp_path / ".env"
    f.write_bytes('﻿# c\n\nW_A="quoted sECRET1"\nW_B=\'single\'\nW_C=plain=eq\nW_SET=new\nnoequals\n'.encode("utf-8"))
    names = dotenv.load(f)
    out = capsys.readouterr()
    assert names == ["W_A", "W_B", "W_C"]
    assert (os.environ["W_A"], os.environ["W_B"], os.environ["W_C"], os.environ["W_SET"]) == \
        ("quoted sECRET1", "single", "plain=eq", "keep")
    assert "sECRET1" not in repr(names) + out.out + out.err
    for k in ("W_A", "W_B", "W_C"):
        monkeypatch.delenv(k)


def test_dotenv_missing_file(tmp_path):
    assert dotenv.load(tmp_path / "nope") == []


def _build(monkeypatch, tmp_path):
    monkeypatch.setattr(dotenv, "load", lambda path=None: [])  # never read the real .env
    import aisre.worker.__main__ as m
    return importlib.reload(m)


def test_worker_wires_every_stage(monkeypatch, tmp_path):
    for k, v in zip(NEEDED, ["/x", "abc", "o/r", "app"]):
        monkeypatch.setenv(k, v)
    # the import-time fixer was built without AISRE_IMPORT_MODULE; check_config sees the env set now
    monkeypatch.setattr("aisre.lifecycle.fix._FIXER.import_module", "app")
    worker = _build(monkeypatch, tmp_path).build()
    assert set(w.INVESTIGATE + w.FIX + w.REWORK) <= set(worker.handlers)


def test_startup_names_missing_vars(monkeypatch, tmp_path):
    for k in NEEDED:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("aisre.lifecycle.fix._FIXER.import_module", None)
    monkeypatch.setattr("aisre.lifecycle.fix._FIXER._repo", None)
    monkeypatch.setattr("aisre.lifecycle.fix._FIXER._base", None)
    with pytest.raises(RuntimeError) as e:
        _build(monkeypatch, tmp_path).build()
    assert all(k in str(e.value) for k in NEEDED)


def test_api_raise_subcommand(monkeypatch, capsys):
    import aisre.api
    from aisre.api.__main__ import main
    monkeypatch.setattr(dotenv, "load", lambda path=None: [])
    seen = []
    monkeypatch.setattr(aisre.api, "raise_incident", lambda *a: seen.append(a) or 7)
    main(["raise", "checkout returns 500", "--service", "web"])
    assert seen == [("checkout returns 500", "web", None)] and capsys.readouterr().out.strip() == "7"
