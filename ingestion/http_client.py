"""Polite sequential HTTP client.

Ordinary authorized public access only: a descriptive user agent, one request at a time, a
default two-second delay, bounded retries with jitter for 429/5xx, and an immediate halt on
401/403 or any CAPTCHA/interstitial. Nothing here bypasses an access control.
"""

from __future__ import annotations

import http.client
import http.cookiejar
import random
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import USER_AGENT

# Some legitimate source queries are genuinely slow; a short timeout produced a "failure"
# that was really impatience. Retries stay bounded, so a real outage still ends the run.
DEFAULT_TIMEOUT = 60.0
DEFAULT_DELAY = 2.0
DEFAULT_MAX_ATTEMPTS = 4

# Longest Retry-After the client will honour. A source asking for more than this is treated
# as unavailable for this run rather than holding the process open indefinitely.
MAX_RETRY_AFTER = 120.0

_RETRY_AFTER_SECONDS = re.compile(r"^\d{1,6}$")

# Transient transport failures worth a bounded retry.
# socket.timeout matters on its own: on Python 3.9 it is an OSError, NOT a TimeoutError, so a
# `except TimeoutError` clause lets a read timeout escape as an unhandled traceback.
_TRANSIENT_ERRORS = (
    socket.timeout,
    TimeoutError,
    ConnectionError,
    http.client.IncompleteRead,
    http.client.BadStatusLine,  # includes RemoteDisconnected
    http.client.ResponseNotReady,
)

_CAPTCHA_MARKERS = (
    "captcha",
    "are you a human",
    "request unsuccessful. incapsula",
    "access denied",
)


class RequestFailed(RuntimeError):
    """A request kept failing after the bounded retry budget.

    ``statuses`` is the HTTP status of every attempt, in the order they were made, with None
    where the attempt never reached a response at all - a timeout, a reset connection, a DNS
    failure. Callers need it to tell one broken page apart from a source that is down: on
    2026-09-24 Find My Car answered HTTP 500 in about a second for the one results page that
    held a particular record while its neighbours served their rows normally, and the message
    text alone could not say so. Empty by default, so a RequestFailed raised anywhere else
    carries no claim about what happened.

    Nothing here records the URL or the source's own error text.
    """

    reason = "request_failed"

    def __init__(self, *args, statuses: Sequence[Optional[int]] = ()):
        super().__init__(*args)
        self.statuses: Tuple[Optional[int], ...] = tuple(statuses)

    @property
    def all_server_error_500(self) -> bool:
        """True only when every attempt was made and every one of them answered exactly 500.

        A single non-500 attempt - another 5xx, a 429, a timeout - makes this False: those are
        the shapes of a source having a bad minute, not of one page the source cannot serve.
        """
        return bool(self.statuses) and all(status == 500 for status in self.statuses)


class AccessDenied(RuntimeError):
    """The source refused access (401/403) or presented a challenge. Runs halt immediately."""

    reason = "access_denied"


class Response:
    def __init__(self, status: int, body: str, url: str):
        self.status = status
        self.body = body
        self.url = url


def build_opener(use_cookies: bool = True) -> urllib.request.OpenerDirector:
    """An ordinary anonymous session; the observed source needed no cookies at all."""
    handlers = []
    if use_cookies:
        handlers.append(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    return urllib.request.build_opener(*handlers)


def _looks_like_challenge(body: str) -> bool:
    sample = body[:4000].lower()
    return any(marker in sample for marker in _CAPTCHA_MARKERS)


def retry_after_seconds(error: urllib.error.HTTPError) -> Optional[float]:
    """Bounded Retry-After for 429/503, or None when absent or not a plain second count.

    Only the integer-seconds form is honoured. An HTTP-date, a negative value or anything
    malformed falls back to ordinary exponential backoff instead of being trusted.
    """
    headers = getattr(error, "headers", None)
    if headers is None:
        return None
    try:
        raw = headers.get("Retry-After")
    except AttributeError:
        return None
    if raw is None:
        return None
    text = str(raw).strip()
    if not _RETRY_AFTER_SECONDS.match(text):
        return None
    return min(float(text), MAX_RETRY_AFTER)


class HttpClient:
    def __init__(
        self,
        opener: Optional[urllib.request.OpenerDirector] = None,
        delay: float = DEFAULT_DELAY,
        timeout: float = DEFAULT_TIMEOUT,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
        user_agent: str = USER_AGENT,
        extra_headers: Optional[Dict[str, str]] = None,
    ):
        self.opener = opener if opener is not None else build_opener()
        self.delay = delay
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.sleep = sleep
        self.jitter = jitter
        self.user_agent = user_agent
        self.extra_headers = dict(extra_headers or {})
        self._last_request_at: Optional[float] = None
        self.requests_made = 0

    def _throttle(self) -> None:
        if self.delay > 0 and self._last_request_at is not None:
            self.sleep(self.delay)
        self._last_request_at = time.monotonic()

    def get(self, url: str) -> Response:
        """Fetches one URL, retrying transient failures with exponential backoff and jitter.

        Access refusals and challenge pages halt immediately and are never retried. Nothing
        raised from here carries the request URL or the source's own error text.
        """
        last_error: Optional[BaseException] = None
        # One entry per attempt that failed, so the caller can read what kind of failure it was.
        statuses: List[Optional[int]] = []
        for attempt in range(1, self.max_attempts + 1):
            wait_hint: Optional[float] = None
            self._throttle()
            request = urllib.request.Request(url, method="GET")
            request.add_header("User-Agent", self.user_agent)
            request.add_header("Accept", "text/html,application/json;q=0.9,*/*;q=0.5")
            for name, value in self.extra_headers.items():
                request.add_header(name, value)
            try:
                self.requests_made += 1
                with self.opener.open(request, timeout=self.timeout) as handle:
                    raw = handle.read()
                    status = getattr(handle, "status", 200) or 200
                    body = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                if _looks_like_challenge(body):
                    raise AccessDenied("source returned a challenge page; halting")
                return Response(status, body, url)
            except urllib.error.HTTPError as error:
                if error.code in (401, 403):
                    raise AccessDenied("source refused access with status {}".format(error.code))
                statuses.append(error.code)
                if error.code == 429 or 500 <= error.code < 600:
                    last_error = error
                    if error.code in (429, 503):
                        wait_hint = retry_after_seconds(error)
                else:
                    raise RequestFailed(
                        "request failed with status {}".format(error.code), statuses=statuses
                    )
            except urllib.error.URLError as error:
                statuses.append(None)
                last_error = error
            except _TRANSIENT_ERRORS as error:
                # Read timeouts and mid-response disconnects: retry, never a raw traceback.
                statuses.append(None)
                last_error = error

            if attempt < self.max_attempts:
                backoff = self.delay * (2 ** (attempt - 1)) + self.jitter()
                self.sleep(wait_hint if wait_hint is not None else backoff)

        raise RequestFailed(
            "request failed after {} attempts ({})".format(
                self.max_attempts, type(last_error).__name__ if last_error else "unknown"
            ),
            statuses=statuses,
        )
