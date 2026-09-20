"""HTTP client tests using a fake opener. No network request is made."""

import unittest
import urllib.error

from ingestion.http_client import AccessDenied, HttpClient, RequestFailed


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


def http_error(code):
    return urllib.error.HTTPError("https://example.invalid/", code, "simulated", {}, None)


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


if __name__ == "__main__":
    unittest.main()
