"""CLI argument validation and date-default tests. Nothing here opens a database or a socket."""

import argparse
import contextlib
import io
import unittest
from datetime import date, datetime, timezone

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

    def test_crimes_defaults_are_bounded(self):
        args = cli.build_parser().parse_args(["crimes"])
        self.assertIsNone(args.since)
        self.assertIsNone(args.until)
        self.assertEqual(args.max_pages, 10)
        self.assertFalse(args.all_pages)


if __name__ == "__main__":
    unittest.main()
