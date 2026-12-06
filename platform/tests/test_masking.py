"""T03 masking tests (NFR-08, AC-7). All secrets here are fake; scanner-shaped ones are built from parts."""
import json

import pytest

from aisre.masking import mask, mask_text

GH = "ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000"
PEM = ("-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAKfakefakefakefake\nZmFrZWZha2VmYWtl\n"
       "-----END RSA PRIVATE KEY-----")
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlZmFrZQ"
STRIPE = "sk_" + "live_" + "A1b2C3d4E5f6G7h8I9j0K1l2"

# (text, fragment that must not survive)
POSITIVE = [
    ("GITHUB_TOKEN=" + GH, "ghp_FAKE"),
    ("token " + GH, "ghp_FAKE"),
    ("x gho_" + "a1B2" * 6, "gho_a1B2"),
    ("x ghu_" + "a1B2" * 6, "ghu_a1B2"),
    ("x ghs_" + "a1B2" * 6, "ghs_a1B2"),
    ("x ghr_" + "a1B2" * 6, "ghr_a1B2"),
    ("x github_pat_" + "a1B2c3D4e5" * 3, "github_pat_a1B2"),
    ("key sk-ant-api03-" + "Ab1-_" * 8, "sk-ant-api03"),
    ("key sk-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7", "sk-Ab1Cd2"),
    ("render rnd_" + "a1B2c3D4e5F6g7H8", "rnd_a1B2"),
    ("aws AKIA" + "ABCDEFGHIJKLMNOP", "AKIAABCDEF"),
    ("aws ASIA" + "ABCDEFGHIJKLMNOP", "ASIAABCDEF"),
    ("slack xoxb-" + "1234567890-abcdefABCDEF", "xoxb-1234"),
    ("stripe " + STRIPE, "live_A1b2"),
    ("stripe " + "sk_" + "test_" + "A1b2C3d4E5f6G7h8", "test_A1b2"),
    ("stripe " + "rk_" + "live_" + "A1b2C3d4E5f6G7h8", "live_A1b2"),
    ("Authorization: Bearer abcDEF123456.tokenvalue", "abcDEF123456"),
    ("curl -H 'Bearer abcDEF123456tokenvalue'", "abcDEF123456"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA"),
    ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
    ("jwt " + JWT, "eyJhbGci"),
    ("db postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb", "fakepass"),
    ("redis://:hunter2secret@cache:6379/0", "hunter2secret"),
    (PEM, "MIIBOgIBAAJB"),
    ("mail fake.person@example.invalid now", "fake.person@example.invalid"),
    ("call +1 415 555 2671 please", "555 2671"),
    ("call +91 98765 43210 please", "98765 43210"),
    ("call (415) 555-2671 please", "555-2671"),
    ("call 415-555-2671 please", "555-2671"),
    ("call 98765 43210 please", "98765 43210"),
    ("call +44 7911 123456 please", "7911 123456"),
    ("card 4111 1111 1111 1111 ok", "4111 1111"),
    ("card 4111-1111-1111-1111 ok", "4111-1111"),
    ("card 4111111111111111 ok", "4111111111111111"),
    ("card 378282246310005 ok", "378282246310005"),
    ("DB_PASSWORD=hunter2", "hunter2"),
    ("db_passwd: hunter2", "hunter2"),
    ("PWD=hunter2", "hunter2"),
    ('{"API_KEY": "abc123xyz"}', "abc123xyz"),
    ('{\\"PRIVATE_KEY\\": \\"abc123xyz\\"}', "abc123xyz"),
    ("SECRET_KEY='abc123xyz'", "abc123xyz"),
    ("client_secret=abc123xyz&x=1", "abc123xyz"),
    ("AWS_CREDENTIALS = abc123xyz", "abc123xyz"),
    ("Cookie: sid=abc123xyz; other=zzz999", "zzz999"),
    ("session_id=abc123xyz", "abc123xyz"),
    ("DATABASE_URL=postgres://u@h/db?x=1", "postgres://u@h"),
    ("SENTRY_DSN=https://abc123xyz@o1.ingest.example/1", "abc123xyz"),
    ("authorization: abc123xyz", "abc123xyz"),
]

NEGATIVE = [
    "TAX_RATE='eight-percent'",
    "HTTP 500 Internal Server Error",
    "GET /health 200 12ms",
    "2026-12-06T08:15:30.123Z request started",
    "2026-12-06 08:15:30 +05:30 done",
    "commit 849a0df1c2b3d4e5f60718293a4b5c6d7e8f9012 landed",
    "see https://github.com/acme/shop/commit/849a0df1c2b3d4e5f60718293a4b5c6d7e8f9012",
    "postgres://fake-host.invalid:5432/fakedb",
    "card 4111 1111 1111 1112 fails luhn",
    "ts 1733472000123 epoch ms",
    "order 12345 qty 3 price 19.99",
    "werkzeug.exceptions.Unauthorized: 401 Unauthorized: login required",
    "KeyError: 'user_id'",
    ('Traceback (most recent call last):\n  File "/app/flask/app.py", line 1473, in wsgi_app\n'
     '    response = self.full_dispatch_request()\n  File "/app/shop/views.py", line 42, in checkout\n'
     '    total = cart.total * TAX_RATE\nZeroDivisionError: division by zero'),
]


def test_ac7_planted_values_never_survive():
    text = (f"boot GITHUB_TOKEN={GH}\nconnect postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb\n"
            "user fake.person@example.invalid logged in")
    for out in (mask_text(text), mask({"evidence": [{"body": text}]})["evidence"][0]["body"]):
        assert "ghp_FAKE" not in out
        assert "fakepass" not in out
        assert "fake.person@example.invalid" not in out
        assert "fakeuser" in out and "fake-host.invalid" in out  # scheme/user/host stay readable


@pytest.mark.parametrize("text,secret", POSITIVE)
def test_positive_masked_and_idempotent(text, secret):
    out = mask_text(text)
    assert secret not in out, out
    assert "[MASKED:sha256:" in out
    assert mask_text(out) == out


@pytest.mark.parametrize("text", NEGATIVE)
def test_negative_unchanged(text):
    assert mask_text(text) == text


def test_conn_string_keeps_scheme_user_host():
    out = mask_text("postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb")
    assert out.startswith("postgres://fakeuser:[MASKED:sha256:")
    assert out.endswith("]@fake-host.invalid:5432/fakedb")


def test_fingerprint_stable_and_distinct():
    a1 = mask_text("DB_PASSWORD=hunter2")
    a2 = mask_text("password: hunter2")
    b = mask_text("DB_PASSWORD=hunter3")
    assert a1.split("=")[1] == a2.split(": ")[1]
    assert a1 != b
    assert mask({"token": "hunter2"})["token"] == a1.split("=")[1]
    assert mask({"token": "hunter2"})["token"] != mask({"token": "hunter3"})["token"]


def test_dict_keys_any_type_nested():
    obj = {
        "name": "svc", "count": 3, "ok": None,
        "Api_Key": 12345, "password": ["a", "b"], "auth": {"user": "u", "pw": "p"},
        "nested": [{"X-Session-Token": "abc"}, ("t", {"cookie": "c=1"})],
        "note": "mail fake.person@example.invalid",
    }
    out = mask(obj)
    assert out["name"] == "svc" and out["count"] == 3 and out["ok"] is None
    for k in ("Api_Key", "password", "auth"):
        assert isinstance(out[k], str) and out[k].startswith("[MASKED:sha256:")
    assert out["nested"][0]["X-Session-Token"].startswith("[MASKED:")
    assert isinstance(out["nested"][1], tuple) and out["nested"][1][1]["cookie"].startswith("[MASKED:")
    assert "fake.person" not in out["note"]
    assert mask(out) == out
    assert "12345" not in json.dumps(out) and "hunter" not in json.dumps(out)


def test_render_log_line_json():
    line = json.dumps({
        "timestamp": "2026-12-06T08:00:00.123Z", "level": "error", "service": "fake-app", "status": 500,
        "message": f"connect failed postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb "
                   f"for fake.person@example.invalid GITHUB_TOKEN={GH} retrying",
        "headers": {"Authorization": "Bearer abcDEF123456.tokenvalue", "Cookie": "sid=abc123xyz"},
    })
    out = mask_text(line)
    for s in ("fakepass", "ghp_FAKE", "fake.person@example.invalid", "abcDEF123456", "abc123xyz"):
        assert s not in out
    parsed = json.loads(out)  # still valid JSON
    assert parsed["level"] == "error" and parsed["status"] == 500
    assert parsed["timestamp"] == "2026-12-06T08:00:00.123Z"
    assert "connect failed" in parsed["message"]
    assert mask_text(out) == out
    m = mask(json.loads(line))
    assert "fakepass" not in json.dumps(m) and m["headers"]["Authorization"].startswith("[MASKED:")


def test_never_raises_on_odd_input():
    circular = {}
    circular["self"] = circular
    for v in (None, b"\xff\xfe pw=abc", b"token=abc123", 1, 2.5, True, {1, 2}, object(), circular,
              "\ud800", {b"k": b"v"}, {None: "x"}, [[[]]], ""):
        mask(v)
        mask_text(v)
    assert mask(None) is None and mask(7) == 7
    assert "abc123" not in mask(b"token=abc123")
    assert mask_text(None) == "None"
