"""Incremental head refresh: synthetic listing, no network, no waiting.

Every identifier is invented (see tests/test_recheck.py fixtures) and PAGE_SIZE is patched to
four so a four-row page is a full page. The fake source serves a default-ordered listing and
rejects any request that is not the complete blank filter set with sort/sortdir omitted.
"""

import json
import os
import shutil
import tempfile
import unittest
from datetime import date as date_type
from unittest import mock
from urllib.parse import parse_qs, urlparse

from ingestion import CPD_SOURCE_ID, cpd, cpd_incremental as inc, db, recheck, refresh
from ingestion.cpd_incremental import IncrementalStateError, import_newest
from ingestion.db import (
    INCREMENTAL_SCOPE,
    connect,
    ensure_salt,
    find_resumable_run,
    signature_scope,
    upsert_event,
)
from ingestion.http_client import AccessDenied, RequestFailed, Response
from ingestion.normalize import ParseError, public_id
from tests.test_cpd_incremental_refresh import IncrementalRefreshCase, Listing
from tests.test_recheck import ERROR_PAGE, FIXTURE_PAGE_SIZE, render, source_row

TODAY = date_type(2026, 10, 15)
DATED = "2026-10-15"
PS = FIXTURE_PAGE_SIZE
STATE_KEYS = inc._STATE_KEYS


def rows_from(start, count, iso=DATED):
    return [source_row(start + i, iso) for i in range(count)]


def stop_page(old_page):
    """The page a batch decision lands on: 11, then every fifth page."""
    return 11 if old_page <= 11 else 11 + 5 * (-(-(old_page - 11) // 5))


class FakeSource:
    """A default-ordered listing. ``overrides`` may replace what a page number serves."""

    def __init__(self, rows, overrides=None, totals=None):
        self.rows = rows
        self.overrides = overrides or {}
        self.totals = totals or {}
        self.requested = []
        self.fail = {}

    def get(self, url):
        query = parse_qs(urlparse(url).query, keep_blank_values=True)
        assert "sort" not in query and "sortdir" not in query, url
        for name in ("VIN", "LCS_PLT", "LCS_PLT_ST", "YEAR", "MAKE", "RD_NUM", "RECORD_TYPE",
                     "TOP_COLOR", "BOTTOM_COLOR"):
            assert query.get(name) == [""], (name, url)
        assert query["submit"] == ["Results"]
        page = int(query["page"][0])
        self.requested.append(page)
        if page in self.fail:
            raise self.fail[page]
        size = FIXTURE_PAGE_SIZE
        if page in self.overrides:
            chunk = self.overrides[page]
            rows = chunk if isinstance(chunk, list) else None
            if rows is None:
                return Response(200, chunk, url)
        else:
            rows = self.rows[(page - 1) * size : page * size]
        total = self.totals.get(page, len(self.rows))
        more = len(rows) == size and (page * size) < total
        return Response(200, render(rows, page, total, more), url)


class IncrementalCase(unittest.TestCase):
    def setUp(self):
        for target, value in (("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE),):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.directory = tempfile.mkdtemp(prefix="cva-inc-test-")
        self.db = os.path.join(self.directory, "vehicles.sqlite")
        self.conn = connect(self.db)
        self.logged = []

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def hold(self, rows):
        salt = ensure_salt(self.conn)
        for fields in rows:
            record = cpd.to_record(fields, TODAY)
            upsert_event(
                self.conn, record, public_id(salt, record.source_id, record.source_row_key), False
            )

    def run_inc(self, source, **kwargs):
        options = {"log": self.logged.append, "today": TODAY}
        options.update(kwargs)
        return import_newest(self.conn, source, **options)

    def run_row(self, run_id):
        return self.conn.execute("SELECT * FROM import_runs WHERE id = ?", (run_id,)).fetchone()

    def cursor(self, run_id):
        return json.loads(self.run_row(run_id)["cursor"] or "{}")

    def state(self, run_id):
        cursor = self.cursor(run_id)
        return {key: cursor[key] for key in STATE_KEYS if key in cursor}

    def alter_cursor(self, run_id, **changes):
        cursor = self.cursor(run_id)
        for key, value in changes.items():
            if value is KeyError:
                cursor.pop(key, None)
            else:
                cursor[key] = value
        self.conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?", (json.dumps(cursor), run_id)
        )

    def count(self):
        return self.conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]

    def run_count(self):
        return self.conn.execute("SELECT COUNT(*) AS n FROM import_runs").fetchone()["n"]

    def fresh_database(self):
        """Replaces the connection with one on an empty database (subtests that must not mix runs)."""
        directory = tempfile.mkdtemp(prefix="cva-inc-fresh-")
        self.addCleanup(shutil.rmtree, directory, True)
        self.conn.close()
        self.conn = connect(os.path.join(directory, "vehicles.sqlite"))

    def stored_keys(self):
        return {r["source_row_key"] for r in self.conn.execute("SELECT source_row_key FROM events")}

    def keys_of(self, rows):
        return {cpd.to_record(row, TODAY).source_row_key for row in rows}

    def backlog(self, new_pages, old_pages=8, first=1):
        """``new_pages`` pages of unseen rows, then ``old_pages`` pages the database already holds."""
        old = rows_from(first + 100_000, PS * old_pages)
        self.hold(old)
        return rows_from(first, PS * new_pages) + old

    def listing_with_old_at(self, base, old_page, tail_pages=20):
        """Unseen rows throughout, except one row on ``old_page`` that the database held."""
        old = source_row(base + 900_000, DATED)
        self.hold([old])
        rows = rows_from(base, PS * (old_page + tail_pages))
        rows[(old_page - 1) * PS] = old
        return rows


class ContractTests(IncrementalCase):
    def test_default_url_has_full_blank_filters_and_no_sort(self):
        query = parse_qs(urlparse(cpd.build_default_order_url(7)).query, keep_blank_values=True)
        self.assertNotIn("sort", query)
        self.assertNotIn("sortdir", query)
        self.assertEqual(query["page"], ["7"])
        self.assertEqual(query["RECORD_TYPE"], [""])
        # The historical builder is unchanged.
        old = parse_qs(urlparse(cpd.build_url(7, None, "ASC")).query)
        self.assertEqual((old["sort"], old["sortdir"]), (["TOW_DATE"], ["ASC"]))

    def test_signature_is_isolated_and_marks_source_default_ordering(self):
        sig = inc.incremental_signature()
        self.assertEqual(signature_scope(sig), INCREMENTAL_SCOPE)
        self.assertEqual((sig["sort"], sig["sortdir"]), ("SOURCE_DEFAULT", "SOURCE_DEFAULT"))
        self.assertEqual(sig["mode"], "incremental")
        self.assertEqual(sig["algorithm"], "batch_any_baseline_v2")
        self.assertNotIn("overlap_pages", sig)
        self.assertNotIn(sig["sortdir"], cpd.SORT_DIRECTIONS)
        self.assertFalse(recheck.is_coverage_signature(sig))
        self.assertFalse(recheck.is_recheck_signature(sig))
        self.assertTrue(inc.is_incremental_signature(sig))

    def test_incremental_run_is_never_a_historical_or_recheck_run(self):
        self.hold(rows_from(1, 44))
        self.run_inc(FakeSource(rows_from(1, 60)))
        self.assertIsNone(find_resumable_run(self.conn, CPD_SOURCE_ID, ""))
        with self.assertRaises(recheck.NoCoverageRun):
            recheck.coverage_run(self.conn)

    def test_plan_is_read_only(self):
        before = self.run_count()
        plan = inc.plan_incremental(self.conn)
        self.assertTrue(plan["available"])
        self.assertEqual((plan["first_pages"], plan["extend_pages"]), (11, 5))
        self.assertFalse(plan["max_dates_applies"])
        self.assertEqual((plan["blocked"], plan["blocked_reason"], plan["would_request"]), (False, None, True))
        self.assertFalse(plan["resumes_incomplete_run"])
        self.assertEqual(before, self.run_count())

    def test_new_reason_is_a_safe_ledger_reason(self):
        from ingestion import quality

        for reason in ("overlap_reached", "ordering_unverified", "baseline_invalid", "resume_unverified"):
            self.assertIn(reason, quality.VALID_RUN_REASONS)


class StopRuleTests(IncrementalCase):
    """First 11 pages; if none of them held a pre-baseline row, 5 more at a time."""

    def test_all_known_stops_exactly_at_page_11(self):
        rows = rows_from(1, 4 * 20)
        self.hold(rows)
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(summary["rows_beyond_baseline"], 0)

    def test_one_old_row_anywhere_decides_only_when_its_batch_completes(self):
        # A single stray old row among otherwise unseen rows counts. It is decided at the end of
        # its batch (page 11, then 16, 21, 26, 31) and not a page earlier: 12..16 stops at 16
        # even when its last two pages are entirely new.
        cases = (1, 2, 6, 11, 12, 13, 16, 17, 21, 22, 26, 27)
        for index, old_page in enumerate(cases):
            with self.subTest(old_page=old_page):
                rows = self.listing_with_old_at(10_000 * (index + 1), old_page)
                source = FakeSource(rows)
                summary = self.run_inc(source)
                stop = stop_page(old_page)
                self.assertEqual(source.requested, list(range(1, stop + 1)))
                self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
                self.assertEqual(summary["rows_in_baseline"], 1)
                self.assertEqual(summary["rows_beyond_baseline"], PS * stop - 1)

    def test_all_new_pages_extend_five_at_a_time(self):
        rows = rows_from(1, PS * 40)
        source = FakeSource(rows)
        summary = self.run_inc(source, max_pages=21)
        # Nothing old anywhere: the walk goes on past 11, 16 and 21 until something stops it.
        self.assertEqual(source.requested, list(range(1, 22)))
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "budget_reached"))

    def test_mixed_stray_old_row_counts(self):
        old = rows_from(1000, 4 * 10)
        self.hold(old)
        stray = old[0]
        rows = rows_from(1, 40) + [stray] + rows_from(500, 3) + old[4:]
        source = FakeSource(rows)
        summary = self.run_inc(source)
        # The stray row is on page 11, the end of the first batch.
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual(summary["reason"], "overlap_reached")

    def test_duplicate_old_pages_are_just_old_rows(self):
        base = rows_from(1, 4 * 9)
        dup = rows_from(900, 4)
        self.hold(dup)
        rows = base + dup + dup + rows_from(2000, 4 * 8)
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual(summary["reason"], "overlap_reached")

    def test_rows_this_run_wrote_never_stop_it(self):
        first = rows_from(1, 44)
        # Pages 12..16 re-serve rows this very run wrote: they are beyond the baseline.
        rows = first + first[:20]
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(summary["reason"], "traversal_complete")
        self.assertEqual(source.requested[-1], 16)
        self.assertEqual(summary["rows_in_baseline"], 0)

    def test_short_page_is_source_end_not_an_overlap(self):
        rows = rows_from(1, 4 * 10 + 2)
        self.hold(rows)
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))

    def test_maxid_baseline_not_timestamp(self):
        self.hold(rows_from(1, 8))
        self.conn.execute("UPDATE events SET first_seen_at = '2026-10-15T00:00:00Z'")
        newer = rows_from(100, 4)
        self.hold(newer)
        self.conn.execute("UPDATE events SET first_seen_at = '2026-10-15T00:00:00Z'")
        top = inc.max_event_id(self.conn)
        # The run starts after both groups exist; both are old by id even with equal timestamps.
        source = FakeSource(rows_from(1, 8) + newer + rows_from(500, 4))
        summary = self.run_inc(source)
        self.assertEqual(summary["rows_in_baseline"], 12)
        self.assertEqual(summary["rows_beyond_baseline"], 4)
        self.assertEqual(self.cursor(summary["run_id"])["baseline_max_id"], top)

    def test_old_row_corrections_are_applied(self):
        old = rows_from(1, 4 * 12)
        self.hold(old)
        changed = dict(old[0], vehicle_make="CHGD")
        source = FakeSource([changed] + old[1:])
        self.run_inc(source)
        row = self.conn.execute("SELECT vehicle_make FROM events ORDER BY id LIMIT 1").fetchone()
        self.assertEqual(row["vehicle_make"], "CHGD")

    def test_changing_total_count_never_completes_early(self):
        new = rows_from(1, 4 * 12)
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        rows = new + old
        totals = {page: len(rows) + page for page in range(1, 30)}  # drifts every response
        source = FakeSource(rows, totals=totals)
        summary = self.run_inc(source)
        self.assertEqual(source.requested[-1], 16)  # the first batch end after the first old row
        self.assertEqual(summary["reason"], "overlap_reached")

    def test_true_short_tail_is_source_end_and_no_page_is_fabricated(self):
        rows = rows_from(1, 4 * 5 + 2)
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertEqual(summary["pages_committed"], 6)
        self.assertEqual(source.requested, list(range(1, 7)))  # nothing asked for beyond the end

    def test_unknown_record_type_is_kept_and_the_walk_goes_on(self):
        rows = rows_from(1, 8)
        rows[3] = dict(rows[3], record_type="ZZTEST")
        summary = self.run_inc(FakeSource(rows))
        self.assertEqual(summary["reason"], "traversal_complete")
        types = {r["record_type"] for r in self.conn.execute("SELECT record_type FROM events")}
        self.assertIn("ZZTEST", types)


class HeadGuardTests(IncrementalCase):
    def test_no_dated_rows_in_first_eleven_pages_is_bounded_ordering_unverified(self):
        rows = [source_row(i, None) for i in range(1, 4 * 40 + 1)]
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "ordering_unverified"))
        # Nothing past the guard was walked, and the next attempt is just as bounded.
        self.assertEqual(self.state(summary["run_id"]), {})
        self.assertEqual(self.cursor(summary["run_id"])["walk_reset"], "ordering_unverified")
        again_source = FakeSource(rows)
        again = self.run_inc(again_source)
        self.assertEqual(again["run_id"], summary["run_id"])
        self.assertEqual(again_source.requested, list(range(1, 12)))
        self.assertEqual(again["reason"], "ordering_unverified")
        self.assertEqual(self.count(), 4 * 11)

    def test_future_dated_rows_are_not_accepted_dates(self):
        rows = [source_row(i, "2099-01-01") for i in range(1, 4 * 20 + 1)]
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual(summary["reason"], "ordering_unverified")

    def test_undated_rows_among_dated_pages_are_fine(self):
        rows = rows_from(1, 4 * 11)
        rows[3] = source_row(777, None)
        self.hold(rows)
        source = FakeSource(rows + rows_from(2000, 8))
        summary = self.run_inc(source)
        self.assertEqual(summary["reason"], "overlap_reached")


class FaultTests(IncrementalCase):
    def test_parse_fault_fails_run_and_keeps_committed_pages(self):
        source = FakeSource(rows_from(1, 40), overrides={3: "<html><body>nothing</body></html>"})
        with self.assertRaises(ParseError):
            self.run_inc(source)
        row = self.conn.execute("SELECT * FROM import_runs").fetchone()
        self.assertEqual((row["status"], row["reason"]), ("failed", "schema_changed"))
        self.assertEqual(row["pages_committed"], 2)

    def test_no_results_page_is_not_fabricated_success(self):
        source = FakeSource(rows_from(1, 40), overrides={1: ERROR_PAGE})
        with self.assertRaises(cpd.TransientSourceFault):
            self.run_inc(source)
        row = self.conn.execute("SELECT * FROM import_runs").fetchone()
        self.assertEqual((row["status"], row["reason"]), ("failed", "source_fault"))

    def test_request_failure_and_access_denied(self):
        source = FakeSource(rows_from(1, 40))
        source.fail[2] = RequestFailed("x", statuses=(500, 500))
        with self.assertRaises(RequestFailed):
            self.run_inc(source)
        # A 500 page is never skipped: the run failed at page 2 with page 1 committed.
        self.assertEqual(source.requested, [1, 2])
        self.assertEqual(self.conn.execute("SELECT reason FROM import_runs").fetchone()[0], "request_failed")
        source = FakeSource(rows_from(1, 40))
        source.fail[1] = AccessDenied("denied")
        with self.assertRaises(AccessDenied):
            self.run_inc(source)
        statuses = [r["status"] for r in self.conn.execute("SELECT status FROM import_runs ORDER BY rowid")]
        self.assertEqual(statuses[-1], "unavailable")

    def test_cancellation_is_partial_interrupted(self):
        source = FakeSource(rows_from(1, 80))

        def stop():
            return len(source.requested) >= 3

        summary = self.run_inc(source, should_stop=stop)
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
        self.assertEqual(source.requested, [1, 2, 3])

    def test_page_transaction_is_atomic_and_keeps_the_last_valid_checkpoint(self):
        source = FakeSource(rows_from(1, 80))
        real = cpd.commit_records
        state = {"n": 0}

        def flaky(conn, run, records, salt, cursor):
            state["n"] += 1
            if state["n"] == 2:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("ROLLBACK")
                raise RuntimeError("synthetic commit failure")
            return real(conn, run, records, salt, cursor)

        with mock.patch("ingestion.cpd.commit_records", flaky):
            with self.assertRaises(RuntimeError):
                self.run_inc(source)
        row = self.conn.execute("SELECT * FROM import_runs").fetchone()
        self.assertEqual(row["pages_committed"], 1)
        self.assertEqual(self.count(), FIXTURE_PAGE_SIZE)
        saved = self.state(row["id"])
        # The checkpoint that survived is page 1's, whole: its rows, anchors and batch together.
        self.assertEqual((saved["deep_next_page"], saved["deep_batch_done"]), (2, 1))
        self.assertEqual(saved["deep_anchor"]["o"], 0)
        self.assertEqual(saved["head_anchor"]["o"], 0)

    def test_fault_in_a_replay_page_fails_the_run_and_keeps_the_saved_position(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        source = FakeSource(rows, overrides={11: "<html><body>nothing</body></html>"})
        with self.assertRaises(ParseError):
            self.run_inc(source)
        self.assertEqual(source.requested, [1, 11])
        row = self.run_row(first["run_id"])
        self.assertEqual((row["status"], row["reason"]), ("failed", "schema_changed"))
        self.assertEqual(self.state(first["run_id"]), saved)


class DeepProgressTests(IncrementalCase):
    """A budget that ends long before the overlap must still make progress run over run."""

    def test_small_budget_over_many_invocations_reaches_the_fixed_baseline(self):
        rows = self.backlog(40)  # 40 unseen pages, then held rows from page 41
        baseline = inc.max_event_id(self.conn)
        run_id = None
        next_pages = []
        requested = []
        for _ in range(30):
            source = FakeSource(rows)
            summary = self.run_inc(source, max_pages=12)
            requested.append(source.requested)
            run_id = run_id or summary["run_id"]
            self.assertEqual(summary["run_id"], run_id)
            self.assertEqual(source.requested[0], 1)  # the head is refreshed every time
            self.assertEqual(self.cursor(run_id)["baseline_max_id"], baseline)  # never moves
            if summary["status"] == "complete":
                break
            self.assertEqual((summary["status"], summary["reason"]), ("partial", "budget_reached"))
            next_pages.append(self.state(run_id)["deep_next_page"])
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(next_pages, sorted(set(next_pages)))  # strictly forward every time
        self.assertEqual(next_pages[0], 13)
        self.assertLess(len(next_pages), 8)  # about nine new pages per invocation, not one
        # The second invocation: head page 1, replay two pages before the saved position, then
        # nine forward pages. Nothing between page 1 and the replay is re-read.
        self.assertEqual(requested[0], list(range(1, 13)))
        self.assertEqual(requested[1], [1, 11, 12] + list(range(13, 22)))
        self.assertEqual(self.run_count(), 1)
        # Every unseen row was collected exactly once.
        self.assertTrue(self.keys_of(rows[: PS * 40]) <= self.stored_keys())

    def test_budget_below_head_replay_and_one_page_cannot_advance_and_keeps_the_cursor(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        source = FakeSource(rows)
        again = self.run_inc(source, max_pages=3)  # head, then two replay pages, nothing forward
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual((again["status"], again["reason"]), ("partial", "budget_reached"))
        self.assertEqual((again["head_pages"], again["replay_pages"], again["forward_pages"]), (1, 2, 0))
        self.assertEqual(self.state(first["run_id"]), saved)

    def test_replay_is_bounded_by_the_budget_a_crash_and_a_fault_without_replacing_the_cursor(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        run_id = first["run_id"]
        saved = self.state(run_id)

        # A request budget that ends mid-replay.
        source = FakeSource(rows)
        self.run_inc(source, max_pages=2)
        self.assertEqual(source.requested, [1, 11])
        self.assertEqual(self.state(run_id), saved)

        # A source fault mid-replay.
        source = FakeSource(rows)
        source.fail[12] = RequestFailed("x", statuses=(500, 500))
        with self.assertRaises(RequestFailed):
            self.run_inc(source)
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual(self.state(run_id), saved)

        # A crash mid-replay, after two replay-phase commits.
        real = cpd.commit_records
        calls = {"n": 0}

        def crashing(conn, run, records, salt, cursor):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("synthetic crash")
            return real(conn, run, records, salt, cursor)

        with mock.patch("ingestion.cpd.commit_records", crashing):
            with self.assertRaises(RuntimeError):
                self.run_inc(FakeSource(rows))
        self.assertEqual(self.state(run_id), saved)

        # The valid cursor survived all three, so an undisturbed invocation carries on from it.
        final = self.run_inc(FakeSource(rows))
        self.assertEqual(final["run_id"], run_id)
        self.assertEqual((final["status"], final["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(self.run_count(), 1)

    def test_pausing_a_five_page_batch_after_one_to_four_pages_resumes_its_bookkeeping(self):
        # (old page, pages decided at): the old row is in the paused part, or still ahead of it,
        # or in the batch after.
        cases = (
            ("early", 12, 16),
            ("late", 16, 16),
            ("next", 17, 21),
        )
        base = 0
        for done in (1, 2, 3, 4):
            for label, old_page, decided_at in cases:
                with self.subTest(done=done, old=label):
                    base += 10_000
                    rows = self.listing_with_old_at(base, old_page)
                    first_source = FakeSource(rows)
                    first = self.run_inc(first_source, max_pages=11 + done)
                    saved = self.state(first["run_id"])
                    self.assertEqual(
                        (saved["deep_batch_size"], saved["deep_batch_done"]), (5, done)
                    )
                    self.assertEqual(saved["deep_batch_has_old"], old_page <= 11 + done)
                    self.assertEqual(saved["deep_next_page"], 11 + done + 1)
                    second_source = FakeSource(rows)
                    second = self.run_inc(second_source)
                    self.assertEqual(second["run_id"], first["run_id"])
                    self.assertEqual((second["status"], second["reason"]), ("complete", "overlap_reached"))
                    # Head page, the whole five-page window around the saved page, then forward
                    # to where the batch is decided: a decision inside the window is taken from
                    # the pages already read, but the window itself is always read in full first.
                    self.assertEqual(second_source.requested[0], 1)
                    window_end = 11 + done + 3
                    self.assertEqual(second_source.requested[-1], max(decided_at, window_end))
                    # Two pages proved the position; window pages after the decision were read
                    # but never became forward progress, so they stay replay pages.
                    self.assertEqual(second["replay_pages"], 2 + max(0, window_end - decided_at))

    def test_pausing_the_first_eleven_page_batch_keeps_its_date_evidence(self):
        rows = rows_from(1, PS * 30)
        first = self.run_inc(FakeSource(rows), max_pages=4)
        saved = self.state(first["run_id"])
        self.assertEqual((saved["deep_batch_size"], saved["deep_batch_done"]), (11, 4))
        self.assertEqual(saved["deep_dated"], 16)
        # Undated rows resumed after dated ones do not trip the head guard.
        mixed = rows[: PS * 4] + [source_row(900_000 + i, None) for i in range(PS * 26)]
        second = self.run_inc(FakeSource(mixed), max_pages=14)
        self.assertEqual(second["run_id"], first["run_id"])
        # Pages 5..11 are undated, but the four dated pages already read count: the guard that
        # would have said ordering_unverified did not fire.
        self.assertEqual(second["reason"], "budget_reached")
        self.assertEqual(self.state(first["run_id"])["deep_batch_size"], 5)

    def test_both_anchors_rotate_together_and_only_when_forward_progress_advances(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        run_id = first["run_id"]
        before = self.state(run_id)
        fresh = rows_from(5000, 7)  # seven rows prepended: not a page multiple
        grown = fresh + rows
        # Head (pages 1-3 reach the saved head, now at ordinal 7) plus four of the five window
        # pages 12..16: the anchor is not proven unique yet, so neither anchor, nor the
        # position, nor the batch moves.
        source = FakeSource(grown)
        self.run_inc(source, max_pages=7)
        self.assertEqual(source.requested, [1, 2, 3, 12, 13, 14, 15])
        self.assertEqual(self.state(run_id), before)
        # The whole window proves the position; its pages past the anchor (the boundary page
        # 14 is processed whole) are then the first forward pages, read once: both anchors
        # rotate in one commit with each of them.
        source = FakeSource(grown)
        self.run_inc(source, max_pages=8)
        self.assertEqual(source.requested, [1, 2, 3, 12, 13, 14, 15, 16])
        after = self.state(run_id)
        salt = ensure_salt(self.conn)
        head_ids = [
            public_id(salt, CPD_SOURCE_ID, cpd.to_record(row, TODAY).source_row_key) for row in fresh[:PS]
        ]
        self.assertEqual(after["head_anchor"], inc.make_anchor(head_ids, 0))
        self.assertNotEqual(after["head_anchor"], before["head_anchor"])
        self.assertEqual(after["head_anchor"]["o"], 0)
        # Seven rows moved the deep position down: it was page 12 and the pages 14..16 were
        # processed as forward progress, so the saved rows are page 16's.
        self.assertEqual((after["deep_anchor"]["o"], after["deep_next_page"]), (15 * PS, 17))
        self.assertEqual((after["deep_batch_size"], after["deep_batch_done"]), (5, 4))

    def test_prepended_rows_over_eleven_pages_and_off_a_page_boundary_connect_before_the_jump(self):
        for index, added in enumerate((2, 4, 12, 47, 4 * 13)):
            with self.subTest(prepended=added):
                directory = tempfile.mkdtemp(prefix="cva-inc-growth-")
                self.addCleanup(shutil.rmtree, directory, True)
                self.conn.close()
                self.conn = connect(os.path.join(directory, "vehicles.sqlite"))
                rows = self.backlog(40)
                first = self.run_inc(FakeSource(rows), max_pages=20)
                self.assertEqual(first["status"], "partial")
                fresh = rows_from(5000 + 1000 * index, added)
                source = FakeSource(fresh + rows)
                second = self.run_inc(source, max_pages=200)
                self.assertEqual((second["status"], second["reason"]), ("complete", "overlap_reached"))
                head = (added + PS - 1) // PS + 1  # the page that holds the end of the saved head
                self.assertEqual(source.requested[:head], list(range(1, head + 1)))
                # After the head is connected there is exactly one jump forward, never a gap
                # inside the head and never a second search.
                after = source.requested[head:]
                self.assertEqual(after, sorted(after))
                self.assertGreater(after[0], head)
                # No row of the new prefix, and none between it and the old position, is missed.
                self.assertTrue(self.keys_of(fresh + rows[: PS * 40]) <= self.stored_keys())

    def test_head_that_cannot_connect_walks_contiguously_and_never_jumps(self):
        rows = self.backlog(40)
        self.run_inc(FakeSource(rows), max_pages=12)
        # The saved head's first rows were edited: there is nothing to connect to.
        changed = [source_row(300_000 + i, DATED) for i in range(PS)] + rows[PS:]
        source = FakeSource(changed)
        second = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 42)))
        self.assertEqual((second["status"], second["reason"]), ("complete", "overlap_reached"))
        self.assertEqual((second["replay_pages"], second["head_pages"]), (0, 41))

    def test_unconnected_head_reaching_the_listing_end_is_a_contiguous_source_end(self):
        rows = self.backlog(40)
        self.run_inc(FakeSource(rows), max_pages=12)
        # The saved head cannot be found and the listing is now short: the walk from the top
        # reached the true end, so that end is accepted.
        changed = rows_from(300_000, PS) + rows[PS : PS * 8]
        source = FakeSource(changed)
        second = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 9)))
        self.assertEqual((second["status"], second["reason"]), ("complete", "traversal_complete"))


class UnverifiedResumeTests(IncrementalCase):
    def test_missing_deep_anchor_is_a_bounded_partial_with_the_state_preserved(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        baseline = self.cursor(first["run_id"])["baseline_max_id"]
        # The rows the saved position ended on are gone from the listing.
        changed = rows[: 11 * PS] + rows_from(700_000, PS) + rows[12 * PS :]
        for _ in range(2):
            source = FakeSource(changed)
            summary = self.run_inc(source)
            self.assertEqual((summary["status"], summary["reason"]), ("partial", "resume_unverified"))
            self.assertEqual(source.requested, [1] + list(range(11, 16)))  # one head, five window
            self.assertEqual(summary["forward_pages"], 0)
            self.assertEqual(self.state(first["run_id"]), saved)
            self.assertEqual(self.cursor(first["run_id"])["baseline_max_id"], baseline)
        row = self.run_row(first["run_id"])
        self.assertEqual((row["status"], row["reason"]), ("partial", "resume_unverified"))

    def test_ambiguous_deep_anchor_is_unverified(self):
        page = rows_from(80_000, PS)
        old = rows_from(100_000, PS * 8)
        self.hold(old)
        rows = rows_from(1, PS * 10) + page + page + rows_from(200_000, PS * 28) + old
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "resume_unverified"))
        self.assertEqual(self.state(first["run_id"]), saved)

    def test_a_listing_that_ends_before_the_saved_position_is_not_accepted_as_the_end(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        # The head still connects, but the listing now stops on the page the replay starts on.
        source = FakeSource(rows[: PS * 11])
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 11])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "resume_unverified"))
        self.assertEqual(self.state(first["run_id"]), saved)

    def test_an_empty_replay_page_is_not_a_source_end(self):
        rows = self.backlog(40)
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        # The head still connects, but the listing is now far shorter than the saved position.
        source = FakeSource(rows[: PS * 8])
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 11])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "resume_unverified"))
        self.assertEqual(self.state(first["run_id"]), saved)


class ResumeTests(IncrementalCase):
    def test_interrupted_run_keeps_exact_baseline_and_continues_from_the_saved_position(self):
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        baseline = inc.max_event_id(self.conn)
        fresh = rows_from(1, 4 * 12)
        rows = fresh + old
        first = self.run_inc(FakeSource(rows), max_pages=3)
        self.assertEqual((first["status"], first["reason"]), ("partial", "budget_reached"))
        run_id = first["run_id"]
        self.assertEqual(self.cursor(run_id)["baseline_max_id"], baseline)

        source = FakeSource(rows)
        second = self.run_inc(source)
        self.assertEqual(second["run_id"], run_id)
        self.assertTrue(second["resumed"])
        self.assertEqual(source.requested[0], 1)  # the head is read first, then the saved place
        self.assertEqual(source.requested, [1, 2, 3] + list(range(4, 17)))
        self.assertEqual(self.cursor(run_id)["baseline_max_id"], baseline)
        # Rows the incomplete first attempt wrote were not promoted into the baseline.
        self.assertEqual(second["rows_beyond_baseline"], 4 * 12)
        # Counts are per-invocation deltas, not the run's cumulative totals. A commit is counted
        # per page written: the three window pages past the saved anchor (4..6) were written
        # while proving the position and again as forward progress.
        self.assertEqual(second["pages_committed"], len(source.requested) + 3)
        self.assertEqual(self.run_row(run_id)["pages_committed"], 3 + len(source.requested) + 3)
        self.assertEqual(
            (second["head_pages"], second["replay_pages"], second["forward_pages"]), (1, 2, 13)
        )
        self.assertEqual(second["requests"], 16)
        self.assertEqual(second["reason"], "overlap_reached")

    def test_resume_needs_no_private_state_file(self):
        # Resume is discovered from the database ledger alone.
        self.hold(rows_from(1000, 40))
        rows = rows_from(1, 60) + rows_from(1000, 40)
        first = self.run_inc(FakeSource(rows), max_pages=2)
        self.assertFalse(os.path.exists(self.db + ".state"))
        again = self.run_inc(FakeSource(rows))
        self.assertEqual(again["run_id"], first["run_id"])

    def test_completed_run_is_not_resumed(self):
        rows = rows_from(1, 4 * 3 + 1)
        first = self.run_inc(FakeSource(rows))
        second = self.run_inc(FakeSource(rows))
        self.assertNotEqual(first["run_id"], second["run_id"])
        # The second run's baseline now includes the first run's rows.
        self.assertEqual(second["rows_beyond_baseline"], 0)

    def test_missing_baseline_before_any_write_is_established(self):
        rows = rows_from(1, 80)
        run = inc.resume_or_start_run(self.conn, CPD_SOURCE_ID, inc.incremental_signature())
        self.conn.execute("UPDATE import_runs SET status='partial' WHERE id = ?", (run.id,))
        summary = self.run_inc(FakeSource(rows), max_pages=1)
        self.assertEqual(summary["run_id"], run.id)
        self.assertIn("baseline_max_id", self.cursor(run.id))
        self.assertEqual(self.cursor(run.id)["algorithm"], inc.ALGORITHM)


class RetiredCandidateTests(IncrementalCase):
    """The run the dry run inspected is the run that resumes, whatever a retired run says."""

    def retire_a_later_dated_run(self, rows, finished=False, signature=None):
        """A run an operator reset retired, whose recorded clock reads later than any new run's."""
        if finished:
            retired = self.run_inc(FakeSource(rows[: 3 * PS]))  # a short listing, read to its end
        else:
            retired = self.run_inc(FakeSource(rows), max_pages=3)
        self.assertEqual(retired["status"], "complete" if finished else "partial")
        self.conn.execute(
            "UPDATE import_runs SET started_at = '2027-01-01T00:00:00Z' WHERE id = ?",
            (retired["run_id"],),
        )
        if signature is not None:
            self.conn.execute(
                "UPDATE import_runs SET query_signature = ? WHERE id = ?", (signature, retired["run_id"])
            )
        db.delete_source_rows(self.conn, CPD_SOURCE_ID)  # the explicit reset retires it
        return retired["run_id"], tuple(self.run_row(retired["run_id"]))

    def test_a_retired_run_that_sorts_first_cannot_replace_the_inspected_resume_candidate(self):
        rows = rows_from(1, 40 * PS)
        for finished in (False, True):
            with self.subTest(retired_run_finished=finished):
                self.fresh_database()
                retired_id, retired_before = self.retire_a_later_dated_run(rows, finished=finished)
                current = self.run_inc(FakeSource(rows), max_pages=2)
                self.assertNotEqual(current["run_id"], retired_id)
                baseline = self.cursor(current["run_id"])["baseline_max_id"]
                plan = inc.plan_incremental(self.conn)
                self.assertEqual((plan["blocked"], plan["resumes_incomplete_run"]), (False, True))
                source = FakeSource(rows)
                again = self.run_inc(source, max_pages=50)
                # Exactly the validated run, with its immutable baseline, walked to the listing's end.
                self.assertEqual(again["run_id"], current["run_id"])
                self.assertEqual(self.cursor(again["run_id"])["baseline_max_id"], baseline)
                self.assertEqual((again["status"], again["reason"]), ("complete", "traversal_complete"))
                self.assertEqual(max(source.requested), 40)
                self.assertEqual(self.run_count(), 2)  # no successor run
                self.assertTrue(self.keys_of(rows) <= self.stored_keys())
                self.assertEqual(tuple(self.run_row(retired_id)), retired_before)  # never touched

    def test_a_retired_unreadable_signature_cannot_contradict_the_dry_run_after_a_clock_rollback(self):
        rows = rows_from(1, 40 * PS)
        retired_id, retired_before = self.retire_a_later_dated_run(rows, signature="not json")
        first = self.run_inc(FakeSource(rows), max_pages=2)
        self.assertNotEqual(first["run_id"], retired_id)
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["resumes_incomplete_run"]), (False, True))
        source = FakeSource(rows)
        again = self.run_inc(source, max_pages=7)  # no ResumeMismatch out of the retired signature
        self.assertEqual(again["run_id"], first["run_id"])
        self.assertTrue(source.requested)
        self.assertEqual(tuple(self.run_row(retired_id)), retired_before)  # never parsed, never touched


class BlockedPredecessorTests(IncrementalCase):
    """An incompatible unfinished run is refused: 0 requests, no successor, nothing promoted."""

    def start_partial(self):
        rows = rows_from(1, 80)
        first = self.run_inc(FakeSource(rows), max_pages=3)
        return rows, first["run_id"]

    def assert_blocked(self, rows, run_id, why):
        runs, events = self.run_count(), self.count()
        cursor_before = self.run_row(run_id)["cursor"]
        for _ in range(3):  # repeated attempts, none of which recovers
            source = FakeSource(rows)
            with self.assertRaises(IncrementalStateError):
                self.run_inc(source)
            self.assertEqual(source.requested, [])
        self.assertEqual(self.run_count(), runs)  # no successor run
        self.assertEqual(self.count(), events)  # no own rows promoted
        row = self.run_row(run_id)
        self.assertEqual((row["status"], row["reason"]), ("failed", "baseline_invalid"))
        self.assertEqual(row["cursor"], cursor_before)  # the saved baseline was never replaced
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["blocked_reason"]), (True, why))
        self.assertEqual((plan["available"], plan["would_request"], plan["automatic_recovery"]), (True, False, False))
        self.assertFalse(plan["resumes_incomplete_run"])

    def test_corrupt_baseline_after_writes_is_refused_not_replaced(self):
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, baseline_max_id="oops")
        self.assert_blocked(rows, run_id, "baseline_invalid")
        self.assertEqual(self.cursor(run_id)["baseline_max_id"], "oops")

    def test_baseline_above_current_maximum_is_refused(self):
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, baseline_max_id=10 ** 9)
        self.assert_blocked(rows, run_id, "baseline_invalid")

    def test_missing_baseline_after_writes_is_refused(self):
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, baseline_max_id=KeyError)
        self.assert_blocked(rows, run_id, "baseline_invalid")

    def test_schema_version_mismatch_is_refused_even_though_resume_would_hide_it(self):
        rows, run_id = self.start_partial()
        self.conn.execute("UPDATE import_runs SET schema_version = '0' WHERE id = ?", (run_id,))
        # The generic helper hides this run entirely, which is why it is inspected directly.
        self.assertIsNone(find_resumable_run(self.conn, CPD_SOURCE_ID, INCREMENTAL_SCOPE))
        self.assert_blocked(rows, run_id, "schema_version_mismatch")

    def test_other_algorithm_in_the_signature_or_the_cursor_is_refused(self):
        rows, run_id = self.start_partial()
        signature = json.loads(self.run_row(run_id)["query_signature"])
        signature["algorithm"] = "head11+5-overlap2-v1"
        self.conn.execute(
            "UPDATE import_runs SET query_signature = ? WHERE id = ?", (json.dumps(signature), run_id)
        )
        self.assert_blocked(rows, run_id, "algorithm_mismatch")

    def test_other_algorithm_in_the_cursor_is_refused(self):
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, algorithm="head11+5-overlap2-v1")
        self.assert_blocked(rows, run_id, "algorithm_mismatch")

    def test_missing_or_corrupt_walk_state_after_writes_is_refused(self):
        for label, change in (
            ("missing anchor", {"deep_anchor": KeyError}),
            ("missing everything", {key: KeyError for key in STATE_KEYS}),
            ("bad digest", {"head_anchor": {"d": "x", "n": 4, "o": 0}}),
            ("bad position", {"deep_next_page": 99}),
            ("bad batch", {"deep_batch_done": 11}),
            ("bad evidence", {"deep_batch_has_old": "yes"}),
        ):
            with self.subTest(label):
                rows, run_id = self.start_partial()
                self.alter_cursor(run_id, **change)
                self.assert_blocked(rows, run_id, "walk_state_invalid")
                # An operator reset is the only way out of the ledger: retire it.
                db.delete_source_rows(self.conn, CPD_SOURCE_ID)

    def test_unreadable_cursor_is_refused(self):
        rows, run_id = self.start_partial()
        self.conn.execute("UPDATE import_runs SET cursor = 'not json' WHERE id = ?", (run_id,))
        self.assert_blocked(rows, run_id, "cursor_unreadable")

    def test_a_retired_or_finished_predecessor_never_blocks(self):
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, baseline_max_id="oops")
        db.delete_source_rows(self.conn, CPD_SOURCE_ID)  # an explicit operator reset retires it
        fresh = self.run_inc(FakeSource(rows), max_pages=2)
        self.assertNotEqual(fresh["run_id"], run_id)
        self.assertEqual(fresh["rows_beyond_baseline"], 2 * PS)
        # A finished run's cursor is history, whatever it holds.
        done = self.run_inc(FakeSource(rows_from(1, 8)))
        self.alter_cursor(done["run_id"], baseline_max_id="oops")
        again = self.run_inc(FakeSource(rows_from(1, 8)))
        self.assertNotEqual(again["run_id"], done["run_id"])

    def test_a_compatible_zero_write_run_may_still_establish_its_baseline(self):
        run = inc.resume_or_start_run(self.conn, CPD_SOURCE_ID, inc.incremental_signature())
        self.conn.execute("UPDATE import_runs SET status='failed', reason='request_failed' WHERE id = ?", (run.id,))
        self.assertEqual(inc.plan_incremental(self.conn)["resumes_incomplete_run"], True)
        summary = self.run_inc(FakeSource(rows_from(1, 8)))
        self.assertEqual(summary["run_id"], run.id)

    # -- fail-closed-ledger-hidden-predecessor

    def test_a_damaged_or_missing_mode_marker_does_not_hide_the_unfinished_run(self):
        def signature(**changes):
            sig = inc.incremental_signature()
            for key, value in changes.items():
                if value is KeyError:
                    sig.pop(key, None)
                else:
                    sig[key] = value
            return sig

        variants = (
            ("mode removed", signature(mode=KeyError)),
            ("mode null", signature(mode=None)),
            ("mode true", signature(mode=True)),
            ("mode recheck", signature(mode="recheck")),
            ("mode unknown", signature(mode="not_incremental")),
            ("empty signature", {}),
            # Only the cursor still says whose run this was.
            ("historical looking signature", cpd.query_signature("", "ASC")),
        )
        for label, damaged in variants:
            with self.subTest(label):
                rows, run_id = self.start_partial()
                self.conn.execute(
                    "UPDATE import_runs SET query_signature = ? WHERE id = ?",
                    (json.dumps(damaged), run_id),
                )
                self.assert_blocked(rows, run_id, "signature_mode_invalid")
                db.delete_source_rows(self.conn, CPD_SOURCE_ID)

    def test_a_finished_run_with_a_damaged_mode_marker_is_only_history(self):
        done = self.run_inc(FakeSource(rows_from(1, 8)))
        self.assertEqual(done["status"], "complete")
        self.conn.execute(
            "UPDATE import_runs SET query_signature = '{}' WHERE id = ?", (done["run_id"],)
        )
        self.assertFalse(inc.plan_incremental(self.conn)["blocked"])
        again = self.run_inc(FakeSource(rows_from(1, 8)))
        self.assertNotEqual(again["run_id"], done["run_id"])

    def test_unfinished_historical_and_recheck_runs_are_not_incremental_evidence(self):
        historical = db.start_run(self.conn, CPD_SOURCE_ID, cpd.query_signature("", "ASC"))
        recheck_run = db.start_run(self.conn, CPD_SOURCE_ID, recheck.recheck_signature())
        for run, cursor in ((historical, {"page": 7, "dormant_gaps": []}), (recheck_run, {"dates": {}})):
            self.conn.execute(
                "UPDATE import_runs SET status = 'partial', reason = 'interrupted', cursor = ? WHERE id = ?",
                (json.dumps(cursor), run.id),
            )
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["resumes_incomplete_run"]), (False, False))
        summary = self.run_inc(FakeSource(rows_from(1, 8)))
        self.assertNotIn(summary["run_id"], (historical.id, recheck_run.id))
        self.assertEqual(summary["status"], "complete")
        # The historical traversal keeps its own resume behavior and is never touched.
        self.assertEqual(find_resumable_run(self.conn, CPD_SOURCE_ID, "")["id"], historical.id)
        self.assertEqual(self.run_row(historical.id)["status"], "partial")

    def test_an_unretired_unreadable_signature_still_fails_closed(self):
        rows, run_id = self.start_partial()
        self.conn.execute("UPDATE import_runs SET query_signature = 'not json' WHERE id = ?", (run_id,))
        runs = self.run_count()
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["blocked_reason"]), (True, "run_ledger_unreadable"))
        source = FakeSource(rows)
        with self.assertRaises(db.ResumeMismatch):
            self.run_inc(source)
        self.assertEqual(source.requested, [])
        self.assertEqual(self.run_count(), runs)

    # -- fail-closed-ledger-retired-signature

    def test_a_retired_run_with_an_unreadable_signature_cannot_veto_a_fresh_run(self):
        rows, run_id = self.start_partial()
        self.conn.execute("UPDATE import_runs SET query_signature = 'not json' WHERE id = ?", (run_id,))
        db.delete_source_rows(self.conn, CPD_SOURCE_ID)  # the explicit operator reset
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["blocked_reason"], plan["would_request"]), (False, None, True))
        source = FakeSource(rows)
        fresh = self.run_inc(source, max_pages=2)
        self.assertNotEqual(fresh["run_id"], run_id)
        self.assertEqual(source.requested, [1, 2])
        # The new unfinished run resumes although the retired row is still unreadable.
        again = self.run_inc(FakeSource(rows), max_pages=2)
        self.assertEqual(again["run_id"], fresh["run_id"])
        self.assertEqual(self.run_row(run_id)["query_signature"], "not json")  # never touched

    # -- fail-closed-ledger-malformed-walk-state

    def test_malformed_walk_reset_markers_are_refused(self):
        gone = {key: KeyError for key in STATE_KEYS}
        for label, marker in (
            ("true", True),
            ("text", "invalid_reset"),
            ("object", {"arbitrary": 1}),
            ("list", ["ordering_unverified"]),
            ("number", 1),
            ("empty text", ""),
        ):
            with self.subTest(label):
                rows, run_id = self.start_partial()
                self.alter_cursor(run_id, walk_reset=marker, **gone)
                self.assert_blocked(rows, run_id, "walk_state_invalid")
                db.delete_source_rows(self.conn, CPD_SOURCE_ID)

    def test_the_reset_marker_is_only_valid_in_the_shape_the_writer_produces(self):
        # Rotation always removes it, so it can never sit beside a live walk state.
        rows, run_id = self.start_partial()
        self.alter_cursor(run_id, walk_reset="ordering_unverified")
        self.assert_blocked(rows, run_id, "walk_state_invalid")
        db.delete_source_rows(self.conn, CPD_SOURCE_ID)
        # Nor can a run that wrote nothing hold one: it is stored with the page that fired it.
        rows, run_id = self.start_partial()
        self.conn.execute(
            "UPDATE import_runs SET pages_committed = 0, rows_seen = 0, rows_written = 0 WHERE id = ?",
            (run_id,),
        )
        self.alter_cursor(run_id, walk_reset="ordering_unverified", **{key: KeyError for key in STATE_KEYS})
        self.assert_blocked(rows, run_id, "walk_state_invalid")

    def test_walk_state_is_validated_even_on_a_predecessor_that_wrote_nothing(self):
        rows, run_id = self.start_partial()
        self.conn.execute(
            "UPDATE import_runs SET pages_committed = 0, rows_seen = 0, rows_written = 0 WHERE id = ?",
            (run_id,),
        )
        self.assert_blocked(rows, run_id, "walk_state_invalid")

    def test_impossible_dated_evidence_is_refused_so_it_cannot_bypass_the_page_eleven_guard(self):
        undated = [source_row(i, None) for i in range(1, PS * 30 + 1)]
        first = self.run_inc(FakeSource(undated), max_pages=3)
        run_id = first["run_id"]
        saved = self.state(run_id)
        self.assertEqual((saved["deep_batch_size"], saved["deep_batch_done"], saved["deep_dated"]), (11, 3, 0))
        # Three pages can hold at most three pages of dated rows, and not one more.
        self.alter_cursor(run_id, deep_dated=3 * PS)
        self.assertFalse(inc.plan_incremental(self.conn)["blocked"])
        self.alter_cursor(run_id, deep_dated=3 * PS + 1)
        self.assert_blocked(undated, run_id, "walk_state_invalid")
        # The reported bypass: a huge count made the guard that stops page 11 never fire.
        self.alter_cursor(run_id, deep_dated=999999)
        self.assert_blocked(undated, run_id, "walk_state_invalid")

    def test_a_head_anchor_that_is_not_the_top_of_the_listing_is_refused(self):
        rows, run_id = self.start_partial()
        head = dict(self.state(run_id)["head_anchor"], o=PS)  # the writer always stores ordinal 0
        self.alter_cursor(run_id, head_anchor=head)
        self.assert_blocked(rows, run_id, "walk_state_invalid")

    def test_a_first_batch_cannot_have_read_no_pages(self):
        rows, run_id = self.start_partial()
        self.assertEqual(self.state(run_id)["deep_batch_size"], 11)
        self.alter_cursor(run_id, deep_batch_done=0)
        self.assert_blocked(rows, run_id, "walk_state_invalid")


class ReplayWindowTests(IncrementalCase):
    """collector-algorithm-replay-uniqueness: the anchor must be unique in the WHOLE window."""

    def saved_at_page_12(self, rows):
        first = self.run_inc(FakeSource(rows), max_pages=12)
        return first["run_id"], self.state(first["run_id"])

    def test_a_second_occurrence_after_the_first_inside_the_window_is_ambiguous(self):
        rows = self.backlog(40)
        run_id, saved = self.saved_at_page_12(rows)
        baseline = self.cursor(run_id)["baseline_max_id"]
        for later in (13, 14, 15):  # the saved page repeated on each remaining window page
            with self.subTest(repeated_on=later):
                changed = list(rows)
                changed[(later - 1) * PS : later * PS] = rows[11 * PS : 12 * PS]
                source = FakeSource(changed)
                summary = self.run_inc(source)
                self.assertEqual((summary["status"], summary["reason"]), ("partial", "resume_unverified"))
                self.assertEqual(source.requested, [1] + list(range(11, later + 1)))
                self.assertEqual(summary["forward_pages"], 0)
                self.assertEqual(self.state(run_id), saved)  # not promoted, not rotated
                self.assertEqual(self.cursor(run_id)["baseline_max_id"], baseline)
                self.assertEqual(self.run_count(), 1)

    def test_a_repeat_just_beyond_the_window_does_not_make_the_anchor_ambiguous(self):
        rows = self.backlog(40)
        run_id, saved = self.saved_at_page_12(rows)
        changed = list(rows)
        changed[15 * PS : 16 * PS] = rows[11 * PS : 12 * PS]  # page 16: outside window 11..15
        source = FakeSource(changed)
        summary = self.run_inc(source)
        self.assertEqual(source.requested[:6], [1] + list(range(11, 16)))
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(summary["run_id"], run_id)

    def test_a_budget_that_ends_inside_the_window_never_moves_the_saved_state(self):
        rows = self.backlog(40)
        run_id, saved = self.saved_at_page_12(rows)
        for budget in (2, 3, 4, 5):  # the head page plus part of the five-page window
            with self.subTest(budget=budget):
                source = FakeSource(rows)
                summary = self.run_inc(source, max_pages=budget)
                self.assertEqual(source.requested, [1] + list(range(11, 11 + budget - 1)))
                self.assertEqual((summary["status"], summary["reason"]), ("partial", "budget_reached"))
                self.assertEqual(summary["forward_pages"], 0)
                self.assertEqual(self.state(run_id), saved)
        # The head page and the whole window are the least that advances; its last three pages
        # are then the first forward pages.
        source = FakeSource(rows)
        self.run_inc(source, max_pages=6)
        self.assertEqual(source.requested, [1] + list(range(11, 16)))
        after = self.state(run_id)
        self.assertEqual((after["deep_anchor"]["o"], after["deep_next_page"]), (14 * PS, 16))
        self.assertEqual((after["deep_batch_size"], after["deep_batch_done"]), (5, 4))

    def test_pages_after_the_verified_anchor_count_once_as_forward_progress(self):
        rows = self.listing_with_old_at(20_000, 14)  # the only held row is on window page 14
        first = self.run_inc(FakeSource(rows), max_pages=12)
        saved = self.state(first["run_id"])
        self.assertEqual((saved["deep_next_page"], saved["deep_batch_done"]), (13, 1))
        self.assertFalse(saved["deep_batch_has_old"])
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1] + list(range(11, 17)))
        self.assertEqual(len(source.requested), len(set(source.requested)))  # nothing read twice
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(summary["rows_in_baseline"], 1)  # the old row, counted once
        # Two pages proved the position; pages 13..15 came from the window and 16 was read.
        self.assertEqual(
            (summary["head_pages"], summary["replay_pages"], summary["forward_pages"]), (1, 2, 4)
        )

    def test_dated_rows_on_window_pages_past_the_anchor_count_for_the_page_eleven_guard(self):
        def undated(start, pages):
            return [source_row(start + i, None) for i in range(PS * pages)]

        # Pages 1-3 and 7+ are undated: the only accepted dates of the first batch sit on pages
        # 4-6, which the resumed run reads as window pages (2..6) before processing them.
        rows = undated(1, 3) + rows_from(5_000, PS * 3) + undated(9_000, 30)
        first = self.run_inc(FakeSource(rows), max_pages=3)
        self.assertEqual(self.state(first["run_id"])["deep_dated"], 0)
        source = FakeSource(rows)
        second = self.run_inc(source, max_pages=13)
        self.assertEqual(source.requested, [1] + list(range(2, 14)))
        self.assertEqual((second["status"], second["reason"]), ("partial", "budget_reached"))
        # The first batch closed on page 11 with dated evidence, so it rolled into a five-page one.
        saved = self.state(first["run_id"])
        self.assertEqual((saved["deep_batch_size"], saved["deep_batch_done"]), (5, 2))

    def test_cancellation_wins_between_the_window_and_its_first_forward_page(self):
        rows = self.backlog(40)
        run_id, saved = self.saved_at_page_12(rows)
        source = FakeSource(rows)
        summary = self.run_inc(source, should_stop=lambda: len(source.requested) >= 6)
        self.assertEqual(source.requested, [1] + list(range(11, 16)))
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
        self.assertEqual(summary["forward_pages"], 0)
        self.assertEqual(self.state(run_id), saved)

    def test_an_old_row_on_a_window_page_decides_the_batch_that_page_closes(self):
        # The batch closes on window page 16 when the saved page is 13: the decision comes from
        # the already-read pages, and nothing past the window is requested for it.
        rows = self.listing_with_old_at(30_000, 14)
        first = self.run_inc(FakeSource(rows), max_pages=13)  # saved page 13, batch (5, 2)
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1] + list(range(12, 17)))
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "overlap_reached"))
        self.assertEqual(summary["run_id"], first["run_id"])


class TerminalPageTests(IncrementalCase):
    """A source end on a batch boundary leaves a checkpoint the next invocation can resume."""

    def crash_before_the_final_status(self, rows):
        with mock.patch(
            "ingestion.cpd_incremental.finish_run", side_effect=RuntimeError("synthetic crash")
        ):
            with self.assertRaises(RuntimeError):
                self.run_inc(FakeSource(rows))
        return self.conn.execute("SELECT id FROM import_runs").fetchone()["id"]

    def interrupt_after_the_last_commit(self, rows, tail):
        def interrupt(message):
            if "committed page {} ".format(tail) in message:
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            self.run_inc(FakeSource(rows), log=interrupt)
        row = self.conn.execute("SELECT id, status, reason FROM import_runs").fetchone()
        self.assertEqual((row["status"], row["reason"]), ("partial", "interrupted"))
        return row["id"]

    def assert_resumes_to_the_source_end(self, rows, run_id, tail):
        cursor = self.cursor(run_id)
        inc.load_state(cursor, True)  # the collector's own checkpoint is a valid one
        plan = inc.plan_incremental(self.conn)
        self.assertEqual((plan["blocked"], plan["resumes_incomplete_run"]), (False, True))
        source = FakeSource(rows)
        summary = self.run_inc(source)
        self.assertEqual(summary["run_id"], run_id)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertEqual(max(source.requested), tail)  # never a page beyond the verified end
        self.assertEqual(self.run_count(), 1)
        self.assertEqual(self.cursor(run_id)["baseline_max_id"], cursor["baseline_max_id"])

    def test_source_end_on_a_batch_boundary_survives_a_crash_before_the_final_status(self):
        for tail in (11, 16, 21):  # the first batch's end, then the next two five-page batches
            with self.subTest(tail=tail):
                self.fresh_database()
                rows = rows_from(10_000 * tail, PS * tail)
                run_id = self.crash_before_the_final_status(rows)
                self.assertEqual(self.run_row(run_id)["status"], "running")
                self.assert_resumes_to_the_source_end(rows, run_id, tail)

    def test_a_short_terminal_page_on_a_batch_boundary_survives_a_crash_too(self):
        for tail in (11, 16):
            with self.subTest(tail=tail):
                self.fresh_database()
                rows = rows_from(10_000 * tail, PS * (tail - 1) + 2)  # the last page has two rows
                run_id = self.crash_before_the_final_status(rows)
                # The short page is its own anchor, so the resumed walk re-processes it whole.
                self.assert_resumes_to_the_source_end(rows, run_id, tail)

    def test_source_end_on_a_batch_boundary_survives_an_interrupt_right_after_the_commit(self):
        for tail in (11, 16):
            with self.subTest(tail=tail):
                self.fresh_database()
                rows = rows_from(10_000 * tail, PS * tail)
                run_id = self.interrupt_after_the_last_commit(rows, tail)
                self.assert_resumes_to_the_source_end(rows, run_id, tail)

    def test_a_listing_that_grew_after_a_terminal_checkpoint_continues_forward(self):
        rows = rows_from(1, PS * 11)
        run_id = self.crash_before_the_final_status(rows)
        grown = rows + rows_from(900_000, 2 * PS + 2)  # two more full pages and a short one
        source = FakeSource(grown)
        summary = self.run_inc(source)
        self.assertEqual(summary["run_id"], run_id)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertEqual(source.requested, [1] + list(range(10, 15)))
        self.assertTrue(self.keys_of(grown) <= self.stored_keys())

    def test_cancellation_outranks_the_replayed_source_end_of_a_terminal_checkpoint(self):
        # A full terminal page: the end is decided past it, without a request. A short one: it is
        # processed whole from the window. Either way a stop requested after the last replay
        # request interrupts, and the checkpoint is left for the next invocation.
        for tail in (11, 16):
            for label, count in (("full", PS * tail), ("short", PS * (tail - 1) + 2)):
                with self.subTest(tail=tail, terminal_page=label):
                    self.fresh_database()
                    rows = rows_from(10_000 * tail, count)
                    run_id = self.crash_before_the_final_status(rows)
                    saved = self.state(run_id)
                    source = FakeSource(rows)
                    summary = self.run_inc(source, should_stop=lambda: tail in source.requested)
                    self.assertEqual(max(source.requested), tail)
                    self.assertEqual(summary["run_id"], run_id)
                    self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
                    self.assertEqual(summary["forward_pages"], 0)
                    self.assertEqual(self.state(run_id), saved)
                    self.assert_resumes_to_the_source_end(rows, run_id, tail)

    def test_source_end_still_outranks_an_overlap_on_a_terminal_boundary_page(self):
        rows = rows_from(1, PS * 11)
        self.hold(rows)  # every row is a pre-baseline row, yet the listing simply ends
        summary = self.run_inc(FakeSource(rows))
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))


class ReplayTerminalTests(IncrementalCase):
    """collector-algorithm-replay-source-end: a validated terminal replay page ends the run."""

    def listing(self):
        original = rows_from(2_000_000, PS * 40)
        first = self.run_inc(FakeSource(original), max_pages=12)
        return original, first["run_id"], self.state(first["run_id"])

    def test_terminal_replay_page_completes_without_asking_for_another(self):
        original, run_id, _ = self.listing()
        source = FakeSource(original[: 12 * PS], overrides={13: ERROR_PAGE})
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual(summary["run_id"], run_id)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertEqual(
            (summary["head_pages"], summary["replay_pages"], summary["forward_pages"]), (1, 2, 0)
        )

    def test_terminal_replay_page_completes_on_the_last_unit_of_budget(self):
        original, run_id, saved = self.listing()
        source = FakeSource(original[: 12 * PS])
        summary = self.run_inc(source, max_pages=3)  # head, then the two replay pages
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        # One request fewer is honestly short of it, and leaves the saved state alone.
        self.fresh_database()
        original, run_id, saved = self.listing()
        source = FakeSource(original[: 12 * PS])
        summary = self.run_inc(source, max_pages=2)
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "budget_reached"))
        self.assertEqual(self.state(run_id), saved)

    def test_cancellation_still_wins_before_the_terminal_replay_request(self):
        original, run_id, saved = self.listing()
        source = FakeSource(original[: 12 * PS])
        summary = self.run_inc(source, should_stop=lambda: len(source.requested) >= 2)
        self.assertEqual(source.requested, [1, 11])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
        self.assertEqual(self.state(run_id), saved)

    def test_cancellation_outranks_a_terminal_replay_completion_without_another_request(self):
        original, run_id, saved = self.listing()
        source = FakeSource(original[: 12 * PS])
        # Stop only after the terminal replay page itself was read: the end is then decided
        # without any further request, and cancellation still has to win.
        summary = self.run_inc(source, should_stop=lambda: len(source.requested) >= 3)
        self.assertEqual(source.requested, [1, 11, 12])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
        self.assertEqual(summary["run_id"], run_id)
        self.assertEqual(summary["forward_pages"], 0)
        self.assertEqual(self.state(run_id), saved)
        row = self.run_row(run_id)
        self.assertEqual((row["status"], row["reason"]), ("partial", "interrupted"))
        # Nothing was lost: the next, uncancelled invocation reaches the same end.
        again = FakeSource(original[: 12 * PS])
        summary = self.run_inc(again)
        self.assertEqual(again.requested, [1, 11, 12])
        self.assertEqual(summary["run_id"], run_id)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))

    def test_cancellation_outranks_a_terminal_replay_that_is_short_of_an_accepted_date(self):
        undated = [source_row(i, None) for i in range(1, PS * 30 + 1)]
        first = self.run_inc(FakeSource(undated), max_pages=3)
        saved = self.state(first["run_id"])
        source = FakeSource(undated[: PS * 3])  # the listing now ends on the saved page itself
        summary = self.run_inc(source, should_stop=lambda: len(source.requested) >= 3)
        self.assertEqual(source.requested, [1, 2, 3])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "interrupted"))
        self.assertEqual(self.state(first["run_id"]), saved)
        # Uncancelled, the page-eleven guard still outranks the source end.
        summary = self.run_inc(FakeSource(undated[: PS * 3]))
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "ordering_unverified"))

    def test_a_listing_that_ends_later_inside_the_window_is_walked_to_that_end(self):
        original, run_id, _ = self.listing()
        source = FakeSource(original[: 14 * PS])
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 11, 12, 13, 14])
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertTrue(self.keys_of(original[: 14 * PS]) <= self.stored_keys())

    def test_a_terminal_replay_without_an_accepted_date_is_not_a_source_end(self):
        undated = [source_row(i, None) for i in range(1, PS * 30 + 1)]
        first = self.run_inc(FakeSource(undated), max_pages=3)
        saved = self.state(first["run_id"])
        self.assertEqual((saved["deep_batch_size"], saved["deep_batch_done"], saved["deep_dated"]), (11, 3, 0))
        source = FakeSource(undated[: PS * 3])  # the listing now ends on the saved page itself
        summary = self.run_inc(source)
        self.assertEqual(source.requested, [1, 2, 3])
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "ordering_unverified"))
        self.assertEqual(self.state(first["run_id"]), saved)


class SourceEndHeadGuardTests(IncrementalCase):
    """collector-algorithm-terminal-head-guard: the page-11 guard outranks a source end."""

    def test_source_end_inside_the_first_batch_without_an_accepted_date_is_ordering_unverified(self):
        cases = (
            ("eleven full undated pages", [source_row(i, None) for i in range(1, PS * 11 + 1)], 11),
            ("eleven full future dated pages", [source_row(i, "2099-01-01") for i in range(1, PS * 11 + 1)], 11),
            ("short last page", [source_row(i, None) for i in range(1, PS * 7 + 3)], 8),
            ("a single short page", [source_row(i, None) for i in range(1, PS)], 1),
        )
        for label, rows, pages in cases:
            with self.subTest(label):
                self.fresh_database()
                source = FakeSource(rows)
                summary = self.run_inc(source)
                self.assertEqual(source.requested, list(range(1, pages + 1)))
                self.assertEqual((summary["status"], summary["reason"]), ("partial", "ordering_unverified"))
                self.assertEqual(self.state(summary["run_id"]), {})
                self.assertEqual(self.cursor(summary["run_id"])["walk_reset"], "ordering_unverified")
                # The next attempt is exactly as bounded.
                again_source = FakeSource(rows)
                again = self.run_inc(again_source)
                self.assertEqual(again["run_id"], summary["run_id"])
                self.assertEqual(again_source.requested, source.requested)
                self.assertEqual(again["reason"], "ordering_unverified")

    def test_one_accepted_date_or_a_later_batch_lets_the_source_end_stand(self):
        # The only accepted date is the very last row of page 11.
        one_dated = [source_row(i, None) for i in range(1, PS * 11)] + [source_row(777, DATED)]
        self.assertEqual(len(one_dated), PS * 11)
        source = FakeSource(one_dated)
        self.assertEqual(self.run_inc(source)["reason"], "traversal_complete")
        self.assertEqual(source.requested, list(range(1, 12)))
        # Only the first batch is guarded: undated pages 12..16 may end the listing.
        self.fresh_database()
        later = rows_from(1, PS * 11) + [source_row(5000 + i, None) for i in range(PS * 5)]
        source = FakeSource(later)
        summary = self.run_inc(source)
        self.assertEqual((summary["status"], summary["reason"]), ("complete", "traversal_complete"))
        self.assertEqual(source.requested, list(range(1, 17)))

    def test_head_walk_reaching_a_source_end_inside_the_first_batch_without_a_date_is_unverified(self):
        rows = self.backlog(40)
        self.run_inc(FakeSource(rows), max_pages=4)
        # The saved head cannot connect, and the contiguous walk from the top ends on page 11
        # without one accepted date.
        undated = [source_row(300_000 + i, None) for i in range(PS * 10 + 2)]
        source = FakeSource(undated)
        summary = self.run_inc(source)
        self.assertEqual(source.requested, list(range(1, 12)))
        self.assertEqual((summary["status"], summary["reason"]), ("partial", "ordering_unverified"))
        self.assertEqual(summary["head_pages"], 11)


class PrivacyTests(IncrementalCase):
    def test_logs_summary_and_cursor_carry_no_row_identities_public_ids_or_anchor_hashes(self):
        rows = self.backlog(20)
        partial = self.run_inc(FakeSource(rows), max_pages=12)
        mid = self.cursor(partial["run_id"])  # while the two anchors are saved
        digests = (mid["head_anchor"]["d"], mid["deep_anchor"]["d"])
        final = self.run_inc(FakeSource(rows))
        self.assertEqual(final["reason"], "overlap_reached")
        public_ids = tuple(r["public_id"] for r in self.conn.execute("SELECT public_id FROM events"))
        self.assertTrue(public_ids)
        raw = ("SYNTHVIN", "SYNTHRD", "SYNTHINV", "ZZ0", "EXAMPLE AVE")
        blob = json.dumps([partial, final]) + " ".join(self.logged)
        for needle in raw + public_ids + digests:
            self.assertNotIn(needle, blob)
        # The private cursor holds the anchor digests but no raw identity and no public id.
        cursor_blob = json.dumps(mid) + json.dumps(self.cursor(partial["run_id"]))
        for needle in raw + public_ids:
            self.assertNotIn(needle, cursor_blob)
        self.assertEqual(sorted(k for k in mid if k in STATE_KEYS), sorted(STATE_KEYS))

    def test_only_two_bounded_anchor_windows_are_saved(self):
        rows = self.backlog(30)
        summary = self.run_inc(FakeSource(rows), max_pages=25)
        saved = self.state(summary["run_id"])
        self.assertEqual(set(saved["head_anchor"]), {"d", "n", "o"})
        self.assertEqual(set(saved["deep_anchor"]), {"d", "n", "o"})
        self.assertEqual((saved["head_anchor"]["n"], saved["deep_anchor"]["n"]), (PS, PS))
        self.assertLess(len(self.run_row(summary["run_id"])["cursor"]), 1000)


class BlockedRefreshTests(IncrementalRefreshCase):
    """The refresh command reports a blocked ledger and never quietly clears the block."""

    def make_blocked(self):
        first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
        run_id = first["cpd"]["run_id"]
        conn = db.connect(self.db_path)
        try:
            cursor = json.loads(conn.execute("SELECT cursor FROM import_runs WHERE id = ?", (run_id,)).fetchone()[0])
            cursor["baseline_max_id"] = "oops"
            conn.execute("UPDATE import_runs SET cursor = ? WHERE id = ?", (json.dumps(cursor), run_id))
        finally:
            conn.close()
        return run_id

    def test_dry_run_reports_the_block_explicitly_and_writes_nothing(self):
        run_id = self.make_blocked()

        def forbidden(*args):
            raise AssertionError("dry run must not contact the source")

        report = self.go(forbidden, dry_run=True)
        plan = report["cpd_plan"]
        self.assertTrue(plan["blocked"])
        self.assertEqual(plan["blocked_reason"], "baseline_invalid")
        self.assertFalse(plan["would_request"])
        self.assertFalse(report["writes_performed"])
        conn = db.connect(self.db_path)
        try:
            row = conn.execute("SELECT status, reason FROM import_runs WHERE id = ?", (run_id,)).fetchone()
        finally:
            conn.close()
        self.assertEqual(tuple(row), ("partial", "budget_reached"))  # the dry run changed nothing

    def test_a_forced_live_attempt_fails_visibly_and_the_block_stays(self):
        run_id = self.make_blocked()
        for _ in range(2):
            listing = Listing(rows_from(1, 4 * 30))
            with self.assertRaises(inc.IncrementalStateError):
                self.go(listing, force=True)
            self.assertEqual(listing.pages, [])  # not a single request
            state = refresh.load_raw_state(self.db_path)
            self.assertTrue(state["cpd"]["operator_review_required"])  # re-latched, not cleared
            self.assertEqual(state["cpd"]["latched_fault"]["reason"], "baseline_invalid")
            self.assertEqual(len(self.runs()), 1)  # no successor
        row = [r for r in self.runs() if r["id"] == run_id][0]
        self.assertEqual((row["status"], row["reason"]), ("failed", "baseline_invalid"))
        self.assertEqual(json.loads(row["cursor"])["baseline_max_id"], "oops")
        # Unforced, the latch holds it.
        self.assertEqual(self.go(Listing([]))["reason"], "not_due")


class UnverifiedRefreshTests(IncrementalRefreshCase):
    def test_resume_unverified_is_a_quality_safe_partial_that_keeps_the_cooldown(self):
        old = rows_from(100_000, PS * 8)
        self.hold(old)
        rows = rows_from(1, PS * 40) + old
        first = self.go(Listing(rows), max_requests=12)
        self.assertEqual((first["cpd"]["status"], first["cpd"]["reason"]), ("partial", "budget_reached"))
        changed = rows[: PS * 11] + rows_from(700_000, PS) + rows[PS * 12 :]
        report = self.go(Listing(changed), force=True)
        self.assertEqual((report["cpd"]["status"], report["cpd"]["reason"]), ("partial", "resume_unverified"))
        self.assertEqual((report["status"], report["reason"]), ("partial", "resume_unverified"))
        self.assertEqual(report["quality"]["status"], "pass")  # the new ledger reason is allowed
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertFalse(state["cpd"]["operator_review_required"])  # unproven, not a latched fault
        self.assertEqual(self.go(Listing([]))["reason"], "not_due")


if __name__ == "__main__":
    unittest.main()
