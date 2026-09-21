"""Read-only source audit tests.

Every page here is fabricated and deliberately stuffed with sentinel values that stand in for
the private fields the real source returns - VIN, plate, RD number, inventory number, a
precise street address and a pound address. No sentinel may appear in the report, on stdout
or on stderr, whether the audit succeeds, fails or is interrupted.

No socket is opened, no database is created and no file is written by these tests.
"""

import contextlib
import io
import json
import os
import shutil
import signal
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID, cli
from ingestion import db as db_module
from ingestion.audit import (
    DEFAULT_RETRIES,
    DEFAULT_SINCE,
    DEFAULT_TIMEOUT,
    OBSERVED_RECORD_TYPES,
    OFFICIAL_LABELS,
    PLANNED_REQUESTS,
    aggregate_url,
    check_window,
    exit_code,
    parse_aggregate,
    run_audit,
)
from ingestion.cpd import EXPECTED_HEADERS, PAGE_SIZE
from ingestion.crimes import ENDPOINT as CRIME_ENDPOINT
from ingestion.crimes import default_until
from ingestion.http_client import AccessDenied, RequestFailed, Response
from ingestion.normalize import ParseError

# Synthetic stand-ins for the private fields the live pages carry.
VIN_SENTINEL = "SENTINELVIN00000001"
PLATE_SENTINEL = "SENTPLATE001"
RD_SENTINEL = "ZZ9911223"
INVENTORY_SENTINEL = "8800177"
ADDRESS_SENTINEL = "7373 N SENTINELBLOCK AVE"
POUND_SENTINEL = "00701 N SENTINELPOUND DR"
SENTINELS = (
    VIN_SENTINEL,
    PLATE_SENTINEL,
    RD_SENTINEL,
    INVENTORY_SENTINEL,
    ADDRESS_SENTINEL,
    POUND_SENTINEL,
    "SENTINEL",
    "7373",
)

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

ROW = """
<tr>
  <td class="recordType">{record_type}</td>
  <td class="rdnumber">{rd}</td>
  <td class="inventorynumber">{inventory}</td>
  <td class="vin">{vin}</td>
  <td>{plate}</td>
  <td class="licenseplatestate">IL</td>
  <td class="vehicleyear">2019</td>
  <td class="vehiclemake">TSTM</td>
  <td>GRAY</td>
  <td></td>
  <td class="towdate">{tow_date}</td>
  <td class="towoccurence">{occurrence}</td>
  <td>{pound}</td>
</tr>
"""

# Codes whose sampled rows carry no tow date, as observed for stolen-vehicle style records.
UNDATED_CODES = ("STLVEH", "STLPLT", "LSTPLT", "NEWCODE1")

BLANK_TOTAL = 2205
TYPE_TOTALS = {
    "TOW": 640,
    "PVTTOW": 180,
    "STLVEH": 220,
    "STLPLT": 90,
    "LSTPLT": 30,
    "REPOSS": 25,
    "CTYTAG": 12,
    "SIRVEH": 0,  # a legitimate zero result
    "FLNYVEH": 3,
    "FRGNREC": 1000,
}
TYPE_SUM = sum(TYPE_TOTALS.values())


# The default window ends on today's Chicago date, so the fabricated aggregate is pinned to
# the same day: these tests stay correct whenever they are run, not only today.
CRIME_UNTIL = default_until()
CRIME_EARLIEST = "2001-01-01T00:01:00.000"
CRIME_LATEST = "{}T00:00:00.000".format(CRIME_UNTIL)


def aggregate_body(count=4321, earliest=CRIME_EARLIEST, latest=CRIME_LATEST):
    row = {"report_count": str(count)}
    if earliest is not None:
        row["earliest"] = earliest
    if latest is not None:
        row["latest"] = latest
    return json.dumps([row])


AGGREGATE_BODY = aggregate_body()


def cpd_row(code, index):
    return ROW.format(
        record_type=code,
        rd=RD_SENTINEL,
        inventory=INVENTORY_SENTINEL,
        vin="{}{}".format(VIN_SENTINEL, index),
        plate="{}{}".format(PLATE_SENTINEL, index),
        tow_date="" if code in UNDATED_CODES else "Sep 20, 2026",
        occurrence=ADDRESS_SENTINEL,
        pound=POUND_SENTINEL,
    )


def cpd_page(codes, total, page_number=1):
    """One results page: `codes` is the record type of each row, in order."""
    rows = "".join(cpd_row(code, index) for index, code in enumerate(codes))
    items = ['<li class="active"><a href="?page={0}">{0}</a></li>'.format(page_number)]
    if total > page_number * PAGE_SIZE:
        items.append('<li class="next"><a href="?page={}">Next</a></li>'.format(page_number + 1))
    return (
        '<html><body><p>Total Count <span class="badge">{total}</span></p>'
        "<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
        '<ul class="pagination pull-right">{items}</ul></body></html>'
    ).format(total=total, headers=HEADERS, rows=rows, items="".join(items))


# The blank search mixes types, including one code the audit never queries.
BLANK_CODES = ["TOW"] * 10 + ["STLVEH"] * 9 + ["NEWCODE1"]
BLANK_DATED_ROWS = 10


def typed_page(code, total):
    return cpd_page([code] * min(PAGE_SIZE, total), total)


class FakeSource:
    """Serves the fabricated pages, keyed by what the audit asked for."""

    def __init__(self, blank_total=BLANK_TOTAL, totals=None, aggregate=AGGREGATE_BODY, outcomes=None):
        self.blank_total = blank_total
        self.totals = dict(totals or TYPE_TOTALS)
        self.aggregate = aggregate
        self.outcomes = dict(outcomes or {})  # key -> exception instance or replacement body
        self.urls = []
        self.keys = []
        self.max_attempts = DEFAULT_RETRIES
        self.requests_made = 0

    @staticmethod
    def key_for(url):
        if url.startswith(CRIME_ENDPOINT):
            return "aggregate"
        return (parse_qs(urlparse(url).query).get("RECORD_TYPE") or [""])[0] or "blank"

    def get(self, url):
        self.urls.append(url)
        if isinstance(self.requests_made, int):  # a stub may drop the counter entirely
            self.requests_made += 1
        key = self.key_for(url)
        self.keys.append(key)
        outcome = self.outcomes.get(key)
        if isinstance(outcome, BaseException):
            raise outcome
        if isinstance(outcome, str):
            return Response(200, outcome, url)
        if key == "aggregate":
            return Response(200, self.aggregate, url)
        if key == "blank":
            return Response(200, cpd_page(BLANK_CODES, self.blank_total), url)
        return Response(200, typed_page(key, self.totals[key]), url)


class RetryingSource(FakeSource):
    """Counts HTTP attempts the way HttpClient does: retries included."""

    def __init__(self, retries_for=(), **kwargs):
        super().__init__(**kwargs)
        self.retries_for = dict(retries_for)  # key -> extra attempts before the response

    def get(self, url):
        key = self.key_for(url)
        self.requests_made += self.retries_for.get(key, 0)
        return super().get(url)


class StoppingSource(FakeSource):
    """Raises the graceful stop flag while the final request is in flight."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.stopped = False

    def get(self, url):
        response = super().get(url)
        if self.key_for(url) == "aggregate":
            self.stopped = True
        return response


def stop_after(client, requests):
    """Stop flag tied to work actually done, not to how often it happens to be polled."""
    return lambda: client.requests_made >= requests


def audit(client, **kwargs):
    kwargs.setdefault("since", DEFAULT_SINCE)
    kwargs.setdefault("until", CRIME_UNTIL)
    return run_audit(client, **kwargs)


def observation_for(report, record_type):
    for observation in report["observations"]:
        scope = observation["scope"]
        if scope["source"] == CPD_SOURCE_ID and scope.get("record_type") == record_type:
            return observation
    raise AssertionError("no observation for {}".format(record_type))


def crime_observation(report):
    for observation in report["observations"]:
        if observation["scope"]["source"] == CRIME_SOURCE_ID:
            return observation
    raise AssertionError("no crime observation")


class RequestBudgetTests(unittest.TestCase):
    def test_the_audit_makes_exactly_the_planned_requests(self):
        client = FakeSource()
        report = audit(client)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(PLANNED_REQUESTS, 12)
        self.assertEqual(len(client.urls), PLANNED_REQUESTS)
        self.assertEqual(client.keys, ["blank"] + list(OBSERVED_RECORD_TYPES) + ["aggregate"])
        self.assertEqual(report["requests"]["planned"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["attempted"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["succeeded"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["skipped"], 0)
        self.assertEqual(exit_code(report), 0)

    def test_the_attempt_bound_is_reported(self):
        report = audit(FakeSource(), max_attempts=2)
        self.assertEqual(report["requests"]["max_attempts_per_request"], 2)
        self.assertEqual(report["requests"]["attempt_upper_bound"], PLANNED_REQUESTS * 2)

    def test_actual_http_attempts_are_reported_alongside_the_bound(self):
        client = FakeSource()
        report = audit(client)
        self.assertEqual(report["requests"]["http_attempts_made"], PLANNED_REQUESTS)
        for observation in report["observations"]:
            self.assertEqual(observation["http_attempts"], 1)

    def test_retries_show_up_as_more_attempts_than_logical_requests(self):
        client = RetryingSource(retries_for={"TOW": 1, "aggregate": 1})
        report = audit(client)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["requests"]["attempted"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["http_attempts_made"], PLANNED_REQUESTS + 2)
        self.assertEqual(observation_for(report, "TOW")["http_attempts"], 2)
        self.assertEqual(observation_for(report, "PVTTOW")["http_attempts"], 1)

    def test_a_failed_request_still_reports_the_attempts_it_used(self):
        client = RetryingSource(
            retries_for={"STLVEH": 1}, outcomes={"STLVEH": RequestFailed("simulated failure")}
        )
        report = audit(client)
        self.assertEqual(report["reason"], "request_failed")
        self.assertEqual(observation_for(report, "STLVEH")["http_attempts"], 2)

    def test_a_client_without_a_counter_reports_attempts_as_unmeasured(self):
        client = FakeSource()
        client.requests_made = None  # a client that counts nothing reports nothing
        report = audit(client)
        self.assertEqual(report["status"], "complete")
        self.assertIsNone(report["requests"]["http_attempts_made"])
        self.assertIsNone(report["observations"][0]["http_attempts"])

    def test_pagination_is_never_followed_even_when_a_next_page_is_offered(self):
        client = FakeSource()
        report = audit(client)
        for url in client.urls:
            if url.startswith(CRIME_ENDPOINT):
                continue
            self.assertIn("page=1", url)
            self.assertNotIn("page=2", url)
        blank = observation_for(report, None)
        self.assertTrue(blank["pagination"]["offers_next_page"])
        self.assertEqual(blank["pagination"]["next_page"], 2)
        self.assertFalse(blank["pagination"]["followed"])
        self.assertFalse(report["requests"]["pagination_followed"])
        self.assertEqual(blank["sample"]["pages_fetched"], 1)

    def test_a_code_discovered_in_a_sample_does_not_add_a_request(self):
        client = FakeSource()
        report = audit(client)
        self.assertEqual(len(client.urls), PLANNED_REQUESTS)
        discovered = [
            entry for entry in report["cpd_inventory"]["codes"] if entry["code"] == "NEWCODE1"
        ]
        self.assertEqual(len(discovered), 1)
        self.assertFalse(discovered[0]["queried"])


class ScopeAndFilterTests(unittest.TestCase):
    def test_every_find_my_car_request_keeps_blank_identifier_filters(self):
        client = FakeSource()
        audit(client)
        for url in client.urls:
            if url.startswith(CRIME_ENDPOINT):
                continue
            query = parse_qs(urlparse(url).query, keep_blank_values=True)
            for field in ("VIN", "LCS_PLT", "LCS_PLT_ST", "YEAR", "MAKE", "RD_NUM"):
                self.assertEqual(query[field], [""])
            self.assertEqual(query["sort"], ["TOW_DATE"])

    def test_date_bounds_scope_the_crime_aggregate_only(self):
        client = FakeSource(aggregate=aggregate_body(earliest="2019-03-04T00:01:00.000"))
        report = audit(client, since="2019-01-01", until=CRIME_UNTIL)
        # The inclusive last day is sent as an exclusive bound on the following day.
        exclusive = (date.fromisoformat(CRIME_UNTIL) + timedelta(days=1)).isoformat()
        for url in client.urls:
            if url.startswith(CRIME_ENDPOINT):
                self.assertIn("2019-01-01", url)
                self.assertIn(exclusive, url)
            else:
                self.assertNotIn("2019-01-01", url)
                self.assertNotIn(exclusive, url)
        crime = crime_observation(report)
        self.assertEqual(crime["scope"]["since"], "2019-01-01")
        self.assertEqual(crime["scope"]["until"], CRIME_UNTIL)
        self.assertEqual(crime["scope"]["until_bound"], "inclusive_calendar_day")
        self.assertEqual(report["scope"]["date_filters_apply_to"], CRIME_SOURCE_ID)

    def test_the_aggregate_asks_for_counts_and_bounds_only(self):
        url = aggregate_url("2001-01-01", "2026-09-21")
        query = parse_qs(urlparse(url).query)
        self.assertIn("count(1)", query["$select"][0])
        self.assertIn("min(date)", query["$select"][0])
        self.assertIn("max(date)", query["$select"][0])
        self.assertNotIn("case_number", url)
        self.assertNotIn("$limit", query)
        self.assertIn("MOTOR VEHICLE THEFT", query["$where"][0])

    def test_no_application_token_is_sent_to_either_source(self):
        client = FakeSource()
        report = audit(client)
        for url in client.urls:
            self.assertNotIn("app_token", url.lower())
            self.assertNotIn("$$app_token", url.lower())
        for observation in report["observations"]:
            self.assertFalse(observation["scope"]["app_token_sent"])

    def test_the_report_describes_scope_structurally_and_never_by_url(self):
        report = audit(FakeSource())
        serialized = json.dumps(report)
        self.assertNotIn("http://", serialized)
        self.assertNotIn("https://", serialized)
        self.assertNotIn("RECORD_TYPE=", serialized)
        blank = observation_for(report, None)
        self.assertEqual(blank["scope"]["source"], CPD_SOURCE_ID)
        self.assertEqual(blank["scope"]["endpoint_id"], "cpd-find-my-car-results")
        self.assertEqual(blank["scope"]["record_type_filter"], "all_types")
        self.assertEqual(blank["scope"]["identifier_filters"], "blank")

    def test_observations_carry_utc_timestamps_and_version_information(self):
        report = audit(FakeSource())
        self.assertRegex(report["started_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertRegex(report["finished_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        for observation in report["observations"]:
            self.assertRegex(observation["requested_at"], r"Z$")
            self.assertRegex(observation["observed_at"], r"Z$")
            self.assertTrue(observation["scope"]["query_version"])
            self.assertTrue(observation["scope"]["parser_version"])


class InventoryAndSampleTests(unittest.TestCase):
    def setUp(self):
        self.report = audit(FakeSource())
        self.inventory = {entry["code"]: entry for entry in self.report["cpd_inventory"]["codes"]}

    def test_the_observed_inventory_is_never_called_exhaustive(self):
        self.assertFalse(self.report["cpd_inventory"]["exhaustive"])
        self.assertFalse(self.report["interpretation"]["inventory_exhaustive"])
        self.assertFalse(self.report["interpretation"]["consistent_snapshot"])

    def test_only_the_six_form_labels_are_stated(self):
        labelled = {code: entry["label"] for code, entry in self.inventory.items() if entry["label"]}
        self.assertEqual(labelled, dict(OFFICIAL_LABELS))
        for code in ("CTYTAG", "SIRVEH", "FLNYVEH", "FRGNREC"):
            self.assertIsNone(self.inventory[code]["label"])
            self.assertEqual(self.inventory[code]["label_source"], "unverified")

    def test_unknown_codes_are_preserved_as_safe_codes(self):
        self.assertIn("NEWCODE1", self.inventory)
        self.assertIsNone(self.inventory["NEWCODE1"]["label"])
        for code in self.inventory:
            self.assertRegex(code, r"^[A-Z0-9_-]{1,16}$")

    def test_sampled_type_counts_describe_the_fetched_page_only(self):
        blank = observation_for(self.report, None)
        self.assertEqual(blank["sample"]["rows"], PAGE_SIZE)
        counts = {entry["code"]: entry["rows"] for entry in blank["sample"]["record_types"]}
        self.assertEqual(counts, {"TOW": 10, "STLVEH": 9, "NEWCODE1": 1})
        self.assertIn("First requested page only", blank["sample"]["note"])

    def test_a_nonblank_tow_date_count_is_not_a_coverage_claim(self):
        blank = observation_for(self.report, None)
        self.assertEqual(blank["sample"]["rows_with_nonblank_tow_date_cell"], BLANK_DATED_ROWS)
        self.assertEqual(observation_for(self.report, "STLVEH")["sample"]["rows_with_nonblank_tow_date_cell"], 0)
        self.assertEqual(observation_for(self.report, "TOW")["sample"]["rows_with_nonblank_tow_date_cell"], PAGE_SIZE)
        serialized = json.dumps(self.report)
        self.assertNotIn("historical_coverage", serialized)
        self.assertTrue(
            any("historical coverage" in warning for warning in self.report["warnings"])
        )

    def test_no_observation_implies_a_vehicle_is_missing_or_held_right_now(self):
        warning = next(
            (text for text in self.report["warnings"] if "currently missing" in text), None
        )
        self.assertIsNotNone(warning)
        self.assertIn("crime report", warning.lower())
        self.assertIn("Find My Car", warning)
        self.assertIn("currently held", warning)

    def test_a_zero_result_type_is_recorded_as_zero_not_as_a_failure(self):
        sirveh = observation_for(self.report, "SIRVEH")
        self.assertEqual(sirveh["status"], "ok")
        self.assertEqual(sirveh["upstream"]["advertised_total"], 0)
        self.assertEqual(sirveh["sample"]["rows"], 0)
        self.assertEqual(sirveh["sample"]["record_types"], [])
        self.assertFalse(sirveh["pagination"]["offers_next_page"])

    def test_stored_data_is_explicitly_not_read(self):
        self.assertEqual(self.report["stored_data"]["status"], "not_read")
        self.assertFalse(self.report["interpretation"]["stored_data_compared"])

    def test_completion_does_not_claim_a_complete_archive(self):
        self.assertEqual(self.report["status"], "complete")
        self.assertIn("planned audit checks", self.report["interpretation"]["completion_means"])


class TotalComparisonTests(unittest.TestCase):
    def test_the_difference_is_reported_as_unexplained(self):
        report = audit(FakeSource())
        totals = report["cpd_totals"]
        self.assertTrue(totals["comparable"])
        self.assertEqual(totals["blank_search_total"], BLANK_TOTAL)
        self.assertEqual(totals["queried_type_sum"], TYPE_SUM)
        self.assertEqual(totals["difference"], BLANK_TOTAL - TYPE_SUM)
        self.assertIn("unexplained", totals["note"])
        self.assertIn("not a count of records of some other type", totals["note"])

    def test_equality_is_not_evidence_of_a_complete_inventory(self):
        report = audit(FakeSource(blank_total=TYPE_SUM))
        totals = report["cpd_totals"]
        self.assertEqual(totals["difference"], 0)
        self.assertIn("Equality would not prove", totals["note"])
        self.assertFalse(report["cpd_inventory"]["exhaustive"])

    def test_no_comparison_is_made_when_a_query_did_not_succeed(self):
        report = audit(FakeSource(outcomes={"REPOSS": AccessDenied("simulated refusal")}))
        totals = report["cpd_totals"]
        self.assertFalse(totals["comparable"])
        self.assertIsNone(totals["queried_type_sum"])
        self.assertIsNone(totals["difference"])


class AggregateParsingTests(unittest.TestCase):
    def test_a_valid_aggregate_is_read(self):
        parsed = parse_aggregate(
            aggregate_body(count=557352, earliest="2001-01-01T00:01:00.000", latest="2026-09-13T23:50:00.000")
        )
        self.assertEqual(parsed["count"], 557352)
        self.assertEqual(parsed["earliest"], "2001-01-01T00:01:00")
        self.assertEqual(parsed["latest"], "2026-09-13T23:50:00")

    def test_a_zero_count_has_no_event_dates(self):
        parsed = parse_aggregate(json.dumps([{"report_count": "0"}]))
        self.assertEqual(parsed["count"], 0)
        self.assertIsNone(parsed["earliest"])
        self.assertIsNone(parsed["latest"])

    def test_a_zero_count_with_event_dates_is_contradictory(self):
        body = json.dumps([{"report_count": "0", "earliest": "2001-01-01T00:01:00.000"}])
        with self.assertRaises(ParseError):
            parse_aggregate(body)

    def test_rows_without_bounds_fail(self):
        with self.assertRaises(ParseError):
            parse_aggregate(json.dumps([{"report_count": "5"}]))

    def test_a_missing_or_invalid_count_never_becomes_zero(self):
        bodies = [
            json.dumps([{}]),
            json.dumps([{"report_count": None}]),
            json.dumps([{"report_count": "-5"}]),
            json.dumps([{"report_count": "4.5"}]),
            json.dumps([{"report_count": "many"}]),
        ]
        for body in bodies:
            with self.assertRaises(ParseError):
                parse_aggregate(body)

    def test_error_objects_and_odd_shapes_fail(self):
        for body in ('{"error":true}', "[]", "[{},{}]", "[1]", "not json"):
            with self.assertRaises(ParseError):
                parse_aggregate(body)

    def test_an_unreadable_timestamp_fails(self):
        body = json.dumps([{"report_count": "5", "earliest": "yesterday", "latest": "today"}])
        with self.assertRaises(ParseError):
            parse_aggregate(body)

    def test_reversed_bounds_fail(self):
        body = json.dumps(
            [{"report_count": "5", "earliest": "2026-01-01T00:00:00", "latest": "2001-01-01T00:00:00"}]
        )
        with self.assertRaises(ParseError):
            parse_aggregate(body)

    def test_the_aggregate_observation_reports_count_and_bounds(self):
        report = audit(FakeSource())
        crime = crime_observation(report)
        self.assertEqual(crime["upstream"]["report_count"], 4321)
        self.assertEqual(crime["upstream"]["earliest_event_at"], "2001-01-01T00:01:00")
        self.assertIsNone(crime["sample"])

    def test_bounds_outside_the_requested_window_mean_the_filter_was_ignored(self):
        client = FakeSource(
            aggregate=aggregate_body(
                count=1, earliest="2020-01-01T00:00:00.000", latest="2020-01-01T00:00:00.000"
            )
        )
        report = audit(client, since="2026-01-01", until="2026-09-21")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["reason"], "schema_changed")
        self.assertEqual(exit_code(report), 3)
        self.assertIsNone(crime_observation(report)["upstream"])

    def test_check_window_accepts_only_bounds_inside_the_request(self):
        check_window({"count": 2, "earliest": "2019-01-01T00:00:00", "latest": "2019-12-31T23:59:00"}, "2019-01-01", "2019-12-31")
        # A zero count has no bounds to check and is not a window failure.
        check_window({"count": 0, "earliest": None, "latest": None}, "2019-01-01", "2019-12-31")
        for earliest, latest in (
            ("2018-12-31T23:59:00", "2019-06-01T00:00:00"),
            ("2019-01-01T00:00:00", "2020-01-01T00:00:00"),
        ):
            with self.assertRaises(ParseError):
                check_window(
                    {"count": 2, "earliest": earliest, "latest": latest}, "2019-01-01", "2019-12-31"
                )

    def test_a_broken_aggregate_fails_the_audit_after_the_page_checks(self):
        client = FakeSource(outcomes={"aggregate": '{"message":"query error"}'})
        report = audit(client)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["reason"], "schema_changed")
        self.assertEqual(report["requests"]["attempted"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["succeeded"], PLANNED_REQUESTS - 1)
        self.assertEqual(exit_code(report), 3)


class QueriedEvidenceTests(unittest.TestCase):
    """What the audit planned and what it actually ran are reported separately."""

    def test_planned_codes_are_not_presented_as_queried_after_an_immediate_refusal(self):
        report = audit(FakeSource(outcomes={"blank": AccessDenied("simulated refusal")}))
        self.assertEqual(report["requests"]["attempted"], 1)
        self.assertEqual(report["requests"]["skipped"], PLANNED_REQUESTS - 1)
        self.assertEqual(report["scope"]["cpd_record_types_planned"], list(OBSERVED_RECORD_TYPES))
        self.assertEqual(report["scope"]["cpd_record_types_queried"], [])
        self.assertEqual(report["cpd_inventory"]["queried"], [])
        for entry in report["cpd_inventory"]["codes"]:
            self.assertTrue(entry["planned"])
            self.assertFalse(entry["queried"])
            self.assertFalse(entry["count_observed"])
            self.assertFalse(entry["seen_in_sample"])

    def test_a_refused_type_is_queried_but_not_observed(self):
        report = audit(FakeSource(outcomes={"STLVEH": AccessDenied("simulated refusal")}))
        inventory = {entry["code"]: entry for entry in report["cpd_inventory"]["codes"]}
        self.assertTrue(inventory["STLVEH"]["queried"])
        self.assertFalse(inventory["STLVEH"]["count_observed"])
        self.assertTrue(inventory["TOW"]["queried"])
        self.assertTrue(inventory["TOW"]["count_observed"])
        self.assertFalse(inventory["REPOSS"]["queried"])  # the audit never got that far
        self.assertEqual(report["scope"]["cpd_record_types_queried"], ["PVTTOW", "STLVEH", "TOW"])

    def test_a_failed_page_observation_keeps_its_query_and_parser_versions(self):
        report = audit(FakeSource(outcomes={"PVTTOW": AccessDenied("simulated refusal")}))
        failed = observation_for(report, "PVTTOW")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["scope"]["page"], 1)
        self.assertTrue(failed["scope"]["query_version"])
        self.assertTrue(failed["scope"]["parser_version"])

    def test_a_failed_aggregate_observation_keeps_its_versions_and_window(self):
        client = FakeSource(outcomes={"aggregate": RequestFailed("simulated failure")})
        report = audit(client, since="2001-01-01", until="2026-09-21")
        crime = crime_observation(report)
        self.assertEqual(crime["status"], "failed")
        self.assertEqual(crime["scope"]["since"], "2001-01-01")
        self.assertEqual(crime["scope"]["until"], "2026-09-21")
        self.assertTrue(crime["scope"]["query_version"])
        self.assertTrue(crime["scope"]["parser_version"])


class StopEarlyTests(unittest.TestCase):
    def assert_incomplete(self, report, status, reason, attempted, code):
        self.assertEqual(report["status"], status)
        self.assertEqual(report["reason"], reason)
        self.assertEqual(report["requests"]["attempted"], attempted)
        self.assertEqual(report["requests"]["skipped"], PLANNED_REQUESTS - attempted)
        self.assertEqual(exit_code(report), code)
        self.assertNotEqual(code, 0)
        json.dumps(report)  # the report stays serializable whatever went wrong

    def test_access_denial_stops_immediately(self):
        client = FakeSource(outcomes={"STLVEH": AccessDenied("simulated refusal")})
        report = audit(client)
        # blank + TOW + PVTTOW + the refused STLVEH request, and nothing after it.
        self.assert_incomplete(report, "failed", "access_denied", 4, 4)
        self.assertEqual(len(client.urls), 4)
        failed = observation_for(report, "STLVEH")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["reason"], "access_denied")
        self.assertIsNone(failed["upstream"])

    def test_an_exhausted_retry_budget_stops_the_audit(self):
        client = FakeSource(outcomes={"TOW": RequestFailed("simulated transport failure")})
        report = audit(client)
        self.assert_incomplete(report, "failed", "request_failed", 2, 5)

    def test_a_changed_page_stops_the_audit(self):
        client = FakeSource(outcomes={"PVTTOW": "<html><body>Site maintenance</body></html>"})
        report = audit(client)
        self.assert_incomplete(report, "failed", "schema_changed", 3, 3)

    def test_a_page_that_ignores_the_type_filter_is_a_schema_failure(self):
        client = FakeSource(outcomes={"CTYTAG": cpd_page(["TOW"] * 12, 12)})
        report = audit(client)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["reason"], "schema_changed")
        self.assertEqual(observation_for(report, "CTYTAG")["status"], "failed")

    def test_a_requested_stop_ends_the_audit_with_an_incomplete_report(self):
        client = FakeSource()
        report = audit(client, should_stop=stop_after(client, 3))
        self.assert_incomplete(report, "incomplete", "interrupted", 3, 130)
        self.assertEqual(len(client.urls), 3)

    def test_a_keyboard_interrupt_produces_an_incomplete_report(self):
        client = FakeSource(outcomes={"LSTPLT": KeyboardInterrupt()})
        report = audit(client)
        self.assert_incomplete(report, "incomplete", "interrupted", 6, 130)
        self.assertEqual(observation_for(report, "LSTPLT")["reason"], "interrupted")

    def test_stopping_before_the_aggregate_still_reports_skipped_work(self):
        client = FakeSource()
        report = audit(client, should_stop=stop_after(client, PLANNED_REQUESTS - 1))
        self.assert_incomplete(report, "incomplete", "interrupted", PLANNED_REQUESTS - 1, 130)
        self.assertTrue(report["cpd_totals"]["comparable"])  # every type query did succeed
        self.assertEqual(
            [o["scope"]["source"] for o in report["observations"]],
            [CPD_SOURCE_ID] * (PLANNED_REQUESTS - 1),
        )

    def test_a_stop_during_the_last_request_is_not_swallowed_by_success(self):
        # The signal arrives while the final aggregate is in flight: every planned check ran,
        # but the operator asked to stop, so this must not be reported as a clean finish.
        client = StoppingSource()
        report = audit(client, should_stop=lambda: client.stopped)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["reason"], "interrupted")
        self.assertEqual(report["requests"]["attempted"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["succeeded"], PLANNED_REQUESTS)
        self.assertEqual(report["requests"]["skipped"], 0)
        self.assertEqual(exit_code(report), 130)

    def test_no_failure_reason_carries_source_text(self):
        client = FakeSource(outcomes={"TOW": AccessDenied("source said: secret detail 7373")})
        report = audit(client)
        serialized = json.dumps(report)
        self.assertNotIn("secret detail", serialized)
        self.assertEqual(observation_for(report, "TOW")["reason"], "access_denied")


def run_cli(argv, client):
    """Runs the command with a stub source, capturing stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(cli, "_client", return_value=client):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(argv)
    return status, out.getvalue(), err.getvalue()


class CommandTests(unittest.TestCase):
    def setUp(self):
        cli._stop_requested = False
        for number in (signal.SIGINT, signal.SIGTERM):
            handler = signal.getsignal(number)
            self.addCleanup(signal.signal, number, handler)

    def test_defaults_match_the_documented_invocation(self):
        args = cli.build_parser().parse_args(["source-audit"])
        self.assertIs(args.func, cli.cmd_source_audit)
        self.assertEqual(args.timeout, DEFAULT_TIMEOUT)
        self.assertEqual(args.retries, DEFAULT_RETRIES)
        self.assertEqual(args.delay, 2.0)
        self.assertIsNone(args.since)
        self.assertIsNone(args.until)

    def test_the_command_offers_no_database_or_output_options(self):
        args = cli.build_parser().parse_args(["source-audit"])
        self.assertNotIn("db", vars(args))
        for option in ("--db", "--output", "--output-file", "--all-pages", "--max-pages", "--type"):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.build_parser().parse_args(["source-audit", option, "x"])

    def test_help_states_the_fixed_request_budget(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            with contextlib.suppress(SystemExit):
                cli.build_parser().parse_args(["source-audit", "--help"])
        text = " ".join(buffer.getvalue().split())
        self.assertIn("{} logical requests".format(PLANNED_REQUESTS), text)
        self.assertIn("no database is opened or created", text)
        self.assertIn("crime aggregate only", text)

    def test_http_arguments_stay_inside_the_existing_bounds(self):
        for argv in (
            ["source-audit", "--retries", "0"],
            ["source-audit", "--retries", str(cli.MAX_RETRIES + 1)],
            ["source-audit", "--timeout", "0"],
            ["source-audit", "--timeout", str(cli.MAX_TIMEOUT + 1)],
            ["source-audit", "--delay", "-1"],
        ):
            with self.assertRaises(SystemExit):
                run_cli(argv, FakeSource())

    def test_date_arguments_use_the_existing_strict_validation(self):
        for argv in (
            ["source-audit", "--since", "2026-9-1"],
            ["source-audit", "--since", "2025-02-29"],
            ["source-audit", "--until", "0000-01-01"],
            ["source-audit", "--since", "2026-01-02", "--until", "2026-01-01"],
        ):
            with self.assertRaises(SystemExit):
                run_cli(argv, FakeSource())

    def test_a_successful_run_prints_one_json_report_and_exits_zero(self):
        status, out, err = run_cli(["source-audit"], FakeSource())
        report = json.loads(out)
        self.assertEqual(status, 0)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["scope"]["crime_since"], DEFAULT_SINCE)
        self.assertEqual(err, "")

    def test_a_failed_run_still_prints_one_json_report_and_exits_nonzero(self):
        client = FakeSource(outcomes={"SIRVEH": AccessDenied("simulated refusal")})
        status, out, _ = run_cli(["source-audit"], client)
        report = json.loads(out)
        self.assertEqual(status, 4)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["reason"], "access_denied")

    def test_an_interrupted_run_reports_incomplete_and_exits_130(self):
        cli._stop_requested = True  # as the stop handler would leave it
        status, out, _ = run_cli(["source-audit"], FakeSource())
        report = json.loads(out)
        self.assertEqual(status, 130)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["reason"], "interrupted")
        self.assertEqual(report["requests"]["attempted"], 0)
        self.assertEqual(report["requests"]["skipped"], PLANNED_REQUESTS)

    def test_the_stop_message_does_not_promise_a_recorded_run(self):
        self.assertIn("incomplete audit", cli.AUDIT_STOP_MESSAGE)
        self.assertNotIn("partial run", cli.AUDIT_STOP_MESSAGE)
        args = cli.build_parser().parse_args(["source-audit"])
        self.assertEqual(args.stop_message, cli.AUDIT_STOP_MESSAGE)


class NoDatabaseTests(unittest.TestCase):
    """The audit must not connect, lock, recover or create anything on disk."""

    def setUp(self):
        cli._stop_requested = False
        for number in (signal.SIGINT, signal.SIGTERM):
            handler = signal.getsignal(number)
            self.addCleanup(signal.signal, number, handler)
        self.directory = tempfile.mkdtemp(prefix="cva-audit-test-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.missing = os.path.join(self.directory, "absent", "vehicles.sqlite")

    def test_no_database_is_opened_or_created(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("the audit must not touch the database")

        with mock.patch.dict(os.environ, {"DATABASE_PATH": self.missing}):
            with mock.patch.object(db_module, "connect", forbidden), mock.patch.object(
                cli, "connect", forbidden
            ), mock.patch.object(cli, "source_lock", forbidden), mock.patch.object(
                cli, "recover_abandoned_runs", forbidden
            ):
                status, out, _ = run_cli(["source-audit"], FakeSource())
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out)["stored_data"]["status"], "not_read")
        self.assertFalse(os.path.exists(os.path.dirname(self.missing)))
        self.assertFalse(os.path.exists(self.missing))

    def test_nothing_is_written_beside_the_database_path(self):
        with mock.patch.dict(os.environ, {"DATABASE_PATH": self.missing}):
            run_cli(["source-audit"], FakeSource())
        self.assertEqual(os.listdir(self.directory), [])


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        cli._stop_requested = False
        for number in (signal.SIGINT, signal.SIGTERM):
            handler = signal.getsignal(number)
            self.addCleanup(signal.signal, number, handler)

    def assert_no_sentinels(self, *texts):
        blob = " ".join(texts).upper()
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel.upper(), blob)

    def test_the_sentinels_really_are_in_the_fabricated_pages(self):
        page = cpd_page(BLANK_CODES, BLANK_TOTAL)
        for sentinel in SENTINELS:
            self.assertIn(sentinel, page)

    def test_a_successful_report_leaks_no_private_field(self):
        status, out, err = run_cli(["source-audit"], FakeSource())
        self.assertEqual(status, 0)
        self.assert_no_sentinels(out, err)

    def test_a_failed_report_leaks_no_private_field(self):
        client = FakeSource(
            outcomes={"STLPLT": ParseError("row for {} was unreadable".format(VIN_SENTINEL))}
        )
        status, out, err = run_cli(["source-audit"], client)
        self.assertEqual(status, 3)
        self.assert_no_sentinels(out, err)

    def test_an_interrupted_report_leaks_no_private_field(self):
        client = FakeSource(outcomes={"REPOSS": KeyboardInterrupt()})
        status, out, err = run_cli(["source-audit"], client)
        self.assertEqual(status, 130)
        self.assert_no_sentinels(out, err)

    def test_no_sampled_row_content_reaches_the_report(self):
        report = audit(FakeSource())
        serialized = json.dumps(report)
        self.assert_no_sentinels(serialized)
        self.assertNotIn("Sep 20, 2026", serialized)
        self.assertNotIn("<td", serialized)


if __name__ == "__main__":
    unittest.main()
