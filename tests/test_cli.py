"""CLI argument validation and date-default tests. Nothing here opens a database or a socket."""

import argparse
import contextlib
import io
import signal
import unittest
from datetime import date, datetime, timezone
from unittest import mock

from ingestion import cli
from ingestion.crimes import MAX_YEAR, MIN_YEAR, chicago_today, default_since, default_until


def http_args(**overrides):
    values = {"delay": 2.0, "timeout": 60.0, "retries": 4}
    values.update(overrides)
    return argparse.Namespace(**values)


def budget_args(**overrides):
    values = {"all_pages": False, "max_pages": 10}
    values.update(overrides)
    return argparse.Namespace(**values)


class DateArgumentTests(unittest.TestCase):
    def test_valid_dates_pass_through(self):
        self.assertEqual(cli._parse_date_arg("2026-09-20", "since"), "2026-09-20")
        self.assertEqual(cli._parse_date_arg("2024-02-29", "since"), "2024-02-29")

    def test_malformed_dates_are_rejected(self):
        for value in ("2026-9-20", "20260920", "2026-09-20T00:00:00", "not-a-date", ""):
            with self.assertRaises(SystemExit):
                cli._parse_date_arg(value, "since")

    def test_impossible_calendar_dates_are_rejected(self):
        for value in ("2025-02-29", "2026-13-01", "2026-00-10", "2026-04-31"):
            with self.assertRaises(SystemExit):
                cli._parse_date_arg(value, "until")

    def test_year_zero_and_overflow_years_are_rejected(self):
        for value in ("0000-01-01", "0001-01-01", "1899-12-31", "3000-01-01", "9999-12-31"):
            with self.assertRaises(SystemExit):
                cli._parse_date_arg(value, "since")
        self.assertEqual(
            cli._parse_date_arg("{}-01-01".format(MIN_YEAR), "since"), "1900-01-01"
        )
        self.assertEqual(
            cli._parse_date_arg("{}-12-31".format(MAX_YEAR), "until"), "2999-12-31"
        )


class DateDefaultTests(unittest.TestCase):
    def test_default_until_is_the_current_chicago_date(self):
        self.assertEqual(default_until(date(2026, 9, 20)), "2026-09-20")
        self.assertEqual(default_until(), chicago_today().isoformat())

    def test_chicago_date_can_differ_from_the_utc_date(self):
        # Shortly after midnight UTC it is still the previous day in Chicago.
        just_after_utc_midnight = datetime(2026, 9, 20, 1, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(chicago_today(just_after_utc_midnight), date(2026, 9, 19))

    def test_default_since_is_five_years_before_the_chicago_date(self):
        self.assertEqual(default_since(date(2026, 9, 20)), "2021-09-20")
        self.assertEqual(default_since(date(2024, 2, 29)), "2019-02-28")


class BoundedNumberTests(unittest.TestCase):
    def test_delay_must_be_finite_and_nonnegative(self):
        cli._validate_http(http_args(delay=0.0))
        cli._validate_http(http_args(delay=2.5))
        for value in (-0.5, float("inf"), float("nan"), cli.MAX_DELAY + 1):
            with self.assertRaises(SystemExit):
                cli._validate_http(http_args(delay=value))

    def test_timeout_must_be_positive_and_bounded(self):
        cli._validate_http(http_args(timeout=90.0))
        for value in (0.0, -1.0, float("inf"), float("nan"), cli.MAX_TIMEOUT + 1):
            with self.assertRaises(SystemExit):
                cli._validate_http(http_args(timeout=value))

    def test_retries_must_be_a_small_positive_count(self):
        cli._validate_http(http_args(retries=1))
        for value in (0, -3, cli.MAX_RETRIES + 1):
            with self.assertRaises(SystemExit):
                cli._validate_http(http_args(retries=value))

    def test_page_budget_must_be_positive_unless_all_pages(self):
        self.assertEqual(cli._page_budget(budget_args(max_pages=5)), 5)
        self.assertIsNone(cli._page_budget(budget_args(all_pages=True, max_pages=0)))
        for value in (0, -1, cli.MAX_PAGE_BUDGET + 1):
            with self.assertRaises(SystemExit):
                cli._page_budget(budget_args(max_pages=value))

    def test_page_size_is_capped_at_a_reasonable_maximum(self):
        cli._bounded_int(cli.MAX_PAGE_SIZE, "page-size", 1, cli.MAX_PAGE_SIZE)
        for value in (0, -10, cli.MAX_PAGE_SIZE + 1, 10**9):
            with self.assertRaises(SystemExit):
                cli._bounded_int(value, "page-size", 1, cli.MAX_PAGE_SIZE)


def subcommand_help(name):
    """Help text with wrapping collapsed, so assertions do not depend on terminal width."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        with contextlib.suppress(SystemExit):
            cli.build_parser().parse_args([name, "--help"])
    return " ".join(buffer.getvalue().split())


class ParserTests(unittest.TestCase):
    def test_crimes_help_describes_the_real_until_default(self):
        text = subcommand_help("crimes")
        self.assertIn("Chicago date", text)
        self.assertIn("--refresh", text)
        self.assertNotIn("no upper bound", text)

    def test_help_states_the_validated_ranges(self):
        text = subcommand_help("crimes")
        self.assertIn(str(cli.MAX_PAGE_SIZE), text)
        self.assertIn(str(cli.MAX_RETRIES), text)

    def test_repair_future_dates_is_an_explicit_command_with_no_extra_options(self):
        args = cli.build_parser().parse_args(["repair-future-dates"])
        self.assertIs(args.func, cli.cmd_repair_future_dates)
        self.assertEqual(
            sorted(vars(args)), ["command", "db", "func"]
        )
        text = subcommand_help("repair-future-dates")
        self.assertIn("Chicago date", text)
        self.assertIn("description", text)

    def test_traverse_defaults_to_the_historical_ascending_traversal(self):
        args = cli.build_parser().parse_args(["traverse"])
        self.assertIs(args.func, cli.cmd_traverse)
        self.assertEqual(args.sortdir, "ASC")
        self.assertIsNone(args.type)
        self.assertEqual(args.chunk_pages, 500)
        self.assertEqual(args.max_chunks, 0)  # 0 means no chunk limit
        self.assertFalse(args.continue_undated)
        self.assertFalse(args.refresh)
        text = subcommand_help("traverse")
        self.assertIn("CRAWL_CHUNK_PAGES", text)
        self.assertIn("--continue-undated", text)

    def test_a_targeted_pass_can_be_told_to_start_at_page_one(self):
        # Without it a `--type TOW` pass resumes an old one-page sample at page 2 and never
        # requests the newest rows, while the site goes on to advertise that type as
        # collected across every date.
        args = cli.build_parser().parse_args(["traverse", "--type", "TOW", "--refresh"])
        self.assertTrue(args.refresh)
        self.assertIn("first chunk only", subcommand_help("traverse"))

    def test_crimes_defaults_are_bounded(self):
        args = cli.build_parser().parse_args(["crimes"])
        self.assertIsNone(args.since)
        self.assertIsNone(args.until)
        self.assertEqual(args.max_pages, 10)
        self.assertFalse(args.all_pages)

    def test_quality_defaults_and_help_describe_read_only_exit_codes(self):
        args = cli.build_parser().parse_args(["quality"])
        self.assertIs(args.func, cli.cmd_quality)
        self.assertIsNone(args.as_of)
        self.assertEqual(args.max_seconds, 30.0)
        self.assertEqual(args.stop_message, cli.QUALITY_STOP_MESSAGE)
        text = subcommand_help("quality")
        self.assertIn("read-only", text)
        self.assertIn("YYYY-MM-DDTHH:MM:SSZ", text)
        self.assertIn("130", text)

    def test_quality_as_of_and_max_seconds_validation(self):
        self.assertEqual(
            cli._parse_as_of_arg("2026-10-08T18:08:47Z"), "2026-10-08T18:08:47Z"
        )
        for bad_as_of in (
            "2026-10-08",
            "2026-10-08 18:08:47Z",
            "2026-10-08T18:08:47+00:00",
            "2025-02-29T00:00:00Z",
            "0000-01-01T00:00:00Z",
        ):
            with self.assertRaises(SystemExit):
                cli._parse_as_of_arg(bad_as_of)
        for bad_budget in ("0", "-5", "601", "nan", "inf"):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.main(["quality", "--max-seconds", bad_budget])

    def test_refresh_defaults_and_argument_validation(self):
        args = cli.build_parser().parse_args(["refresh"])
        self.assertIs(args.func, cli.cmd_refresh)
        self.assertEqual(args.interval_days, 1)
        self.assertEqual(args.sources, "both")
        self.assertFalse(args.dry_run)
        self.assertFalse(args.force)
        text = subcommand_help("refresh")
        self.assertIn("--interval-days", text)
        self.assertIn("--max-dates", text)
        self.assertIn("--max-requests", text)
        self.assertIn("--max-seconds", text)
        for bad_args in (
            ["refresh", "--interval-days", "2"],
            ["refresh", "--sources", "invalid"],
            ["refresh", "--max-requests", "253"],
            ["refresh", "--max-seconds", "3781"],
            ["refresh", "--delay", "1.0"],
        ):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.main(bad_args)

    def test_compare_defaults_and_argument_validation(self):
        args = cli.build_parser().parse_args(["compare"])
        self.assertIs(args.func, cli.cmd_compare)
        self.assertEqual(args.since, "2001-01-01")
        self.assertEqual(args.sample_size, 60)
        self.assertEqual(args.max_requests, 16)
        self.assertEqual(args.max_seconds, 360.0)
        self.assertFalse(args.dry_run)
        text = subcommand_help("compare")
        self.assertIn("--sample-size", text)
        self.assertIn("--max-requests", text)
        self.assertIn("--max-seconds", text)
        for bad_args in (
            ["compare", "--sample-size", "61"],
            ["compare", "--max-requests", "17"],
            ["compare", "--max-seconds", "361"],
            ["compare", "--delay", "1.5"],
        ):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.main(bad_args)

    def test_chicago_today_fails_visibly_when_timezone_unavailable(self):
        import zoneinfo

        with mock.patch.object(zoneinfo, "ZoneInfo", side_effect=KeyError("America/Chicago")):
            with self.assertRaises(RuntimeError) as ctx:
                chicago_today()
            self.assertIn("America/Chicago", str(ctx.exception))



class TraverseStopTests(unittest.TestCase):
    """The driver has to honour the same stop request as a collector chunk.

    No database and no socket: the chunk runner and the state reader are both replaced. The
    signal handler that sets the flag is the CLI's own, and it is left exactly as it was
    found.
    """

    def setUp(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        self.addCleanup(setattr, cli, "_stop_requested", False)

    def run_traverse(self, argv, on_chunk):
        launched = []

        def fake_run(command, **kwargs):
            launched.append(command)
            on_chunk()
            return argparse.Namespace(returncode=0, stdout="", stderr="")

        with mock.patch("ingestion.traverse.subprocess.run", fake_run), mock.patch(
            "ingestion.traverse.run_state", lambda *args, **kwargs: None
        ):
            # The driver's progress lines belong in an operator's log, not in test output.
            with contextlib.redirect_stdout(io.StringIO()):
                return cli.main(argv), launched

    def test_the_driver_stops_at_the_first_signal_instead_of_needing_a_second(self):
        # Ctrl-C reaches the chunk, which finishes its page and exits 0 as a partial run.
        # Read as a clean chunk, that started the next one; stopping then took a second
        # signal, which killed a collector mid-page and left its run 'running'.
        def interrupt():
            cli._stop_requested = True

        code, launched = self.run_traverse(
            ["traverse", "--db", "unused.sqlite", "--max-chunks", "3"], interrupt
        )
        self.assertEqual(code, 130)
        self.assertEqual(len(launched), 1)

    def test_the_traverse_stop_message_claims_no_page_and_no_run_of_its_own(self):
        # The collector's wording belongs to the collector: this process owns neither the
        # page in flight nor the run that records it.
        self.assertIn("no further chunk", cli.TRAVERSE_STOP_MESSAGE)
        self.assertNotIn("partial run", cli.TRAVERSE_STOP_MESSAGE)
        self.assertIs(
            cli.build_parser().parse_args(["traverse"]).stop_message, cli.TRAVERSE_STOP_MESSAGE
        )


if __name__ == "__main__":
    unittest.main()
