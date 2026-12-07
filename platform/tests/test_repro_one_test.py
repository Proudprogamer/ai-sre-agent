from aisre.lifecycle import fix


def test_prompt_says_exactly_one_test_function():
    s = fix.REPRO_SYSTEM
    assert "exactly one test function" in s and "parametrize" in s and "tests/" in s


def _confirm(monkeypatch, counts):
    monkeypatch.setattr(fix, "_image", lambda sb: "img")
    monkeypatch.setattr(fix, "_run", lambda *a, **k: {"exit_code": 1, "output": "x", "full": ""})
    monkeypatch.setattr(fix, "_pytest", lambda r, n: counts)
    return fix._confirm_fails(type("S", (), {"wt": "."})(), "tests/t.py")


def test_confirm_returns_counts(monkeypatch):
    assert _confirm(monkeypatch, {"failed": 2}) == (False, "x", {"failed": 2})
    assert _confirm(monkeypatch, None)[2] is None


def test_refusal_shows_counts_or_unparsed(monkeypatch):
    assert "(counts: {'failed': 2}): " in fix._why_not_clean({"failed": 2}, "out")
    assert fix._why_not_clean(None, "out").startswith("reproduction test did not fail cleanly (unparsed output): ")
    assert fix._why_not_clean(None, "tail-xyz").endswith("tail-xyz")
