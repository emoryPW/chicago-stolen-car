"""HTTP client tests using a fake opener. No network request is made."""

import http.client
import socket
import unittest
import urllib.error

from ingestion.http_client import MAX_RETRY_AFTER, AccessDenied, HttpClient, RequestFailed


class FakeResponse:
    def __init__(self, body, status=200):
        self._body = body.encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Replays queued outcomes; an exception instance is raised instead of returned."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def http_error(code, headers=None):
    return urllib.error.HTTPError(
        "https://example.invalid/", code, "simulated", headers if headers is not None else {}, None
    )


def client(outcomes, **kwargs):
    sleeps = []
    instance = HttpClient(
        opener=FakeOpener(outcomes),
        delay=kwargs.pop("delay", 0.0),
        max_attempts=kwargs.pop("max_attempts", 4),
        sleep=lambda seconds: sleeps.append(seconds),
        jitter=lambda: 0.5,
        **kwargs
    )
    return instance, sleeps


class HttpClientTests(unittest.TestCase):
    def test_successful_request_returns_the_body(self):
        instance, _ = client([FakeResponse("<html>ok</html>")])
        response = instance.get("https://example.invalid/results")
        self.assertEqual(response.status, 200)
        self.assertIn("ok", response.body)

    def test_sends_a_descriptive_user_agent(self):
        instance, _ = client([FakeResponse("ok")])
        instance.get("https://example.invalid/")
        header_names = [name.lower() for name in instance.opener.requests[0].headers]
        self.assertIn("user-agent", header_names)

    def test_forbidden_and_unauthorized_halt_immediately(self):
        for code in (401, 403):
            instance, _ = client([http_error(code)])
            with self.assertRaises(AccessDenied):
                instance.get("https://example.invalid/")
            self.assertEqual(instance.requests_made, 1)

    def test_challenge_page_halts_instead_of_being_parsed(self):
        instance, _ = client([FakeResponse("<html><body>Please complete the CAPTCHA</body></html>")])
        with self.assertRaises(AccessDenied):
            instance.get("https://example.invalid/")

    def test_rate_limit_is_retried_with_backoff_and_jitter(self):
        instance, sleeps = client([http_error(429), FakeResponse("ok")], delay=2.0)
        response = instance.get("https://example.invalid/")
        self.assertIn("ok", response.body)
        self.assertEqual(instance.requests_made, 2)
        # First attempt has no throttle wait; the backoff includes the injected jitter.
        self.assertIn(2.5, sleeps)

    def test_server_errors_are_retried_up_to_the_bounded_budget(self):
        instance, _ = client([http_error(500)] * 3, max_attempts=3)
        with self.assertRaises(RequestFailed):
            instance.get("https://example.invalid/")
        self.assertEqual(instance.requests_made, 3)

    def test_client_errors_are_not_retried(self):
        instance, _ = client([http_error(404)])
        with self.assertRaises(RequestFailed):
            instance.get("https://example.invalid/")
        self.assertEqual(instance.requests_made, 1)

    def test_network_errors_are_retried_then_reported(self):
        instance, _ = client([urllib.error.URLError("simulated dns failure")] * 2, max_attempts=2)
        with self.assertRaises(RequestFailed):
            instance.get("https://example.invalid/")
        self.assertEqual(instance.requests_made, 2)

    def test_requests_are_spaced_by_the_configured_delay(self):
        instance, sleeps = client([FakeResponse("ok"), FakeResponse("ok")], delay=2.0)
        instance.get("https://example.invalid/1")
        instance.get("https://example.invalid/2")
        self.assertEqual(sleeps, [2.0])


class TimeoutTests(unittest.TestCase):
    """The live CPD failure: Python 3.9 raises socket.timeout, which is NOT a TimeoutError
    there, so it escaped the retry loop as an unhandled traceback."""

    def test_socket_timeout_is_retried_and_then_succeeds(self):
        instance, _ = client([socket.timeout("timed out"), FakeResponse("ok")])
        response = instance.get("https://example.invalid/")
        self.assertIn("ok", response.body)
        self.assertEqual(instance.requests_made, 2)

    def test_socket_timeout_exhausts_the_bounded_budget_as_a_request_failure(self):
        instance, _ = client([socket.timeout("timed out")] * 3, max_attempts=3)
        with self.assertRaises(RequestFailed):
            instance.get("https://example.invalid/")
        self.assertEqual(instance.requests_made, 3)

    def test_builtin_timeout_error_is_also_retried(self):
        instance, _ = client([TimeoutError("timed out"), FakeResponse("ok")])
        self.assertIn("ok", instance.get("https://example.invalid/").body)

    def test_mid_response_disconnects_are_retried(self):
        for error in (
            http.client.IncompleteRead(b"partial"),
            http.client.RemoteDisconnected("remote end closed connection"),
            ConnectionResetError("connection reset"),
        ):
            instance, _ = client([error, FakeResponse("ok")])
            self.assertIn("ok", instance.get("https://example.invalid/").body)
            self.assertEqual(instance.requests_made, 2)

    def test_failure_message_carries_no_url_or_source_text(self):
        instance, _ = client([socket.timeout("timed out reading https://example.invalid/x")], max_attempts=1)
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/secret-query")
        message = str(caught.exception)
        self.assertNotIn("example.invalid", message)
        self.assertNotIn("secret-query", message)


class FailedStatusTests(unittest.TestCase):
    """What every attempt answered, so a caller can tell one broken page from an outage.

    Find My Car answers HTTP 500 in about a second for the one results page that holds a
    particular record while its neighbours serve normally (probed 2026-09-24). The message
    text could not say that, so ingestion/cpd.py reads the statuses instead.
    """

    def test_every_attempt_of_an_all_500_failure_is_recorded(self):
        instance, _ = client([http_error(500)] * 3, max_attempts=3)
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/")
        self.assertEqual(caught.exception.statuses, (500, 500, 500))
        self.assertTrue(caught.exception.all_server_error_500)

    def test_a_mixed_failure_is_not_read_as_one_unreadable_page(self):
        outcomes = [http_error(500), socket.timeout("timed out"), http_error(502)]
        instance, _ = client(outcomes, max_attempts=3)
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/")
        # A timeout never reached a response, so it has no status of its own.
        self.assertEqual(caught.exception.statuses, (500, None, 502))
        self.assertFalse(caught.exception.all_server_error_500)

    def test_transport_failures_alone_carry_no_statuses_to_judge(self):
        instance, _ = client([urllib.error.URLError("simulated dns failure")] * 2, max_attempts=2)
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/")
        self.assertEqual(caught.exception.statuses, (None, None))
        self.assertFalse(caught.exception.all_server_error_500)

    def test_a_status_that_is_never_retried_still_reports_itself(self):
        instance, _ = client([http_error(404)])
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/")
        self.assertEqual(caught.exception.statuses, (404,))
        self.assertFalse(caught.exception.all_server_error_500)

    def test_the_statuses_add_nothing_to_the_message(self):
        instance, _ = client([http_error(500)] * 2, max_attempts=2)
        with self.assertRaises(RequestFailed) as caught:
            instance.get("https://example.invalid/secret-query")
        self.assertEqual(str(caught.exception), "request failed after 2 attempts (HTTPError)")
        self.assertNotIn("example.invalid", str(caught.exception))


class RetryAfterTests(unittest.TestCase):
    def test_a_valid_retry_after_is_honoured_for_429(self):
        instance, sleeps = client([http_error(429, {"Retry-After": "7"}), FakeResponse("ok")], delay=2.0)
        self.assertIn("ok", instance.get("https://example.invalid/").body)
        self.assertIn(7.0, sleeps)
        self.assertNotIn(2.5, sleeps)  # exponential backoff was not used instead

    def test_a_valid_retry_after_is_honoured_for_503(self):
        instance, sleeps = client([http_error(503, {"Retry-After": "3"}), FakeResponse("ok")], delay=2.0)
        self.assertIn("ok", instance.get("https://example.invalid/").body)
        self.assertIn(3.0, sleeps)

    def test_an_excessive_retry_after_is_capped(self):
        instance, sleeps = client([http_error(429, {"Retry-After": "86400"}), FakeResponse("ok")], delay=2.0)
        instance.get("https://example.invalid/")
        self.assertIn(MAX_RETRY_AFTER, sleeps)

    def test_malformed_retry_after_falls_back_to_backoff(self):
        for value in ("soon", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", "", "3.5"):
            instance, sleeps = client([http_error(429, {"Retry-After": value}), FakeResponse("ok")], delay=2.0)
            self.assertIn("ok", instance.get("https://example.invalid/").body)
            self.assertIn(2.5, sleeps)

    def test_retry_after_on_a_non_retryable_status_is_ignored(self):
        instance, _ = client([http_error(403, {"Retry-After": "5"})])
        with self.assertRaises(AccessDenied):
            instance.get("https://example.invalid/")
        self.assertEqual(instance.requests_made, 1)


if __name__ == "__main__":
    unittest.main()
