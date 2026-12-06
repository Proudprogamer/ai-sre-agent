"""Masking (NFR-08): credentials and personal data are masked before storing and before any model call.

Public API: mask_text(str) -> str, mask(obj) -> obj. Stdlib only. Idempotent, never raises (fails closed).

Pattern list, applied in this order by mask_text:
  1. PEM private-key blocks (BEGIN..END, or to end of text if truncated)
  2. passwords in URLs: scheme://user:PASSWORD@host
  3. JWTs (eyJ...), GitHub (ghp_/gho_/ghu_/ghs_/ghr_/github_pat_), Anthropic/OpenAI sk-..., Render rnd_,
     AWS AKIA/ASIA, Slack xox[abprs]-, Stripe sk_/rk_ live/test, Google AIza, GitLab glpat-, whsec_, npm_,
     `Bearer <tok>`, `Basic <b64>`
  4. secret-looking key names (SECRET TOKEN PASSWORD PASSWD PWD PASS(word segment) PASSPHRASE KEY CREDENTIAL AUTH
     COOKIE SESSION DSN DATABASE_URL PRIVATE SIGNATURE BEARER SALT, case-insensitive) in KEY=value / KEY: value /
     "KEY": "value" text and `--flag value` CLI args; `Bearer|Basic|Token|Digest <x>` values are masked whole;
     a KEY=value at line start (env dump) and Cookie values are masked to end of line; unterminated quotes too.
     Not masked: true/false/null/none values, names ending _TTL _TIMEOUT _EXPIRY _LIFETIME _SECONDS _LENGTH
     _PREFIX _HEADER _NAME, and the key `tokens`.
  5. email addresses (also URL-encoded %40; alphabetic TLD required so pkg@1.2.3 survives)
  6. card numbers (13-19 digits, separators ok, Luhn, first digit 2-6)
  7. phones: +international, US 3-3-4, Indian 5+5 mobile
Dict values under secret-looking keys are fingerprinted whatever their type.
A masked value looks like [MASKED:sha256:<8 hex>] (HMAC-SHA256, key from env AISRE_MASK_KEY or ~/.aisre/mask.key) so the engineer can see a value changed.

ponytail: ceilings. Masking too much is accepted, too little is not, but gaps exist: key matching is
substring-based ("monkey=1" is masked; "KeyError"/"Unauthorized" are exempted); unquoted values end at
whitespace ("password: two words" leaks the second word); free-text secrets with no key name and no
known format (e.g. a bare random string) are not detectable; unseparated 10-digit ids starting 6-9 look like
Indian mobiles and get masked; the fingerprint is a 32-bit HMAC prefix: stable within one installation, and guessing
low-entropy secrets needs the installation key; Digest/other multi-part header values are masked only up to the
first comma when inline; there is no input size guard (very large unbroken words are scanned in full, and the
nested-quantifier regexes could be slow on pathological input; no cap is applied on purpose); names/addresses (non-email PII) are not masked.
"""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

_NAMES = (r"SECRET|TOKEN|PASSWORD|PASSWD|PWD|PASSPHRASE|(?<![A-Za-z0-9])PASS(?![A-Za-z0-9])|KEY(?!ERROR)"
          r"|CREDENTIAL|AUTH(?!OR(?!IZATION))|COOKIE|SESSION|DSN|DATABASE_URL|PRIVATE|SIGNATURE|BEARER|SALT")
_SECRET_KEY = re.compile(_NAMES, re.I)
_EXEMPT_SUFFIX = ("_TTL", "_TIMEOUT", "_EXPIRY", "_LIFETIME", "_SECONDS", "_LENGTH", "_PREFIX", "_HEADER", "_NAME")
_DONE = re.compile(r"\[MASKED:(?:sha256:[0-9a-f]{8}|unprocessable)\]")
_SCHEME = re.compile(r"^(?:Bearer|Basic|Token|Digest)\s+", re.I)
_FILEKEY = None


def _key():
    global _FILEKEY
    k = os.environ.get("AISRE_MASK_KEY")
    if k:
        return k.encode()
    if _FILEKEY is None:
        path = Path.home() / ".aisre" / "mask.key"
        try:
            _FILEKEY = path.read_text().strip().encode()
        except OSError:
            _FILEKEY = b""
        if not _FILEKEY:
            _FILEKEY = os.urandom(32).hex().encode()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(_FILEKEY.decode())
            except FileExistsError:
                try:
                    _FILEKEY = path.read_text().strip().encode() or _FILEKEY
                except OSError:
                    pass
            except OSError:
                pass  # unwritable home: per-process key, fingerprints just differ across runs
    return _FILEKEY


def _fp(v):
    if not isinstance(v, str):
        try:
            v = json.dumps(v, sort_keys=True, default=str)
        except Exception:
            v = repr(v)
    return "[MASKED:sha256:" + hmac.new(_key(), v.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:8] + "]"


def _done(v):
    return bool(_DONE.fullmatch(_SCHEME.sub("", v.strip())))


def _exempt_key(k):
    k = k.upper().replace("-", "_")
    return k == "TOKENS" or k.endswith(_EXEMPT_SUFFIX)


def _plain(v):
    return v is None or isinstance(v, bool) or (isinstance(v, str) and v.strip().lower() in ("true", "false", "null", "none"))


def _skip(k, v):
    return not v.strip() or _done(v) or _plain(v) or _exempt_key(k)


def _secret_key(k):
    return bool(_SECRET_KEY.search(k)) and not _exempt_key(k)


_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
# password runs to the LAST @ in the run (passwords may hold / and @); over-masks a later email in the same URL
_URLPW = re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^\s:/@\[\]\"\']*:)([^\s\"\']+)@(?=[^\s@\"\']+)", re.I)
_B = r"(?<![A-Za-z0-9_\-])"
_TOKENS = [re.compile(p) for p in (
    _B + r"eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]+",
    _B + r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    _B + r"sk-[A-Za-z0-9_\-]{20,}",
    _B + r"rnd_[A-Za-z0-9]{16,}",
    _B + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])",
    _B + r"xox[abprs]-[A-Za-z0-9\-]{10,}",
    _B + r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}",
    _B + r"AIza[0-9A-Za-z_\-]{35}",
    _B + r"glpat-[A-Za-z0-9_\-]{20,}",
    _B + r"whsec_[A-Za-z0-9]{16,}",
    _B + r"npm_[A-Za-z0-9]{30,}",
)]
_BEARER = re.compile(r"\bBearer\s+([A-Za-z0-9._~+/=\-]{8,})", re.I)
# Basic standalone needs a digit/+/=/ / so prose like "Basic configuration" survives; `Authorization: Basic x` is
# caught by the key rule regardless.
_BASIC = re.compile(r"\bBasic\s+((?=[A-Za-z0-9+/]*[0-9+/=])[A-Za-z0-9+/]{8,}={0,2})")
_COOKIE = re.compile(r'(?<![\w.\-])(?P<k>[\w.\-]*cookie[\w.\-]*)(?:\\?["\'])?\s*[:=]\s*(?P<v>[^\s"\'\\][^\r\n"\'\\]*)', re.I)
_KEYVAL = re.compile(
    r'(?<![\w.\-])(?P<k>[\w.\-]*(?:' + _NAMES + r')[\w.\-]*)(?:\\?["\'])?\s*[:=]\s*(?:'
    r'\\"(?P<d1>(?:[^"\\\r\n]|\\(?!"))*)\\"'
    r'|"(?P<d2>(?:[^"\\\r\n]|\\.)*)"'
    r"|'(?P<d3>(?:[^'\\\r\n]|\\.)*)'"
    r'|\\?["\'](?P<d4>[^\r\n]*)'
    r'|(?P<u>(?:(?:Bearer|Basic|Token|Digest)\s+)?(?:\[MASKED:(?:sha256:[0-9a-f]{8}|unprocessable)\]|[^\s,;&"\'}\]\\]+)))',
    re.I)
_ENV = re.compile(r'^(?P<pre>[ \t]*(?:export[ \t]+)?(?P<k>[\w.\-]*(?:' + _NAMES + r')[\w.\-]*)[ \t]*[:=][ \t]*)'
                  r'(?P<v>[^\s"\'\\][^\r\n]*)', re.I | re.M)
_FLAG = re.compile(r'(?<![\w.\-])(?P<k>--[\w\-]*(?:' + _NAMES + r')[\w\-]*)[ \t]+'
                   r'(?:"(?P<d2>[^"\r\n]*)"|\'(?P<d3>[^\'\r\n]*)\'|(?P<u>[^\s\-"\'][^\s]*))', re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+(?:@|%40)[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9\-])")
_CARD = re.compile(r"(?<![\w+])(?:2[2-7]|[3-6]\d)(?:[ \-]?\d){11,17}(?!\w)")
_PHONES = [
    re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .\-]?\(?\d{1,5}\)?){2,5}(?!\d)"),
    re.compile(r"(?<![\w.+\-:/])(?:1[ .\-])?(?:\(\d{3}\)[ .\-]?|\d{3}[ .\-])\d{3}[ .\-]\d{4}(?![\w\-:])"),
    re.compile(r"(?<![\w.+\-:/])[6-9]\d{4}[ \-]?\d{5}(?![\w\-]|\.\d)"),
]


def _mask_group(m, names):
    for g in names:
        v = m.group(g)
        if v is not None:
            if _skip(m.group("k"), v):
                return m.group(0)
            s, e = m.span(g)
            o = m.start()
            return m.group(0)[:s - o] + _fp(v) + m.group(0)[e - o:]
    return m.group(0)


def _keyval(m):
    return _mask_group(m, ("d1", "d2", "d3", "d4", "u"))


def _flag(m):
    return _mask_group(m, ("d2", "d3", "u"))


def _tail(m):  # cookie / env-line values: mask the value, keep trailing whitespace
    v = m.group("v")
    r = v.rstrip()
    if _skip(m.group("k"), r):
        return m.group(0)
    return m.group(0)[:m.start("v") - m.start()] + _fp(r) + v[len(r):]


def _luhn(m):
    d = re.sub(r"\D", "", m.group(0))
    if 13 <= len(d) <= 19 and sum(
            (x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2))
            for i, x in enumerate(int(c) for c in reversed(d))) % 10 == 0:
        return _fp(d)
    return m.group(0)


def _phone(m):
    return _fp(m.group(0)) if sum(c.isdigit() for c in m.group(0)) >= 10 else m.group(0)


def mask_text(s):
    if not isinstance(s, str):
        s = mask(s)
        return s if isinstance(s, str) else str(s)
    try:
        s = _PEM.sub(lambda m: _fp(m.group(0)), s)
        s = _URLPW.sub(lambda m: m.group(0) if _done(m.group(2)) else m.group(1) + _fp(m.group(2)) + "@", s)
        for rx in _TOKENS:
            s = rx.sub(lambda m: _fp(m.group(0)), s)
        s = _BEARER.sub(lambda m: m.group(0).replace(m.group(1), _fp(m.group(1))), s)
        s = _BASIC.sub(lambda m: m.group(0).replace(m.group(1), _fp(m.group(1))), s)
        s = _COOKIE.sub(_tail, s)
        s = _ENV.sub(_tail, s)
        s = _FLAG.sub(_flag, s)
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
                if _secret_key(k) and not _plain(v) and v != "":
                    if isinstance(v, (bytes, bytearray)):
                        v = bytes(v).decode("utf-8", "replace")
                    out[mask_text(k)] = v if isinstance(v, str) and _done(v) else _fp(v)
                    continue
                k = mask_text(k)
            out[k] = _mask(v)
        return out
    if isinstance(o, (list, tuple)):
        return type(o)(_mask(v) for v in o) if type(o) in (list, tuple) else [_mask(v) for v in o]
    return mask_text(str(o))


def mask(obj):
    try:
        return _mask(obj)
    except Exception:  # includes RecursionError (circular input): fail closed
        return "[MASKED:unprocessable]"
