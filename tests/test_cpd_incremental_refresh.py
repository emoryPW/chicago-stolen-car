"""run_refresh --cpd-mode incremental: orchestration, state, cadence and fault latches.

Synthetic listing served through the same synthetic opener fixtures as tests/test_refresh.py.
Nothing here touches the network; the backup runner is injected.
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
import urllib.error
from datetime import date
from unittest import mock
from urllib.parse import parse_qs, urlparse

from ingestion import CPD_SOURCE_ID, cli, cpd, cpd_incremental, crimes, db, refresh
from ingestion.db import ensure_salt, upsert_event
from ingestion.http_client import RequestFailed
from ingestion.normalize import ParseError, public_id
from tests.test_recheck import FIXTURE_PAGE_SIZE, render, source_row
from tests.test_refresh import (
    UNREADABLE_COUNTERS,
    UNSTORABLE_COUNTERS,
    FakeClock,
    FakeHandle,
    FakeOpener,
    ReadbackReturns,
)

TODAY = date(2026, 10, 15)


def rows_from(start, count, iso="2026-10-15"):
    return [source_row(start + i, iso) for i in range(count)]


def failing_commit(after, exc):
    """Patch the collector's page commit so the call after ``after`` good ones raises ``exc``.

    The raise happens before the real commit, so exactly ``after`` pages are durable and no
    transaction is left open, whatever ``exc`` is.
    """
    real = cpd.commit_records
    calls = {"n": 0}

    def wrapper(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] > after:
            raise exc
        return real(*args, **kwargs)

    return mock.patch("ingestion.cpd.commit_records", wrapper)


class ReadbackFails:
    """A real connection whose run-counter readback (the incremental finally's) cannot be read."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, *args):
        if sql.startswith("SELECT pages_committed, rows_written FROM import_runs"):
            raise sqlite3.OperationalError("database is locked")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def overlap_at(new_pages, old_pages=2):
    """A listing that is new for ``new_pages`` pages, then ``old_pages`` pages the database held.

    Returns ``(rows, held)``. Old rows exist only at the end of the batch the run should stop
    on, and a further page of unseen rows follows them so the listing does not simply end. This
    does not depend on how many consecutive old pages the collector wants to see, only that the
    batch ending on the last old page contains old rows and no earlier batch does.
    """
    size = FIXTURE_PAGE_SIZE
    held = rows_from(10_000, size * old_pages)
    return rows_from(1, size * new_pages) + held + rows_from(20_000, size), held


class Listing:
    def __init__(self, rows, broken_page=None):
        self.rows = rows
        self.broken_page = broken_page
        self.pages = []

    def __call__(self, url, timeout, call_num):
        query = parse_qs(urlparse(url).query, keep_blank_values=True)
        assert "sort" not in query and "sortdir" not in query
        page = int(query["page"][0])
        self.pages.append(page)
        if page == self.broken_page:
            return FakeHandle("<html><body>unrecognised</body></html>")
        size = FIXTURE_PAGE_SIZE
        chunk = self.rows[(page - 1) * size : page * size]
        more = len(chunk) == size and page * size < len(self.rows)
        return FakeHandle(render(chunk, page, len(self.rows), more))


class IncrementalRefreshCase(unittest.TestCase):
    def setUp(self):
        for target, value in (
            ("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE),
            ("ingestion.refresh.chicago_today", lambda: TODAY),
            ("ingestion.cpd_incremental.chicago_today", lambda: TODAY),
        ):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.temp = tempfile.mkdtemp(prefix="cva-inc-refresh-")
        self.db_path = os.path.join(self.temp, "vehicles.sqlite")
        conn = db.connect(self.db_path)
        conn.close()
        self.to_rollback_mode()
        self.clock = FakeClock()
        self.backups = []

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def to_rollback_mode(self):
        """Leaves the database as a refresh preflight accepts it: rollback journal, no sidecars.

        ``db.connect`` switches the file to WAL. Apple's SQLite leaves the -wal/-shm sidecars
        behind on the last close, but vanilla SQLite (CI Ubuntu, the Debian container, Homebrew
        Python) deletes them, and the guarded preflight deliberately refuses a WAL file whose
        sidecars are gone (``wal_sidecar_missing``; a live server holds them open, a bare copy
        lacks them). Every helper that reopens the file through ``db.connect`` therefore puts it
        back in rollback mode before the next refresh, as tests/test_refresh.py does.
        """
        rconn = db.sqlite3.connect(self.db_path)
        try:
            rconn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            rconn.execute("PRAGMA journal_mode = DELETE").fetchall()
        finally:
            rconn.close()
        for suffix in ("-wal", "-shm"):
            if os.path.exists(self.db_path + suffix):
                os.remove(self.db_path + suffix)

    def hold(self, rows):
        conn = db.connect(self.db_path)
        try:
            salt = ensure_salt(conn)
            for fields in rows:
                record = cpd.to_record(fields, TODAY)
                upsert_event(conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        finally:
            conn.close()
        self.to_rollback_mode()

    def backup(self, src, out):
        self.backups.append(out)
        shutil.copyfile(src, out)

    def go(self, listing, **kwargs):
        # An earlier invocation, or a test reading the ledger itself, may have left WAL behind.
        self.to_rollback_mode()
        options = dict(
            db_path=self.db_path,
            interval_days=1,
            sources="cpd",
            cpd_mode="incremental",
            now_fn=self.clock.now,
            sleep_fn=self.clock.sleep,
            wall_now_fn=lambda: 1_790_000_000 + self.clock.now(),
            opener=FakeOpener(listing),
            backup_runner=self.backup,
        )
        options.update(kwargs)
        return refresh.run_refresh(**options)

    def runs(self):
        conn = db.connect(self.db_path)
        try:
            return conn.execute("SELECT * FROM import_runs WHERE source_id = ?", (CPD_SOURCE_ID,)).fetchall()
        finally:
            conn.close()
            self.to_rollback_mode()


class PlanTests(IncrementalRefreshCase):
    def test_dry_run_plans_without_network_state_or_writes(self):
        def forbidden(*args):
            raise AssertionError("dry run must not contact the source")

        report = self.go(forbidden, dry_run=True)
        self.assertEqual(report["mode"], "dry_run")
        self.assertEqual(report["cpd_mode"], "incremental")
        plan = report["cpd_plan"]
        self.assertEqual((plan["mode"], plan["first_pages"], plan["extend_pages"]), ("incremental", 11, 5))
        self.assertFalse(plan["max_dates_applies"])
        self.assertFalse(report["writes_performed"])
        self.assertFalse(os.path.exists(refresh.state_path(self.db_path)))
        self.assertEqual(self.runs(), [])

    def test_invalid_mode_rejected_and_default_is_recheck(self):
        with self.assertRaises(ValueError):
            self.go(Listing([]), cpd_mode="bogus")
        self.assertEqual(refresh.DEFAULT_CPD_MODE, "recheck")

    def test_cli_accepts_only_known_modes(self):
        parser = cli.build_parser()
        self.assertEqual(parser.parse_args(["refresh"]).cpd_mode, "recheck")
        self.assertEqual(parser.parse_args(["refresh", "--cpd-mode", "incremental"]).cpd_mode, "incremental")
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            parser.parse_args(["refresh", "--cpd-mode", "weekly"])


class LiveTests(IncrementalRefreshCase):
    def test_complete_overlap_records_private_success_and_runs_maintenance(self):
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        listing = Listing(rows_from(1, 4 * 12) + old)
        report = self.go(listing)
        self.assertEqual((report["status"], report["reason"]), ("complete", "refresh_complete"))
        self.assertEqual(report["cpd"]["mode"], "incremental")
        self.assertEqual(report["cpd"]["reason"], "overlap_reached")
        self.assertEqual(report["cpd"]["rows_beyond_baseline"], 48)
        self.assertTrue(report["writes_performed"])
        self.assertEqual(len(self.backups), 1)
        self.assertEqual(report["quality"]["status"], "pass")
        state = refresh.load_raw_state(self.db_path)
        self.assertEqual(state["cpd"]["last_success_mode"], "incremental")
        self.assertEqual(state["cpd"]["last_success_run_id"], report["cpd"]["run_id"])
        self.assertEqual(state["cpd"]["last_success_dates"], [])
        self.assertFalse(state["maintenance_pending"])
        # Reconciliation recognises the incremental run rather than wiping its success.
        conn = db.connect(self.db_path)
        try:
            reconciled = refresh.reconcile_state_with_db(conn, state)
        finally:
            conn.close()
        self.assertEqual(reconciled["cpd"]["last_success_run_id"], report["cpd"]["run_id"])
        self.assertIsNotNone(reconciled["cpd"]["last_success_at"])

    def test_second_invocation_inside_cadence_is_not_due(self):
        self.hold(rows_from(1000, 4 * 8))
        listing = Listing(rows_from(1, 8) + rows_from(1000, 4 * 8))
        self.go(listing)
        again = self.go(Listing([]))
        self.assertEqual((again["status"], again["reason"]), ("skipped", "not_due"))

    def test_partial_budget_keeps_cooldown_and_no_success(self):
        listing = Listing(rows_from(1, 4 * 30))
        report = self.go(listing, max_requests=3)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["reason"], "budget_reached")
        self.assertTrue(report["writes_performed"])
        self.assertIsNotNone(report["quality"])
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertIsNone(state["last_success_at"])
        self.assertIsNotNone(state["cpd"]["last_attempt_at"])
        self.assertEqual(state["cpd"]["last_attempt_mode"], "incremental")
        again = self.go(Listing([]))
        self.assertEqual(again["reason"], "not_due")  # 24 hour cooldown retained

    def test_parse_fault_latches_operator_review_and_preserves_committed_rows(self):
        listing = Listing(rows_from(1, 4 * 30), broken_page=3)
        with self.assertRaises(Exception):
            self.go(listing)
        state = refresh.load_raw_state(self.db_path)
        self.assertTrue(state["cpd"]["operator_review_required"])
        self.assertEqual(state["cpd"]["latched_fault"]["reason"], "schema_changed")
        self.assertIsNone(state["cpd"]["last_success_at"])
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2 * FIXTURE_PAGE_SIZE)
        finally:
            conn.close()
        latched = self.go(Listing([]))
        self.assertEqual(latched["reason"], "not_due")

    def test_interrupted_run_resumes_without_state_file(self):
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        rows = rows_from(1, 4 * 12) + old
        first = self.go(Listing(rows), max_requests=3)
        self.assertEqual(first["status"], "partial")
        os.unlink(refresh.state_path(self.db_path))  # JSON state lost
        # The ledger still proves the attempt, so the lost file does not make the source due at
        # once (LostStateTests); the next day's tick resumes the very same run from the ledger.
        second = self.go(Listing(rows), wall_now_fn=lambda: time.time() + 86400 + 3600)
        self.assertEqual(second["cpd"]["run_id"], first["cpd"]["run_id"])
        self.assertTrue(second["cpd"]["resumed"])
        self.assertEqual(second["cpd"]["reason"], "overlap_reached")
        self.assertEqual(len(self.runs()), 1)

    def test_mode_switch_preserves_recheck_history_and_cadence_markers(self):
        conn = db.connect(self.db_path)
        conn.close()
        state = refresh.load_raw_state(self.db_path)
        state["cpd"]["date_queue_history"] = {}
        state["cpd"]["last_attempt_dates"] = ["2026-10-01"]
        refresh.save_state_atomic(self.db_path, state)
        self.hold(rows_from(1000, 4 * 8))
        self.go(Listing(rows_from(1, 4) + rows_from(1000, 4 * 8)), force=True)
        after = refresh.load_raw_state(self.db_path)
        self.assertEqual(after["cpd"]["date_queue"], [])
        self.assertEqual(after["cpd"]["last_attempt_mode"], "incremental")
        self.assertEqual(after["cpd"]["last_success_mode"], "incremental")

    def test_phantom_newer_incremental_success_is_cleared_after_restore(self):
        state = refresh.load_raw_state(self.db_path)
        state["cpd"].update(
            last_success_at="2026-10-15T00:00:00Z",
            last_success_run_id="00000000-0000-4000-8000-000000000000",  # well formed, and in no ledger
            last_success_mode="incremental",
        )
        state["last_success_at"] = "2026-10-15T00:00:00Z"
        state["last_success_scope"] = {"sources": "cpd", "interval_days": 1}
        refresh.save_state_atomic(self.db_path, state)
        ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            reconciled = refresh.reconcile_state_with_db(ro, refresh.load_raw_state(self.db_path))
        finally:
            ro.close()
        self.assertIsNone(reconciled["cpd"]["last_success_run_id"])
        self.assertIsNone(reconciled["cpd"]["last_success_at"])


class StatusCommandTests(IncrementalRefreshCase):
    def start_finished(self, signature, status, reason):
        conn = db.connect(self.db_path)
        try:
            run = db.resume_or_start_run(conn, CPD_SOURCE_ID, signature)
            db.finish_run(conn, run, status, reason)
            return run.id
        finally:
            conn.close()

    def latest_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.cmd_status(argparse.Namespace(db=self.db_path)), 0)
        report = json.loads(out.getvalue())
        (source,) = [s for s in report["sources"] if s["id"] == CPD_SOURCE_ID]
        return source["latest_run"]

    def test_complete_incremental_run_never_becomes_the_reported_latest_run(self):
        historical = self.start_finished(cpd.query_signature("", "ASC"), "partial", "budget_reached")
        incremental = self.start_finished(
            cpd_incremental.incremental_signature(), "complete", cpd_incremental.REASON_OVERLAP
        )
        latest = self.latest_run()
        self.assertEqual((latest["id"], latest["status"]), (historical, "partial"))
        self.assertNotIn("query_signature", latest)
        # Control: the incremental run is the newest row, so only the skip keeps it out.
        with mock.patch.object(cli, "_is_incremental_run", return_value=False):
            self.assertEqual(self.latest_run()["id"], incremental)

    def test_unreadable_signature_is_not_mistaken_for_an_incremental_run(self):
        historical = self.start_finished(cpd.query_signature("", "ASC"), "partial", "budget_reached")
        conn = db.connect(self.db_path)
        try:
            conn.execute("UPDATE import_runs SET query_signature = 'not json' WHERE id = ?", (historical,))
        finally:
            conn.close()
        self.assertEqual(self.latest_run()["id"], historical)


class AbnormalExitTests(IncrementalRefreshCase):
    """Exits nothing in the incremental block catches, after three pages were committed."""

    def abnormal(self, exc, after=3, geocode_fails=False, connect=None):
        real_geocode = refresh.geocode
        calls = {"geocode": 0}

        def spy_geocode(conn):
            calls["geocode"] += 1
            if geocode_fails:
                raise sqlite3.OperationalError("geocode failed")
            return real_geocode(conn)

        patches = [
            failing_commit(after, exc),
            mock.patch("ingestion.refresh.geocode", spy_geocode),
            mock.patch("ingestion.refresh.local_quality.run_quality", wraps=refresh.local_quality.run_quality),
        ]
        if connect is not None:
            patches.append(mock.patch("ingestion.refresh.connect", connect))
        with contextlib.ExitStack() as stack:
            entered = [stack.enter_context(p) for p in patches]
            with self.assertRaises(type(exc)) as caught:
                self.go(Listing(rows_from(1, 4 * 30)))
        self.assertIs(caught.exception, exc)  # propagated unchanged, not wrapped or swallowed
        quality = entered[2]
        return calls["geocode"], quality.call_count

    def assert_no_source_success(self):
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertIsNone(state["cpd"]["last_success_run_id"])
        self.assertIsNone(state["last_success_at"])
        return state

    def committed_pages(self):
        (run,) = self.runs()
        return run["pages_committed"]

    def test_second_interrupt_after_committed_pages_still_runs_maintenance(self):
        geocodes, qualities = self.abnormal(KeyboardInterrupt())
        self.assertEqual((geocodes, qualities), (1, 1))
        self.assertEqual(self.committed_pages(), 3)
        state = self.assert_no_source_success()
        self.assertFalse(state["maintenance_pending"])  # maintenance really ran and passed

    def test_unexpected_database_error_after_committed_pages_still_runs_maintenance(self):
        geocodes, qualities = self.abnormal(sqlite3.OperationalError("database is locked"))
        self.assertEqual((geocodes, qualities), (1, 1))
        self.assertEqual(self.committed_pages(), 3)
        state = self.assert_no_source_success()
        self.assertFalse(state["maintenance_pending"])

    def test_maintenance_that_cannot_finish_after_a_second_interrupt_leaves_pending_set(self):
        geocodes, _ = self.abnormal(KeyboardInterrupt(), geocode_fails=True)
        self.assertEqual(geocodes, 1)
        self.assertTrue(self.assert_no_source_success()["maintenance_pending"])

    def test_maintenance_that_cannot_finish_after_a_database_error_leaves_pending_set(self):
        geocodes, _ = self.abnormal(sqlite3.OperationalError("database is locked"), geocode_fails=True)
        self.assertEqual(geocodes, 1)
        self.assertTrue(self.assert_no_source_success()["maintenance_pending"])

    def test_failure_before_the_first_commit_claims_and_runs_nothing(self):
        geocodes, qualities = self.abnormal(sqlite3.OperationalError("database is locked"), after=0)
        self.assertEqual((geocodes, qualities), (0, 0))
        self.assertEqual(self.committed_pages(), 0)
        state = self.assert_no_source_success()
        self.assertFalse(state["maintenance_pending"])  # nothing was written, so nothing is owed

    def test_unreadable_counters_keep_maintenance_from_being_skipped_on_a_guess(self):
        real_connect = db.connect
        geocodes, qualities = self.abnormal(
            sqlite3.OperationalError("database is locked"),
            connect=lambda *args, **kwargs: ReadbackFails(real_connect(*args, **kwargs)),
        )
        self.assertEqual((geocodes, qualities), (1, 1))
        state = self.assert_no_source_success()
        self.assertFalse(state["maintenance_pending"])

    def test_unreadable_counters_run_maintenance_and_keep_the_original_exception(self):
        real_connect = db.connect
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            for column in ("pages_committed", "rows_written"):
                with self.subTest(counter=label, column=column):
                    self.tearDown()
                    self.setUp()
                    row = {"pages_committed": 0, "rows_written": 0}
                    row[column] = value
                    geocodes, qualities = self.abnormal(
                        sqlite3.OperationalError("database is locked"),
                        connect=lambda *args, _row=row, **kwargs: ReadbackReturns(real_connect(*args, **kwargs), _row),
                    )  # asserts the original exception came out unchanged
                    self.assertEqual((geocodes, qualities), (1, 1))  # three real pages landed
                    state = self.assert_no_source_success()
                    self.assertFalse(state["maintenance_pending"])

    def test_unreadable_counters_keep_maintenance_pending_when_it_cannot_finish(self):
        real_connect = db.connect
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            with self.subTest(counter=label):
                self.tearDown()
                self.setUp()
                geocodes, _ = self.abnormal(
                    KeyboardInterrupt(),
                    geocode_fails=True,
                    connect=lambda *args, _value=value, **kwargs: ReadbackReturns(
                        real_connect(*args, **kwargs), {"pages_committed": _value, "rows_written": 0}
                    ),
                )
                self.assertEqual(geocodes, 1)
                self.assertTrue(self.assert_no_source_success()["maintenance_pending"])

    def test_a_caught_fault_with_an_unreadable_counter_still_latches_and_runs_maintenance(self):
        # The fault handler reads the run's pages to decide on maintenance. Converting a damaged
        # counter there used to replace the source fault and skip the latch recorded after it.
        real_connect = db.connect
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            with self.subTest(counter=label):
                self.tearDown()
                self.setUp()
                spies = contextlib.ExitStack()
                with spies:
                    spies.enter_context(
                        mock.patch(
                            "ingestion.refresh.connect",
                            lambda *args, _value=value, **kwargs: ReadbackReturns(
                                real_connect(*args, **kwargs),
                                lambda real, _value=_value: dict(real, pages_committed=_value),
                                statement="SELECT id, pages_committed FROM import_runs",
                            ),
                        )
                    )
                    geocode = spies.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
                    with self.assertRaises(ParseError):  # the source fault itself, not a ValueError
                        self.go(Listing(rows_from(1, 4 * 30), broken_page=3))
                self.assertEqual(geocode.call_count, 1)  # two real pages landed
                state = refresh.load_raw_state(self.db_path)
                self.assertTrue(state["cpd"]["operator_review_required"])
                self.assertEqual(state["cpd"]["latched_fault"]["reason"], "schema_changed")
                self.assertFalse(state["maintenance_pending"])

    def test_a_recheck_that_dies_with_an_unreadable_counter_runs_maintenance_and_keeps_the_exception(self):
        exc = sqlite3.OperationalError("database is locked")

        def dying_recheck(conn, client_factory, dates=None, on_run_start=None, **kwargs):
            run = db.start_run(conn, CPD_SOURCE_ID, dict(cpd.query_signature("", "ASC"), mode=db.RECHECK_MODE))
            on_run_start(run)
            conn.execute("UPDATE import_runs SET pages_committed = ? WHERE id = ?", ("unreadable", run.id))
            raise exc

        plan = dict(
            available=True, selected_dates=[AttemptModeTests.DATE], selected_recent_dates=[],
            eligible_dates=[AttemptModeTests.DATE], floor_rows=0, backlog={},
        )
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(refresh, "plan_cpd_queue", return_value=plan))
            stack.enter_context(mock.patch.object(refresh.cpd_recheck, "recheck", side_effect=dying_recheck))
            geocode = stack.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
            with self.assertRaises(sqlite3.OperationalError) as caught:
                self.go(Listing([]), cpd_mode="recheck")
        self.assertIs(caught.exception, exc)  # not replaced by a conversion error
        self.assertEqual(geocode.call_count, 1)  # the counter could not rule out a committed page
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertEqual(state["cpd"]["last_attempt_mode"], "recheck")

    def test_a_ledger_that_cannot_be_planned_from_after_a_recheck_never_replaces_the_fault(self):
        # After the recheck the queue is trimmed against a fresh plan, which reads the ledger the
        # fault may have left damaged. That must not replace the exception on its way out, whether
        # the recheck died on something unexpected or reported a source fault; with nothing in
        # flight the planning failure is the failure and is not swallowed.
        day = AttemptModeTests.DATE
        plan = dict(available=True, selected_dates=[day], selected_recent_dates=[], eligible_dates=[day],
                    floor_rows=0, backlog={})

        started = {"recheck": False}

        def planner():
            def plan_cpd_queue(*args, **kwargs):
                if started["recheck"]:  # the reads before the recheck are fine; the one after is not
                    raise ValueError("damaged ledger")
                return plan

            return plan_cpd_queue

        def recheck_that(outcome):
            def fake(conn, client_factory, dates=None, on_run_start=None, **kwargs):
                started["recheck"] = True
                run = db.start_run(conn, CPD_SOURCE_ID, dict(cpd.query_signature("", "ASC"), mode=db.RECHECK_MODE))
                on_run_start(run)
                if isinstance(outcome, BaseException):
                    raise outcome
                db.finish_run(conn, run, "complete", "no_results")
                return {"status": "complete", "reason": "no_results", "run_id": run.id, "dates_requested": 1,
                        "pages_committed": 0, "rows_seen": 0, "rows_written": 0}

            return fake

        for label, outcome in (
            ("unexpected database error", sqlite3.OperationalError("database is locked")),
            ("source request failure", RequestFailed("synthetic recheck failure")),
            ("source schema fault", ParseError("synthetic schema fault")),
        ):
            with self.subTest(outcome=label):
                self.tearDown()
                self.setUp()
                started["recheck"] = False
                with mock.patch.object(refresh, "plan_cpd_queue", side_effect=planner()), mock.patch.object(
                    refresh.cpd_recheck, "recheck", side_effect=recheck_that(outcome)
                ):
                    with self.assertRaises(type(outcome)) as caught:
                        self.go(Listing([]), cpd_mode="recheck")
                self.assertIs(caught.exception, outcome)
                state = refresh.load_raw_state(self.db_path)
                self.assertEqual(state["cpd"]["last_attempt_mode"], "recheck")
                self.assertEqual(
                    state["cpd"]["operator_review_required"], isinstance(outcome, ParseError)
                )  # the latch the fault earns is still recorded
        with self.subTest(outcome="nothing in flight"):
            self.tearDown()
            self.setUp()
            started["recheck"] = False
            with mock.patch.object(refresh, "plan_cpd_queue", side_effect=planner()), mock.patch.object(
                refresh.cpd_recheck, "recheck", side_effect=recheck_that(None)
            ):
                report = self.go(Listing([]), cpd_mode="recheck")
            # Nothing is in flight, so there is no fault to protect: the ledger that can no longer be read
            # back is the failure. It latches the source, saves the latch and records no success.
            self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
            state = refresh.load_raw_state(self.db_path)
            self.assertTrue(state["cpd"]["operator_review_required"])
            self.assertEqual(state["cpd"]["latched_fault"]["reason"], "ledger_damaged")
            self.assertIsNone(state["cpd"]["last_success_at"])
            self.assertIsNone(state["last_success_at"])
            # The latch owes the maintenance the gate imposes; this run's own maintenance does not settle it.
            self.assertTrue(state["maintenance_pending"])

    def test_resumed_run_counts_only_this_invocations_pages(self):
        # A first invocation commits three pages and stops on its budget; its maintenance ran.
        self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
        self.assertEqual(self.committed_pages(), 3)
        # The resumed invocation fails on its very first commit: the run row still shows three
        # pages, but none of them are this invocation's, so no maintenance is owed for them.
        exc = sqlite3.OperationalError("database is locked")
        with failing_commit(0, exc), mock.patch("ingestion.refresh.geocode") as geocode_spy, mock.patch(
            "ingestion.refresh.local_quality.run_quality", wraps=refresh.local_quality.run_quality
        ) as quality_spy:
            with self.assertRaises(sqlite3.OperationalError):
                self.go(Listing(rows_from(1, 4 * 30)), force=True)
        self.assertEqual((geocode_spy.call_count, quality_spy.call_count), (0, 0))
        self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    # --- Round 5: nothing in the cleanup may replace the fault or keep its latch from being saved ---

    DEEP_JSON = "[" * 20000 + "0" + "]" * 20000

    def dying_recheck(self, outcome, cursor=None, signature_json=None):
        """A recheck stand-in that starts its run, leaves ``cursor`` in the ledger and raises ``outcome``."""
        def fake(conn, client_factory, dates=None, on_run_start=None, **kwargs):
            run = db.start_run(conn, CPD_SOURCE_ID, dict(cpd.query_signature("", "ASC"), mode=db.RECHECK_MODE))
            on_run_start(run)
            conn.execute("UPDATE import_runs SET pages_committed = 1 WHERE id = ?", (run.id,))
            if cursor is not None:
                conn.execute("UPDATE import_runs SET cursor = ? WHERE id = ?", (cursor, run.id))
            if signature_json is not None:
                conn.execute("UPDATE import_runs SET query_signature = ? WHERE id = ?", (signature_json, run.id))
            raise outcome

        return fake

    def go_recheck(self, fake):
        plan = dict(available=True, selected_dates=[AttemptModeTests.DATE], selected_recent_dates=[],
                    eligible_dates=[AttemptModeTests.DATE], floor_rows=0, backlog={})
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(refresh, "plan_cpd_queue", return_value=plan))
            stack.enter_context(mock.patch.object(refresh.cpd_recheck, "recheck", side_effect=fake))
            return self.go(Listing([]), cpd_mode="recheck")

    def test_a_deep_ledger_value_read_back_after_a_caught_fault_keeps_the_original_and_the_latch(self):
        for label, kwargs in (("cursor", dict(cursor=self.DEEP_JSON)),
                              ("signature", dict(signature_json=self.DEEP_JSON))):
            with self.subTest(deep=label):
                self.tearDown()
                self.setUp()
                original = ParseError("synthetic source fault after a committed page")
                with self.assertRaises(ParseError) as caught:
                    self.go_recheck(self.dying_recheck(original, **kwargs))
                self.assertIs(caught.exception, original)
                state = refresh.load_raw_state(self.db_path)
                self.assertTrue(state["cpd"]["operator_review_required"])
                self.assertEqual(state["cpd"]["latched_fault"]["reason"], "schema_changed")
                self.assertTrue(state["maintenance_pending"])  # the committed page is owed maintenance

    def test_a_deep_ledger_value_read_back_after_an_unexpected_error_keeps_the_original(self):
        original = sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError) as caught:
            self.go_recheck(self.dying_recheck(original, cursor=self.DEEP_JSON))
        self.assertIs(caught.exception, original)
        self.assertTrue(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_a_quality_pass_that_raises_neither_replaces_the_fault_nor_loses_the_latch(self):
        for error in (RecursionError("maximum recursion depth exceeded"), ValueError("bad"),
                      sqlite3.DatabaseError("malformed")):
            with self.subTest(quality_error=type(error).__name__):
                self.tearDown()
                self.setUp()
                original = ParseError("synthetic source fault after a committed page")
                with mock.patch.object(refresh.local_quality, "run_quality", side_effect=error):
                    with self.assertRaises(ParseError) as caught:
                        self.go_recheck(self.dying_recheck(original))
                self.assertIs(caught.exception, original)
                state = refresh.load_raw_state(self.db_path)
                self.assertTrue(state["cpd"]["operator_review_required"])
                self.assertTrue(state["maintenance_pending"], "maintenance did not finish, so it stays owed")

    def test_a_geocode_and_quality_pass_that_both_raise_leave_owed_maintenance_and_the_fault(self):
        original = ParseError("synthetic source fault after a committed page")
        with mock.patch.object(refresh.local_quality, "run_quality", side_effect=RecursionError("deep")), \
                mock.patch.object(refresh, "geocode", side_effect=RecursionError("deep")):
            with self.assertRaises(ParseError) as caught:
                self.go_recheck(self.dying_recheck(original))
        self.assertIs(caught.exception, original)
        state = refresh.load_raw_state(self.db_path)
        self.assertTrue(state["cpd"]["operator_review_required"])
        self.assertTrue(state["maintenance_pending"])

    def test_a_quality_pass_that_raises_with_nothing_in_flight_is_a_failed_maintenance_not_a_crash(self):
        # With no exception on its way out the failure is reported like any failed maintenance, the
        # pending flag stays set and the state is saved; no source success is recorded.
        self.hold(rows_from(1000, 4 * 8))
        listing = Listing(rows_from(1, 4) + rows_from(1000, 4 * 8))
        with mock.patch.object(refresh.local_quality, "run_quality", side_effect=RecursionError("deep")):
            report = self.go(listing)
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["quality"]["passed"])
        state = refresh.load_raw_state(self.db_path)
        self.assertTrue(state["maintenance_pending"])
        self.assertIsNone(state["cpd"]["last_success_at"])


class HealthyParityTests(IncrementalRefreshCase):
    """What a healthy Find My Car refresh leaves behind, which round 5 must not change.

    The golden at the end of this module was recorded from the code as it stood before round 5: for
    each outcome, the report, the requests made and the safeguards in the saved private state.
    """

    NOW = "2026-10-06T12:00:00Z"

    def observe(self):
        epoch = refresh._parse_utc_timestamp(self.NOW)
        seen = {}
        for outcome in ("complete", "partial", "fault", "no_coverage", "second tick inside the cooldown"):
            self.tearDown()
            self.setUp()
            held = rows_from(1000, 4 * 8)
            if outcome in ("complete", "second tick inside the cooldown"):
                self.hold(held)
            listing = Listing(
                rows_from(1, 4 * 12) + held if outcome in ("complete", "second tick inside the cooldown") else rows_from(1, 4 * 30),
                broken_page=3 if outcome == "fault" else None,
            )
            extra = {"cpd_mode": "recheck"} if outcome == "no_coverage" else {}
            result, error = None, None
            try:
                result = self.go(listing, max_requests=3 if outcome == "partial" else 20, wall_now_fn=lambda: epoch, **extra)
                if outcome == "second tick inside the cooldown":
                    again = Listing(rows_from(1, 4 * 12) + held)
                    second = self.go(again, wall_now_fn=lambda: epoch + 3600)
                    result = [result["status"], second["status"], second["reason"], again.pages]
            except ParseError as exc:
                error = type(exc).__name__
            saved = refresh.load_raw_state(self.db_path)
            cpd_state = saved["cpd"]
            fault = cpd_state["latched_fault"] or {}
            report = result
            if isinstance(result, dict):
                cpd_result = result.get("cpd") or {}
                report = [result["status"], result["reason"], result.get("maintenance_only"), result["writes_performed"],
                          cpd_result.get("status"), cpd_result.get("reason"), cpd_result.get("pages_committed"),
                          cpd_result.get("rows_written"), (result.get("quality") or {}).get("status")]
            seen[outcome] = [
                report, error, listing.pages,
                [int(bool(cpd_state["operator_review_required"])), fault.get("reason"), cpd_state["last_attempt_at"],
                 cpd_state["last_success_at"], cpd_state["last_success_mode"], int(bool(cpd_state["last_success_run_id"])),
                 int(bool(cpd_state["last_attempt_run_id"])), cpd_state["last_attempt_mode"], cpd_state["date_queue"],
                 cpd_state["last_check_at"], cpd_state["last_check_scope"]],
                [int(bool(saved["maintenance_pending"])), saved["last_attempt_at"], saved["last_success_at"]],
            ]
        return seen

    def test_healthy_incremental_and_recheck_outcomes_are_unchanged(self):
        observed = json.loads(json.dumps(self.observe()))
        self.assertEqual(sorted(observed), sorted(HEALTHY_INCREMENTAL_GOLDEN))
        for name in sorted(HEALTHY_INCREMENTAL_GOLDEN):
            with self.subTest(outcome=name):
                self.assertEqual(observed[name], HEALTHY_INCREMENTAL_GOLDEN[name])


HEALTHY_INCREMENTAL_GOLDEN = {'complete': [['complete', 'refresh_complete', False, True, 'complete', 'overlap_reached', 16, 64, 'pass'],
              None, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
              [0, None, '2026-10-06T12:00:00Z', '2026-10-06T12:00:00Z', 'incremental', 1, 1, 'incremental',
               [], None, None],
              [0, '2026-10-06T12:00:00Z', '2026-10-06T12:00:00Z']],
 'fault': [None, 'ParseError', [1, 2, 3],
           [1, 'schema_changed', '2026-10-06T12:00:00Z', None, None, 0, 1, 'incremental', [], None, None],
           [0, '2026-10-06T12:00:00Z', None]],
 'no_coverage': [['skipped', 'no_coverage_run', None, False, 'skipped', 'no_coverage_run', 0, 0, None],
                 None, [],
                 [0, None, None, None, None, 0, 0, None, [], '2026-10-06T12:00:00Z',
                  {'coverage_run_id': None, 'reason': 'no_coverage_run'}],
                 [0, None, None]],
 'partial': [['partial', 'budget_reached', False, True, 'partial', 'budget_reached', 3, 12, 'pass'], None,
             [1, 2, 3], [0, None, '2026-10-06T12:00:00Z', None, None, 0, 1, 'incremental', [], None, None],
             [0, '2026-10-06T12:00:00Z', None]],
 'second tick inside the cooldown': [['complete', 'skipped', 'not_due', []], None,
                                     [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
                                     [0, None, '2026-10-06T12:00:00Z', '2026-10-06T12:00:00Z',
                                      'incremental', 1, 1, 'incremental', [], None, None],
                                     [0, '2026-10-06T12:00:00Z', '2026-10-06T12:00:00Z']]}


class FinalStatusTests(IncrementalRefreshCase):
    """A refresh whose requested scope finished is complete even with nothing left to spend."""

    def assert_complete_on_last_request(self, new_pages, requests):
        rows, held = overlap_at(new_pages)
        self.hold(held)
        listing = Listing(rows)
        report = self.go(listing, max_requests=requests)
        self.assertEqual(listing.pages, list(range(1, requests + 1)))  # no request beyond the cap
        self.assertEqual(report["budget"]["remaining_attempts"], 0)
        self.assertEqual((report["cpd"]["status"], report["cpd"]["reason"]), ("complete", "overlap_reached"))
        self.assertEqual((report["status"], report["reason"]), ("complete", "refresh_complete"))
        self.assertEqual(report["quality"]["status"], "pass")
        state = refresh.load_raw_state(self.db_path)
        self.assertEqual(state["cpd"]["last_success_run_id"], report["cpd"]["run_id"])
        self.assertIsNotNone(state["last_success_at"])
        self.assertFalse(state["maintenance_pending"])

    def test_overlap_on_the_eleventh_and_last_allowed_request_is_complete(self):
        self.assert_complete_on_last_request(new_pages=9, requests=11)

    def test_overlap_on_the_sixteenth_and_last_allowed_request_is_complete(self):
        self.assert_complete_on_last_request(new_pages=14, requests=16)

    def test_unfinished_scope_is_still_partial_when_the_budget_ends(self):
        listing = Listing(rows_from(1, 4 * 30))
        report = self.go(listing, max_requests=11)
        self.assertEqual(listing.pages, list(range(1, 12)))
        self.assertEqual((report["status"], report["reason"]), ("partial", "budget_reached"))
        self.assertEqual(report["cpd"]["status"], "partial")
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertIsNone(state["last_success_at"])

    def test_time_running_out_during_maintenance_does_not_undo_a_complete_scope(self):
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        listing = Listing(rows_from(1, 4 * 12) + old)
        real_geocode = refresh.geocode

        def slow_geocode(conn):
            self.clock.sleep(10_000.0)  # the whole time budget goes inside maintenance
            return real_geocode(conn)

        with mock.patch("ingestion.refresh.geocode", slow_geocode):
            report = self.go(listing, max_seconds=300.0)
        self.assertEqual(report["budget"]["remaining_seconds"], 0.0)
        self.assertGreater(report["budget"]["remaining_attempts"], 0)
        self.assertEqual((report["cpd"]["status"], report["cpd"]["reason"]), ("complete", "overlap_reached"))
        self.assertEqual((report["status"], report["reason"]), ("complete", "refresh_complete"))
        self.assertIsNotNone(refresh.load_raw_state(self.db_path)["last_success_at"])

    def test_failed_maintenance_still_fails_a_complete_scope_on_an_exhausted_budget(self):
        rows, held = overlap_at(9)
        self.hold(held)
        with mock.patch(
            "ingestion.refresh.local_quality.run_quality",
            return_value={"status": "fail", "reason": "invariant_failed"},
        ):
            report = self.go(Listing(rows), max_requests=11)
        self.assertEqual(report["budget"]["remaining_attempts"], 0)
        self.assertEqual((report["status"], report["reason"]), ("failed", "invariant_failed"))
        state = refresh.load_raw_state(self.db_path)
        self.assertTrue(state["maintenance_pending"])
        self.assertIsNone(state["last_success_at"])

    def test_stop_request_is_reported_ahead_of_an_exhausted_budget(self):
        listing = Listing(rows_from(1, 4 * 30))
        report = self.go(listing, max_requests=11, should_stop=lambda: len(listing.pages) >= 11)
        self.assertEqual(report["budget"]["remaining_attempts"], 0)
        self.assertEqual((report["status"], report["reason"]), ("partial", "interrupted"))

    def test_stop_request_after_the_scope_finished_is_still_reported_as_the_stop(self):
        # Deliberate and unchanged: cancellation outranks completion, so a stop that lands during
        # maintenance is reported as one even though the scope itself had finished.
        rows, held = overlap_at(9)
        self.hold(held)
        stopped = {"now": False}
        real_geocode = refresh.geocode

        def stopping_geocode(conn):
            stopped["now"] = True
            return real_geocode(conn)

        with mock.patch("ingestion.refresh.geocode", stopping_geocode):
            report = self.go(Listing(rows), max_requests=11, should_stop=lambda: stopped["now"])
        self.assertEqual(report["cpd"]["status"], "complete")
        self.assertEqual((report["status"], report["reason"]), ("partial", "interrupted"))
        self.assertEqual(report["quality"]["status"], "pass")  # maintenance itself finished
        # An interrupted refresh is never a completed one: no success marker advances, at either
        # level, though the scope's own ledger run is complete. The attempt keeps its cooldown.
        state = refresh.load_raw_state(self.db_path)
        for marker in ("last_success_at", "last_success_scope"):
            self.assertIsNone(state[marker], marker)
        for marker in ("last_success_at", "last_success_run_id", "last_success_mode"):
            self.assertIsNone(state["cpd"][marker], marker)
        self.assertEqual(state["cpd"]["last_success_dates"], [])
        self.assertIsNotNone(state["cpd"]["last_attempt_at"])
        self.assertFalse(state["maintenance_pending"])
        self.assertEqual(self.go(Listing([]))["reason"], "not_due")

    def test_partial_refresh_advances_no_source_success_marker_even_for_a_finished_source(self):
        # Crimes finishes in two requests; the shared budget leaves three for the head, which is
        # not enough to reach the overlap. The refresh is partial, so nothing is marked a success.
        crime_row = {
            "id": "50001",
            "case_number": "SYNTHETICCASE0",
            "date": "2026-10-01T10:00:00.000",
            "block": "001XX N EXAMPLE ST",
            "description": "AUTOMOBILE",
            "latitude": None,
            "longitude": None,
            "updated_on": "2026-10-02T10:00:00.000",
        }
        listing = Listing(rows_from(1, 4 * 30))

        def responder(url, timeout, call_num):
            if url.startswith("https://data.cityofchicago.org"):
                if "api/views" in url:
                    return FakeHandle(json.dumps({"columns": [{"fieldName": c} for c in crimes.CRIME_REQUIRED_COLUMNS]}))
                return FakeHandle(json.dumps([crime_row]))
            return listing(url, timeout, call_num)

        with mock.patch("ingestion.refresh.DEFAULT_PAGE_SIZE", 2):
            report = self.go(responder, sources="both", max_requests=5)
        self.assertEqual(report["crimes"]["status"], "complete")
        self.assertEqual((report["cpd"]["status"], report["cpd"]["reason"]), ("partial", "budget_reached"))
        self.assertEqual((report["status"], report["reason"]), ("partial", "budget_reached"))
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["last_success_at"])
        for source in ("crimes", "cpd"):
            self.assertIsNone(state[source]["last_success_at"], source)
            self.assertIsNone(state[source]["last_success_run_id"], source)
        self.assertIsNotNone(state["crimes"]["last_attempt_at"])


class AttemptModeTests(IncrementalRefreshCase):
    """``last_attempt_mode`` names the strategy of the latest attempt, whatever its outcome."""

    DATE = "2026-10-14"

    def later(self, days):
        """A wall clock ``days`` after the fixture's: past the 24 hour cooldown of the one before."""
        return lambda: 1_790_000_000 + days * 86400 + self.clock.now()

    def recheck(self, failure=None, starts_run=True):
        """A stand-in for the whole-date recheck, which these tests do not exercise themselves."""
        plan = dict(
            available=True,
            selected_dates=[self.DATE],
            selected_recent_dates=[],
            eligible_dates=[self.DATE],
            floor_rows=0,
            backlog={},
        )

        def fake(conn, client_factory, dates=None, on_run_start=None, **kwargs):
            if not starts_run:
                raise failure
            run = db.start_run(conn, CPD_SOURCE_ID, dict(cpd.query_signature("", "ASC"), mode=db.RECHECK_MODE))
            on_run_start(run)
            if failure is not None:
                db.finish_run(conn, run, "failed", "request_failed")
                raise failure
            db.finish_run(conn, run, "complete", "no_results")
            return {
                "status": "complete",
                "reason": "no_results",
                "run_id": run.id,
                "dates_requested": 1,
                "pages_committed": 0,
                "rows_seen": 0,
                "rows_written": 0,
            }

        return mock.patch.object(refresh, "plan_cpd_queue", return_value=plan), mock.patch.object(
            refresh.cpd_recheck, "recheck", side_effect=fake
        )

    def attempt(self):
        cpd_state = refresh.load_raw_state(self.db_path)["cpd"]
        return cpd_state["last_attempt_mode"], cpd_state["last_attempt_dates"], cpd_state["last_attempt_run_id"]

    def incremental_partial(self):
        report = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(self.attempt(), ("incremental", [], report["cpd"]["run_id"]))
        return report

    def test_a_failed_recheck_after_an_incremental_attempt_is_labelled_recheck(self):
        self.incremental_partial()
        plan, fake = self.recheck(failure=RequestFailed("synthetic recheck failure"))
        with plan, fake, self.assertRaises(RequestFailed):
            self.go(Listing([]), cpd_mode="recheck", wall_now_fn=self.later(2))
        mode, dates, run_id = self.attempt()
        self.assertEqual((mode, dates), ("recheck", [self.DATE]))
        self.assertIsNotNone(run_id)  # the failed recheck run, not the incremental one

    def test_a_recheck_that_fails_before_its_run_starts_is_still_labelled_recheck(self):
        self.incremental_partial()
        plan, fake = self.recheck(failure=RequestFailed("synthetic recheck failure"), starts_run=False)
        with plan, fake, self.assertRaises(RequestFailed):
            self.go(Listing([]), cpd_mode="recheck", wall_now_fn=self.later(2))
        self.assertEqual(self.attempt(), ("recheck", [self.DATE], None))

    def test_a_successful_recheck_after_an_incremental_attempt_is_labelled_recheck(self):
        self.incremental_partial()
        plan, fake = self.recheck()
        with plan, fake:
            report = self.go(Listing([]), cpd_mode="recheck", wall_now_fn=self.later(2))
        self.assertEqual(report["cpd"]["status"], "complete")
        mode, dates, run_id = self.attempt()
        self.assertEqual((mode, dates, run_id), ("recheck", [self.DATE], report["cpd"]["run_id"]))
        self.assertEqual(refresh.load_raw_state(self.db_path)["cpd"]["last_success_mode"], "recheck")

    def test_an_incremental_attempt_after_a_recheck_is_labelled_incremental_on_success_and_failure(self):
        plan, fake = self.recheck()
        with plan, fake:
            self.go(Listing([]), cpd_mode="recheck")
        self.assertEqual(self.attempt()[:2], ("recheck", [self.DATE]))
        broken = Listing(rows_from(1, 4 * 30), broken_page=1)
        with self.assertRaises(ParseError):
            self.go(broken, wall_now_fn=self.later(2))
        mode, dates, run_id = self.attempt()
        self.assertEqual((mode, dates), ("incremental", []))
        self.assertIsNotNone(run_id)
        # Clearing the latch lets the same run resume and finish; the label stays truthful.
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        report = self.go(Listing(rows_from(1, 4) + old), force=True, wall_now_fn=self.later(4))
        self.assertEqual(report["cpd"]["status"], "complete")
        self.assertEqual(self.attempt()[:2], ("incremental", []))
        self.assertEqual(refresh.load_raw_state(self.db_path)["cpd"]["last_success_mode"], "incremental")


class LostStateTests(IncrementalRefreshCase):
    """Losing the private JSON state must not erase what the run ledger still proves."""

    # A state file that is gone. One that is present but unreadable or of another version is not lost but
    # damaged (Gate A: every source is latched ``state_damaged``); tests/test_refresh_integrity.py covers it.
    LOSSES = ("deleted",)

    def lose_state(self, how):
        path = refresh.state_path(self.db_path)
        if how == "deleted":
            os.unlink(path)
            return
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"version": "refresh-state/99", "cpd": {}})
                if how == "unsupported_version"
                else "{not json"
            )

    @staticmethod
    def real_clock(offset=0.0):
        """Ledger timestamps are real instants, so a lost-state test reads the cadence in real time."""
        return lambda: time.time() + offset

    def forbidden(self, *args):
        raise AssertionError("no request may be made")

    def test_lost_state_keeps_the_operator_review_latch_of_a_source_fault(self):
        for how in self.LOSSES:
            with self.subTest(loss=how):
                self.tearDown()
                self.setUp()
                with self.assertRaises(ParseError):
                    self.go(Listing(rows_from(1, 4 * 30), broken_page=3))
                saved = refresh.load_raw_state(self.db_path)["cpd"]
                self.assertTrue(saved["operator_review_required"])  # control: the intact file latches
                self.lose_state(how)
                plan = self.go(self.forbidden, dry_run=True, wall_now_fn=self.real_clock(3 * 86400))
                cadence = plan["cadence"]["cpd_cadence"]
                self.assertFalse(cadence["due"])
                self.assertEqual(cadence["reason"], "operator_review_required")
                self.assertEqual(cadence["latched_fault"]["reason"], "schema_changed")
                self.assertFalse(plan["cpd_plan"]["blocked"])  # the cursor itself is fine
                skipped = self.go(self.forbidden, wall_now_fn=self.real_clock(3 * 86400))
                self.assertEqual((skipped["status"], skipped["reason"]), ("skipped", "not_due"))
                self.assertEqual(len(self.runs()), 1)
                # The explicit override stays available, as it is with an intact file.
                listing = Listing(rows_from(1, 4 * 30))
                forced = self.go(listing, force=True, max_requests=3)
                self.assertEqual(forced["status"], "partial")
                self.assertEqual(listing.pages, [1, 2, 3])
                self.assertFalse(refresh.load_raw_state(self.db_path)["cpd"]["operator_review_required"])

    def test_lost_state_keeps_the_attempt_cooldown(self):
        for how in self.LOSSES:
            with self.subTest(loss=how):
                self.tearDown()
                self.setUp()
                first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
                self.assertEqual(first["status"], "partial")
                self.lose_state(how)
                skipped = self.go(self.forbidden, wall_now_fn=self.real_clock())
                self.assertEqual((skipped["status"], skipped["reason"]), ("skipped", "not_due"))
                self.assertEqual(len(self.runs()), 1)
                # A full interval after that attempt the source is due again and resumes its run.
                listing = Listing(rows_from(1, 4 * 30))
                second = self.go(listing, max_requests=3, wall_now_fn=self.real_clock(86400 + 3600))
                self.assertEqual(second["cpd"]["run_id"], first["cpd"]["run_id"])
                self.assertTrue(second["cpd"]["resumed"])

    def test_lost_state_never_invents_a_success_timestamp(self):
        old = rows_from(1000, 4 * 8)
        self.hold(old)
        done = self.go(Listing(rows_from(1, 4) + old))
        self.assertEqual(done["status"], "complete")
        self.lose_state("deleted")
        plan = self.go(self.forbidden, dry_run=True, wall_now_fn=self.real_clock())
        cadence = plan["cadence"]["cpd_cadence"]
        self.assertIsNone(cadence["seconds_since_last_success"])
        self.assertIsNotNone(cadence["seconds_since_last_attempt"])
        self.assertFalse(cadence["due"])  # the finished run's own activity anchors the cooldown
        self.assertIsNone(plan["cadence"]["seconds_since_last_success"])

    # The whole-date recheck stand-in and the wall clock AttemptModeTests already own.
    DATE = AttemptModeTests.DATE
    later = AttemptModeTests.later
    recheck = AttemptModeTests.recheck

    def test_lost_state_keeps_the_latch_of_an_older_run_that_faulted_after_a_newer_one_was_created(self):
        # Resuming a run never moves its started_at, so the newest-created run is not the latest
        # attempt: the head run (created first) resumes and faults after the recheck (created
        # second) finished cleanly.
        for how in self.LOSSES:
            with self.subTest(loss=how):
                self.tearDown()
                self.setUp()
                with mock.patch.object(db, "utcnow", return_value="2026-10-01T01:00:00Z"):
                    first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
                self.assertEqual(first["status"], "partial")
                plan, fake = self.recheck()
                with plan, fake, mock.patch.object(db, "utcnow", return_value="2026-10-03T01:00:00Z"):
                    second = self.go(Listing([]), cpd_mode="recheck", wall_now_fn=self.later(2))
                self.assertNotEqual(second["cpd"]["run_id"], first["cpd"]["run_id"])
                with mock.patch.object(db, "utcnow", return_value="2026-10-05T01:00:00Z"):
                    with self.assertRaises(ParseError):
                        self.go(Listing(rows_from(1, 4 * 30), broken_page=1), wall_now_fn=self.later(4))
                by_id = {run["id"]: run for run in self.runs()}
                head, recheck = by_id[first["cpd"]["run_id"]], by_id[second["cpd"]["run_id"]]
                self.assertEqual((head["status"], head["reason"]), ("failed", "schema_changed"))
                self.assertEqual((recheck["status"], recheck["reason"]), ("complete", "no_results"))
                self.assertLess(head["started_at"], recheck["started_at"])
                self.assertGreater(head["finished_at"], recheck["finished_at"])
                saved = refresh.load_raw_state(self.db_path)["cpd"]
                self.assertTrue(saved["operator_review_required"])  # control: the intact file latches
                self.lose_state(how)
                at = lambda: refresh._parse_utc_timestamp("2026-10-07T01:00:00Z")  # noqa: E731
                cadence = self.go(self.forbidden, dry_run=True, wall_now_fn=at)["cadence"]["cpd_cadence"]
                self.assertFalse(cadence["due"])
                self.assertEqual(cadence["reason"], "operator_review_required")
                self.assertEqual(cadence["latched_fault"]["reason"], "schema_changed")
                listing = Listing(rows_from(1, 4 * 30))
                skipped = self.go(listing, max_requests=3, wall_now_fn=at)
                self.assertEqual(listing.pages, [])  # not a single request
                self.assertEqual(skipped["status"], "skipped")
                self.assertEqual(skipped["cadence"]["cpd_cadence"]["reason"], "operator_review_required")
                self.assertTrue(refresh.load_raw_state(self.db_path)["cpd"]["operator_review_required"])
                self.assertEqual(len(self.runs()), 2)

    def test_lost_state_keeps_the_latch_when_the_faulted_runs_later_activity_is_unreadable(self):
        # The head run (created Oct 1) is resumed and faults on Oct 5, after the recheck (created
        # and finished Oct 3). Its creation instant stays valid but a later activity field is
        # damaged, so when it last did anything cannot be ordered against the recheck's. The ledger
        # gate (Gate B) refuses a row like that outright: the source stays latched (now as
        # ledger_damaged, whatever the lost file said) and no invocation makes a single request.
        corruptions = (
            ("heartbeat and finish", "unreadable", "unreadable"),
            ("heartbeat only", "unreadable", "2026-10-02T01:00:00Z"),
            ("finish only", "2026-10-02T01:00:00Z", "unreadable"),
            ("invalid seconds", "2026-10-05T01:00:61Z", "2026-10-05T01:00:61Z"),
        )
        for label, heartbeat, finished in corruptions:
            for how in self.LOSSES:
                with self.subTest(corrupted=label, loss=how):
                    self.tearDown()
                    self.setUp()
                    with mock.patch.object(db, "utcnow", return_value="2026-10-01T01:00:00Z"):
                        first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
                    self.assertEqual(first["status"], "partial")
                    plan, fake = self.recheck()
                    with plan, fake, mock.patch.object(db, "utcnow", return_value="2026-10-03T01:00:00Z"):
                        self.go(Listing([]), cpd_mode="recheck", wall_now_fn=self.later(2))
                    with mock.patch.object(db, "utcnow", return_value="2026-10-05T01:00:00Z"):
                        with self.assertRaises(ParseError):
                            self.go(Listing(rows_from(1, 4 * 30), broken_page=1), wall_now_fn=self.later(4))
                    self.assertTrue(refresh.load_raw_state(self.db_path)["cpd"]["operator_review_required"])
                    conn = db.connect(self.db_path)
                    try:
                        conn.execute(
                            "UPDATE import_runs SET heartbeat_at = ?, finished_at = ? WHERE id = ?",
                            (heartbeat, finished, first["cpd"]["run_id"]),
                        )
                    finally:
                        conn.close()
                        self.to_rollback_mode()
                    self.lose_state(how)
                    at = lambda: refresh._parse_utc_timestamp("2026-10-07T01:00:00Z")  # noqa: E731
                    cadence = self.go(self.forbidden, dry_run=True, wall_now_fn=at)["cadence"]["cpd_cadence"]
                    self.assertFalse(cadence["due"])
                    self.assertEqual(cadence["reason"], "operator_review_required")
                    self.assertEqual(cadence["latched_fault"]["reason"], "ledger_damaged")
                    listing = Listing(rows_from(1, 4 * 30))
                    blocked = self.go(listing, max_requests=3, wall_now_fn=at)
                    self.assertEqual(listing.pages, [])  # not a single request
                    self.assertEqual((blocked["status"], blocked["reason"]), ("failed", "ledger_damaged"))
                    self.assertEqual(blocked["blocked_sources"], ["cpd"])
                    self.assertEqual(blocked["cadence"]["cpd_cadence"]["reason"], "operator_review_required")
                    saved = refresh.load_raw_state(self.db_path)
                    self.assertTrue(saved["cpd"]["operator_review_required"])
                    self.assertEqual(saved["cpd"]["latched_fault"]["reason"], "ledger_damaged")
                    self.assertTrue(saved["maintenance_pending"])
                    self.assertEqual(len(self.runs()), 2)

    def test_lost_state_keeps_every_safeguard_when_the_runs_mode_marker_is_damaged(self):
        # Two pages commit and the third page's schema fault latches the source. The run's own
        # record then loses its mode marker (the thing a corrupted record loses first) and the
        # state file goes with it: the algorithm, the source-default sentinels and the cursor
        # still say what the run was, so the latch, the cooldown and the owed maintenance stay.
        damages = (
            ("mode removed", lambda signature: signature.pop("mode")),
            ("mode misspelt", lambda signature: signature.update(mode="incrementa1")),
            ("mode and algorithm removed", lambda signature: [signature.pop("mode"), signature.pop("algorithm")]),
        )
        for label, damage in damages:
            for how in self.LOSSES:
                with self.subTest(damage=label, loss=how):
                    self.tearDown()
                    self.setUp()
                    with self.assertRaises(ParseError):
                        self.go(Listing(rows_from(1, 4 * 30), broken_page=3))
                    (run,) = self.runs()
                    self.assertEqual((run["status"], run["reason"], run["pages_committed"]), ("failed", "schema_changed", 2))
                    self.assertTrue(refresh.load_raw_state(self.db_path)["cpd"]["operator_review_required"])  # control
                    signature = json.loads(run["query_signature"])
                    damage(signature)
                    conn = db.connect(self.db_path)
                    try:
                        conn.execute(
                            "UPDATE import_runs SET query_signature = ? WHERE id = ?", (json.dumps(signature), run["id"])
                        )
                    finally:
                        conn.close()
                        self.to_rollback_mode()
                    self.lose_state(how)
                    at = self.real_clock(3 * 86400)
                    plan = self.go(self.forbidden, dry_run=True, wall_now_fn=at)
                    cadence = plan["cadence"]["cpd_cadence"]
                    self.assertFalse(cadence["due"])
                    self.assertEqual(cadence["reason"], "operator_review_required")
                    self.assertEqual(cadence["latched_fault"]["reason"], "schema_changed")
                    self.assertTrue(plan["maintenance_pending"])
                    listing = Listing(rows_from(1, 4 * 30))
                    skipped = self.go(listing, max_requests=3, wall_now_fn=at)
                    self.assertEqual(listing.pages, [])  # not a single request
                    self.assertEqual(skipped["status"], "skipped")
                    self.assertTrue(skipped["maintenance_only"])
                    self.assertIsNone(skipped["cpd"])
                    self.assertTrue(refresh.load_raw_state(self.db_path)["cpd"]["operator_review_required"])
                    self.assertEqual(len(self.runs()), 1)

    def spies(self, stack):
        geocode = stack.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
        quality = stack.enter_context(
            mock.patch.object(refresh.local_quality, "run_quality", wraps=refresh.local_quality.run_quality)
        )
        return geocode, quality

    def test_lost_state_after_committed_pages_runs_the_owed_maintenance_even_when_not_due(self):
        for how in self.LOSSES:
            with self.subTest(loss=how):
                self.tearDown()
                self.setUp()
                first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
                self.assertEqual(first["status"], "partial")
                self.lose_state(how)
                with contextlib.ExitStack() as stack:
                    geocode, quality = self.spies(stack)
                    plan = self.go(self.forbidden, dry_run=True, wall_now_fn=self.real_clock())
                    # The ledger cannot prove maintenance ran, and a dry run only says so.
                    self.assertTrue(plan["maintenance_pending"])
                    self.assertFalse(plan["cadence"]["cpd_cadence"]["due"])  # the cooldown still holds
                    self.assertEqual((geocode.call_count, quality.call_count, len(self.backups)), (0, 0, 1))
                    # The next live invocation runs it, without a request and without any success.
                    owed = self.go(self.forbidden, wall_now_fn=self.real_clock())
                    self.assertEqual((geocode.call_count, quality.call_count), (1, 1))
                    self.assertEqual(len(self.backups), 2)  # written, so backed up first
                    self.assertEqual((owed["status"], owed["reason"]), ("skipped", "not_due"))
                    self.assertTrue(owed["maintenance_only"])
                    self.assertIsNone(owed["cpd"])
                    self.assertEqual(owed["quality"]["status"], "pass")
                    state = refresh.load_raw_state(self.db_path)
                    self.assertFalse(state["maintenance_pending"])
                    for scope in (state, state["cpd"], state["crimes"]):
                        self.assertIsNone(scope["last_success_at"])
                    self.assertIsNotNone(state["cpd"]["last_attempt_at"])  # the cooldown still anchors
                    # Once passed it is paid: the next tick is a plain not-due skip.
                    again = self.go(self.forbidden, wall_now_fn=self.real_clock())
                    self.assertEqual((again["status"], again["reason"]), ("skipped", "not_due"))
                    self.assertNotIn("maintenance_only", again)
                    self.assertEqual((geocode.call_count, quality.call_count, len(self.backups)), (1, 1, 2))
                self.assertEqual(len(self.runs()), 1)

    def test_lost_state_owed_maintenance_that_keeps_failing_is_retried_once_per_interval(self):
        first = self.go(Listing(rows_from(1, 4 * 30)), max_requests=3)
        self.assertEqual(first["status"], "partial")
        self.lose_state("deleted")
        failing = {"status": "fail", "reason": "invariant_failed"}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(refresh.local_quality, "run_quality", return_value=failing))
            geocode = stack.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
            failed = self.go(self.forbidden, wall_now_fn=self.real_clock())
            self.assertEqual((failed["status"], failed["reason"]), ("failed", "invariant_failed"))
            self.assertTrue(refresh.load_raw_state(self.db_path)["maintenance_pending"])  # still owed
            # Local, but it backs up and writes: ticks inside the interval do not repeat it.
            for _ in range(3):
                held = self.go(self.forbidden, wall_now_fn=self.real_clock(3600))
                self.assertEqual((held["status"], held["reason"]), ("skipped", "not_due"))
            self.assertEqual((geocode.call_count, len(self.backups)), (1, 2))
            self.assertIsNone(refresh.load_raw_state(self.db_path)["last_success_at"])
        # A full interval later the source is due again: it resumes its run and, with the
        # maintenance passing now, clears what it owed.
        listing = Listing(rows_from(1, 4 * 30))
        resumed = self.go(listing, max_requests=3, wall_now_fn=self.real_clock(86400 + 3600))
        self.assertEqual(resumed["cpd"]["run_id"], first["cpd"]["run_id"])
        self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_lost_state_without_committed_pages_owes_no_maintenance(self):
        for how in self.LOSSES:
            with self.subTest(loss=how):
                self.tearDown()
                self.setUp()
                with self.assertRaises(ParseError):
                    self.go(Listing(rows_from(1, 4 * 30), broken_page=1))  # faults before any commit
                (run,) = self.runs()
                self.assertEqual(run["pages_committed"], 0)
                self.lose_state(how)
                with contextlib.ExitStack() as stack:
                    geocode, quality = self.spies(stack)
                    plan = self.go(self.forbidden, dry_run=True, wall_now_fn=self.real_clock(3 * 86400))
                    self.assertFalse(plan["maintenance_pending"])
                    skipped = self.go(self.forbidden, wall_now_fn=self.real_clock(3 * 86400))
                    self.assertEqual((skipped["status"], skipped["reason"]), ("skipped", "not_due"))
                    self.assertNotIn("maintenance_only", skipped)
                    self.assertEqual((geocode.call_count, quality.call_count, len(self.backups)), (0, 0, 1))

    def test_a_source_that_was_never_refreshed_is_due_even_beside_a_historical_run(self):
        conn = db.connect(self.db_path)
        try:
            run = db.resume_or_start_run(conn, CPD_SOURCE_ID, cpd.query_signature("", "ASC"))
            db.finish_run(conn, run, "partial", "budget_reached")
        finally:
            conn.close()
        plan = self.go(self.forbidden, dry_run=True, wall_now_fn=self.real_clock())
        self.assertTrue(plan["cadence"]["cpd_cadence"]["due"])  # no refresh ever touched it


class CliRealRunTests(IncrementalRefreshCase):
    """The real command line, one synthetic source failure, every consequence at once."""

    def test_request_failed_after_committed_pages_is_a_failed_run_that_keeps_its_cooldown(self):
        listing = Listing(rows_from(1, 4 * 30))

        def fail_after_three(url, timeout, call_num):
            if len(listing.pages) >= 3:
                raise urllib.error.URLError("synthetic failure")
            return listing(url, timeout, call_num)

        real_run = refresh.run_refresh
        wall = lambda: 1_790_000_000 + self.clock.now()  # noqa: E731

        def run_with_fixtures(**kwargs):
            kwargs.update(
                now_fn=self.clock.now,
                sleep_fn=self.clock.sleep,
                wall_now_fn=wall,
                opener=FakeOpener(fail_after_three),
                backup_runner=self.backup,
            )
            return real_run(**kwargs)

        self.to_rollback_mode()
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(cli, "_install_signal_handler"))
            stack.enter_context(mock.patch.object(cli, "_should_stop", return_value=False))
            stack.enter_context(mock.patch.object(cli.data_refresh, "run_refresh", side_effect=run_with_fixtures))
            geocode = stack.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
            quality = stack.enter_context(
                mock.patch.object(refresh.local_quality, "run_quality", wraps=refresh.local_quality.run_quality)
            )
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            code = cli.main(["refresh", "--db", self.db_path, "--sources", "cpd", "--cpd-mode", "incremental"])
        self.to_rollback_mode()

        self.assertEqual(code, 5)
        self.assertEqual(stdout.getvalue(), "")
        (line,) = stderr.getvalue().splitlines()  # one sanitized line, no traceback
        self.assertTrue(line.startswith("[ingest] request failed after bounded retries"), line)
        for private in (self.temp, "synthetic failure", "http", "Traceback"):
            self.assertNotIn(private, line)
        (run,) = self.runs()
        self.assertEqual((run["status"], run["reason"], run["pages_committed"]), ("failed", "request_failed", 3))
        self.assertEqual((geocode.call_count, quality.call_count), (1, 1))  # pages were written
        state = refresh.load_raw_state(self.db_path)
        self.assertFalse(state["maintenance_pending"])
        self.assertIsNone(state["last_success_at"])
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertEqual(state["cpd"]["last_attempt_mode"], "incremental")
        self.assertEqual(state["cpd"]["last_attempt_run_id"], run["id"])
        self.assertFalse(state["cpd"]["operator_review_required"])  # a request failure is not a latch
        cadence = refresh.check_cadence(state, 1, "cpd", now_epoch=wall())["cpd_cadence"]
        self.assertFalse(cadence["due"])  # the failed attempt keeps its full interval
        self.assertGreater(cadence["seconds_until_due"], 0)


if __name__ == "__main__":
    unittest.main()
