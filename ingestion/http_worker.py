"""Isolated network-only worker process for bounded HTTP requests.

Executes a single HTTP GET request in a dedicated subprocess with:
- No database access or inherited file descriptors (close_fds=True)
- Private JSON protocol over stdin and stdout (never argv or logs)
- Round-tripped cookie state across explicit requests
- Fail-closed redirects: every 3xx response fails immediately without following Location
- Hard wall-clock deadline across connect, headers, and incremental framed body reads
- Finite 16 MiB body cap rejecting oversized declared or accumulated bytes
"""

from __future__ import annotations

import http.client
import http.cookiejar
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

MAX_RESPONSE_BYTES = 16 * 1024 * 1024  # 16 MiB finite body cap
READ_CHUNK_BYTES = 16384
MAX_FRAMING_LINE_BYTES = 16384
MAX_TRAILER_BYTES = 65536

_TCHAR_RE = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_QUOTED_STRING_RE = rb'"(?:[\t \x21\x23-\x5b\x5d-\x7e\x80-\xff]|\\[\t \x21-\x7e\x80-\xff])*"'
_CHUNK_EXT_FULL_RE = re.compile(
    rb"^(?:[ \t]*;[ \t]*"
    + _TCHAR_RE
    + rb"(?:[ \t]*=[ \t]*(?:"
    + _TCHAR_RE
    + rb"|"
    + _QUOTED_STRING_RE
    + rb"))?)+[ \t]*$"
)
_TRAILER_FIELD_RE = re.compile(rb"^" + _TCHAR_RE + rb":[ \t\x21-\x7e\x80-\xff]*$")
_HEX_DIGITS = frozenset(b"0123456789abcdefABCDEF")


class StrictHTTPResponse(http.client.HTTPResponse):
    """HTTPResponse subclass enforcing strict RFC chunk framing, CRLF separators, and trailer termination."""

    def __init__(self, sock, debuglevel=0, method=None, url=None):
        super().__init__(sock, debuglevel=debuglevel, method=method, url=url)
        self._chunk_framing_complete = False

    def begin(self):
        self._chunk_framing_complete = False
        super().begin()

    def _read_next_chunk_size(self) -> int:
        if self.fp is None:
            raise http.client.IncompleteRead(b"")
        line = self.fp.readline(MAX_FRAMING_LINE_BYTES + 1)
        if len(line) > MAX_FRAMING_LINE_BYTES or not line.endswith(b"\r\n"):
            self._close_conn()
            raise http.client.IncompleteRead(b"")
        raw_line = line[:-2]
        semi = raw_line.find(b";")
        if semi >= 0:
            size_token = raw_line[:semi].rstrip(b" \t")
            ext_bytes = raw_line[semi:]
            if not _CHUNK_EXT_FULL_RE.match(ext_bytes):
                self._close_conn()
                raise http.client.IncompleteRead(b"")
        else:
            size_token = raw_line.rstrip(b" \t")
        if not size_token or any(b not in _HEX_DIGITS for b in size_token):
            self._close_conn()
            raise http.client.IncompleteRead(b"")
        return int(size_token, 16)

    def _read_and_discard_trailer(self) -> None:
        if self.fp is None:
            raise http.client.IncompleteRead(b"")
        total_trailer_bytes = 0
        while True:
            line = self.fp.readline(MAX_FRAMING_LINE_BYTES + 1)
            if len(line) > MAX_FRAMING_LINE_BYTES:
                self._close_conn()
                raise http.client.IncompleteRead(b"")
            if not line or not line.endswith(b"\r\n"):
                self._close_conn()
                raise http.client.IncompleteRead(b"")
            if line == b"\r\n":
                self._chunk_framing_complete = True
                return
            total_trailer_bytes += len(line)
            if total_trailer_bytes > MAX_TRAILER_BYTES:
                self._close_conn()
                raise http.client.IncompleteRead(b"")
            if not _TRAILER_FIELD_RE.match(line[:-2]):
                self._close_conn()
                raise http.client.IncompleteRead(b"")

    def _get_chunk_left(self) -> Optional[int]:
        chunk_left = self.chunk_left
        if not chunk_left:
            if chunk_left is not None:
                try:
                    sep = self._safe_read(2)
                except http.client.IncompleteRead:
                    self._close_conn()
                    raise
                if sep != b"\r\n":
                    self._close_conn()
                    raise http.client.IncompleteRead(b"")
            try:
                chunk_left = self._read_next_chunk_size()
            except ValueError as err:
                self._close_conn()
                raise http.client.IncompleteRead(b"") from err
            if chunk_left == 0:
                self._read_and_discard_trailer()
                self._close_conn()
                chunk_left = None
            self.chunk_left = chunk_left
        return chunk_left

    def _read1_chunked(self, n: int) -> bytes:
        chunk_left = self._get_chunk_left()
        if chunk_left is None or n == 0:
            return b""
        if not (0 <= n <= chunk_left):
            n = chunk_left
        read = self.fp.read1(n)
        self.chunk_left -= len(read)
        if not read:
            self._close_conn()
            raise http.client.IncompleteRead(b"")
        return read


class StrictHTTPConnection(http.client.HTTPConnection):
    response_class = StrictHTTPResponse


class StrictHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(StrictHTTPConnection, req)


if hasattr(http.client, "HTTPSConnection") and hasattr(urllib.request, "HTTPSHandler"):

    class StrictHTTPSConnection(http.client.HTTPSConnection):
        response_class = StrictHTTPResponse

    class StrictHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            kwargs: Dict[str, Any] = {"context": getattr(self, "_context", None)}
            if hasattr(self, "_check_hostname"):
                kwargs["check_hostname"] = self._check_hostname
            return self.do_open(StrictHTTPSConnection, req, **kwargs)

else:  # pragma: no cover
    StrictHTTPSConnection = None  # type: ignore
    StrictHTTPSHandler = None  # type: ignore


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect handler: every 3xx response fails without following Location."""

    _allows_redirects = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

    def http_error_301(self, req, fp, code, msg, headers):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)

    http_error_302 = http_error_303 = http_error_307 = http_error_308 = http_error_301


def build_strict_opener(
    cookie_jar: Optional[http.cookiejar.CookieJar] = None,
) -> urllib.request.OpenerDirector:
    """Builds a fail-closed urllib opener using StrictHTTPResponse for HTTP and HTTPS."""
    handlers: List[Any] = [StrictHTTPHandler(), NoRedirectHandler()]
    if StrictHTTPSHandler is not None:
        handlers.append(StrictHTTPSHandler())
    if cookie_jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(cookie_jar))
    return urllib.request.build_opener(*handlers)


_TRANSIENT_ERRORS = (
    socket.timeout,
    TimeoutError,
    ConnectionError,
    http.client.IncompleteRead,
    http.client.BadStatusLine,
    http.client.ResponseNotReady,
    urllib.error.URLError,
)

_CAPTCHA_MARKERS = (
    "captcha",
    "are you a human",
    "request unsuccessful. incapsula",
    "access denied",
)


def _looks_like_challenge(body: str) -> bool:
    sample = body[:4000].lower()
    return any(marker in sample for marker in _CAPTCHA_MARKERS)


def _cookie_jar_from_dicts(cookie_dicts: List[Dict[str, Any]]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    for c in cookie_dicts:
        try:
            cookie = http.cookiejar.Cookie(
                version=c.get("version", 0),
                name=c["name"],
                value=c["value"],
                port=c.get("port"),
                port_specified=c.get("port_specified", False),
                domain=c.get("domain", ""),
                domain_specified=c.get("domain_specified", False),
                domain_initial_dot=c.get("domain_initial_dot", False),
                path=c.get("path", "/"),
                path_specified=c.get("path_specified", True),
                secure=c.get("secure", False),
                expires=c.get("expires"),
                discard=c.get("discard", False),
                comment=c.get("comment"),
                comment_url=c.get("comment_url"),
                rest=c.get("rest", {}),
            )
            jar.set_cookie(cookie)
        except Exception:
            continue
    return jar


def _cookie_jar_to_dicts(jar: http.cookiejar.CookieJar) -> List[Dict[str, Any]]:
    results = []
    for cookie in jar:
        results.append(
            {
                "version": cookie.version,
                "name": cookie.name,
                "value": cookie.value,
                "port": cookie.port,
                "port_specified": cookie.port_specified,
                "domain": cookie.domain,
                "domain_specified": cookie.domain_specified,
                "domain_initial_dot": cookie.domain_initial_dot,
                "path": cookie.path,
                "path_specified": cookie.path_specified,
                "secure": cookie.secure,
                "expires": cookie.expires,
                "discard": cookie.discard,
            }
        )
    return results


def _set_handle_socket_timeout(handle: Any, timeout_sec: float) -> None:
    """Updates the underlying socket timeout on an open urllib response handle if present."""
    for path in (
        ("fp", "raw", "_sock"),
        ("fp", "_sock"),
    ):
        obj = handle
        for attr in path:
            obj = getattr(obj, attr, None)
            if obj is None:
                break
        if obj is not None and hasattr(obj, "settimeout"):
            try:
                obj.settimeout(max(0.001, float(timeout_sec)))
                return
            except Exception:
                pass


def _sanitize_headers(raw_headers: Any) -> Dict[str, str]:
    """Extracts safe response headers, stripping redirect locations and cookie material."""
    if not raw_headers or not hasattr(raw_headers, "items"):
        return {}
    safe: Dict[str, str] = {}
    for k, v in raw_headers.items():
        key_lower = str(k).lower()
        if key_lower in ("location", "set-cookie", "cookie", "authorization"):
            continue
        safe[key_lower] = str(v)
    return safe


def read_handle_bounded(
    handle: Any,
    deadline_mono: float,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> bytes:
    """Reads response body via framed read1(n) while enforcing deadline, framing, and size cap."""
    if time.monotonic() >= deadline_mono:
        raise TimeoutError("HTTP response body read exceeded deadline")

    if isinstance(handle, http.client.HTTPResponse) and not isinstance(handle, StrictHTTPResponse):
        handle.__class__ = StrictHTTPResponse
        if not hasattr(handle, "_chunk_framing_complete"):
            handle._chunk_framing_complete = False

    read1_fn = getattr(handle, "read1", None)
    if not callable(read1_fn):
        raise TypeError("response handle does not support framed read1")

    declared_length: Optional[int] = None
    raw_len = getattr(handle, "length", None)
    if isinstance(raw_len, int) and not isinstance(raw_len, bool) and raw_len >= 0:
        declared_length = raw_len
    elif hasattr(handle, "headers") and handle.headers and hasattr(handle.headers, "get"):
        cl_val = handle.headers.get("Content-Length") or handle.headers.get("content-length")
        if cl_val is not None:
            try:
                parsed_cl = int(str(cl_val).strip())
                if parsed_cl < 0:
                    raise http.client.InvalidHeader("negative Content-Length")
                declared_length = parsed_cl
            except ValueError as err:
                raise http.client.InvalidHeader("invalid Content-Length") from err

    if declared_length is not None and declared_length > max_bytes:
        raise ValueError("HTTP response Content-Length exceeds body size cap")

    chunks: List[bytes] = []
    accumulated = 0
    while True:
        rem = deadline_mono - time.monotonic()
        if rem <= 0.0:
            raise TimeoutError("HTTP response body read exceeded deadline")
        _set_handle_socket_timeout(handle, rem)
        chunk = read1_fn(READ_CHUNK_BYTES)
        if time.monotonic() >= deadline_mono:
            raise TimeoutError("HTTP response body read exceeded deadline")
        if not chunk:
            break
        if not isinstance(chunk, bytes):
            chunk = str(chunk).encode("utf-8")
        accumulated += len(chunk)
        if accumulated > max_bytes:
            raise ValueError("HTTP response body exceeded body size cap")
        chunks.append(chunk)

    if time.monotonic() >= deadline_mono:
        raise TimeoutError("HTTP response body read exceeded deadline")

    rem_length = getattr(handle, "length", None)
    if isinstance(rem_length, int) and not isinstance(rem_length, bool) and rem_length > 0:
        raise http.client.IncompleteRead(b"", expected=rem_length)

    if declared_length is not None and accumulated < declared_length:
        raise http.client.IncompleteRead(b"", expected=declared_length - accumulated)

    if getattr(handle, "chunked", False):
        if (
            getattr(handle, "chunk_left", None) is not None
            or not getattr(handle, "_chunk_framing_complete", False)
            or (hasattr(handle, "isclosed") and not handle.isclosed())
        ):
            raise http.client.IncompleteRead(b"")

    return b"".join(chunks)


def perform_request(payload: Dict[str, Any]) -> Dict[str, Any]:
    url = payload["url"]
    user_agent = payload.get("user_agent", "ChicagoVehicleAtlas/0.1")
    extra_headers = payload.get("headers") or payload.get("extra_headers") or {}
    timeout = max(0.01, float(payload.get("timeout", 30.0)))
    cookie_dicts = payload.get("cookies") or []
    max_bytes = int(payload.get("max_bytes", MAX_RESPONSE_BYTES))

    jar = _cookie_jar_from_dicts(cookie_dicts)
    opener = build_strict_opener(jar)

    request = urllib.request.Request(url, method="GET")
    request.add_header("User-Agent", user_agent)
    request.add_header("Accept", "text/html,application/json;q=0.9,*/*;q=0.5")
    for name, value in extra_headers.items():
        request.add_header(name, value)

    deadline_mono = time.monotonic() + timeout

    try:
        rem = deadline_mono - time.monotonic()
        if rem <= 0.0:
            raise TimeoutError("deadline expired before open")
        with opener.open(request, timeout=max(0.001, rem)) as handle:
            status = int(getattr(handle, "status", 200) or 200)
            if 300 <= status < 400:
                raise urllib.error.HTTPError(
                    url, status, "Redirects are disabled", getattr(handle, "headers", None), None
                )
            raw = read_handle_bounded(handle, deadline_mono, max_bytes=max_bytes)
            resp_headers = _sanitize_headers(getattr(handle, "headers", None))
            body = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)

        if _looks_like_challenge(body):
            return {
                "ok": False,
                "status": 403,
                "headers": resp_headers,
                "body": "",
                "url": url,
                "cookies": _cookie_jar_to_dicts(jar),
                "error": "AccessDenied",
                "message": "source returned a challenge page; halting",
            }

        return {
            "ok": True,
            "status": status,
            "headers": resp_headers,
            "body": body,
            "url": url,
            "cookies": _cookie_jar_to_dicts(jar),
            "error": None,
            "message": None,
        }
    except urllib.error.HTTPError as err:
        headers = _sanitize_headers(getattr(err, "headers", None))
        err_kind = "AccessDenied" if err.code in (401, 403) else "HTTPError"
        return {
            "ok": False,
            "status": err.code,
            "headers": headers,
            "body": "",
            "url": url,
            "cookies": _cookie_jar_to_dicts(jar),
            "error": err_kind,
            "message": "HTTP {}".format(err.code),
        }
    except _TRANSIENT_ERRORS as err:
        return {
            "ok": False,
            "status": None,
            "headers": {},
            "body": "",
            "url": url,
            "cookies": _cookie_jar_to_dicts(jar),
            "error": type(err).__name__,
            "message": "transient transport error",
        }
    except Exception as err:
        return {
            "ok": False,
            "status": None,
            "headers": {},
            "body": "",
            "url": url,
            "cookies": _cookie_jar_to_dicts(jar),
            "error": type(err).__name__,
            "message": "request failed",
        }


def main() -> int:
    try:
        raw_input = sys.stdin.read()
        if not raw_input.strip():
            return 1
        payload = json.loads(raw_input)
        result = perform_request(payload)
        sys.stdout.write(json.dumps(result))
        sys.stdout.flush()
        return 0
    except Exception as exc:
        err_resp = {
            "ok": False,
            "status": None,
            "headers": {},
            "body": "",
            "url": "",
            "cookies": [],
            "error": type(exc).__name__,
            "message": "worker error",
        }
        sys.stdout.write(json.dumps(err_resp))
        sys.stdout.flush()
        return 0


if __name__ == "__main__":
    sys.exit(main())
