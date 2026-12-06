"""HTTP core shared by the Render and GitHub adapters (NFR-12, NFR-20).

One call = timeout, up to RETRIES retries with exponential backoff on timeout/5xx/429 (Retry-After honoured,
capped), a per-dependency circuit breaker, and one outgoing-call log entry per attempt (allowed or refused).
Log fields: ts, dependency, method, host, path, outcome, status, incident_id. Never headers, query or tokens.
"""
import http.client
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TIMEOUT = 10.0        # seconds per HTTP call
RETRIES = 2           # retries after the first attempt (3 attempts total)
BACKOFF = 0.5         # 0.5s, 1s, ... doubled per retry
RETRY_AFTER_CAP = 5.0
BREAKER_THRESHOLD = 3  # consecutive failed calls (after retries) that open the breaker
BREAKER_COOLDOWN = 30.0  # seconds open before one half-open trial


class Refused(Exception):
    """A call outside the allowlist; nothing was sent."""


class MissingCredentials(Exception):
    pass


class DependencyError(Exception):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


class CircuitOpen(DependencyError):
    pass


class CallLog:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("AISRE_CALL_LOG")
                         or Path(__file__).resolve().parents[2] / "var" / "outgoing_calls.jsonl")
        self.entries = []
        self._lock = threading.Lock()

    def record(self, dependency, method, host, path, outcome, status=None, incident_id=None):
        e = {"ts": datetime.now(timezone.utc).isoformat(), "dependency": dependency, "method": method,
             "host": host, "path": path, "outcome": outcome, "status": status, "incident_id": incident_id}
        with self._lock:
            self.entries.append(e)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(e) + "\n")
            except OSError:
                pass  # the in-memory list still has it


class Breaker:
    def __init__(self, threshold=BREAKER_THRESHOLD, cooldown=BREAKER_COOLDOWN, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures, self.opened_at, self._lock = 0, None, threading.Lock()

    def allow(self):
        with self._lock:
            if self.opened_at is None:
                return True
            if self.clock() - self.opened_at >= self.cooldown:
                self.opened_at = self.clock()  # half-open: one trial; failure re-opens, success closes
                return True
            return False

    def success(self):
        with self._lock:
            self.failures, self.opened_at = 0, None

    def failure(self):
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = self.clock()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # never follow: a redirect would carry Authorization to a host outside the allowlist


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(method, url, headers, timeout):
    """-> (status, headers dict, body bytes). Raises TimeoutError / OSError on network failure."""
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise e.reason
        raise OSError(str(e.reason))


class Client:
    def __init__(self, name, base_url, headers=None, *, transport=urllib_transport, log=None, breaker=None,
                 timeout=TIMEOUT, retries=RETRIES, backoff=BACKOFF, sleep=time.sleep):
        self.name, self.base_url = name, base_url.rstrip("/")
        self.host = urllib.parse.urlsplit(base_url).hostname
        self.headers = headers or (lambda: {})  # called per request so env tokens are read at call time
        self.transport, self.log, self.breaker = transport, log or CallLog(), breaker or Breaker()
        self.timeout, self.retries, self.backoff, self.sleep = timeout, retries, backoff, sleep

    def refuse(self, method, path, incident_id=None):
        self.log.record(self.name, method, self.host, path, "refused", None, incident_id)
        raise Refused(f"{self.name}: {method} {path} is not allowlisted")

    def get(self, path, query=None, incident_id=None):
        """GET and return parsed JSON (or text). Raises CircuitOpen / DependencyError / MissingCredentials."""
        hdrs = self.headers()  # may raise MissingCredentials before anything is sent
        if not self.breaker.allow():
            self.log.record(self.name, "GET", self.host, path, "circuit_open", None, incident_id)
            raise CircuitOpen(f"{self.name} circuit open")
        url = self.base_url + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
        last = None
        for attempt in range(self.retries + 1):
            wait = self.backoff * 2 ** attempt
            try:
                status, rh, body = self.transport("GET", url, hdrs, self.timeout)
            except TimeoutError:
                self.log.record(self.name, "GET", self.host, path, "timeout", None, incident_id)
                last = DependencyError(f"{self.name} timed out")
            except (OSError, http.client.HTTPException, ValueError) as e:
                self.log.record(self.name, "GET", self.host, path, "error", None, incident_id)
                last = DependencyError(f"{self.name} network error: {type(e).__name__}")
            else:
                redirect = 300 <= status < 400
                self.log.record(self.name, "GET", self.host, path,
                                "ok" if status < 300 else "redirect_refused" if redirect else f"http_{status}",
                                status, incident_id)
                if redirect:  # never followed, never retried
                    self.breaker.success()
                    raise DependencyError(f"{self.name} returned redirect HTTP {status} (not followed)", status)
                if status < 300:
                    self.breaker.success()
                    try:
                        return json.loads(body)
                    except ValueError:
                        return body.decode("utf-8", "replace")
                if status < 500 and status != 429:
                    self.breaker.success()  # the dependency answered; this is a refusal, not an outage
                    raise DependencyError(f"{self.name} returned HTTP {status}", status)
                last = DependencyError(f"{self.name} returned HTTP {status}", status)
                try:
                    ra = float(dict((k.lower(), v) for k, v in rh.items()).get("retry-after", "nan"))
                    if math.isfinite(ra):
                        wait = min(max(ra, 0.0), RETRY_AFTER_CAP)
                except (TypeError, ValueError):
                    pass
            if attempt < self.retries:
                self.sleep(wait)
        self.breaker.failure()
        raise last
