"""One results page the source will not serve, and how the traversal gets past it.

Probed upstream on 2026-09-24 with a fresh read-only client: Find My Car answers HTTP 500, in
about a second, for any results page that contains one particular record, while the pages
either side of it return their 20 rows. Seen at TOW DESC page 386 and at TOW ASC page 2502,
both inside the dense tow date 2026-08-03. Because the collector replays its last committed
page at every resume, the TOW pass (run 61e59c40) crept 383 -> 384 -> 386 and then replayed
386 for 1.7 hours across 25 chunks before the operator stopped it.

The rules pinned here are deliberately asymmetric. The replay costs nothing, because its rows
are already committed, so an unreadable replay is passed over at once. A forward page holds
rows nobody has, so it is only skipped once two separate things agree that the page and not
the source is broken - its neighbour reads, and it answers 500 again a minute later - and the
skip is then recorded in the cursor so the site can say out loud what is missing.

No network is used, nothing sleeps, and every identifier, plate and address below is invented.
`PAGE_SIZE` is patched so a two-row fixture is a full page.
"""

import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from ingestion import CPD_SOURCE_ID
from ingestion.cpd import (
    EXPECTED_HEADERS,
    FIELD_NAMES,
    MAX_SKIPPED_PAGES,
    NO_RESULTS_MARKER,
    UNREADABLE_RECHECK_SECONDS,
    TransientSourceFault,
    import_cpd,
    parse_skipped_pages,
)
from ingestion.db import connect
from ingestion.http_client import RequestFailed, Response
from ingestion.traverse import progress_line, skipped_page_count

FIXTURE_PAGE_SIZE = 2

# The exact shape of the cursor an untroubled traversal writes. A page that is skipped adds to
# it; nothing else may.
ORDINARY_CURSOR_KEYS = [
    "already_held",
    "committed_page",
    "counted_from_page",
    "frontier_date",
    "last_page_dated_rows",
    "last_page_rows",
    "repeats",
]

AT_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

# Strings a log line or a progress line must never contain.
PRIVATE_STRINGS = ("SYNTHVIN", "TESTPLATE", "EXAMPLE AVE", "FICTIONAL POUND")

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

CELL_CLASSES = {
    "record_type": "recordtype",
    "rd_number": "rdnumber",
    "inventory_number": "inventorynumber",
    "vin": "vin",
    "license_plate_state": "licenseplatestate",
    "vehicle_year": "vehicleyear",
    "vehicle_make": "vehiclemake",
    "tow_date": "towdate",
    "tow_occurrence": "towoccurence",
}


def source_row(index, record_type="TOW", tow_date="Jan 5, 2024"):
    """One fabricated source row in the shape the parser hands to ``to_record``."""
    return {
        "record_type": record_type,
        "rd_number": "",
        "inventory_number": "400000{}".format(index),
        "vin": "SYNTHVIN0000000000{}".format(index),
        "license_plate": "TESTPLATE{}".format(index),
        "license_plate_state": "IL",
        "vehicle_year": "2019",
        "vehicle_make": "TSTM",
        "top_color": "GRAY",
        "bottom_color": "",
        "tow_date": tow_date,
        "tow_occurrence": "{}05 N EXAMPLE AVE".format(2200 + index),
        "pound_location": "",
    }


def html_row(fields):
    cells = "".join(
        '<td class="{}">{}</td>'.format(CELL_CLASSES[name], fields[name])
        if name in CELL_CLASSES
        else "<td>{}</td>".format(fields[name])
        for name in FIELD_NAMES
    )
    return "<tr>{}</tr>".format(cells)


def page(rows, with_next, total=6, page_number=1):
    items = ['<li class="active"><a href="?page={0}">{0}</a></li>'.format(page_number)]
    if with_next:
        items.append('<li class="next"><a href="?page={}">Next</a></li>'.format(page_number + 1))
    return (
        '<html><body><p>Total Count <span class="badge">{total}</span></p>'
        "<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
        '<ul class="pagination">{items}</ul></body></html>'
    ).format(
        total=total,
        headers=HEADERS,
        rows="".join(html_row(fields) for fields in rows),
        items="".join(items),
    )


ERROR_PAGE = "<html><body><h2>Error: {}</h2></body></html>".format(NO_RESULTS_MARKER)


def unreadable(attempts=3):
    """What ``HttpClient`` raises for a page the source answers HTTP 500 for every time."""
    return RequestFailed(
        "request failed after {} attempts (HTTPError)".format(attempts),
        statuses=(500,) * attempts,
    )


def flaky(*statuses):
    """A bounded failure that was not one page: timeouts (None), a 502, a 429."""
    return RequestFailed(
        "request failed after {} attempts (HTTPError)".format(len(statuses)), statuses=statuses
    )


class StubSource:
    """Answers by page number, so the out-of-order neighbour probe is answered as itself.

    Each page holds a queue of outcomes - HTML or an exception to raise. The last outcome in a
    queue repeats, which is how "this page always answers 500" is written.
    """

    def __init__(self, pages):
        self.pages = {number: list(outcomes) for number, outcomes in pages.items()}
        self.requested = []
        self.slept = []
        # The collector waits through the client's own sleeper, so no test waits.
        self.sleep = self.slept.append

    def get(self, url):
        number = int(parse_qs(urlparse(url).query)["page"][0])
        self.requested.append(number)
        queue = self.pages.get(number)
        if not queue:
            raise AssertionError("the test prepared no page {}".format(number))
        outcome = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return Response(200, outcome, url)


class UnreadablePageTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.conn = connect(os.path.join(self.directory, "vehicles.sqlite"))
        self.logged = []

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def collect(self, source, **kwargs):
        options = {"max_pages": 8, "log": self.logged.append, "sortdir": "ASC"}
        options.update(kwargs)
        return import_cpd(self.conn, source, **options)

    def latest_run(self):
        return self.conn.execute(
            "SELECT id, status, reason, cursor FROM import_runs WHERE source_id = ? "
            "ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (CPD_SOURCE_ID,),
        ).fetchone()

    def cursor(self):
        return json.loads(self.latest_run()["cursor"])

    def rows_held(self):
        return self.conn.execute(
            "SELECT COUNT(*) AS held FROM events WHERE source_id = ?", (CPD_SOURCE_ID,)
        ).fetchone()["held"]

    def logs(self):
        return " | ".join(self.logged)


class RequestFailedStatusTests(unittest.TestCase):
    """C1 read back from the exception alone, without a client."""

    def test_an_all_500_failure_says_so(self):
        self.assertTrue(unreadable().all_server_error_500)
        self.assertEqual(unreadable(3).statuses, (500, 500, 500))

    def test_a_mixed_failure_is_not_one_unreadable_page(self):
        self.assertFalse(flaky(500, None, 500).all_server_error_500)
        self.assertFalse(flaky(502, 502, 502).all_server_error_500)
        self.assertFalse(flaky(None, None).all_server_error_500)
        self.assertFalse(flaky(500, 429).all_server_error_500)

    def test_a_failure_raised_anywhere_else_claims_nothing(self):
        # Every other RequestFailed in the codebase is constructed with a message only.
        plain = RequestFailed("simulated failure")
        self.assertEqual(plain.statuses, ())
        self.assertFalse(plain.all_server_error_500)


class SkippedPageParsingTests(unittest.TestCase):
    """A private counter is never worth halting a traversal for, so it is read forgivingly."""

    def test_a_well_formed_list_is_kept(self):
        entries = [{"page": 386, "after_date": "2026-08-03", "at": "2026-09-24T10:00:00Z"}]
        self.assertEqual(parse_skipped_pages(entries), entries)

    def test_anything_not_shaped_like_a_skip_is_dropped(self):
        self.assertEqual(parse_skipped_pages(None), [])
        self.assertEqual(parse_skipped_pages("386"), [])
        self.assertEqual(parse_skipped_pages([{"page": "386"}, {"page": 0}, {"page": True}, 7]), [])
        # A missing or unusable date is not a reason to forget the page itself.
        self.assertEqual(
            parse_skipped_pages([{"page": 386, "after_date": 20260803}]),
            [{"page": 386, "after_date": None, "at": None}],
        )


class ReplayToleranceTests(UnreadablePageTestCase):
    """C2(a). The replayed page's rows are already committed, so it costs nothing to pass."""

    def start_at_page_one(self):
        source = StubSource({1: [page([source_row(1), source_row(2)], with_next=True)]})
        run_id = self.collect(source, max_pages=1)["run_id"]
        self.logged = []
        return run_id

    def test_an_unreadable_replay_is_passed_and_the_run_carries_on(self):
        run_id = self.start_at_page_one()
        source = StubSource(
            {
                1: [unreadable()],
                2: [page([source_row(3), source_row(4)], with_next=True, page_number=2)],
                3: [page([source_row(5), source_row(6)], with_next=False, page_number=3)],
            }
        )
        resumed = self.collect(source)

        self.assertEqual(resumed["run_id"], run_id)
        self.assertEqual(resumed["status"], "complete")
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 3)
        self.assertEqual(cursor["replay_unreadable"], 1)
        self.assertNotIn("skipped_pages", cursor)
        # The pages past the unreadable replay are collected in full.
        self.assertEqual(self.rows_held(), 6)
        self.assertEqual(
            self.logged[0],
            "[cpd] replay of page 1 unreadable (HTTP 500 on every attempt); the rows it was "
            "committed with are held, but up to {} rows that shifted onto it since are "
            "missing from this run; continuing at page 2".format(FIXTURE_PAGE_SIZE),
        )

    def test_the_replay_line_does_not_claim_that_nothing_was_lost(self):
        # A page that answers 500 can never have been the page that was committed, so an
        # unreadable replay means the unrenderable record has moved onto it since and was
        # never read. The line said "its rows are already held" until review, 2026-09-24.
        self.start_at_page_one()
        self.collect(
            StubSource(
                {
                    1: [unreadable()],
                    2: [page([source_row(3), source_row(4)], with_next=False, total=4,
                              page_number=2)],
                }
            )
        )
        self.assertIn("missing from this run", self.logged[0])
        self.assertNotIn("its rows are already held", self.logged[0])
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, self.logs())

    def test_the_unreadable_replay_count_survives_later_checkpoints_and_a_resume(self):
        self.start_at_page_one()
        self.collect(
            StubSource(
                {
                    1: [unreadable()],
                    2: [page([source_row(3), source_row(4)], with_next=True, page_number=2)],
                }
            ),
            max_pages=1,
        )
        self.assertEqual(self.cursor()["replay_unreadable"], 1)
        self.collect(
            StubSource(
                {
                    2: [page([source_row(3), source_row(4)], with_next=True, page_number=2)],
                    3: [page([source_row(5), source_row(6)], with_next=False, page_number=3)],
                }
            )
        )
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 3)
        self.assertEqual(cursor["replay_unreadable"], 1)

    def test_a_replay_that_fails_any_other_way_ends_the_run_exactly_as_before(self):
        self.start_at_page_one()
        source = StubSource({1: [flaky(None, 502, None)]})
        with self.assertRaises(RequestFailed):
            self.collect(source)

        run = self.latest_run()
        self.assertEqual((run["status"], run["reason"]), ("failed", "request_failed"))
        # The checkpoint did not move, so the next invocation replays the same page.
        self.assertEqual(json.loads(run["cursor"])["committed_page"], 1)
        self.assertNotIn("replay_unreadable", json.loads(run["cursor"]))
        self.assertEqual(source.slept, [])

    def test_the_replay_is_only_forgiven_once_per_invocation(self):
        # Page 2 is the forward page after the passed-over replay, so it gets the full
        # neighbour-and-recheck treatment rather than being waved through as well.
        self.start_at_page_one()
        source = StubSource(
            {
                1: [unreadable()],
                2: [unreadable()],
                3: [page([source_row(5), source_row(6)], with_next=False, page_number=3)],
            }
        )
        self.collect(source)
        self.assertEqual(source.requested, [1, 2, 3, 2, 3])
        self.assertEqual(source.slept, [UNREADABLE_RECHECK_SECONDS])
        cursor = self.cursor()
        self.assertEqual(cursor["replay_unreadable"], 1)
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]], [2])


class ForwardSkipTests(UnreadablePageTestCase):
    """C2(b) and C2(c). A forward page is never given up on one bad minute."""

    def three_pages(self, middle, third_number=3):
        return StubSource(
            {
                1: [page([source_row(1, tow_date="Jan 5, 2024"),
                          source_row(2, tow_date="Feb 9, 2024")], with_next=True)],
                2: middle,
                3: [page([source_row(5, tow_date="Apr 1, 2024"),
                          source_row(6, tow_date="Apr 2, 2024")],
                         with_next=False, page_number=3)],
            }
        )

    def test_a_page_the_source_will_not_serve_is_skipped_and_recorded(self):
        source = self.three_pages(middle=[unreadable()])
        result = self.collect(source)

        self.assertEqual(result["status"], "complete")
        # Page 2 failed, page 3 was probed as its neighbour, page 2 failed again after the
        # wait, and only then did the loop carry on at page 3 in the ordinary way.
        self.assertEqual(source.requested, [1, 2, 3, 2, 3])
        self.assertEqual(source.slept, [UNREADABLE_RECHECK_SECONDS])

        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 3)
        self.assertEqual(len(cursor["skipped_pages"]), 1)
        skipped = cursor["skipped_pages"][0]
        self.assertEqual(skipped["page"], 2)
        # The frontier as it stood when the page was skipped - page 1's, not page 3's, because
        # a skipped page never advances it.
        self.assertEqual(skipped["after_date"], "2024-02-09")
        self.assertRegex(skipped["at"], AT_FORMAT)
        # Page 3's rows are committed normally and its dates do move the frontier.
        self.assertEqual(cursor["frontier_date"], "2024-04-02")
        self.assertEqual(self.rows_held(), 4)

    def test_the_log_says_plainly_that_rows_are_missing(self):
        self.collect(self.three_pages(middle=[unreadable()]))
        skip_line = [line for line in self.logged if "page 2 skipped" in line]
        self.assertEqual(len(skip_line), 1)
        self.assertIn("page 2 skipped", skip_line[0])
        self.assertIn("up to {} rows".format(FIXTURE_PAGE_SIZE), skip_line[0])
        self.assertIn("missing from this run", skip_line[0])
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, self.logs())

    def test_a_page_that_reads_on_the_recheck_costs_no_rows_and_leaves_no_key(self):
        # The transient 500 the whole recheck exists for: it must never cost a page.
        middle = [unreadable(), page([source_row(3), source_row(4)], with_next=True, page_number=2)]
        source = self.three_pages(middle=middle)
        self.collect(source)

        # The neighbour probe of page 3 is discarded; the loop fetches page 3 again in order.
        self.assertEqual(source.requested, [1, 2, 3, 2, 3])
        cursor = self.cursor()
        self.assertNotIn("skipped_pages", cursor)
        self.assertEqual(cursor["committed_page"], 3)
        self.assertEqual(self.rows_held(), 6)
        self.assertIn("[cpd] page 2 read on the recheck; no rows skipped", self.logged)

    def test_a_neighbour_that_is_no_better_means_the_source_and_not_the_page(self):
        source = StubSource({1: [page([source_row(1), source_row(2)], with_next=True)],
                             2: [unreadable()], 3: [unreadable()]})
        with self.assertRaises(RequestFailed):
            self.collect(source)

        run = self.latest_run()
        self.assertEqual((run["status"], run["reason"]), ("failed", "request_failed"))
        self.assertNotIn("skipped_pages", json.loads(run["cursor"]))
        # Nothing waited a minute to find that out, and the checkpoint stayed at page 1.
        self.assertEqual(source.slept, [])
        self.assertEqual(json.loads(run["cursor"])["committed_page"], 1)

    def test_a_neighbour_carrying_no_rows_is_not_evidence_either(self):
        empty = page([], with_next=False, total=4, page_number=3)
        source = StubSource({1: [page([source_row(1), source_row(2)], with_next=True)],
                             2: [unreadable()], 3: [empty]})
        with self.assertRaises(RequestFailed):
            self.collect(source)
        self.assertNotIn("skipped_pages", self.cursor())
        self.assertEqual(source.slept, [])

    def test_a_neighbour_serving_the_sources_own_error_page_is_not_evidence_either(self):
        source = StubSource({1: [page([source_row(1), source_row(2)], with_next=True)],
                             2: [unreadable()], 3: [ERROR_PAGE]})
        with self.assertRaises(RequestFailed):
            self.collect(source)
        self.assertNotIn("skipped_pages", self.cursor())

    def test_a_forward_page_failing_any_other_way_is_the_ordinary_transient_ending(self):
        source = self.three_pages(middle=[flaky(500, None, 500)])
        with self.assertRaises(RequestFailed):
            self.collect(source)
        run = self.latest_run()
        self.assertEqual((run["status"], run["reason"]), ("failed", "request_failed"))
        self.assertNotIn("skipped_pages", json.loads(run["cursor"]))
        # The neighbour was never probed: this was not one page's fault.
        self.assertEqual(source.requested, [1, 2])

    def test_a_recheck_that_fails_some_other_way_skips_nothing(self):
        source = self.three_pages(middle=[unreadable(), flaky(None, None, None)])
        with self.assertRaises(RequestFailed):
            self.collect(source)
        self.assertNotIn("skipped_pages", self.cursor())

    def test_a_descending_pass_records_its_own_frontier_beside_the_skip(self):
        source = StubSource(
            {
                1: [page([source_row(1, tow_date="Sep 23, 2026"),
                          source_row(2, tow_date="Sep 19, 2026")], with_next=True)],
                2: [unreadable()],
                3: [page([source_row(5, tow_date="Aug 1, 2026"),
                          source_row(6, tow_date="Jul 30, 2026")],
                         with_next=False, page_number=3)],
            }
        )
        self.collect(source, record_type="TOW", sortdir="DESC")
        cursor = self.cursor()
        # A descending frontier is the oldest date reached, and page 1's is what stood when
        # page 2 was skipped.
        self.assertEqual(cursor["skipped_pages"][0]["after_date"], "2026-09-19")
        self.assertEqual(cursor["frontier_date"], "2026-07-30")

    def test_a_skip_in_the_undated_tail_claims_no_date(self):
        # Past the dated range the frontier stays on the last dated day; the page skipped there
        # holds undated records, and naming that day would place them somewhere they are not.
        source = StubSource(
            {
                1: [page([source_row(1, tow_date="Sep 23, 2026"),
                          source_row(2, tow_date="")], with_next=True, total=8)],
                2: [page([source_row(3, tow_date=""), source_row(4, tow_date="")],
                         with_next=True, total=8, page_number=2)],
                3: [unreadable()],
                4: [page([source_row(7, tow_date=""), source_row(8, tow_date="")],
                         with_next=False, total=8, page_number=4)],
            }
        )
        self.collect(source)
        cursor = self.cursor()
        self.assertEqual(cursor["frontier_date"], "2026-09-23")
        self.assertEqual(cursor["skipped_pages"][0]["page"], 3)
        self.assertIsNone(cursor["skipped_pages"][0]["after_date"])


class SkipBookkeepingTests(UnreadablePageTestCase):
    """C2(c) carried forward, C2(d) bounded, C2(e) unchanged where nothing was skipped."""

    def skip_page_two(self, max_pages=8):
        source = StubSource(
            {
                1: [page([source_row(1), source_row(2)], with_next=True, total=8)],
                2: [unreadable()],
                3: [page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)],
                4: [page([source_row(7), source_row(8)], with_next=False, total=8, page_number=4)],
            }
        )
        return self.collect(source, max_pages=max_pages)

    def test_a_skip_is_carried_forward_by_every_later_checkpoint(self):
        self.skip_page_two()
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 4)
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]], [2])

    def test_a_skip_survives_a_resume_in_a_later_invocation(self):
        self.skip_page_two(max_pages=2)  # pages 1 and 3, with page 2 skipped
        self.assertEqual(self.cursor()["committed_page"], 3)
        self.collect(
            StubSource(
                {
                    3: [page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)],
                    4: [page([source_row(7), source_row(8)], with_next=False, total=8, page_number=4)],
                }
            )
        )
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 4)
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]], [2])

    def test_an_untroubled_run_writes_exactly_the_cursor_it_always_did(self):
        self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=False, total=2)]})
        )
        self.assertEqual(sorted(self.cursor()), ORDINARY_CURSOR_KEYS)

    def test_a_legacy_cursor_resumes_unchanged_when_nothing_is_unreadable(self):
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True)]}), max_pages=1
        )["run_id"]
        # Exactly the cursor the live blank traversal carries: a page number and nothing else.
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?",
            (json.dumps({"committed_page": 1}), run_id),
        )
        resumed = self.collect(
            StubSource(
                {
                    1: [page([source_row(1), source_row(2)], with_next=True)],
                    2: [page([source_row(3), source_row(4)], with_next=False, total=4,
                              page_number=2)],
                }
            )
        )
        self.assertEqual(resumed["run_id"], run_id)
        cursor = self.cursor()
        self.assertEqual(sorted(cursor), ORDINARY_CURSOR_KEYS)
        self.assertEqual(cursor["committed_page"], 2)
        self.assertEqual(cursor["counted_from_page"], 2)

    def test_a_legacy_cursor_whose_replay_is_unreadable_still_resumes(self):
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True)]}), max_pages=1
        )["run_id"]
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?",
            (json.dumps({"committed_page": 1}), run_id),
        )
        self.collect(
            StubSource(
                {
                    1: [unreadable()],
                    2: [page([source_row(3), source_row(4)], with_next=False, total=4,
                              page_number=2)],
                }
            )
        )
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 2)
        self.assertEqual(cursor["replay_unreadable"], 1)
        # The replay is never counted, so counting starts at the first forward page either way.
        self.assertEqual(cursor["counted_from_page"], 2)

    def test_the_bound_stops_the_run_rather_than_skipping_an_eleventh_page(self):
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True, total=8)]}),
            max_pages=1,
        )["run_id"]
        already = [
            {"page": number, "after_date": "2026-08-03", "at": "2026-09-24T10:00:00Z"}
            for number in range(100, 100 + MAX_SKIPPED_PAGES)
        ]
        cursor = json.loads(
            self.conn.execute(
                "SELECT cursor FROM import_runs WHERE id = ?", (run_id,)
            ).fetchone()["cursor"]
        )
        cursor["skipped_pages"] = already
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?", (json.dumps(cursor), run_id)
        )

        source = StubSource(
            {
                1: [page([source_row(1), source_row(2)], with_next=True, total=8)],
                2: [unreadable()],
                3: [page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)],
            }
        )
        with self.assertRaises(TransientSourceFault):
            self.collect(source)

        run = self.latest_run()
        self.assertEqual((run["status"], run["reason"]), ("failed", "source_fault"))
        stored = json.loads(run["cursor"])["skipped_pages"]
        # The eleventh page was not skipped, and the checkpoint did not move past it.
        self.assertEqual(len(stored), MAX_SKIPPED_PAGES)
        self.assertEqual(json.loads(run["cursor"])["committed_page"], 1)


class EndOfRunRecordTests(UnreadablePageTestCase):
    """A checkpoint is not the only way the record of a hole has to survive.

    Found in review on 2026-09-24, before any of this was deployed: a skip and an unreadable
    replay lived in memory until the next ``commit_page`` carried them into the cursor, so a
    run that finished without another committed page - the page after the skip came back
    empty, or it was the last page - dropped the record on the floor. A complete run is never
    resumed, so nothing would ever have said those rows are missing, and `coveredTypes` would
    have called the scope covered.
    """

    def test_a_skip_is_recorded_when_the_next_page_ends_the_traversal(self):
        source = StubSource(
            {
                1: [page([source_row(1), source_row(2)], with_next=True, total=8)],
                2: [unreadable()],
                # Readable with rows when probed as page 2's neighbour, and empty a minute
                # later when the loop reaches it: the tail was released while we waited.
                3: [
                    page([source_row(5), source_row(6)], with_next=False, total=6, page_number=3),
                    page([], with_next=False, total=4, page_number=3),
                ],
            }
        )
        result = self.collect(source)

        self.assertEqual((result["status"], result["reason"]), ("complete", "traversal_complete"))
        cursor = self.cursor()
        # Page 1 is still the last page committed; the skip has no later checkpoint to ride on.
        self.assertEqual(cursor["committed_page"], 1)
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]], [2])
        self.assertEqual(cursor["skipped_pages"][0]["after_date"], "2024-01-05")

    def test_an_unreadable_replay_is_recorded_when_the_next_page_ends_the_traversal(self):
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True)]}), max_pages=1
        )["run_id"]
        resumed = self.collect(
            StubSource({1: [unreadable()], 2: [page([], with_next=False, total=2, page_number=2)]})
        )

        self.assertEqual(resumed["run_id"], run_id)
        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(self.cursor()["replay_unreadable"], 1)

    def test_a_run_that_committed_nothing_at_all_still_records_its_skip(self):
        # The whole run is one skipped page and the empty page behind it.
        source = StubSource(
            {
                1: [unreadable()],
                2: [
                    page([source_row(3), source_row(4)], with_next=False, total=4, page_number=2),
                    page([], with_next=False, total=2, page_number=2),
                ],
            }
        )
        result = self.collect(source)

        self.assertEqual(result["status"], "complete")
        self.assertEqual([entry["page"] for entry in self.cursor()["skipped_pages"]], [1])

    def test_an_untroubled_completion_still_writes_exactly_the_cursor_it_always_did(self):
        self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=False, total=2)]})
        )
        self.assertEqual(sorted(self.cursor()), ORDINARY_CURSOR_KEYS)

    def test_an_interrupted_run_leaves_the_page_to_be_met_again_instead_of_double_counting(self):
        # A partial run keeps its checkpoint before the skipped page, so the next invocation
        # fetches that page again and records the skip then - or collects it, if the source
        # has recovered. Writing the skip now would count the same page twice, or claim a
        # loss that the resume went on to disprove.
        asked = []

        def should_stop():
            # False for page 1 and for the page that is skipped; true once the loop reaches
            # the page after it.
            asked.append(1)
            return len(asked) > 2

        source = StubSource(
            {
                1: [page([source_row(1), source_row(2)], with_next=True, total=8)],
                2: [unreadable()],
                3: [page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)],
            }
        )
        result = self.collect(source, should_stop=should_stop)

        self.assertEqual((result["status"], result["reason"]), ("partial", "interrupted"))
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 1)
        self.assertNotIn("skipped_pages", cursor)


class TraverseReportingTests(unittest.TestCase):
    """C3. The supervisor needs no new policy - a skip advances the page - but it must say so."""

    def state(self, **overrides):
        fields = {
            "run_id": "synthetic-run", "status": "running", "reason": None,
            "pages_committed": 400, "rows_seen": 8000, "committed_page": 400,
            "frontier_date": "2026-08-03", "last_page_rows": 20, "last_page_dated_rows": 20,
            "repeats": 12, "already_held": 3, "skipped_pages": 0, "replay_unreadable": None,
            "cpd_rows": 8000, "oldest": "1991-08-29", "newest": "2026-09-20",
        }
        fields.update(overrides)
        return fields

    def test_the_count_is_read_from_the_cursor_and_never_the_pages_themselves(self):
        self.assertEqual(skipped_page_count([{"page": 386}, {"page": 2502}]), 2)
        self.assertEqual(skipped_page_count(None), 0)
        self.assertEqual(skipped_page_count("386"), 0)
        self.assertEqual(skipped_page_count([]), 0)

    def test_the_progress_line_reports_both_counts_when_there_are_any(self):
        line = progress_line(7, 0, self.state(skipped_pages=2, replay_unreadable=1), 3.5, 9.0)
        self.assertIn("skipped_pages=2", line)
        self.assertIn("replay_unreadable=1", line)

    def test_an_untroubled_chunk_keeps_the_line_it_always_had(self):
        line = progress_line(7, 0, self.state(), 3.5, 9.0)
        self.assertNotIn("skipped", line)
        self.assertNotIn("replay_unreadable", line)

    def test_the_line_carries_no_record_field_and_no_page_the_skip_names(self):
        line = progress_line(7, 0, self.state(skipped_pages=2, replay_unreadable=1), 3.5, 9.0)
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, line)
        # Aggregate counts only: the skipped page numbers are not in the state at all.
        self.assertNotIn("386", line)


if __name__ == "__main__":
    unittest.main()
