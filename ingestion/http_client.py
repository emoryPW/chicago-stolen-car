"""Polite sequential HTTP client.

Ordinary authorized public access only: a descriptive user agent, one request at a time, a
default two-second delay, bounded retries with jitter for 429/5xx, and an immediate halt on
401/403 or any CAPTCHA/interstitial. Nothing here bypasses an access control.
"""

from __future__ import annotations

import http.cookiejar
import random
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, Optional

from . import USER_AGENT

DEFAULT_TIMEOUT = 30.0
DEFAULT_DELAY = 2.0
DEFAULT_MAX_ATTEMPTS = 4

_CAPTCHA_MARKERS = (
    "captcha",
    "are you a human",
    "request unsuccessful. incapsula",
    "access denied",
)


class RequestFailed(RuntimeError):
    """A request kept failing after the bounded retry budget."""

    reason = "request_failed"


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
        """Fetches one URL, retrying transient failures with exponential backoff and jitter."""
        last_error: Optional[BaseException] = None
        for attempt in range(1, self.max_attempts + 1):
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
                if error.code == 429 or 500 <= error.code < 600:
                    last_error = error
                else:
                    raise RequestFailed("request failed with status {}".format(error.code))
            except urllib.error.URLError as error:
                last_error = error
            except TimeoutError as error:  # pragma: no cover - platform dependent
                last_error = error

            if attempt < self.max_attempts:
                backoff = self.delay * (2 ** (attempt - 1)) + self.jitter()
                self.sleep(backoff)

        raise RequestFailed(
            "request failed after {} attempts ({})".format(
                self.max_attempts, type(last_error).__name__ if last_error else "unknown"
            )
        )
