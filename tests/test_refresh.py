"""Synthetic unit tests for budget, recurring refresh, cadence, fair CPD queue, and locks."""

from __future__ import annotations

from datetime import date
import http.server
import io
import json
import os
import random
import shutil
import sqlite3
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


class OneRow:
    """What a cursor hands back for a single row, whatever the values in it are."""

    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class ReadbackReturns:
    """A real connection whose counter readback returns ``row`` instead of the ledger's.

    Standing in for the row keeps the ledger itself intact, so a value no SQLite column can hold
    (None, a bool, a bare object) is as easy to hand the readback as one it can (text, a blob,
    infinity). ``row`` may be an exception to raise, or a callable that is given the real row and
    returns the stand-in. ``statement`` is the start of the SQL to intercept, by default the
    abnormal-exit readback; every other statement goes to the real connection.
    """

    ABNORMAL_EXIT = "SELECT pages_committed, rows_written FROM import_runs"

    def __init__(self, conn, row, statement=ABNORMAL_EXIT):
        self._conn = conn
        self._row = row
        self._statement = statement

    def execute(self, sql, *args):
        if not sql.startswith(self._statement):
            return self._conn.execute(sql, *args)
        if isinstance(self._row, BaseException):
            raise self._row
        if callable(self._row):
            return OneRow(self._row(self._conn.execute(sql, *args).fetchone()))
        return OneRow(self._row)

    def __getattr__(self, name):
        return getattr(self._conn, name)


# Counter values that cannot show what a run committed: not a whole, non-negative number.
UNREADABLE_COUNTERS = (
    ("text", "unreadable"),
    ("blob", b"x"),
    ("fraction", 0.5),
    ("negative", -1),
    ("negative fraction", -0.5),
    ("infinity", float("inf")),
    ("negative infinity", float("-inf")),
)
# Values a Python reader can be handed but no SQLite column keeps (NULL breaks NOT NULL, NaN is
# stored as NULL, a bool comes back as 0 or 1): unreadable all the same.
UNSTORABLE_COUNTERS = (
    ("null", None),
    ("true", True),
    ("false", False),
    ("not a number", float("nan")),
    ("object", object()),
)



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


class UtcTimestampTests(unittest.TestCase):
    """The one parser behind the cadence anchors and the ledger recovery reads an instant or nothing."""

    def test_format_instant_round_trips_every_instant_the_parser_accepts(self):
        # The recovered cooldown anchor is written back as text, at either end of the calendar too.
        for text in ("0001-01-01T00:00:00Z", "1969-12-31T23:59:59Z", "1970-01-01T00:00:00Z",
                     "2026-10-05T01:00:00Z", "9999-12-31T23:59:59Z"):
            with self.subTest(instant=text):
                self.assertEqual(refresh._format_instant(refresh._parse_utc_timestamp(text)), text)

    def test_canonical_instants_parse_to_their_epoch(self):
        for text, epoch in (
            ("1970-01-01T00:00:00Z", 0),
            ("2026-10-05T01:00:00Z", 1791162000),
            ("2026-10-05T01:00:59Z", 1791162059),
            ("2028-02-29T23:59:59Z", 1835481599),  # a real leap day
            ("2026-12-31T23:59:59Z", 1798761599),
        ):
            with self.subTest(text=text):
                self.assertEqual(refresh._parse_utc_timestamp(text), epoch)

    def test_an_invalid_instant_is_unreadable_and_never_normalized_into_another(self):
        # time.strptime accepts seconds 60 and 61 and calendar.timegm rolls them into the next
        # minute, so these used to read as real instants that never happened.
        invalid = (
            "2026-10-05T01:00:61Z",
            "2026-10-05T01:00:60Z",
            "2026-10-05T24:00:00Z",
            "2026-10-05T01:60:00Z",
            "2026-02-30T00:00:00Z",
            "2027-02-29T00:00:00Z",  # not a leap year
            "2026-13-01T00:00:00Z",
            "2026-00-10T00:00:00Z",
            "0000-01-01T00:00:00Z",
            # Shapes strptime tolerates that no writer of this repository produces.
            "2026-1-5T1:0:0Z",
            "2026-10-05T01:00:00z",
            "２０２６-10-05T01:00:00Z",  # full-width digits
            " 2026-10-05T01:00:00Z",
            "2026-10-05T01:00:00Z ",
            "2026-10-05T01:00:00Z\n",
            "2026-10-05 01:00:00Z",
            "2026-10-05T01:00:00",
            "2026-10-05T01:00:00+00:00",
            "2026-10-05T01:00:00.000Z",
            "unreadable",
            "",
            None,
            12345,
            b"2026-10-05T01:00:00Z",
        )
        for text in invalid:
            with self.subTest(text=text):
                self.assertIsNone(refresh._parse_utc_timestamp(text))

    def test_cadence_reads_an_invalid_stamp_like_any_unreadable_one(self):
        # The state file's own stamps go through the same parser; an invalid-seconds value is no
        # longer rolled into a later anchor that would postpone the next refresh.
        def cadence(attempt):
            source = {
                "last_success_at": "2026-10-04T01:00:00Z",
                "last_attempt_at": attempt,
                "last_check_at": None,
            }
            return refresh.check_source_cadence(source, 1, now_epoch=refresh._parse_utc_timestamp("2026-10-05T01:30:00Z"))

        invalid = cadence("2026-10-05T01:00:61Z")
        self.assertEqual(invalid, cadence("garbage"))
        self.assertEqual(invalid, cadence(None))
        self.assertTrue(invalid["due"])  # only the readable success anchors, 24.5 hours earlier
        # A canonical attempt stamp anchors exactly as it always did.
        valid = cadence("2026-10-05T01:00:00Z")
        self.assertFalse(valid["due"])
        self.assertEqual(valid["seconds_since_last_attempt"], 30 * 60)
        self.assertEqual(valid["seconds_until_due"], 86400 - 30 * 60)


class DockerCallBoundsTests(unittest.TestCase):
    """tests/ops' nginx runtime test must never wait unbounded on a docker daemon that is wedged.

    A wedged daemon accepts the connection and never answers; with no timeout one such call held a
    full suite for hours. The test is run here against stand-ins for ``which`` and ``subprocess``,
    so no docker, image or network is involved.
    """

    NAME = "test_nginx_1_28_runtime_headers_and_cache_preservation"

    def _run_ops_test(self, run=None, check_output=None, call=None, required=False):
        import subprocess
        from tests.ops import test_deploy_and_smoke as ops

        def hang(label, answer):
            def fake(args, **kwargs):
                if kwargs.get("timeout") is None:
                    raise AssertionError("docker {} has no timeout: a wedged daemon hangs it".format(label))
                return answer(args, kwargs)

            return fake

        def wedged(args, kwargs):
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        stand_ins = {
            "run": hang("run", run or wedged),
            "check_output": hang("check_output", check_output or wedged),
            "call": hang("call", call or wedged),
        }
        result = unittest.TestResult()
        # CI sets CVA_REQUIRE_NGINX_RUNTIME for the real test; these stand-ins choose it explicitly.
        env = {k: v for k, v in os.environ.items() if k != "CVA_REQUIRE_NGINX_RUNTIME"}
        if required:
            env["CVA_REQUIRE_NGINX_RUNTIME"] = "1"
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
            ops.shutil, "which", return_value="/synthetic/docker"
        ), mock.patch.object(
            ops.subprocess, "run", stand_ins["run"]
        ), mock.patch.object(ops.subprocess, "check_output", stand_ins["check_output"]), mock.patch.object(
            ops.subprocess, "call", stand_ins["call"]
        ):
            ops.HostDirectoryRecipeTests(self.NAME).run(result)
        return result

    def test_a_daemon_that_does_not_answer_the_image_inspect_skips_the_test(self):
        result = self._run_ops_test()  # every docker call times out
        self.assertEqual((result.errors, result.failures), ([], []))
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("docker daemon did not respond", result.skipped[0][1])

    def test_a_daemon_that_does_not_answer_fails_the_test_when_the_runtime_is_required(self):
        result = self._run_ops_test(required=True)  # CI: a skip would leave the ingress unverified
        self.assertEqual((result.errors, result.skipped), ([], []))
        self.assertEqual(len(result.failures), 1)
        self.assertIn("required but docker daemon did not respond", result.failures[0][1])

    def test_a_missing_image_fails_the_test_when_the_runtime_is_required(self):
        import subprocess

        def missing(args, kwargs):
            return subprocess.CompletedProcess(args, 1, "", "No such image")

        skipped = self._run_ops_test(run=missing)
        self.assertEqual(len(skipped.skipped), 1)
        self.assertIn("not available locally", skipped.skipped[0][1])
        failed = self._run_ops_test(run=missing, required=True)
        self.assertEqual((failed.errors, failed.skipped), ([], []))
        self.assertEqual(len(failed.failures), 1)
        self.assertIn("required but nginx:1.28.0 image not available", failed.failures[0][1])

    def test_container_create_start_and_cleanup_are_bounded(self):
        import subprocess

        seen = []

        def inspect_answers(args, kwargs):
            return subprocess.CompletedProcess(args, 0, "", "")

        def create_hangs(args, kwargs):
            seen.append((args[1], kwargs["timeout"]))
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        result = self._run_ops_test(run=inspect_answers, check_output=create_hangs)
        # The daemon answered the inspect, so a create that then hangs is a failure, not a skip.
        self.assertEqual((result.skipped, result.failures), ([], []))
        self.assertEqual(len(result.errors), 1)
        self.assertIn("TimeoutExpired", result.errors[0][1])
        self.assertEqual(seen, [("create", 30)])

        seen.clear()

        def create_then_start_hangs(args, kwargs):
            seen.append((args[1], kwargs["timeout"]))
            if args[1] == "create":
                return b"synthetic-container\n"
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        def cleanup_hangs(args, kwargs):
            seen.append((args[1], kwargs["timeout"]))
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        result = self._run_ops_test(
            run=inspect_answers, check_output=create_then_start_hangs, call=cleanup_hangs
        )
        self.assertEqual((result.skipped, result.failures), ([], []))
        self.assertEqual(seen, [("create", 30), ("start", 30), ("rm", 30)])
        # A cleanup that cannot finish neither hangs nor replaces the failure being unwound.
        self.assertEqual(len(result.errors), 1)
        self.assertIn("TimeoutExpired", result.errors[0][1])
        self.assertIn("start", result.errors[0][1])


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

    # --- Crimes branch: exits that nothing in it catches, after real pages were committed ---

    def _seed_centroid_mapped_crime(self):
        """A crime row mapped only by the geocode pass, plus the row with source coordinates.

        The crime import is authoritative for position, so re-importing the unmapped row with no
        coordinates resets its derived block centroid: exactly the damage the mandatory geocode
        pass after a committed write exists to repair.
        """
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            for key, coords in (("49999", (41.88, -87.63)), ("50020", (None, None))):
                record = db.EventRecord(
                    source_id=CRIME_SOURCE_ID,
                    source_row_key=key,
                    record_type="STLVEH",
                    occurred_at="2026-10-01T10:00:00",
                    occurred_date="2026-10-01",
                    block="001XX N EXAMPLE ST",
                    block_key="001XX N EXAMPLE ST",
                    latitude=coords[0],
                    longitude=coords[1],
                    location_method="source" if coords[0] is not None else "unmapped",
                )
                db.upsert_event(conn, record, public_id(salt, record.source_id, record.source_row_key), True)
            refresh.geocode(conn)
        finally:
            conn.close()
        self._to_rollback_mode()
        self.assertEqual(self._crime_location_method("50020"), "block-centroid")

    def _crime_location_method(self, key):
        conn = db.connect(self.db_path)
        try:
            return conn.execute(
                "SELECT location_method FROM events WHERE source_id = ? AND source_row_key = ?",
                (CRIME_SOURCE_ID, key),
            ).fetchone()[0]
        finally:
            conn.close()
            self._to_rollback_mode()

    def _crime_run_that_dies(self, exc, after=1, geocode_fails=False, wrap_connect=None):
        """Crimes-only refresh whose page commit number ``after + 1`` raises ``exc``.

        The raise comes before the real commit, so exactly ``after`` pages are durable and no
        transaction is left open. Returns (geocode calls, quality calls).
        """
        self._seed_centroid_mapped_crime()
        clock = FakeClock(1000.0)
        real_commit = crimes.commit_page
        real_geocode = refresh.geocode
        commits = {"n": 0}
        geocodes = {"n": 0}

        def dying_commit(*args, **kwargs):
            commits["n"] += 1
            if commits["n"] > after:
                raise exc
            return real_commit(*args, **kwargs)

        def spy_geocode(conn):
            geocodes["n"] += 1
            if geocode_fails:
                raise sqlite3.OperationalError("geocode failed")
            return real_geocode(conn)

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            rows = [
                {
                    "id": str(50000 + call_num * 10 + i),
                    "case_number": "SYNTHETICCASE{}".format(i),
                    "date": "2026-10-01T10:00:00.000",
                    "block": "001XX N EXAMPLE ST",
                    "description": "AUTOMOBILE",
                    "latitude": None,
                    "longitude": None,
                    "updated_on": "2026-10-02T10:00:00.000",
                }
                for i in range(2)
            ]
            return FakeHandle(_make_crime_rows_json(rows))

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)))
            stack.enter_context(mock.patch("ingestion.refresh.DEFAULT_PAGE_SIZE", 2))
            stack.enter_context(mock.patch("ingestion.crimes.commit_page", dying_commit))
            stack.enter_context(mock.patch("ingestion.refresh.geocode", spy_geocode))
            quality = stack.enter_context(
                mock.patch("ingestion.refresh.local_quality.run_quality", wraps=refresh.local_quality.run_quality)
            )
            if wrap_connect is not None:
                stack.enter_context(mock.patch("ingestion.refresh.connect", wrap_connect))
            with self.assertRaises(type(exc)) as caught:
                refresh.run_refresh(
                    db_path=self.db_path,
                    interval_days=1,
                    sources="crimes",
                    now_fn=clock.now,
                    sleep_fn=clock.sleep,
                    opener=FakeOpener(responder),
                    backup_runner=lambda d, o: None,
                )
        self.assertIs(caught.exception, exc)  # propagated unchanged, never wrapped or swallowed
        self._to_rollback_mode()
        return geocodes["n"], quality.call_count

    def _crime_run_row(self):
        conn = db.connect(self.db_path)
        try:
            return conn.execute(
                "SELECT status, reason, pages_committed FROM import_runs WHERE source_id = ?",
                (CRIME_SOURCE_ID,),
            ).fetchone()
        finally:
            conn.close()
            self._to_rollback_mode()

    def test_crimes_second_interrupt_after_a_committed_page_still_runs_maintenance(self):
        geocodes, qualities = self._crime_run_that_dies(KeyboardInterrupt())
        self.assertEqual((geocodes, qualities), (1, 1))
        run = self._crime_run_row()
        self.assertEqual((run["status"], run["reason"], run["pages_committed"]), ("partial", "interrupted", 1))
        saved = refresh.load_raw_state(self.db_path)
        self.assertFalse(saved["maintenance_pending"])  # maintenance really ran and passed
        self.assertIsNone(saved["crimes"]["last_success_at"])
        self.assertIsNone(saved["last_success_at"])
        # The committed page reset the derived centroid; only the geocode pass restores it.
        self.assertEqual(self._crime_location_method("50020"), "block-centroid")

    def test_crimes_unexpected_database_error_after_a_committed_page_still_runs_maintenance(self):
        geocodes, qualities = self._crime_run_that_dies(sqlite3.OperationalError("database is locked"))
        self.assertEqual((geocodes, qualities), (1, 1))
        self.assertEqual(self._crime_run_row()["pages_committed"], 1)
        saved = refresh.load_raw_state(self.db_path)
        self.assertFalse(saved["maintenance_pending"])
        self.assertIsNone(saved["last_success_at"])
        self.assertEqual(self._crime_location_method("50020"), "block-centroid")

    def test_crimes_maintenance_that_cannot_finish_after_an_abnormal_exit_leaves_pending_set(self):
        for exc in (KeyboardInterrupt(), sqlite3.OperationalError("database is locked")):
            with self.subTest(exc=type(exc).__name__):
                self.tearDown()
                self.setUp()
                geocodes, _ = self._crime_run_that_dies(exc, geocode_fails=True)
                self.assertEqual(geocodes, 1)
                self.assertTrue(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_crimes_failure_before_the_first_commit_claims_and_runs_nothing(self):
        geocodes, qualities = self._crime_run_that_dies(sqlite3.OperationalError("database is locked"), after=0)
        self.assertEqual((geocodes, qualities), (0, 0))
        self.assertEqual(self._crime_run_row()["pages_committed"], 0)
        self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])  # nothing owed

    def test_crimes_unreadable_counters_keep_maintenance_from_being_skipped_on_a_guess(self):
        real_connect = db.connect

        class ReadbackFails:
            """The run-counter readback of the abnormal-exit path cannot be read."""

            def __init__(self, conn):
                self._conn = conn

            def execute(self, sql, *args):
                if sql.startswith("SELECT pages_committed, rows_written FROM import_runs"):
                    raise sqlite3.OperationalError("database is locked")
                return self._conn.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(self._conn, name)

        geocodes, qualities = self._crime_run_that_dies(
            sqlite3.OperationalError("database is locked"),
            after=0,
            wrap_connect=lambda *args, **kwargs: ReadbackFails(real_connect(*args, **kwargs)),
        )
        # Whether a page landed cannot be told, so maintenance runs rather than being skipped.
        self.assertEqual((geocodes, qualities), (1, 1))
        self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    # --- Crimes: a stop that lands during maintenance never turns a finished scope into a success ---

    def test_crimes_stop_during_maintenance_is_interrupted_and_advances_no_success_marker(self):
        stopped = {"now": False}
        real_geocode = refresh.geocode

        def stopping_geocode(conn):
            stopped["now"] = True
            return real_geocode(conn)

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(_make_crime_schema_json())
            row = {
                "id": "50001",
                "case_number": "SYNTHETICCASE0",
                "date": "2026-10-01T10:00:00.000",
                "block": "001XX N EXAMPLE ST",
                "description": "AUTOMOBILE",
                "latitude": None,
                "longitude": None,
                "updated_on": "2026-10-02T10:00:00.000",
            }
            return FakeHandle(_make_crime_rows_json([row]))

        clock = FakeClock(1000.0)
        with mock.patch("ingestion.refresh.chicago_today", return_value=date(2026, 10, 11)), mock.patch(
            "ingestion.refresh.DEFAULT_PAGE_SIZE", 2
        ), mock.patch("ingestion.refresh.geocode", stopping_geocode):
            report = refresh.run_refresh(
                db_path=self.db_path,
                interval_days=1,
                sources="crimes",
                now_fn=clock.now,
                sleep_fn=clock.sleep,
                should_stop=lambda: stopped["now"],
                opener=FakeOpener(responder),
                backup_runner=lambda d, o: None,
            )
        self.assertEqual(report["crimes"]["status"], "complete")  # the scope itself finished
        self.assertEqual(report["quality"]["status"], "pass")
        self.assertEqual((report["status"], report["reason"]), ("partial", "interrupted"))
        saved = refresh.load_raw_state(self.db_path)
        for marker in ("last_success_at", "last_success_scope"):
            self.assertIsNone(saved[marker], marker)
        for marker in ("last_success_at", "last_success_run_id", "last_success_scope"):
            self.assertIsNone(saved["crimes"][marker], marker)
        self.assertIsNotNone(saved["crimes"]["last_attempt_at"])
        self.assertFalse(saved["maintenance_pending"])

    # --- A lost private state file: what the run ledger still proves ---

    def _ledger_run(
        self, source_id, signature, status, reason, started, finished=None, heartbeat=None, pages=0, written=0
    ):
        """A finished run row with explicit timestamps, as an earlier invocation would have left it."""
        conn = db.connect(self.db_path)
        try:
            run = db.start_run(conn, source_id, signature, page_budget=5)
            db.finish_run(conn, run, status, reason)
            conn.execute(
                "UPDATE import_runs SET started_at = ?, heartbeat_at = ?, finished_at = ?, "
                "pages_committed = ?, rows_written = ? WHERE id = ?",
                (started, heartbeat or finished or started, finished or heartbeat or started, pages, written, run.id),
            )
            return run.id
        finally:
            conn.close()
            self._to_rollback_mode()

    # "Now" for a recovery in these tests: after every instant a fixture ledger holds, before the
    # 2099 ones that stand for a clock that has not got there. Fixed, so that what counts as the
    # future never depends on the date the suite happens to run on.
    RECOVERED_AT = "2026-10-20T00:00:00Z"

    def _recovered(self):
        """The state a refresh would plan from now, with no state file beside the database."""
        self.assertFalse(os.path.exists(refresh.state_path(self.db_path)))
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh._load_state(
                conn_ro, self.db_path, now_epoch=refresh._parse_utc_timestamp(self.RECOVERED_AT)
            )
        finally:
            conn_ro.close()

    @staticmethod
    def _signature(source_id, kind):
        if source_id == CRIME_SOURCE_ID:
            return crimes.query_signature("2026-09-01", "2026-10-01", 5000)
        if kind == "incremental":
            return refresh.cpd_incremental.incremental_signature()
        if kind == "recheck":
            return dict(cpd.query_signature("", "ASC"), mode=db.RECHECK_MODE)
        return cpd.query_signature("", "ASC")

    def test_lost_state_latches_exactly_the_source_faults_run_refresh_latches(self):
        cases = (
            (CRIME_SOURCE_ID, "broad", "failed", "schema_changed", "crimes", "schema_changed"),
            (CRIME_SOURCE_ID, "broad", "unavailable", "access_denied", "crimes", "access_denied"),
            (CPD_SOURCE_ID, "recheck", "failed", "schema_changed", "cpd", "schema_changed"),
            (CPD_SOURCE_ID, "incremental", "unavailable", "access_denied", "cpd", "access_denied"),
            (CPD_SOURCE_ID, "incremental", "failed", "baseline_invalid", "cpd", "baseline_invalid"),
            # A baseline only exists for the incremental head refresh, so no crime run is ever
            # recorded that way: the pair is damaged, and a damaged fault record latches.
            (CRIME_SOURCE_ID, "broad", "failed", "baseline_invalid", "crimes", "unreadable_outcome"),
            # Not latches: a transient fault is retried by design.
            (CRIME_SOURCE_ID, "broad", "failed", "request_failed", "crimes", None),
            (CPD_SOURCE_ID, "incremental", "failed", "source_fault", "cpd", None),
            (CPD_SOURCE_ID, "recheck", "partial", "budget_reached", "cpd", None),
            (CPD_SOURCE_ID, "incremental", "complete", "overlap_reached", "cpd", None),
        )
        for source_id, kind, status, reason, key, latched in cases:
            with self.subTest(source=key, kind=kind, outcome="{}/{}".format(status, reason)):
                self.tearDown()
                self.setUp()
                self._ledger_run(
                    source_id, self._signature(source_id, kind), status, reason, "2026-10-10T01:00:00Z", "2026-10-10T01:05:00Z"
                )
                state = self._recovered()
                other = "cpd" if key == "crimes" else "crimes"
                self.assertEqual(state[key]["operator_review_required"], latched is not None)
                if latched is None:
                    self.assertIsNone(state[key]["latched_fault"])
                else:
                    self.assertEqual(state[key]["latched_fault"], {"reason": latched, "at": "2026-10-10T01:05:00Z"})
                self.assertFalse(state[other]["operator_review_required"])  # per source
                cadence = refresh.check_cadence(state, 1, "both", now_epoch=refresh._parse_utc_timestamp("2026-10-10T02:00:00Z"))
                self.assertEqual(cadence[key + "_cadence"]["due"], False)  # latched, or inside the cooldown

    def test_lost_state_latch_is_superseded_by_a_later_run_and_ignores_retired_runs(self):
        crimes_sig = self._signature(CRIME_SOURCE_ID, "broad")
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-01T01:05:00Z")
        self.assertTrue(self._recovered()["crimes"]["operator_review_required"])
        # A later run of any outcome means the source was read again after the fault.
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "partial", "budget_reached", "2026-10-02T01:00:00Z", "2026-10-02T01:05:00Z")
        self.assertFalse(self._recovered()["crimes"]["operator_review_required"])
        # A run an operator reset superseded neither latches nor anchors anything.
        self._ledger_run(
            CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "unavailable", "access_denied",
            "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z",
        )
        self.assertTrue(self._recovered()["cpd"]["operator_review_required"])
        conn = db.connect(self.db_path)
        try:
            db.delete_source_rows(conn, CPD_SOURCE_ID)
        finally:
            conn.close()
            self._to_rollback_mode()
        retired = self._recovered()["cpd"]
        self.assertFalse(retired["operator_review_required"])
        self.assertIsNone(retired["last_attempt_at"])

    def test_lost_state_cooldown_is_the_latest_activity_of_a_refresh_run_and_never_a_success(self):
        # A historical traversal is not a refresh attempt, even when it is the most recent run.
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "partial", "budget_reached",
                         "2026-10-09T01:00:00Z", "2026-10-09T05:00:00Z")
        self.assertIsNone(self._recovered()["cpd"]["last_attempt_at"])
        # An incremental run's own latest activity counts, whether start, heartbeat or finish.
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial", "budget_reached",
                         "2026-10-05T01:00:00Z", "2026-10-05T01:10:00Z", heartbeat="2026-10-05T03:00:00Z")
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "complete", "traversal_complete",
                         "2026-10-04T01:00:00Z", "2026-10-04T01:30:00Z")
        state = self._recovered()
        self.assertEqual(state["cpd"]["last_attempt_at"], "2026-10-05T03:00:00Z")
        self.assertIsNone(state["crimes"]["last_attempt_at"])  # a source with no refresh run stays due
        for scope in (state, state["cpd"], state["crimes"]):
            self.assertIsNone(scope["last_success_at"])
        self.assertIsNone(state["cpd"]["last_success_run_id"])
        self.assertEqual(state["cpd"]["last_success_dates"], [])

    def test_a_present_state_file_is_reconciled_and_never_overridden_by_the_ledger(self):
        # The operator cleared the latch (or the file simply says so): the file is authoritative.
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "schema_changed",
                         "2026-10-01T01:00:00Z", "2026-10-01T01:05:00Z")
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            state = refresh._load_state(conn_ro, self.db_path)
        finally:
            conn_ro.close()
        self.assertFalse(state["crimes"]["operator_review_required"])
        self.assertIsNone(state["crimes"]["last_attempt_at"])

    # --- Which run is the latest attempt: activity, not creation order ---

    def test_lost_state_latch_follows_the_latest_activity_not_the_creation_order(self):
        sig = self._signature(CPD_SOURCE_ID, "incremental")
        # Run A was created first but resumed and faulted last (resuming never moves started_at);
        # run B, created in between, finished cleanly before that.
        self._ledger_run(CPD_SOURCE_ID, sig, "failed", "schema_changed", "2026-10-01T01:00:00Z",
                         finished="2026-10-05T01:05:00Z", heartbeat="2026-10-05T01:04:00Z")
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "complete", "no_results",
                         "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z")
        state = self._recovered()["cpd"]
        self.assertTrue(state["operator_review_required"])
        self.assertEqual(state["latched_fault"], {"reason": "schema_changed", "at": "2026-10-05T01:05:00Z"})
        self.assertEqual(state["last_attempt_at"], "2026-10-05T01:05:00Z")
        # The converse: a fault whose last activity is older than a later run's is superseded by it.
        self.tearDown()
        self.setUp()
        self._ledger_run(CPD_SOURCE_ID, sig, "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-02T01:05:00Z")
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "complete", "no_results",
                         "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z")
        self.assertFalse(self._recovered()["cpd"]["operator_review_required"])

    def test_lost_state_never_erases_a_latch_it_cannot_order(self):
        crimes_sig = self._signature(CRIME_SOURCE_ID, "broad")
        # A tie for latest: the latch is kept whichever run the ledger lists first.
        for fault_first in (True, False):
            with self.subTest(tie=fault_first):
                self.tearDown()
                self.setUp()
                runs = [
                    ("failed", "schema_changed"),
                    ("partial", "budget_reached"),
                ]
                for status, reason in runs if fault_first else reversed(runs):
                    self._ledger_run(CRIME_SOURCE_ID, crimes_sig, status, reason,
                                     "2026-10-02T01:00:00Z", "2026-10-02T01:05:00Z")
                state = self._recovered()["crimes"]
                self.assertTrue(state["operator_review_required"])
                self.assertEqual(state["latched_fault"]["reason"], "schema_changed")
        # A run whose timestamps cannot be read cannot supersede a latch, and one that carries a
        # latch is not discounted because a readable run looks newer.
        self.tearDown()
        self.setUp()
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed",
                         "2026-10-01T01:00:00Z", "2026-10-01T01:05:00Z")
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "partial", "budget_reached", "garbage", "garbage", heartbeat="garbage")
        state = self._recovered()["crimes"]
        self.assertTrue(state["operator_review_required"])
        self.assertEqual(state["last_attempt_at"], "2026-10-01T01:05:00Z")  # the readable stamps still anchor
        self.tearDown()
        self.setUp()
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed", "garbage", "garbage", heartbeat="garbage")
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "partial", "budget_reached",
                         "2026-10-09T01:00:00Z", "2026-10-09T01:05:00Z")
        self.assertTrue(self._recovered()["crimes"]["operator_review_required"])

    def _set_run(self, run_id, **columns):
        """Overwrites ledger columns of a run, as a damaged or hand-edited database would hold them."""
        conn = db.connect(self.db_path)
        try:
            for column, value in columns.items():
                conn.execute("UPDATE import_runs SET {} = ? WHERE id = ?".format(column), (value, run_id))
        finally:
            conn.close()
            self._to_rollback_mode()

    def test_lost_state_keeps_a_latch_whose_run_has_some_timestamps_unreadable(self):
        # The fault's run was created validly and may have been resumed and faulted after the newer
        # run finished, but a later activity field cannot be read: its last activity cannot be
        # ordered against the newer run's, so the latch must survive. The readable stamps keep
        # anchoring the cooldown.
        newer_reason = {CRIME_SOURCE_ID: "refresh_complete", CPD_SOURCE_ID: "no_results"}
        corruptions = (
            ("heartbeat and finish", "unreadable", "unreadable"),
            ("heartbeat only", "unreadable", "2026-10-02T01:00:00Z"),
            ("finish only", "2026-10-02T01:00:00Z", "unreadable"),
            ("empty text", "", ""),
            ("invalid seconds", "2026-10-05T01:00:61Z", "2026-10-05T01:00:61Z"),
            ("bare number", "12345", "12345"),
        )
        sources = (
            (CRIME_SOURCE_ID, "broad", "broad", "crimes"),
            (CPD_SOURCE_ID, "incremental", "recheck", "cpd"),
        )
        for source_id, fault_kind, newer_kind, key in sources:
            for label, heartbeat, finished in corruptions:
                with self.subTest(source=key, corrupted=label):
                    self.tearDown()
                    self.setUp()
                    fault = self._ledger_run(
                        source_id, self._signature(source_id, fault_kind), "failed", "schema_changed",
                        "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z",
                    )
                    self._ledger_run(
                        source_id, self._signature(source_id, newer_kind), "complete", newer_reason[source_id],
                        "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z",
                    )
                    self._set_run(fault, heartbeat_at=heartbeat, finished_at=finished)
                    state = self._recovered()
                    self.assertTrue(state[key]["operator_review_required"])
                    self.assertEqual(state[key]["latched_fault"]["reason"], "schema_changed")
                    self.assertEqual(state[key]["last_attempt_at"], "2026-10-03T01:05:00Z")
                    cadence = refresh.check_cadence(
                        state, 1, key, now_epoch=refresh._parse_utc_timestamp("2026-10-07T01:00:00Z")
                    )[key + "_cadence"]
                    self.assertFalse(cadence["due"])
                    self.assertEqual(cadence["reason"], "operator_review_required")

    def test_lost_state_still_supersedes_a_latch_a_newer_run_provably_follows(self):
        # The conservative rule is for runs that cannot be ordered, not a blanket latch: a fault
        # whose every instant is readable and older than a later run's is superseded, whether or
        # not that later run has unreadable instants, and a NULL finish (a run not yet finished)
        # is no unreadable instant.
        crimes_sig = self._signature(CRIME_SOURCE_ID, "broad")
        for label, heartbeat, finished in (
            ("clean", "2026-10-03T01:05:00Z", "2026-10-03T01:05:00Z"),
            ("unreadable finish", "2026-10-03T01:05:00Z", "unreadable"),
            ("running, no finish", "2026-10-03T01:05:00Z", None),
        ):
            with self.subTest(newer=label):
                self.tearDown()
                self.setUp()
                self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed",
                                 "2026-10-01T01:00:00Z", "2026-10-02T01:05:00Z")
                newer = self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "partial", "budget_reached",
                                         "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z")
                self._set_run(newer, heartbeat_at=heartbeat, finished_at=finished)
                state = self._recovered()["crimes"]
                self.assertFalse(state["operator_review_required"])
                self.assertIsNone(state["latched_fault"])

    def test_lost_state_does_not_let_an_invalid_instant_supersede_a_latch(self):
        # Seconds 61 used to be normalized into 01:01:01, a newer activity than the fault's own
        # 01:00:00 that never happened; recovery then cleared the latch and called the source due.
        crimes_sig = self._signature(CRIME_SOURCE_ID, "broad")
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed",
                         "2026-10-04T01:00:00Z", "2026-10-05T01:00:00Z", pages=1)
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "complete", "traversal_complete",
                         "2026-10-02T01:00:00Z", "2026-10-05T01:00:61Z")
        state = self._recovered()
        self.assertTrue(state["crimes"]["operator_review_required"])
        self.assertEqual(state["crimes"]["latched_fault"]["reason"], "schema_changed")
        self.assertEqual(state["crimes"]["last_attempt_at"], "2026-10-05T01:00:00Z")  # not 01:01:01
        self.assertTrue(state["maintenance_pending"])
        cadence = refresh.check_source_cadence(
            state["crimes"], 1, now_epoch=refresh._parse_utc_timestamp("2026-10-07T01:00:00Z")
        )
        self.assertFalse(cadence["due"])
        self.assertEqual(cadence["reason"], "operator_review_required")

    # --- Maintenance a lost file can no longer prove ran ---

    def test_lost_state_owes_maintenance_exactly_when_the_ledger_shows_committed_pages(self):
        crimes_sig = self._signature(CRIME_SOURCE_ID, "broad")
        incremental = self._signature(CPD_SOURCE_ID, "incremental")
        # No refresh run, a run that committed nothing, and a historical traversal that committed
        # pages (not a refresh, so maintenance is not this layer's to owe): nothing is pending.
        self.assertFalse(self._recovered()["maintenance_pending"])
        self._ledger_run(CRIME_SOURCE_ID, crimes_sig, "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-01T01:05:00Z")
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "partial", "budget_reached",
                         "2026-10-02T01:00:00Z", "2026-10-02T01:05:00Z", pages=7, written=140)
        self.assertFalse(self._recovered()["maintenance_pending"])
        # Pages committed by either counter, by any refresh run, whatever its outcome, owe it.
        cases = (
            (CRIME_SOURCE_ID, "broad", "complete", "refresh_complete", 1, 0),
            (CPD_SOURCE_ID, "incremental", "failed", "request_failed", 0, 20),
            (CPD_SOURCE_ID, "recheck", "complete", "no_results", 3, 60),
        )
        for source_id, kind, status, reason, pages, written in cases:
            with self.subTest(source=source_id, kind=kind, pages=pages, written=written):
                self.tearDown()
                self.setUp()
                self._ledger_run(source_id, self._signature(source_id, kind), status, reason,
                                 "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z", pages=pages, written=written)
                state = self._recovered()
                self.assertTrue(state["maintenance_pending"])
                # The ledger proves the scope was read, not that maintenance passed: never a success.
                for scope in (state, state["crimes"], state["cpd"]):
                    self.assertIsNone(scope["last_success_at"])
        # A run an operator reset superseded owes nothing, and a present file is never overridden.
        self.tearDown()
        self.setUp()
        self._ledger_run(CPD_SOURCE_ID, incremental, "partial", "budget_reached",
                         "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z", pages=3, written=60)
        self.assertTrue(self._recovered()["maintenance_pending"])
        conn = db.connect(self.db_path)
        try:
            db.delete_source_rows(conn, CPD_SOURCE_ID)
        finally:
            conn.close()
            self._to_rollback_mode()
        self.assertFalse(self._recovered()["maintenance_pending"])
        self._ledger_run(CPD_SOURCE_ID, incremental, "partial", "budget_reached",
                         "2026-10-04T01:00:00Z", "2026-10-04T01:05:00Z", pages=3, written=60)
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            self.assertFalse(refresh._load_state(conn_ro, self.db_path)["maintenance_pending"])
        finally:
            conn_ro.close()

    # --- Round 4: every ledger value that decides a safeguard is read conservatively ---
    #
    # The same rule at every site: a value that cannot be read is never taken for a value that
    # clears something. A latch is not erased, owed maintenance is not dropped, a source is not
    # made due earlier than a readable anchor says, nothing is called a success, and neither a
    # recovery nor the original exception of an interrupted run is replaced by a conversion error.

    def _fault_run(self, source_id, kind, **columns):
        """A run that ended on a schema fault after two committed pages; ``columns`` then overwritten."""
        run_id = self._ledger_run(
            source_id, self._signature(source_id, kind), "failed", "schema_changed",
            "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", pages=2,
        )
        if columns:
            self._set_run(run_id, **columns)
        return run_id

    def _assert_safeguards_recovered(self, key, latch="schema_changed"):
        state = self._recovered()
        self.assertTrue(state[key]["operator_review_required"], "the latch must survive")
        self.assertEqual(state[key]["latched_fault"]["reason"], latch)
        self.assertEqual(state[key]["last_attempt_at"], "2026-10-05T01:00:00Z")
        self.assertTrue(state["maintenance_pending"], "two committed pages owe maintenance")
        return state

    def _run_row(self, run_id):
        conn = db.connect(self.db_path)
        try:
            return conn.execute("SELECT * FROM import_runs WHERE id = ?", (run_id,)).fetchone()
        finally:
            conn.close()
            self._to_rollback_mode()

    def _marker_damage_cases(self):
        incremental = refresh.cpd_incremental.incremental_signature()
        blank = cpd.query_signature("", "ASC")

        def signature(base, drop=(), **overrides):
            changed = {key: value for key, value in base.items() if key not in drop}
            changed.update(overrides)
            return json.dumps(changed, sort_keys=True)

        baseline = json.dumps({"algorithm": refresh.cpd_incremental.ALGORITHM, "baseline_max_id": 3})
        walk = json.dumps({"head_anchor": "0" * 64})
        recheck = json.dumps({"dates": {}, "totals": {"dates": 0}})
        return (
            ("mode removed", signature(incremental, drop=("mode",)), None),
            ("mode blank", signature(incremental, mode=""), None),
            ("mode null", signature(incremental, mode=None), None),
            ("mode misspelt", signature(incremental, mode="incrementa1"), None),
            ("mode numeric", signature(incremental, mode=5), None),
            ("mode and algorithm removed, sentinels left", signature(incremental, drop=("mode", "algorithm")), None),
            ("mode and sentinels removed, algorithm left",
             signature(incremental, drop=("mode",), sort="TOW_DATE", sortdir="ASC"), None),
            ("mode, algorithm and sentinels removed, only the page limits left",
             signature(incremental, drop=("mode", "algorithm"), sort="TOW_DATE", sortdir="ASC"), None),
            ("only the baseline in the cursor left", signature(blank), baseline),
            ("only a walk key in the cursor left", signature(blank), walk),
            ("signature unreadable, cursor keeps the baseline", "not json", baseline),
            ("signature unreadable, cursor unreadable", "not json", "not json"),
            ("signature emptied", "{}", None),
            ("signature not an object", "[]", None),
            ("recheck mode removed, cursor keeps its dates", signature(blank), recheck),
            ("recheck mode misspelt", signature(blank, mode="rechec"), None),
        )

    def test_lost_state_recognises_a_refresh_run_whose_mode_marker_is_damaged(self):
        for label, signature_text, cursor_text in self._marker_damage_cases():
            with self.subTest(damage=label):
                self.tearDown()
                self.setUp()
                run_id = self._fault_run(
                    CPD_SOURCE_ID, "incremental", query_signature=signature_text, cursor=cursor_text
                )
                self._assert_safeguards_recovered("cpd")
                # The same evidence the collector reads decides: wherever it sees an incremental
                # run, so does recovery.
                row = self._run_row(run_id)
                try:
                    parsed = db.stored_signature(row)
                except db.ResumeMismatch:
                    parsed = None
                if parsed is not None and refresh.cpd_incremental._has_incremental_evidence(row, parsed):
                    self.assertTrue(refresh._is_refresh_run(CPD_SOURCE_ID, row))

    def test_lost_state_still_ignores_a_historical_traversal_with_an_intact_signature(self):
        checkpoint = json.dumps({"committed_page": 10, "frontier_date": "2026-10-01", "repeats": 0})
        for label, signature, cursor in (
            ("blank ascending", cpd.query_signature("", "ASC"), checkpoint),
            ("blank descending", cpd.query_signature("", "DESC"), checkpoint),
            ("typed", cpd.query_signature("TOW", "ASC"), checkpoint),
            ("no checkpoint yet", cpd.query_signature("", "ASC"), None),
        ):
            with self.subTest(traversal=label):
                self.tearDown()
                self.setUp()
                run_id = self._ledger_run(
                    CPD_SOURCE_ID, signature, "failed", "schema_changed",
                    "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", pages=7,
                )
                self._set_run(run_id, cursor=cursor)
                state = self._recovered()
                self.assertFalse(state["cpd"]["operator_review_required"])
                self.assertIsNone(state["cpd"]["last_attempt_at"])
                self.assertFalse(state["maintenance_pending"])

    def test_read_counter_is_strict_and_never_raises(self):
        for value, expected in ((0, 0), (7, 7), (2 ** 62, 2 ** 62), (3.0, 3), (0.0, 0)):
            with self.subTest(value=value):
                self.assertEqual(refresh._read_counter(value), expected)
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            with self.subTest(unreadable=label):
                self.assertIsNone(refresh._read_counter(value))

    def test_lost_state_owes_maintenance_unless_both_counters_read_as_zero(self):
        sources = (
            (CRIME_SOURCE_ID, "broad"),
            (CPD_SOURCE_ID, "incremental"),
            (CPD_SOURCE_ID, "recheck"),
        )
        for source_id, kind in sources:
            for column, other in (("pages_committed", "rows_written"), ("rows_written", "pages_committed")):
                for label, value in UNREADABLE_COUNTERS + (("huge", 2 ** 62), ("one", 1)):
                    with self.subTest(source=source_id, kind=kind, column=column, counter=label):
                        self.tearDown()
                        self.setUp()
                        run_id = self._ledger_run(
                            source_id, self._signature(source_id, kind), "partial", "budget_reached",
                            "2026-10-16T01:00:00Z", "2026-10-16T01:05:00Z",
                        )
                        self._set_run(run_id, **{column: value, other: 0})
                        self.assertTrue(
                            self._recovered()["maintenance_pending"],
                            "a counter that is not a whole non-negative number cannot prove a zero-write run",
                        )
                with self.subTest(source=source_id, kind=kind, column=column, counter="zero"):
                    self.tearDown()
                    self.setUp()
                    run_id = self._ledger_run(
                        source_id, self._signature(source_id, kind), "partial", "budget_reached",
                        "2026-10-16T01:00:00Z", "2026-10-16T01:05:00Z",
                    )
                    self._set_run(run_id, **{column: 0, other: 0})
                    self.assertFalse(self._recovered()["maintenance_pending"])

    def test_lost_state_keeps_a_latch_whose_recorded_outcome_cannot_be_read(self):
        # A run that ended on a fault is only ever written with one of a few reasons. A reason
        # that is none of them (NULL, another case, a blob) is a damaged record of a fault and
        # cannot show the run ended on a benign one.
        unreadable = (
            ("failed", None), ("failed", ""), ("failed", "SCHEMA_CHANGED"), ("failed", "schema changed"),
            ("failed", b"schema_changed"), ("failed", "a_reason_nobody_writes"), ("unavailable", None),
            ("unavailable", "ACCESS_DENIED"),
        )
        benign = (
            ("failed", "request_failed"), ("failed", "source_fault"), ("partial", None),
            ("partial", "garbage"), ("complete", None), ("complete", "garbage"),
        )
        sources = ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "incremental", "cpd"),
                   (CPD_SOURCE_ID, "recheck", "cpd"))
        for source_id, kind, key in sources:
            for status, reason in unreadable:
                with self.subTest(source=key, kind=kind, outcome=(status, reason)):
                    self.tearDown()
                    self.setUp()
                    self._ledger_run(source_id, self._signature(source_id, kind), status, reason,
                                     "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z")
                    state = self._recovered()[key]
                    self.assertTrue(state["operator_review_required"])
                    self.assertEqual(state["latched_fault"]["reason"], "unreadable_outcome")
                    self.assertEqual(state["latched_fault"]["at"], "2026-10-05T01:00:00Z")
            for status, reason in benign:
                with self.subTest(source=key, kind=kind, benign=(status, reason)):
                    self.tearDown()
                    self.setUp()
                    self._ledger_run(source_id, self._signature(source_id, kind), status, reason,
                                     "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z")
                    self.assertFalse(self._recovered()[key]["operator_review_required"])
            with self.subTest(source=key, kind=kind, superseded=True):
                # Unreadable is not unorderable: a provably later run still supersedes it.
                self.tearDown()
                self.setUp()
                self._ledger_run(source_id, self._signature(source_id, kind), "failed", None,
                                 "2026-10-01T01:00:00Z", "2026-10-02T01:00:00Z")
                self._ledger_run(source_id, self._signature(source_id, kind), "partial", "budget_reached",
                                 "2026-10-03T01:00:00Z", "2026-10-03T01:05:00Z")
                self.assertFalse(self._recovered()[key]["operator_review_required"])

    def test_lost_state_records_a_latch_with_a_readable_instant_or_none(self):
        # The latch is saved into the state file, so what it carries must serialise, and it must
        # not repeat a stored value that is not an instant at all.
        started = "2026-10-01T01:00:00Z"
        for label, start, heartbeat, finish, expected in (
            ("blob finish", started, started, b"x", started),
            ("empty finish", started, started, "", started),
            ("garbage finish", started, started, "garbage", started),
            ("number finish", started, started, 7, started),
            ("garbage everywhere", "garbage", "garbage", "garbage", None),
            ("blobs everywhere", b"x", b"y", b"z", None),
        ):
            for source_id, kind, key in ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "incremental", "cpd")):
                with self.subTest(source=key, damage=label):
                    self.tearDown()
                    self.setUp()
                    self._fault_run(source_id, kind, started_at=start, heartbeat_at=heartbeat, finished_at=finish)
                    state = self._recovered()
                    self.assertTrue(state[key]["operator_review_required"])
                    json.dumps(state)  # must serialise, as the next live run saves it
                    self.assertEqual(state[key]["latched_fault"]["at"], expected)

    def test_lost_state_does_not_let_a_run_dated_in_the_future_supersede_a_latch(self):
        # An instant that has not happened yet cannot be ordered against a real one, so a later
        # run that carries one is no proof the fault was followed by a read. It still anchors the
        # cooldown: the source is never made due earlier than a readable anchor says.
        future = "2099-01-01T00:00:00Z"
        for source_id, fault_kind, newer_kind, key in (
            (CRIME_SOURCE_ID, "broad", "broad", "crimes"),
            (CPD_SOURCE_ID, "incremental", "recheck", "cpd"),
        ):
            with self.subTest(source=key):
                self.tearDown()
                self.setUp()
                self._fault_run(source_id, fault_kind)
                self._ledger_run(source_id, self._signature(source_id, newer_kind), "partial", "budget_reached",
                                 future, future)
                state = self._recovered()[key]
                self.assertTrue(state["operator_review_required"])
                self.assertEqual(state["latched_fault"]["reason"], "schema_changed")
                self.assertEqual(state["last_attempt_at"], future)

    def test_lost_state_does_not_discount_runs_on_a_retirement_marker_it_cannot_trust(self):
        # A marker is the rowid of a run that existed when the reset was made, so one beyond every
        # rowid the ledger holds can only be damage; discounting on it would erase every latch.
        for source_id, kind, key in ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "incremental", "cpd")):
            for label, marker in (("beyond every run", "999999"), ("negative", "-1"), ("fraction", "1.5"),
                                  ("text", "none"), ("empty", "")):
                with self.subTest(source=key, marker=label):
                    self.tearDown()
                    self.setUp()
                    self._fault_run(source_id, kind)
                    conn = db.connect(self.db_path)
                    try:
                        conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, ?)",
                                     (db.RESET_KEY_PREFIX + source_id, marker))
                    finally:
                        conn.close()
                        self._to_rollback_mode()
                    self._assert_safeguards_recovered(key)
            with self.subTest(source=key, marker="the run itself"):
                # Control: a marker the ledger can show is honoured, and retires the run.
                self.tearDown()
                self.setUp()
                self._fault_run(source_id, kind)
                conn = db.connect(self.db_path)
                try:
                    top = conn.execute("SELECT MAX(rowid) FROM import_runs").fetchone()[0]
                    conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, ?)",
                                 (db.RESET_KEY_PREFIX + source_id, str(top)))
                finally:
                    conn.close()
                    self._to_rollback_mode()
                state = self._recovered()
                self.assertFalse(state[key]["operator_review_required"])
                self.assertFalse(state["maintenance_pending"])

    def test_lost_state_reads_each_source_from_its_own_runs_only(self):
        # A damaged row of the other source, whatever it looks like, anchors and latches nothing here.
        self._fault_run(CRIME_SOURCE_ID, "broad", query_signature=json.dumps(
            refresh.cpd_incremental.incremental_signature()), cursor="not json")
        state = self._recovered()
        self.assertTrue(state["crimes"]["operator_review_required"])
        self.assertFalse(state["cpd"]["operator_review_required"])
        self.assertIsNone(state["cpd"]["last_attempt_at"])
        self.tearDown()
        self.setUp()
        self._fault_run(CPD_SOURCE_ID, "incremental", query_signature="not json", cursor="not json")
        state = self._recovered()
        self.assertTrue(state["cpd"]["operator_review_required"])
        self.assertFalse(state["crimes"]["operator_review_required"])
        self.assertIsNone(state["crimes"]["last_attempt_at"])

    # --- The abnormal-exit counter readback ---

    def test_counters_advanced_reads_the_run_strictly_and_never_raises(self):
        class Ledger:
            def __init__(self, row):
                self.row = row

            def execute(self, sql, *args):
                if isinstance(self.row, BaseException):
                    raise self.row
                return OneRow(self.row)

        def advanced(row, pages=0, written=0):
            return refresh._counters_advanced(Ledger(row), "run", pages, written)

        counters = lambda pages, written: {"pages_committed": pages, "rows_written": written}  # noqa: E731
        self.assertIs(advanced(counters(1, 0)), True)
        self.assertIs(advanced(counters(0, 20)), True)
        self.assertIs(advanced(counters(0, 0)), False)
        self.assertIs(advanced(counters(3, 60), pages=3, written=60), False)  # all earlier invocations'
        self.assertIs(advanced(counters(4, 60), pages=3, written=60), True)
        self.assertIs(advanced(counters(3, 61), pages=3, written=60), True)
        self.assertIs(advanced(counters(2.0, 0)), True)  # a whole number, however it is typed
        # Proof of a commit beats an unreadable sibling; a lack of proof does not beat it.
        self.assertIs(advanced(counters("unreadable", 5)), True)
        self.assertIs(advanced(counters(5, "unreadable")), True)
        self.assertIsNone(advanced(counters("unreadable", 0)))
        # A counter that fell below where this invocation started is damaged, not "nothing new".
        self.assertIsNone(advanced(counters(1, 60), pages=3, written=60))
        self.assertIsNone(advanced(counters(3, 10), pages=3, written=60))
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            for column in ("pages_committed", "rows_written"):
                with self.subTest(counter=label, column=column):
                    row = counters(0, 0)
                    row[column] = value
                    self.assertIsNone(advanced(row))
        self.assertIsNone(advanced(None))  # a registered run that is no longer in the ledger
        self.assertIsNone(advanced(sqlite3.OperationalError("database is locked")))
        self.assertIsNone(advanced(RuntimeError("anything the readback cannot do")))
        self.assertIsNone(advanced({"pages_committed": 1}))  # a column that is not there

    def _dying_crime_run(self, row, geocode_fails=False):
        real_connect = db.connect
        original = sqlite3.OperationalError("database is locked")
        counts = self._crime_run_that_dies(
            original, after=1, geocode_fails=geocode_fails,
            wrap_connect=lambda *args, **kwargs: ReadbackReturns(real_connect(*args, **kwargs), row),
        )  # asserts the original exception came out unchanged
        return counts

    def test_abnormal_exit_with_an_unreadable_counter_runs_maintenance_and_keeps_the_original_exception(self):
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            for column in ("pages_committed", "rows_written"):
                with self.subTest(counter=label, column=column):
                    self.tearDown()
                    self.setUp()
                    row = {"pages_committed": 0, "rows_written": 0}
                    row[column] = value
                    geocodes, qualities = self._dying_crime_run(row)
                    # A page really landed and reset a derived centroid; only the geocode pass
                    # restores it, and the unreadable counter could not rule that out.
                    self.assertEqual((geocodes, qualities), (1, 1))
                    self.assertEqual(self._crime_location_method("50020"), "block-centroid")
                    self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_abnormal_exit_with_an_unreadable_counter_keeps_maintenance_pending_when_it_cannot_finish(self):
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            with self.subTest(counter=label):
                self.tearDown()
                self.setUp()
                geocodes, _ = self._dying_crime_run({"pages_committed": value, "rows_written": 0}, geocode_fails=True)
                self.assertEqual(geocodes, 1)
                self.assertTrue(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_abnormal_exit_with_a_run_the_ledger_no_longer_holds_runs_maintenance(self):
        for label, row in (("run missing", None), ("column missing", {"pages_committed": 1})):
            with self.subTest(readback=label):
                self.tearDown()
                self.setUp()
                geocodes, qualities = self._dying_crime_run(row)
                self.assertEqual((geocodes, qualities), (1, 1))
                self.assertFalse(refresh.load_raw_state(self.db_path)["maintenance_pending"])

    def test_abnormal_exit_after_the_ledger_counter_itself_turned_unreadable(self):
        real_connect = db.connect

        class CorruptAtReadback:
            def __init__(self, conn):
                self.conn = conn

            def execute(self, sql, *args):
                if sql.startswith("SELECT pages_committed, rows_written FROM import_runs"):
                    self.conn.execute(
                        "UPDATE import_runs SET pages_committed = ? WHERE source_id = ?",
                        ("unreadable", CRIME_SOURCE_ID),
                    )
                return self.conn.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(self.conn, name)

        geocodes, _ = self._crime_run_that_dies(
            sqlite3.OperationalError("synthetic failure after a real page commit"),
            after=1,
            wrap_connect=lambda *args, **kwargs: CorruptAtReadback(real_connect(*args, **kwargs)),
        )
        self.assertEqual(geocodes, 1)  # the ledger cannot say what landed, so maintenance ran
        self.assertEqual(self._crime_location_method("50020"), "block-centroid")
        # Whether it is also still pending is the quality pass's verdict on the damaged ledger,
        # never a conversion error that skipped it.
        state = refresh.load_raw_state(self.db_path)
        self.assertIsNone(state["crimes"]["last_success_at"])
        self.assertIsNone(state["last_success_at"])

    def test_a_caught_source_fault_with_an_unreadable_counter_still_latches_and_runs_maintenance(self):
        # The fault handler reads the run's counters to report them. Converting a damaged one used
        # to replace the source fault itself, and skip the latch the handler records after it.
        real_connect = db.connect
        statement = "SELECT pages_committed, rows_seen, rows_written FROM import_runs"
        for label, value in UNREADABLE_COUNTERS + UNSTORABLE_COUNTERS:
            with self.subTest(counter=label):
                self.tearDown()
                self.setUp()
                geocodes, qualities = self._crime_run_that_dies(
                    ParseError("synthetic schema fault"),
                    after=1,
                    wrap_connect=lambda *args, _value=value, **kwargs: ReadbackReturns(
                        real_connect(*args, **kwargs),
                        lambda real, _value=_value: dict(real, pages_committed=_value, rows_written=_value),
                        statement=statement,
                    ),
                )  # asserts the ParseError itself came out
                self.assertEqual((geocodes, qualities), (1, 1))  # one real page landed
                self.assertEqual(self._crime_location_method("50020"), "block-centroid")
                saved = refresh.load_raw_state(self.db_path)
                self.assertTrue(saved["crimes"]["operator_review_required"])
                self.assertEqual(saved["crimes"]["latched_fault"]["reason"], "schema_changed")
                self.assertFalse(saved["maintenance_pending"])

    def test_no_single_damaged_ledger_value_relaxes_a_recovered_safeguard(self):
        """Damage to any one value of any run never loosens what recovery rebuilds from the ledger.

        For a set of intact ledgers, every column of every run is overwritten, one value at a time,
        with the kinds of value a damaged record holds (unparseable, the wrong type, out of range,
        not a count, in the future), as is the reset marker. Recovery must never raise, must never
        drop a latch, must never anchor a source's cooldown earlier, and must never stop owing
        maintenance. (A value that is damaged but still a valid reading, such as an older real
        instant, cannot be told from a real one and is not in the table.)
        """
        inf = float("inf")
        damage = {
            "query_signature": ["not json", "[]", "{}", "null", '"x"', b"\xff"],
            "cursor": ["not json", "[]", None, '{"baseline_max_id": 1}', b"\xff", "5"],
            "started_at": ["", "garbage", b"x", "2099-01-01T00:00:00Z", "2026-10-05T01:00:61Z"],
            "heartbeat_at": ["", "garbage", b"x", "2099-01-01T00:00:00Z", "2026-10-05T01:00:61Z"],
            "finished_at": [None, "", "garbage", b"x", "2099-01-01T00:00:00Z", "2026-10-05T01:00:61Z"],
            "pages_committed": ["x", 0.5, -1, inf, b"x", 2 ** 62],
            "rows_written": ["x", 0.5, -1, inf, b"x", 2 ** 62],
            "reason": [None, "", "x", b"x", "SCHEMA_CHANGED"],
        }
        markers = ["abc", "999999", "1.5", "-1", ""]
        run = lambda *fields: fields  # noqa: E731  (source, kind, status, reason, started, finished, pages)
        ledgers = {
            "crimes fault": [
                run(CRIME_SOURCE_ID, "broad", "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", 2),
            ],
            "incremental fault after an older recheck": [
                run(CPD_SOURCE_ID, "recheck", "complete", "no_results", "2026-10-02T01:00:00Z", "2026-10-03T01:00:00Z", 0),
                run(CPD_SOURCE_ID, "incremental", "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", 2),
            ],
            "recheck access denied after an incremental success": [
                run(CPD_SOURCE_ID, "incremental", "complete", "overlap_reached", "2026-10-01T01:00:00Z", "2026-10-02T01:00:00Z", 0),
                run(CPD_SOURCE_ID, "recheck", "unavailable", "access_denied", "2026-10-04T01:00:00Z", "2026-10-05T01:00:00Z", 0),
            ],
            "crimes clean partial": [
                run(CRIME_SOURCE_ID, "broad", "partial", "budget_reached", "2026-10-01T01:00:00Z", "2026-10-02T01:00:00Z", 0),
            ],
            "baseline fault beside a recheck that committed": [
                run(CPD_SOURCE_ID, "recheck", "partial", "budget_reached", "2026-10-03T01:00:00Z", "2026-10-04T01:00:00Z", 1),
                run(CPD_SOURCE_ID, "incremental", "failed", "baseline_invalid", "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", 0),
            ],
            "historical traversal beside an incremental success": [
                run(CPD_SOURCE_ID, "historical", "partial", "budget_reached", "2026-10-04T01:00:00Z", "2026-10-04T05:00:00Z", 7),
                run(CPD_SOURCE_ID, "incremental", "complete", "overlap_reached", "2026-10-01T01:00:00Z", "2026-10-03T01:00:00Z", 0),
            ],
            "both sources faulted": [
                run(CRIME_SOURCE_ID, "broad", "failed", "schema_changed", "2026-10-01T01:00:00Z", "2026-10-02T01:00:00Z", 1),
                run(CPD_SOURCE_ID, "incremental", "unavailable", "access_denied", "2026-10-03T01:00:00Z", "2026-10-04T01:00:00Z", 0),
            ],
        }

        def view(state):
            seen = {}
            for key in ("crimes", "cpd"):
                scope = state[key]
                anchor = refresh._parse_utc_timestamp(scope["last_attempt_at"]) if scope["last_attempt_at"] else None
                seen[key] = (bool(scope["operator_review_required"]), -(10 ** 18) if anchor is None else anchor)
            seen["maintenance"] = bool(state["maintenance_pending"])
            return seen

        def marker_row(source_id, marker):
            conn = db.connect(self.db_path)
            try:
                if marker is None:
                    conn.execute("DELETE FROM schema_meta WHERE key = ?", (db.RESET_KEY_PREFIX + source_id,))
                else:
                    conn.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
                                 (db.RESET_KEY_PREFIX + source_id, marker))
            finally:
                conn.close()
                self._to_rollback_mode()

        def stored(run_id, column):
            return self._run_row(run_id)[column]

        problems = []
        recoveries = 0

        def compare(label, base, damaged):
            for key in ("crimes", "cpd"):
                if (base[key][0] and not damaged[key][0]) or damaged[key][1] < base[key][1]:
                    problems.append("{}: {} loosened {} -> {}".format(label, key, base[key], damaged[key]))
            if base["maintenance"] and not damaged["maintenance"]:
                problems.append("{}: maintenance no longer owed".format(label))

        for name, runs in ledgers.items():
            self.tearDown()
            self.setUp()
            ids = [
                self._ledger_run(source_id, self._signature(source_id, kind), status, reason, started, finished, pages=pages)
                for source_id, kind, status, reason, started, finished, pages in runs
            ]
            base = view(self._recovered())
            for run_id in ids:
                for column, values in damage.items():
                    original = stored(run_id, column)
                    for value in values:
                        label = "{} / {}={!r}".format(name, column, value)
                        self._set_run(run_id, **{column: value})
                        recoveries += 1
                        try:
                            compare(label, base, view(self._recovered()))
                        except Exception as error:  # a recovery that raises is the worst way to relax one
                            problems.append("{}: raised {}: {}".format(label, type(error).__name__, error))
                    self._set_run(run_id, **{column: original})
            for marker in markers:
                for source_id in (CRIME_SOURCE_ID, CPD_SOURCE_ID):
                    marker_row(source_id, marker)
                    recoveries += 1
                    try:
                        compare("{} / reset marker {!r} for {}".format(name, marker, source_id), base, view(self._recovered()))
                    except Exception as error:
                        problems.append("{}: marker {!r} raised {}: {}".format(name, marker, type(error).__name__, error))
                    marker_row(source_id, None)
        self.assertGreater(recoveries, 500)
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    # --- A present state file: a damaged record of a run is not evidence of a rollback ---

    def _reconciled(self):
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh._load_state(conn_ro, self.db_path)
        finally:
            conn_ro.close()

    def _claimed_success(self, source_id, kind, dates=()):
        """A state file that names a success run and the latched fault of a later one.

        Returns ``(key, success_run_id)``. For a recheck the claimed dates are verified in the
        success run's cursor, so the claim is corroborated until a test damages the record.
        """
        key = "crimes" if source_id == CRIME_SOURCE_ID else "cpd"
        done = "traversal_complete" if source_id == CRIME_SOURCE_ID else (
            "overlap_reached" if kind == "incremental" else "no_results"
        )
        signature = self._signature(source_id, kind)
        success = self._ledger_run(source_id, signature, "complete", done,
                                   "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        fault = self._ledger_run(source_id, signature, "failed", "schema_changed",
                                 "2026-10-02T01:00:00Z", "2026-10-02T02:00:00Z")
        state = refresh._empty_state()
        state[key].update(
            last_success_at="2026-10-01T02:00:00Z", last_success_run_id=success,
            last_attempt_at="2026-10-02T02:00:00Z", last_attempt_run_id=fault,
            operator_review_required=True,
            latched_fault={"reason": "schema_changed", "at": "2026-10-02T02:00:00Z"},
        )
        if source_id == CRIME_SOURCE_ID:
            state[key]["last_success_scope"] = {"since": "2026-09-01", "until": "2026-10-01"}
        else:
            state[key]["last_success_mode"] = kind
            state[key]["last_success_dates"] = list(dates)
        if dates:
            self._set_run(success, cursor=json.dumps(
                {"dates": {day: {"status": "verified"} for day in dates}, "totals": {}}))
        refresh.save_state_atomic(self.db_path, state)
        return key, success

    def _retire_through(self, source_id, marker):
        conn = db.connect(self.db_path)
        try:
            conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, ?)", (db.RESET_KEY_PREFIX + source_id, marker))
        finally:
            conn.close()
            self._to_rollback_mode()

    def test_a_damaged_record_of_the_success_run_infers_no_success_but_erases_no_latch(self):
        incremental = refresh.cpd_incremental.incremental_signature()
        without_mode = lambda signature: json.dumps({k: v for k, v in signature.items() if k != "mode"})  # noqa: E731
        common = (
            ("signature unreadable", {"query_signature": "not json"}, None),
            ("signature not an object", {"query_signature": "[]"}, None),
            ("no finish time", {"finished_at": None}, None),
            ("empty finish time", {"finished_at": ""}, None),
            ("retirement marker unreadable", {}, "abc"),
            ("retirement marker beyond the ledger", {}, "999999"),
            ("retirement marker fractional", {}, "1.5"),
        )
        cases = [(CRIME_SOURCE_ID, "broad", (), label, columns, marker) for label, columns, marker in common]
        for kind in ("incremental", "recheck"):
            cases += [(CPD_SOURCE_ID, kind, (), label, columns, marker) for label, columns, marker in common]
        cases += [
            (CPD_SOURCE_ID, "incremental", (), "mode marker removed", {"query_signature": without_mode(incremental)}, None),
            (CPD_SOURCE_ID, "incremental", (), "reason lost", {"reason": None}, None),
            (CPD_SOURCE_ID, "incremental", (), "reason unknown", {"reason": "x"}, None),
            (CPD_SOURCE_ID, "recheck", (), "mode marker removed",
             {"query_signature": json.dumps(cpd.query_signature("", "ASC"))}, None),
        ]
        for label, columns, marker in (
            ("cursor unreadable", {"cursor": "not json"}, None),
            ("cursor not an object", {"cursor": "[]"}, None),
            ("cursor lost", {"cursor": None}, None),
        ):
            cases.append((CPD_SOURCE_ID, "recheck", ("2026-10-05",), label, columns, marker))
        for source_id, kind, dates, label, columns, marker in cases:
            with self.subTest(source=source_id, kind=kind, damage=label):
                self.tearDown()
                self.setUp()
                key, success = self._claimed_success(source_id, kind, dates)
                self.assertTrue(self._reconciled()[key]["last_success_run_id"])  # control: corroborated
                if columns:
                    self._set_run(success, **columns)
                if marker is not None:
                    self._retire_through(source_id, marker)
                state = self._reconciled()[key]
                # No success is inferred from a record that cannot corroborate it ...
                self.assertIsNone(state["last_success_run_id"])
                self.assertIsNone(state["last_success_at"])
                # ... but damage is no evidence of a rollback, so nothing else is erased for it.
                self.assertTrue(state["operator_review_required"])
                self.assertEqual(state["latched_fault"]["reason"], "schema_changed")
                self.assertEqual(state["last_attempt_at"], "2026-10-02T02:00:00Z")

    def test_a_success_the_ledger_contradicts_still_clears_everything_it_anchored(self):
        # The converse, unchanged: a restored older database shows a run that is absent, did not
        # complete, belongs to the other source, was retired by a reset, or lacks what was claimed.
        other = {CRIME_SOURCE_ID: CPD_SOURCE_ID, CPD_SOURCE_ID: CRIME_SOURCE_ID}

        def delete_run(case, source_id, success):
            conn = db.connect(case.db_path)
            try:
                conn.execute("DELETE FROM import_runs WHERE id = ?", (success,))
            finally:
                conn.close()
                case._to_rollback_mode()

        contradictions = (
            ("run absent", lambda case, source_id, success: delete_run(case, source_id, success)),
            # A status/reason pair a writer produces: the run is known to have ended some other way.
            ("run did not complete",
             lambda case, source_id, success: case._set_run(success, status="partial", reason="budget_reached")),
            ("run of the other source",
             lambda case, source_id, success: case._set_run(success, source_id=other[source_id])),
            ("run retired by a reset", lambda case, source_id, success: case._retire_through(source_id, "2")),
        )
        for source_id, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"), (CPD_SOURCE_ID, "recheck")):
            for label, contradict in contradictions:
                with self.subTest(source=source_id, kind=kind, contradiction=label):
                    self.tearDown()
                    self.setUp()
                    key, success = self._claimed_success(source_id, kind)
                    contradict(self, source_id, success)
                    state = self._reconciled()[key]
                    self.assertIsNone(state["last_success_run_id"])
                    self.assertFalse(state["operator_review_required"])
                    self.assertIsNone(state["last_attempt_at"])
        with self.subTest(contradiction="recheck cursor lacks a claimed date"):
            self.tearDown()
            self.setUp()
            key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))
            self._set_run(success, cursor=json.dumps({"dates": {"2026-10-06": {"status": "verified"}}, "totals": {}}))
            state = self._reconciled()[key]
            self.assertFalse(state["operator_review_required"])
            self.assertIsNone(state["last_attempt_at"])

    def test_an_unverifiable_success_keeps_its_instant_as_an_attempt_anchor(self):
        # Dropping the success must not make the source due earlier than that readable instant says.
        for source_id, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental")):
            with self.subTest(source=source_id):
                self.tearDown()
                self.setUp()
                key, success = self._claimed_success(source_id, kind)
                state = refresh.load_raw_state(self.db_path)
                state[key].update(operator_review_required=False, latched_fault=None,
                                  last_attempt_at="2026-10-01T01:00:00Z")
                refresh.save_state_atomic(self.db_path, state)
                self._set_run(success, finished_at=None)
                state = self._reconciled()[key]
                self.assertIsNone(state["last_success_at"])
                self.assertEqual(state["last_attempt_at"], "2026-10-01T02:00:00Z")
                cadence = refresh.check_source_cadence(
                    state, 1, now_epoch=refresh._parse_utc_timestamp("2026-10-01T12:00:00Z"))
                self.assertFalse(cadence["due"])

    def test_a_state_file_whose_safeguards_cannot_be_read_is_merged_with_the_ledger(self):
        def damage(*path, value):
            def apply(state):
                target = state
                for part in path[:-1]:
                    target = target[part]
                target[path[-1]] = value
            return apply

        damages = (
            ("maintenance flag null", damage("maintenance_pending", value=None)),
            ("maintenance flag text", damage("maintenance_pending", value="false")),
            ("maintenance flag number", damage("maintenance_pending", value=0)),
            ("top attempt garbage", damage("last_attempt_at", value="garbage")),
            ("top success number", damage("last_success_at", value=5)),
            ("top check empty", damage("last_check_at", value="")),
            ("crimes latch null", damage("crimes", "operator_review_required", value=None)),
            ("crimes latch text", damage("crimes", "operator_review_required", value="no")),
            ("cpd latch number", damage("cpd", "operator_review_required", value=0)),
            ("crimes fault text", damage("crimes", "latched_fault", value="schema_changed")),
            ("cpd fault list", damage("cpd", "latched_fault", value=["x"])),
            ("crimes attempt garbage", damage("crimes", "last_attempt_at", value="garbage")),
            ("cpd attempt invalid seconds", damage("cpd", "last_attempt_at", value="2026-10-05T01:00:61Z")),
            ("cpd success garbage", damage("cpd", "last_success_at", value="yesterday")),
            ("cpd check number", damage("cpd", "last_check_at", value=1.5)),
            ("crimes not a mapping", damage("crimes", value="x")),
            ("cpd not a mapping", damage("cpd", value=[])),
        )
        for label, apply in damages:
            with self.subTest(damage=label):
                self.tearDown()
                self.setUp()
                self._fault_run(CRIME_SOURCE_ID, "broad")
                self._fault_run(CPD_SOURCE_ID, "incremental")
                state = refresh._empty_state()
                apply(state)
                refresh.save_state_atomic(self.db_path, state)
                # The file is read, never thrown away whole: its readable parts keep working and the
                # ledger is merged into the rest (a damaged value is never read as "nothing there").
                self.assertIsNotNone(refresh._read_state_file(self.db_path))
                rebuilt = self._reconciled()
                for key in ("crimes", "cpd"):
                    self.assertTrue(rebuilt[key]["operator_review_required"], key)
                    self.assertEqual(rebuilt[key]["latched_fault"]["reason"], "schema_changed", key)
                    self.assertEqual(rebuilt[key]["last_attempt_at"], "2026-10-05T01:00:00Z", key)
                self.assertTrue(rebuilt["maintenance_pending"])
        with self.subTest(file="healthy"):
            # Control: every safeguard readable, absent keys included, and the file is the authority.
            self.tearDown()
            self.setUp()
            self._fault_run(CPD_SOURCE_ID, "incremental")
            with open(refresh.state_path(self.db_path), "w", encoding="utf-8") as handle:
                json.dump({"version": refresh.LEGACY_STATE_VERSION, "cpd": {}}, handle)  # a valid legacy file
            self.assertIsNotNone(refresh._read_state_file(self.db_path))
            self.assertFalse(self._reconciled()["cpd"]["operator_review_required"])

    def test_reconciliation_survives_a_damaged_attempts_count_in_the_date_history(self):
        day = "2026-10-05"
        for label, attempts in (("text", "x"), ("infinity", float("inf")), ("negative", -3),
                                ("fraction", 2.5), ("null", None), ("bool", True)):
            with self.subTest(attempts=label):
                self.tearDown()
                self.setUp()
                signature = self._signature(CPD_SOURCE_ID, "recheck")
                run_id = self._ledger_run(CPD_SOURCE_ID, signature, "complete", "no_results",
                                          "2026-10-05T01:00:00Z", "2026-10-05T01:05:00Z")
                self._set_run(run_id, cursor=json.dumps({"dates": {day: {"status": "verified"}}, "totals": {}}))
                state = refresh._empty_state()
                state["cpd"]["date_queue_history"] = {day: {
                    "attempts": attempts, "last_attempt_at": "2026-10-05T01:00:00Z",
                    "last_status": "verified", "last_run_id": run_id,
                }}
                # Reconciled in memory: the writer signs canonical JSON and refuses Infinity, and a file
                # that held it would be a damaged one (Gate A) before reconciliation ever saw it.
                conn_ro = refresh._open_readonly_snapshot(self.db_path)
                try:
                    history = refresh.reconcile_state_with_db(conn_ro, state)["cpd"]["date_queue_history"]
                finally:
                    conn_ro.close()
                self.assertGreaterEqual(history[day]["attempts"], 1)

    # --- Round 5: damage never weakens a safeguard -------------------------------------------
    #
    # One rule: whatever cannot be read is never taken for something that clears a latch, a
    # cooldown, owed maintenance or a success, and it never raises into the caller.

    DEEP_JSON = "[" * 20000 + "0" + "]" * 20000

    def _loaded(self, now="2026-10-06T00:00:00Z"):
        """The state a refresh would plan from at ``now``, from the state file when there is one."""
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh._load_state(conn_ro, self.db_path, now_epoch=refresh._parse_utc_timestamp(now))
        finally:
            conn_ro.close()

    def _recovered_at(self, now="2026-10-06T00:00:00Z"):
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh.recover_state_from_ledger(conn_ro, now_epoch=refresh._parse_utc_timestamp(now))
        finally:
            conn_ro.close()

    def _mutate_state(self, mutate):
        state = refresh.load_raw_state(self.db_path)
        mutate(state)
        refresh.save_state_atomic(self.db_path, state)

    def test_unrelated_damage_keeps_a_readable_preflight_latch_and_cooldown(self):
        # A schema fault found by the preflight (no run row exists) is latched in the state file
        # only. One unrelated damaged field must not make the file unreadable as a whole.
        now = refresh._parse_utc_timestamp("2026-10-06T00:00:00Z")
        clock = FakeClock()
        options = dict(db_path=self.db_path, sources="crimes", now_fn=clock.now, sleep_fn=clock.sleep,
                       wall_now_fn=lambda: now, backup_runner=lambda *a: None)
        bad = FakeOpener(lambda *a: FakeHandle('{"columns":[]}'))
        with self.assertRaises(ParseError):
            refresh.run_refresh(opener=bad, **options)
        self._to_rollback_mode()
        saved = refresh.load_raw_state(self.db_path)
        self.assertTrue(saved["crimes"]["operator_review_required"])  # control: the intact file latches
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            self.assertEqual(conn_ro.execute("SELECT COUNT(*) FROM import_runs").fetchone()[0], 0)
        finally:
            conn_ro.close()
        saved["cpd"]["last_check_at"] = "unreadable"  # the only damage, and not in crimes
        refresh.save_state_atomic(self.db_path, saved)
        loaded = self._loaded()
        self.assertTrue(loaded["crimes"]["operator_review_required"])
        self.assertEqual(loaded["crimes"]["latched_fault"]["reason"], "schema_changed")
        self.assertEqual(loaded["crimes"]["last_attempt_at"], saved["crimes"]["last_attempt_at"])
        self.assertTrue(loaded["cpd"]["operator_review_required"])  # the damaged scope is latched
        self.assertEqual(loaded["cpd"]["latched_fault"]["reason"], "state_damaged")
        self.assertTrue(loaded["maintenance_pending"])
        good = FakeOpener(lambda url, *a: FakeHandle(
            _make_crime_schema_json() if "api/views" in url else "[]"))
        refresh.run_refresh(opener=good, **options)
        self.assertEqual(good.calls, [], "the readable latch must survive corruption of an unrelated field")

    def test_unrelated_damage_keeps_owed_maintenance_that_the_ledger_cannot_show(self):
        state = refresh._empty_state()
        state["maintenance_pending"] = True
        state["last_attempt_at"] = "2026-10-05T00:00:00Z"
        state["cpd"]["last_check_at"] = "unreadable"
        refresh.save_state_atomic(self.db_path, state)  # no run in the ledger at all
        loaded = self._loaded()
        self.assertTrue(loaded["maintenance_pending"])
        self.assertEqual(loaded["last_attempt_at"], "2026-10-05T00:00:00Z")

    def test_damaged_success_metadata_is_no_proof_of_a_rollback_and_erases_nothing(self):
        # A latch and an attempt anchor that are intact must outlive a success marker that cannot
        # be read: only a well-formed contradiction in the ledger proves a restored older database.
        cases = [(CPD_SOURCE_ID, "incremental", (), "mode", {"last_success_mode": value})
                 for value in (None, "incrementa1", False, 7, [], {}, "")]
        cases += [(CPD_SOURCE_ID, "recheck", ("2026-10-05",), "dates", {"last_success_dates": value})
                  for value in (["not-a-date"], ["2026-13-45"], [5], "2026-10-05", {}, [None], ["2026-10-5"])]
        cases += [(CPD_SOURCE_ID, "recheck", ("2026-10-05",), "mode", {"last_success_mode": "incrementa1"})]
        cases += [(CRIME_SOURCE_ID, "broad", (), "scope", {"last_success_scope": value})
                  for value in ("x", ["2026-09-01"], {"since": 7, "until": "2026-10-01"}, {"since": "2026-09-01"},
                                {"since": "garbage", "until": "2026-10-01"})]
        cases += [(source, kind, (), "instant", {"last_success_at": value})
                  for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"))
                  for value in ("yesterday", 5, "2026-10-01T02:00:61Z")]
        cases += [(source, kind, (), "run id", {"last_success_run_id": value})
                  for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"))
                  for value in (7, 1.5, True, [], {}, "")]
        for source, kind, dates, label, damage in cases:
            with self.subTest(source=source, kind=kind, field=label, value=repr(list(damage.values())[0])):
                self.tearDown()
                self.setUp()
                key, success = self._claimed_success(source, kind, dates)
                self._mutate_state(lambda state: state[key].update(damage))
                got = self._loaded()[key]
                self.assertTrue(got["operator_review_required"], "the intact latch must survive")
                self.assertEqual(got["latched_fault"]["reason"], "schema_changed")
                self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z", "the cooldown must survive")
                self.assertIsNone(got["last_success_run_id"], "an unreadable claim is no success")
        # The ledger side: a success run whose record cannot be read is no rollback proof either.
        for label, columns in (
            ("record_type number", lambda sig: dict(sig, record_type=7)),
            ("mode junk", lambda sig: dict(sig, mode=7)),
            ("record_type object", lambda sig: dict(sig, record_type={"x": 1})),
        ):
            with self.subTest(source=CRIME_SOURCE_ID, ledger=label):
                self.tearDown()
                self.setUp()
                key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
                self._set_run(success, query_signature=json.dumps(columns(self._signature(CRIME_SOURCE_ID, "broad"))))
                got = self._loaded()[key]
                self.assertTrue(got["operator_review_required"])
                self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z")

    def test_a_well_formed_contradiction_still_proves_a_rollback_after_round_five(self):
        # The converse: evidence that is itself intact keeps its power, so a restored older
        # database still clears what a newer state file anchored. The status/reason pair must be one
        # a writer could have produced, so a flipped status alone is damage and proves nothing.
        key, success = self._claimed_success(CPD_SOURCE_ID, "incremental")
        self._set_run(success, status="partial", reason="budget_reached")
        got = self._loaded()[key]
        self.assertFalse(got["operator_review_required"])
        self.assertIsNone(got["last_attempt_at"])
        self.tearDown()
        self.setUp()
        key, success = self._claimed_success(CPD_SOURCE_ID, "incremental")
        self._set_run(success, status="partial")  # still says overlap_reached: a damaged pair
        got = self._loaded()[key]
        self.assertTrue(got["operator_review_required"])
        self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z")
        self.assertIsNone(got["last_success_run_id"])

    def test_a_damaged_status_reason_pair_latches_as_an_unreadable_outcome(self):
        pairs = (
            ("failed", "access_denied"), ("unavailable", "schema_changed"), ("unavailable", "baseline_invalid"),
            ("failed", None), ("unavailable", None), ("failed", "x"), ("unavailable", "request_failed"),
            ("failed", "source_fault_"), ("unavailable", "traversal_complete"),
        )
        for source, kind, key in ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "incremental", "cpd"),
                                  (CPD_SOURCE_ID, "recheck", "cpd")):
            for status, reason in pairs:
                with self.subTest(source=source, kind=kind, status=status, reason=reason):
                    self.tearDown()
                    self.setUp()
                    self._ledger_run(source, self._signature(source, kind), status, reason,
                                     "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z", pages=1)
                    got = self._recovered_at()[key]
                    self.assertTrue(got["operator_review_required"])
                    self.assertEqual(got["latched_fault"], {"reason": "unreadable_outcome", "at": "2026-10-05T01:00:00Z"})
        # A fault reason on a status that is not a fault is as damaged: the status was lost.
        for status in ("partial", "complete"):
            for reason in ("schema_changed", "access_denied", "baseline_invalid"):
                with self.subTest(status=status, reason=reason):
                    self.tearDown()
                    self.setUp()
                    self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), status, reason,
                                     "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z")
                    self.assertTrue(self._recovered_at()["cpd"]["operator_review_required"])
        # The pairs a writer does produce for a transient fault, and the benign outcomes, stay no latch.
        for source, kind, key, status, reason in (
            (CRIME_SOURCE_ID, "broad", "crimes", "failed", "request_failed"),
            (CPD_SOURCE_ID, "incremental", "cpd", "failed", "source_fault"),
            (CPD_SOURCE_ID, "recheck", "cpd", "partial", "dates_unverified"),
            (CPD_SOURCE_ID, "recheck", "cpd", "partial", "interrupted"),
            (CRIME_SOURCE_ID, "broad", "crimes", "partial", "budget_reached"),
            (CRIME_SOURCE_ID, "broad", "crimes", "complete", "traversal_complete"),
        ):
            with self.subTest(benign=(status, reason)):
                self.tearDown()
                self.setUp()
                self._ledger_run(source, self._signature(source, kind), status, reason,
                                 "2026-10-01T01:00:00Z", "2026-10-05T01:00:00Z")
                self.assertFalse(self._recovered_at()[key]["operator_review_required"])

    def test_wrongly_typed_run_identifiers_keep_the_cooldown_and_never_raise(self):
        for source, kind, key in ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "incremental", "cpd")):
            run_id = self._ledger_run(source, self._signature(source, kind), "partial", "budget_reached",
                                      "2026-10-05T20:00:00Z", "2026-10-05T23:00:00Z")
            for name in ("last_attempt_run_id", "last_success_run_id") + (("date_queue_run_id",) if key == "cpd" else ()):
                for value in (7, 1.5, True, [1], {"id": "bad"}, ["a", ["b"]], ""):
                    with self.subTest(source=key, field=name, value=repr(value)):
                        state = refresh._empty_state()
                        state[key].update(last_attempt_at="2026-10-05T23:00:00Z", last_attempt_run_id=run_id)
                        state[key][name] = value
                        refresh.save_state_atomic(self.db_path, state)
                        got = self._loaded()[key]
                        self.assertEqual(got["last_attempt_at"], "2026-10-05T23:00:00Z")
                        self.assertFalse(refresh.check_source_cadence(
                            got, 1, now_epoch=refresh._parse_utc_timestamp("2026-10-06T00:00:00Z"))["due"])
                        self.assertTrue(got["operator_review_required"])  # an unreadable identifier is damage
                        self.assertEqual(got["latched_fault"]["reason"], "state_damaged")

    def test_deeply_nested_ledger_json_is_unreadable_material_and_never_fatal(self):
        for column in ("query_signature", "cursor"):
            with self.subTest(column=column, entry="lost state"):
                self.tearDown()
                self.setUp()
                run_id = self._fault_run(CPD_SOURCE_ID, "recheck")
                self._set_run(run_id, **{column: self.DEEP_JSON})
                got = self._recovered_at()
                self.assertTrue(got["cpd"]["operator_review_required"])
                self.assertEqual(got["cpd"]["last_attempt_at"], "2026-10-05T01:00:00Z")
                self.assertTrue(got["maintenance_pending"])
            with self.subTest(column=column, entry="present state"):
                self.tearDown()
                self.setUp()
                key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))
                self._set_run(success, **{column: self.DEEP_JSON})
                got = self._loaded()[key]
                self.assertTrue(got["operator_review_required"])
                self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z")
                self.assertIsNone(got["last_success_run_id"])
        with self.subTest(column="cursor", entry="date history"):
            self.tearDown()
            self.setUp()
            run_id = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "complete", "no_results",
                                      "2026-10-05T01:00:00Z", "2026-10-05T01:05:00Z")
            self._set_run(run_id, cursor=self.DEEP_JSON)
            state = refresh._empty_state()
            state["cpd"]["date_queue_history"] = {"2026-10-05": {
                "attempts": 1, "last_attempt_at": "2026-10-05T01:00:00Z", "last_status": "verified", "last_run_id": run_id}}
            refresh.save_state_atomic(self.db_path, state)
            self.assertEqual(self._loaded()["cpd"]["date_queue_history"], {})

    def test_a_value_too_deep_to_copy_is_damage_not_an_empty_value(self):
        # A container that parses but cannot be copied must not read as the empty value a NULL is.
        state = refresh._empty_state()
        state["crimes"].update(operator_review_required=True, last_attempt_at="2026-10-05T01:00:00Z",
                               latched_fault={"reason": "access_denied", "at": "2026-10-05T01:00:00Z"})
        state["cpd"].update(last_attempt_at="2026-10-05T01:00:00Z")
        state["maintenance_pending"] = True
        refresh.save_state_atomic(self.db_path, state)
        real_dumps = json.dumps

        def cannot_copy(value, *args, **kwargs):
            if isinstance(value, (list, dict)):
                raise RecursionError("maximum recursion depth exceeded")
            return real_dumps(value, *args, **kwargs)

        raw = refresh.load_raw_state(self.db_path)  # read (and its digest checked) before the copy is broken
        with mock.patch.object(refresh.json, "dumps", side_effect=cannot_copy):
            clean, damage, meta_bad = refresh._validate_state(raw)
        self.assertEqual(damage, {"shared": False, "crimes": True, "cpd": True})  # the latched fault and the containers
        self.assertTrue(clean["crimes"]["operator_review_required"])
        self.assertIsNone(clean["crimes"]["latched_fault"])
        self.assertEqual(clean["crimes"]["last_attempt_at"], "2026-10-05T01:00:00Z")  # a scalar copies fine
        conn_ro = refresh._open_readonly_snapshot(self.db_path)
        try:
            with mock.patch.object(refresh.json, "dumps", side_effect=cannot_copy):
                loaded = refresh.reconcile_state_with_db(conn_ro, raw)
        finally:
            conn_ro.close()
        self.assertTrue(loaded["crimes"]["operator_review_required"])
        self.assertTrue(loaded["cpd"]["operator_review_required"])
        self.assertTrue(loaded["maintenance_pending"])

    def test_a_reset_marker_that_is_not_a_plain_count_retires_nothing(self):
        # ``int`` reads " 1 ", "+1", "01" and an Arabic-Indic digit as the rowid 1 and would retire the
        # claimed success run on it, clearing a latch and an anchor on the word of a damaged marker.
        for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"), (CPD_SOURCE_ID, "recheck")):
            for marker in (" 1 ", "+1", "01", "\u0661", "1_0", "1.0", "1e0", "", "-1", "0x1", "999999"):
                with self.subTest(source=source, kind=kind, marker=marker):
                    self.tearDown()
                    self.setUp()
                    key, success = self._claimed_success(source, kind)
                    self._retire_through(source, marker)
                    got = self._loaded()[key]
                    self.assertTrue(got["operator_review_required"])
                    self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z")
                    self.assertIsNone(got["last_success_run_id"])  # no success can be shown without the reset
                    # And a lost state does not discount a run on it either.
                    os.unlink(refresh.state_path(self.db_path))
                    self.assertTrue(self._recovered_at()[key]["operator_review_required"])
        # A plain count still retires: the rowid of the success run is 1, and the marker says so.
        self.tearDown()
        self.setUp()
        key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
        self._retire_through(CRIME_SOURCE_ID, "2")
        got = self._loaded()[key]
        self.assertFalse(got["operator_review_required"])
        self.assertIsNone(got["last_attempt_at"])

    def test_an_unreadable_finish_time_cannot_corroborate_a_success(self):
        for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"), (CPD_SOURCE_ID, "recheck")):
            for value in ("garbage", b"x", "2026-10-01T02:00:61Z", "2099-01-01T00:00:00Z", "2026-10-01 02:00:00",
                          "2026-10-01T02:00:00+00:00", 5, 1.5):
                with self.subTest(source=source, kind=kind, finish=repr(value)):
                    self.tearDown()
                    self.setUp()
                    key, success = self._claimed_success(source, kind)
                    self._set_run(success, finished_at=value)
                    got = self._loaded()[key]
                    self.assertIsNone(got["last_success_at"])
                    self.assertIsNone(got["last_success_run_id"])
                    self.assertTrue(got["operator_review_required"])
                    self.assertEqual(got["last_attempt_at"], "2026-10-02T02:00:00Z")

    # --- Round 5: a seeded, bounded fuzz of the one rule ---------------------------------------
    #
    # Healthy baselines with safeguards worth losing (a latch, owed maintenance, an attempt anchor, a
    # success marker) are damaged in the state file and in the ledger, one field at a time and several
    # at once, with values that are invalid by construction for the field they land in: the wrong type,
    # NULL where NULL is not a value, out-of-range numbers, malformed or future instants, unknown enums,
    # damaged status/reason pairs, unhashable identifiers, oversized or absurdly nested JSON. Whatever
    # is damaged, loading must not raise, and no safeguard the baseline had may be dropped. Not drawn
    # (each is a *valid* value, which no reading can tell from an honest one): a well-formed run id
    # that is in no ledger, a status flipped to another one beside a reason a writer produces for it,
    # an empty object for a whole source, and flipping the maintenance flag. Those are the rollback and
    # operator-clear paths that the dedicated tests above pin down.

    FUZZ_SEED = 0x5AFE5
    FUZZ_NOW = "2026-10-06T00:00:00Z"
    FUZZ_DEEP = "@@deep@@"

    def _fuzz_baselines(self):
        """Name -> (database bytes, state file text or None): healthy inputs a refresh would have left."""
        baselines = {}

        def keep(name, with_state=True):
            self._to_rollback_mode()
            with open(self.db_path, "rb") as handle:
                data = handle.read()
            path = refresh.state_path(self.db_path)
            text = None
            if with_state and os.path.exists(path):
                with open(path, "r", encoding="utf-8") as handle:
                    text = handle.read()
            baselines[name] = (data, text)

        def fresh():
            self.tearDown()
            self.setUp()

        def owe(**top):
            self._mutate_state(lambda state: state.update(maintenance_pending=True, **top))

        fresh()
        self._claimed_success(CRIME_SOURCE_ID, "broad")
        owe(last_attempt_at="2026-10-02T02:00:00Z")
        keep("crimes success then fault")
        fresh()
        self._claimed_success(CPD_SOURCE_ID, "incremental")
        owe(last_attempt_at="2026-10-02T02:00:00Z")
        keep("incremental success then fault")
        fresh()
        key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05", "2026-10-04"))

        def with_queue(state):
            state["maintenance_pending"] = True
            state["last_attempt_at"] = "2026-10-02T02:00:00Z"
            state["cpd"]["date_queue_run_id"] = success
            state["cpd"]["date_queue"] = ["2026-10-04"]
            state["cpd"]["last_attempt_dates"] = ["2026-10-05"]
            state["cpd"]["last_attempt_mode"] = "recheck"
            state["cpd"]["date_queue_history"] = {"2026-10-05": {
                "attempts": 1, "last_attempt_at": "2026-10-01T01:00:00Z", "last_status": "verified",
                "last_run_id": success}}

        self._mutate_state(with_queue)
        keep("recheck success then fault, queue and history")
        fresh()
        crimes_run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "partial",
                                      "budget_reached", "2026-10-05T20:00:00Z", "2026-10-05T23:00:00Z", pages=1)
        cpd_run = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial",
                                   "budget_reached", "2026-10-05T20:00:00Z", "2026-10-05T23:30:00Z", pages=1)
        state = refresh._empty_state()
        state.update(maintenance_pending=True, last_attempt_at="2026-10-05T23:30:00Z")
        state["crimes"].update(last_attempt_at="2026-10-05T23:00:00Z", last_attempt_run_id=crimes_run,
                               operator_review_required=True,
                               latched_fault={"reason": "access_denied", "at": "2026-10-05T23:00:00Z"})
        state["cpd"].update(last_attempt_at="2026-10-05T23:30:00Z", last_attempt_run_id=cpd_run,
                            operator_review_required=True,
                            latched_fault={"reason": "schema_changed", "at": "2026-10-05T23:30:00Z"})
        refresh.save_state_atomic(self.db_path, state)
        keep("latches only the state holds, partial runs")
        fresh()
        refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=True,
                                                     last_attempt_at="2026-10-05T00:00:00Z"))
        keep("maintenance debt with no run")
        fresh()
        self._fault_run(CRIME_SOURCE_ID, "broad")
        self._fault_run(CPD_SOURCE_ID, "incremental")
        keep("lost state, faults in the ledger", with_state=False)
        fresh()
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "failed", "schema_changed",
                         "2026-10-04T01:00:00Z", "2026-10-05T01:00:00Z", pages=1)
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial", "budget_reached",
                         "2026-10-03T01:00:00Z", "2026-10-05T01:00:00Z")  # ties for latest activity
        keep("lost state, tied runs", with_state=False)
        return baselines

    def _fuzz_pools(self):
        deep, big = self.FUZZ_DEEP, "x" * 100000
        bad_bool = [None, 0, 1, "true", "", [], {}, 1.5, [True], deep]
        bad_instant = ["", "garbage", "2026-10-05T01:00:61Z", "2026-10-05 01:00:00", "2026-10-05T01:00:00+00:00",
                       "2026-10-05t01:00:00z", "0000-00-00T00:00:00Z", 5, 1.5, True, [], {}, [1], deep, big,
                       float("inf")]
        any_instant = bad_instant + [None, "2099-01-01T00:00:00Z", "2020-01-01T00:00:00Z"]
        bad_id = [7, 1.5, True, [], [1], {}, {"id": "x"}, "", "garbage", "run-1",
                  "ABCDEF00-0000-4000-8000-000000000000", ["a", ["b"]], deep]
        any_id = bad_id + [None]
        bad_fault = ["schema_changed", 5, True, [], ["x"], {"reason": 5}, {"reason": "x"}, {"reason": None},
                     {"reason": "schema_changed", "at": "garbage"}, {"reason": "schema_changed", "at": 5},
                     {"at": "2026-10-05T01:00:00Z"}, deep]
        any_fault = bad_fault + [None, {"reason": "access_denied", "at": "2026-10-05T01:00:00Z"},
                                 {"reason": "baseline_invalid", "at": None}]
        bad_mode = [7, False, [], {}, "", "incrementa1", "RECHECK", deep]
        any_mode = bad_mode + [None, "recheck", "incremental"]
        bad_dates = ["2026-10-05", {}, [5], ["x"], ["2026-13-45"], [None], ["2026-10-5"], [["2026-10-05"]], deep]
        any_dates = bad_dates + [[], ["2026-10-04"]]
        bad_crime_scope = ["x", [], 5, {"since": 7, "until": "2026-10-01"}, {"since": "2026-09-01"},
                           {"since": "garbage", "until": "2026-10-01"}, {"since": None, "until": None}, deep]
        any_crime_scope = bad_crime_scope + [None, {"since": "2026-09-01", "until": "2026-10-01"}]
        containers = [None, 5, "x", [], {}, [1, [2]], {"2026-10-05": 5}, {"x": {"y": []}}, ["2026-10-05", 5],
                      {"sources": 5}, deep]
        whole = [None, 5, "x", [], [1], True, deep]
        return {
            "bad": {
                "maintenance_pending": bad_bool,
                "operator_review_required": bad_bool,
                "latched_fault": bad_fault,
                "instant": bad_instant,
                "run_id": bad_id,
                "mode": bad_mode,
                "dates": bad_dates,
                "crime_scope": bad_crime_scope,
            },
            "any": {
                "maintenance_pending": bad_bool,
                "operator_review_required": bad_bool,
                "latched_fault": any_fault,
                "instant": any_instant,
                "run_id": any_id,
                "mode": any_mode,
                "dates": any_dates,
                "crime_scope": any_crime_scope,
            },
            "containers": containers,
            "whole": whole,
        }

    def _fuzz_state_targets(self):
        """(path, pool name) of every state field the draw may damage."""
        pools = self._fuzz_pools()
        any_, containers = pools["any"], pools["containers"]
        targets = [(("maintenance_pending",), any_["maintenance_pending"])]
        targets += [((name,), any_["instant"]) for name in ("last_attempt_at", "last_success_at", "last_check_at")]
        targets += [((name,), containers) for name in ("last_attempt_scope", "last_success_scope", "last_check_scope")]
        for source in ("crimes", "cpd"):
            targets += [((source,), pools["whole"]),
                        ((source, "operator_review_required"), any_["operator_review_required"]),
                        ((source, "latched_fault"), any_["latched_fault"]),
                        ((source, "last_attempt_run_id"), any_["run_id"]),
                        ((source, "last_success_run_id"), any_["run_id"]),
                        ((source, "last_check_scope"), containers)]
            targets += [((source, name), any_["instant"]) for name in ("last_attempt_at", "last_success_at", "last_check_at")]
        targets += [(("crimes", "last_success_scope"), any_["crime_scope"]),
                    (("crimes", "last_attempt_scope"), containers),
                    (("cpd", "last_success_dates"), any_["dates"]),
                    (("cpd", "last_success_mode"), any_["mode"]),
                    (("cpd", "last_attempt_mode"), any_["mode"]),
                    (("cpd", "last_attempt_dates"), containers),
                    (("cpd", "date_queue"), containers),
                    (("cpd", "date_queue_history"), containers),
                    (("cpd", "date_queue_run_id"), any_["run_id"])]
        return targets

    def _fuzz_ledger_targets(self):
        deep, big = self.FUZZ_DEEP, "x" * 100000
        bad_instant = ["", "garbage", 5, b"x", "2026-10-05T01:00:61Z", "2099-01-01T00:00:00Z", "2026-10-05 01:00:00", deep]
        counters = [-1, 0.5, "x", b"x", float("inf"), "", "1"]
        signatures = ["", "garbage", "[]", "null", "5", '"x"', "{}", '{"mode": 7}', '{"record_type": {"x": 1}}', b"\xff", deep]
        cursors = [None, "", "garbage", "[]", "5", b"\xff", '{"dates": 5}', '{"dates": {"2026-10-05": 5}}',
                   '{"dates": {"2026-10-05": {"status": 5}}}', '{"dates": {"2026-10-05": {"interrupted": "x"}}}', deep, big]
        return [
            ("status", ["garbage", "", "COMPLETE", 5, b"x"]),
            ("reason", [None, "garbage", "", 5, 1.5, b"\xff", "schema_changed", "access_denied", "baseline_invalid",
                        "traversal_complete", "overlap_reached", big]),
            ("started_at", bad_instant),
            ("heartbeat_at", bad_instant),
            ("finished_at", bad_instant + [None]),
            ("pages_committed", counters),
            ("rows_seen", counters),
            ("rows_written", counters),
            ("query_signature", signatures),
            ("cursor", cursors),
            ("requested_from", [None, "garbage", 5]),
            ("schema_version", [None, "x", 5]),
        ]

    def _fuzz_apply(self, baseline, state_edits, ledger_edits, marker_edits):
        """Writes the baseline into the fixture's database and state file, then applies the damage."""
        data, text = baseline
        with open(self.db_path, "wb") as handle:
            handle.write(data)
        path = refresh.state_path(self.db_path)
        state = {}
        if text is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            state = json.loads(text)
            for target, value in state_edits:
                holder = state
                for part in target[:-1]:
                    holder = holder[part]
                    if not isinstance(holder, dict):
                        break
                else:
                    holder[target[-1]] = value
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(state).replace(json.dumps(self.FUZZ_DEEP), self.DEEP_JSON))
        # The ledger edits follow. ``state`` is what the file now says (a deep value shows as its sentinel,
        # which is as unreadable as the real thing), for the invariants to compare against.
        if ledger_edits or marker_edits:
            conn = sqlite3.connect(self.db_path)
            try:
                conn.execute("PRAGMA ignore_check_constraints = ON")
                for run_ordinal, column, value in ledger_edits:
                    if value == self.FUZZ_DEEP:
                        value = self.DEEP_JSON
                    ids = [row[0] for row in conn.execute("SELECT id FROM import_runs ORDER BY rowid")]
                    if run_ordinal < len(ids):
                        try:
                            conn.execute("UPDATE import_runs SET {} = ? WHERE id = ?".format(column), (value, ids[run_ordinal]))
                        except sqlite3.IntegrityError:
                            pass  # a NOT NULL column cannot hold NULL: not a state a database can be in
                for source, value in marker_edits:
                    conn.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
                                 (db.RESET_KEY_PREFIX + source, value))
                conn.commit()
            finally:
                conn.close()
        return state

    def _fuzz_read(self):
        conn = sqlite3.connect("file:{}?mode=ro".format(self.db_path), uri=True)
        conn.row_factory = sqlite3.Row
        try:
            return refresh._load_state(conn, self.db_path, now_epoch=refresh._parse_utc_timestamp(self.FUZZ_NOW))
        finally:
            conn.close()

    def _fuzz_expect(self, base, got, state_view, label, problems, present):
        """The invariants: nothing raised (the caller), no safeguard of the baseline dropped, no success inferred."""
        now = refresh._parse_utc_timestamp(self.FUZZ_NOW)
        try:
            refresh.check_cadence(got, 1, "both", now_epoch=now)
            refresh._maintenance_owed(got, 1, now)
        except Exception as error:  # noqa: BLE001
            problems.append("{}: cadence over the loaded state raised {}: {}".format(label, type(error).__name__, error))
            return
        for key in ("crimes", "cpd"):
            if base[key]["operator_review_required"] and not got[key]["operator_review_required"]:
                problems.append("{}: dropped the {} latch".format(label, key))
            fault = got[key]["latched_fault"]
            if fault is not None and not (isinstance(fault, dict) and fault.get("reason") in refresh._LATCH_REASONS):
                problems.append("{}: {} latch with an unreadable fault: {!r}".format(label, key, fault))
            if present:
                floor = refresh._parse_utc_timestamp((state_view.get(key) or {}).get("last_attempt_at")) \
                    if isinstance(state_view.get(key), dict) else None
                have = refresh._parse_utc_timestamp(got[key]["last_attempt_at"])
                if floor is not None and (have is None or have < floor):
                    problems.append("{}: {} attempt anchor moved earlier ({!r} < {!r})".format(
                        label, key, got[key]["last_attempt_at"], (state_view.get(key) or {}).get("last_attempt_at")))
            claimed = (state_view.get(key) or {}).get("last_success_at") if present and isinstance(state_view.get(key), dict) else None
            if got[key]["last_success_at"] is not None and got[key]["last_success_at"] != claimed:
                problems.append("{}: {} success inferred: {!r}".format(label, key, got[key]["last_success_at"]))
            if not present and (got[key]["last_success_at"] or got[key]["last_success_run_id"]):
                problems.append("{}: {} success inferred from the ledger".format(label, key))
        if base["maintenance_pending"] and not got["maintenance_pending"]:
            problems.append("{}: dropped owed maintenance".format(label))
        floor = refresh._parse_utc_timestamp(state_view.get("last_attempt_at")) if present else None
        have = refresh._parse_utc_timestamp(got["last_attempt_at"])
        if floor is not None and got["maintenance_pending"] and (have is None or have < floor):
            problems.append("{}: shared attempt anchor moved earlier".format(label))

    def test_fuzzed_damage_never_weakens_a_safeguard(self):
        """Seeded and bounded: 8 healthy baselines (6 with a state file); per baseline every state field gets 4
        draws from its pool, every ledger column of up to 3 runs gets 3, each of 13 reset markers is tried for
        each source, and 90 random combinations of 2-4 of those are applied together; then 4 draws per ledger
        column with the state file lost, and 9 unusable state files. A few thousand loads, a couple of seconds."""
        rng = random.Random(self.FUZZ_SEED)
        baselines = self._fuzz_baselines()
        state_targets = self._fuzz_state_targets()
        ledger_targets = self._fuzz_ledger_targets()
        problems = []
        counts = {"single": 0, "multi": 0, "ledger only": 0, "file": 0}

        def draw_state(per_field):
            drawn = []
            for target, pool in state_targets:
                for value in rng.sample(pool, min(per_field, len(pool))):
                    drawn.append((target, value))
            return drawn

        def draw_ledger(per_field, runs):
            return [(run, column, value) for run in range(runs) for column, pool in ledger_targets
                    for value in rng.sample(pool, min(per_field, len(pool)))]

        # Reset markers: none is a plain count. ``int`` would read " 1 ", "+1", "01", "1_0" and an Arabic-Indic
        # digit as boundaries and retire real runs on them.
        markers = ["abc", "1.5", " 1 ", "+1", "01", "1_0", "999999", "-1", "", "0x10", "\u0661", "\u0663", "1e3"]

        def describe(group):
            return [(kind, repr(edit)[:70]) for kind, edit in group]

        for name, baseline in baselines.items():
            present = baseline[1] is not None
            self._fuzz_apply(baseline, [], [], [])
            base = self._fuzz_read()
            self.assertTrue(
                not present or base["maintenance_pending"] or any(base[k]["operator_review_required"] for k in ("crimes", "cpd")),
                name)
            singles = []
            if present:
                singles += [("state", edit) for edit in draw_state(4)]
            singles += [("ledger", edit) for edit in draw_ledger(3, 3)]
            singles += [("marker", (source, marker)) for source in (CRIME_SOURCE_ID, CPD_SOURCE_ID) for marker in markers]
            groups = [("single", [one]) for one in singles]
            groups += [("multi", rng.sample(singles, rng.randint(2, 4))) for _ in range(90)]
            for kind, group in groups:
                label = "{} / {} / {}".format(name, kind, describe(group))
                view = self._fuzz_apply(
                    baseline,
                    [edit for what, edit in group if what == "state"],
                    [edit for what, edit in group if what == "ledger"],
                    [edit for what, edit in group if what == "marker"],
                )
                try:
                    got = self._fuzz_read()
                except BaseException as error:  # noqa: BLE001
                    problems.append("{}: raised {}: {}".format(label, type(error).__name__, str(error)[:100]))
                    continue
                counts[kind] += 1
                self._fuzz_expect(base, got, view, label, problems, present)
        # The same damage to the ledger alone, with the state file lost.
        for name, baseline in baselines.items():
            lost = (baseline[0], None)
            self._fuzz_apply(lost, [], [], [])
            base = self._fuzz_read()
            for edit in draw_ledger(4, 3) + [(0, "status", "garbage")]:
                self._fuzz_apply(lost, [], [edit], [])
                label = "{} / ledger only / {}".format(name, edit[:2])
                try:
                    got = self._fuzz_read()
                except BaseException as error:  # noqa: BLE001
                    problems.append("{}: raised {}: {}".format(label, type(error).__name__, str(error)[:100]))
                    continue
                counts["ledger only"] += 1
                self._fuzz_expect(base, got, {}, label, problems, False)
        # A state file that cannot be used is damaged (Gate A), whatever way it cannot be used: not JSON, not an
        # object, another version, too deep to parse, too big to read. Every source is then latched.
        first = next(iter(baselines.values()))
        version = refresh.STATE_VERSION
        texts = ["", "{", "[]", "null", "\ufffd\x00", '{"version": "refresh-state/99"}',
                 '{"crimes": ' + self.DEEP_JSON + "}",
                 '{"version": "%s", "cpd": %s}' % (version, self.DEEP_JSON),
                 '{"version": "%s", "note": "%s"}' % (version, "x" * (17 * 1024 * 1024))]
        for text in texts:
            self._fuzz_apply((first[0], None), [], [], [])
            with open(refresh.state_path(self.db_path), "w", encoding="utf-8") as handle:
                handle.write(text)
            got = self._fuzz_read()
            counts["file"] += 1
            for key in ("crimes", "cpd"):
                self.assertTrue(got[key]["operator_review_required"], (key, text[:40]))
                self.assertEqual(got[key]["latched_fault"]["reason"], refresh._STATE_DAMAGED)
            self.assertTrue(got["maintenance_pending"])
        total = sum(counts.values())
        self.assertGreater(total, 1500, counts)
        self.assertEqual(problems, [], "\n".join(problems[:25]) + "\n{} problems in {} cases {}".format(len(problems), total, counts))

    # --- Round 5: containment, the operator override, and healthy behaviour unchanged ---------------

    def _contained_baseline(self):
        self.tearDown()
        self.setUp()
        self._claimed_success(CPD_SOURCE_ID, "incremental")
        self._mutate_state(lambda state: state.update(maintenance_pending=False, last_attempt_at="2026-10-03T00:00:00Z"))

    def test_any_exception_while_reading_state_yields_the_most_conservative_state(self):
        # State load, reconciliation and ledger recovery are contained: whatever raises while the ledger
        # is read for them is the ledger latch on both sources (the verdict Gate B gives, which --force
        # does not clear), never a crash, and the answer is the most conservative one. Only the last-resort
        # builder failing as well (the same read failing every time) leaves the loader, visibly.
        errors = (RecursionError("deep"), TypeError("unhashable type: 'list'"), ValueError("bad"),
                  OverflowError("too big"), MemoryError(), sqlite3.DatabaseError("malformed"),
                  KeyError("x"), AttributeError("x"))

        def once(error, original):
            calls = []

            def call(*args, **kwargs):
                calls.append(1)
                if len(calls) == 1:
                    raise error
                return original(*args, **kwargs)

            return call

        for error in errors:
            name = type(error).__name__
            with self.subTest(error=name, stage="reconciliation"):
                self._contained_baseline()
                with mock.patch.object(refresh, "_reconcile", side_effect=error):
                    got = self._loaded()
                for source in ("crimes", "cpd"):
                    self.assertTrue(got[source]["operator_review_required"])
                    self.assertEqual(got[source]["latched_fault"]["reason"], "ledger_damaged")
                    self.assertIsNone(got[source]["last_success_at"])
                    self.assertIsNone(got[source]["last_success_run_id"])
                self.assertTrue(got["maintenance_pending"])
                # The latest READABLE instant of the state and of the ledger, never earlier than any of them.
                self.assertEqual(got["cpd"]["last_attempt_at"], "2026-10-02T02:00:00Z")
                self.assertEqual(got["cpd"]["latched_fault"]["at"], "2026-10-02T02:00:00Z")
                self.assertEqual(got["last_attempt_at"], "2026-10-03T00:00:00Z")
            with self.subTest(error=name, stage="ledger recovery"):
                self._contained_baseline()
                os.unlink(refresh.state_path(self.db_path))
                with mock.patch.object(refresh, "_ledger_source", side_effect=once(error, refresh._ledger_source)):
                    got = self._loaded()
                self.assertEqual(got["crimes"]["latched_fault"], {"reason": "ledger_damaged", "at": None})
                self.assertEqual(got["cpd"]["latched_fault"], {"reason": "ledger_damaged", "at": "2026-10-02T02:00:00Z"})
                self.assertEqual(got["cpd"]["last_attempt_at"], "2026-10-02T02:00:00Z")  # the ledger still anchors
                self.assertTrue(got["maintenance_pending"])
            with self.subTest(error=name, stage="ledger recovery, every read failing"):
                self._contained_baseline()
                os.unlink(refresh.state_path(self.db_path))
                with mock.patch.object(refresh, "_ledger_source", side_effect=error):
                    with self.assertRaises(type(error)):
                        self._loaded()  # rather than a state with no anchor the ledger could have given
            with self.subTest(error=name, stage="state read"):
                # Gate A's verdict is a function of the file's bytes: a failure while it judges the file is
                # no verdict on it (a ``state_damaged`` latch the next reading of the same bytes would not
                # give), so it leaves the loader as itself, with the file as it was.
                self._contained_baseline()
                with open(refresh.state_path(self.db_path), "rb") as handle:
                    before = handle.read()
                with mock.patch.object(refresh, "_classify_state_file", side_effect=error):
                    with self.assertRaises(type(error)) as caught:
                        self._loaded()
                self.assertIs(caught.exception, error)
                with open(refresh.state_path(self.db_path), "rb") as handle:
                    self.assertEqual(handle.read(), before)

    def test_a_refresh_and_a_dry_run_survive_a_ledger_that_cannot_be_reconciled_and_report_the_latch(self):
        # Reconciliation reads the ledger. Whatever it raises is ledger damage (Gate B's containment):
        # both sources are blocked with the ledger_damaged latch, no request is made, and the live run
        # saves the latch (and owes the maintenance) before it reports; a dry run reports and saves nothing.
        clock = FakeClock()
        now = refresh._parse_utc_timestamp("2026-10-06T00:00:00Z")
        options = dict(db_path=self.db_path, sources="both", now_fn=clock.now, sleep_fn=clock.sleep,
                       wall_now_fn=lambda: now, backup_runner=lambda *a: None)
        silent = FakeOpener(lambda *a: self.fail("no request may be made for a latched source"))
        refresh.save_state_atomic(self.db_path, refresh._empty_state())  # a file to read, so reconciliation runs
        with open(refresh.state_path(self.db_path), "rb") as handle:
            before = handle.read()
        with mock.patch.object(refresh, "_reconcile", side_effect=RecursionError("deep")):
            plan = refresh.run_refresh(dry_run=True, opener=silent, **options)
            self.assertEqual((plan["status"], plan["reason"], plan["blocked"]), ("blocked", "ledger_damaged", True))
            for source in ("crimes", "cpd"):
                cadence = plan["cadence"][source + "_cadence"]
                self.assertFalse(cadence["due"])
                self.assertEqual(cadence["reason"], "operator_review_required")
                self.assertEqual(cadence["latched_fault"]["reason"], "ledger_damaged")
            self.assertTrue(plan["maintenance_pending"])
            self.assertFalse(plan["writes_performed"])
            with open(refresh.state_path(self.db_path), "rb") as handle:
                self.assertEqual(handle.read(), before)  # a dry run saves nothing
            live = refresh.run_refresh(opener=silent, **options)
        self.assertEqual((live["status"], live["reason"], live["blocked"]), ("failed", "ledger_damaged", True))
        self.assertEqual(silent.calls, [])
        saved = refresh.load_raw_state(self.db_path)
        for source in ("crimes", "cpd"):
            self.assertTrue(saved[source]["operator_review_required"])
            self.assertEqual(saved[source]["latched_fault"]["reason"], "ledger_damaged")
        self.assertTrue(saved["maintenance_pending"])  # owed, and not run over a ledger that cannot be read
        self.assertIsNone(saved["last_success_at"])

    def test_a_refresh_and_a_dry_run_survive_every_kind_of_damaged_state_file(self):
        # End to end: whatever the file holds, a dry run reports the latch, a live tick makes no request,
        # runs the maintenance the damage may be hiding, and leaves a healthy latched file behind.
        now = refresh._parse_utc_timestamp("2026-10-06T00:00:00Z")
        version = refresh.STATE_VERSION
        deep = self.DEEP_JSON

        def edit(**top):
            return json.dumps(dict(refresh._empty_state(), **top))

        def scoped(source, **fields):
            state = refresh._empty_state()
            state[source].update(fields)
            return json.dumps(state)

        # file -> the sources whose latch it must cause. The other source of a file that damages only one
        # is as due as ever, so only the damaged one is requested live.
        files = {
            "maintenance flag null": (edit(maintenance_pending=None), "both"),
            "shared attempt garbage": (edit(last_attempt_at="garbage"), "both"),
            "crimes latch text": (scoped("crimes", operator_review_required="yes"), "crimes"),
            "crimes not a mapping": (edit(crimes=[1]), "crimes"),
            "cpd attempt id list": (scoped("cpd", last_attempt_run_id=["x"]), "cpd"),
            "cpd success mode junk": (scoped("cpd", last_success_mode=7), "cpd"),
            "cpd queue id object": (scoped("cpd", date_queue_run_id={"id": 1}), "cpd"),
            "fault not a mapping": (scoped("cpd", operator_review_required=True, latched_fault="schema_changed"), "cpd"),
            "deep value": ('{"version": "%s", "cpd": {"last_check_scope": %s}}' % (version, deep), "both"),
            "too deep to parse at the top": ('{"crimes": %s}' % deep, "both"),
            "too large": ('{"version": "%s", "note": "%s"}' % (version, "x" * (17 * 1024 * 1024)), "both"),
        }
        for label, (text, sources) in files.items():
            with self.subTest(file=label):
                self.tearDown()
                self.setUp()
                with open(refresh.state_path(self.db_path), "w", encoding="utf-8") as handle:
                    handle.write(text)
                clock = FakeClock()
                silent = FakeOpener(lambda *a: self.fail("no request may be made for a latched source"))
                options = dict(db_path=self.db_path, sources=sources, now_fn=clock.now, sleep_fn=clock.sleep,
                               wall_now_fn=lambda: now, backup_runner=lambda *a: None, opener=silent)
                requested = ("crimes", "cpd") if sources == "both" else (sources,)
                plan = refresh.run_refresh(dry_run=True, **options)
                for source in requested:
                    cadence = plan["cadence"][source + "_cadence"]
                    self.assertFalse(cadence["due"])
                    self.assertEqual(cadence["reason"], "operator_review_required")
                    self.assertIn(cadence["latched_fault"]["reason"], refresh._LATCH_REASONS)
                self.assertTrue(plan["maintenance_pending"])
                self._to_rollback_mode()
                live = refresh.run_refresh(**options)
                self.assertEqual((live["status"], live["reason"]), ("skipped", "not_due"))
                self.assertEqual(silent.calls, [])
                saved = refresh._read_state_file(self.db_path)
                self.assertIsNotNone(saved, "the damaged file was replaced by a readable one")
                for source in requested:
                    self.assertTrue(saved[source]["operator_review_required"])
                self.assertFalse(saved["maintenance_pending"])  # the owed maintenance ran and passed
                self._to_rollback_mode()
                again = refresh.run_refresh(dry_run=True, **options)
                self.assertEqual(again["cadence"][requested[0] + "_cadence"]["reason"], "operator_review_required")
                self.assertFalse(again["maintenance_pending"])

    def test_the_operator_override_clears_a_state_damaged_latch_like_any_other(self):
        now = refresh._parse_utc_timestamp("2026-10-06T00:00:00Z")
        crimes_calls = []

        def responder(url, timeout, call_num):
            crimes_calls.append(url)
            return FakeHandle(_make_crime_schema_json() if "api/views" in url else "[]")

        def run(**extra):
            self._to_rollback_mode()  # an earlier live run leaves WAL behind, which the preflight refuses without sidecars
            clock = FakeClock()
            return refresh.run_refresh(db_path=self.db_path, sources="crimes", now_fn=clock.now, sleep_fn=clock.sleep,
                                       wall_now_fn=lambda: now, backup_runner=lambda *a: None,
                                       opener=FakeOpener(responder), **extra)

        refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending="unreadable"))
        unforced = run()  # control: the latch holds, and no request is made
        self.assertEqual(crimes_calls, [])
        self.assertEqual(unforced["status"], "skipped")
        self.assertEqual(refresh.load_raw_state(self.db_path)["crimes"]["latched_fault"]["reason"], "state_damaged")
        forced = run(force=True)
        self.assertEqual(forced["status"], "complete")
        self.assertGreater(len(crimes_calls), 0)
        saved = refresh.load_raw_state(self.db_path)
        for source in ("crimes", "cpd"):
            self.assertFalse(saved[source]["operator_review_required"])
            self.assertIsNone(saved[source]["latched_fault"])
        self.assertFalse(saved["maintenance_pending"])
        self.assertIsNotNone(saved["crimes"]["last_success_at"])
        # And the state it left is healthy: the next load is no longer damaged.
        self._to_rollback_mode()
        self.assertFalse(self._loaded()["crimes"]["operator_review_required"])

    # What the safeguards say about states a healthy refresh leaves behind. Every scenario here is
    # well formed, so this is what round 5 must not change: the golden below was recorded from the code
    # as it stood before round 5 (the unstaged round 4), and each entry is
    #   [[review, fault, attempt, success, success run, attempt run, check] x (crimes, cpd),
    #    pending, shared attempt, shared success, due daily (crimes, cpd), due 72h (crimes, cpd), maintenance due].

    def _project(self, state, now):
        def source(scope):
            fault = scope["latched_fault"] or {}
            return [int(bool(scope["operator_review_required"])), fault.get("reason"), scope["last_attempt_at"],
                    scope["last_success_at"], int(bool(scope["last_success_run_id"])),
                    int(bool(scope["last_attempt_run_id"])), scope["last_check_at"]]

        daily = refresh.check_cadence(state, 1, "both", now_epoch=now)
        triple = refresh.check_cadence(state, 3, "both", now_epoch=now)
        return [source(state["crimes"]), source(state["cpd"]), int(bool(state["maintenance_pending"])),
                state["last_attempt_at"], state["last_success_at"],
                int(daily["crimes_cadence"]["due"]), int(daily["cpd_cadence"]["due"]),
                int(triple["crimes_cadence"]["due"]), int(triple["cpd_cadence"]["due"]),
                int(refresh._maintenance_owed(state, 1, now))]

    def _healthy_parity_observations(self):
        now_text = "2026-10-06T12:00:00Z"
        now = refresh._parse_utc_timestamp(now_text)
        seen = {}

        def fresh():
            self.tearDown()
            self.setUp()

        def read(name, lost=False):
            if lost:
                path = refresh.state_path(self.db_path)
                if os.path.exists(path):
                    os.unlink(path)
            seen[name] = self._project(self._loaded(now_text), now)

        fresh()
        read("fresh database")
        done = {"broad": "traversal_complete", "incremental": "overlap_reached", "recheck": "no_results",
                "historical": "traversal_complete"}
        for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"), (CPD_SOURCE_ID, "recheck"),
                             (CPD_SOURCE_ID, "historical")):
            for status, reason, pages in (("partial", "budget_reached", 0), ("partial", "budget_reached", 2),
                                          ("complete", done[kind], 1), ("failed", "schema_changed", 1),
                                          ("unavailable", "access_denied", 0), ("failed", "request_failed", 1)):
                fresh()
                self._ledger_run(source, self._signature(source, kind), status, reason,
                                 "2026-10-05T00:00:00Z", "2026-10-06T01:00:00Z", pages=pages)
                read("lost {} {} {}/{}/{}".format(source, kind, status, reason, pages), lost=True)
        for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental")):
            fresh()
            sig = self._signature(source, kind)
            self._ledger_run(source, sig, "failed", "schema_changed", "2026-10-01T00:00:00Z", "2026-10-02T00:00:00Z", pages=1)
            self._ledger_run(source, sig, "partial", "budget_reached", "2026-10-03T00:00:00Z", "2026-10-04T00:00:00Z")
            read("superseded fault {}".format(source), lost=True)
            fresh()
            self._ledger_run(source, sig, "failed", "schema_changed", "2026-10-01T00:00:00Z", "2026-10-04T00:00:00Z", pages=1)
            self._ledger_run(source, sig, "partial", "budget_reached", "2026-10-03T00:00:00Z", "2026-10-04T00:00:00Z")
            read("tied runs {}".format(source), lost=True)
            fresh()
            self._ledger_run(source, sig, "failed", "schema_changed", "2026-10-01T00:00:00Z", "2026-10-04T00:00:00Z", pages=1)
            conn = db.connect(self.db_path)
            try:
                db.delete_source_rows(conn, source)
            finally:
                conn.close()
                self._to_rollback_mode()
            read("reset {}".format(source), lost=True)
        for source, kind, dates in ((CRIME_SOURCE_ID, "broad", ()), (CPD_SOURCE_ID, "incremental", ()),
                                    (CPD_SOURCE_ID, "recheck", ("2026-10-05",)),
                                    (CPD_SOURCE_ID, "recheck", ("2026-10-05", "2026-10-04"))):
            fresh()
            self._claimed_success(source, kind, dates)
            read("success then latch {} {} {}".format(source, kind, len(dates)))
            self._mutate_state(lambda state: state.update(maintenance_pending=True, last_attempt_at="2026-10-02T02:00:00Z"))
            read("success then latch, maintenance owed {} {} {}".format(source, kind, len(dates)))
            self._mutate_state(lambda state: [state[k].update(operator_review_required=False, latched_fault=None)
                                              for k in ("crimes", "cpd")])
            read("operator cleared the latch {} {} {}".format(source, kind, len(dates)))
        contradictions = (
            ("run absent", lambda s, rid: self._delete_run(rid)),
            ("run did not complete", lambda s, rid: self._set_run(rid, status="partial", reason="budget_reached")),
            ("run of the other source", lambda s, rid: self._set_run(
                rid, source_id=CPD_SOURCE_ID if s == CRIME_SOURCE_ID else CRIME_SOURCE_ID)),
            ("run retired by a reset", lambda s, rid: self._retire_through(s, "2")),
        )
        for source, kind in ((CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "incremental"), (CPD_SOURCE_ID, "recheck")):
            for label, contradict in contradictions:
                fresh()
                key, success = self._claimed_success(source, kind)
                contradict(source, success)
                read("contradicted {} {} {}".format(source, kind, label))
        fresh()
        key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))
        self._set_run(success, cursor=json.dumps({"dates": {"2026-10-06": {"status": "verified"}}, "totals": {}}))
        read("contradicted recheck cursor lacks the date")
        fresh()
        key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05", "2026-10-04"))
        self._set_run(success, cursor=json.dumps({"dates": {"2026-10-05": {"status": "verified"},
                                                          "2026-10-04": {"status": "unverified"}}, "totals": {}}))
        read("contradicted recheck date not verified")
        fresh()
        key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))

        def queue_and_history(state):
            state["cpd"].update(date_queue_run_id=success, date_queue=["2026-10-04", "2026-10-05", "bogus"],
                                last_attempt_dates=["2026-10-05"], last_attempt_mode="recheck",
                                date_queue_history={"2026-10-05": {"attempts": 3, "last_attempt_at": "2026-10-01T01:00:00Z",
                                                                   "last_status": "verified", "last_run_id": success},
                                                    "2026-10-04": {"attempts": 1, "last_run_id": None},
                                                    "not a date": {"attempts": 1}})

        self._mutate_state(queue_and_history)
        loaded = self._loaded(now_text)["cpd"]
        seen["queue and history kept or trimmed"] = [loaded["date_queue"], loaded["date_queue_run_id"] == success,
                                                     sorted((k, v["attempts"]) for k, v in loaded["date_queue_history"].items())]
        fresh()
        self._mutate_state(lambda state: state["cpd"].update(
            last_check_at="2026-10-06T00:00:00Z", last_check_scope={"reason": "no_coverage_run", "coverage_run_id": None}))
        read("no-work check, supported")
        fresh()
        self._mutate_state(lambda state: state["cpd"].update(
            last_check_at="2026-10-06T00:00:00Z",
            # A valid uuid4 that no run in this ledger has: the marker is outdated, not damaged.
            last_check_scope={"reason": "no_results", "coverage_run_id": "0f0e0d0c-0b0a-4908-8706-050403020100"}))
        read("no-work check, no longer supported")
        fresh()
        refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=True,
                                                     last_attempt_at="2026-10-05T00:00:00Z"))
        read("maintenance debt, attempted yesterday")
        fresh()
        refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=True,
                                                     last_attempt_at="2026-10-06T11:00:00Z"))
        read("maintenance debt, attempted an hour ago")
        fresh()
        state = refresh._empty_state()
        state["crimes"].update(last_success_at="2026-10-05T12:00:00Z")
        state["cpd"].update(last_success_at="2026-10-05T12:00:00Z")
        state["last_success_at"] = "2026-10-05T12:00:00Z"
        refresh.save_state_atomic(self.db_path, state)
        read("seeded success timestamps, no runs")
        # Plans over a ledger.
        fresh()
        conn = db.connect(self.db_path)
        try:
            seen["crime overlap plan"] = refresh.plan_crime_scope(conn, refresh._empty_state(), today=date(2026, 10, 11))
            sig = crimes.query_signature("2026-08-01", "2026-10-01", 5000)
            run = db.start_run(conn, CRIME_SOURCE_ID, sig, requested_from="2026-08-01", requested_to="2026-10-01", page_budget=5)
            db.finish_run(conn, run, "partial", "budget_reached")
            plan = refresh.plan_crime_scope(conn, refresh._empty_state(), today=date(2026, 10, 11))
            seen["crime resume plan"] = dict(plan, resume_run_id=plan["resume_run_id"] == run.id)
        finally:
            conn.close()
            self._to_rollback_mode()
        fresh()
        self._seed_cpd_coverage_run_at_boundary()
        conn = db.connect(self.db_path)
        try:
            plan = refresh.plan_cpd_queue(conn, refresh._empty_state(), today=date(2026, 10, 11))
            seen["cpd queue plan"] = {k: plan[k] for k in ("available", "reason", "selected_dates", "selected_recent_dates",
                                                           "eligible_dates", "floor_rows", "backlog")}
        finally:
            conn.close()
            self._to_rollback_mode()
        # Live outcomes of a healthy crimes refresh: a complete one, a partial one and a source fault.
        for outcome in ("complete", "partial", "fault"):
            fresh()
            calls = []

            def respond(url, timeout, call_num, outcome=outcome, calls=calls):
                calls.append(url)
                if "api/views" in url:
                    return FakeHandle(_make_crime_schema_json())
                if outcome == "fault":
                    return FakeHandle('{"unexpected":"error"}')
                rows = [] if outcome == "complete" else [{
                    "id": str(100 + call_num), "case_number": "SYNTHETIC", "date": "2026-10-01T10:00:00.000",
                    "block": "001XX N EXAMPLE ST", "description": "AUTOMOBILE", "latitude": None, "longitude": None,
                    "updated_on": "2026-10-02T10:00:00.000"}]
                return FakeHandle(json.dumps(rows))

            clock = FakeClock()
            result, error = None, None
            with mock.patch.object(refresh, "chicago_today", return_value=date(2026, 10, 11)), \
                    mock.patch.object(refresh, "DEFAULT_PAGE_SIZE", 1), \
                    mock.patch.object(db, "utcnow", return_value=now_text), \
                    mock.patch.object(refresh, "utcnow", return_value=now_text):
                try:
                    result = refresh.run_refresh(db_path=self.db_path, sources="crimes", opener=FakeOpener(respond),
                                                 now_fn=clock.now, sleep_fn=clock.sleep, wall_now_fn=lambda: now,
                                                 max_requests=3, backup_runner=lambda *a: None)
                except ParseError as exc:
                    error = type(exc).__name__
            saved = refresh.load_raw_state(self.db_path)
            seen["live crimes " + outcome] = [
                result and [result["status"], result["reason"], result["writes_performed"], result["maintenance_only"],
                            result["crimes"]["status"], result["crimes"]["pages_committed"],
                            (result["quality"] or {}).get("status")],
                error, len(calls), self._project(saved, now)]
        return seen

    def _delete_run(self, run_id):
        conn = db.connect(self.db_path)
        try:
            conn.execute("DELETE FROM import_runs WHERE id = ?", (run_id,))
        finally:
            conn.close()
            self._to_rollback_mode()

    def test_healthy_behaviour_is_unchanged(self):
        observed = self._healthy_parity_observations()
        expected = HEALTHY_PARITY_GOLDEN
        self.assertEqual(sorted(observed), sorted(expected))
        differing = [name for name in sorted(expected) if json.loads(json.dumps(observed[name])) != expected[name]]
        self.assertEqual(differing, [], "\n".join(
            "{}\n  now      {}\n  expected {}".format(name, json.dumps(observed[name]), json.dumps(expected[name]))
            for name in differing[:6]))
        self.assertGreater(len(expected), 60)


# Recorded from the code as it stood before round 5, on Python 3.9 and 3.12 alike (see the scenarios in
# ``RefreshOrchestrationTests._healthy_parity_observations`` for what each name stands for).
HEALTHY_PARITY_GOLDEN = {'contradicted chicago-crimes broad run absent': [[0, None, None, None, 0, 0, None],
                                                  [0, None, None, None, 0, 0, None], 0, None, None, 1, 1, 1,
                                                  1, 0],
 'contradicted chicago-crimes broad run did not complete': [[0, None, None, None, 0, 0, None],
                                                            [0, None, None, None, 0, 0, None], 0, None,
                                                            None, 1, 1, 1, 1, 0],
 'contradicted chicago-crimes broad run of the other source': [[0, None, None, None, 0, 0, None],
                                                               [0, None, None, None, 0, 0, None], 0, None,
                                                               None, 1, 1, 1, 1, 0],
 'contradicted chicago-crimes broad run retired by a reset': [[0, None, None, None, 0, 0, None],
                                                              [0, None, None, None, 0, 0, None], 0, None,
                                                              None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car incremental run absent': [[0, None, None, None, 0, 0, None],
                                                         [0, None, None, None, 0, 0, None], 0, None, None,
                                                         1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car incremental run did not complete': [[0, None, None, None, 0, 0, None],
                                                                   [0, None, None, None, 0, 0, None], 0,
                                                                   None, None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car incremental run of the other source': [[0, None, None, None, 0, 0, None],
                                                                      [0, None, None, None, 0, 0, None], 0,
                                                                      None, None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car incremental run retired by a reset': [[0, None, None, None, 0, 0, None],
                                                                     [0, None, None, None, 0, 0, None], 0,
                                                                     None, None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car recheck run absent': [[0, None, None, None, 0, 0, None],
                                                     [0, None, None, None, 0, 0, None], 0, None, None, 1, 1,
                                                     1, 1, 0],
 'contradicted cpd-find-my-car recheck run did not complete': [[0, None, None, None, 0, 0, None],
                                                               [0, None, None, None, 0, 0, None], 0, None,
                                                               None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car recheck run of the other source': [[0, None, None, None, 0, 0, None],
                                                                  [0, None, None, None, 0, 0, None], 0,
                                                                  None, None, 1, 1, 1, 1, 0],
 'contradicted cpd-find-my-car recheck run retired by a reset': [[0, None, None, None, 0, 0, None],
                                                                 [0, None, None, None, 0, 0, None], 0, None,
                                                                 None, 1, 1, 1, 1, 0],
 'contradicted recheck cursor lacks the date': [[0, None, None, None, 0, 0, None],
                                                [0, None, None, None, 0, 0, None], 0, None, None, 1, 1, 1,
                                                1, 0],
 'contradicted recheck date not verified': [[0, None, None, None, 0, 0, None],
                                            [0, None, None, None, 0, 0, None], 0, None, None, 1, 1, 1, 1,
                                            0],
 'cpd queue plan': {'available': True,
                    'backlog': {'recent_dates': 8,
                                'remaining_after_selection': 3,
                                'repair_dates': 0,
                                'retired_dates': 0,
                                'total': 8,
                                'total_eligible': 8},
                    'eligible_dates': ['2026-10-04', '2026-10-05', '2026-10-06', '2026-10-07', '2026-10-11',
                                       '2026-10-08', '2026-10-09', '2026-10-10'],
                    'floor_rows': 1,
                    'reason': 'ready',
                    'selected_dates': ['2026-10-04', '2026-10-05', '2026-10-06', '2026-10-07',
                                       '2026-10-11'],
                    'selected_recent_dates': ['2026-10-04', '2026-10-05', '2026-10-06', '2026-10-07',
                                              '2026-10-11']},
 'crime overlap plan': {'max_pages': 5,
                        'mode': 'overlap_window',
                        'page_size': 5000,
                        'refresh': True,
                        'resume_run_id': None,
                        'since': '2026-09-06',
                        'until': '2026-10-11'},
 'crime resume plan': {'max_pages': 5,
                       'mode': 'resume_unfinished',
                       'page_size': 5000,
                       'refresh': False,
                       'resume_run_id': True,
                       'since': '2026-08-01',
                       'until': '2026-10-01'},
 'fresh database': [[0, None, None, None, 0, 0, None], [0, None, None, None, 0, 0, None], 0, None, None, 1,
                    1, 1, 1, 0],
 'live crimes complete': [['complete', 'refresh_complete', False, False, 'complete', 0, None], None, 2,
                          [[0, None, '2026-10-06T12:00:00Z', '2026-10-06T12:00:00Z', 1, 1, None],
                           [0, None, None, None, 0, 0, None], 0, '2026-10-06T12:00:00Z',
                           '2026-10-06T12:00:00Z', 0, 1, 0, 1, 0]],
 'live crimes fault': [None, 'ParseError', 2,
                       [[1, 'schema_changed', '2026-10-06T12:00:00Z', None, 0, 1, None],
                        [0, None, None, None, 0, 0, None], 0, '2026-10-06T12:00:00Z', None, 0, 1, 0, 1,
                        0]],
 'live crimes partial': [['partial', 'budget_reached', True, False, 'partial', 2, 'pass'], None, 3,
                         [[0, None, '2026-10-06T12:00:00Z', None, 0, 1, None],
                          [0, None, None, None, 0, 0, None], 0, '2026-10-06T12:00:00Z', None, 0, 1, 0, 1,
                          0]],
 'lost chicago-crimes broad complete/traversal_complete/1': [[0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                              None],
                                                             [0, None, None, None, 0, 0, None], 1, None,
                                                             None, 0, 1, 0, 1, 1],
 'lost chicago-crimes broad failed/request_failed/1': [[0, None, '2026-10-06T01:00:00Z', None, 0, 0, None],
                                                       [0, None, None, None, 0, 0, None], 1, None, None, 0,
                                                       1, 0, 1, 1],
 'lost chicago-crimes broad failed/schema_changed/1': [[1, 'schema_changed', '2026-10-06T01:00:00Z', None,
                                                        0, 0, None],
                                                       [0, None, None, None, 0, 0, None], 1, None, None, 0,
                                                       1, 0, 1, 1],
 'lost chicago-crimes broad partial/budget_reached/0': [[0, None, '2026-10-06T01:00:00Z', None, 0, 0, None],
                                                        [0, None, None, None, 0, 0, None], 0, None, None, 0,
                                                        1, 0, 1, 0],
 'lost chicago-crimes broad partial/budget_reached/2': [[0, None, '2026-10-06T01:00:00Z', None, 0, 0, None],
                                                        [0, None, None, None, 0, 0, None], 1, None, None, 0,
                                                        1, 0, 1, 1],
 'lost chicago-crimes broad unavailable/access_denied/0': [[1, 'access_denied', '2026-10-06T01:00:00Z',
                                                            None, 0, 0, None],
                                                           [0, None, None, None, 0, 0, None], 0, None, None,
                                                           0, 1, 0, 1, 0],
 'lost cpd-find-my-car historical complete/traversal_complete/1': [[0, None, None, None, 0, 0, None],
                                                                   [0, None, None, None, 0, 0, None], 0,
                                                                   None, None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car historical failed/request_failed/1': [[0, None, None, None, 0, 0, None],
                                                             [0, None, None, None, 0, 0, None], 0, None,
                                                             None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car historical failed/schema_changed/1': [[0, None, None, None, 0, 0, None],
                                                             [0, None, None, None, 0, 0, None], 0, None,
                                                             None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car historical partial/budget_reached/0': [[0, None, None, None, 0, 0, None],
                                                              [0, None, None, None, 0, 0, None], 0, None,
                                                              None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car historical partial/budget_reached/2': [[0, None, None, None, 0, 0, None],
                                                              [0, None, None, None, 0, 0, None], 0, None,
                                                              None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car historical unavailable/access_denied/0': [[0, None, None, None, 0, 0, None],
                                                                 [0, None, None, None, 0, 0, None], 0, None,
                                                                 None, 1, 1, 1, 1, 0],
 'lost cpd-find-my-car incremental complete/overlap_reached/1': [[0, None, None, None, 0, 0, None],
                                                                 [0, None, '2026-10-06T01:00:00Z', None, 0,
                                                                  0, None],
                                                                 1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car incremental failed/request_failed/1': [[0, None, None, None, 0, 0, None],
                                                              [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                               None],
                                                              1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car incremental failed/schema_changed/1': [[0, None, None, None, 0, 0, None],
                                                              [1, 'schema_changed', '2026-10-06T01:00:00Z',
                                                               None, 0, 0, None],
                                                              1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car incremental partial/budget_reached/0': [[0, None, None, None, 0, 0, None],
                                                               [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                                None],
                                                               0, None, None, 1, 0, 1, 0, 0],
 'lost cpd-find-my-car incremental partial/budget_reached/2': [[0, None, None, None, 0, 0, None],
                                                               [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                                None],
                                                               1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car incremental unavailable/access_denied/0': [[0, None, None, None, 0, 0, None],
                                                                  [1, 'access_denied',
                                                                   '2026-10-06T01:00:00Z', None, 0, 0,
                                                                   None],
                                                                  0, None, None, 1, 0, 1, 0, 0],
 'lost cpd-find-my-car recheck complete/no_results/1': [[0, None, None, None, 0, 0, None],
                                                        [0, None, '2026-10-06T01:00:00Z', None, 0, 0, None],
                                                        1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car recheck failed/request_failed/1': [[0, None, None, None, 0, 0, None],
                                                          [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                           None],
                                                          1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car recheck failed/schema_changed/1': [[0, None, None, None, 0, 0, None],
                                                          [1, 'schema_changed', '2026-10-06T01:00:00Z',
                                                           None, 0, 0, None],
                                                          1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car recheck partial/budget_reached/0': [[0, None, None, None, 0, 0, None],
                                                           [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                            None],
                                                           0, None, None, 1, 0, 1, 0, 0],
 'lost cpd-find-my-car recheck partial/budget_reached/2': [[0, None, None, None, 0, 0, None],
                                                           [0, None, '2026-10-06T01:00:00Z', None, 0, 0,
                                                            None],
                                                           1, None, None, 1, 0, 1, 0, 1],
 'lost cpd-find-my-car recheck unavailable/access_denied/0': [[0, None, None, None, 0, 0, None],
                                                              [1, 'access_denied', '2026-10-06T01:00:00Z',
                                                               None, 0, 0, None],
                                                              0, None, None, 1, 0, 1, 0, 0],
 'maintenance debt, attempted an hour ago': [[0, None, None, None, 0, 0, None],
                                             [0, None, None, None, 0, 0, None], 1, '2026-10-06T11:00:00Z',
                                             None, 1, 1, 1, 1, 0],
 'maintenance debt, attempted yesterday': [[0, None, None, None, 0, 0, None],
                                           [0, None, None, None, 0, 0, None], 1, '2026-10-05T00:00:00Z',
                                           None, 1, 1, 1, 1, 1],
 'no-work check, no longer supported': [[0, None, None, None, 0, 0, None],
                                        [0, None, None, None, 0, 0, None], 0, None, None, 1, 1, 1, 1, 0],
 'no-work check, supported': [[0, None, None, None, 0, 0, None],
                              [0, None, None, None, 0, 0, '2026-10-06T00:00:00Z'], 0, None, None, 1, 0, 1,
                              0, 0],
 'operator cleared the latch chicago-crimes broad 0': [[0, None, '2026-10-02T02:00:00Z',
                                                        '2026-10-01T02:00:00Z', 1, 1, None],
                                                       [0, None, None, None, 0, 0, None], 1,
                                                       '2026-10-02T02:00:00Z', None, 1, 1, 1, 1, 1],
 'operator cleared the latch cpd-find-my-car incremental 0': [[0, None, None, None, 0, 0, None],
                                                              [0, None, '2026-10-02T02:00:00Z',
                                                               '2026-10-01T02:00:00Z', 1, 1, None],
                                                              1, '2026-10-02T02:00:00Z', None, 1, 1, 1, 1,
                                                              1],
 'operator cleared the latch cpd-find-my-car recheck 1': [[0, None, None, None, 0, 0, None],
                                                          [0, None, '2026-10-02T02:00:00Z',
                                                           '2026-10-01T02:00:00Z', 1, 1, None],
                                                          1, '2026-10-02T02:00:00Z', None, 1, 1, 1, 1, 1],
 'operator cleared the latch cpd-find-my-car recheck 2': [[0, None, None, None, 0, 0, None],
                                                          [0, None, '2026-10-02T02:00:00Z',
                                                           '2026-10-01T02:00:00Z', 1, 1, None],
                                                          1, '2026-10-02T02:00:00Z', None, 1, 1, 1, 1, 1],
 'queue and history kept or trimmed': [['2026-10-04', '2026-10-05'], True, [['2026-10-05', 1]]],
 'reset chicago-crimes': [[0, None, None, None, 0, 0, None], [0, None, None, None, 0, 0, None], 0, None,
                          None, 1, 1, 1, 1, 0],
 'reset cpd-find-my-car': [[0, None, None, None, 0, 0, None], [0, None, None, None, 0, 0, None], 0, None,
                           None, 1, 1, 1, 1, 0],
 'seeded success timestamps, no runs': [[0, None, None, '2026-10-05T12:00:00Z', 0, 0, None],
                                        [0, None, None, '2026-10-05T12:00:00Z', 0, 0, None], 0, None,
                                        '2026-10-05T12:00:00Z', 1, 1, 0, 0, 0],
 'success then latch chicago-crimes broad 0': [[1, 'schema_changed', '2026-10-02T02:00:00Z',
                                                '2026-10-01T02:00:00Z', 1, 1, None],
                                               [0, None, None, None, 0, 0, None], 0, None, None, 0, 1, 0, 1,
                                               0],
 'success then latch cpd-find-my-car incremental 0': [[0, None, None, None, 0, 0, None],
                                                      [1, 'schema_changed', '2026-10-02T02:00:00Z',
                                                       '2026-10-01T02:00:00Z', 1, 1, None],
                                                      0, None, None, 1, 0, 1, 0, 0],
 'success then latch cpd-find-my-car recheck 1': [[0, None, None, None, 0, 0, None],
                                                  [1, 'schema_changed', '2026-10-02T02:00:00Z',
                                                   '2026-10-01T02:00:00Z', 1, 1, None],
                                                  0, None, None, 1, 0, 1, 0, 0],
 'success then latch cpd-find-my-car recheck 2': [[0, None, None, None, 0, 0, None],
                                                  [1, 'schema_changed', '2026-10-02T02:00:00Z',
                                                   '2026-10-01T02:00:00Z', 1, 1, None],
                                                  0, None, None, 1, 0, 1, 0, 0],
 'success then latch, maintenance owed chicago-crimes broad 0': [[1, 'schema_changed',
                                                                  '2026-10-02T02:00:00Z',
                                                                  '2026-10-01T02:00:00Z', 1, 1, None],
                                                                 [0, None, None, None, 0, 0, None], 1,
                                                                 '2026-10-02T02:00:00Z', None, 0, 1, 0, 1,
                                                                 1],
 'success then latch, maintenance owed cpd-find-my-car incremental 0': [[0, None, None, None, 0, 0, None],
                                                                        [1, 'schema_changed',
                                                                         '2026-10-02T02:00:00Z',
                                                                         '2026-10-01T02:00:00Z', 1, 1,
                                                                         None],
                                                                        1, '2026-10-02T02:00:00Z', None, 1,
                                                                        0, 1, 0, 1],
 'success then latch, maintenance owed cpd-find-my-car recheck 1': [[0, None, None, None, 0, 0, None],
                                                                    [1, 'schema_changed',
                                                                     '2026-10-02T02:00:00Z',
                                                                     '2026-10-01T02:00:00Z', 1, 1, None],
                                                                    1, '2026-10-02T02:00:00Z', None, 1, 0,
                                                                    1, 0, 1],
 'success then latch, maintenance owed cpd-find-my-car recheck 2': [[0, None, None, None, 0, 0, None],
                                                                    [1, 'schema_changed',
                                                                     '2026-10-02T02:00:00Z',
                                                                     '2026-10-01T02:00:00Z', 1, 1, None],
                                                                    1, '2026-10-02T02:00:00Z', None, 1, 0,
                                                                    1, 0, 1],
 'superseded fault chicago-crimes': [[0, None, '2026-10-04T00:00:00Z', None, 0, 0, None],
                                     [0, None, None, None, 0, 0, None], 1, None, None, 1, 1, 0, 1, 1],
 'superseded fault cpd-find-my-car': [[0, None, None, None, 0, 0, None],
                                      [0, None, '2026-10-04T00:00:00Z', None, 0, 0, None], 1, None, None, 1,
                                      1, 1, 0, 1],
 'tied runs chicago-crimes': [[1, 'schema_changed', '2026-10-04T00:00:00Z', None, 0, 0, None],
                              [0, None, None, None, 0, 0, None], 1, None, None, 0, 1, 0, 1, 1],
 'tied runs cpd-find-my-car': [[0, None, None, None, 0, 0, None],
                               [1, 'schema_changed', '2026-10-04T00:00:00Z', None, 0, 0, None], 1, None,
                               None, 1, 0, 1, 0, 1]}


import contextlib

if __name__ == "__main__":
    unittest.main()
