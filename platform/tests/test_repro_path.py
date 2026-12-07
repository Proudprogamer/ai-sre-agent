from aisre.lifecycle.fix import REPRO_SCHEMA, REPRO_SYSTEM, TEST_PATH
from aisre.model import validate
import re

P = REPRO_SCHEMA["properties"]["test_path"]


def test_system_prompt_says_tests_dir():
    assert "tests/" in REPRO_SYSTEM and "tests/test_cart_total.py" in REPRO_SYSTEM


def test_schema_pattern_agrees_with_test_path():
    for p in ["tests/test_a.py", "tests/sub/test_b-c.py", "tests/test_cart_total.py"]:
        assert TEST_PATH.fullmatch(p) and re.search(P["pattern"], p)
    for p in ["test_x.py", "app.py", "tests/x.txt"]:
        assert not TEST_PATH.fullmatch(p) and not re.search(P["pattern"], p)
    assert P["description"]


def test_validate_does_not_enforce_pattern():
    assert validate({"test_path": "test_x.py"}, REPRO_SCHEMA) is None  # the fix loop's TEST_PATH check is the guard
