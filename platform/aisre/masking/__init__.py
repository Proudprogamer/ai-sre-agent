"""Masking (NFR-08): credentials and personal data are masked before storing and before any model call.

Public API: mask_text(str) -> str, mask(obj) -> obj. Stdlib only. Idempotent, never raises (fails closed).

Pattern list, applied in this order by mask_text:
  1. PEM private-key blocks (BEGIN..END, or to end of text if truncated)
  2. passwords in URLs: scheme://user:PASSWORD@host
  3. JWTs (eyJ...), GitHub (ghp_/gho_/ghu_/ghs_/ghr_/github_pat_), Anthropic/OpenAI sk-..., Render rnd_,
     AWS AKIA/ASIA, Slack xox[abprs]-, Stripe sk_/rk_ live/test, `Bearer <tok>`, `Basic <b64>`
  4. secret-looking key names (SECRET TOKEN PASSWORD PASSWD PWD KEY CREDENTIAL AUTH COOKIE SESSION DSN
     DATABASE_URL, case-insensitive) in KEY=value / KEY: value / "KEY": "value" text; Cookie values to end of line
  5. email addresses
  6. card numbers (13-19 digits, separators ok, Luhn, first digit 2-6)
  7. phones: +international, US 3-3-4, Indian 5+5 mobile
Dict values under secret-looking keys are fingerprinted whatever their type.
A masked value looks like [MASKED:sha256:<8 hex>] so the engineer can see a value changed.

ponytail: ceilings. Masking too much is accepted, too little is not, but gaps exist: key matching is
substring-based ("monkey=1" is masked; "KeyError"/"Unauthorized" are exempted); unquoted values end at
whitespace ("password: two words" leaks the second word); free-text secrets with no key name and no
known format (e.g. a bare random string) are not detectable; unseparated 10-digit ids starting 6-9 look like
Indian mobiles and get masked; the fingerprint is an unsalted 32-bit sha256 prefix, so low-entropy
secrets (PINs, "hunter2") can be guessed from it; names/addresses (non-email PII) are not masked.
"""
import hashlib
import json
import re

_NAMES = (r"SECRET|TOKEN|PASSWORD|PASSWD|PWD|KEY(?!ERROR)|CREDENTIAL|AUTH(?!OR(?!IZATION))"
          r"|COOKIE|SESSION|DSN|DATABASE_URL")
_SECRET_KEY = re.compile(_NAMES, re.I)


def _fp(v):
    if not isinstance(v, str):
        try:
            v = json.dumps(v, sort_keys=True, default=str)
        except Exception:
            v = repr(v)
    return "[MASKED:sha256:" + hashlib.sha256(v.encode("utf-8", "replace")).hexdigest()[:8] + "]"


def _sub(rx, group=0):
    """Regex replacer that fingerprints `group`, skipping already-masked text (idempotence)."""
    def f(m):
        s = m.group(group)
        if "[MASKED:" in s:
            return m.group(0)
        return m.group(0).replace(s, _fp(s)) if group else _fp(s)
    return f


_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_URLPW = re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^\s:/@\[\]]*:)([^\s@/]+)(@)", re.I)
_B = r"(?<![A-Za-z0-9_\-])"
_TOKENS = [re.compile(p) for p in (
    _B + r"eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]+",
    _B + r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    _B + r"sk-[A-Za-z0-9_\-]{20,}",
    _B + r"rnd_[A-Za-z0-9]{16,}",
    _B + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])",
    _B + r"xox[abprs]-[A-Za-z0-9\-]{10,}",
    _B + r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}",
)]
_BEARER = re.compile(r"\b(?:Bearer\s+)([A-Za-z0-9._~+/=\-]{8,})", re.I)
# Basic standalone needs a digit/+/=/ / so prose like "Basic configuration" survives; `Authorization: Basic x` is
# caught by the key rule regardless.
_BASIC = re.compile(r"\bBasic\s+((?=[A-Za-z0-9+/]*[0-9+/=])[A-Za-z0-9+/]{8,}={0,2})")
_COOKIE = re.compile(r'(?<![\w.\-])([\w.\-]*cookie[\w.\-]*(?:\\?["\'])?\s*[:=]\s*)([^\s"\'\\][^\r\n"\'\\]*)', re.I)
_KEYVAL = re.compile(
    r'(?<![\w.\-])(?P<k>[\w.\-]*(?:' + _NAMES + r')[\w.\-]*)(?:\\?["\'])?\s*[:=]\s*'
    r'(?:(?P<o>\\?")(?P<d>[^"\\]*)(?P<c>\\?")|(?P<o2>\\?\')(?P<s>[^\'\\]*)(?P<c2>\\?\')'
    r'|(?P<u>(?:(?:Bearer|Basic)\s+)?[^\s,;&"\'}\]\\]+))', re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_CARD = re.compile(r"(?<![\d+])(?:2[2-7]|[3-6]\d)(?:[ \-]?\d){11,17}(?!\d)")
_PHONES = [
    re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .\-]?\(?\d{1,5}\)?){2,5}(?!\d)"),
    re.compile(r"(?<![\w.+\-:/])(?:1[ .\-])?(?:\(\d{3}\)[ .\-]?|\d{3}[ .\-])\d{3}[ .\-]\d{4}(?![\w\-:])"),
    re.compile(r"(?<![\w.+\-:/])[6-9]\d{4}[ \-]?\d{5}(?![\w\-]|\.\d)"),
]


def _keyval(m):
    inner = m.group("d") if m.group("o") else m.group("s") if m.group("o2") else m.group("u")
    if not inner or "[MASKED:" in inner or m.group("k").lower() == "keyerror":
        return m.group(0)
    s, e = m.span("d") if m.group("o") else m.span("s") if m.group("o2") else m.span("u")
    g = m.group(0)
    o = m.start()
    return g[:s - o] + _fp(inner) + g[e - o:]


def _luhn(m):
    d = re.sub(r"\D", "", m.group(0))
    if 13 <= len(d) <= 19 and sum(
            (x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2))
            for i, x in enumerate(int(c) for c in reversed(d))) % 10 == 0:
        return _fp(d)
    return m.group(0)


def _cookie(m):
    return m.group(0) if "[MASKED:" in m.group(2) else m.group(1) + _fp(m.group(2).strip())


def _phone(m):
    return _fp(m.group(0)) if sum(c.isdigit() for c in m.group(0)) >= 10 else m.group(0)


def mask_text(s):
    if not isinstance(s, str):
        s = mask(s)
        return s if isinstance(s, str) else str(s)
    try:
        s = _PEM.sub(lambda m: _fp(m.group(0)), s)
        s = _URLPW.sub(lambda m: m.group(0) if "[MASKED:" in m.group(2) else m.group(1) + _fp(m.group(2)) + m.group(3), s)
        for rx in _TOKENS:
            s = rx.sub(lambda m: _fp(m.group(0)), s)
        s = _BEARER.sub(lambda m: m.group(0) if "[MASKED:" in m.group(1) else m.group(0).replace(m.group(1), _fp(m.group(1))), s)
        s = _BASIC.sub(lambda m: m.group(0).replace(m.group(1), _fp(m.group(1))), s)
        s = _COOKIE.sub(_cookie, s)
        s = _KEYVAL.sub(_keyval, s)
        s = _EMAIL.sub(lambda m: _fp(m.group(0)), s)
        s = _CARD.sub(_luhn, s)
        for rx in _PHONES:
            s = rx.sub(_phone, s)
        return s
    except Exception:  # fail closed: never return unmasked text we could not process
        return "[MASKED:unprocessable]"


def _mask(o):
    if o is None or isinstance(o, (bool, int, float)):
        return o
    if isinstance(o, str):
        return mask_text(o)
    if isinstance(o, (bytes, bytearray)):
        return mask_text(bytes(o).decode("utf-8", "replace"))
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if isinstance(k, str):
                if _SECRET_KEY.search(k) and v is not None and v != "":
                    out[mask_text(k)] = v if isinstance(v, str) and "[MASKED:" in v else _fp(_plain(v))
                    continue
                k = mask_text(k)
            out[k] = _mask(v)
        return out
    if isinstance(o, (list, tuple)):
        return type(o)(_mask(v) for v in o) if type(o) in (list, tuple) else [_mask(v) for v in o]
    return mask_text(str(o))


def _plain(v):
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else v


def mask(obj):
    try:
        return _mask(obj)
    except Exception:  # includes RecursionError (circular input): fail closed
        return "[MASKED:unprocessable]"
