"""What the private Find My Car cursor records beyond its page number.

A multi-day offset traversal has to be able to answer three questions from its own checkpoint:
how far into the archive it has got, whether the source has stopped dating its rows, and how
many rows it is being served twice. All three are written per committed page, in the same
transaction as the page, and none of them is ever published as such.

No network is used. Every identifier, plate and address below is invented, and `PAGE_SIZE` is
patched so a two-row fixture is a full page.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID
from ingestion.cpd import (
    EXPECTED_HEADERS,
    FIELD_NAMES,
    NO_RESULTS_MARKER,
    TransientSourceFault,
    advance_frontier,
    dated_row_count,
    import_cpd,
    query_signature,
    to_record,
)
from ingestion.db import connect, ensure_salt, upsert_event
from ingestion.http_client import Response
from ingestion.normalize import public_id

FIXTURE_PAGE_SIZE = 2


class FakeClock:
    """A controllable stand-in for ``db.utcnow()``, at the one-second resolution it stores.

    Runs that follow one another are minutes or hours apart in life and microseconds apart in
    a test, which would record every run at the same instant and make "who wrote this row
    first" unanswerable for reasons no live traversal has. Time moves only when a test says
    so.
    """

    def __init__(self):
        self.minutes = 0

    def __call__(self):
        return "2026-09-24T{:02d}:{:02d}:00Z".format(self.minutes // 60, self.minutes % 60)

    def tick(self, minutes=1):
        self.minutes += minutes

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

# Cells carry the classes the parser cross-checks; the column order is the verified one.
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

# Both far past the Chicago date the collector compares against, so the normalizer rejects
# them as future exactly as it does the real source's 2091/2093 rows.
FUTURE_DATE = "Dec 31, 2093"

# What the source serves instead of a results page when its listing is being rebuilt: results
# chrome, no table, and its own error text. The collector reads it as a transient fault.
ERROR_PAGE = "<html><body><h2>Error: {}</h2></body></html>".format(NO_RESULTS_MARKER)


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
    """Renders the same row as HTML, so a fixture row and its record cannot drift apart."""
    cells = "".join(
        '<td class="{}">{}</td>'.format(CELL_CLASSES[name], fields[name])
        if name in CELL_CLASSES
        else "<td>{}</td>".format(fields[name])
        for name in FIELD_NAMES
    )
    return "<tr>{}</tr>".format(cells)


def page(rows, with_next, total=4, page_number=1):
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


class StubClient:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        item = self.payloads.pop(0)
        if isinstance(item, BaseException):
            raise item
        return Response(200, item, url)


class FrontierFunctionTests(unittest.TestCase):
    """The frontier rule on its own, without a database."""

    def test_an_ascending_frontier_takes_the_newest_date_and_never_regresses(self):
        self.assertEqual(advance_frontier(None, ["2024-01-05", "2024-03-09"], "ASC"), "2024-03-09")
        self.assertEqual(advance_frontier("2024-03-09", ["2023-01-01"], "ASC"), "2024-03-09")

    def test_a_descending_frontier_takes_the_oldest_date_and_never_regresses(self):
        self.assertEqual(advance_frontier(None, ["2024-01-05", "2024-03-09"], "DESC"), "2024-01-05")
        self.assertEqual(advance_frontier("2024-01-05", ["2025-06-01"], "DESC"), "2024-01-05")

    def test_a_page_without_an_accepted_date_leaves_the_frontier_where_it_was(self):
        self.assertIsNone(advance_frontier(None, [None, None], "ASC"))
        self.assertEqual(advance_frontier("2024-03-09", [None], "ASC"), "2024-03-09")

    def test_dated_rows_are_counted_from_the_source_column(self):
        rows = [source_row(1), source_row(2, tow_date=""), source_row(3, tow_date=FUTURE_DATE)]
        # The future-dated row is dated as far as the source is concerned; only the event date
        # policy rejects it.
        self.assertEqual(dated_row_count(rows), 2)
        self.assertEqual(dated_row_count([]), 0)


class CursorTestCase(unittest.TestCase):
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

    def collect(self, payloads, **kwargs):
        options = {"max_pages": 5, "log": self.logged.append, "sortdir": "ASC"}
        options.update(kwargs)
        return import_cpd(self.conn, StubClient(payloads), **options)

    def cursor(self, run_id=None):
        if run_id is None:
            row = self.conn.execute(
                "SELECT cursor FROM import_runs WHERE source_id = ? "
                "ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (CPD_SOURCE_ID,),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT cursor FROM import_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return json.loads(row["cursor"])

    def preload(self, rows, seen_at):
        """Rows already in the table before the run under test starts."""
        salt = ensure_salt(self.conn)
        for fields in rows:
            record = to_record(fields)
            upsert_event(
                self.conn,
                record,
                public_id(salt, record.source_id, record.source_row_key),
                False,
                seen_at=seen_at,
            )


class FrontierCursorTests(CursorTestCase):
    def test_the_frontier_is_established_from_the_first_dated_page(self):
        first = page(
            [source_row(1, tow_date="Jan 5, 2024"), source_row(2, tow_date="Mar 9, 2024")],
            with_next=True,
        )
        self.collect([first], max_pages=1)
        cursor = self.cursor()
        self.assertEqual(cursor["frontier_date"], "2024-03-09")
        self.assertEqual(cursor["committed_page"], 1)

    def test_an_ascending_frontier_advances_across_pages_and_never_regresses(self):
        first = page([source_row(1, tow_date="Jan 5, 2024"), source_row(2, tow_date="Mar 9, 2024")], with_next=True)
        # The source reorders under a live traversal and serves older rows on the next page.
        second = page(
            [source_row(3, tow_date="Feb 1, 2023"), source_row(4, tow_date="Feb 2, 2023")],
            with_next=False,
            page_number=2,
        )
        self.collect([first, second])
        self.assertEqual(self.cursor()["frontier_date"], "2024-03-09")

    def test_a_descending_run_keeps_the_oldest_date_it_has_seen(self):
        first = page([source_row(1, tow_date="Mar 9, 2024"), source_row(2, tow_date="Jan 5, 2024")], with_next=True)
        second = page(
            [source_row(3, tow_date="Jun 1, 2024"), source_row(4, tow_date="Dec 2, 2023")],
            with_next=False,
            page_number=2,
        )
        self.collect([first, second], sortdir="DESC")
        self.assertEqual(self.cursor()["frontier_date"], "2023-12-02")

    def test_a_future_dated_row_never_moves_the_frontier(self):
        first = page(
            [source_row(1, tow_date="Jan 5, 2024"), source_row(2, tow_date=FUTURE_DATE)],
            with_next=False,
            total=2,
        )
        self.collect([first])
        cursor = self.cursor()
        # The 2093 row was collected and counted as dated, but it is not evidence that the
        # traversal reached 2093.
        self.assertEqual(cursor["frontier_date"], "2024-01-05")
        self.assertEqual(cursor["last_page_dated_rows"], 2)

    def test_an_entirely_undated_page_leaves_the_frontier_and_reports_the_boundary(self):
        first = page([source_row(1, tow_date="Jan 5, 2024"), source_row(2)], with_next=True)
        undated = page(
            [source_row(3, tow_date=""), source_row(4, tow_date="")],
            with_next=False,
            page_number=2,
        )
        self.collect([first, undated])
        cursor = self.cursor()
        self.assertEqual(cursor["frontier_date"], "2024-01-05")
        self.assertEqual(cursor["last_page_rows"], 2)
        self.assertEqual(cursor["last_page_dated_rows"], 0)

    def test_page_row_counts_describe_the_page_just_committed(self):
        mixed = page([source_row(1, tow_date="Jan 5, 2024"), source_row(2, tow_date="")], with_next=False, total=2)
        self.collect([mixed])
        cursor = self.cursor()
        self.assertEqual(cursor["last_page_rows"], 2)
        self.assertEqual(cursor["last_page_dated_rows"], 1)


class RepeatCounterTests(CursorTestCase):
    def test_a_row_this_run_already_committed_counts_as_a_repeat(self):
        first = page([source_row(1), source_row(2)], with_next=True)
        # Offset pagination over a live table serves row 2 again one page later.
        second = page([source_row(2), source_row(3)], with_next=False, page_number=2)
        self.collect([first, second])
        cursor = self.cursor()
        self.assertEqual(cursor["repeats"], 1)
        self.assertEqual(cursor["already_held"], 0)
        self.assertEqual(cursor["counted_from_page"], 1)

    def test_a_row_held_before_this_run_started_is_not_a_repeat(self):
        self.preload([source_row(1)], seen_at="2026-01-01T00:00:00Z")
        first = page([source_row(1), source_row(2)], with_next=False, total=2)
        self.collect([first])
        cursor = self.cursor()
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(cursor["repeats"], 0)

    def test_the_two_counters_are_kept_apart_on_the_same_page(self):
        self.preload([source_row(1)], seen_at="2026-01-01T00:00:00Z")
        first = page([source_row(1), source_row(2)], with_next=True)
        second = page([source_row(2), source_row(3)], with_next=False, page_number=2)
        self.collect([first, second])
        cursor = self.cursor()
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(cursor["repeats"], 1)

    def test_the_counters_accumulate_across_pages_and_the_log_reports_each_page(self):
        first = page([source_row(1), source_row(2)], with_next=True)
        second = page([source_row(2), source_row(3)], with_next=True, total=6, page_number=2)
        third = page([source_row(3), source_row(4)], with_next=False, total=6, page_number=3)
        self.collect([first, second, third])
        self.assertEqual(self.cursor()["repeats"], 2)
        self.assertEqual(
            self.logged,
            [
                "[cpd] committed page 1 (2 rows, 0 repeats, 0 already held)",
                "[cpd] committed page 2 (2 rows, 1 repeats, 0 already held)",
                "[cpd] committed page 3 (2 rows, 1 repeats, 0 already held)",
            ],
        )

    def test_the_deliberately_replayed_page_is_excluded_from_the_counters(self):
        first = page([source_row(1), source_row(2)], with_next=True)
        second = page([source_row(3), source_row(4)], with_next=False, page_number=2)
        run_id = self.collect([first], max_pages=1)["run_id"]
        self.logged = []

        resumed = self.collect([first, second])
        self.assertEqual(resumed["run_id"], run_id)
        cursor = self.cursor()
        # Page 1 was refetched because this collector asked for it again; its two rows are not
        # the source re-serving anything.
        self.assertEqual(cursor["repeats"], 0)
        self.assertEqual(cursor["already_held"], 0)
        self.assertEqual(self.logged[0], "[cpd] replayed page 1 (2 rows)")
        self.assertEqual(self.logged[1], "[cpd] committed page 2 (2 rows, 0 repeats, 0 already held)")

    def test_rows_of_a_typed_sample_that_predates_this_run_count_as_already_held(self):
        sample = page([source_row(1), source_row(2)], with_next=False, total=2)
        self.collect([sample], record_type="TOW", sortdir="DESC")
        self.conn.execute("UPDATE events SET first_seen_at = '2026-01-01T00:00:00Z'")

        broad = page([source_row(1), source_row(3)], with_next=False, total=2)
        self.collect([broad])
        cursor = self.cursor()
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(cursor["repeats"], 0)


class InterleavedScopeCounterTests(CursorTestCase):
    """A typed pass running between two chunks of the blank traversal.

    This is the workflow resume-by-scope exists for, and nothing here backdates a row: the
    typed pass really runs after the blank run started, which is precisely when "first seen
    since this run started" stops meaning "this run wrote it". Getting it wrong is not a
    rounding error - a TOW pass writes tens of thousands of rows the blank traversal has yet
    to reach, against the ~1,300 genuine re-serves measured over its first 3,400 pages.
    """

    def setUp(self):
        super().setUp()
        self.clock = FakeClock()
        patcher = mock.patch("ingestion.db.utcnow", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def blank_chunk_one(self):
        """Pages 1-2 of the blank ascending traversal, stopped by its page budget."""
        first = page([source_row(1), source_row(2)], with_next=True, total=6)
        second = page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)
        return self.collect([first, second], max_pages=2)

    def test_rows_a_typed_pass_wrote_between_two_chunks_are_not_re_served_rows(self):
        blank = self.blank_chunk_one()
        self.clock.tick()
        self.collect(
            [page([source_row(9)], with_next=False, total=1)],
            record_type="TOW",
            sortdir="DESC",
        )
        self.clock.tick()

        # The blank run resumes: it replays page 2, and its next forward page carries one row
        # the source re-served (3, which this run committed on page 2) and one the typed pass
        # wrote while this run was dormant (9, which it has never been served).
        replayed = page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)
        forward = page([source_row(3), source_row(9)], with_next=False, total=6, page_number=3)
        self.logged = []
        resumed = self.collect([replayed, forward])

        self.assertEqual(resumed["run_id"], blank["run_id"])
        cursor = self.cursor(blank["run_id"])
        self.assertEqual(cursor["repeats"], 1)
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(
            self.logged[-1], "[cpd] committed page 3 (2 rows, 1 repeats, 1 already held)"
        )

    def test_the_dormant_stretch_is_recorded_only_when_something_else_ran_in_it(self):
        blank = self.blank_chunk_one()
        self.assertNotIn("dormant_gaps", self.cursor(blank["run_id"]))
        # A resume with nothing in between leaves the cursor the shape the live run carries.
        self.clock.tick()
        self.collect(
            [page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)],
            max_pages=1,
        )
        self.assertNotIn("dormant_gaps", self.cursor(blank["run_id"]))

        self.clock.tick()
        self.collect(
            [page([source_row(9)], with_next=False, total=1)],
            record_type="TOW",
            sortdir="DESC",
        )
        self.clock.tick()
        self.collect(
            [page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)],
            max_pages=1,
        )
        gaps = self.cursor(blank["run_id"])["dormant_gaps"]
        self.assertEqual(len(gaps), 1)
        # The stretch runs from this run's last sign of life to the moment it was resumed.
        self.assertEqual(gaps[0], ["2026-09-24T00:01:00Z", "2026-09-24T00:03:00Z"])

    def raw_cursor(self, run_id):
        """The stored cursor as text, so "unchanged" can mean byte for byte."""
        return self.conn.execute(
            "SELECT cursor FROM import_runs WHERE id = ?", (run_id,)
        ).fetchone()["cursor"]

    def status_of(self, run_id):
        row = self.conn.execute(
            "SELECT status, reason FROM import_runs WHERE id = ?", (run_id,)
        ).fetchone()
        return row["status"], row["reason"]

    def test_the_gap_is_stored_by_the_resume_that_fails_before_committing_a_page(self):
        # The live loss of 2026-09-25: the chunk that resumed replayed its last committed
        # page, met the source's own "No Results Found" error page, and ended source_fault
        # without ever committing. The heartbeat the gap was measured from had already been
        # overwritten, so a gap that only reached the cursor on the next page checkpoint was
        # gone for good, and the pass that wrote in it became this run's own re-serves.
        blank = self.blank_chunk_one()
        self.clock.tick()
        self.collect(
            [page([source_row(9)], with_next=False, total=1)],
            record_type="TOW",
            sortdir="DESC",
        )
        self.clock.tick()
        with self.assertRaises(TransientSourceFault):
            self.collect([ERROR_PAGE])

        self.assertEqual(self.status_of(blank["run_id"]), ("failed", "source_fault"))
        # Already durable, with nothing committed since the gap was measured.
        cursor = self.cursor(blank["run_id"])
        self.assertEqual(cursor["committed_page"], 2)
        self.assertIn(
            "dormant_gaps",
            cursor,
            "the resume overwrote the heartbeat without storing the gap it measured from it",
        )
        self.assertEqual(
            cursor["dormant_gaps"], [["2026-09-24T00:00:00Z", "2026-09-24T00:02:00Z"]]
        )

        # The next resume measures only from the failed chunk, in which nothing else ran, so
        # the stretch it would otherwise have lost has to be the one still on the record.
        self.clock.tick()
        replayed = page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)
        forward = page([source_row(9), source_row(7)], with_next=False, total=6, page_number=3)
        resumed = self.collect([replayed, forward])
        self.assertEqual(resumed["run_id"], blank["run_id"])
        cursor = self.cursor(blank["run_id"])
        self.assertEqual(
            cursor["dormant_gaps"], [["2026-09-24T00:00:00Z", "2026-09-24T00:02:00Z"]]
        )
        # Row 9 was the typed pass's, written inside that stretch: already held, never a
        # re-serve of this run's own.
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(cursor["repeats"], 0)

    def test_a_resume_with_nothing_in_between_leaves_the_stored_cursor_untouched(self):
        blank = self.blank_chunk_one()
        before = self.raw_cursor(blank["run_id"])
        self.clock.tick()
        # The same failure, with no other pass in the stretch: there is no gap to record, so
        # the resume must not rewrite the checkpoint at all.
        with self.assertRaises(TransientSourceFault):
            self.collect([ERROR_PAGE])
        self.assertEqual(self.raw_cursor(blank["run_id"]), before)
        self.assertNotIn("dormant_gaps", self.cursor(blank["run_id"]))

    def test_a_gap_recorded_earlier_still_classifies_rows_many_chunks_later(self):
        # The blank traversal meets the typed pass's rows thousands of pages after the pass
        # ran, so the gap has to survive in the cursor rather than in one invocation's memory.
        blank = self.blank_chunk_one()
        self.clock.tick()
        self.collect(
            [page([source_row(9)], with_next=False, total=1)],
            record_type="TOW",
            sortdir="DESC",
        )
        self.clock.tick()
        replayed = page([source_row(3), source_row(4)], with_next=True, total=6, page_number=2)
        third = page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)
        self.collect([replayed, third], max_pages=2)
        self.clock.tick()

        replayed_third = page([source_row(5), source_row(6)], with_next=True, total=8, page_number=3)
        fourth = page([source_row(9), source_row(7)], with_next=False, total=8, page_number=4)
        self.collect([replayed_third, fourth])
        cursor = self.cursor(blank["run_id"])
        self.assertEqual(cursor["already_held"], 1)
        self.assertEqual(cursor["repeats"], 0)


class LegacyCursorTests(CursorTestCase):
    def test_a_cursor_holding_only_a_page_number_resumes_and_gains_the_new_fields(self):
        first = page([source_row(1, tow_date="Jan 5, 2024"), source_row(2, tow_date="Mar 9, 2024")], with_next=True)
        second = page(
            [source_row(3, tow_date="Apr 1, 2024"), source_row(4, tow_date="Apr 2, 2024")],
            with_next=False,
            page_number=2,
        )
        run_id = self.collect([first], max_pages=1)["run_id"]
        # Exactly the cursor the live traversal carries: a page number and nothing else.
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?",
            (json.dumps({"committed_page": 1}), run_id),
        )

        resumed = self.collect([first, second])
        self.assertEqual(resumed["run_id"], run_id)
        cursor = self.cursor()
        self.assertEqual(cursor["committed_page"], 2)
        self.assertEqual(cursor["frontier_date"], "2024-04-02")
        self.assertEqual(cursor["last_page_rows"], 2)
        self.assertEqual(cursor["last_page_dated_rows"], 2)
        # The replayed page is not counted, so counting starts at the first forward page.
        self.assertEqual(cursor["counted_from_page"], 2)
        self.assertEqual(cursor["repeats"], 0)
        self.assertEqual(cursor["already_held"], 0)

    def test_the_query_signature_is_untouched_by_the_richer_cursor(self):
        first = page([source_row(1)], with_next=False, total=1)
        run_id = self.collect([first], max_pages=1)["run_id"]
        stored = json.loads(
            self.conn.execute(
                "SELECT query_signature FROM import_runs WHERE id = ?", (run_id,)
            ).fetchone()["query_signature"]
        )
        self.assertEqual(stored, query_signature(None, "ASC"))
        self.assertEqual(
            sorted(stored),
            ["endpoint", "page_size", "record_type", "sort", "sortdir", "source"],
        )


if __name__ == "__main__":
    unittest.main()
