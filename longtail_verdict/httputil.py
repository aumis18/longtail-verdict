"""Small JSON HTTP helper. Responses are parsed without binary floats.

Every request sends User-Agent longtail-verdict/0.1. Cloudflare in front of
the memo host rejects Python's default urllib agent with error 1010.
"""

from __future__ import annotations

import contextvars
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

USER_AGENT = "longtail-verdict/0.1"
_HTTP_SLOTS = threading.BoundedSemaphore(8)
read_deadline: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar("read_deadline", default=None)

_opener = urllib.request.build_opener()
_opener.addheaders = [("User-Agent", USER_AGENT)]
urllib.request.install_opener(_opener)


def loads(raw: bytes | str) -> Any:
    if isinstance(raw, bytes):
        text = raw.decode("utf-8")
    else:
        text = raw
    return json.loads(text, parse_float=str)


def apply_user_agent(request: urllib.request.Request) -> None:
    """Force the app User-Agent and drop Python-urllib if it was added."""
    for store in (request.headers, request.unredirected_hdrs):
        for key in list(store):
            if key.lower() == "user-agent":
                del store[key]
    request.add_header("User-Agent", USER_AGENT)


def short_http_message(status: int, body: bytes | str, *secrets: str) -> str:
    """Status plus a short body note. Headers and secrets are not included."""
    if isinstance(body, bytes):
        text = body.decode("utf-8", "replace")
    else:
        text = body or ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = " ".join(text.split())
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    match = re.search(r"error code:\s*\d+", text, flags=re.IGNORECASE)
    snippet = match.group(0) if match else text[:160]
    if snippet:
        return f"http_{status} {snippet}"[:300]
    return f"http_{status}"


def _transient_failure(exc: BaseException) -> bool:
    """Network blips and 5xx responses. A 4xx is not retried."""
    if isinstance(exc, urllib.error.HTTPError):
        return 500 <= int(exc.code) <= 599
    if isinstance(exc, (TimeoutError, ConnectionResetError, ConnectionAbortedError, ssl.SSLError)):
        return True
    if isinstance(exc, urllib.error.URLError):
        return True
    text = f"{type(exc).__name__}: {exc}"
    markers = ("UNEXPECTED_EOF", "Connection reset", "timed out", "EOF occurred", "RemoteDisconnected")
    return any(marker.lower() in text.lower() for marker in markers)


def _read_http(request: urllib.request.Request, timeout: float) -> tuple[int, bytes, Optional[str], bool]:
    try:
        with _HTTP_SLOTS:
            return _read_http_unlocked(request, timeout)
    except Exception as exc:  # noqa: BLE001
        if _transient_failure(exc):
            return 0, b"", f"{type(exc).__name__}: {exc}"[:300], True
        return 0, b"", f"{type(exc).__name__}: {exc}"[:300], False


def _read_http_unlocked(request: urllib.request.Request, timeout: float) -> tuple[int, bytes, Optional[str], bool]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            payload = response.read()
        return status, payload, None, False
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read()
        except Exception:
            payload = b""
        return int(exc.code), payload, short_http_message(exc.code, payload), _transient_failure(exc)
    except Exception as exc:  # noqa: BLE001 — transport failure becomes evidence, not a guess
        if _transient_failure(exc):
            return 0, b"", f"{type(exc).__name__}: {exc}"[:300], True
        return 0, b"", f"{type(exc).__name__}: {exc}"[:300], False


def _parse_payload(status: int, payload: bytes, err: Optional[str]) -> tuple[int, Any, Optional[str]]:
    request_json.raw_body = _body_text(payload)
    if err and not payload:
        return status, None, err
    if not payload:
        return status, None, None if status < 400 else (err or f"http_{status}")
    try:
        parsed = loads(payload)
    except json.JSONDecodeError:
        if status >= 400 or status == 0:
            return status, None, err or short_http_message(status, payload)
        return status, None, "unreadable_json"
    if status >= 400:
        return status, parsed, err or short_http_message(status, payload)
    return status, parsed, None


class _RequestJson:
    """JSON GET/POST. `retries` and `raw_body` are per thread."""

    def __init__(self) -> None:
        self._local = threading.local()

    @property
    def retries(self) -> int:
        return int(getattr(self._local, "retries", 0) or 0)

    @retries.setter
    def retries(self, value: int) -> None:
        self._local.retries = value

    @property
    def raw_body(self) -> str:
        return str(getattr(self._local, "raw_body", "") or "")

    @raw_body.setter
    def raw_body(self, value: str) -> None:
        self._local.raw_body = value

    def __call__(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: Optional[dict[str, str]] = None,
        body: Optional[dict[str, Any]] = None,
        timeout: float = 20.0,
        attempts: int = 3,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> tuple[int, Any, Optional[str]]:
        """Transient failures retry up to two times. `retries` is the extra attempts used.

        A pool deadline, when set, caps every attempt so the reads share one clock.
        """
        deadline = read_deadline.get()
        if deadline is not None:
            left = deadline - time.perf_counter()
            if left <= 0:
                self.retries = 0
                self.raw_body = ""
                return 0, None, "timeout"
            timeout = min(timeout, left)
            if left < 1.5:
                attempts = 1
        data = None
        req_headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if headers:
            req_headers.update(headers)
            req_headers["User-Agent"] = USER_AGENT
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        apply_user_agent(request)
        self.retries = 0
        last_status, last_payload, last_err = 0, b"", "no_attempt"
        tries = max(1, attempts)
        for attempt in range(tries):
            status, payload, err, transient = _read_http(request, timeout)
            last_status, last_payload, last_err = status, payload, err
            if not transient:
                self.retries = attempt
                return _parse_payload(status, payload, err)
            self.retries = attempt + 1
            if attempt + 1 >= tries:
                break
            sleeper(0.3 * (attempt + 1))
        self.retries = tries - 1
        return _parse_payload(last_status, last_payload, last_err)


def _body_text(payload: bytes) -> str:
    return payload.decode("utf-8", "replace")[:20000]


request_json = _RequestJson()
