"""Attempts and deadline budgets for refresh and comparison operations.

Hard per-source and shared attempt and deadline bounds:
- crimes: at most 12 attempts / 180s (and at most 5 pages)
- CPD: at most 240 attempts / 3600s
- combined: at most 252 attempts / 3780s
- maximum 2 attempts per logical request (1 wire GET per attempt)
- fail-closed redirects: every 3xx response fails without retry or destination access
- delay >= 2.0s shared across budget ancestry, conservatively anchored after attempt completion
- request timeout clipped to remaining deadline and enforced via owned HTTP worker
- accounts for retries, fresh clients, locate, neighbour, verification, and rebuild waits
"""

from __future__ import annotations

import http.client
import os
import selectors
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .http_client import (
    DEFAULT_TIMEOUT,
    MAX_RETRY_AFTER,
    USER_AGENT,
    AccessDenied,
    HttpClient,
    RequestFailed,
    Response,
    _RETRY_AFTER_SECONDS,
    _TRANSIENT_ERRORS,
    _looks_like_challenge,
    retry_after_seconds,
)
from .http_worker import (
    MAX_RESPONSE_BYTES,
    NoRedirectHandler,
    build_strict_opener,
    read_handle_bounded,
)

# Hard defaults and upper bounds
DEFAULT_CRIME_MAX_ATTEMPTS = 12
DEFAULT_CRIME_MAX_SECONDS = 180.0
DEFAULT_CRIME_MAX_PAGES = 5

DEFAULT_CPD_MAX_ATTEMPTS = 240
DEFAULT_CPD_MAX_SECONDS = 3600.0

MAX_COMBINED_ATTEMPTS = 252
MAX_COMBINED_SECONDS = 3780.0

MAX_ATTEMPTS_PER_LOGICAL_REQUEST = 2
MIN_DELAY = 2.0


class BudgetExceeded(RuntimeError):
    """Raised when an attempt budget, time deadline, or cancellation stops an operation."""

    def __init__(self, message: str = "budget exhausted", reason: str = "budget_reached"):
        super().__init__(message)
        self.reason = reason


class BudgetTracker:
    """Tracks attempts, shared pacing, and wall-clock deadlines across operations, retries, and waits."""

    def __init__(
        self,
        max_attempts: int,
        max_seconds: float,
        delay: float = MIN_DELAY,
        now_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        parent: Optional["BudgetTracker"] = None,
        wall_now_fn: Optional[Callable[[], float]] = None,
    ):
        self.max_attempts = max(1, int(max_attempts))
        self.max_seconds = max(0.05, float(max_seconds))
        self.delay = max(MIN_DELAY, float(delay))
        self.now_fn = now_fn
        self.sleep_fn = sleep_fn
        self.parent = parent
        if wall_now_fn is not None:
            self.wall_now_fn = wall_now_fn
        elif parent is not None and getattr(parent, "wall_now_fn", None) is not None:
            self.wall_now_fn = parent.wall_now_fn
        elif now_fn is time.monotonic:
            self.wall_now_fn = time.time
        else:
            self.wall_now_fn = None

        self.started_at = self.now_fn()
        self.started_wall = self.wall_now_fn() if self.wall_now_fn is not None else None
        self.attempts_used = 0
        self._last_attempt_at: Optional[float] = None

    @property
    def root(self) -> "BudgetTracker":
        node = self
        while node.parent is not None:
            node = node.parent
        return node

    @property
    def effective_delay(self) -> float:
        d = self.delay
        node = self.parent
        while node is not None:
            d = max(d, node.delay)
            node = node.parent
        return max(MIN_DELAY, d)

    @property
    def last_attempt_at(self) -> Optional[float]:
        return self.root._last_attempt_at

    @last_attempt_at.setter
    def last_attempt_at(self, value: Optional[float]) -> None:
        self.root._last_attempt_at = value

    @property
    def remaining_attempts(self) -> int:
        own = max(0, self.max_attempts - self.attempts_used)
        if self.parent is not None:
            return min(own, self.parent.remaining_attempts)
        return own

    @property
    def elapsed_seconds(self) -> float:
        mono_elapsed = max(0.0, self.now_fn() - self.started_at)
        if self.wall_now_fn is not None and self.started_wall is not None:
            wall_elapsed = max(0.0, self.wall_now_fn() - self.started_wall)
            return max(mono_elapsed, wall_elapsed)
        return mono_elapsed

    @property
    def remaining_seconds(self) -> float:
        elapsed = self.elapsed_seconds
        own = max(0.0, self.max_seconds - elapsed)
        if self.parent is not None:
            return min(own, self.parent.remaining_seconds)
        return own

    @property
    def is_exhausted(self) -> bool:
        return self.remaining_attempts <= 0 or self.remaining_seconds <= 0.0

    def record_attempt(self) -> None:
        if self.is_exhausted:
            raise BudgetExceeded("attempt budget exhausted")
        node: Optional[BudgetTracker] = self
        while node is not None:
            node.attempts_used += 1
            node = node.parent

    def clip_timeout(self, requested_timeout: float) -> float:
        rem = self.remaining_seconds
        if rem <= 0.0:
            raise BudgetExceeded("time deadline exhausted")
        return min(float(requested_timeout), rem)

    def budgeted_sleep(
        self,
        duration: float,
        should_stop: Optional[Callable[[], bool]] = None,
        slice_seconds: float = 0.5,
    ) -> bool:
        """Sleeps for duration in small slices, checking budget and cancellation.

        Returns True if the sleep finished cleanly without budget expiration or stop.
        Returns False if cancelled by should_stop() or if time expired.
        """
        remaining_duration = max(0.0, float(duration))
        while remaining_duration > 0.0:
            if should_stop is not None and should_stop():
                return False
            if self.remaining_seconds <= 0.0:
                return False
            chunk = min(remaining_duration, slice_seconds, self.remaining_seconds)
            self.sleep_fn(chunk)
            remaining_duration -= chunk
        if should_stop is not None and should_stop():
            return False
        return self.remaining_seconds > 0.0

    def summary(self) -> Dict[str, Any]:
        return {
            "max_attempts": self.max_attempts,
            "attempts_used": self.attempts_used,
            "remaining_attempts": self.remaining_attempts,
            "max_seconds": self.max_seconds,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "remaining_seconds": round(self.remaining_seconds, 3),
        }


def _extract_retry_after_from_dict(headers: Dict[str, str]) -> Optional[float]:
    for k, v in headers.items():
        if k.lower() == "retry-after" and v is not None:
            text = str(v).strip()
            if _RETRY_AFTER_SECONDS.match(text):
                return min(float(text), MAX_RETRY_AFTER)
    return None


def _terminate_and_reap_worker(proc: subprocess.Popen) -> None:
    """Terminates, kills if needed, and reaps only the owned worker PID."""
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=0.04)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=0.2)
            except Exception:
                pass
    else:
        try:
            proc.wait(timeout=0.04)
        except Exception:
            pass


class BudgetedHttpClient(HttpClient):
    """HttpClient that accounts all attempts, timeouts, and shared delays against a BudgetTracker.

    Custom real ``OpenerDirector`` instances are unsupported to guarantee hard header and body
    deadlines via the owned worker process; only explicit synthetic fixture openers
    (``_is_synthetic_fixture=True``) are accepted for tests.
    """

    def __init__(
        self,
        budget: BudgetTracker,
        base_timeout: float = DEFAULT_TIMEOUT,
        should_stop: Optional[Callable[[], bool]] = None,
        opener: Optional[Any] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        user_agent: Optional[str] = None,
        jitter: Optional[Callable[[], float]] = None,
    ):
        self.budget = budget
        self.base_timeout = max(0.05, float(base_timeout))
        self.should_stop = should_stop or (lambda: False)
        if opener is not None:
            if isinstance(opener, urllib.request.OpenerDirector):
                raise ValueError(
                    "injected real OpenerDirector is unsupported; real networking must use bounded http_worker"
                )
            if not getattr(opener, "_is_synthetic_fixture", False) and not getattr(
                opener, "is_synthetic", False
            ):
                raise ValueError(
                    "injected opener must be an explicit synthetic fixture (_is_synthetic_fixture=True)"
                )
        self._explicit_opener = opener
        self.cookies: List[Dict[str, Any]] = []

        allowed_attempts = min(MAX_ATTEMPTS_PER_LOGICAL_REQUEST, max(1, self.budget.remaining_attempts))
        delay = self.budget.effective_delay

        init_kwargs: Dict[str, Any] = {
            "opener": opener if opener is not None else build_strict_opener(),
            "delay": delay,
            "timeout": self.budget.clip_timeout(self.base_timeout) if not self.budget.is_exhausted else 0.05,
            "max_attempts": max(1, allowed_attempts),
            "sleep": self._budget_sleep,
            "extra_headers": extra_headers,
            "user_agent": user_agent or USER_AGENT,
        }
        if jitter is not None:
            init_kwargs["jitter"] = jitter
        super().__init__(**init_kwargs)

    def _budget_sleep(self, seconds: float) -> None:
        ok = self.budget.budgeted_sleep(seconds, should_stop=self.should_stop)
        if not ok or self.budget.is_exhausted:
            if self.should_stop():
                raise BudgetExceeded("stop requested during wait", reason="interrupted")
            raise BudgetExceeded("deadline exhausted during polite delay or backoff", reason="budget_reached")

    def _throttle(self) -> None:
        self.delay = self.budget.effective_delay
        last_at = self.budget.last_attempt_at
        if self.delay > 0 and last_at is not None:
            elapsed = self.budget.now_fn() - last_at
            needed = self.delay - elapsed
            if needed > 0:
                self.sleep(needed)
        if self.should_stop():
            raise BudgetExceeded("stop requested after pacing delay", reason="interrupted")
        if self.budget.is_exhausted:
            raise BudgetExceeded("budget exhausted after pacing delay", reason="budget_reached")
        self.budget.last_attempt_at = self.budget.now_fn()
        self._last_request_at = self.budget.last_attempt_at

    def _run_worker_attempt(self, url: str, attempt_timeout: float) -> Dict[str, Any]:
        """Executes one HTTP attempt in an isolated worker process with hard wall deadline."""
        import json

        payload_bytes = (
            json.dumps(
                {
                    "url": url,
                    "user_agent": self.user_agent,
                    "extra_headers": self.extra_headers,
                    "timeout": attempt_timeout,
                    "cookies": self.cookies,
                }
            )
            + "\n"
        ).encode("utf-8")

        started_mono = time.monotonic()
        hard_deadline = started_mono + attempt_timeout
        uses_real_mono = self.budget.now_fn is time.monotonic

        proc = subprocess.Popen(
            [sys.executable, "-B", "-s", "-m", "ingestion.http_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
        )
        sel = selectors.DefaultSelector()
        chunks: List[bytes] = []
        try:
            assert proc.stdin is not None
            assert proc.stdout is not None
            proc.stdin.write(payload_bytes)
            proc.stdin.flush()
            proc.stdin.close()
            proc.stdin = None

            sel.register(proc.stdout, selectors.EVENT_READ)
            while True:
                if self.should_stop():
                    _terminate_and_reap_worker(proc)
                    raise BudgetExceeded("stop requested during HTTP attempt", reason="interrupted")

                now_mono = time.monotonic()
                rem_wall = hard_deadline - now_mono
                if not uses_real_mono:
                    rem_budget = self.budget.remaining_seconds - (now_mono - started_mono)
                else:
                    rem_budget = self.budget.remaining_seconds

                if rem_wall <= 0.0 or rem_budget <= 0.0:
                    _terminate_and_reap_worker(proc)
                    if not uses_real_mono:
                        self.budget.sleep_fn(max(0.0, now_mono - started_mono))
                    if self.budget.remaining_seconds <= 0.0:
                        raise BudgetExceeded("deadline exhausted during HTTP attempt", reason="budget_reached")
                    raise TimeoutError("HTTP attempt exceeded per-request timeout")

                wait_slice = min(0.02, rem_wall, rem_budget)
                events = sel.select(timeout=max(0.001, wait_slice))
                if events:
                    data = os.read(proc.stdout.fileno(), 65536)
                    if data:
                        chunks.append(data)
                    else:
                        break
                elif proc.poll() is not None:
                    while True:
                        data = os.read(proc.stdout.fileno(), 65536)
                        if not data:
                            break
                        chunks.append(data)
                    break

            elapsed_mono = max(0.0, time.monotonic() - started_mono)
            if not uses_real_mono:
                self.budget.sleep_fn(elapsed_mono)
        finally:
            try:
                sel.close()
            except Exception:
                pass
            _terminate_and_reap_worker(proc)

        raw_out = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw_out:
            if self.budget.remaining_seconds <= 0.0:
                raise BudgetExceeded("deadline exhausted during HTTP attempt", reason="budget_reached")
            raise TimeoutError("HTTP worker produced no response before exit")
        try:
            result = json.loads(raw_out)
        except Exception as err:
            raise TimeoutError("HTTP worker output was truncated") from err

        if isinstance(result.get("cookies"), list):
            self.cookies = result["cookies"]
        return result

    def get(self, url: str) -> Response:
        if self.should_stop():
            raise BudgetExceeded("stop requested before request", reason="interrupted")
        if self.budget.is_exhausted:
            raise BudgetExceeded("budget exhausted before request", reason="budget_reached")

        max_attempts_this_call = min(
            MAX_ATTEMPTS_PER_LOGICAL_REQUEST,
            max(1, self.budget.remaining_attempts),
        )
        self.max_attempts = max_attempts_this_call

        last_error: Optional[BaseException] = None
        statuses: List[Optional[int]] = []

        for attempt in range(1, max_attempts_this_call + 1):
            if self.should_stop():
                raise BudgetExceeded("stop requested before attempt", reason="interrupted")
            if self.budget.is_exhausted:
                raise BudgetExceeded("budget exhausted before attempt", reason="budget_reached")

            self._throttle()
            self.timeout = self.budget.clip_timeout(self.base_timeout)
            self.budget.record_attempt()
            self.requests_made += 1
            wait_hint: Optional[float] = None

            try:
                if self._explicit_opener is None:
                    try:
                        w_res = self._run_worker_attempt(url, self.timeout)
                    except BudgetExceeded:
                        raise
                    except _TRANSIENT_ERRORS as error:
                        statuses.append(None)
                        last_error = error
                    else:
                        if w_res.get("ok"):
                            body = str(w_res.get("body") or "")
                            status = int(w_res.get("status") or 200)
                            if _looks_like_challenge(body):
                                raise AccessDenied("source returned a challenge page; halting")
                            return Response(status, body, str(w_res.get("url") or url))

                        err_kind = w_res.get("error")
                        err_status = w_res.get("status")
                        resp_headers = w_res.get("headers") or {}
                        if err_kind == "AccessDenied" or err_status in (401, 403):
                            raise AccessDenied(
                                w_res.get("message") or "source refused access"
                            )
                        if err_kind == "HTTPError" and isinstance(err_status, int):
                            statuses.append(err_status)
                            if err_status == 429 or 500 <= err_status < 600:
                                last_error = RuntimeError("HTTP {}".format(err_status))
                                if err_status in (429, 503):
                                    wait_hint = _extract_retry_after_from_dict(resp_headers)
                            else:
                                raise RequestFailed(
                                    "request failed with status {}".format(err_status),
                                    statuses=statuses,
                                )
                        elif err_kind == "ValueError":
                            statuses.append(None)
                            raise RequestFailed(
                                "response body exceeded maximum allowed size",
                                statuses=statuses,
                            )
                        elif err_kind == "IncompleteRead":
                            statuses.append(None)
                            last_error = http.client.IncompleteRead(b"")
                        else:
                            statuses.append(None)
                            last_error = TimeoutError(w_res.get("message") or "network error")
                else:
                    request = urllib.request.Request(url, method="GET")
                    request.add_header("User-Agent", self.user_agent)
                    request.add_header("Accept", "text/html,application/json;q=0.9,*/*;q=0.5")
                    for name, value in self.extra_headers.items():
                        request.add_header(name, value)

                    try:
                        deadline_mono = time.monotonic() + self.timeout
                        with self.opener.open(request, timeout=self.timeout) as handle:
                            status = int(getattr(handle, "status", 200) or 200)
                            if 300 <= status < 400:
                                raise urllib.error.HTTPError(
                                    url,
                                    status,
                                    "Redirects are disabled",
                                    getattr(handle, "headers", None),
                                    None,
                                )
                            raw = read_handle_bounded(handle, deadline_mono)
                            body = (
                                raw.decode("utf-8", errors="replace")
                                if isinstance(raw, bytes)
                                else str(raw)
                            )
                        if _looks_like_challenge(body):
                            raise AccessDenied("source returned a challenge page; halting")
                        return Response(status, body, url)
                    except urllib.error.HTTPError as error:
                        if error.code in (401, 403):
                            raise AccessDenied(
                                "source refused access with status {}".format(error.code)
                            )
                        statuses.append(error.code)
                        if error.code == 429 or 500 <= error.code < 600:
                            last_error = error
                            if error.code in (429, 503):
                                wait_hint = retry_after_seconds(error)
                        else:
                            raise RequestFailed(
                                "request failed with status {}".format(error.code),
                                statuses=statuses,
                            )
                    except ValueError as error:
                        statuses.append(None)
                        raise RequestFailed(
                            "response body exceeded maximum allowed size",
                            statuses=statuses,
                        ) from error
                    except urllib.error.URLError as error:
                        statuses.append(None)
                        last_error = error
                    except _TRANSIENT_ERRORS as error:
                        statuses.append(None)
                        last_error = error
            finally:
                self.budget.last_attempt_at = self.budget.now_fn()
                self._last_request_at = self.budget.last_attempt_at

            if attempt < max_attempts_this_call:
                if self.should_stop():
                    raise BudgetExceeded("stop requested before retry", reason="interrupted")
                if self.budget.is_exhausted:
                    raise BudgetExceeded("budget exhausted before retry", reason="budget_reached")
                backoff = self.delay * (2 ** (attempt - 1)) + self.jitter()
                wait_time = wait_hint if wait_hint is not None else backoff
                self.sleep(wait_time)

        if self.should_stop():
            raise BudgetExceeded("stop requested after attempt", reason="interrupted")
        if self.budget.is_exhausted:
            raise BudgetExceeded(
                "budget exhausted after {} attempts ({})".format(
                    len(statuses), type(last_error).__name__ if last_error else "unknown"
                ),
                reason="budget_reached",
            )

        raise RequestFailed(
            "request failed after {} attempts ({})".format(
                len(statuses), type(last_error).__name__ if last_error else "unknown"
            ),
            statuses=statuses,
        )


def validate_budget_overrides(
    max_requests: Optional[int],
    max_seconds: Optional[float],
) -> Tuple[int, float]:
    """Validates and enforces combined ceiling limits (<= 252 attempts, <= 3780s)."""
    requests = (
        MAX_COMBINED_ATTEMPTS
        if max_requests is None
        else min(int(max_requests), MAX_COMBINED_ATTEMPTS)
    )
    seconds = (
        MAX_COMBINED_SECONDS
        if max_seconds is None
        else min(float(max_seconds), MAX_COMBINED_SECONDS)
    )
    if requests <= 0:
        raise ValueError("max_requests must be positive")
    if seconds <= 0.0:
        raise ValueError("max_seconds must be positive")
    return requests, seconds
