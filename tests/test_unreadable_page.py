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
    MIN_SKIP_ALLOWANCE,
    NO_RESULTS_MARKER,
    PAGES_PER_ALLOWED_SKIP,
    SKIP_WINDOW_PAGES,
    UNREADABLE_RECHECK_SECONDS,
    TransientSourceFault,
    import_cpd,
    parse_skipped_pages,
    recent_skips,
    skip_allowance,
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


def skip_entries(pages):
    """Cursor entries for the given page numbers, in the shape the collector records."""
    return [
        {"page": number, "after_date": "2026-08-03", "at": "2026-09-24T10:00:00Z"}
        for number in pages
    ]


# Where the TOW DESC pass (run 61e59c40, 2,883 pages) actually skipped on 2026-09-24. Page
# numbers only - no rows, and nothing here came from the source. The densest 200 pages of it,
# 1158-1357, held five of the ten.
TOW_PASS_SKIP_PAGES = (461, 611, 874, 1058, 1118, 1180, 1284, 1309, 1323, 1357)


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


class SkipWindowTests(unittest.TestCase):
    """The local rate, read from the page numbers the cursor already carries.

    The whole-run allowance is an average since page 1, so a run deep in the listing carries
    allowance it has not spent. This is what stops a burst spending it all at once: at most
    MIN_SKIP_ALLOWANCE skips in any SKIP_WINDOW_PAGES consecutive pages.
    """

    def test_only_the_skips_inside_the_window_are_counted(self):
        entries = skip_entries([100, 900, 950, 1000])
        self.assertEqual(recent_skips(entries, 1001), 3)
        self.assertEqual(recent_skips(entries, 5000), 0)
        self.assertEqual(recent_skips([], 1001), 0)

    def test_the_edge_of_the_window_is_the_window_itself(self):
        one = skip_entries([1000])
        self.assertEqual(recent_skips(one, 1000 + SKIP_WINDOW_PAGES - 1), 1)
        self.assertEqual(recent_skips(one, 1000 + SKIP_WINDOW_PAGES), 0)
        self.assertEqual(recent_skips(one, 1000), 1)

    def test_the_window_is_two_hundred_pages(self):
        # The constant itself, in the literal numbers the comment, the docs and the fault
        # message all promise. The edge test above moves with SKIP_WINDOW_PAGES, so it holds
        # for 199 or 211 as well; this pins the width a changed window has to be changed past.
        self.assertEqual(SKIP_WINDOW_PAGES, 200)
        one = skip_entries([1000])
        self.assertEqual(recent_skips(one, 1199), 1)
        self.assertEqual(recent_skips(one, 1200), 0)

    def test_a_skip_recorded_at_or_beyond_the_page_counts_too(self):
        # The collector's own checkpoints never hold such an entry: a skip is written on the
        # checkpoint of a later committed page, or at the end of a complete run, which is never
        # resumed. Counted anyway, so a legacy or hand-edited cursor cannot walk the bound.
        self.assertEqual(recent_skips(skip_entries([1400]), 1000), 1)

    def test_an_entry_without_a_page_number_is_ignored(self):
        junk = [{"at": "2026-09-24T10:00:00Z"}, {"page": "1000"}, {"page": True}, 7, None]
        self.assertEqual(recent_skips(junk, 1001), 0)
        self.assertEqual(recent_skips(None, 1001), 0)
        self.assertEqual(recent_skips(junk + skip_entries([1000]), 1001), 1)
        # bool is an int in Python, so the True page is read from a page the window reaches -
        # True is page 1, which is 99 pages back from page 100 and inside the window. Read at
        # page 1001 it is out of range anyway, and the exclusion would not be under test.
        self.assertEqual(recent_skips(junk, 100), 0)

    def test_the_tow_passes_own_skips_sit_inside_both_bounds(self):
        # Stepping through the ten pages run 61e59c40 actually skipped: at each one, what it
        # had already skipped is inside the window and inside the allowance, so neither bound
        # would have stopped the pass that produced this evidence.
        for index, page_number in enumerate(TOW_PASS_SKIP_PAGES):
            already = skip_entries(TOW_PASS_SKIP_PAGES[:index])
            self.assertLess(recent_skips(already, page_number), MIN_SKIP_ALLOWANCE)
            self.assertLess(len(already), skip_allowance(page_number))
        # Its densest 200 pages, 1158-1357, held five of the ten - half the window's budget.
        self.assertEqual(recent_skips(skip_entries(TOW_PASS_SKIP_PAGES), 1357), 5)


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
    """C2(c) carried forward, C2(d) bounded by both the depth-scaled allowance and the
    200-page window, C2(e) unchanged where nothing was skipped."""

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

    def seed_skips(self, run_id, count, first_page=100, step=1):
        """Puts `count` prior skips into the run's cursor, as a resumed run would carry them."""
        return self.seed_skip_pages(
            run_id, range(first_page, first_page + count * step, step)
        )

    def seed_skip_pages(self, run_id, pages):
        """The same, from an explicit list of page numbers - the shape of a real run's skips."""
        cursor = json.loads(
            self.conn.execute(
                "SELECT cursor FROM import_runs WHERE id = ?", (run_id,)
            ).fetchone()["cursor"]
        )
        cursor["skipped_pages"] = skip_entries(pages)
        return cursor

    def store_cursor(self, run_id, cursor):
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?", (json.dumps(cursor), run_id)
        )

    def test_the_allowance_is_ten_until_depth_earns_more(self):
        # One per PAGES_PER_ALLOWED_SKIP pages, never fewer than MIN_SKIP_ALLOWANCE. At the
        # ~8,000-page depth the blank ascending pass is heading for, that is dozens, not ten.
        self.assertEqual(skip_allowance(1), MIN_SKIP_ALLOWANCE)
        self.assertEqual(skip_allowance(549), 10)
        self.assertEqual(skip_allowance(550), 11)
        self.assertEqual(skip_allowance(4436), 88)
        self.assertEqual(skip_allowance(PAGES_PER_ALLOWED_SKIP * 30), 30)

    def test_at_shallow_depth_the_eleventh_page_stops_the_run(self):
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True, total=8)]}),
            max_pages=1,
        )["run_id"]
        self.store_cursor(run_id, self.seed_skips(run_id, MIN_SKIP_ALLOWANCE))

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
        self.assertEqual(len(stored), MIN_SKIP_ALLOWANCE)
        self.assertEqual(json.loads(run["cursor"])["committed_page"], 1)

    def resumed_at(self, committed_page, skip_pages):
        """A run resumed at `committed_page`, carrying skips at exactly `skip_pages`."""
        run_id = self.collect(
            StubSource({1: [page([source_row(1), source_row(2)], with_next=True, total=8)]}),
            max_pages=1,
        )["run_id"]
        cursor = self.seed_skip_pages(run_id, skip_pages)
        cursor["committed_page"] = committed_page
        self.store_cursor(run_id, cursor)
        return run_id

    def deep_run(self, prior_skips):
        """A run resumed at page 1000, carrying `prior_skips` skips - allowance there is 20.

        The skips are spread one per 50 pages below the checkpoint, which is the shape a run
        that reached page 1000 at the observed rate would have. Seeding them at consecutive
        pages 1000-1019 would be a run no source could produce, and one the window refuses
        outright, so it would exercise the window rather than the allowance these tests are for.
        """
        return self.resumed_at(1000, range(25, 25 + prior_skips * 50, 50))

    def deep_source(self, committed=1000):
        # Replay `committed` reads; the next page is unreadable with the one behind it reading;
        # that one commits; then the same shape again two pages on.
        deep = 100000
        return StubSource(
            {
                committed: [page([source_row(1), source_row(2)], with_next=True, total=deep,
                                 page_number=committed)],
                committed + 1: [unreadable()],
                committed + 2: [page([source_row(5), source_row(6)], with_next=True, total=deep,
                                     page_number=committed + 2)],
                committed + 3: [unreadable()],
                committed + 4: [page([source_row(7), source_row(8)], with_next=True, total=deep,
                                     page_number=committed + 4)],
            }
        )

    def test_depth_buys_more_than_ten_skips(self):
        # Nineteen already skipped, and page 1001's allowance is 20, so the twentieth is taken
        # and the run goes on - where a flat ten would have ended it, as the TOW pass used one
        # up by page 1357 on 2026-09-24 and then stalled at five more points.
        self.deep_run(19)
        self.assertEqual(skip_allowance(1001), 20)
        result = self.collect(self.deep_source(), max_pages=2)

        self.assertEqual(result["status"], "partial")
        cursor = self.cursor()
        self.assertEqual(len(cursor["skipped_pages"]), 20)
        self.assertEqual(cursor["skipped_pages"][-1]["page"], 1001)
        self.assertEqual(cursor["committed_page"], 1002)

    def test_the_page_past_the_deeper_allowance_still_stops_the_run(self):
        # Twenty skips already, so page 1001 is one too many even at this depth.
        self.deep_run(20)
        with self.assertRaises(TransientSourceFault) as caught:
            self.collect(self.deep_source())

        # The message names the count, the page and the allowance the operator is up against.
        message = str(caught.exception)
        self.assertIn("20 results pages", message)
        self.assertIn("page 1001", message)
        self.assertIn("allowance", message)

        run = self.latest_run()
        self.assertEqual((run["status"], run["reason"]), ("failed", "source_fault"))
        cursor = json.loads(run["cursor"])
        self.assertEqual(len(cursor["skipped_pages"]), 20)
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]][-1], 975)
        self.assertEqual(cursor["committed_page"], 1000)

    def test_ten_skips_in_one_window_stop_a_run_whose_allowance_is_ample(self):
        # Depth has bought this run 100 skips and it has made ten, so the allowance is nowhere
        # near spent - but all ten are inside the last 200 pages. That is the burst the
        # allowance cannot see: unchecked it could cost about 88 pages where the ascending
        # pass sits. The window stops it at a 5% local rate instead.
        recent = list(range(4810, 5010, 20))
        run_id = self.resumed_at(5000, recent)
        self.assertEqual(skip_allowance(5001), 100)
        self.assertEqual(recent_skips(skip_entries(recent), 5001), MIN_SKIP_ALLOWANCE)

        with self.assertRaises(TransientSourceFault) as caught:
            self.collect(self.deep_source(committed=5000))

        # The message names the window and its numbers, not the allowance it is nowhere near.
        message = str(caught.exception)
        self.assertIn("within the last {} pages".format(SKIP_WINDOW_PAGES), message)
        self.assertIn("at page 5001", message)
        self.assertIn("10 results pages", message)
        self.assertNotIn("allowance", message)

        run = self.latest_run()
        self.assertEqual(run["id"], run_id)
        self.assertEqual((run["status"], run["reason"]), ("failed", "source_fault"))
        cursor = json.loads(run["cursor"])
        # Nothing was skipped, the record of what was is intact, and the checkpoint stands.
        self.assertEqual([entry["page"] for entry in cursor["skipped_pages"]], recent)
        self.assertEqual(cursor["committed_page"], 5000)

    def test_the_same_run_takes_the_skip_when_only_nine_are_recent(self):
        # One of the ten sits 211 pages back, outside the window, so nine are recent and page
        # 5001 is inside both bounds. The run skips it and carries on, as the TOW pass's own
        # spacing would have (its densest 200 pages held five).
        spread = [4790] + list(range(4830, 5010, 20))
        self.resumed_at(5000, spread)
        self.assertEqual(recent_skips(skip_entries(spread), 5001), MIN_SKIP_ALLOWANCE - 1)

        result = self.collect(self.deep_source(committed=5000), max_pages=2)

        self.assertEqual(result["status"], "partial")
        cursor = self.cursor()
        self.assertEqual(len(cursor["skipped_pages"]), len(spread) + 1)
        self.assertEqual(cursor["skipped_pages"][-1]["page"], 5001)
        self.assertEqual(cursor["committed_page"], 5002)

    def test_an_unreadable_replay_is_not_spent_against_the_allowance(self):
        # An unreadable replay is a loss of its own - the rows it was committed with are held,
        # but whatever shifted onto the page since is not - and it is counted in
        # replay_unreadable. What it must never do is buy down the forward allowance, so this
        # puts the run one skip below its allowance and then makes it spend both on one page:
        # the replay of 1000, and a forward skip of 1001 that only fits if the replay was not
        # counted. Review, 2026-09-24: page 1001 must be unreadable for that - let it read and
        # no forward page reaches the allowance check, so counting the replay there would pass.
        run_id = self.deep_run(19)
        deep = 100000
        source = StubSource(
            {
                1000: [unreadable()],
                1001: [unreadable()],
                1002: [page([source_row(1), source_row(2)], with_next=True, total=deep,
                            page_number=1002)],
            }
        )
        result = self.collect(source, max_pages=1)

        self.assertEqual(result["run_id"], run_id)
        self.assertEqual(result["status"], "partial")
        cursor = self.cursor()
        self.assertEqual(cursor["replay_unreadable"], 1)
        # Twenty, not nineteen-plus-a-replay: page 1001's allowance is 20 and the replay took
        # none of it, so the forward skip still fit and the run carried on to commit 1002.
        self.assertEqual(skip_allowance(1001), 20)
        self.assertEqual(len(cursor["skipped_pages"]), 20)
        self.assertEqual(cursor["skipped_pages"][-1]["page"], 1001)
        self.assertEqual(cursor["committed_page"], 1002)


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
        # Against the allowance at the next page this chunk will fetch, so the operator can
        # see the headroom rather than guess at it. Replays are not counted against it.
        self.assertIn("skipped_pages=2/{}".format(skip_allowance(401)), line)
        self.assertIn("replay_unreadable=1", line)

    def test_the_allowance_in_the_line_grows_with_the_page_reached(self):
        deep = self.state(committed_page=4435, skipped_pages=14)
        self.assertIn("skipped_pages=14/88", progress_line(7, 0, deep, 3.5, 9.0))

    def test_a_run_with_no_known_page_reports_the_bare_count(self):
        # A legacy cursor holds no committed_page, so there is no depth to scale by.
        unknown = self.state(committed_page=None, skipped_pages=2)
        self.assertIn("skipped_pages=2 ", progress_line(7, 0, unknown, 3.5, 9.0))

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
