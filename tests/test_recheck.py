"""Targeted re-read of tow dates the blank traversal lost to a source rebuild.

Nothing here touches the network, and nothing waits: the source is a fabricated listing served
page by page through the same HTML the parser is tested against, and both clocks - the wall
clock the rebuild bands are read from and the ISO clock ``db.utcnow`` writes - are injected.

Every identifier below is invented (`SYNTHVIN0000000001`, `ZZ0000`, blocks on EXAMPLE AVE) and
`PAGE_SIZE` is patched so a four-row fixture is a full page.

The fake source reorders the rows inside each tow date at the real rebuild instants, which is
the one behaviour of the live source this tool exists to survive: a group read across one of
those instants is served partly twice and partly never.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import sqlite3
import tempfile
import unittest
from datetime import date as date_type
from unittest import mock
from urllib.parse import parse_qs, urlparse

from ingestion import CPD_SOURCE_ID, cli, cpd, recheck as recheck_module, traverse
from ingestion.cpd import EXPECTED_HEADERS, FIELD_NAMES, import_cpd
from ingestion.cpd import query_signature as cpd_signature
from ingestion.db import (
    RECHECK_SCOPE,
    connect,
    ensure_salt,
    find_resumable_run,
    latest_run,
    signature_scope,
    start_run,
    stored_signature,
    upsert_event,
)
from ingestion.http_client import AccessDenied, RequestFailed, Response
from ingestion.locks import source_lock
from ingestion.normalize import ParseError, public_id
from ingestion.recheck import (
    BAND_SECONDS,
    BAND_START_SECOND,
    MAX_READ_SECONDS,
    REBUILD_PERIOD_SECONDS,
    STATUS_FAILED,
    STATUS_TOO_LARGE,
    STATUS_UNLOCATED,
    STATUS_UNREADABLE,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    band_in_span,
    candidate_dates,
    coverage_first_seen,
    coverage_run,
    day_iso,
    day_number,
    describe_statuses,
    epoch_seconds,
    in_band,
    locate_estimate,
    read_estimate,
    recent_dates,
    recheck,
    recheck_signature,
    resolve_dates,
    seconds_until_clear,
    settled_dates,
    unabsorbed_page,
    unverified_attempts,
    verified_dates,
)

FIXTURE_PAGE_SIZE = 4

# Chicago date every fixture row is classified against; all fixture tow dates precede it, so
# nothing here exercises the future-date policy.
TODAY = date_type(2026, 9, 25)

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Strings that must never reach a log line, a stored cursor or stdout. Every identifier the
# source carries is represented, so a leak of an RD or inventory number - which no stored
# record keeps, and which a log line could still reach through the parsed row - is caught here
# and not only a leak of the VIN, plate or address.
PRIVATE_STRINGS = (
    "SYNTHVIN", "ZZ0000", "EXAMPLE AVE", "FICTIONAL POUND", "SYNTHRD", "SYNTHINV",
)

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

# What the source answers a request it will not serve: the Results chrome, no table at all and
# its own error text. ``cpd.parse_results`` raises that as a transient fault, which is the
# failure a request made during a rebuild can meet and which ends a whole invocation.
ERROR_PAGE = "<html><body><h2>Results</h2><div>Error: No Results Found</div></body></html>"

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


def tow_date(iso):
    """An ISO date in the source's own 'Sep 20, 2026' spelling."""
    year, month, day = (int(part) for part in iso.split("-"))
    return "{} {}, {}".format(MONTHS[month - 1], day, year)


def source_row(index, iso):
    """One fabricated source row in the shape the parser hands to ``to_record``.

    An iso of None is an undated row, listed after every dated one.
    """
    return {
        "record_type": "TOW",
        "rd_number": "SYNTHRD{:06d}".format(index),
        "inventory_number": "SYNTHINV{:06d}".format(index),
        "vin": "SYNTHVIN{:010d}".format(index),
        "license_plate": "ZZ{:04d}".format(index),
        "license_plate_state": "IL",
        "vehicle_year": "2019",
        "vehicle_make": "TSTM",
        "top_color": "GRAY",
        "bottom_color": "",
        "tow_date": tow_date(iso) if iso else "",
        "tow_occurrence": "{}05 N EXAMPLE AVE".format(2200 + index),
        "pound_location": "",
    }


def listing(*groups, start=1):
    """An ordered listing: (iso date, row count) per tow date, oldest first.

    Row numbers run across the whole listing, so every row has its own identity. ``start`` gives
    rows added to a listing later identities of their own.
    """
    rows = []
    for iso, count in groups:
        for _ in range(count):
            rows.append(source_row(start + len(rows), iso))
    return rows


def html_row(fields):
    cells = "".join(
        '<td class="{}">{}</td>'.format(CELL_CLASSES[name], fields[name])
        if name in CELL_CLASSES
        else "<td>{}</td>".format(fields[name])
        for name in FIELD_NAMES
    )
    return "<tr>{}</tr>".format(cells)


def render(rows, page_number, total, with_next):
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


class ShiftingListing:
    """Releases the leading date's rows at chosen points in a read.

    A release ahead of a tow date moves its group onto an earlier page, which is the one
    thing that makes ``group_start`` step back and ``locate`` chase. ``when`` picks the
    requests it happens on, counted from the first request of the read, so a test can move
    the listing during a locating search, during a step-back search, or between the two.
    """

    def __init__(self, when, rows_per_release=FIXTURE_PAGE_SIZE):
        self.when = when
        self.rows_per_release = rows_per_release
        self.requests = 0

    def __call__(self, source, page):
        self.requests += 1
        if not self.when(self.requests) or not source.rows:
            return
        leading = source.rows[0]["tow_date"]
        released = 0
        while (
            source.rows
            and source.rows[0]["tow_date"] == leading
            and released < self.rows_per_release
        ):
            source.rows.pop(0)
            released += 1


def unreadable(attempts=3):
    """What ``HttpClient`` raises for a page the source answers HTTP 500 for every time."""
    return RequestFailed(
        "request failed after {} attempts (HTTPError)".format(attempts), statuses=(500,) * attempts
    )


def flaky(*statuses):
    """A bounded failure that was not one page: a timeout (None), a 502, a 429."""
    return RequestFailed(
        "request failed after {} attempts".format(len(statuses) or 1), statuses=statuses
    )


def window_position(instant):
    """Seconds into the clear window an instant falls at, 0 at :01:30 and 1500 at :26:30.

    Where a request was made reads better as a position in the window than as an epoch
    second, and 0 says "as the window opened", which is where a waited-out request lands.
    """
    return (int(instant) - BAND_START_SECOND - BAND_SECONDS) % REBUILD_PERIOD_SECONDS


class WallClock:
    """The wall clock the rebuild bands are read from. It moves only when something waits.

    Started at :01:30, the instant a clear window opens, so a test that does not move it has
    the whole 25-minute window ahead of it.
    """

    def __init__(self, start=float(BAND_START_SECOND + 300)):
        self.value = start
        self.slept = []

    def now(self):
        return self.value

    def tick(self, seconds):
        self.value += seconds

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.value += max(0.0, seconds)

    def window_position(self):
        """Seconds into the current clear window, 0 at :01:30 and 1500 at the next rebuild."""
        return window_position(self.value)


class IsoClock:
    """A controllable stand-in for ``db.utcnow()``, at the one-second resolution it stores."""

    def __init__(self):
        self.minutes = 0

    def __call__(self):
        return "2026-09-24T{:02d}:{:02d}:00Z".format(self.minutes // 60, self.minutes % 60)

    def tick(self, minutes=1):
        self.minutes += minutes


class FakeSource:
    """The source's whole ordered listing, served in pages the way it serves them.

    Sorted by tow date with no tie-breaker and no date filter, exactly like the live source.
    At each rebuild instant it reverses the rows inside every tow date, which is the reshuffle
    the 2026-09-25 probe measured; between instants the order holds. With ``errors_in_band``
    it also answers a request made inside a band the way the live source answered the run of
    2026-09-27: with its own error page, whatever the page asked for.
    """

    def __init__(self, rows, clock=None, seconds_per_request=1.0, rebuilds=False):
        self.rows = list(rows)
        self.clock = clock
        self.seconds_per_request = seconds_per_request
        self.rebuilds = rebuilds
        self.rebuild_every_request = False
        # Run just before each page is answered, with this source and the page number. It is
        # how a test moves the listing at an exact point in a read, which is the one thing the
        # live source does that this tool exists to survive.
        self.on_request = None
        self.requested = []
        # The instant of each request, taken before the request's own time passes. Asking for
        # no page inside a band is a property of a whole run rather than of any one call, so
        # it is read off this list; ``errors_in_band`` makes breaking it cost what it costs
        # live, and the two together are the fault of 2026-09-27 and its fix.
        self.instants = []
        self.errors_in_band = False
        # Page number -> outcomes to raise instead of answering; the last one repeats.
        self.faults = {}
        # Pages served with a renamed column, which is what a changed source layout looks
        # like to the parser, and pages that answer with a different page number, which only
        # the collector's page check catches.
        self.renamed_column = set()
        self.misreported_page = set()
        self.rebuilds_applied = 0
        self._rebuilds_seen = self._rebuild_count()

    def _rebuild_count(self):
        if self.clock is None:
            return 0
        return int((self.clock.now() - BAND_START_SECOND) // REBUILD_PERIOD_SECONDS)

    def rebuild(self):
        """Moves each tow date's rows round by one, leaving the date order untouched.

        A rotation rather than a reversal: reversing twice puts the listing back, and a
        source that rebuilt twice between two reads would then look as if it never had.
        """
        reordered = []
        index = 0
        while index < len(self.rows):
            end = index
            while end < len(self.rows) and self.rows[end]["tow_date"] == self.rows[index]["tow_date"]:
                end += 1
            group = self.rows[index:end]
            reordered.extend(group[1:] + group[:1])
            index = end
        self.rows = reordered
        self.rebuilds_applied += 1

    def get(self, url):
        page = int(parse_qs(urlparse(url).query)["page"][0])
        self.requested.append(page)
        instant = None if self.clock is None else self.clock.now()
        if instant is not None:
            self.instants.append(instant)
            self.clock.tick(self.seconds_per_request)
        if self.errors_in_band and instant is not None and in_band(instant):
            return Response(200, ERROR_PAGE, url)
        if self.rebuild_every_request:
            self.rebuild()
        elif self.rebuilds and self.clock is not None:
            passed = self._rebuild_count()
            while self._rebuilds_seen < passed:
                self._rebuilds_seen += 1
                self.rebuild()
        if self.on_request is not None:
            self.on_request(self, page)
        queue = self.faults.get(page)
        if queue:
            # The last outcome in a queue repeats, which is how "this page always answers
            # 500" is written; None in a queue means this attempt is answered normally.
            outcome = queue.pop(0) if len(queue) > 1 else queue[0]
            if outcome is not None:
                raise outcome
        offset = (page - 1) * FIXTURE_PAGE_SIZE
        rows = self.rows[offset : offset + FIXTURE_PAGE_SIZE]
        active = page + 1 if page in self.misreported_page else page
        body = render(rows, active, len(self.rows), offset + len(rows) < len(self.rows))
        if page in self.renamed_column:
            body = body.replace(EXPECTED_HEADERS[0], "Type Of Record")
        return Response(200, body, url)


class RecheckTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE)
        patcher.start()
        self.addCleanup(patcher.stop)
        today = mock.patch("ingestion.recheck.chicago_today", lambda: TODAY)
        today.start()
        self.addCleanup(today.stop)
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.db = os.path.join(self.directory, "vehicles.sqlite")
        self.conn = connect(self.db)
        self.clock = WallClock()
        self.logged = []

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def hold(self, rows):
        """Puts rows in the table as an earlier pass left them, without recording a run."""
        salt = ensure_salt(self.conn)
        for fields in rows:
            record = cpd.to_record(fields, TODAY)
            upsert_event(
                self.conn,
                record,
                public_id(salt, record.source_id, record.source_row_key),
                False,
            )

    def run_recheck(self, source, dates, **kwargs):
        options = {
            "log": self.logged.append,
            "now": self.clock.now,
            "sleep": self.clock.sleep,
        }
        options.update(kwargs)
        factory = source if callable(source) else (lambda: source)
        return recheck(self.conn, factory, dates=dates, **options)

    def held(self, iso):
        return self.conn.execute(
            "SELECT COUNT(*) AS held FROM events WHERE source_id = ? AND occurred_date = ?",
            (CPD_SOURCE_ID, iso),
        ).fetchone()["held"]

    def run_row(self, run_id):
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE id = ?", (run_id,)
        ).fetchone()

    def cursor(self, run_id):
        return json.loads(self.run_row(run_id)["cursor"] or "{}")

    def logs(self):
        return " | ".join(self.logged)

    def assertNoRequestInsideABand(self, source):
        """No page was asked for while the source was rebuilding its listing.

        Every request is scheduled, not only the group read: a probe that lands in a band can
        be answered with the source's error page, and no date catches that fault. The whole of
        each request has to fall in a clear window, not only the instant it was made at, which
        is the guarantee ``wait_for_clear_window`` actually gives.
        """
        self.assertTrue(source.instants, "the source was never asked for a page")
        self.assertEqual(
            [
                instant for instant in source.instants
                if band_in_span(instant, instant + source.seconds_per_request - 1)
            ],
            [],
            "a page was asked for inside a rebuild band",
        )


class BandArithmeticTests(unittest.TestCase):
    """The rebuild band, read straight off the clock. No database, no source."""

    def instant(self, hour, minute, second=0):
        return epoch_seconds("2026-09-24T{:02d}:{:02d}:{:02d}Z".format(hour, minute, second))

    def test_the_band_is_the_five_minutes_around_each_rebuild(self):
        self.assertTrue(in_band(self.instant(10, 26, 30)))
        self.assertTrue(in_band(self.instant(10, 28)))
        self.assertTrue(in_band(self.instant(10, 31, 29)))
        self.assertFalse(in_band(self.instant(10, 31, 30)))
        self.assertFalse(in_band(self.instant(10, 26, 29)))
        self.assertTrue(in_band(self.instant(10, 58)))
        self.assertTrue(in_band(self.instant(11, 1, 29)))
        self.assertFalse(in_band(self.instant(11, 1, 30)))

    def test_a_span_inside_one_clear_stretch_meets_no_rebuild(self):
        self.assertFalse(band_in_span(self.instant(10, 35), self.instant(10, 50)))
        self.assertFalse(band_in_span(self.instant(11, 2), self.instant(11, 20)))

    def test_a_span_across_the_hour_boundary_meets_the_wrapped_band(self):
        # :56:30-:01:30 spans two clock hours; a span that steps over it has to be caught.
        self.assertTrue(band_in_span(self.instant(10, 55), self.instant(11, 3)))
        self.assertTrue(band_in_span(self.instant(10, 56, 29), self.instant(10, 56, 31)))

    def test_a_span_longer_than_one_cycle_always_meets_one(self):
        self.assertTrue(band_in_span(self.instant(10, 0), self.instant(12, 0)))

    def test_an_inverted_span_is_no_span_at_all(self):
        self.assertFalse(band_in_span(self.instant(11, 0), self.instant(10, 0)))

    def test_the_wait_is_zero_while_the_read_still_fits_in_this_window(self):
        self.assertEqual(seconds_until_clear(self.instant(10, 35), 60), 0.0)
        # :31:30 opens the window, so a 1500 s read fits only at the very start of one.
        self.assertEqual(seconds_until_clear(self.instant(10, 31, 30), 1499), 0.0)

    def test_a_read_that_would_run_into_the_band_waits_for_the_next_window(self):
        # 10:50:00 leaves 6.5 minutes of clear window, then five minutes of band; a
        # ten-minute read has to wait both out.
        wait = seconds_until_clear(self.instant(10, 50), 600)
        self.assertEqual(wait, 6.5 * 60 + 300)
        started = self.instant(10, 50) + wait
        self.assertFalse(band_in_span(started, started + 600))

    def test_the_longest_read_that_can_ever_be_scheduled_is_the_clear_window(self):
        self.assertEqual(MAX_READ_SECONDS, 1500.0)


class CandidateDerivationTests(unittest.TestCase):
    """Which dates a rebuild could have torn, from the coverage run's own timestamps."""

    def spans(self, *pairs):
        return [(date, "2026-09-24T{}Z".format(clock)) for date, clock in pairs]

    def test_a_date_read_across_a_rebuild_is_a_candidate(self):
        first_seen = self.spans(
            ("2023-01-01", "10:20:00"),  # read 10:20 - 10:24, no rebuild
            ("2023-01-02", "10:24:00"),  # read 10:24 - 10:40, over the :26:30 band
            ("2023-01-03", "10:40:00"),
            ("2023-01-04", "10:45:00"),
        )
        self.assertEqual(candidate_dates(first_seen, "2024-01-01"), ["2023-01-02"])

    def test_the_wrapped_band_is_caught_like_any_other(self):
        first_seen = self.spans(
            ("2023-02-01", "10:55:00"), ("2023-02-02", "11:03:00"), ("2023-02-03", "11:10:00")
        )
        self.assertEqual(candidate_dates(first_seen, "2024-01-01"), ["2023-02-01"])

    def test_the_frontier_date_and_everything_past_it_is_left_alone(self):
        # The frontier may be half read, so re-reading it now would only have to be redone.
        first_seen = self.spans(
            ("2023-03-01", "10:24:00"),
            ("2023-03-02", "10:40:00"),
            ("2023-03-03", "10:54:00"),
            ("2023-03-04", "11:10:00"),
        )
        self.assertEqual(
            candidate_dates(first_seen, "2023-03-03"), ["2023-03-01"]
        )

    def test_without_a_frontier_the_newest_date_is_dropped(self):
        # It has no successor, so it has no closed span and nothing can be said about it.
        first_seen = self.spans(("2023-04-01", "10:24:00"), ("2023-04-02", "10:40:00"))
        self.assertEqual(candidate_dates(first_seen, None), ["2023-04-01"])
        self.assertEqual(candidate_dates(first_seen[:1], None), [])

    def test_a_date_an_earlier_recheck_verified_is_not_offered_again(self):
        first_seen = self.spans(
            ("2023-05-01", "10:24:00"), ("2023-05-02", "10:54:00"), ("2023-05-03", "11:10:00")
        )
        self.assertEqual(
            candidate_dates(first_seen, "2024-01-01"), ["2023-05-01", "2023-05-02"]
        )
        self.assertEqual(
            candidate_dates(first_seen, "2024-01-01", verified=["2023-05-01"]),
            ["2023-05-02"],
        )

    def test_the_limit_is_applied_after_every_other_rule(self):
        first_seen = self.spans(
            ("2023-06-01", "10:24:00"),
            ("2023-06-02", "10:54:00"),
            ("2023-06-03", "11:24:00"),
            ("2023-06-04", "11:40:00"),
        )
        self.assertEqual(
            candidate_dates(first_seen, "2024-01-01", limit=1), ["2023-06-01"]
        )
        self.assertEqual(
            candidate_dates(first_seen, "2024-01-01", verified=["2023-06-01"], limit=1),
            ["2023-06-02"],
        )

    def test_a_date_whose_successor_was_written_earlier_has_no_span(self):
        # The source can serve a later date's row first; an inverted span claims nothing.
        first_seen = self.spans(
            ("2023-07-01", "11:00:00"), ("2023-07-02", "10:00:00"), ("2023-07-03", "11:30:00")
        )
        self.assertNotIn("2023-07-01", candidate_dates(first_seen, "2024-01-01"))


class TraversalTestCase(RecheckTestCase):
    """A case that runs the collector itself, on a clock that only moves when told to.

    Shared by every class below that needs a real traversal to compare a recheck against.
    It carries no tests of its own, so inheriting it never runs another class's.
    """

    def setUp(self):
        super().setUp()
        self.iso = IsoClock()
        patcher = mock.patch("ingestion.db.utcnow", self.iso)
        patcher.start()
        self.addCleanup(patcher.stop)

    def traverse_pages(self, source, **kwargs):
        options = {"max_pages": 20, "log": lambda message: None, "sortdir": "ASC"}
        options.update(kwargs)
        return import_cpd(self.conn, source, **options)


class CoverageRunDerivationTests(TraversalTestCase):
    """The same derivation, read off a real run and a real events table."""

    def test_rows_another_pass_wrote_while_the_run_lay_dormant_are_not_its_own(self):
        blank = FakeSource(listing(("2023-01-01", 4), ("2023-01-02", 4)))
        self.iso.tick()
        first = self.traverse_pages(blank, max_pages=1)

        # A typed pass runs between two chunks and writes the second date's rows - the same
        # rows, the blank traversal has simply not reached them yet.
        self.iso.tick()
        typed = FakeSource(
            [row for row in blank.rows if row["tow_date"] == tow_date("2023-01-02")]
        )
        self.traverse_pages(typed, record_type="TOW", sortdir="DESC")
        self.iso.tick()
        self.traverse_pages(FakeSource(blank.rows))

        run = coverage_run(self.conn)
        self.assertEqual(run.id, first["run_id"])
        dates = dict(coverage_first_seen(self.conn, run))
        # The traversal wrote the first date; the second was already there when it got to it.
        self.assertIn("2023-01-01", dates)
        self.assertNotIn("2023-01-02", dates)

    def test_the_coverage_run_is_the_blank_ascending_one_and_never_a_recheck(self):
        blank = FakeSource(listing(("2023-01-01", 4), ("2023-01-02", 2)))
        first = self.traverse_pages(blank, max_pages=1)
        self.iso.tick()
        self.traverse_pages(FakeSource(listing(("2023-01-01", 2))), record_type="TOW")
        self.iso.tick()
        self.run_recheck(FakeSource(blank.rows, self.clock), ["2023-01-01"])
        self.assertEqual(coverage_run(self.conn).id, first["run_id"])

    def test_a_typed_pass_cannot_be_named_as_the_coverage_run(self):
        typed = self.traverse_pages(FakeSource(listing(("2023-01-01", 2))), record_type="TOW")
        with self.assertRaises(recheck_module.NoCoverageRun):
            coverage_run(self.conn, typed["run_id"])

    def test_an_unknown_run_id_is_refused_rather_than_guessed_at(self):
        with self.assertRaises(recheck_module.NoCoverageRun):
            coverage_run(self.conn, "no-such-run")

    def test_a_database_with_no_blank_ascending_run_has_nothing_to_derive(self):
        with self.assertRaises(recheck_module.NoCoverageRun):
            coverage_run(self.conn)

    def test_a_blank_descending_pass_is_neither_the_default_nor_an_allowed_run(self):
        # Descending, the same listing is met in the opposite date order, so its first-seen
        # timestamps describe spans an ascending traversal never read. Naming dates from
        # them would offer dates nothing lost and leave the torn ones unrepaired.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4))
        ascending = self.traverse_pages(FakeSource(rows))
        self.iso.tick()
        descending = self.traverse_pages(FakeSource(list(reversed(rows))), sortdir="DESC")
        with self.assertRaises(recheck_module.NoCoverageRun):
            coverage_run(self.conn, descending["run_id"])
        # And it is passed over by the default search, though it is the newer run.
        self.assertEqual(coverage_run(self.conn).id, ascending["run_id"])

    def test_a_verified_date_is_read_back_from_an_earlier_recheck_run(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4))
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-01"])
        self.assertEqual(summary["dates"]["2023-01-01"]["status"], STATUS_VERIFIED)
        self.assertEqual(verified_dates(self.conn), {"2023-01-01"})


class AutoDerivationTests(TraversalTestCase):
    """What --auto offers after a recheck has already run, read off the database itself."""

    def torn_traversal(self):
        """A traversal read a page at a time, with the clock saying when.

        The first date's span crosses the :26:30 band and the third's crosses :56:30, so
        both are candidates; the second was read inside one stable stretch and the fourth is
        the frontier.
        """
        rows = listing(
            ("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4), ("2023-01-04", 4)
        )
        self.iso.minutes = 10 * 60 + 24
        self.traverse_pages(FakeSource(rows), max_pages=1)
        # Two pages of budget per chunk from here: a resume replays its last committed page
        # before it commits the next one, so one page of budget would never advance.
        for minutes in (10 * 60 + 40, 10 * 60 + 44, 11 * 60):
            self.iso.minutes = minutes
            self.traverse_pages(FakeSource(rows), max_pages=2)
        return rows

    def test_the_derivation_names_the_dates_whose_pages_were_read_across_a_rebuild(self):
        self.torn_traversal()
        self.assertEqual(
            resolve_dates(self.conn)[0], ["2023-01-01", "2023-01-03"]
        )

    def test_a_verified_date_is_dropped_and_an_unverified_one_is_offered_again(self):
        rows = self.torn_traversal()
        self.iso.tick()
        first = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-01"])
        self.assertEqual(first["dates"]["2023-01-01"]["status"], STATUS_VERIFIED)

        self.iso.tick()
        unsettled = FakeSource(rows, self.clock)
        unsettled.rebuild_every_request = True
        second = self.run_recheck(unsettled, ["2023-01-03"], max_attempts=1)
        self.assertEqual(second["dates"]["2023-01-03"]["status"], STATUS_UNVERIFIED)

        # Only the verified date is done with. The other was read, which is not the same as
        # having been shown complete, so it stays on the list.
        self.assertEqual(verified_dates(self.conn), {"2023-01-01"})
        self.assertEqual(resolve_dates(self.conn)[0], ["2023-01-03"])
        # An operator naming a date is asking for it now, verified before or not.
        self.assertEqual(
            resolve_dates(self.conn, ["2023-01-01"])[0], ["2023-01-01"]
        )


class LocateTests(RecheckTestCase):
    """Finding a date's first page in a listing this database only partly holds."""

    def read_one(self, rows, iso, held=None, **kwargs):
        self.hold(rows if held is None else held)
        source = FakeSource(rows, self.clock)
        summary = self.run_recheck(source, [iso], **kwargs)
        return source, summary["dates"][iso]

    def test_a_date_deep_in_the_listing_is_located_from_the_rows_held_before_it(self):
        rows = listing(
            ("2023-01-01", 20), ("2023-01-02", 20), ("2023-01-03", 6), ("2023-01-04", 8)
        )
        source, entry = self.read_one(rows, "2023-01-03")
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 11)
        # The hint was exact, so the search took one probe and did not walk the listing.
        self.assertLessEqual(len(source.requested), 8)

    def test_a_hint_that_lands_short_gallops_forward_to_the_group(self):
        rows = listing(("2023-01-01", 20), ("2023-01-02", 12), ("2023-01-03", 8))
        # The database is missing most of the first date, so the hint lands far too early.
        held = [row for row in rows if row["tow_date"] != tow_date("2023-01-01")]
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 6)
        self.assertEqual(self.held("2023-01-02"), 12)

    def test_a_hint_that_lands_beyond_the_group_steps_back_to_it(self):
        rows = listing(("2023-01-01", 8), ("2023-01-02", 8), ("2023-01-03", 8))
        # The database holds rows the source no longer lists before the date, so the hint
        # points past the group.
        held = list(rows) + [source_row(900 + index, "2023-01-01") for index in range(12)]
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 3)

    def test_a_group_that_begins_on_the_located_page_is_stepped_back_to_its_start(self):
        # Page 3 holds the last row of the first date and the first three of the second, so
        # the group begins mid-page and the read has to start there.
        rows = listing(("2023-01-01", 9), ("2023-01-02", 7), ("2023-01-03", 4))
        source, entry = self.read_one(rows, "2023-01-02")
        self.assertEqual(entry["first_page"], 3)
        self.assertEqual(entry["served"], 7)

    def test_a_date_the_source_does_not_list_is_read_as_serving_nothing(self):
        # The page before it ends earlier and the page found ends later, which is proof the
        # source holds no such row - not a failure to find the group.
        rows = listing(("2023-01-01", 8), ("2023-01-03", 8))
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["served"], 0)
        self.assertEqual(entry["new"], 0)

    def test_a_search_that_runs_out_of_probes_reports_the_date_unlocated(self):
        rows = listing(("2023-01-01", 20), ("2023-01-02", 12), ("2023-01-03", 8))
        # Nothing of the first date is held, so the hint lands five pages short and the
        # search needs more probes than it is allowed.
        self.hold([row for row in rows if row["tow_date"] != tow_date("2023-01-01")])
        source = FakeSource(rows, self.clock)
        with mock.patch("ingestion.recheck.MAX_LOCATE_PROBES", 2):
            summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNLOCATED)
        self.assertEqual(len(source.requested), 2)
        self.assertEqual(summary["status"], "partial")

    def test_a_probe_inside_a_long_group_steps_back_by_the_whole_group(self):
        # 2026-09-06, run 09cb1149: the first guess fell short, the next probe landed inside
        # the date near its end, and the fourteen probes after that each held only that date,
        # walking back one page apiece until the bound ran out. Thirty pages of one date
        # here, with the database missing forty of the leading date's rows, so the guess falls
        # ten pages short of a thirty-page group as the live guess fell short of 2026-09-06.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 120), ("2023-01-03", 8))
        source, entry = self.read_one(rows, "2023-01-02", held=rows[40:])
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 51)
        self.assertEqual(entry["served"], 120)
        # Eight probes: 41 short of the date, 81 past it, then the bracket closing on 51.
        # Page 65, where probe four lands, is fourteen pages inside the group; a page at a
        # time from there never reaches page 51 inside the bound.
        self.assertEqual(source.requested[:8], [41, 81, 50, 65, 64, 57, 53, 51])
        self.assertLess(8, recheck_module.MAX_LOCATE_PROBES)

    def test_a_probe_inside_a_later_dates_group_steps_back_by_that_group_too(self):
        # The same walk, one group further on. Fifty pages of 2023-01-03 with two rows of the
        # date in front of them, and a hundred held rows the source no longer lists, so the
        # guess overshoots to page 28 - deep inside the trailing group - and the rows held
        # between the date and that group come to half a page. A step measured from those
        # rows alone counts none of the trailing group's own rows ahead of the probe and goes
        # back one page a probe: 28, 27, 26 and on down until the bound runs out. Counting
        # that group as well steps past its head, and the bracket does the rest.
        rows = listing(("2023-01-01", 8), ("2023-01-02", 2), ("2023-01-03", 200))
        held = list(rows) + [source_row(900 + index, "2023-01-01") for index in range(100)]
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 3)
        self.assertEqual(entry["served"], 2)
        self.assertEqual(source.requested[:6], [28, 27, 13, 6, 3, 2])
        self.assertLess(6, recheck_module.MAX_LOCATE_PROBES)

    def test_the_whole_group_step_is_measured_from_where_the_search_met_the_group(self):
        # Seventy-six pages of one date and a single row of the next, with nothing held at
        # all, so the first guess is page 1 and the search gallops up into the leading group.
        # Measured from the probe, the step counts every page already walked down that group
        # a second time - and counts rows this search committed itself, since each probe
        # commits its page - so it aims below the group's own first page, and the bisections
        # that follow run the probe bound out on a date that is there to be found.
        rows = listing(("2023-01-01", 303), ("2023-01-02", 1), ("2023-01-03", 8))
        source, entry = self.read_one(rows, "2023-01-02", held=[])
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 76)
        self.assertEqual(source.requested[12:16], [79, 78, 77, 76])

    def test_that_step_is_never_shorter_than_the_stretch_already_walked_twice_over(self):
        # The same measure where the held count undercounts the group: the database is
        # missing the group's first twenty-nine rows and holds eleven the source no longer
        # lists, so the group's held size puts its end inside pages the search has already
        # read. Without the floor the step lands back among them and the search walks.
        rows = listing(("2023-01-01", 120), ("2023-01-02", 200), ("2023-01-03", 12))
        held = list(rows)[29:] + [source_row(900 + index, "2023-01-01") for index in range(11)]
        source, entry = self.read_one(rows, "2023-01-03", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 81)
        self.assertEqual(source.requested[:6], [76, 126, 122, 99, 87, 81])

    def test_a_second_probe_on_the_undated_tail_bisects_rather_than_walks(self):
        # The live shape of the same walk: SOURCES.md records about 15,755 pages of undated
        # rows after the dated ones. They are stored with no date, so the group they look
        # like holds nothing at all and the step back is one page however long the tail is.
        rows = listing(("2023-01-01", 8), ("2023-01-02", 2))
        held = list(rows) + [source_row(900 + index, "2023-01-01") for index in range(100)]
        for index in range(200):
            blank = source_row(500 + index, "2023-01-01")
            blank["tow_date"] = ""
            rows.append(blank)
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 3)
        self.assertEqual(source.requested[:6], [28, 27, 13, 6, 3, 2])

    def test_a_second_probe_past_the_end_of_the_listing_bisects_too(self):
        # And a page past the last row holds no date either, which is where a guess bent by
        # rows the source no longer lists lands. The same bisection answers both.
        rows = listing(("2023-01-01", 8), ("2023-01-02", 2))
        held = list(rows) + [source_row(900 + index, "2023-01-01") for index in range(100)]
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 3)
        self.assertEqual(source.requested[:6], [28, 27, 13, 6, 3, 2])

    def test_a_group_at_the_head_of_the_listing_is_bisected_rather_than_walked(self):
        # The same step back, aimed past page 1: the group begins on page 1, the guess lands
        # inside it, and the whole group's held size steps back to page -5. That is below the
        # only lower bound there is, so there is nothing to bisect between and the walk this
        # step exists to stop would come back a page at a time from page 16 down to page 1.
        rows = listing(("2023-01-02", 80), ("2023-01-03", 8))
        held = list(rows) + [source_row(900 + index, "2023-01-01") for index in range(64)]
        source, entry = self.read_one(rows, "2023-01-02", held=held)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 1)
        self.assertEqual(source.requested[:6], [17, 16, 8, 4, 2, 1])


class UnabsorbedPageTests(unittest.TestCase):
    """Where a search carries on from, read off the bracket alone. No source, no clock."""

    def test_the_later_of_two_equally_near_pages_wins(self):
        # ``locate`` asks from page + 1, the page ``read_page`` has just seen render, so a
        # tie has to go upwards or the search is sent back to a page nothing vouches for.
        self.assertEqual(unabsorbed_page(10, 5, 15, {10: 1.0}), 11)

    def test_the_search_walks_past_a_run_of_absorbed_pages_to_reach_a_free_one(self):
        # Pages 2 and 3 both absorbed inside (0, 4): page 1 is the only one left and it is
        # three steps away, which is as far as the bracket itself.
        self.assertEqual(unabsorbed_page(4, 0, 4, {2: 1.0, 3: 1.0}), 1)

    def test_a_bracket_with_nothing_unread_between_it_answers_nothing(self):
        self.assertIsNone(unabsorbed_page(11, 10, 12, {11: 1.0}))


class LocatingProbeTests(RecheckTestCase):
    """A locating probe that lands on a page the source will not render.

    Run 09cb1149 gave 2026-06-29 up as unreadable on page 10,931 - a page of the 2026-06-18
    area, which is where a first guess that falls a hundred pages short lands, and which no
    read of 2026-06-29 would ever have touched. The probe said nothing about the date, so one
    must not decide it; the group read does, unless one search meets more such pages than
    MAX_UNREADABLE_PROBES. Every fixture here leaves the broken page's neighbour readable,
    which is what makes it one broken page rather than a source serving nothing.
    """

    def phantom(self, count, iso):
        """Rows this database holds that the source no longer lists, to bend the first guess."""
        return [source_row(900 + index, iso) for index in range(count)]

    def bracketed(self):
        """A listing whose first guess lands inside the date, with room to probe either way.

        Fifteen pages of the date, ten of a leading one and forty held rows the source no
        longer lists, so the guess lands on page 21 - well inside the group - and the search
        has to bracket its way back to page 11, probing 21, 20, 6, 13, 9, 11 and 10.
        """
        rows = listing(("2023-01-01", 40), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(40, "2023-01-01"))
        return rows

    def test_a_first_guess_on_another_dates_broken_page_does_not_decide_this_date(self):
        # The live shape: the guess falls short, because the source holds rows this database
        # does not, and lands on an earlier date's page the source will not render. Page 9 is
        # a 2023-01-01 page and no page of 2023-01-02 is ever in question.
        rows = listing(("2023-01-01", 40), ("2023-01-02", 12), ("2023-01-03", 8))
        self.hold(rows[8:])
        source = FakeSource(rows, self.clock)
        source.faults[9] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 11)
        self.assertEqual(entry["served"], 12)
        # Both attempts at page 9 with the neighbour read between them, and then the search
        # carrying on from that neighbour rather than giving the date up.
        self.assertEqual(source.requested[:5], [9, 10, 9, 10, 18])
        self.assertIn(cpd.UNREADABLE_RECHECK_SECONDS, self.clock.slept)
        # And the search says so, because ``read_page``'s own line says the date is being
        # given up and a date that then verifies would otherwise carry that line unanswered.
        self.assertIn(
            "2023-01-02 locating probe could not read page 9; carrying on from page 10",
            self.logs(),
        )

    def test_a_broken_probe_inside_a_known_bracket_is_absorbed_like_any_other(self):
        # Page 9 fails with low already 6 and high already 13, so there is a bracket to carry
        # on inside and the neighbour page 10 lies in it.
        rows = self.bracketed()
        source = FakeSource(rows, self.clock)
        source.faults[9] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 11)
        self.assertEqual(entry["served"], 60)
        self.assertEqual(source.requested[:9], [21, 20, 6, 13, 9, 10, 9, 10, 11])

    def test_a_broken_probe_alone_between_the_bracket_is_left_to_the_group_read(self):
        # Page 12 is the only page the search does not know about between low 11 and high 13,
        # so there is nowhere inside the bracket to carry on from. The search hands page 13 on
        # and the group read settles it: it steps back to page 12 because it cannot claim the
        # group begins on page 13 without it, and this time the source serves it.
        rows = listing(("2023-01-01", 44), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(36, "2023-01-01"))
        source = FakeSource(rows, self.clock)
        source.faults[12] = [unreadable(), unreadable(), None]
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 12)
        self.assertEqual(entry["served"], 60)
        # Seven probes, the last of them the one that could not be read, and then the group
        # read stepping back from page 13 to page 12 and page 11.
        self.assertEqual(
            source.requested[:12], [21, 20, 6, 13, 9, 11, 12, 13, 12, 13, 12, 11]
        )
        self.assertIn(
            "2023-01-02 locating probe could not read page 12; handing page 13 to the group "
            "read",
            self.logs(),
        )

    def test_a_corner_page_the_group_read_cannot_render_either_ends_the_date_unreadable(self):
        # The same corner with a page that never renders, and holding none of the date. The
        # search still does not decide the date - it asks for no further page - but the group
        # read cannot settle where the group begins without page 12, so the date is reported
        # unreadable through the group read, as any unrenderable page of a group is.
        rows = listing(("2023-01-01", 44), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(36, "2023-01-01"))
        source = FakeSource(rows, self.clock)
        source.faults[12] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        self.assertIn("has a results page the source will not render", self.logs())
        # The search absorbed page 12 and handed page 13 on; the last four requests are the
        # group read's, and they are what the status came from.
        self.assertEqual(source.requested[:9], [21, 20, 6, 13, 9, 11, 12, 13, 12])
        self.assertEqual(source.requested[-4:], [13, 12, 13, 12])

    def test_a_corner_page_holding_the_dates_first_rows_ends_the_date_unreadable(self):
        # The same corner again, with page 11 the group's own first page. Handing page 12 on
        # loses nothing: the group read asks for page 11, cannot have it, and reports the date
        # unreadable - which is the right answer and the one the group read has always given.
        rows = self.bracketed()
        source = FakeSource(rows, self.clock)
        source.faults[11] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        # Page 11 once in the search, which absorbed it, and once in the group read, which
        # did not - and no page of the group was read on a false start beyond page 12.
        self.assertEqual(self.logs().count("page 11 unreadable"), 2)
        self.assertEqual(source.requested[-4:], [12, 11, 12, 11])

    def test_more_broken_probes_than_the_cap_gives_the_date_up_as_before(self):
        # Pages 6, 13 and 10 all lie on the search's path and none adjoins another, so each
        # has a neighbour that reads and each is one broken page rather than an outage. The
        # third is one past the cap, and a region of them cannot hold a locate open for
        # minutes of 60 s waits.
        rows = self.bracketed()
        source = FakeSource(rows, self.clock)
        for page in (6, 13, 10):
            source.faults[page] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        self.assertEqual(
            self.logs().count("unreadable; rechecking"),
            recheck_module.MAX_UNREADABLE_PROBES + 1,
        )
        # Said plainly, because this is the one path on which a page of another date decides
        # the status, and the page ``read_page`` named is not a page of this one.
        self.assertIn(
            "2023-01-02 met 3 pages while locating it that the source would not render",
            self.logs(),
        )

    def test_the_pages_one_search_absorbed_are_not_charged_to_the_next_date(self):
        # The cap is a cap on one search: a run of dates each meeting one broken page is a
        # source with broken pages in it, not a date that cannot be located. Carried across
        # dates, three such pages in a run would give the third date up as unreadable though
        # its own search met one - and every later date's budget would carry their cost too.
        rows = listing(*[("2023-01-0{}".format(index + 1), 40) for index in range(6)])
        self.hold(rows[8:])
        source = FakeSource(rows, self.clock)
        for page in (39, 29, 19):
            source.faults[page] = [unreadable(), unreadable(), None]
        dates = ["2023-01-05", "2023-01-04", "2023-01-03", "2023-01-02"]
        summary = self.run_recheck(source, dates)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates], [STATUS_VERIFIED] * 4
        )
        self.assertNotIn("met 3 pages", self.logs())

    def test_a_broken_probe_still_counts_against_the_probe_bound(self):
        # The loop bound has to stay a bound on probes and not on readable probes: a search
        # that absorbed them for free could run as long as there were broken pages to find.
        # Five probes allowed, two of them unreadable, and the search ends unlocated with
        # nothing further asked for.
        rows = self.bracketed()
        source = FakeSource(rows, self.clock)
        for page in (6, 13, 10):
            source.faults[page] = [unreadable()]
        with mock.patch("ingestion.recheck.MAX_LOCATE_PROBES", 5):
            summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNLOCATED)
        self.assertEqual(source.requested, [21, 20, 6, 7, 6, 7, 13, 14, 13])

    def test_a_page_the_search_could_not_read_is_never_probed_again(self):
        # The first guess, page 10, is a 2023-01-01 page and will not render. The neighbour
        # page 11 is the group's own first page, so the step back from inside it aims at page
        # 10 again - and the bracket the search closes to (9, 11) bisects there a third time.
        # A page that would not render says no more the second time and costs another 60 s
        # recheck, so the search moves off it and the group read settles the date.
        rows = listing(("2023-01-01", 40), ("2023-01-02", 12), ("2023-01-03", 8))
        self.hold(rows[4:])
        source = FakeSource(rows, self.clock)
        source.faults[10] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        self.assertEqual(source.requested, [10, 11, 10, 11, 9, 11, 10, 11, 10])
        self.assertEqual(self.clock.slept.count(cpd.UNREADABLE_RECHECK_SECONDS), 2)

    def test_a_bisection_that_lands_back_on_that_page_does_not_probe_it_again(self):
        # The same rule against the other way back onto a broken page, and both ways in one
        # search. Page 20 is the last page of the leading date and the first guess absorbs
        # it: the step back from page 21 aims at it and moves off to page 19, and the
        # bisection of the bracket that then closes to (19, 21) lands straight on it again
        # with nothing left inside to move to, so page 21 goes to the group read instead. A
        # bisection cannot do what the step does and move off, because a bracket only closes
        # onto an absorbed page once its neighbours are its bounds. One probe of page 20, one
        # read of it by the group read that needs it, and no third.
        rows = listing(("2023-01-01", 80), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(60, "2023-01-01"))
        source = FakeSource(rows, self.clock)
        source.faults[20] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        self.assertEqual(source.requested, [36, 20, 21, 20, 21, 19, 21, 20, 21, 20])
        self.assertEqual(self.logs().count("page 20 unreadable"), 2)

    def test_a_page_handed_to_the_group_read_is_paid_for_in_its_budget(self):
        # Page 11 is the corner page the search hands page 12 on from, and it renders on the
        # group read's own recheck. That recheck is 60 s the read's estimate knows nothing
        # about, because the estimate is built from reads that succeeded, and 60 s is what
        # walks the verification's last requests into the band and ends the invocation.
        rows = listing(("2023-01-01", 44), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(36, "2023-01-01"))
        self.clock.tick(1080)
        source = FakeSource(rows, self.clock, seconds_per_request=10.0)
        source.errors_in_band = True
        source.faults[11] = [unreadable(), unreadable(), unreadable(), None]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        # 352s, not the 292s the pages alone come to: the read waits out the band it would
        # otherwise have met halfway through.
        self.assertIn("wide enough for a 352s read", self.logs())
        self.assertNoRequestInsideABand(source)

    def budgeted(self, phantom, fault):
        """A fifteen-page date located on page 11, with one absorbed probe to pay for.

        Started 200 s into the window at 40 s a request, which is where the read's own wait
        is announced and the absorbed page's 180 s - two attempts, a neighbour read and the
        60 s recheck - is the whole difference between the two budgets.
        """
        rows = listing(("2023-01-01", 40), ("2023-01-02", 60), ("2023-01-03", 40))
        self.hold(list(rows) + self.phantom(phantom, "2023-01-01"))
        self.clock.tick(200)
        source = FakeSource(rows, self.clock, seconds_per_request=40.0)
        source.errors_in_band = True
        source.faults[fault] = [unreadable(), unreadable(), None]
        entry = self.run_recheck(source, ["2023-01-02"])["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 11)
        self.assertNoRequestInsideABand(source)

    def test_an_absorbed_probe_the_group_read_can_still_reach_is_paid_for_too(self):
        # Not only the corner page below the located one: page 30 is the last page the read
        # can reach - fifteen pages of the group from page 11 and the four-page margin - and
        # the read pays its recheck over again if it gets that far.
        self.budgeted(76, 30)
        self.assertIn("wide enough for a 1230s read", self.logs())

    def test_an_absorbed_probe_the_group_read_cannot_reach_costs_it_nothing(self):
        # One page further on, where no page of this read is ever asked for. Paying for it
        # would reserve time no read of this date can spend and skip dates that do fit.
        self.budgeted(80, 31)
        self.assertIn("wide enough for a 1050s read", self.logs())

    def test_an_absorbed_probe_the_step_back_can_reach_is_paid_for_as_well(self):
        # Below the located page the read reaches further than one page: ``group_start``
        # steps back up to MAX_BACKSTEPS + 1 times. Pages 10 and 11 are both absorbed, the
        # corner hands page 12 on, and the read asks for page 11 and then page 10.
        rows = listing(("2023-01-01", 40), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(8, "2023-01-01"))
        self.clock.tick(600)
        source = FakeSource(rows, self.clock, seconds_per_request=20.0)
        source.errors_in_band = True
        source.faults[10] = [unreadable(), unreadable(), None]
        source.faults[11] = [None, unreadable(), unreadable(), None]
        entry = self.run_recheck(source, ["2023-01-02"])["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        # 739s, not the 619s page 11 alone comes to: page 10 is two pages below the located
        # one and the read reaches it.
        self.assertIn("wide enough for a 739s read", self.logs())
        self.assertNoRequestInsideABand(source)

    def timed(self):
        """A one-page date with page 19, well clear of it, unreadable. Ten probes' worth."""
        rows = listing(("2023-01-01", 40), ("2023-01-02", 4), ("2023-01-03", 40))
        self.hold(list(rows) + self.phantom(40, "2023-01-01"))
        return rows

    def test_the_search_after_a_broken_probe_waits_for_a_clear_window_again(self):
        # An unreadable probe costs two attempts, a neighbour read and a 60 s wait, far more
        # than the locate window reserves for one probe. At 70 s a request and 1160 s into the
        # window, the second attempt at page 19 ends on the window's last clear second and the
        # probe after it would open in the band - where the error page ends the invocation at
        # exit 5, as the first locate after an unreadable date did in runs ca7a3ce9 and
        # 74d38c9e.
        rows = self.timed()
        self.clock.tick(1160)
        source = FakeSource(rows, self.clock, seconds_per_request=70.0)
        source.errors_in_band = True
        source.faults[19] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(
            [window_position(instant) for instant in source.instants[:5]],
            [1160, 1230, 1300, 1430, 0],
        )
        self.assertNoRequestInsideABand(source)

    def test_that_wait_is_sized_for_the_rest_of_the_search_and_not_for_one_request(self):
        # The same shape sixty seconds earlier, where the absorbed probe ends clear of the
        # band and only a wait sized for the whole probe bound moves the search past it. A
        # wait sized for one request, or none at all, leaves the probes after it walking into
        # the band a page apiece.
        rows = self.timed()
        self.clock.tick(1100)
        source = FakeSource(rows, self.clock, seconds_per_request=70.0)
        source.errors_in_band = True
        source.faults[19] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(
            [window_position(instant) for instant in source.instants[:5]],
            [1100, 1170, 1240, 1370, 0],
        )
        self.assertNoRequestInsideABand(source)

    def test_every_absorbed_probe_earns_a_clear_window_and_not_just_the_first(self):
        # Two broken pages in one search, each absorbed. The second, page 15, which the step
        # up out of the leading date overshoots and the bisection after it lands on, ends
        # 500 s into the window the first one earned, and the probes left have to be given a
        # window of their own as well - one window per absorbed probe, not one per search.
        rows = self.timed()
        source = FakeSource(rows, self.clock, seconds_per_request=110.0)
        source.errors_in_band = True
        source.faults[19] = [unreadable()]
        source.faults[15] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(source.requested[:12], [21, 19, 20, 19, 20, 10, 15, 16, 15, 16, 13, 11])
        self.assertEqual(
            [window_position(instant) for instant in source.instants[:12]],
            [0, 110, 220, 390, 0, 110, 220, 330, 500, 0, 110, 220],
        )
        self.assertNoRequestInsideABand(source)

    def test_an_absorbed_last_probe_waits_for_no_window_it_cannot_use(self):
        # The wait an absorbed probe earns is taken ahead of the probe it protects, so a
        # search whose last allowed probe was the absorbed one waits for nothing: the wait
        # would buy no request, and a stop landing in it would lose an outcome the search had
        # already reached. Three probes allowed, the third absorbed, at 30 s a request and
        # 1300 s into the window, where a locate window is a wait of most of a cycle.
        rows = listing(("2023-01-01", 40), ("2023-01-02", 60), ("2023-01-03", 8))
        self.hold(list(rows) + self.phantom(40, "2023-01-01"))
        self.clock.tick(1300)
        source = FakeSource(rows, self.clock, seconds_per_request=30.0)
        source.faults[6] = [unreadable()]
        with mock.patch("ingestion.recheck.MAX_LOCATE_PROBES", 3):
            summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNLOCATED)
        self.assertEqual(source.requested, [21, 20, 6, 7, 6])
        self.assertNotIn("wide enough for a", self.logs())
        self.assertEqual(self.clock.slept, [cpd.UNREADABLE_RECHECK_SECONDS])

    def test_a_stop_in_that_wait_leaves_a_date_not_yet_read_unattempted(self):
        # The wait an absorbed probe earns answers a stop exactly as every other wait a date
        # makes does, and at the first of the two places a locate is called from.
        rows = self.timed()
        source = FakeSource(rows, self.clock)
        source.faults[19] = [unreadable()]
        checks = {"count": 0}

        def should_stop():
            # The date loop's own check, the wait before the locating search, and then the
            # wait the absorbed probe earns.
            checks["count"] += 1
            return checks["count"] > 2

        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        # Nothing was concluded about the date, so it leaves no record at all - though the
        # pages its probes did read are committed like any other.
        self.assertNotIn("2023-01-02", summary["dates"])
        self.assertEqual(source.requested, [21, 19, 20, 19])

    def test_a_stop_in_that_wait_inside_the_second_search_keeps_the_attempt_made(self):
        # The other place: attempt 1 reads the group whole and fails its verification, attempt
        # 2's step-back search finds the group gone, and the second locating search absorbs a
        # broken page on its way. The stop lands in the wait that follows it, and the date
        # keeps attempt 1's record rather than vanishing from the cursor.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 4), ("2023-01-03", 40))
        self.hold(rows)
        release = ShiftingListing(lambda requests: requests == 9, 24)

        def on_request(source, page):
            # Request 8 is attempt 1's re-read of page 51, the date's only page, and it comes
            # back reversed; request 9 opens attempt 2 after 24 leading rows have gone.
            if release.requests == 7:
                source.rows[200:204] = source.rows[200:204][::-1]
            release(source, page)

        source = FakeSource(rows, self.clock)
        source.on_request = on_request
        # Page 49 serves attempt 2's step-back search and will not render for the probe that
        # comes next, so the broken page falls inside the second search and nowhere else.
        source.faults[49] = [None, unreadable()]
        checks = {"count": 0}

        def should_stop():
            # The date loop's own check, the wait before the first search, the waits before
            # both attempts, the wait before the second search, and then this one.
            checks["count"] += 1
            return checks["count"] > 5

        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["attempts"], 1)
        self.assertEqual(entry["status"], STATUS_UNVERIFIED)
        # The second search's first probe, both attempts at page 49 with the neighbour read
        # between them, and then nothing.
        self.assertEqual(source.requested[-4:], [51, 49, 50, 49])


class GroupStartTests(RecheckTestCase):
    """A group that moves between the locating search and the read of it.

    Releases ahead of a tow date shift its whole group onto earlier pages. ``group_start``
    steps back a bounded number of times, gives the search one more go, and then gives up on
    the date rather than reading a group from somewhere in its middle.
    """

    def rows(self):
        # Fifty pages of leading rows, so releasing a page of them at a time never runs the
        # listing out from under the search.
        return listing(("2023-01-01", 200), ("2023-01-02", 40), ("2023-01-03", 4))

    def read(self, when, rows_per_release=FIXTURE_PAGE_SIZE, **kwargs):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.on_request = ShiftingListing(when, rows_per_release)
        summary = self.run_recheck(source, ["2023-01-02"], **kwargs)
        return source, summary, summary["dates"]["2023-01-02"]

    def test_a_group_that_moved_back_past_the_step_bound_is_located_again(self):
        # Six pages of leading rows are released after the locating search settles on page
        # 51 and before the read begins, so the group now starts on page 45. Stepping back
        # cannot reach it; locating again can, and the read is whole from there.
        source, summary, entry = self.read(lambda requests: requests == 3, 24)
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 45)
        self.assertEqual(entry["served"], 40)
        self.assertEqual(summary["status"], "complete")
        # Locating again is not a read of the group, so it spent no attempt.
        self.assertEqual(entry["attempts"], 1)

    def test_a_relocation_does_not_use_up_the_only_attempt_allowed(self):
        # --max-attempts 1 is allowed, and a relocation that counted as the attempt would
        # leave this date with no outcome at all.
        source, summary, entry = self.read(
            lambda requests: requests == 3, 24, max_attempts=1
        )
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["attempts"], 1)
        self.assertEqual(summary["totals"][STATUS_VERIFIED], summary["totals"]["dates"])

    def test_a_group_that_keeps_moving_under_both_searches_is_reported_unlocated(self):
        # A page of leading rows is released before each request of both step-back searches
        # and of neither locating search, so the group is always one page further back than
        # the page the read would begin on.
        source, summary, entry = self.read(
            lambda requests: 3 <= requests <= 7 or requests >= 15
        )
        self.assertEqual(entry["status"], STATUS_UNLOCATED)
        self.assertIn("keeps beginning before every page read for it", self.logs())
        self.assertEqual(summary["status"], "partial")

    def test_the_second_search_is_scheduled_like_the_first_and_sees_a_stop(self):
        # Locating again is a read of the source like any other, so it waits for a window
        # wide enough for it - and a stop in that wait ends the invocation. Four checks: the
        # date loop's own, the wait before the first search, the wait before the group read,
        # and the wait before the second search.
        checks = {"count": 0}

        def should_stop():
            checks["count"] += 1
            return checks["count"] > 3

        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.on_request = ShiftingListing(lambda requests: requests == 3, 24)
        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        # Nothing was read of the group, so the date leaves no record at all.
        self.assertNotIn("2023-01-02", summary["dates"])
        # Two locating probes and the five reads of the step-back search, and then nothing.
        self.assertEqual(len(source.requested), 2 + 5)

    def test_the_second_search_waits_for_a_window_wide_enough_for_the_probe_bound(self):
        # The second search begins wherever the step-back search that failed left the clock,
        # here 1000 s into the window at a minute a request. Sixty leading rows released at
        # the start of the read move the group fifteen pages back, so the search takes ten
        # probes - longer than the 394 s the group read was estimated at - and a wait sized at
        # anything short of the probe bound starts it there and walks its tenth probe into the
        # band, where the error page ends the invocation. The trailing date is long so that
        # the page the read was located on still has rows once the group has moved.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 4), ("2023-01-03", 100))
        self.hold(rows)
        self.clock.tick(580)
        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        source.errors_in_band = True
        source.on_request = ShiftingListing(lambda requests: requests == 3, 60)
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 36)
        # Two locating probes and five step-back reads end at 1000 s; the second search then
        # opens with the next window rather than there.
        self.assertEqual(window_position(source.instants[6]), 940)
        self.assertEqual(window_position(source.instants[7]), 0)
        self.assertNoRequestInsideABand(source)

    def test_the_second_search_pays_for_the_page_it_absorbed_and_not_the_firsts(self):
        # The second search is a search of its own: it absorbs page 43 on its way to the
        # group's new start, so the read it schedules pays that page's recheck over again -
        # 180 s at 40 s a request - and the first search's estimate no longer stands.
        rows = self.rows()
        self.hold(rows)
        self.clock.tick(900)
        source = FakeSource(rows, self.clock, seconds_per_request=40.0)
        source.errors_in_band = True
        source.on_request = ShiftingListing(lambda requests: requests == 3, 24)
        source.faults[43] = [unreadable(), unreadable(), None]
        entry = self.run_recheck(source, ["2023-01-02"])["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 45)
        self.assertIn("wide enough for a 633s read", self.logs())
        self.assertIn("wide enough for a 980s read", self.logs())
        self.assertNoRequestInsideABand(source)

    def test_a_read_the_second_search_estimates_too_wide_is_refused_like_the_first(self):
        # The second search makes an estimate of its own, and a client that has slowed since
        # the first one can make it wider than any clear window. Handing that to the wait
        # only clamps it: the read starts as a window opens and runs into the rebuild after
        # it, where the source's error page ends the invocation rather than the date. The
        # client here answers the first request in a second and every one after it in 70.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 80), ("2023-01-03", 4))
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.errors_in_band = True
        release = ShiftingListing(lambda requests: requests == 3, 24)

        def on_request(source, page):
            release(source, page)
            if release.requests >= 2:
                source.seconds_per_request = 70.0

        source.on_request = on_request
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_TOO_LARGE)
        self.assertEqual(entry["attempts"], 0)
        self.assertIn(
            "2023-01-02 needs about 2275s, more than the 1500s", self.logs()
        )
        # Two locating probes, five reads of the step-back search and the second search's
        # eight probes: no page of the group was read at all.
        self.assertEqual(len(source.requested), 2 + 5 + 8)
        self.assertNoRequestInsideABand(source)

    def test_that_refusal_leaves_no_wait_announced_for_a_read_no_window_holds(self):
        # The same refusal where the second search's own absorbed page is what carries the
        # estimate past the window. What must not appear is a wait for the read: the clamp in
        # ``wait_for_clear_window`` would take a 1758 s reservation down to 1499 s and start
        # the read on that, which is the invariant its own comment states.
        rows = listing(("2023-01-01", 42), ("2023-01-02", 44), ("2023-01-03", 12))
        self.hold(rows)
        source = FakeSource(rows, self.clock, seconds_per_request=70.0)
        source.on_request = ShiftingListing(lambda requests: requests == 2, 16)
        source.faults[11] = [None, None, unreadable(), unreadable(), None]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_TOO_LARGE)
        self.assertIn("2023-01-02 needs about 1758s, more than the 1500s", self.logs())
        self.assertNotIn("for a 1758s read", self.logs())

    def test_a_stop_before_the_second_search_keeps_the_attempt_already_made(self):
        # Attempt 1 is read whole and fails its verification, attempt 2's step-back search
        # finds the group gone, and the stop comes in the wait before the second search. The
        # date was tried and its rows are committed, so it keeps attempt 1's record rather
        # than vanishing from the cursor. Five checks: the date loop's own, the wait before
        # the first search, the waits before both attempts, and this one.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 4), ("2023-01-03", 40))
        self.hold(rows)
        release = ShiftingListing(lambda requests: requests == 9, 24)

        def on_request(source, page):
            # Request 8 is attempt 1's re-read of page 51, the date's only page, and it comes
            # back reversed; request 9 opens attempt 2 after 24 leading rows have gone.
            if release.requests == 7:
                source.rows[200:204] = source.rows[200:204][::-1]
            release(source, page)

        checks = {"count": 0}

        def should_stop():
            checks["count"] += 1
            return checks["count"] > 4

        source = FakeSource(rows, self.clock)
        source.on_request = on_request
        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["attempts"], 1)
        self.assertEqual(entry["status"], STATUS_UNVERIFIED)
        self.assertEqual(entry["first_page"], 51)
        # Two locating probes, attempt 1's six requests and attempt 2's five step-back reads,
        # and then nothing.
        self.assertEqual(len(source.requested), 2 + 6 + 5)

    def test_a_group_the_second_search_cannot_bracket_either_is_reported_unlocated(self):
        # Released on every request, so the group moves under the locating probes as well:
        # eight pages of leading rows go before each one. Two hundred pages of leading rows
        # and a hundred trailing ones keep a release that big from running the listing out
        # from under the search, which would end it on an empty page instead of on the probe
        # bound. Four probes, not sixteen: a group moving this slowly against a bracket that
        # halves is caught inside the full bound - it is the step back a page at a time that
        # a moving group used to outrun - and this is the other of the two ways a date is
        # reported unlocated, which only a search that runs out of probes reaches.
        rows = listing(("2023-01-01", 800), ("2023-01-02", 40), ("2023-01-03", 400))
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.on_request = ShiftingListing(lambda requests: requests >= 3, 8 * FIXTURE_PAGE_SIZE)
        with mock.patch("ingestion.recheck.MAX_LOCATE_PROBES", 4):
            summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_UNLOCATED)
        self.assertIn("moved out of reach of the probe bound", self.logs())
        self.assertEqual(len(source.requested), 2 + 5 + 4)


class CompletenessTests(RecheckTestCase):
    """Every row of the date, however the group sits against the page boundaries."""

    def read(self, rows, iso, held=None):
        self.hold(rows if held is None else held)
        summary = self.run_recheck(FakeSource(rows, self.clock), [iso])
        return summary["dates"][iso]

    def expected(self, rows, iso):
        return sum(1 for row in rows if row["tow_date"] == tow_date(iso))

    def test_a_group_beginning_mid_page_is_read_from_the_page_it_begins_on(self):
        rows = listing(("2023-01-01", 6), ("2023-01-02", 9), ("2023-01-03", 4))
        entry = self.read(rows, "2023-01-02")
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 2)
        self.assertEqual(entry["served"], 9)
        self.assertEqual(self.held("2023-01-02"), 9)

    def test_a_group_ending_exactly_on_a_page_boundary_is_read_whole(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 8), ("2023-01-03", 4))
        entry = self.read(rows, "2023-01-02")
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["first_page"], 2)
        self.assertEqual(entry["pages"], 3)  # pages 2 and 3, plus the page that proves the end
        self.assertEqual(entry["served"], 8)

    def test_a_group_ending_on_a_short_final_page_stops_there(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 6))
        entry = self.read(rows, "2023-01-02")
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["served"], 6)
        self.assertEqual(entry["pages"], 2)

    def test_a_group_running_to_the_last_page_of_the_listing_stops_there(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 8))
        entry = self.read(rows, "2023-01-02")
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["served"], 8)
        self.assertEqual(self.held("2023-01-02"), 8)

    def test_the_rows_the_traversal_never_saw_are_what_the_read_adds(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 10), ("2023-01-03", 4))
        missing = [row for row in rows if row["tow_date"] == tow_date("2023-01-02")][:3]
        held = [row for row in rows if row not in missing]
        entry = self.read(rows, "2023-01-02", held=held)
        self.assertEqual(entry["held_before"], 7)
        self.assertEqual(entry["held_after"], 10)
        self.assertEqual(entry["new"], 3)
        self.assertEqual(entry["already_held"], 7)
        self.assertEqual(entry["distinct"], 10)
        self.assertEqual(entry["repeats"], 0)

    def test_a_read_too_long_for_one_window_is_skipped_rather_than_torn(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 8), ("2023-01-03", 4))
        self.hold(rows)
        # Requests this slow put the whole group past the 25 minutes between two rebuilds.
        source = FakeSource(rows, self.clock, seconds_per_request=300.0)
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_TOO_LARGE)
        self.assertIn("more than the 1500s between two rebuilds", self.logs())

    def test_a_group_that_runs_past_the_page_bound_is_never_called_verified(self):
        # The read stopped because it ran out of allowance, not because the date ended, so
        # re-reading its edges could not show it complete whatever they said.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 16), ("2023-01-03", 4))
        self.hold(rows)
        with mock.patch("ingestion.recheck.MAX_GROUP_PAGES", 2):
            summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_TOO_LARGE)
        self.assertIn("runs past 2 pages", self.logs())

    def test_the_estimate_covers_the_read_its_margin_and_the_verification(self):
        # Two pages of rows, four pages of margin and the two verification reads.
        self.assertEqual(read_estimate(8, [10.0]), 8 * 10.0 * 1.25)
        self.assertEqual(read_estimate(0, [10.0]), 6 * 10.0 * 1.25)
        # Only the last five measurements count, so the 15 s seed washes out.
        self.assertEqual(read_estimate(0, [15.0, 2.0, 2.0, 2.0, 2.0, 2.0]), 6 * 2.0 * 1.25)

    def test_the_locate_window_is_the_whole_probe_bound(self):
        # A locate really takes a handful of probes, but the bound is the only number one
        # cannot exceed, and a locate that runs past its window can meet the rebuild page,
        # which no verification follows. At the pessimistic seed that reserves 300 s - a fifth of
        # the clear window - and at a measured pace it reserves proportionally less.
        probes = recheck_module.MAX_LOCATE_PROBES
        self.assertEqual(locate_estimate([10.0]), probes * 10.0 * 1.25)
        self.assertEqual(locate_estimate([recheck_module.SEED_REQUEST_SECONDS]), 300.0)
        self.assertLess(locate_estimate([recheck_module.SEED_REQUEST_SECONDS]), MAX_READ_SECONDS)
        # Measured durations size it exactly as they size a read.
        self.assertEqual(locate_estimate([15.0, 6.0, 6.0, 6.0, 6.0, 6.0]), probes * 6.0 * 1.25)


class BandWaitTests(RecheckTestCase):
    """Every request is scheduled between rebuilds, and the wait is interruptible."""

    def test_an_invocation_that_starts_inside_a_band_reads_nothing_until_it_passes(self):
        # Run 3dd90591, 2026-09-27T07:57:37Z: an invocation launched inside the :57 band
        # began locating its first date straight away, was answered with the source's error
        # page on its very first request, and exited 5 having read no page at all.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        self.clock = WallClock(float(BAND_START_SECOND + 60))  # :27:30, mid-band
        source = FakeSource(rows, self.clock)
        source.errors_in_band = True
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        # The first request was made as the window opened, not before it.
        self.assertEqual(window_position(source.instants[0]), 0)
        self.assertNoRequestInsideABand(source)
        # And the line an operator reads says which kind of wait this was, and how long the
        # search it was waiting for was estimated at rather than what the clamp allowed.
        self.assertIn("wide enough for a 300s locate", self.logs())

    def test_the_next_dates_locate_waits_out_the_band_the_last_read_ended_against(self):
        # The same fault mid-run: a group read is scheduled to fit in the window and ends a
        # minute before the band, and the next date's locating search would begin in it.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        self.clock.tick(960)
        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        source.errors_in_band = True
        dates = ["2023-01-02", "2023-01-03"]
        summary = self.run_recheck(source, dates)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates],
            [STATUS_VERIFIED, STATUS_VERIFIED],
        )
        # Eight requests a minute apart: the last of them is made two minutes before the
        # band and answered a minute before it, and the next date's first probe waits the
        # band out instead of opening into it.
        positions = [window_position(instant) for instant in source.instants]
        self.assertEqual(positions[7], 1380)
        self.assertEqual(positions[8], 0)
        self.assertNoRequestInsideABand(source)

    def test_no_request_of_a_multi_date_run_is_ever_made_inside_a_band(self):
        # Four dates at a minute a request run through several rebuilds, so every one of them
        # has to be waited out: at this pace the probe bound alone reserves 1200 s, and a
        # date's locate is only ever scheduled early in a window. The first read is placed to
        # end a minute short of a band, which is where an unscheduled locate walks in.
        rows = listing(*[("2023-01-{:02d}".format(day), 4) for day in range(1, 7)])
        self.hold(rows)
        self.clock.tick(960)
        started = self.clock.now()
        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        source.errors_in_band = True
        dates = ["2023-01-02", "2023-01-03", "2023-01-04", "2023-01-05"]
        summary = self.run_recheck(source, dates)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates], [STATUS_VERIFIED] * 4
        )
        # And it really did run through rebuilds rather than fitting between two of them.
        self.assertTrue(band_in_span(started, self.clock.now()))
        self.assertNoRequestInsideABand(source)

    def test_a_locate_of_many_probes_is_given_the_window_its_bound_needs(self):
        # The database is missing the first 24 rows of the leading date, so the hint lands six
        # pages short and the search takes nine probes. From 1200 s into the window at a
        # minute a request, a wait sized for one probe or four would start it at once and its
        # sixth probe would open at 1500 s, in the band; the probe bound waits instead.
        rows = listing(("2023-01-01", 200), ("2023-01-02", 4), ("2023-01-03", 40))
        self.hold(rows[24:])
        self.clock.tick(1200)
        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        source.errors_in_band = True
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(source.requested[:7], [45, 89, 77, 61, 59, 50, 54])
        self.assertEqual(window_position(source.instants[0]), 0)
        self.assertNoRequestInsideABand(source)

    def test_a_client_too_slow_for_the_probe_bound_to_fit_locates_as_the_next_window_opens(self):
        # At 80 s a request the probe bound is 1600 s, wider than the whole clear window, so
        # no position satisfies it and only the clamp in ``wait_for_clear_window`` lets the
        # second date's search begin at all - as the next window opens. The stop bounds the
        # test, not the tool: a wait that never ends fails here as an interrupted run instead
        # of hanging the suite.
        self.assertGreater(locate_estimate([80.0]), MAX_READ_SECONDS)
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        source = FakeSource(rows, self.clock, seconds_per_request=80.0)
        source.errors_in_band = True
        checks = {"count": 0}

        def should_stop():
            checks["count"] += 1
            return checks["count"] > 1000

        dates = ["2023-01-02", "2023-01-03"]
        summary = self.run_recheck(source, dates, should_stop=should_stop)
        self.assertNotEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates], [STATUS_VERIFIED] * 2
        )
        # The first date's eight requests end at 640 s; the second date's first probe waits
        # for the opening of the next window.
        self.assertEqual(window_position(source.instants[8]), 0)
        self.assertNoRequestInsideABand(source)

    def test_a_clamped_locate_that_wakes_a_moment_late_still_opens_with_the_window(self):
        # The clamp is the clear window less a second, which on its own fits in the opening
        # second alone: a last sleep that wakes 2 ms past it would miss the window and wait
        # out a whole further cycle. The slack in the clamp is what keeps two dates at 80 s a
        # request inside two periods rather than four. The stop bounds the test as it does in
        # the case above: a clamp that lets no position through at all fails here rather than
        # waiting out the suite.
        rows = listing(*[("2023-01-{:02d}".format(day), 4) for day in range(1, 5)])
        self.hold(rows)
        self.clock = WallClock(float(BAND_START_SECOND + BAND_SECONDS) + 0.77)
        started = self.clock.now()
        source = FakeSource(rows, self.clock, seconds_per_request=80.0)
        source.errors_in_band = True
        checks = {"count": 0}

        def should_stop():
            checks["count"] += 1
            return checks["count"] > 1000

        dates = ["2023-01-02", "2023-01-03"]
        summary = self.run_recheck(
            source,
            dates,
            should_stop=should_stop,
            sleep=lambda seconds: self.clock.sleep(seconds + 0.002),
        )
        self.assertNotEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates], [STATUS_VERIFIED] * 2
        )
        self.assertLess(self.clock.now() - started, 2 * REBUILD_PERIOD_SECONDS)
        self.assertNoRequestInsideABand(source)

    def test_a_stop_before_a_dates_first_locate_leaves_it_unattempted(self):
        # The wait before a locating search answers a stop exactly as the wait before a group
        # read does: the date was not attempted, so it leaves nothing on record.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        self.clock = WallClock(float(BAND_START_SECOND + 60))
        checks = {"count": 0}

        def should_stop():
            # The first check is the one the date loop makes before the date is read at all.
            checks["count"] += 1
            return checks["count"] > 2

        source = FakeSource(rows, self.clock)
        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        self.assertNotIn("2023-01-02", summary["dates"])
        self.assertEqual(source.requested, [], "the date's first probe was made anyway")

    def test_a_read_that_would_meet_a_rebuild_waits_for_the_next_window(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        # Six minutes of the clear window are left, and each request takes a minute.
        self.clock.tick(1500 - 360)
        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertTrue(self.clock.slept, "the reader should have waited out the band")
        self.assertIn("waiting", self.logs())
        # Nothing waited longer than one stop check at a time.
        self.assertLessEqual(max(self.clock.slept), recheck_module.STOP_CHECK_SECONDS)

    def test_no_wait_at_all_when_the_read_fits_in_what_is_left_of_the_window(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4))
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(self.clock.slept, [])

    def test_a_stop_during_the_wait_ends_the_invocation_without_a_half_read_date(self):
        # The stop lands in the wait before the first group read, after the locating search
        # has already read the source: the date was located but never read, so it still
        # leaves nothing on record. Six minutes are left at a minute a request, which is room
        # for the locate's 300 s window but not, after its two probes, for the 450 s read.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        self.clock.tick(1500 - 360)
        stop = {"waits": 0}

        def should_stop():
            # The date loop's check, the wait before the locating search and the first check
            # of the wait before the read; the fourth comes once that wait has slept.
            stop["waits"] += 1
            return stop["waits"] > 3

        source = FakeSource(rows, self.clock, seconds_per_request=60.0)
        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        self.assertNotIn("2023-01-02", summary["dates"])
        # The locating probes were made, so this is the stop after them, not before them.
        self.assertEqual(source.requested, [2, 1])
        self.assertTrue(self.clock.slept, "the stop should land in a wait that slept")

    def test_a_stop_after_one_attempt_on_the_last_date_still_reads_as_interrupted(self):
        # The stop lands in the wait before the second attempt, on the only date there is, so
        # no later iteration is left to notice it. The date keeps the record of the attempt it
        # did make, and the invocation is interrupted rather than merely unverified.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 12), ("2023-01-03", 4))
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.rebuild_every_request = True
        checks = {"count": 0}

        def should_stop():
            # The first check is the one the date loop makes before the date is read at all,
            # the second the wait before its locating search and the third the wait before
            # the first attempt; the fourth is the one this test is about.
            checks["count"] += 1
            return checks["count"] > 3

        summary = self.run_recheck(source, ["2023-01-02"], should_stop=should_stop)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_INTERRUPTED)
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["attempts"], 1)
        self.assertEqual(entry["status"], STATUS_UNVERIFIED)
        # The one attempt's rows are the source's own and are kept, as on any unverified read.
        self.assertEqual(self.held("2023-01-02"), 12)


class VerificationTests(RecheckTestCase):
    """A group is only complete if an immediate re-read agrees with it."""

    def rows(self):
        return listing(("2023-01-01", 4), ("2023-01-02", 12), ("2023-01-03", 4))

    def test_a_rebuild_mid_read_fails_the_verification_and_the_group_is_read_again(self):
        rows = self.rows()
        # The database holds two of the date's twelve rows, so the estimate is built from a
        # group far smaller than the one the source serves - the shape this tool is for - and
        # the read overruns the window it was scheduled into.
        self.hold(rows[:4] + rows[4:6] + rows[16:])
        self.clock.tick(600)
        source = FakeSource(rows, self.clock, seconds_per_request=100.0, rebuilds=True)
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertGreater(entry["attempts"], 1)
        self.assertEqual(source.rebuilds_applied, 1)
        self.assertEqual(summary["status"], "complete")
        # Every row of the date is held whichever attempt served it.
        self.assertEqual(self.held("2023-01-02"), 12)

    def test_a_source_that_never_settles_leaves_the_date_unverified(self):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.rebuild_every_request = True
        summary = self.run_recheck(source, ["2023-01-02"], max_attempts=2)
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_UNVERIFIED)
        self.assertEqual(entry["attempts"], 2)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_UNVERIFIED)
        # The rows are genuine source rows and are kept; only the claim is withheld.
        self.assertEqual(self.held("2023-01-02"), 12)

    def test_a_listing_that_moved_before_the_read_began_is_not_called_verified(self):
        # Where the group begins is settled by reads of its own, and the listing can move
        # between that decision and the read: a release ahead of the date, together with a
        # reshuffle, puts rows of the date on the page before - where nothing reads them,
        # while every page that is read agrees with every re-read of it.
        rows = listing(("2023-01-01", 5), ("2023-01-02", 9), ("2023-01-03", 4))
        stranded = rows[7]
        self.hold([row for row in rows if row is not stranded])
        source = FakeSource(rows, self.clock)

        def move(fake, page):
            # The third request is the read's own fetch of the page the step-back search
            # just settled on; the two before it are the locating probe and that search.
            if len(fake.requested) != 3:
                return
            group = [
                row
                for row in fake.rows
                if row["tow_date"] == tow_date("2023-01-02") and row is not stranded
            ]
            tail = [row for row in fake.rows if row["tow_date"] == tow_date("2023-01-03")]
            fake.rows = fake.rows[2:5] + [stranded] + group + tail

        source.on_request = move
        summary = self.run_recheck(source, ["2023-01-02"], max_attempts=1)
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNVERIFIED)
        self.assertIn("no longer begins on page 2", self.logs())

    def test_a_read_that_crossed_a_rebuild_is_re_read_though_the_order_held(self):
        # Nothing reorders here, so the two edge pages come back identical: only the band
        # check can tell that the read ran through a rebuild instant, and a group can be
        # reordered between the pages it compares.
        rows = self.rows()
        # Two of the date's twelve rows are held, so the estimate is built from a group far
        # smaller than the one the source serves and fits in the 600 s of clear window left
        # when the read is scheduled. The read itself takes 800 s and runs into the band.
        self.hold(rows[:4] + rows[4:6] + rows[16:])
        self.clock.tick(700)
        source = FakeSource(rows, self.clock, seconds_per_request=100.0)
        summary = self.run_recheck(source, ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["attempts"], 2)
        self.assertEqual(source.rebuilds_applied, 0)

    def test_the_first_page_wholly_inside_the_date_is_re_read_as_well_as_the_first(self):
        # The group begins mid-page, so its first page is not the page that holds most of
        # the date. A reshuffle that shows only on the latter has to fail the verification.
        rows = listing(("2023-01-01", 6), ("2023-01-02", 12), ("2023-01-03", 4))
        self.hold(rows)
        source = FakeSource(rows, self.clock)

        def swap(fake, page):
            # Page 3 is the first page lying wholly inside the date; two of its rows change
            # places once it has been read and before anything re-reads it.
            if len(fake.requested) != 5:
                return
            fake.rows[8], fake.rows[9] = fake.rows[9], fake.rows[8]

        source.on_request = swap
        summary = self.run_recheck(source, ["2023-01-02"], max_attempts=1)
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNVERIFIED)
        self.assertIn("page 3 came back in a different order", self.logs())

    def test_a_group_of_one_page_is_verified_against_that_page(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 2), ("2023-01-03", 4))
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)

    def test_a_record_the_source_lists_twice_is_a_repeat_and_not_a_failure(self):
        # docs/SOURCES.md, 2026-09-25: eleven repeated identities were identical in all
        # thirteen columns and sat at the same positions in both reads. Counting each once is
        # correct, and it loses nothing.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 6), ("2023-01-03", 4))
        duplicate = dict(rows[5])
        rows.insert(8, duplicate)
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        entry = summary["dates"]["2023-01-02"]
        self.assertEqual(entry["status"], STATUS_VERIFIED)
        self.assertEqual(entry["served"], 7)
        self.assertEqual(entry["distinct"], 6)
        self.assertEqual(entry["repeats"], 1)
        self.assertEqual(self.held("2023-01-02"), 6)


class SourceFailureTests(RecheckTestCase):
    """What the tool does when the source will not serve a page, or will not serve at all."""

    def rows(self):
        return listing(("2023-01-01", 4), ("2023-01-02", 8), ("2023-01-03", 8))

    def test_a_page_the_source_will_not_render_gives_up_the_date_and_moves_on(self):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        # Page 2 is the second date's first page, and no read of the third date touches it.
        source.faults[2] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02", "2023-01-03"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_UNREADABLE)
        self.assertEqual(summary["dates"]["2023-01-03"]["status"], STATUS_VERIFIED)
        # The collector's own wait, and it was taken exactly once for that page.
        self.assertIn(cpd.UNREADABLE_RECHECK_SECONDS, self.clock.slept)
        self.assertEqual(summary["status"], "partial")

    def test_a_page_that_reads_on_the_recheck_costs_the_date_nothing(self):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        # One bad answer, then the page serves: a transient 500 must not cost a whole date.
        source.faults[2] = [unreadable(), None]
        summary = self.run_recheck(source, ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_VERIFIED)
        self.assertEqual(self.held("2023-01-02"), 8)
        self.assertIn(cpd.UNREADABLE_RECHECK_SECONDS, self.clock.slept)

    def test_a_request_failure_builds_a_fresh_client_and_the_date_is_reported_failed(self):
        rows = self.rows()
        self.hold(rows)
        built = []

        def factory():
            source = FakeSource(rows, self.clock)
            if not built:
                # Only the first client stalls; the fresh one tells that apart from a bad page.
                source.faults[2] = [flaky(None, 502)]
            built.append(source)
            return source

        summary = self.run_recheck(factory, ["2023-01-02", "2023-01-03"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_FAILED)
        self.assertEqual(summary["dates"]["2023-01-03"]["status"], STATUS_VERIFIED)
        self.assertEqual(len(built), 2)
        self.assertIn(recheck_module.FAILED_DATE_BACKOFF_SECONDS, self.clock.slept)

    def failing_client(self, outcome):
        """A factory whose first client fails page 2 with ``outcome`` and whose next serves."""
        rows = self.rows()
        self.hold(rows)
        built = []

        def factory():
            source = FakeSource(rows, self.clock)
            if not built:
                source.faults[2] = [outcome]
            built.append(source)
            return source

        return factory

    def test_the_failed_line_names_what_the_attempts_answered(self):
        # Without them the 2025-11-23 failure of run 09cb1149 could not be diagnosed at all: a
        # run of 500s is one page the source cannot serve, a run of silences is a client being
        # stalled, and the line said only that the retries ran out. Statuses only - never the
        # source's own message and never the URL.
        summary = self.run_recheck(self.failing_client(flaky(None, 502)), ["2023-01-02"])
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_FAILED)
        self.assertIn(
            "[recheck] 2023-01-02 failed after the client's bounded retries (no response, "
            "502); building a fresh client and pausing 60s",
            self.logs(),
        )

    def test_a_failure_carrying_no_attempts_still_reads_as_one_line(self):
        # A RequestFailed raised where nothing was claimed about what happened carries no
        # statuses at all, and an empty pair of brackets would say something it does not know.
        summary = self.run_recheck(
            self.failing_client(RequestFailed("the client gave up")), ["2023-01-02"]
        )
        self.assertEqual(summary["dates"]["2023-01-02"]["status"], STATUS_FAILED)
        self.assertIn(
            "[recheck] 2023-01-02 failed after the client's bounded retries; building a "
            "fresh client and pausing 60s",
            self.logs(),
        )

    def test_an_attempt_that_never_reached_a_response_is_named_as_such(self):
        # A timeout, a reset connection and a DNS failure all record no status, and rendering
        # them as nothing would read as a shorter run of answered attempts.
        self.assertEqual(describe_statuses((500, 502, None)), "500, 502, no response")
        self.assertEqual(describe_statuses((None,)), "no response")
        self.assertEqual(describe_statuses(()), "")

    # A page per tow date, and the last date far enough down the listing that no read of an
    # earlier one touches its pages. That is what lets one client serve one date and fail the
    # next, which is the only way a fresh client is ever earned.
    SPACED = (
        ("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4), ("2023-02-01", 4),
        ("2023-02-02", 4), ("2023-03-01", 4),
    )

    def spaced_clients(self, faulted_pages):
        """A client factory whose Nth client fails on the pages ``faulted_pages[N]`` names.

        A fresh client is built after a failed date and at no other time, so the client
        index is the number of dates that have failed so far.
        """
        rows = listing(*self.SPACED)
        self.hold(rows)
        built = []

        def factory():
            source = FakeSource(rows, self.clock)
            for page in faulted_pages.get(len(built), ()):
                source.faults[page] = [flaky(None, None)]
            built.append(source)
            return source

        return factory, built

    def last_run(self):
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE source_id = ? "
            "ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (CPD_SOURCE_ID,),
        ).fetchone()

    def test_a_source_answering_five_hundred_everywhere_is_a_failure_not_unreadable_pages(self):
        # One page the source cannot render and a source answering nothing look the same
        # from a single request. Without the collector's neighbour read, every date of an
        # outage would be filed as an unreadable page, the failure count would never rise,
        # and the invocation would grind on through its whole list.
        rows = listing(*self.SPACED)
        self.hold(rows)

        def factory():
            source = FakeSource(rows, self.clock)
            for page in range(1, 8):
                source.faults[page] = [unreadable()]
            return source

        with self.assertRaises(RequestFailed):
            self.run_recheck(factory, ["2023-01-01", "2023-01-02", "2023-01-03"])
        run = self.last_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "request_failed")
        totals = json.loads(run["cursor"])["totals"]
        self.assertEqual(totals[STATUS_FAILED], 3)
        self.assertEqual(totals[STATUS_UNREADABLE], 0)
        self.assertNotIn("unreadable", self.logs())

    def test_three_failed_dates_in_a_row_stop_the_invocation(self):
        # Exactly three: the two dates behind them are never requested, so it is the limit
        # that stops the invocation and not the list running out.
        factory, built = self.spaced_clients({0: (1,), 1: (2,), 2: (3,)})
        with self.assertRaises(RequestFailed):
            self.run_recheck(
                factory,
                ["2023-01-01", "2023-01-02", "2023-01-03", "2023-02-01", "2023-02-02"],
            )
        run = self.last_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "request_failed")
        stored = json.loads(run["cursor"])
        self.assertEqual(sorted(stored["dates"]), ["2023-01-01", "2023-01-02", "2023-01-03"])
        self.assertEqual(stored["totals"][STATUS_FAILED], 3)

    def test_a_date_that_reads_clears_the_run_of_failures_behind_it(self):
        # Fail, fail, read, fail: four dates, no three failures in a row, so the invocation
        # finishes its list instead of giving up in the middle of it. The third client
        # serves the third date and fails only on the pages of the last one.
        factory, built = self.spaced_clients({0: (1,), 1: (2,), 2: (5, 6)})
        dates = ["2023-01-01", "2023-01-02", "2023-01-03", "2023-03-01"]
        summary = self.run_recheck(factory, dates)
        self.assertEqual(
            [summary["dates"][date]["status"] for date in dates],
            [STATUS_FAILED, STATUS_FAILED, STATUS_VERIFIED, STATUS_FAILED],
        )
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], recheck_module.REASON_UNVERIFIED)

    def test_a_changed_results_layout_fails_the_run_visibly(self):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        # The source renames a column between one page of the group and the next.
        source.renamed_column.add(3)
        with self.assertRaises(ParseError):
            self.run_recheck(source, ["2023-01-02"])
        run = self.last_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")

    def test_a_page_that_answers_for_another_page_fails_the_run_visibly(self):
        # Parsing alone cannot catch this: the page is well formed, it is simply not the
        # page that was asked for, so its rows say nothing about the date being read.
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.misreported_page.add(3)
        with self.assertRaises(ParseError):
            self.run_recheck(source, ["2023-01-02"])
        run = self.last_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")
        # Nothing from a page that could not be trusted was committed.
        self.assertEqual(self.held("2023-01-03"), 8)

    def test_an_access_refusal_stops_at_once_and_marks_the_source_unavailable(self):
        rows = self.rows()
        self.hold(rows)
        source = FakeSource(rows, self.clock)
        source.faults[1] = [AccessDenied("simulated 403")]
        with self.assertRaises(AccessDenied):
            self.run_recheck(source, ["2023-01-02"])
        run = self.conn.execute(
            "SELECT status, reason FROM import_runs WHERE source_id = ? "
            "ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (CPD_SOURCE_ID,),
        ).fetchone()
        self.assertEqual(run["status"], "unavailable")
        self.assertEqual(run["reason"], "access_denied")


class ScopeIsolationTests(TraversalTestCase):
    """The live traversal's cursor is what a recheck must never touch."""

    def test_the_recheck_scope_is_one_no_record_type_can_spell(self):
        self.assertEqual(signature_scope(recheck_signature()), RECHECK_SCOPE)
        self.assertNotEqual(RECHECK_SCOPE, "")
        self.assertEqual(RECHECK_SCOPE, RECHECK_SCOPE.lower())
        self.assertNotEqual(signature_scope(cpd_signature("", "ASC")), RECHECK_SCOPE)
        self.assertNotEqual(signature_scope(cpd_signature("TOW", "ASC")), RECHECK_SCOPE)
        # The mode is the key the server excludes on, so it has to be exactly this.
        self.assertEqual(recheck_signature()["mode"], "recheck")

    def test_the_blank_traversal_resumes_its_own_run_after_a_complete_recheck(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)
        self.assertEqual(self.cursor(blank["run_id"])["committed_page"], 1)

        self.iso.tick()
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        self.assertEqual(summary["status"], "complete")
        self.iso.tick()

        # Nothing about the traversal's own run moved while the recheck ran.
        self.assertEqual(self.cursor(blank["run_id"])["committed_page"], 1)
        self.assertEqual(latest_run(self.conn, CPD_SOURCE_ID, "")["id"], blank["run_id"])
        self.assertEqual(
            find_resumable_run(self.conn, CPD_SOURCE_ID, "")["id"], blank["run_id"]
        )

        resumed = self.traverse_pages(FakeSource(rows))
        self.assertEqual(resumed["run_id"], blank["run_id"])
        self.assertEqual(self.cursor(blank["run_id"])["committed_page"], 3)

    def test_the_traverse_driver_still_reports_the_traversal_and_not_the_recheck(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)
        self.iso.tick()
        self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        state = traverse.run_state(self.db, "", "ASC")
        self.assertEqual(state["run_id"], blank["run_id"])
        self.assertEqual(state["committed_page"], 1)

    def test_a_recheck_run_is_never_resumed_even_by_another_recheck(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        self.hold(rows)
        # Left partial, which is the state the rule is about: a complete run is not
        # resumable by anything, so it would get a new id however it was started. Resuming
        # this one would inherit a half-read group's cursor and overwrite its per-date
        # record.
        unsettled = FakeSource(rows, self.clock)
        unsettled.rebuild_every_request = True
        first = self.run_recheck(unsettled, ["2023-01-02"], max_attempts=1)
        self.assertEqual(first["status"], "partial")
        stored = dict(self.run_row(first["run_id"]))

        self.iso.tick()
        second = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-03"])
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertNotIn("2023-01-02", second["dates"])
        # And the partial run is left exactly as it was, cursor and all.
        self.assertEqual(dict(self.run_row(first["run_id"])), stored)

    def test_the_stored_recheck_signature_still_reads_as_a_signature(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4))
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-01"])
        stored = stored_signature(self.run_row(summary["run_id"]))
        self.assertEqual(stored["mode"], "recheck")
        self.assertEqual(stored["record_type"], "")
        self.assertEqual(stored["sortdir"], "ASC")


class DormantGapTests(TraversalTestCase):
    """A recheck writing between two chunks is another pass, and the census must say so."""

    def test_rows_a_recheck_wrote_count_as_already_held_for_the_traversal(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)

        self.iso.tick()
        # The recheck reads the second date, whose rows sit on the page the traversal has yet
        # to reach.
        self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        self.iso.tick()

        self.traverse_pages(FakeSource(rows), max_pages=2)
        cursor = self.cursor(blank["run_id"])
        self.assertEqual(len(cursor["dormant_gaps"]), 1)
        # Page 1 is replayed and counted nowhere; page 2 is all rows the recheck wrote.
        self.assertEqual(cursor["already_held"], 4)
        self.assertEqual(cursor["repeats"], 0)

    def test_a_later_derivation_does_not_read_recheck_rows_as_the_traversals_own(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)
        self.iso.tick()
        self.run_recheck(FakeSource(rows, self.clock), ["2023-01-03"])
        self.iso.tick()
        self.traverse_pages(FakeSource(rows), max_pages=2)

        run = coverage_run(self.conn)
        self.assertEqual(run.id, blank["run_id"])
        dates = dict(coverage_first_seen(self.conn, run))
        self.assertIn("2023-01-01", dates)
        self.assertNotIn("2023-01-03", dates)


class DormantNowTests(TraversalTestCase):
    """The stretch a stopped traversal is dormant in *now*, which no resume has closed.

    Every recorded gap ends at a resume, so a traversal that has not resumed since another
    pass wrote has nothing on record for that stretch. A recheck reads the traversal exactly
    there - it runs because the traversal is stopped - so this is the common case and not an
    edge of one.
    """

    def test_rows_a_pass_wrote_while_the_traversal_is_still_stopped_are_not_its_own(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)
        self.iso.tick()
        # An earlier recheck reads a date the traversal has not reached, and the traversal
        # never resumes afterwards: nothing closes the stretch, so no cursor records it.
        self.run_recheck(FakeSource(rows, self.clock), ["2023-01-03"])
        self.iso.tick()

        run = coverage_run(self.conn)
        self.assertEqual(run.id, blank["run_id"])
        self.assertEqual(run.dormant_gaps, [])
        self.assertEqual(run.dormant_since, "2026-09-24T00:00:00Z")
        dates = dict(coverage_first_seen(self.conn, run))
        self.assertEqual(list(dates), ["2023-01-01"])

    def test_a_run_still_marked_running_is_given_no_open_dormant_stretch(self):
        # The plan path derives dates without the source lock, so the traversal it reads may
        # be live. A run still marked running is writing its own rows and gets no open
        # stretch; only that keeps a plan honest beside a working collector.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4))
        blank = self.traverse_pages(FakeSource(rows), max_pages=1)
        self.assertEqual(coverage_run(self.conn).dormant_since, "2026-09-24T00:00:00Z")
        self.conn.execute(
            "UPDATE import_runs SET status = 'running' WHERE id = ?", (blank["run_id"],)
        )
        self.assertIsNone(coverage_run(self.conn).dormant_since)

    def test_a_date_the_traversal_hopped_is_not_offered_through_the_date_before_it(self):
        # The loss this tool exists for: a rebuild hid the second date's group, so the
        # traversal wrote the first date and the third and never the second.
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        without_second = [row for row in rows if row["tow_date"] != tow_date("2023-01-02")]
        self.iso.tick(5)
        blank = self.traverse_pages(FakeSource(without_second), max_pages=1)
        self.iso.tick(5)
        self.traverse_pages(FakeSource(without_second), max_pages=2)
        # The two chunks sit inside one clear stretch, so no rebuild ran while the first
        # date's pages were served and there is nothing here to repair.
        self.assertEqual(resolve_dates(self.conn)[0], [])

        # Half an hour later - across a rebuild - a typed pass writes the hopped date.
        self.iso.tick(30)
        second = [row for row in rows if row["tow_date"] == tow_date("2023-01-02")]
        self.traverse_pages(FakeSource(second), record_type="TOW", sortdir="DESC")

        run = coverage_run(self.conn)
        self.assertEqual(run.id, blank["run_id"])
        self.assertNotIn("2023-01-02", dict(coverage_first_seen(self.conn, run)))
        # Counted as the traversal's own, that row would become the first date's successor
        # and stretch its span from five minutes to thirty-five, across a rebuild band, so a
        # date read wholly inside one clear stretch would be offered for re-reading.
        self.assertEqual(resolve_dates(self.conn)[0], [])


class PrivacyTests(RecheckTestCase):
    """Dates, pages and counts leave this tool. Nothing else does."""

    def test_no_identifier_reaches_a_log_line_or_the_stored_cursor(self):
        rows = listing(
            ("2023-01-01", 4), ("2023-01-02", 9), ("2023-01-03", 4), ("2023-01-04", 4)
        )
        self.hold(rows[:8])
        source = FakeSource(rows, self.clock)
        # Page 5 carries the third date and will not render; page 6 does, which is what
        # makes it one broken page rather than a source that is answering nothing.
        source.faults[5] = [unreadable()]
        summary = self.run_recheck(source, ["2023-01-02", "2023-01-03"])
        self.assertEqual(summary["dates"]["2023-01-03"]["status"], STATUS_UNREADABLE)
        blob = " ".join(
            [self.logs(), json.dumps(summary, sort_keys=True), self.run_row(summary["run_id"])["cursor"]]
        ).upper()
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, blob)
        # Nor the private row identities the read was compared on.
        for row in self.conn.execute(
            "SELECT source_row_key, public_id FROM events WHERE source_id = ?", (CPD_SOURCE_ID,)
        ):
            self.assertNotIn(row["source_row_key"].upper(), blob)
            self.assertNotIn(row["public_id"].upper(), blob)

    def test_the_cursor_holds_the_per_date_record_and_the_totals(self):
        rows = listing(("2023-01-01", 4), ("2023-01-02", 6), ("2023-01-03", 4))
        self.hold(rows)
        summary = self.run_recheck(FakeSource(rows, self.clock), ["2023-01-02"])
        cursor = self.cursor(summary["run_id"])
        self.assertEqual(sorted(cursor), ["dates", "totals"])
        self.assertEqual(
            sorted(cursor["dates"]["2023-01-02"]),
            [
                "already_held", "attempts", "distinct", "first_page", "held_after",
                "held_before", "new", "pages", "repeats", "served", "status",
            ],
        )
        self.assertEqual(cursor["totals"][STATUS_VERIFIED], 1)
        self.assertEqual(cursor["totals"]["dates"], 1)


class RecentWindowTests(unittest.TestCase):
    """Which dates a refresh past the frontier reads: pure functions, no database."""

    def test_nothing_settled_reads_the_lookback_and_the_frontier_date(self):
        self.assertEqual(
            recent_dates("2026-09-27", "2026-09-30", set(), 7),
            ["2026-09-23", "2026-09-24", "2026-09-25", "2026-09-26", "2026-09-27",
             "2026-09-28", "2026-09-29", "2026-09-30"],
        )

    def test_settled_dates_before_the_lookback_are_not_read_again(self):
        dates = recent_dates("2026-09-27", "2026-10-15", {"2026-09-27", "2026-09-28"}, 7)
        self.assertEqual(dates[0], "2026-09-29")
        self.assertEqual(dates[-1], "2026-10-15")
        self.assertEqual(len(dates), 17)

    def test_a_settled_date_inside_the_lookback_is_still_read(self):
        dates = recent_dates("2026-09-27", "2026-09-30", {"2026-09-28"}, 7)
        self.assertIn("2026-09-28", dates)

    def test_a_settled_date_between_unsettled_ones_is_skipped(self):
        dates = recent_dates("2026-09-01", "2026-09-30", {"2026-09-02"}, 7)
        self.assertNotIn("2026-09-02", dates)
        self.assertIn("2026-09-01", dates)
        self.assertIn("2026-09-03", dates)

    def test_a_lookback_of_nought_reads_the_frontier_date_through_today(self):
        self.assertEqual(
            recent_dates("2026-09-27", "2026-09-30", set(), 0),
            ["2026-09-27", "2026-09-28", "2026-09-29", "2026-09-30"],
        )
        self.assertEqual(
            recent_dates("2026-09-27", "2026-09-30", {"2026-09-27"}, 0),
            ["2026-09-28", "2026-09-29", "2026-09-30"],
        )

    def test_a_frontier_after_today_reads_only_the_lookback(self):
        self.assertEqual(
            recent_dates("2026-10-05", "2026-09-30", set(), 2),
            ["2026-09-28", "2026-09-29", "2026-09-30"],
        )

    def test_a_retired_date_is_not_offered_but_a_recent_one_always_is(self):
        dates = recent_dates(
            "2026-09-27", "2026-09-30", set(), 1, retired={"2026-09-28", "2026-09-30"}
        )
        self.assertNotIn("2026-09-28", dates)
        self.assertIn("2026-09-30", dates)

    def test_day_numbers_round_trip_across_a_leap_day(self):
        self.assertEqual(day_iso(day_number("2028-02-28") + 1), "2028-02-29")
        self.assertEqual(day_iso(day_number("2026-09-27")), "2026-09-27")
        with self.assertRaises(ValueError):
            day_number("not a date")


def add_ledger_run(conn, started, dates):
    """A stored recheck run that began at ``started`` and left {date: status} behind."""
    with mock.patch("ingestion.db.utcnow", lambda: started):
        run = start_run(conn, CPD_SOURCE_ID, recheck_signature())
    cursor = {"dates": {date: {"status": status} for date, status in dates.items()}}
    conn.execute("UPDATE import_runs SET cursor = ? WHERE id = ?", (json.dumps(cursor), run.id))
    return run.id


class SettledDatesTests(RecheckTestCase):
    def test_only_a_verified_date_at_least_the_lookback_old_is_settled(self):
        add_ledger_run(
            self.conn,
            "2026-09-30T15:00:00Z",
            {"2026-09-20": STATUS_VERIFIED, "2026-09-27": STATUS_VERIFIED,
             "2026-09-19": STATUS_UNVERIFIED},
        )
        self.assertEqual(settled_dates(self.conn, 7), {"2026-09-20"})

    def test_the_age_is_counted_in_chicago_days(self):
        # 03:00Z is still the evening of the 3rd in Chicago; 06:00Z is the 4th.
        add_ledger_run(self.conn, "2026-10-04T03:00:00Z", {"2026-09-27": STATUS_VERIFIED})
        self.assertEqual(settled_dates(self.conn, 7), set())
        add_ledger_run(self.conn, "2026-10-04T06:00:00Z", {"2026-09-27": STATUS_VERIFIED})
        self.assertEqual(settled_dates(self.conn, 7), {"2026-09-27"})

    def test_a_run_that_is_not_a_recheck_settles_nothing(self):
        with mock.patch("ingestion.db.utcnow", lambda: "2026-09-30T15:00:00Z"):
            run = start_run(self.conn, CPD_SOURCE_ID, cpd_signature("", "ASC"))
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?",
            (json.dumps({"dates": {"2026-09-20": {"status": STATUS_VERIFIED}}}), run.id),
        )
        self.assertEqual(settled_dates(self.conn, 7), set())

    def test_a_malformed_date_key_is_passed_over(self):
        add_ledger_run(
            self.conn,
            "2026-09-30T15:00:00Z",
            {"not-a-date": STATUS_VERIFIED, "2026-09-20": STATUS_VERIFIED},
        )
        self.assertEqual(settled_dates(self.conn, 7), {"2026-09-20"})

    def test_a_malformed_start_is_passed_over_without_being_converted(self):
        # Malformed is decided by the text's shape before any conversion: such a run settles nothing, which
        # costs a re-read, and nothing that converts a start is asked to read it.
        for started in ("garbage", "", "2026-13-01T00:00:00Z", "2026-09-30T15:00:60Z", "2026-9-30T15:00:00Z",
                        "2026-09-30 15:00:00", "2026-09-30T15:00:00z", "2026-09-30T15:00:00+00:00"):
            with self.subTest(started=started):
                self.conn.execute("DELETE FROM import_runs")
                add_ledger_run(self.conn, started, {"2026-09-20": STATUS_VERIFIED})
                with mock.patch.object(recheck_module, "chicago_day", side_effect=AssertionError("converted")):
                    self.assertEqual(settled_dates(self.conn, 7), set())
        self.conn.execute("DELETE FROM import_runs")
        run_id = add_ledger_run(self.conn, "2026-09-30T15:00:00Z", {"2026-09-20": STATUS_VERIFIED})
        for value in (b"2026-09-30T15:00:00Z", 1790000000):
            with self.subTest(started=value):
                self.conn.execute("UPDATE import_runs SET started_at = CAST(? AS BLOB) WHERE id = ?"
                                  if isinstance(value, bytes) else
                                  "UPDATE import_runs SET started_at = ? WHERE id = ?", (value, run_id))
                with mock.patch.object(recheck_module, "chicago_day", side_effect=AssertionError("converted")):
                    found = settled_dates(self.conn, 7)
                self.assertEqual(found, set())

    def test_a_failure_while_a_start_is_judged_is_not_read_as_a_malformed_start(self):
        # Third handler review: the start's shape and the range of each field are decided by arithmetic on the
        # text, so nothing that can fail for another reason (``datetime.strptime`` raising) stands for that verdict,
        # and a settled date stays settled.
        add_ledger_run(self.conn, "2026-09-30T15:00:00Z", {"2026-09-20": STATUS_VERIFIED})
        real = recheck_module.datetime

        class Refusing(object):
            def __getattr__(self, name):
                return getattr(real, name)

            def __call__(self, *args, **kwargs):
                return real(*args, **kwargs)

            @staticmethod
            def strptime(*args):
                raise ValueError("synthetic")

        with mock.patch.object(recheck_module, "datetime", Refusing()):
            self.assertEqual(settled_dates(self.conn, 7), {"2026-09-20"})

    def test_the_text_test_of_a_start_is_the_calendar(self):
        from datetime import datetime as real_datetime

        def by_strptime(text):
            if not recheck_module._STORED_INSTANT.fullmatch(text):
                return False
            try:
                real_datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                return False
            return True

        for year in (0, 1, 1900, 1970, 2000, 2024, 2026, 2100, 9999):
            for month in range(0, 14):
                for day in (0, 1, 28, 29, 30, 31, 32):
                    for hour, minute, second in ((0, 0, 0), (23, 59, 59), (24, 0, 0), (0, 60, 0), (0, 0, 60), (0, 0, 61)):
                        text = "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(year, month, day, hour, minute, second)
                        self.assertIs(recheck_module._is_stored_instant(text), by_strptime(text), text)
        for value in (None, 5, b"2026-09-30T15:00:00Z", "2026-09-30T15:00:00Z\n", "\uff12026-09-30T15:00:00Z"):
            self.assertIs(recheck_module._is_stored_instant(value), False, repr(value))

    def test_a_conversion_that_fails_on_a_valid_start_is_not_read_as_a_malformed_one(self):
        # A start every writer produces that cannot be converted says something about the code, not the
        # ledger: it reaches the caller (the planner's gate) instead of making a settled date look unread.
        add_ledger_run(self.conn, "2026-09-30T15:00:00Z", {"2026-09-20": STATUS_VERIFIED})
        for name in ("chicago_day", "epoch_seconds", "day_number"):
            for error in (TypeError("synthetic"), ValueError("synthetic")):
                with self.subTest(helper=name, error=type(error).__name__):
                    real = getattr(recheck_module, name)

                    def fail_on_the_start(value, _real=real, _error=error):
                        if value in ("2026-09-30T15:00:00Z", "2026-09-30"):  # the start, or its Chicago day
                            raise _error
                        return _real(value)

                    with mock.patch.object(recheck_module, name, fail_on_the_start):
                        with self.assertRaises(type(error)) as caught:
                            settled_dates(self.conn, 7)
                    self.assertIs(caught.exception, error)


class UnverifiedAttemptsTests(RecheckTestCase):
    def test_each_run_that_ended_a_date_without_a_verification_counts_once(self):
        for started, status in (
            ("2026-09-26T10:00:00Z", STATUS_UNREADABLE),
            ("2026-09-27T10:00:00Z", STATUS_UNVERIFIED),
            ("2026-09-28T10:00:00Z", STATUS_UNLOCATED),
        ):
            add_ledger_run(self.conn, started, {"2026-09-26": status})
        self.assertEqual(unverified_attempts(self.conn), {"2026-09-26": 3})

    def test_a_failed_run_says_nothing_about_the_date(self):
        for day in ("26", "27", "28"):
            add_ledger_run(
                self.conn, "2026-09-{}T10:00:00Z".format(day), {"2026-09-26": STATUS_FAILED}
            )
        self.assertEqual(unverified_attempts(self.conn).get("2026-09-26", 0), 0)

    def test_a_failed_run_between_two_others_neither_adds_nor_resets(self):
        for started, status in (
            ("2026-09-26T10:00:00Z", STATUS_UNREADABLE),
            ("2026-09-27T10:00:00Z", STATUS_FAILED),
            ("2026-09-28T10:00:00Z", STATUS_UNREADABLE),
        ):
            add_ledger_run(self.conn, started, {"2026-09-26": status})
        self.assertEqual(unverified_attempts(self.conn)["2026-09-26"], 2)

    def test_a_verified_read_starts_the_count_again(self):
        for started, status in (
            ("2026-09-26T10:00:00Z", STATUS_UNREADABLE),
            ("2026-09-27T10:00:00Z", STATUS_UNREADABLE),
            ("2026-09-28T10:00:00Z", STATUS_VERIFIED),
            ("2026-09-29T10:00:00Z", STATUS_UNREADABLE),
        ):
            add_ledger_run(self.conn, started, {"2026-09-26": status})
        self.assertEqual(unverified_attempts(self.conn), {"2026-09-26": 1})

    def test_a_record_with_no_status_counts_for_nothing(self):
        add_ledger_run(self.conn, "2026-09-26T10:00:00Z", {"2026-09-26": None})
        self.assertEqual(unverified_attempts(self.conn).get("2026-09-26", 0), 0)


class RecentResolutionTests(TraversalTestCase):
    def paused_at_the_boundary(self):
        """A traversal whose last committed page is all undated, as the live one paused."""
        rows = listing(("2026-09-20", 4), ("2026-09-21", 4), ("2026-09-22", 2), (None, 10))
        summary = self.traverse_pages(FakeSource(rows), max_pages=4)
        return rows, summary["run_id"]

    def test_the_dates_run_from_the_frontier_through_today(self):
        _, run_id = self.paused_at_the_boundary()
        self.assertEqual(
            resolve_dates(self.conn, recent=True, lookback=2),
            (["2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25"], run_id),
        )

    def test_a_traversal_short_of_the_boundary_is_refused(self):
        rows = listing(("2026-09-20", 4), ("2026-09-21", 4), ("2026-09-22", 2), (None, 10))
        self.traverse_pages(FakeSource(rows), max_pages=2)
        with self.assertRaises(recheck_module.NoCoverageRun) as raised:
            resolve_dates(self.conn, recent=True, lookback=2)
        self.assertIn("dated boundary", str(raised.exception))

    def test_a_limit_keeps_the_oldest_dates(self):
        self.paused_at_the_boundary()
        self.assertEqual(
            resolve_dates(self.conn, recent=True, lookback=2, limit=2)[0],
            ["2026-09-22", "2026-09-23"],
        )

    def test_the_derivation_without_recent_is_what_it_was(self):
        self.paused_at_the_boundary()
        run = coverage_run(self.conn)
        self.assertEqual(
            resolve_dates(self.conn)[0],
            candidate_dates(
                coverage_first_seen(self.conn, run),
                run.cursor.get("frontier_date"),
                verified_dates(self.conn),
            ),
        )

    def test_a_date_past_the_frontier_that_keeps_ending_unverified_is_retired(self):
        self.paused_at_the_boundary()
        for day in ("26", "27", "28"):
            add_ledger_run(
                self.conn, "2026-09-{}T10:00:00Z".format(day), {"2026-09-22": STATUS_UNREADABLE}
            )
        # One short of the bound, and one the lookback still covers: both stay on the list.
        for day in ("26", "27"):
            add_ledger_run(
                self.conn,
                "2026-09-{}T11:00:00Z".format(day),
                {"2026-09-23": STATUS_UNVERIFIED, "2026-09-25": STATUS_UNREADABLE},
            )
        add_ledger_run(self.conn, "2026-09-28T11:00:00Z", {"2026-09-25": STATUS_UNREADABLE})
        targets, retired, _ = recheck_module.resolve_recent(self.conn, lookback=1)
        self.assertEqual(retired, ["2026-09-22"])
        self.assertEqual(targets, ["2026-09-23", "2026-09-24", "2026-09-25"])
        # An explicit date is never retired.
        self.assertEqual(resolve_dates(self.conn, ["2026-09-22"])[0], ["2026-09-22"])

    def test_a_date_past_the_lookback_that_only_failed_is_not_retired(self):
        self.paused_at_the_boundary()
        for day in ("26", "27", "28"):
            add_ledger_run(
                self.conn, "2026-09-{}T10:00:00Z".format(day), {"2026-09-22": STATUS_FAILED}
            )
        targets, retired, _ = recheck_module.resolve_recent(self.conn, lookback=1)
        self.assertEqual(retired, [])
        self.assertIn("2026-09-22", targets)


class RecentReadTests(TraversalTestCase):
    def grown_listing(self, rows, with_last=True):
        """The source some days on: new tows dated past the traversal's frontier."""
        groups = [("2026-09-22", 3), ("2026-09-23", 6), ("2026-09-24", 7)]
        if with_last:
            groups.append(("2026-09-25", 3))
        return rows[:10] + listing(*groups, start=1000) + rows[10:]

    def paused(self):
        rows = listing(("2026-09-20", 4), ("2026-09-21", 4), ("2026-09-22", 2), (None, 10))
        summary = self.traverse_pages(FakeSource(rows), max_pages=4)
        return rows, summary["run_id"]

    def test_tows_dated_past_the_frontier_are_read_whole_and_verified(self):
        rows, coverage = self.paused()
        before = self.run_row(coverage)["cursor"]
        self.iso.tick()
        summary = self.run_recheck(
            FakeSource(self.grown_listing(rows), self.clock), None, recent=True, lookback=2
        )
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["coverage_run"], coverage)
        for date, held in (("2026-09-22", 5), ("2026-09-23", 6), ("2026-09-24", 7),
                           ("2026-09-25", 3)):
            self.assertEqual(summary["dates"][date]["status"], STATUS_VERIFIED, date)
            self.assertEqual(self.held(date), held, date)
        expected = {"lookback": 2, "through": "2026-09-25", "floor_rows": 4, "retired": 0}
        self.assertEqual(summary["recent"], expected)
        self.assertEqual(self.cursor(summary["run_id"])["recent"], expected)
        # The traversal is left exactly as it was, and is still what resumes and reports.
        self.assertEqual(self.run_row(coverage)["cursor"], before)
        self.assertEqual(find_resumable_run(self.conn, CPD_SOURCE_ID, "")["id"], coverage)
        self.assertEqual(traverse.run_state(self.db, "", "ASC")["run_id"], coverage)

    def test_a_date_with_no_rows_yet_verifies_empty(self):
        rows, _ = self.paused()
        summary = self.run_recheck(
            FakeSource(self.grown_listing(rows, with_last=False), self.clock),
            None, recent=True, lookback=2,
        )
        empty = summary["dates"]["2026-09-25"]
        self.assertEqual(empty["status"], STATUS_VERIFIED)
        self.assertEqual((empty["served"], empty["new"]), (0, 0))

    def test_a_resume_after_a_refresh_counts_the_refreshed_rows_as_already_held(self):
        rows, coverage = self.paused()
        grown = self.grown_listing(rows)
        self.iso.tick()
        self.run_recheck(FakeSource(grown, self.clock), None, recent=True, lookback=2)
        self.iso.tick()
        # The listing now has dated rows on the pages the traversal had yet to read. It
        # replays its last page and reads the three after it, every row of which the refresh
        # wrote while the traversal lay dormant.
        self.traverse_pages(FakeSource(grown), max_pages=4)
        cursor = self.cursor(coverage)
        self.assertEqual(len(cursor["dormant_gaps"]), 1)
        self.assertEqual(cursor["already_held"], 12)
        self.assertEqual(cursor["repeats"], 0)

    def floor_setup(self):
        """A date of 40 rows held, a target of 40 rows not held, and a source that errors in a band."""
        listed = listing(("2026-09-10", 40), ("2026-09-12", 40), (None, 4))
        self.hold(listed[:40])
        source = FakeSource(listed, self.clock, seconds_per_request=30.0)
        source.errors_in_band = True
        # Far enough into the clear window that the unfloored estimate (six requests) fits in
        # what is left of it and the floored one (sixteen) does not, while the real read does not.
        self.clock.value = float(BAND_START_SECOND + BAND_SECONDS + 1100)
        return source

    def test_the_floor_waits_for_a_window_the_read_fits_in(self):
        source = self.floor_setup()
        summary = self.run_recheck(source, ["2026-09-12"], recent=True, lookback=2)
        self.assertEqual(summary["recent"]["floor_rows"], 40)
        self.assertEqual(summary["dates"]["2026-09-12"]["status"], STATUS_VERIFIED)
        self.assertNoRequestInsideABand(source)

    def test_without_the_floor_the_same_read_runs_into_a_rebuild(self):
        source = self.floor_setup()
        with mock.patch("ingestion.recheck.day_rows_ceiling", lambda conn, before, days=90: 0):
            with self.assertRaises(cpd.TransientSourceFault):
                self.run_recheck(source, ["2026-09-12"], recent=True, lookback=2)

    def test_no_identifier_reaches_a_log_line_or_the_cursor(self):
        rows, _ = self.paused()
        summary = self.run_recheck(
            FakeSource(self.grown_listing(rows), self.clock), None, recent=True, lookback=2
        )
        blob = " ".join(
            [self.logs(), json.dumps(summary, sort_keys=True), self.run_row(summary["run_id"])["cursor"]]
        ).upper()
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, blob)

    def test_a_retired_date_is_logged_and_counted_in_the_run(self):
        self.paused()
        for day in ("26", "27", "28"):
            add_ledger_run(
                self.conn, "2026-09-{}T10:00:00Z".format(day), {"2026-09-22": STATUS_UNREADABLE}
            )
        summary = self.run_recheck(FakeSource([], self.clock), None, recent=True, lookback=1)
        self.assertEqual(summary["recent"]["retired"], 1)
        self.assertNotIn("2026-09-22", summary["dates"])
        self.assertIn("retired", self.logs())
        self.assertIn("2026-09-22", self.logs())


class PlanFloorTests(RecheckTestCase):
    def test_a_floor_sizes_a_date_this_database_holds_nothing_of(self):
        report = recheck_module.plan(self.conn, ["2026-09-24"], floor=12)
        self.assertEqual(report["dates"], [{"date": "2026-09-24", "held": 0, "pages": 4}])
        self.assertEqual(report["totals"]["pages"], 4)
        self.assertEqual(report["totals"]["requests"], 9)
        self.assertEqual(report["totals"]["floor_rows"], 12)

    def test_without_a_floor_the_totals_are_what_they_were(self):
        report = recheck_module.plan(self.conn, ["2026-09-24"])
        self.assertEqual(
            sorted(report["totals"]),
            ["dates", "estimated_seconds", "held", "pages", "requests"],
        )

    def test_a_floor_never_shrinks_a_date_held_more_thickly(self):
        self.hold(listing(("2026-09-24", 20)))
        report = recheck_module.plan(self.conn, ["2026-09-24"], floor=8)
        self.assertEqual(report["dates"][0]["pages"], 6)

    def test_the_retired_count_is_reported_only_when_given(self):
        report = recheck_module.plan(self.conn, [], floor=0, retired=2)
        self.assertEqual(report["totals"]["retired"], 2)
        self.assertNotIn("floor_rows", report["totals"])


class ListingFixtureTests(unittest.TestCase):
    def test_numbering_is_unchanged_by_default_and_start_gives_new_identities(self):
        # The pinned request sequences of the existing tests depend on this numbering.
        self.assertEqual(
            [row["rd_number"] for row in listing(("2023-01-01", 2), ("2023-01-02", 1))],
            ["SYNTHRD000001", "SYNTHRD000002", "SYNTHRD000003"],
        )
        self.assertEqual(listing(("2023-01-01", 1), start=1000)[0]["rd_number"], "SYNTHRD001000")
        self.assertEqual(source_row(1, None)["tow_date"], "")


class CommandLineTests(unittest.TestCase):
    """The subcommand's own rules: the lock, the dry run and the argument bounds."""

    def setUp(self):
        patcher = mock.patch("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.db = os.path.join(self.directory, "vehicles.sqlite")
        self.addCleanup(shutil.rmtree, self.directory, True)
        # cli.main installs a handler and sets a module flag; both are left as they were found.
        self.addCleanup(setattr, cli, "_stop_requested", False)
        for number in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, number, signal.getsignal(number))

    @staticmethod
    def _file_sha256(path):
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def _close_as_rollback(self, conn, path=None):
        target = path or self.db
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            conn.execute("PRAGMA journal_mode = DELETE").fetchall()
        finally:
            conn.close()
        for suffix in ("-wal", "-shm"):
            companion = target + suffix
            if os.path.exists(companion):
                os.remove(companion)

    def seed(self, **kwargs):
        """A traversal that read the two dates in one stretch, over a rebuild band.

        Its run id is kept as ``self.seeded``: a report naming the wrong run is the failure
        these tests are for, and two runs can share a status and a reason. Prepared in
        rollback journal mode when closed so offline read-only dry-run fixtures do not depend
        on platform-specific WAL sidecar persistence after ``conn.close()``.
        """
        iso = IsoClock()
        options = {"max_pages": 20, "sortdir": "ASC", "log": lambda message: None}
        options.update(kwargs)
        with mock.patch("ingestion.db.utcnow", iso):
            conn = connect(self.db)
            try:
                rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
                self.seeded = import_cpd(conn, FakeSource(rows), **options)["run_id"]
            finally:
                self._close_as_rollback(conn, self.db)
        return rows

    def main(self, argv):
        """Runs the subcommand with its operator messages kept out of the test output."""
        with contextlib.redirect_stderr(io.StringIO()) as messages:
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                code = cli.main(argv)
        self.messages = messages.getvalue()
        self.printed = printed.getvalue()
        return code

    def test_exactly_one_of_dates_and_auto_is_required(self):
        for argv in (
            ["recheck", "--db", self.db],
            ["recheck", "--db", self.db, "--auto", "--dates", "2023-01-01"],
        ):
            with self.assertRaises(SystemExit):
                self.main(argv)

    def test_a_malformed_date_is_refused_like_every_other_date_argument(self):
        with self.assertRaises(SystemExit):
            self.main(["recheck", "--db", self.db, "--dates", "2023-1-1"])

    def test_the_bounds_on_attempts_and_limit_are_enforced(self):
        for argv in (
            ["recheck", "--db", self.db, "--auto", "--max-attempts", "0"],
            ["recheck", "--db", self.db, "--auto", "--max-attempts", "6"],
            ["recheck", "--db", self.db, "--auto", "--limit", "-1"],
            # Not read as "no limit": a typo must not turn into every date at once.
            ["recheck", "--db", self.db, "--auto", "--limit", "0"],
        ):
            with self.assertRaises(SystemExit):
                self.main(argv)

    def test_a_held_lock_exits_six_and_says_what_to_stop(self):
        self.seed()
        with source_lock(self.db, CPD_SOURCE_ID):
            with mock.patch("ingestion.cli.HttpClient", self.no_client):
                code = self.main(["recheck", "--db", self.db, "--dates", "2023-01-02"])
        self.assertEqual(code, 6)
        self.assertIn("stop the traverse driver", self.messages)

    @staticmethod
    def no_client(*args, **kwargs):
        raise AssertionError("no HTTP client may be built here")

    def test_the_dry_run_writes_nothing_takes_no_lock_and_builds_no_client(self):
        self.seed()
        before = os.path.getmtime(self.db)
        buffer = []
        with mock.patch("ingestion.cli.HttpClient", self.no_client):
            with mock.patch("ingestion.cli._print_summary", buffer.append):
                with mock.patch("ingestion.cli.connect", self.no_client):
                    code = self.main(["recheck", "--db", self.db, "--auto", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(os.path.getmtime(self.db), before)
        report = buffer[0]
        self.assertIn("totals", report)
        self.assertEqual(report["totals"]["dates"], len(report["dates"]))
        # The lock is never taken, so it leaves no file beside the database either.
        self.assertFalse(
            os.path.exists(os.path.join(self.directory, ".vehicles.sqlite.cpd-find-my-car.lock"))
        )

    def test_the_dry_run_of_an_explicit_date_reports_what_it_would_cost(self):
        self.seed()
        buffer = []
        with mock.patch("ingestion.cli._print_summary", buffer.append):
            code = self.main(
                ["recheck", "--db", self.db, "--dates", "2023-01-02", "--dry-run"]
            )
        self.assertEqual(code, 0)
        self.assertEqual(buffer[0]["dates"], [{"date": "2023-01-02", "held": 4, "pages": 2}])
        self.assertGreater(buffer[0]["totals"]["estimated_seconds"], 0)

    def test_a_dry_run_reads_a_database_whose_path_needs_escaping(self):
        # 'file:{}?mode=ro' is a URI, so an unescaped '#' would end the path early and open
        # a different file read-only.
        directory = os.path.join(self.directory, "runs #2")
        os.makedirs(directory)
        awkward = os.path.join(directory, "vehicles.sqlite")
        original, self.db = self.db, awkward
        self.seed()
        self.db = original
        buffer = []
        with mock.patch("ingestion.cli._print_summary", buffer.append):
            code = self.main(["recheck", "--db", awkward, "--auto", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("totals", buffer[0])

    def test_a_missing_database_is_named_rather_than_created(self):
        with self.assertRaises(SystemExit) as raised:
            self.main(["recheck", "--db", os.path.join(self.directory, "absent.sqlite"),
                       "--auto", "--dry-run"])
        self.assertIn("nothing to recheck", str(raised.exception))
        self.assertFalse(os.path.exists(os.path.join(self.directory, "absent.sqlite")))

    def create_closed_wal_copy(
        self, subdir_name, keep_wal=False, keep_shm=False, simulate_close_cleanup=False
    ):
        sub_dir = os.path.join(self.directory, subdir_name)
        os.makedirs(sub_dir)
        wal_db = os.path.join(sub_dir, "copy.sqlite")
        iso = IsoClock()
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        wal_bytes = b""
        shm_bytes = b""
        with mock.patch("ingestion.db.utcnow", iso):
            conn = connect(wal_db)
            try:
                import_cpd(
                    conn,
                    FakeSource(rows),
                    max_pages=20,
                    sortdir="ASC",
                    log=lambda message: None,
                )
                busy, log_frames, checkpointed_frames = conn.execute(
                    "PRAGMA wal_checkpoint(PASSIVE)"
                ).fetchone()
                self.assertEqual(busy, 0)
                self.assertEqual(log_frames, checkpointed_frames)
                with open(wal_db + "-wal", "rb") as wal_handle:
                    wal_bytes = wal_handle.read()
                with open(wal_db + "-shm", "rb") as shm_handle:
                    shm_bytes = shm_handle.read()
            finally:
                conn.close()
                if simulate_close_cleanup:
                    for suffix in ("-wal", "-shm"):
                        companion = wal_db + suffix
                        if os.path.exists(companion):
                            os.remove(companion)
        for suffix, should_keep, payload in (
            ("-wal", keep_wal, wal_bytes),
            ("-shm", keep_shm, shm_bytes),
        ):
            companion = wal_db + suffix
            if should_keep:
                with open(companion, "wb") as handle:
                    handle.write(payload)
            elif os.path.exists(companion):
                os.remove(companion)
        with open(wal_db, "rb") as handle:
            header = handle.read(100)
        self.assertEqual(header[18:20], b"\x02\x02")
        self.assertEqual(os.path.isfile(wal_db + "-wal"), keep_wal)
        self.assertEqual(os.path.isfile(wal_db + "-shm"), keep_shm)
        return sub_dir, wal_db

    def test_a_wal_database_without_its_sidecar_says_what_is_wrong(self):
        # A WAL-format database (header bytes 18..19 == 02 02) missing either regular
        # readable -wal or -shm companion must be refused by --dry-run before calling
        # sqlite3.connect, because some SQLite builds will create missing companion files on
        # a mode=ro open in a writable directory while others fail with a generic "unable to
        # open database file".
        variants = (
            ("neither_companion", False, False, False),
            ("wal_without_shm", True, False, False),
            ("shm_without_wal", False, True, False),
            ("wal_without_shm_after_close_cleanup", True, False, True),
        )
        for name, keep_wal, keep_shm, simulate_cleanup in variants:
            with self.subTest(variant=name):
                sub_dir, copy = self.create_closed_wal_copy(
                    name,
                    keep_wal=keep_wal,
                    keep_shm=keep_shm,
                    simulate_close_cleanup=simulate_cleanup,
                )
                before_entries = sorted(os.listdir(sub_dir))
                before_hashes = {
                    entry: self._file_sha256(os.path.join(sub_dir, entry))
                    for entry in before_entries
                }

                # First run without mocking sqlite3.connect so any accidental connect()
                # would hit disk and create a companion in sub_dir.
                with mock.patch("ingestion.cli.HttpClient", self.no_client), mock.patch(
                    "ingestion.cli.connect", self.no_client
                ), mock.patch(
                    "ingestion.cli.recover_abandoned_runs", self.no_client
                ), mock.patch("ingestion.cli.source_lock", self.no_client):
                    with self.assertRaises(SystemExit) as raised:
                        self.main(["recheck", "--db", copy, "--auto", "--dry-run"])
                message = str(raised.exception)
                self.assertIn("read-only", message)
                self.assertIn("-shm", message)
                # The remedy is a rollback-mode offline copy or an explicit read-write command,
                # never this dry-run command opening the database writable.
                self.assertIn("ingestion status", message)
                self.assertEqual(sorted(os.listdir(sub_dir)), before_entries)
                self.assertEqual(
                    {
                        entry: self._file_sha256(os.path.join(sub_dir, entry))
                        for entry in before_entries
                    },
                    before_hashes,
                )

                # Also verify sqlite3.connect is never invoked during preflight refusal.
                with mock.patch(
                    "ingestion.quality.sqlite3.connect",
                    side_effect=AssertionError("sqlite3.connect must not be called"),
                ):
                    with self.assertRaises(SystemExit) as raised2:
                        self.main(["recheck", "--db", copy, "--auto", "--dry-run"])
                self.assertIn("read-only", str(raised2.exception))
                self.assertIn("-shm", str(raised2.exception))

    def test_a_dry_run_reads_live_wal_only_commits_without_immutable_or_writable_reopen(self):
        live_dir = os.path.join(self.directory, "live_wal")
        os.makedirs(live_dir)
        live_db = os.path.join(live_dir, "vehicles.sqlite")
        iso = IsoClock()
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), ("2023-01-03", 4))
        with mock.patch("ingestion.db.utcnow", iso):
            writer = connect(live_db)
            self.addCleanup(writer.close)
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            writer.execute("PRAGMA wal_autocheckpoint = 0").fetchall()
            main_size_before = os.path.getsize(live_db)
            seeded_run_id = import_cpd(
                writer,
                FakeSource(rows),
                max_pages=20,
                sortdir="ASC",
                log=lambda message: None,
            )["run_id"]
        self.assertEqual(os.path.getsize(live_db), main_size_before)
        self.assertGreater(os.path.getsize(live_db + "-wal"), 0)

        connect_uris = []
        real_sqlite_connect = sqlite3.connect

        def spy_connect(database, *args, **kwargs):
            connect_uris.append(str(database))
            return real_sqlite_connect(database, *args, **kwargs)

        buffer = []
        with mock.patch(
            "ingestion.quality.sqlite3.connect", side_effect=spy_connect
        ), mock.patch("ingestion.cli.HttpClient", self.no_client), mock.patch(
            "ingestion.cli.connect", self.no_client
        ), mock.patch(
            "ingestion.cli.recover_abandoned_runs", self.no_client
        ), mock.patch("ingestion.cli.source_lock", self.no_client), mock.patch(
            "ingestion.cli._print_summary", buffer.append
        ):
            code_auto = self.main(
                ["recheck", "--db", live_db, "--auto", "--dry-run"]
            )
            code_dates = self.main(
                ["recheck", "--db", live_db, "--dates", "2023-01-02", "--dry-run"]
            )
        self.assertEqual(code_auto, 0)
        self.assertEqual(code_dates, 0)
        self.assertEqual(len(connect_uris), 2)
        for uri in connect_uris:
            self.assertIn("mode=ro", uri)
            self.assertNotIn("immutable", uri)
        self.assertEqual(buffer[0]["coverage_run"], seeded_run_id)
        self.assertEqual(
            buffer[1]["dates"], [{"date": "2023-01-02", "held": 4, "pages": 2}]
        )

    def test_an_unknown_run_id_exits_two(self):
        self.seed()
        code = self.main(
            ["recheck", "--db", self.db, "--auto", "--dry-run", "--run", "no-such-run"]
        )
        self.assertEqual(code, 2)

    def test_a_run_that_is_not_the_blank_ascending_traversal_exits_two(self):
        # A descending pass over the same listing meets the dates in the opposite order, so
        # its timestamps describe spans the ascending traversal never read.
        rows = self.seed()
        iso = IsoClock()
        iso.tick(5)
        with mock.patch("ingestion.db.utcnow", iso):
            conn = connect(self.db)
            try:
                descending = import_cpd(
                    conn, FakeSource(list(reversed(rows))), max_pages=20, sortdir="DESC",
                    log=lambda message: None,
                )["run_id"]
            finally:
                self._close_as_rollback(conn, self.db)
        code = self.main(
            ["recheck", "--db", self.db, "--auto", "--dry-run", "--run", descending]
        )
        self.assertEqual(code, 2)
        self.assertIn("not the blank ascending traversal", self.messages)

    @contextlib.contextmanager
    def driven_by(self, factory):
        """Runs the subcommand for real against a fabricated source.

        cli.main builds its own client and reads the real clock, so the rebuild schedule is
        stood down here: what these tests are about is the exit code and what the run row
        records. The schedule and the band check are tested above, on an injected clock.
        """
        with contextlib.ExitStack() as stack:
            for target, replacement in (
                ("ingestion.cli.HttpClient", lambda *args, **kwargs: factory()),
                ("ingestion.recheck.seconds_until_clear", lambda now, need: 0.0),
                ("ingestion.recheck.band_in_span", lambda start, end: False),
                ("ingestion.recheck.FAILED_DATE_BACKOFF_SECONDS", 0.0),
                ("ingestion.cpd.UNREADABLE_RECHECK_SECONDS", 0.0),
                ("ingestion.cli._print_summary", lambda report: None),
            ):
                stack.enter_context(mock.patch(target, replacement))
            yield

    def latest_run(self):
        conn = connect(self.db)
        try:
            row = conn.execute(
                "SELECT * FROM import_runs WHERE source_id = ? "
                "ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (CPD_SOURCE_ID,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    def recheck_dates(self, factory, *dates, **kwargs):
        argv = ["recheck", "--db", self.db, "--dates"] + list(dates)
        for name, value in sorted(kwargs.items()):
            argv += ["--" + name.replace("_", "-"), str(value)]
        with self.driven_by(factory):
            return self.main(argv)

    def test_a_read_that_verifies_exits_zero(self):
        rows = self.seed()
        code = self.recheck_dates(lambda: FakeSource(rows), "2023-01-02")
        self.assertEqual(code, 0)
        self.assertEqual(self.latest_run()["status"], "complete")

    def test_a_date_that_does_not_verify_exits_one(self):
        rows = self.seed()

        def factory():
            source = FakeSource(rows)
            source.rebuild_every_request = True
            return source

        code = self.recheck_dates(factory, "2023-01-02", max_attempts=1)
        self.assertEqual(code, 1)
        run = self.latest_run()
        self.assertEqual(run["status"], "partial")
        self.assertEqual(run["reason"], "dates_unverified")

    def test_a_changed_results_layout_exits_three(self):
        rows = self.seed()

        def factory():
            source = FakeSource(rows)
            source.renamed_column.add(2)
            return source

        code = self.recheck_dates(factory, "2023-01-02")
        self.assertEqual(code, 3)
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")
        self.assertNoIdentifiers()

    def test_a_refused_request_exits_four(self):
        rows = self.seed()

        def factory():
            source = FakeSource(rows)
            source.faults[1] = [AccessDenied("simulated 403")]
            source.faults[2] = [AccessDenied("simulated 403")]
            return source

        code = self.recheck_dates(factory, "2023-01-02")
        self.assertEqual(code, 4)
        run = self.latest_run()
        self.assertEqual(run["status"], "unavailable")
        self.assertEqual(run["reason"], "access_denied")

    def test_three_failed_dates_exit_five(self):
        rows = self.seed()

        def factory():
            source = FakeSource(rows)
            for page in range(1, 5):
                source.faults[page] = [flaky(None, 502)]
            return source

        code = self.recheck_dates(factory, "2023-01-01", "2023-01-02", "2023-01-03")
        self.assertEqual(code, 5)
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "request_failed")
        self.assertEqual(json.loads(run["cursor"])["totals"][STATUS_FAILED], 3)

    def test_an_interrupt_exits_one_hundred_and_thirty(self):
        rows = self.seed()

        def factory():
            source = FakeSource(rows)
            source.faults[2] = [KeyboardInterrupt()]
            return source

        code = self.recheck_dates(factory, "2023-01-02")
        self.assertEqual(code, 130)
        run = self.latest_run()
        self.assertEqual(run["status"], "partial")
        self.assertEqual(run["reason"], "interrupted")

    def assertNoIdentifiers(self):
        blob = (
            self.messages + self.printed + json.dumps(self.latest_run()["cursor"])
        ).upper()
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, blob)

    def test_the_help_states_that_a_collector_must_be_stopped_first(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            with contextlib.suppress(SystemExit):
                cli.build_parser().parse_args(["recheck", "--help"])
        text = " ".join(stream.getvalue().split())
        self.assertIn("stopped first", text)
        self.assertIn("read-only", text)

    def test_a_run_whose_signature_cannot_be_read_is_still_the_latest_run(self):
        # An unreadable signature counts as the broad scope everywhere else; reading it as a
        # recheck here would drop a real run out of the report instead.
        self.seed()
        conn = connect(self.db)
        try:
            conn.execute(
                "UPDATE import_runs SET query_signature = '{not json' WHERE source_id = ?",
                (CPD_SOURCE_ID,),
            )
        finally:
            conn.close()
        buffer = []
        with mock.patch("ingestion.cli._print_summary", buffer.append):
            self.assertEqual(self.main(["status", "--db", self.db]), 0)
        reported = [
            source for source in buffer[0]["sources"] if source["id"] == CPD_SOURCE_ID
        ]
        self.assertIsNotNone(reported[0]["latest_run"])

    def test_a_recheck_run_is_left_out_of_the_status_report(self):
        rows = self.seed()
        conn = connect(self.db)
        try:
            clock = WallClock()
            recheck_id = recheck(
                conn,
                lambda: FakeSource(rows, clock),
                dates=["2023-01-02"],
                log=lambda message: None,
                now=clock.now,
                sleep=clock.sleep,
            )["run_id"]
        finally:
            conn.close()
        buffer = []
        with mock.patch("ingestion.cli._print_summary", buffer.append):
            self.assertEqual(self.main(["status", "--db", self.db]), 0)
        for source in buffer[0]["sources"]:
            if source["id"] == CPD_SOURCE_ID:
                # By id, not by status: a fully verified recheck finishes complete with the
                # same reason a finished traversal does, so a status alone cannot tell the
                # report naming the traversal from the report naming the recheck.
                self.assertEqual(source["latest_run"]["id"], self.seeded)
                self.assertNotEqual(source["latest_run"]["id"], recheck_id)
                self.assertEqual(source["latest_run"]["status"], "complete")
                self.assertEqual(source["latest_run"]["reason"], "traversal_complete")
                self.assertNotIn("query_signature", source["latest_run"])
                self.assertNotIn("cursor", source["latest_run"])

    # ----- recheck --recent -----------------------------------------------------------

    def seed_to_the_boundary(self):
        """A traversal that read both dated pages and then a page with no dated row."""
        iso = IsoClock()
        rows = listing(("2023-01-01", 4), ("2023-01-02", 4), (None, 4))
        with mock.patch("ingestion.db.utcnow", iso):
            conn = connect(self.db)
            try:
                self.seeded = import_cpd(
                    conn, FakeSource(rows), max_pages=20, sortdir="ASC", log=lambda m: None
                )["run_id"]
            finally:
                self._close_as_rollback(conn, self.db)
        return rows

    def in_2023(self):
        return mock.patch("ingestion.recheck.chicago_today", lambda: date_type(2023, 1, 4))

    def test_exactly_one_of_the_three_modes_is_required(self):
        for argv in (
            ["recheck", "--db", self.db, "--recent", "--auto"],
            ["recheck", "--db", self.db, "--recent", "--dates", "2023-01-01"],
            ["recheck", "--db", self.db],
        ):
            with self.assertRaises(SystemExit):
                self.main(argv)

    def test_the_lookback_is_bounded_and_belongs_to_recent(self):
        for argv in (
            ["recheck", "--db", self.db, "--auto", "--lookback", "3"],
            ["recheck", "--db", self.db, "--recent", "--lookback", "-1"],
            ["recheck", "--db", self.db, "--recent", "--lookback", "61"],
        ):
            with self.assertRaises(SystemExit):
                self.main(argv)

    def test_geocode_is_refused_with_a_dry_run(self):
        with self.assertRaises(SystemExit):
            self.main(["recheck", "--db", self.db, "--auto", "--dry-run", "--geocode"])

    def test_the_recent_dry_run_writes_nothing_takes_no_lock_and_builds_no_client(self):
        self.seed_to_the_boundary()
        before = os.path.getmtime(self.db)
        buffer = []
        with self.in_2023(), mock.patch("ingestion.cli.HttpClient", self.no_client):
            with mock.patch("ingestion.cli._print_summary", buffer.append):
                with mock.patch("ingestion.cli.connect", self.no_client):
                    code = self.main(
                        ["recheck", "--db", self.db, "--recent", "--lookback", "1", "--dry-run"]
                    )
        self.assertEqual(code, 0)
        self.assertEqual(os.path.getmtime(self.db), before)
        report = buffer[0]
        self.assertEqual(
            [entry["date"] for entry in report["dates"]],
            ["2023-01-02", "2023-01-03", "2023-01-04"],
        )
        self.assertEqual(report["totals"]["floor_rows"], 4)
        self.assertEqual(report["totals"]["retired"], 0)
        self.assertEqual(report["coverage_run"], self.seeded)
        # An operator reading the plan is told the rows will not be on the map yet.
        self.assertIn("geocode", report["note"])
        self.assertFalse(
            os.path.exists(os.path.join(self.directory, ".vehicles.sqlite.cpd-find-my-car.lock"))
        )

    def test_the_recent_dry_run_of_a_traversal_short_of_the_boundary_exits_two(self):
        self.seed()
        code = self.main(["recheck", "--db", self.db, "--recent", "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("dated boundary", self.messages)

    def test_a_recent_run_exits_zero_and_records_its_window(self):
        rows = self.seed_to_the_boundary()
        with self.in_2023():
            code = self.recheck_recent(lambda: FakeSource(rows), lookback=1)
        self.assertEqual(code, 0)
        run = self.latest_run()
        self.assertEqual(json.loads(run["query_signature"])["mode"], "recheck")
        self.assertEqual(json.loads(run["cursor"])["recent"]["lookback"], 1)

    def recheck_recent(self, factory, *extra, **kwargs):
        argv = ["recheck", "--db", self.db, "--recent"] + list(extra)
        for name, value in sorted(kwargs.items()):
            argv += ["--" + name.replace("_", "-"), str(value)]
        with self.driven_by(factory):
            return self.main(argv)

    def test_geocode_runs_once_after_a_real_run_and_never_on_a_refused_dry_run(self):
        rows = self.seed_to_the_boundary()
        calls = []
        with self.in_2023(), mock.patch("ingestion.cli._run_geocode", lambda *a: calls.append(a)):
            self.assertEqual(
                self.recheck_recent(lambda: FakeSource(rows), "--geocode", lookback=1), 0
            )
            self.assertEqual(len(calls), 1)
            with self.assertRaises(SystemExit):
                self.main(["recheck", "--db", self.db, "--recent", "--dry-run", "--geocode"])
        self.assertEqual(len(calls), 1)

    def test_the_help_says_recent_rows_stay_unmapped_until_a_geocode_pass(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            with contextlib.suppress(SystemExit):
                cli.build_parser().parse_args(["recheck", "--help"])
        text = " ".join(stream.getvalue().split())
        self.assertIn("--recent", text)
        self.assertIn("unmapped until a geocode pass", text)


if __name__ == "__main__":
    unittest.main()
