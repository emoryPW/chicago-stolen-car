"""Unit and loopback integration tests for BudgetTracker, BudgetedHttpClient, and http_worker."""

from __future__ import annotations

import http.server
import json
import os
import socket
import sys
import threading
import time
from typing import List
import unittest
import urllib.error
import urllib.request

from ingestion import budget
from ingestion.budget import (
    DEFAULT_CPD_MAX_ATTEMPTS,
    DEFAULT_CRIME_MAX_ATTEMPTS,
    MAX_ATTEMPTS_PER_LOGICAL_REQUEST,
    MAX_COMBINED_ATTEMPTS,
    MAX_COMBINED_SECONDS,
    MIN_DELAY,
    BudgetExceeded,
    BudgetTracker,
    BudgetedHttpClient,
    validate_budget_overrides,
)
from ingestion.http_client import AccessDenied, RequestFailed, Response
from ingestion.http_worker import MAX_FRAMING_LINE_BYTES, MAX_TRAILER_BYTES, NoRedirectHandler


class LoopbackServer(http.server.HTTPServer):
    allow_reuse_address = True

    def __init__(self, handler_cls):
        super().__init__(("127.0.0.1", 0), handler_cls)
        self.port = self.server_address[1]


class SlowAndFaultyHandler(http.server.BaseHTTPRequestHandler):
    secret_destination_hits = 0
    redirect_wire_gets = 0
    wire_pacing_timestamps: List[float] = []

    def log_message(self, format, *args):  # Suppress console logging in tests
        pass

    def do_GET(self):
        if self.path == "/slow-body":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                # Drip 4 bytes every 40ms indefinitely
                for _ in range(50):
                    chunk = b"4\r\ntest\r\n"
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    time.sleep(0.04)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        if self.path == "/slow-headers":
            time.sleep(0.4)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if self.path == "/chunked-empty-array":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n0\r\n\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-trailer-eof":
            # 2\r\n[]\r\n0\r\n followed by immediate EOF without terminal CRLF
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n0\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-unterminated-trailer":
            # Has a trailer header line but connection closes before the blank CRLF
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n0\r\nX-Trailer: val\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-truncated-trailer-line":
            # Trailer line cut off mid-line without CRLF
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n0\r\nX-Trailer: val")
            self.wfile.flush()
            return

        if self.path == "/chunked-invalid-separator":
            # Inter-chunk separator is "XX" instead of CRLF
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]XX0\r\n\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-bare-lf-separator":
            # Bare LF after chunk data
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\n0\r\n\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-bare-lf-size":
            # Bare LF on chunk size line
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\n[]\r\n0\r\n\r\n")
            self.wfile.flush()
            return

        if self.path == "/chunked-valid-extensions-trailers-keepalive":
            # Valid extensions and trailers; server signals keep-alive and holds connection open briefly
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            body = (
                b'2;ext1=val1;ext2="quoted;val"\r\n[]\r\n'
                b"0;final=1\r\n"
                b"X-Checksum: sha256-abc\r\n"
                b"X-Count: 0\r\n\r\n"
            )
            self.wfile.write(body)
            self.wfile.flush()
            # Pause to ensure client terminates on trailer CRLF without waiting for connection close
            time.sleep(0.15)
            return

        if self.path == "/chunked-oversized-line":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            big_line = b"2;" + (b"x" * (MAX_FRAMING_LINE_BYTES + 100)) + b"\r\n[]\r\n0\r\n\r\n"
            self.wfile.write(big_line)
            self.wfile.flush()
            return

        if self.path == "/chunked-oversized-trailers":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n0\r\n")
            line_chunk = b"X-Pad: " + (b"y" * 1000) + b"\r\n"
            for _ in range(70):
                self.wfile.write(line_chunk)
            self.wfile.write(b"\r\n")
            self.wfile.flush()
            return

        if self.path == "/short-content-length":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"[]")
            self.wfile.flush()
            # Close connection immediately with 98 bytes missing
            return

        if self.path == "/incomplete-chunk":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"2\r\n[]\r\n")
            self.wfile.flush()
            # Truncated without terminal chunk
            return

        if self.path == "/oversized-declared":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(20 * 1024 * 1024))
            self.end_headers()
            self.wfile.write(b"[]")
            self.wfile.flush()
            return

        if self.path == "/redirect-cookie":
            SlowAndFaultyHandler.redirect_wire_gets += 1
            self.send_response(302)
            self.send_header("Set-Cookie", "session=token123; Path=/")
            self.send_header("Location", "/secret-destination")
            self.end_headers()
            return

        if self.path == "/secret-destination":
            SlowAndFaultyHandler.secret_destination_hits += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "6")
            self.end_headers()
            self.wfile.write(b"SECRET")
            return

        if self.path == "/set-cookie":
            self.send_response(200)
            self.send_header("Set-Cookie", "session=token123; Path=/")
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if self.path == "/cookie-check":
            cookie_header = self.headers.get("Cookie", "")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            body = json.dumps({"cookie": cookie_header}).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/pacing":
            SlowAndFaultyHandler.wire_pacing_timestamps.append(time.monotonic())
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if self.path == "/denied":
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "6")
            self.end_headers()
            self.wfile.write(b"denied")
            return

        if self.path == "/challenge":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            body = b"<html><body>Captcha required</body></html>"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/500":
            self.send_response(500)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"error")
            return

        if self.path == "/ok":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")
            return


class FakeClock:
    def __init__(self, initial: float = 1000.0):
        self.current = float(initial)

    def now(self) -> float:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.current += max(0.0, float(seconds))


class BudgetAndWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LoopbackServer(SlowAndFaultyHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_slow_body_dripping_bytes_is_cut_off_at_absolute_deadline(self):
        b = BudgetTracker(max_attempts=1, max_seconds=0.1)
        client = BudgetedHttpClient(b, base_timeout=0.1)

        t0 = time.monotonic()
        with self.assertRaises((RequestFailed, BudgetExceeded)):
            client.get(f"{self.base_url}/slow-body")
        elapsed = time.monotonic() - t0
        # Must be interrupted near deadline (~0.1s), never allowed to run to completion (2.0s)
        self.assertLess(elapsed, 0.4)

    def test_slow_headers_cut_off_at_deadline(self):
        b = BudgetTracker(max_attempts=1, max_seconds=0.1)
        client = BudgetedHttpClient(b, base_timeout=0.1)

        t0 = time.monotonic()
        with self.assertRaises((RequestFailed, BudgetExceeded)):
            client.get(f"{self.base_url}/slow-headers")
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.35)

    def test_cancellation_during_request_terminates_promptly(self):
        stop_requested = [False]

        def should_stop():
            return stop_requested[0]

        b = BudgetTracker(max_attempts=1, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0, should_stop=should_stop)

        # Trigger stop after 0.05s
        timer = threading.Timer(0.05, lambda: stop_requested.__setitem__(0, True))
        timer.start()

        t0 = time.monotonic()
        with self.assertRaises(BudgetExceeded) as ctx:
            client.get(f"{self.base_url}/slow-headers")
        elapsed = time.monotonic() - t0
        timer.cancel()
        self.assertEqual(ctx.exception.reason, "interrupted")
        self.assertLess(elapsed, 0.3)

    def test_shared_client_and_source_pacing_enforces_delay(self):
        clock = FakeClock(100.0)
        parent_budget = BudgetTracker(
            max_attempts=10, max_seconds=60.0, delay=2.0, now_fn=clock.now, sleep_fn=clock.sleep
        )

        c1 = BudgetedHttpClient(parent_budget, base_timeout=5.0, jitter=lambda: 0.0)
        # Client 1 makes an attempt starting at t=100.0; pacing is anchored after attempt completion
        c1.get(f"{self.base_url}/ok")
        first_done_at = parent_budget.last_attempt_at
        self.assertIsNotNone(first_done_at)
        self.assertGreaterEqual(first_done_at, 100.0)

        # Client 2 (e.g. SODA -> CPD transition or fresh client)
        c2 = BudgetedHttpClient(parent_budget, base_timeout=5.0, jitter=lambda: 0.0)
        # Making request at t=100.5 must wait until at least first_done_at + 2.0
        clock.current = 100.5
        c2.get(f"{self.base_url}/ok")
        self.assertGreaterEqual(parent_budget.last_attempt_at, first_done_at + 2.0)
        self.assertGreaterEqual(clock.now(), first_done_at + 2.0)

    def test_cookie_round_trip_across_explicit_requests(self):
        b = BudgetTracker(max_attempts=4, max_seconds=20.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        resp1 = client.get(f"{self.base_url}/set-cookie")
        self.assertEqual(resp1.status, 200)
        resp2 = client.get(f"{self.base_url}/cookie-check")
        self.assertEqual(resp2.status, 200)
        data = json.loads(resp2.body)
        self.assertIn("session=token123", data["cookie"])

    def test_redirect_fails_closed_and_suppresses_destination(self):
        SlowAndFaultyHandler.secret_destination_hits = 0
        SlowAndFaultyHandler.redirect_wire_gets = 0
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        with self.assertRaises(RequestFailed) as ctx:
            client.get(f"{self.base_url}/redirect-cookie")
        # Every 3xx fails without retry or destination access
        self.assertEqual(ctx.exception.statuses, (302,))
        self.assertEqual(b.attempts_used, 1)
        self.assertEqual(SlowAndFaultyHandler.redirect_wire_gets, 1)
        self.assertEqual(SlowAndFaultyHandler.secret_destination_hits, 0)
        self.assertNotIn("secret-destination", str(ctx.exception))
        self.assertNotIn("token123", str(ctx.exception))

    def test_rejects_redirect_capable_injected_real_opener(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        real_opener = urllib.request.build_opener()
        with self.assertRaises(ValueError):
            BudgetedHttpClient(b, opener=real_opener)

    def test_opener_policy_rejects_all_real_openers_and_unmarked_objects(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)

        # 1. Standard build_opener
        with self.assertRaises(ValueError) as ctx:
            BudgetedHttpClient(b, opener=urllib.request.build_opener())
        self.assertIn("injected real OpenerDirector is unsupported", str(ctx.exception))

        # 2. build_opener(NoRedirectHandler()) - also a real OpenerDirector
        with self.assertRaises(ValueError) as ctx:
            BudgetedHttpClient(b, opener=urllib.request.build_opener(NoRedirectHandler()))
        self.assertIn("injected real OpenerDirector is unsupported", str(ctx.exception))

        # 3. Custom redirect handler with _allows_redirects=True - must NEVER be accepted
        class CustomRedirectHandler(urllib.request.HTTPRedirectHandler):
            _allows_redirects = True

        with self.assertRaises(ValueError) as ctx:
            BudgetedHttpClient(b, opener=urllib.request.build_opener(CustomRedirectHandler()))
        self.assertIn("injected real OpenerDirector is unsupported", str(ctx.exception))

        # 4. Unmarked object
        class UnmarkedOpener:
            def open(self, req, timeout=None):
                pass

        with self.assertRaises(ValueError) as ctx:
            BudgetedHttpClient(b, opener=UnmarkedOpener())
        self.assertIn("_is_synthetic_fixture=True", str(ctx.exception))

        # 5. Explicitly marked synthetic fixture is allowed
        class MarkedSyntheticOpener:
            _is_synthetic_fixture = True

            def open(self, req, timeout=None):
                pass

        client = BudgetedHttpClient(b, opener=MarkedSyntheticOpener())
        self.assertIsNotNone(client)

    def test_real_loopback_chunked_empty_array(self):
        b = BudgetTracker(max_attempts=2, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        resp = client.get(f"{self.base_url}/chunked-empty-array")
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.body, "[]")
        self.assertEqual(json.loads(resp.body), [])

    def test_truncated_chunk_trailer_eof_and_unterminated_trailer_rejected(self):
        # 1. 2\r\n[]\r\n0\r\n EOF (missing terminal CRLF)
        b1 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client1 = BudgetedHttpClient(b1, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx1:
            client1.get(f"{self.base_url}/chunked-trailer-eof")
        self.assertIn("IncompleteRead", str(ctx1.exception))
        self.assertEqual(b1.attempts_used, 2)

        # 2. Unterminated trailer (has trailer line but closes before blank CRLF)
        b2 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client2 = BudgetedHttpClient(b2, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx2:
            client2.get(f"{self.base_url}/chunked-unterminated-trailer")
        self.assertIn("IncompleteRead", str(ctx2.exception))
        self.assertEqual(b2.attempts_used, 2)

        # 3. Truncated trailer line (mid-line EOF)
        b3 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client3 = BudgetedHttpClient(b3, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx3:
            client3.get(f"{self.base_url}/chunked-truncated-trailer-line")
        self.assertIn("IncompleteRead", str(ctx3.exception))
        self.assertEqual(b3.attempts_used, 2)

    def test_invalid_inter_chunk_separator_and_bare_lf_rejected(self):
        # 1. Non-CRLF separator "XX"
        b1 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client1 = BudgetedHttpClient(b1, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx1:
            client1.get(f"{self.base_url}/chunked-invalid-separator")
        self.assertIn("IncompleteRead", str(ctx1.exception))

        # 2. Bare LF separator
        b2 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client2 = BudgetedHttpClient(b2, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx2:
            client2.get(f"{self.base_url}/chunked-bare-lf-separator")
        self.assertIn("IncompleteRead", str(ctx2.exception))

        # 3. Bare LF on chunk size
        b3 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client3 = BudgetedHttpClient(b3, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx3:
            client3.get(f"{self.base_url}/chunked-bare-lf-size")
        self.assertIn("IncompleteRead", str(ctx3.exception))

    def test_valid_chunk_extensions_and_trailers_with_keepalive_succeeds(self):
        b = BudgetTracker(max_attempts=2, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        t0 = time.monotonic()
        resp = client.get(f"{self.base_url}/chunked-valid-extensions-trailers-keepalive")
        elapsed = time.monotonic() - t0

        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.body, "[]")
        self.assertEqual(b.attempts_used, 1)
        # Completes promptly without hanging on keep-alive socket
        self.assertLess(elapsed, 2.0)

    def test_framing_line_and_aggregate_trailer_bounds_enforced(self):
        # Oversized chunk framing line
        b1 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client1 = BudgetedHttpClient(b1, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx1:
            client1.get(f"{self.base_url}/chunked-oversized-line")
        self.assertIn("IncompleteRead", str(ctx1.exception))

        # Oversized trailer section
        b2 = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client2 = BudgetedHttpClient(b2, base_timeout=5.0, jitter=lambda: 0.0)
        with self.assertRaises(RequestFailed) as ctx2:
            client2.get(f"{self.base_url}/chunked-oversized-trailers")
        self.assertIn("IncompleteRead", str(ctx2.exception))

    def test_short_declared_content_length_rejected(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0, jitter=lambda: 0.0)

        with self.assertRaises(RequestFailed) as ctx:
            client.get(f"{self.base_url}/short-content-length")
        self.assertEqual(b.attempts_used, 2)
        self.assertIn("IncompleteRead", str(ctx.exception))

    def test_incomplete_chunk_rejected(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0, jitter=lambda: 0.0)

        with self.assertRaises(RequestFailed) as ctx:
            client.get(f"{self.base_url}/incomplete-chunk")
        self.assertEqual(b.attempts_used, 2)
        self.assertIn("IncompleteRead", str(ctx.exception))

    def test_oversized_body_cap_rejected(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        with self.assertRaises(RequestFailed):
            client.get(f"{self.base_url}/oversized-declared")
        self.assertEqual(b.attempts_used, 1)

    def test_real_wire_pacing_at_least_two_seconds_between_requests(self):
        SlowAndFaultyHandler.wire_pacing_timestamps.clear()
        b = BudgetTracker(max_attempts=4, max_seconds=20.0, delay=2.0)
        client = BudgetedHttpClient(b, base_timeout=5.0, jitter=lambda: 0.0)

        client.get(f"{self.base_url}/pacing")
        client.get(f"{self.base_url}/pacing")
        self.assertEqual(len(SlowAndFaultyHandler.wire_pacing_timestamps), 2)
        wire_delta = (
            SlowAndFaultyHandler.wire_pacing_timestamps[1]
            - SlowAndFaultyHandler.wire_pacing_timestamps[0]
        )
        self.assertGreaterEqual(wire_delta, 2.0)

    def test_access_denied_halts_without_retry(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        with self.assertRaises(AccessDenied):
            client.get(f"{self.base_url}/denied")
        # Refused access must use exactly 1 attempt
        self.assertEqual(b.attempts_used, 1)

    def test_challenge_markers_halt_without_retry(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0)

        with self.assertRaises(AccessDenied):
            client.get(f"{self.base_url}/challenge")
        self.assertEqual(b.attempts_used, 1)

    def test_500_evidence_is_ordered_and_bounded_to_2_attempts(self):
        b = BudgetTracker(max_attempts=5, max_seconds=10.0)
        client = BudgetedHttpClient(b, base_timeout=5.0, jitter=lambda: 0.0)

        with self.assertRaises(RequestFailed) as ctx:
            client.get(f"{self.base_url}/500")
        self.assertEqual(ctx.exception.statuses, (500, 500))
        self.assertTrue(ctx.exception.all_server_error_500)
        # Max 2 attempts per logical request
        self.assertEqual(b.attempts_used, 2)


if __name__ == "__main__":
    unittest.main()
