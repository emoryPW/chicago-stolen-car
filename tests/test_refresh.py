"""Synthetic unit tests for budget, recurring refresh, cadence, fair CPD queue, and locks."""

from __future__ import annotations

from datetime import date
import http.server
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID, cli, cpd, crimes, db, refresh
from ingestion.budget import (
    DEFAULT_CPD_MAX_ATTEMPTS,
    DEFAULT_CRIME_MAX_ATTEMPTS,
    MAX_COMBINED_ATTEMPTS,
    MAX_COMBINED_SECONDS,
    BudgetExceeded,
    BudgetTracker,
    BudgetedHttpClient,
    validate_budget_overrides,
)
from ingestion.locks import LockUnavailable, source_lock, workflow_lock
from ingestion.normalize import ParseError, public_id


def _make_crime_schema_json(columns=None):
    cols = columns if columns is not None else list(crimes.CRIME_REQUIRED_COLUMNS)
    return json.dumps({"columns": [{"fieldName": c} for c in cols]})


def _make_crime_rows_json(rows):
    return json.dumps(rows)


def _make_cpd_html(record_type: str, total_count: int, rows_data, page: int = 1, has_next: bool = False):
    trs = []
    for r in rows_data:
        trs.append(
            """
            <tr>
              <td class="recordType">{rtype}</td>
              <td class="rdnumber">{rd}</td>
              <td class="inventorynumber">{inv}</td>
              <td class="vin">{vin}</td>
              <td>{plate}</td>
              <td class="licenseplatestate">{state}</td>
              <td class="vehicleyear">{year}</td>
              <td class="vehiclemake">{make}</td>
              <td>BLACK</td>
              <td>BLACK</td>
              <td class="towdate">{tow_date}</td>
              <td class="towoccurence">{block}</td>
              <td>10000 S DOTY</td>
            </tr>
            """.format(
                rtype=r.get("record_type", record_type),
                rd=r.get("rd", "JJ999999"),
                inv=r.get("inv", "123456"),
                vin=r.get("vin", "1HGCM82633A004352"),
                plate=r.get("plate", "SECRETPLATE99"),
                state=r.get("state", "IL"),
                year=r.get("year", "2020"),
                make=r.get("make", "HONDA"),
                tow_date=r.get("tow_date", "Oct 01, 2026"),
                block=r.get("block", "123 N STATE ST"),
            )
        )
    next_li = (
        f'<li class="next"><a href="/FindMyCar/Vehicle/Results?page={page+1}">Next</a></li>'
        if has_next
        else ""
    )
    return """
    <html><body>
      <div>Total Count: <span class="badge">{total}</span></div>
      <table>
        <thead>
          <tr>
            <th>Record Type</th><th>RD Number</th><th>Inventory Number</th><th>VIN</th>
            <th>License Plate</th><th>License Plate State</th><th>Vehicle Year</th>
            <th>Vehicle Make</th><th>Top Color</th><th>Bottom Color</th>
            <th>Tow Date</th><th>Tow Block Occurence</th><th>Pound Location</th>
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
      <ul class="pagination">
        <li class="active"><a href="/FindMyCar/Vehicle/Results?page={page}">{page}</a></li>
        {next_li}
      </ul>
    </body></html>
    """.format(total=total_count, rows="".join(trs), page=page, next_li=next_li)


class FakeClock:
    def __init__(self, initial: float = 1000.0):
        self.current = float(initial)

    def now(self) -> float:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.current += max(0.0, float(seconds))


class FakeHandle:
    def __init__(
        self,
        body: str | bytes,
        status: int = 200,
        length: int | None = None,
        headers: dict | None = None,
    ):
        self._body = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        self._stream = io.BytesIO(self._body)
        self.status = status
        self.length = len(self._body) if length is None else length
        self.headers = (
            headers
            if headers is not None
            else {"content-length": str(len(self._body))}
        )

    def read1(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            res = self._stream.read()
        else:
            res = self._stream.read(n)
        if self.length is not None:
            self.length = max(0, self.length - len(res))
        return res

    def read(self, n: int = -1) -> bytes:
        return self.read1(n)

    def isclosed(self) -> bool:
        return self._stream.tell() >= len(self._body)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class FakeOpener:
    _is_synthetic_fixture = True

    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def open(self, request, timeout=None):
        self.calls.append((request.full_url, timeout))
        return self.responder(request.full_url, timeout, len(self.calls))


class BudgetTests(unittest.TestCase):
    def test_validate_budget_overrides_clamps_to_combined_ceiling(self):
        req, sec = validate_budget_overrides(None, None)
        self.assertEqual(req, MAX_COMBINED_ATTEMPTS)
        self.assertEqual(sec, MAX_COMBINED_SECONDS)

        req2, sec2 = validate_budget_overrides(500, 9999.0)
        self.assertEqual(req2, MAX_COMBINED_ATTEMPTS)
        self.assertEqual(sec2, MAX_COMBINED_SECONDS)

        req3, sec3 = validate_budget_overrides(20, 120.0)
        self.assertEqual(req3, 20)
        self.assertEqual(sec3, 120.0)

        with self.assertRaises(ValueError):
            validate_budget_overrides(0, 100.0)
        with self.assertRaises(ValueError):
            validate_budget_overrides(10, 0.0)

    def test_parent_and_child_budget_share_attempts_and_clip_timeout(self):
        clock = FakeClock(100.0)
        parent = BudgetTracker(max_attempts=5, max_seconds=50.0, delay=2.0, now_fn=clock.now, sleep_fn=clock.sleep)
        child = BudgetTracker(
            max_attempts=12,
            max_seconds=180.0,
            delay=2.0,
            now_fn=clock.now,
            sleep_fn=clock.sleep,
            parent=parent,
        )
        self.assertEqual(child.remaining_attempts, 5)
        self.assertEqual(child.remaining_seconds, 50.0)
        self.assertEqual(child.clip_timeout(60.0), 50.0)

        # Fresh clients sharing the same budget tracker cannot exceed the attempt limit
        def responder(url, timeout, call_num):
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)

        opener = FakeOpener(responder)
        client1 = BudgetedHttpClient(child, base_timeout=60.0, opener=opener)
        with self.assertRaises(Exception):
            client1.get("https://example.test/1")
        # Max 2 attempts per logical request
        self.assertEqual(child.attempts_used, 2)
        self.assertEqual(parent.attempts_used, 2)

        # Fresh client 2
        client2 = BudgetedHttpClient(child, base_timeout=60.0, opener=opener)
        with self.assertRaises(Exception):
            client2.get("https://example.test/2")
        self.assertEqual(child.attempts_used, 4)
        self.assertEqual(parent.attempts_used, 4)

        # Fresh client 3 only has 1 attempt left in parent budget of 5
        client3 = BudgetedHttpClient(child, base_timeout=60.0, opener=opener)
        with self.assertRaises(Exception):
            client3.get("https://example.test/3")
        self.assertEqual(child.attempts_used, 5)
        self.assertEqual(parent.attempts_used, 5)
        self.assertTrue(child.is_exhausted)
        self.assertTrue(parent.is_exhausted)

        # Any further request immediately raises BudgetExceeded without calling opener
        with self.assertRaises(BudgetExceeded):
            client3.get("https://example.test/4")
        self.assertEqual(len(opener.calls), 5)


class RefreshOrchestrationTests(unittest.TestCase):
    def _to_rollback_mode(self):
        rconn = db.sqlite3.connect(self.db_path)
        rconn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        rconn.execute("PRAGMA journal_mode = DELETE").fetchall()
        rconn.close()
        for suffix in ("-wal", "-shm"):
            if os.path.exists(self.db_path + suffix):
                os.remove(self.db_path + suffix)

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="cva-refresh-test-")
        self.db_path = os.path.join(self.temp_dir, "vehicles.sqlite")
        conn = db.connect(self.db_path)
        conn.close()
        self._to_rollback_mode()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _seed_cpd_coverage_run_at_boundary(self, frontier: str = "2026-10-08"):
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = cpd.query_signature("", "ASC")
            run = db.start_run(conn, CPD_SOURCE_ID, sig, page_budget=10)
            # Commit a dated row on 2026-10-05 across a rebuild band and an undated boundary page
            rec1 = db.EventRecord(
                source_id=CPD_SOURCE_ID,
                source_row_key="cpd-row-1",
                record_type="TOW",
                occurred_at="2026-10-05",
                occurred_date="2026-10-05",
                block="001XX N STATE ST",
                block_key="001XX N STATE ST",
                location_method="unmapped",
            )
            cursor = {
                "committed_page": 100,
                "frontier_date": frontier,
                "last_page_rows": 20,
                "last_page_dated_rows": 0,
            }
            db.commit_page(conn, run, [rec1], salt, False, cursor, public_id)
            db.finish_run(conn, run, "partial", "budget_reached")
        finally:
            conn.close()
        self._to_rollback_mode()

    def test_dry_run_makes_no_network_calls_writes_no_state_and_takes_no_locks(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-09")

        def forbidden_opener(*args, **kwargs):
            raise AssertionError("dry-run must not contact sources")

        with mock.patch("ingestion.crimes.chicago_today", return_value=date(2026, 10, 11)):
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                dry_run=True,
                opener=FakeOpener(forbidden_opener),
            )

        self.assertEqual(report["mode"], "dry_run")
        self.assertEqual(report["status"], "planned")
        self.assertFalse(report["writes_performed"])
        self.assertFalse(os.path.exists(refresh.state_path(self.db_path)))
        self.assertFalse(
            os.path.exists(os.path.join(self.temp_dir, ".vehicles.sqlite.workflow.lock"))
        )

    def test_nonexistent_database_fails_sanitized_on_dry_run(self):
        missing = os.path.join(self.temp_dir, "missing.sqlite")
        with self.assertRaises(refresh.RefreshError) as ctx:
            refresh.run_refresh(db_path=missing, dry_run=True)
        self.assertEqual(ctx.exception.reason, "database_missing")
        self.assertNotIn(missing, str(ctx.exception))

    def test_unfinished_crime_scope_resumes_before_new_overlap_window(self):
        conn = db.connect(self.db_path)
        try:
            sig = crimes.query_signature("2026-08-01", "2026-09-01", 5000)
            run = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig,
                requested_from="2026-08-01",
                requested_to="2026-09-01",
                page_budget=5,
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            run_id = run.id
        finally:
            conn.close()
        self._to_rollback_mode()

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            plan = refresh.plan_crime_scope(conn_ro, state, today=date(2026, 10, 11))
            self.assertEqual(plan["mode"], "resume_unfinished")
            self.assertEqual(plan["resume_run_id"], run_id)
            self.assertEqual(plan["since"], "2026-08-01")
            self.assertEqual(plan["until"], "2026-09-01")
            self.assertFalse(plan["refresh"])
        finally:
            conn_ro.close()

    def test_cadence_daily_and_72h_due_and_force(self):
        state = refresh._empty_state()
        # Never succeeded -> due
        c1 = refresh.check_cadence(state, interval_days=1, sources="crimes", force=False, now_epoch=200000)
        self.assertTrue(c1["due"])

        state["crimes"]["last_success_at"] = "1970-01-03T00:00:00Z"  # epoch 172800
        # 12 hours later -> not due for 1-day
        c2 = refresh.check_cadence(state, interval_days=1, sources="crimes", force=False, now_epoch=172800 + 43200)
        self.assertFalse(c2["due"])

        # 25 hours later -> due for 1-day, but not due for 3-day (72h)
        c3 = refresh.check_cadence(state, interval_days=1, sources="crimes", force=False, now_epoch=172800 + 90000)
        self.assertTrue(c3["due"])
        c4 = refresh.check_cadence(state, interval_days=3, sources="crimes", force=False, now_epoch=172800 + 90000)
        self.assertFalse(c4["due"])

        # Force overrides cadence
        c5 = refresh.check_cadence(state, interval_days=3, sources="crimes", force=True, now_epoch=172800 + 90000)
        self.assertTrue(c5["due"])
        self.assertTrue(c5["forced"])

    def test_fair_cpd_queue_rotates_dates_instead_of_permanent_oldest_three(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-06")
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh._empty_state()
            # First pass picks 3 dates with 0 attempts
            q1 = refresh.plan_cpd_queue(conn_ro, state, max_dates=3, today=date(2026, 10, 11))
            first_three = q1["selected_dates"]
            self.assertEqual(len(first_three), 3)
            self.assertGreater(q1["backlog"]["total_eligible"], 3)


            # Simulate those 3 dates having been attempted once without verifying
            for d in first_three:
                state["cpd"]["date_queue_history"][d] = {
                    "attempts": 1,
                    "last_attempt_at": "2026-10-11T01:00:00Z",
                    "last_status": "unverified",
                }
            # Next pass must pick unattempted dates rather than the same oldest 3
            q2 = refresh.plan_cpd_queue(conn_ro, state, max_dates=3, today=date(2026, 10, 11))
            second_three = q2["selected_dates"]
            self.assertEqual(len(second_three), 3)
            self.assertEqual(set(first_three) & set(second_three), set())
        finally:
            conn_ro.close()

    def test_preflight_crime_schema_detects_missing_column_and_allows_null_cells(self):
        clock = FakeClock()
        budget = BudgetTracker(12, 180.0, now_fn=clock.now, sleep_fn=clock.sleep)

        # Missing required column 'case_number' fails schema check
        bad_cols = [c for c in crimes.CRIME_REQUIRED_COLUMNS if c != "case_number"]
        bad_opener = FakeOpener(lambda url, t, n: FakeHandle(_make_crime_schema_json(bad_cols)))
        bad_client = BudgetedHttpClient(budget, opener=bad_opener)
        with self.assertRaises(ParseError):
            crimes.preflight_crime_schema(bad_client)

        # Valid column metadata succeeds, and rows with null optional cells parse cleanly
        good_opener = FakeOpener(lambda url, t, n: FakeHandle(_make_crime_schema_json()))
        good_client = BudgetedHttpClient(budget, opener=good_opener)
        meta = crimes.preflight_crime_schema(good_client)
        self.assertEqual(meta["status"], "ok")

        rows_with_nulls = _make_crime_rows_json([
            {
                "id": "1001",
                "date": "2026-10-01T12:00:00.000",
                "case_number": None,
                "block": None,
                "description": None,
                "latitude": None,
                "longitude": None,
                "updated_on": None,
            }
        ])
        parsed = crimes.parse_page(rows_with_nulls)
        rec = crimes.to_record(parsed[0])
        self.assertEqual(rec.source_row_key, "1001")
        self.assertEqual(rec.location_method, "unmapped")

    def test_live_crimes_refresh_runs_backup_geocode_and_quality_even_on_partial_budget_stop(self):
        clock = FakeClock()
        backups_called = []

        def fake_backup(db_p, out_p):
            backups_called.append((db_p, out_p))
            shutil.copyfile(db_p, out_p)

        # Page 1 returns 5000 rows, then budget stops before page 2
        page1_rows = [
            {
                "id": str(50000 + i),
                "case_number": "JJ{}".format(10000 + i),
                "date": "2026-10-01T10:00:00.000",
                "block": "001XX N STATE ST",
                "description": "AUTOMOBILE",
                "latitude": "41.8819",
                "longitude": "-87.6278",
                "updated_on": "2026-10-02T10:00:00.000",
            }
            for i in range(5)
        ]

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            return FakeHandle(_make_crime_rows_json(page1_rows))

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.crimes.DEFAULT_PAGE_SIZE", 5
        ), mock.patch("ingestion.refresh.DEFAULT_PAGE_SIZE", 5):
            # Give max_requests=2: 1 for preflight + 1 for page 1, so it stops on budget before page 2
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="crimes",
                max_requests=2,
                max_seconds=60.0,
                now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(responder),
                backup_runner=fake_backup,
            )

        self.assertEqual(len(backups_called), 1)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["reason"], "budget_reached")
        self.assertTrue(report["writes_performed"])
        self.assertIsNotNone(report["geocode"])
        self.assertIsNotNone(report["quality"])
        self.assertEqual(report["quality"]["status"], "pass")

        # Verify last_success_at was NOT advanced on partial budget stop
        saved = refresh.load_raw_state(self.db_path)
        self.assertIsNotNone(saved["last_attempt_at"])
        self.assertIsNone(saved["last_success_at"])
        self.assertIsNone(saved["crimes"]["last_success_at"])

    def test_workflow_lock_prevents_concurrent_refresh_or_manual_writer(self):
        with workflow_lock(self.db_path):
            with self.assertRaises(LockUnavailable):
                refresh.run_refresh(db_path=self.db_path, sources="crimes", force=True)
            with contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["recheck", "--db", self.db_path, "--dates", "2026-10-01"])
            self.assertEqual(code, 6)

    def test_downtime_expands_overlap_window_past_35_days_and_corrupted_state_recovers(self):
        # Write corrupted state file beside DB
        with open(refresh.state_path(self.db_path), "w", encoding="utf-8") as f:
            f.write("{corrupted json")

        # Seed a completed crime run ending 60 days before 2026-10-11 (2026-08-12)
        conn = db.connect(self.db_path)
        try:
            sig = crimes.query_signature("2026-07-01", "2026-08-12", 5000)
            run = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig,
                requested_from="2026-07-01",
                requested_to="2026-08-12",
                page_budget=5,
            )
            db.finish_run(conn, run, "complete", "traversal_complete")
        finally:
            conn.close()
        rconn = db.sqlite3.connect(self.db_path)
        rconn.execute("PRAGMA journal_mode = DELETE")
        rconn.close()
        for ext in ("-wal", "-shm", "-journal"):
            sidecar = self.db_path + ext
            if os.path.exists(sidecar):
                os.unlink(sidecar)

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            raw = refresh.load_raw_state(self.db_path)
            state = refresh.reconcile_state_with_db(conn_ro, raw)
            plan = refresh.plan_crime_scope(conn_ro, state, today=date(2026, 10, 11))
            self.assertIn(plan["mode"], ("overlap_window", "expanded_overlap"))
            self.assertEqual(plan["since"], "2026-08-05")
            self.assertLess(plan["since"], "2026-09-06")  # Expanded earlier than 35-day window

        finally:
            conn_ro.close()

    def test_cpd_budget_stop_during_wait_never_retires_date_or_advances_success(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-10")
        clock = FakeClock(1595.0)  # Inside rebuild band so wait_for_locate_window sleeps

        def responder(url, timeout, call_num):
            raise AssertionError("should stop during rebuild wait before making request")

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.recheck.chicago_today", return_value=date(2026, 10, 11)
        ):
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="cpd",
                max_dates=2,
                max_requests=10,
                max_seconds=5.0,  # Less than rebuild band wait (~295s)
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(responder),
                backup_runner=lambda d, o: None,
            )

        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["cpd"]["status"], "partial")
        self.assertEqual(report["cpd"]["reason"], "budget_reached")
        self.assertEqual(report["cpd"]["dates_completed"], 0)

        saved = refresh.load_raw_state(self.db_path)
        self.assertIsNone(saved["cpd"]["last_success_at"])
        self.assertEqual(saved["cpd"]["date_queue_history"], {})

    def test_obsolete_partial_versus_newer_complete_runs(self):
        conn = db.connect(self.db_path)
        try:
            # Older partial run from July/August
            sig_old = crimes.query_signature("2026-07-01", "2026-08-01", 5000)
            run_old = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig_old,
                requested_from="2026-07-01",
                requested_to="2026-08-01",
                page_budget=5,
            )
            db.finish_run(conn, run_old, "partial", "budget_reached")

            # Newer complete run from October
            sig_new = crimes.query_signature("2026-09-01", "2026-10-05", 5000)
            run_new = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig_new,
                requested_from="2026-09-01",
                requested_to="2026-10-05",
                page_budget=5,
            )
            db.finish_run(conn, run_new, "complete", "traversal_complete")
        finally:
            conn.close()
        self._to_rollback_mode()

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            plan = refresh.plan_crime_scope(conn_ro, state, today=date(2026, 10, 11))
            self.assertEqual(plan["mode"], "overlap_window")
            self.assertIsNone(plan["resume_run_id"])
            self.assertTrue(plan["refresh"])
        finally:
            conn_ro.close()

    def test_genuine_latest_resume_and_incompatible_signature_rejection(self):
        conn = db.connect(self.db_path)
        try:
            sig = crimes.query_signature("2026-09-01", "2026-10-01", 2500)
            run = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig,
                requested_from="2026-09-01",
                requested_to="2026-10-01",
                page_budget=5,
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            run_id = run.id
        finally:
            conn.close()
        self._to_rollback_mode()

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            plan = refresh.plan_crime_scope(conn_ro, state, today=date(2026, 10, 11))
            self.assertEqual(plan["mode"], "resume_unfinished")
            self.assertEqual(plan["resume_run_id"], run_id)
            self.assertEqual(plan["page_size"], 2500)
        finally:
            conn_ro.close()

        # Corrupt stored signature to be incompatible with bounds
        conn = db.connect(self.db_path)
        try:
            bad_sig = dict(sig, select="id,date")
            conn.execute(
                "UPDATE import_runs SET query_signature = ? WHERE id = ?",
                (json.dumps(bad_sig), run_id),
            )
        finally:
            conn.close()
        self._to_rollback_mode()

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            with self.assertRaises(db.ResumeMismatch):
                refresh.plan_crime_scope(conn_ro, state, today=date(2026, 10, 11))
        finally:
            conn_ro.close()

    def test_same_id_partial_restoration_with_newer_success_state_clears_phantom_success(self):
        conn = db.connect(self.db_path)
        try:
            sig = crimes.query_signature("2026-09-01", "2026-10-10", 5000)
            run = db.start_run(
                conn,
                CRIME_SOURCE_ID,
                sig,
                requested_from="2026-09-01",
                requested_to="2026-10-10",
                page_budget=5,
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            run_id = run.id
        finally:
            conn.close()
        self._to_rollback_mode()

        # Newer state file claims this same run_id completed recently
        st = refresh._empty_state()
        st["last_success_at"] = "2026-10-11T00:00:00Z"
        st["crimes"]["last_success_run_id"] = run_id
        st["crimes"]["last_success_at"] = "2026-10-11T00:00:00Z"
        st["crimes"]["last_success_scope"] = {"since": "2026-09-01", "until": "2026-10-10"}
        refresh.save_state_atomic(self.db_path, st)

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            reconciled = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            self.assertIsNone(reconciled["crimes"]["last_success_run_id"])
            self.assertIsNone(reconciled["crimes"]["last_success_at"])
            self.assertIsNone(reconciled["last_success_at"])
            cad = refresh.check_cadence(reconciled, interval_days=3, sources="crimes", force=False)
            self.assertTrue(cad["due"])
            self.assertEqual(cad["seconds_until_due"], 0)
        finally:
            conn_ro.close()

    def test_page_one_centroid_reset_followed_by_malformed_json_triggers_maintenance(self):
        # Seed a source-mapped crime on the same block and a crime row with derived centroid
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = crimes.query_signature("2026-09-01", "2026-10-01", 5)
            r0 = db.start_run(conn, CRIME_SOURCE_ID, sig, requested_from="2026-09-01", requested_to="2026-10-01")
            support_rec = db.EventRecord(
                source_id=CRIME_SOURCE_ID,
                source_row_key="100",
                record_type="STLVEH",
                occurred_at="2026-09-10T10:00:00",
                occurred_date="2026-09-10",
                block="001XX N STATE ST",
                block_key="001XX N STATE ST",
                latitude=41.8819,
                longitude=-87.6278,
                location_method="source",
                description="AUTOMOBILE",
            )
            target_rec = db.EventRecord(
                source_id=CRIME_SOURCE_ID,
                source_row_key="200",
                record_type="STLVEH",
                occurred_at="2026-10-01T10:00:00",
                occurred_date="2026-10-01",
                block="001XX N STATE ST",
                block_key="001XX N STATE ST",
                latitude=41.8819,
                longitude=-87.6278,
                location_method="block-centroid",
                description="AUTOMOBILE",
            )
            db.commit_page(conn, r0, [support_rec, target_rec], salt, True, {"prev_id": 0, "last_id": 200}, public_id)
            # Set target_rec to block-centroid explicitly as geocode would
            conn.execute(
                "UPDATE events SET location_method = 'block-centroid', latitude = 41.8819, longitude = -87.6278 "
                "WHERE source_id = ? AND source_row_key = '200'",
                (CRIME_SOURCE_ID,),
            )
            db.finish_run(conn, r0, "complete", "traversal_complete")
        finally:
            conn.close()
        self._to_rollback_mode()

        # Page 1 re-upserts row 200 with null coords (resetting centroid to unmapped),
        # and returns 2 rows (== page_size=2) so page 2 is requested and returns malformed JSON
        page1_rows = [
            {
                "id": "200",
                "case_number": "JJ200",
                "date": "2026-10-01T10:00:00.000",
                "block": "001XX N STATE ST",
                "description": "AUTOMOBILE",
                "latitude": None,
                "longitude": None,
                "updated_on": "2026-10-02T10:00:00.000",
            },
            {
                "id": "201",
                "case_number": "JJ201",
                "date": "2026-10-01T11:00:00.000",
                "block": "001XX N STATE ST",
                "description": "AUTOMOBILE",
                "latitude": "41.8819",
                "longitude": "-87.6278",
                "updated_on": "2026-10-02T11:00:00.000",
            },
        ]

        data_calls = [0]

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            data_calls[0] += 1
            if data_calls[0] == 1:
                return FakeHandle(_make_crime_rows_json(page1_rows))
            return FakeHandle("{malformed json on page 2")

        clock = FakeClock()
        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.crimes.DEFAULT_PAGE_SIZE", 2
        ), mock.patch("ingestion.refresh.DEFAULT_PAGE_SIZE", 2):
            with self.assertRaises(ParseError):
                refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="crimes",
                    force=True,
                    now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    opener=FakeOpener(responder),
                    backup_runner=lambda d, o: None,
                )

        # Verify geocode ran in the outer finalization block and restored block-centroid on row 200
        conn = db.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT location_method, latitude, longitude FROM events WHERE source_id = ? AND source_row_key = '200'",
                (CRIME_SOURCE_ID,),
            ).fetchone()
            self.assertEqual(row["location_method"], "block-centroid")
            self.assertAlmostEqual(float(row["latitude"]), 41.8819, places=4)
        finally:
            conn.close()

    def test_maintenance_failure_and_reload_does_not_advance_success_timestamp(self):
        clock = FakeClock()
        page1_rows = [
            {
                "id": "9001",
                "case_number": "JJ9001",
                "date": "2026-10-01T10:00:00.000",
                "block": "001XX N STATE ST",
                "description": "AUTOMOBILE",
                "latitude": "41.8819",
                "longitude": "-87.6278",
                "updated_on": "2026-10-02T10:00:00.000",
            }
        ]

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            return FakeHandle(_make_crime_rows_json(page1_rows))

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.refresh.local_quality.run_quality",
            return_value={"status": "fail", "reason": "invariant_failed"},
        ):
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="crimes",
                force=True,
                now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(responder),
                backup_runner=lambda d, o: None,
            )

        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["quality"]["passed"])
        saved = refresh.load_raw_state(self.db_path)
        self.assertTrue(saved["maintenance_pending"])
        self.assertIsNone(saved["last_success_at"])

        # Reloading and reconciling must NOT reconstruct operational success while maintenance_pending is True
        self._to_rollback_mode()
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            reconciled = refresh.reconcile_state_with_db(conn_ro, saved)
            self.assertIsNone(reconciled["last_success_at"])
            self.assertTrue(reconciled["maintenance_pending"])
        finally:
            conn_ro.close()

    def test_fifteen_minute_ticks_cooldown_and_latched_faults(self):
        state = refresh._empty_state()
        # Simulate a partial/failed attempt at t=100000 without success
        state["crimes"]["last_attempt_at"] = "1970-01-02T03:46:40Z"  # epoch 100000
        # 15 minutes later (epoch 100900): must NOT be due (cooldown protects against 15-min hotloop)
        c_tick = refresh.check_cadence(state, interval_days=1, sources="crimes", force=False, now_epoch=100900)
        self.assertFalse(c_tick["due"])
        self.assertEqual(c_tick["seconds_until_due"], 86400 - 900)

        # Latched schema or access denial fault blocks automatic refresh even after 24h until --force
        state["crimes"]["operator_review_required"] = True
        state["crimes"]["latched_fault"] = {"reason": "access_denied", "at": "1970-01-02T03:46:40Z"}
        c_latched = refresh.check_cadence(
            state, interval_days=1, sources="crimes", force=False, now_epoch=100000 + 90000
        )
        self.assertFalse(c_latched["due"])
        self.assertEqual(c_latched["crimes_cadence"]["reason"], "operator_review_required")

        # --force overrides latched fault
        c_forced = refresh.check_cadence(
            state, interval_days=1, sources="crimes", force=True, now_epoch=100000 + 90000
        )
        self.assertTrue(c_forced["due"])
        self.assertTrue(c_forced["forced"])

    def test_actual_refresh_recheck_result_update_path_across_oct_11_to_15_never_starves_oct_1_to_6(self):
        # Seed coverage run with frontier 2026-10-01 at boundary
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        clock = FakeClock(2000.0)

        def fake_recheck(conn, client_factory, dates=None, **kwargs):
            sig = refresh.cpd_recheck.recheck_signature()
            run = db.start_run(conn, CPD_SOURCE_ID, sig)
            on_start = kwargs.get("on_run_start")
            if on_start:
                on_start(run)
            dates_dict = {
                dt: {"status": refresh.cpd_recheck.STATUS_VERIFIED, "attempts": 1, "pages": 1, "new": 0}
                for dt in (dates or [])
            }
            cursor = {"dates": dates_dict, "totals": {"dates": len(dates_dict), "verified": len(dates_dict)}}
            conn.execute(
                "UPDATE import_runs SET cursor = ?, pages_committed = 1 WHERE id = ?",
                (json.dumps(cursor), run.id),
            )
            db.finish_run(conn, run, "complete", "traversal_complete")
            return {
                "run_id": run.id,
                "source": CPD_SOURCE_ID,
                "mode": "recheck",
                "status": "complete",
                "reason": "traversal_complete",
                "dates_requested": len(dates or []),
                "dates": dates_dict,
                "pages_committed": 1,
                "rows_seen": 1,
                "rows_written": 0,
            }

        visited_dates = set()
        for day_num in range(11, 16):
            sim_today = date(2026, 10, day_num)
            clock.sleep(90000.0)
            with mock.patch("ingestion.refresh.chicago_today", return_value=sim_today), mock.patch(
                "ingestion.refresh.cpd_recheck.recheck", side_effect=fake_recheck
            ):
                rep = refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="cpd",
                    max_dates=5,
                    force=True,
                    now_fn=clock.now,
                    wall_now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    backup_runner=lambda d, o: None,
                )
            self._to_rollback_mode()
            self.assertEqual(rep["cpd"]["status"], "complete")
            saved_state = refresh.load_raw_state(self.db_path)
            for dt in saved_state["cpd"]["last_attempt_dates"]:
                visited_dates.add(dt)

        for early_day in range(1, 7):
            expected_iso = f"2026-10-{early_day:02d}"
            self.assertIn(expected_iso, visited_dates, f"{expected_iso} was starved across Oct 11-15")

    def test_interrupted_active_date_after_unverified_attempt_excludes_from_retirement_and_retains_rows(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        clock = FakeClock(2000.0)

        def fake_recheck_interrupted(conn, client_factory, dates=None, **kwargs):
            sig = refresh.cpd_recheck.recheck_signature()
            run = db.start_run(conn, CPD_SOURCE_ID, sig)
            on_start = kwargs.get("on_run_start")
            if on_start:
                on_start(run)
            target_dt = (dates or ["2026-10-02"])[0]
            dates_dict = {
                target_dt: {
                    "status": refresh.cpd_recheck.STATUS_UNVERIFIED,
                    "attempts": 1,
                    "pages": 1,
                    "new": 2,
                    "interrupted": True,
                }
            }
            cursor = {"dates": dates_dict, "totals": {"dates": 1, "unverified": 1, "pages": 1, "new": 2}}
            conn.execute(
                "UPDATE import_runs SET cursor = ?, pages_committed = 1, rows_written = 2 WHERE id = ?",
                (json.dumps(cursor), run.id),
            )
            db.finish_run(conn, run, "partial", "interrupted")
            return {
                "run_id": run.id,
                "source": CPD_SOURCE_ID,
                "mode": "recheck",
                "status": "partial",
                "reason": "interrupted",
                "dates_requested": len(dates or []),
                "dates": dates_dict,
                "pages_committed": 1,
                "rows_seen": 2,
                "rows_written": 2,
            }

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.refresh.cpd_recheck.recheck", side_effect=fake_recheck_interrupted
        ):
            rep = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="cpd",
                max_dates=1,
                force=True,
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                backup_runner=lambda d, o: None,
            )

        self.assertEqual(rep["status"], "partial")
        saved = refresh.load_raw_state(self.db_path)
        self.assertEqual(saved["cpd"]["date_queue_history"], {})

        conn = db.connect(self.db_path)
        try:
            unv = refresh.cpd_recheck.unverified_attempts(conn)
            self.assertEqual(unv.get("2026-10-02", 0), 0)
        finally:
            conn.close()

    def test_truncated_response_cannot_complete_an_import(self):
        class TruncatedCrimeHandler(http.server.BaseHTTPRequestHandler):
            get_calls = 0

            def log_message(self, *args):
                pass

            def do_GET(self):
                TruncatedCrimeHandler.get_calls += 1
                if "api/views" in self.path:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    body = _make_crime_schema_json().encode("utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                # Declared Content-Length 100, but only 2 bytes '[]' sent
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b"[]")
                self.wfile.flush()

        server = http.server.HTTPServer(("127.0.0.1", 0), TruncatedCrimeHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"

        try:
            with mock.patch(
                "ingestion.crimes.ENDPOINT", f"{base_url}/resource/crimes.json"
            ), mock.patch(
                "ingestion.crimes.CRIME_METADATA_ENDPOINT", f"{base_url}/api/views"
            ), mock.patch(
                "ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)
            ):
                with self.assertRaises(refresh.RequestFailed):
                    refresh.run_refresh(
                        db_path=self.db_path,
                        interval_days=1,
                        sources="crimes",
                        force=True,
                        delay=0.0,
                        timeout=5.0,
                        backup_runner=lambda d, o: None,
                    )

            # 1 preflight + 2 attempts on page 1 = 3 wire GET requests
            self.assertEqual(TruncatedCrimeHandler.get_calls, 3)

            conn = db.connect(self.db_path)
            try:
                row = conn.execute(
                    "SELECT status, reason FROM import_runs WHERE source_id = ? ORDER BY rowid DESC LIMIT 1",
                    (CRIME_SOURCE_ID,),
                ).fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row["status"], "failed")
                self.assertEqual(row["reason"], "request_failed")
            finally:
                conn.close()

            saved = refresh.load_raw_state(self.db_path)
            self.assertIsNone(saved["crimes"]["last_success_at"])
            self.assertIsNone(saved["last_success_at"])
        finally:
            server.shutdown()
            server.server_close()

    def test_truncated_chunked_response_cannot_complete_an_import(self):
        class TruncatedChunkedCrimeHandler(http.server.BaseHTTPRequestHandler):
            get_calls = 0

            def log_message(self, *args):
                pass

            def do_GET(self):
                TruncatedChunkedCrimeHandler.get_calls += 1
                if "api/views" in self.path:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    body = _make_crime_schema_json().encode("utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                # Chunked 2 bytes '[]', but EOF right after '0\r\n' without trailer terminator CRLF
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"2\r\n[]\r\n0\r\n")
                self.wfile.flush()

        server = http.server.HTTPServer(("127.0.0.1", 0), TruncatedChunkedCrimeHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"

        try:
            with mock.patch(
                "ingestion.crimes.ENDPOINT", f"{base_url}/resource/crimes.json"
            ), mock.patch(
                "ingestion.crimes.CRIME_METADATA_ENDPOINT", f"{base_url}/api/views"
            ), mock.patch(
                "ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)
            ):
                with self.assertRaises(refresh.RequestFailed):
                    refresh.run_refresh(
                        db_path=self.db_path,
                        interval_days=1,
                        sources="crimes",
                        force=True,
                        delay=0.0,
                        timeout=5.0,
                        backup_runner=lambda d, o: None,
                    )

            self.assertEqual(TruncatedChunkedCrimeHandler.get_calls, 3)

            conn = db.connect(self.db_path)
            try:
                row = conn.execute(
                    "SELECT status, reason FROM import_runs WHERE source_id = ? ORDER BY rowid DESC LIMIT 1",
                    (CRIME_SOURCE_ID,),
                ).fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row["status"], "failed")
                self.assertEqual(row["reason"], "request_failed")
            finally:
                conn.close()

            saved = refresh.load_raw_state(self.db_path)
            self.assertIsNone(saved["crimes"]["last_success_at"])
            self.assertIsNone(saved["last_success_at"])
        finally:
            server.shutdown()
            server.server_close()

    def test_two_unverified_repair_dates_rotate_across_persisted_runs_with_max_dates_1(self):
        # Seed a coverage run with 2 repair candidate dates (2026-09-10 and 2026-09-11)
        # where each date's read span crossed a rebuild band (:26:30-:31:30), and frontier is 2026-09-12
        # without boundary_reached so recent_dates is empty and only the 2 repair dates are eligible.
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = cpd.query_signature("", "ASC")
            run = db.start_run(conn, CPD_SOURCE_ID, sig, page_budget=10)
            conn.execute(
                "UPDATE import_runs SET started_at = '2026-09-20T00:00:00Z' WHERE id = ?",
                (run.id,),
            )
            run.started_at = "2026-09-20T00:00:00Z"

            # Insert events for 2026-09-10, 2026-09-11, 2026-09-12 with first_seen_at spanning rebuild bands
            for dt_iso, seen_ts, key in (
                ("2026-09-10", "2026-09-20T00:20:00Z", "rep-1"),
                ("2026-09-11", "2026-09-20T00:50:00Z", "rep-2"),
                ("2026-09-12", "2026-09-20T01:20:00Z", "rep-3"),
            ):
                rec = db.EventRecord(
                    source_id=CPD_SOURCE_ID,
                    source_row_key=key,
                    record_type="TOW",
                    occurred_at=dt_iso,
                    occurred_date=dt_iso,
                    block="001XX N STATE ST",
                    block_key="001XX N STATE ST",
                    location_method="unmapped",
                )
                cursor = {
                    "committed_page": 10,
                    "frontier_date": "2026-09-12",
                    "last_page_rows": 20,
                    "last_page_dated_rows": 20,
                }
                db.commit_page(conn, run, [rec], salt, False, cursor, public_id)
                conn.execute(
                    "UPDATE events SET first_seen_at = ?, last_seen_at = ? WHERE source_row_key = ?",
                    (seen_ts, seen_ts, key),
                )
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T01:25:00Z' WHERE id = ?",
                (run.id,),
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T01:25:00Z' WHERE id = ?",
                (run.id,),
            )
        finally:
            conn.close()
        self._to_rollback_mode()

        clock = FakeClock(10000.0)
        selected_per_run = []

        def fake_unverified_recheck(conn, client_factory, dates=None, **kwargs):
            sig = refresh.cpd_recheck.recheck_signature()
            r = db.start_run(conn, CPD_SOURCE_ID, sig)
            on_start = kwargs.get("on_run_start")
            if on_start:
                on_start(r)
            selected_per_run.append(list(dates or []))
            dates_dict = {
                dt: {
                    "status": refresh.cpd_recheck.STATUS_UNVERIFIED,
                    "attempts": 2,
                    "pages": 1,
                    "new": 0,
                }
                for dt in (dates or [])
            }
            cursor = {"dates": dates_dict, "totals": {"dates": len(dates_dict), "unverified": len(dates_dict)}}
            conn.execute(
                "UPDATE import_runs SET cursor = ?, pages_committed = 1 WHERE id = ?",
                (json.dumps(cursor), r.id),
            )
            db.finish_run(conn, r, "partial", "dates_unverified")
            return {
                "run_id": r.id,
                "source": CPD_SOURCE_ID,
                "mode": "recheck",
                "status": "partial",
                "reason": "dates_unverified",
                "dates_requested": len(dates or []),
                "dates": dates_dict,
                "pages_committed": 1,
                "rows_seen": 1,
                "rows_written": 0,
            }

        for _ in range(3):
            clock.sleep(90000.0)
            with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
                "ingestion.refresh.cpd_recheck.recheck", side_effect=fake_unverified_recheck
            ):
                refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="cpd",
                    max_dates=1,
                    force=True,
                    now_fn=clock.now,
                    wall_now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    backup_runner=lambda d, o: None,
                )
            self._to_rollback_mode()

        # Run 1 selects 2026-09-10; Run 2 rotates to 2026-09-11; Run 3 rotates back to 2026-09-10
        self.assertEqual(selected_per_run, [["2026-09-10"], ["2026-09-11"], ["2026-09-10"]])
        saved = refresh.load_raw_state(self.db_path)
        self.assertEqual(saved["cpd"]["date_queue_history"]["2026-09-10"]["attempts"], 2)
        self.assertEqual(saved["cpd"]["date_queue_history"]["2026-09-11"]["attempts"], 1)

    def test_zero_held_recent_date_receives_40_row_floor_and_avoids_rebuild_bands(self):
        # Seed coverage run with an old repair candidate (2026-05-01, which has 0 rows in the 90 days before it)
        # and 40 rows on 2026-10-08 (within 90 days before recent date 2026-10-10), while 2026-10-10 and 2026-10-11 have 0 rows.
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = cpd.query_signature("", "ASC")
            run = db.start_run(conn, CPD_SOURCE_ID, sig, page_budget=10)
            conn.execute(
                "UPDATE import_runs SET started_at = '2026-09-20T00:00:00Z' WHERE id = ?",
                (run.id,),
            )
            run.started_at = "2026-09-20T00:00:00Z"

            # Old repair date 2026-05-01 spanning a band
            rec_old = db.EventRecord(
                source_id=CPD_SOURCE_ID,
                source_row_key="old-repair-1",
                record_type="TOW",
                occurred_at="2026-05-01",
                occurred_date="2026-05-01",
                block="001XX N STATE ST",
                block_key="001XX N STATE ST",
                location_method="unmapped",
            )
            db.commit_page(conn, run, [rec_old], salt, False, {"committed_page": 1}, public_id)
            conn.execute(
                "UPDATE events SET first_seen_at = '2026-09-20T00:20:00Z' WHERE source_row_key = 'old-repair-1'"
            )

            # 40 rows on 2026-10-08 (inside 15-minute clear window so 2026-10-08 is not a band repair candidate)
            recs_40 = [
                db.EventRecord(
                    source_id=CPD_SOURCE_ID,
                    source_row_key=f"oct08-{i}",
                    record_type="TOW",
                    occurred_at="2026-10-08",
                    occurred_date="2026-10-08",
                    block="001XX N STATE ST",
                    block_key="001XX N STATE ST",
                    location_method="unmapped",
                )
                for i in range(40)
            ]
            cursor = {
                "committed_page": 3,
                "frontier_date": "2026-10-11",
                "last_page_rows": 20,
                "last_page_dated_rows": 0,
            }
            db.commit_page(conn, run, recs_40, salt, False, cursor, public_id)
            conn.execute(
                "UPDATE events SET first_seen_at = '2026-09-20T00:50:00Z' WHERE occurred_date = '2026-10-08'"
            )
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T00:55:00Z' WHERE id = ?",
                (run.id,),
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T00:55:00Z' WHERE id = ?",
                (run.id,),
            )
        finally:
            conn.close()
        self._to_rollback_mode()

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh._empty_state()
            q = refresh.plan_cpd_queue(conn_ro, state, max_dates=4, today=date(2026, 10, 11))
            # Mixed batch includes both 2026-10-11 (recent) and 2026-05-01 (old repair)
            self.assertIn("2026-10-11", q["selected_dates"])
            self.assertIn("2026-05-01", q["selected_dates"])
            # Floor must be 40 (from min(selected_recent_dates)), NOT 0 (from 2026-05-01)
            self.assertEqual(q["floor_rows"], 40)
            self.assertEqual(q["estimated_cost"]["floor_rows"], 40)
        finally:
            conn_ro.close()

        # Verify _Reader uses the 40-row floor for the zero-held recent date 2026-10-11
        # At seed 15s * 1.25 = 18.75s per request:
        # Without floor (0 rows): (0//20 + 4 + 2) * 18.75 = 112.5s
        # With 40-row floor: (40//20 + 4 + 2) * 18.75 = 8 * 18.75 = 150.0s
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            r_run = db.start_run(conn, CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature())
            reader = refresh.cpd_recheck._Reader(
                conn,
                r_run,
                salt,
                date(2026, 10, 11),
                lambda: None,
                window={
                    "lookback": 7,
                    "through": "2026-10-11",
                    "floor_rows": 40,
                    "retired": 0,
                    "dates": ["2026-10-11"],
                },
            )
            # Recent date 2026-10-11 gets floored to 40 rows -> 150.0s budget
            should_floor_recent = (reader.floor_rows > 0) and (
                reader.floor_dates is None or "2026-10-11" in reader.floor_dates
            )
            self.assertTrue(should_floor_recent)
            est_recent = reader.read_budget(max(0, reader.floor_rows), located=3)
            self.assertEqual(est_recent, 150.0)

            # Repair date 2026-05-01 is NOT in floor_dates -> uses actual held count (1 row -> 112.5s)
            should_floor_repair = (reader.floor_rows > 0) and (
                reader.floor_dates is None or "2026-05-01" in reader.floor_dates
            )
            self.assertFalse(should_floor_repair)
            est_repair = reader.read_budget(1, located=1)
            self.assertEqual(est_repair, 112.5)
        finally:
            conn.close()

    def test_repeated_72h_checks_perform_no_backup_or_network_when_no_work(self):
        # Empty DB has no coverage run -> CPD plan is unavailable (no eligible work)
        clock = FakeClock(100000.0)
        backups = []
        network_calls = []

        def fail_backup(src, dst):
            backups.append(dst)
            raise AssertionError("backup must not run when no source has eligible work")

        def fail_opener(url, timeout, call_num):
            network_calls.append(url)
            raise AssertionError("network must not be contacted when no source has eligible work")

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)):
            # 1st invocation: due, checks under lock, finds no CPD work, records last_check_at
            r1 = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=3,
                sources="cpd",
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(fail_opener),
                backup_runner=fail_backup,
            )
            self.assertEqual(r1["status"], "skipped")
            self.assertFalse(r1["writes_performed"])

            # 2nd invocation 24h later (within 72h cadence): not due
            clock.sleep(86400.0)
            r2 = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=3,
                sources="cpd",
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(fail_opener),
                backup_runner=fail_backup,
            )
            self.assertEqual(r2["status"], "skipped")
            self.assertEqual(r2["reason"], "not_due")

            # 3rd invocation 72h after 1st: due again, re-checks under lock, still no backup/network
            clock.sleep(2 * 86400.0 + 10.0)
            r3 = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=3,
                sources="cpd",
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(fail_opener),
                backup_runner=fail_backup,
            )
            self.assertEqual(r3["status"], "skipped")
            self.assertFalse(r3["writes_performed"])

        self.assertEqual(len(backups), 0)
        self.assertEqual(len(network_calls), 0)
        saved = refresh.load_raw_state(self.db_path)
        self.assertIsNone(saved["cpd"]["last_success_at"])
        self.assertIsNotNone(saved["cpd"]["last_check_at"])

    def test_source_only_budget_exhaustion_is_non_cancellation_and_cli_exits_1(self):
        clock = FakeClock(1000.0)
        page_counter = [0]

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            page_counter[0] += 1
            base_id = page_counter[0] * 100
            rows = [
                {
                    "id": str(base_id + i),
                    "case_number": f"JJ{base_id + i}",
                    "date": "2026-10-01T10:00:00.000",
                    "block": "001XX N STATE ST",
                    "description": "AUTOMOBILE",
                    "latitude": "41.8819",
                    "longitude": "-87.6278",
                    "updated_on": "2026-10-02T10:00:00.000",
                }
                for i in range(5)
            ]
            return FakeHandle(_make_crime_rows_json(rows))

        # Source crimes budget is 12 attempts (and max_pages=5), while combined is 252.
        # Exhausting crimes budget (or page budget) without operator stop must report budget_reached (exit 1), NOT interrupted (exit 130).
        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.crimes.DEFAULT_PAGE_SIZE", 5
        ), mock.patch("ingestion.refresh.DEFAULT_PAGE_SIZE", 5), mock.patch(
            "ingestion.refresh.DEFAULT_CRIME_MAX_ATTEMPTS", 2
        ):
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="crimes",
                max_requests=252,
                max_seconds=3600.0,
                now_fn=clock.now,
                wall_now_fn=clock.now,
                sleep_fn=clock.sleep,
                opener=FakeOpener(responder),
                backup_runner=lambda d, o: None,
            )

        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["reason"], "budget_reached")
        self.assertEqual(report["crimes"]["status"], "partial")
        self.assertEqual(report["crimes"]["reason"], "budget_reached")

        with mock.patch("ingestion.cli.data_refresh.run_refresh", return_value=report), mock.patch(
            "ingestion.cli._should_stop", return_value=False
        ), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["refresh", "--db", self.db_path, "--sources", "crimes"])
        self.assertEqual(code, 1)

        # Genuine operator cancellation returns 130
        cancelled_report = dict(report, status="partial", reason="interrupted")
        with mock.patch("ingestion.cli.data_refresh.run_refresh", return_value=cancelled_report), mock.patch(
            "ingestion.cli._should_stop", return_value=True
        ), contextlib.redirect_stdout(io.StringIO()):
            code_cancel = cli.main(["refresh", "--db", self.db_path, "--sources", "crimes"])
        self.assertEqual(code_cancel, 130)

    def test_persisted_oct_11_to_18_scheduling_max_dates_1_and_default_fresh_date_inclusion(self):
        # Seed coverage run with frontier 2026-10-01 at boundary AND 2 September repair dates (2026-09-10, 2026-09-15)
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = cpd.query_signature("", "ASC")
            run = db.start_run(conn, CPD_SOURCE_ID, sig, page_budget=10)
            conn.execute(
                "UPDATE import_runs SET started_at = '2026-09-20T00:00:00Z' WHERE id = ?",
                (run.id,),
            )
            run.started_at = "2026-09-20T00:00:00Z"

            for dt_iso, seen_ts, key in (
                ("2026-09-10", "2026-09-20T00:20:00Z", "sep-rep-1"),
                ("2026-09-15", "2026-09-20T00:50:00Z", "sep-rep-2"),
                ("2026-10-01", "2026-09-20T01:20:00Z", "oct-front"),
            ):
                rec = db.EventRecord(
                    source_id=CPD_SOURCE_ID,
                    source_row_key=key,
                    record_type="TOW",
                    occurred_at=dt_iso,
                    occurred_date=dt_iso,
                    block="001XX N STATE ST",
                    block_key="001XX N STATE ST",
                    location_method="unmapped",
                )
                cursor = {
                    "committed_page": 50,
                    "frontier_date": "2026-10-01",
                    "last_page_rows": 20,
                    "last_page_dated_rows": 0,
                }
                db.commit_page(conn, run, [rec], salt, False, cursor, public_id)
                conn.execute(
                    "UPDATE events SET first_seen_at = ?, last_seen_at = ? WHERE source_row_key = ?",
                    (seen_ts, seen_ts, key),
                )
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T01:25:00Z' WHERE id = ?",
                (run.id,),
            )
            db.finish_run(conn, run, "partial", "budget_reached")
            conn.execute(
                "UPDATE import_runs SET heartbeat_at = '2026-09-20T01:25:00Z' WHERE id = ?",
                (run.id,),
            )
        finally:
            conn.close()
        self._to_rollback_mode()

        clock = FakeClock(50000.0)
        selected_by_day = []

        def fake_unverified_recheck(conn, client_factory, dates=None, **kwargs):
            sig = refresh.cpd_recheck.recheck_signature()
            r = db.start_run(conn, CPD_SOURCE_ID, sig)
            on_start = kwargs.get("on_run_start")
            if on_start:
                on_start(r)
            selected_by_day.append(list(dates or []))
            dates_dict = {
                dt: {
                    "status": refresh.cpd_recheck.STATUS_UNVERIFIED,
                    "attempts": 2,
                    "pages": 1,
                    "new": 0,
                }
                for dt in (dates or [])
            }
            cursor = {"dates": dates_dict, "totals": {"dates": len(dates_dict), "unverified": len(dates_dict)}}
            conn.execute(
                "UPDATE import_runs SET cursor = ?, pages_committed = 1 WHERE id = ?",
                (json.dumps(cursor), r.id),
            )
            db.finish_run(conn, r, "partial", "dates_unverified")
            return {
                "run_id": r.id,
                "source": CPD_SOURCE_ID,
                "mode": "recheck",
                "status": "partial",
                "reason": "dates_unverified",
                "dates_requested": len(dates or []),
                "dates": dates_dict,
                "pages_committed": 1,
                "rows_seen": 1,
                "rows_written": 0,
            }

        # Run max_dates=1 across Oct 11..18 (8 daily runs)
        for day_num in range(11, 19):
            sim_today = date(2026, 10, day_num)
            clock.sleep(90000.0)
            with mock.patch("ingestion.refresh.chicago_today", return_value=sim_today), mock.patch(
                "ingestion.refresh.cpd_recheck.recheck", side_effect=fake_unverified_recheck
            ):
                refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="cpd",
                    max_dates=1,
                    force=True,
                    now_fn=clock.now,
                    wall_now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    backup_runner=lambda d, o: None,
                )
            self._to_rollback_mode()

        flat_selected = [d for batch in selected_by_day for d in batch]
        self.assertEqual(len(flat_selected), 8)
        # Old recent date 2026-10-01 and both Sept repairs (2026-09-10, 2026-09-15) must be served, never starved by fresh daily dates
        self.assertIn("2026-10-01", flat_selected)
        self.assertIn("2026-09-10", flat_selected)
        self.assertIn("2026-09-15", flat_selected)
        # No duplicate selection before the entire initial queue has had a turn
        self.assertEqual(len(set(flat_selected)), 8)

        # On Oct 19, default batch max_dates=5 must include both the fresh date 2026-10-19 and 4 backlog dates
        sim_oct19 = date(2026, 10, 19)
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            plan19 = refresh.plan_cpd_queue(conn_ro, state, max_dates=5, today=sim_oct19)
            self.assertEqual(len(plan19["selected_dates"]), 5)
            self.assertIn("2026-10-19", plan19["selected_dates"])
            # First 4 slots are older backlog dates
            self.assertEqual(plan19["selected_dates"][-1], "2026-10-19")
            for backlog_dt in plan19["selected_dates"][:4]:
                self.assertNotIn(backlog_dt, flat_selected)
        finally:
            conn_ro.close()

    def test_date1_completed_verdict_persisted_when_date2_faults(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-10")
        clock = FakeClock(80000.0)

        def fake_recheck_date1_ok_date2_fault(conn, client_factory, dates=None, **kwargs):
            sig = refresh.cpd_recheck.recheck_signature()
            r = db.start_run(conn, CPD_SOURCE_ID, sig)
            on_start = kwargs.get("on_run_start")
            if on_start:
                on_start(r)
            salt = db.ensure_salt(conn)
            target_dates = list(dates or [])
            self.assertGreaterEqual(len(target_dates), 2)
            d1, d2 = target_dates[0], target_dates[1]

            # Date 1 completes with unverified verdict and commits 1 row
            rec_d1 = db.EventRecord(
                source_id=CPD_SOURCE_ID,
                source_row_key="d1-row-1",
                record_type="TOW",
                occurred_at=d1,
                occurred_date=d1,
                block="001XX N STATE ST",
                block_key="001XX N STATE ST",
                location_method="unmapped",
            )
            dates_dict = {
                d1: {
                    "status": refresh.cpd_recheck.STATUS_UNVERIFIED,
                    "attempts": 2,
                    "pages": 1,
                    "new": 1,
                },
                d2: {
                    "attempts": 1,
                    "interrupted": True,
                },
            }
            cursor = {"dates": dates_dict, "totals": {"dates": 2, "unverified": 1, "pages": 1, "new": 1}}
            db.commit_page(conn, r, [rec_d1], salt, False, cursor, public_id)
            db.finish_run(conn, r, "failed", "source_fault")
            raise cpd.TransientSourceFault("source returned transient error page on second date")

        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            init_state = refresh.reconcile_state_with_db(conn_ro, refresh.load_raw_state(self.db_path))
            init_plan = refresh.plan_cpd_queue(conn_ro, init_state, max_dates=2, today=date(2026, 10, 11))
            d1_expected, d2_expected = init_plan["selected_dates"][0], init_plan["selected_dates"][1]
        finally:
            conn_ro.close()

        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.refresh.cpd_recheck.recheck", side_effect=fake_recheck_date1_ok_date2_fault
        ):
            with self.assertRaises(cpd.TransientSourceFault):
                refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="cpd",
                    max_dates=2,
                    force=True,
                    now_fn=clock.now,
                    wall_now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    backup_runner=lambda d, o: None,
                )
        self._to_rollback_mode()

        # Verify Date 1 completed verdict is persisted in state, while unfinished Date 2 is excluded
        saved = refresh.load_raw_state(self.db_path)
        self.assertIsNone(saved["last_success_at"])
        self.assertIsNone(saved["cpd"]["last_success_at"])
        self.assertFalse(saved["maintenance_pending"])  # Mandatory maintenance ran and cleared pending flag

        hist = saved["cpd"]["date_queue_history"]
        self.assertIn(d1_expected, hist)
        self.assertEqual(hist[d1_expected]["attempts"], 1)
        self.assertEqual(hist[d1_expected]["last_status"], refresh.cpd_recheck.STATUS_UNVERIFIED)
        self.assertNotIn(d2_expected, hist)

        # Reloading and reconciling state is idempotent and preserves Date 1 history while selecting Date 2 next
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            reconciled1 = refresh.reconcile_state_with_db(conn_ro, saved)
            reconciled2 = refresh.reconcile_state_with_db(conn_ro, reconciled1)
            self.assertEqual(reconciled2["cpd"]["date_queue_history"][d1_expected]["attempts"], 1)
            self.assertNotIn(d2_expected, reconciled2["cpd"]["date_queue_history"])

            next_plan = refresh.plan_cpd_queue(conn_ro, reconciled2, max_dates=1, today=date(2026, 10, 11))
            self.assertEqual(next_plan["selected_dates"], [d2_expected])

            unv = refresh.cpd_recheck.unverified_attempts(conn_ro)
            self.assertEqual(unv.get(d1_expected, 0), 1)
            self.assertEqual(unv.get(d2_expected, 0), 0)
        finally:
            conn_ro.close()


import contextlib

if __name__ == "__main__":
    unittest.main()
