"""Read-only local database quality tests.

Uses clearly synthetic fixtures and privacy sentinels (VIN, plate, case number, block,
coordinates, description, cursor and error text). Verifies that `ingestion quality` opens
the database read-only, never calls writable initialization, geocoding, run recovery or
network entry points, never creates missing files, and never leaks row content.
"""

import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import shutil
import signal
import sqlite3
import tempfile
import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID, cli, quality
from ingestion import db as db_module
from ingestion.db import EventRecord, connect, ensure_salt, start_run, finish_run, upsert_event
from ingestion.geocode import geocode
from ingestion.normalize import block_key, hundred_block, public_id

SENTINEL_VIN = "SENTINELVIN9990001"
SENTINEL_PLATE = "SENTPLT88"
SENTINEL_CASE = "ZZ9988776"
SENTINEL_BLOCK = "073XX N SENTINELBLOKE AVE"
SENTINEL_DESC = "SENTINEL_DESCRIPTION_TEXT_4421"
SENTINEL_CURSOR = "SENTINEL_CURSOR_SECRET_991"
SENTINEL_ROW_KEY = "SENTINEL_ROW_KEY_5544"
SENTINEL_PUBLIC_ID = "sentinelpublicid00000001"
SENTINEL_LAT = "41.881234"
SENTINEL_LON = "-87.631234"

SENTINELS = (
    SENTINEL_VIN,
    SENTINEL_PLATE,
    SENTINEL_CASE,
    SENTINEL_BLOCK,
    "SENTINELBLOKE",
    SENTINEL_DESC,
    SENTINEL_CURSOR,
    SENTINEL_ROW_KEY,
    SENTINEL_PUBLIC_ID,
    SENTINEL_LAT,
    SENTINEL_LON,
)

FIXED_AS_OF = "2026-10-08T18:00:00Z"


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def check_by_id(report, check_id):
    for item in report["checks"]:
        if item["id"] == check_id:
            return item
    raise AssertionError("missing check {}".format(check_id))


def source_by_id(report, source_id):
    for item in report["sources"]:
        if item["id"] == source_id:
            return item
    raise AssertionError("missing source {}".format(source_id))


class QualityBaseTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-quality-test-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.db_path = os.path.join(self.directory, "vehicles.sqlite")
        for sig in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        self.addCleanup(setattr, cli, "_stop_requested", False)

    def create_seeded_db(self, path=None, wal=False):
        target = path or self.db_path
        conn = connect(target)
        salt = ensure_salt(conn)
        if not wal:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            conn.execute("PRAGMA journal_mode = DELETE").fetchall()
            conn.close()
            for suffix in ("-wal", "-shm"):
                companion = target + suffix
                if os.path.exists(companion):
                    os.remove(companion)
            conn = sqlite3.connect(target, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
        return conn, salt

    def add_event(
        self,
        conn,
        salt,
        source_id,
        key,
        record_type="STLVEH",
        occurred_at="2026-09-15T10:00:00",
        occurred_date="2026-09-15",
        address="2205 N EXAMPLE AVE",
        latitude=None,
        longitude=None,
        location_method=None,
        description=None,
        case_key=None,
        seen_at="2026-10-08T12:00:00Z",
    ):
        blk = hundred_block(address) if address is not None else None
        bkey = block_key(blk) if blk is not None else None
        if location_method is None:
            location_method = "source" if latitude is not None else "unmapped"
        record = EventRecord(
            source_id=source_id,
            source_row_key=key,
            record_type=record_type,
            occurred_at=occurred_at,
            occurred_date=occurred_date,
            block=blk,
            block_key=bkey,
            latitude=latitude,
            longitude=longitude,
            location_method=location_method,
            description=description,
            case_key=case_key,
        )
        conn.execute("BEGIN IMMEDIATE")
        event_id = upsert_event(
            conn,
            record,
            public_id(salt, source_id, key),
            source_id == CRIME_SOURCE_ID,
            seen_at=seen_at,
        )
        conn.execute("COMMIT")
        return event_id

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()


class EmptyAndHealthyDatabaseTests(QualityBaseTestCase):
    def test_empty_initialized_database_passes_invariants_with_coverage_warning(self):
        conn, _ = self.create_seeded_db()
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["report_version"], quality.REPORT_VERSION)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["reason"], "checks_passed_with_warnings")
        self.assertEqual(quality.exit_code(report), 0)
        self.assertEqual(report["as_of"], FIXED_AS_OF)
        self.assertEqual(report["as_of_chicago_date"], "2026-10-08")
        self.assertEqual(report["counting"]["raw_total"], 0)
        self.assertEqual(report["counting"]["analytics_total"], 0)
        self.assertEqual(report["counting"]["suppressed"], 0)
        self.assertEqual(report["checks_summary"]["failed_invariants"], 0)
        self.assertEqual(
            check_by_id(report, "source_coverage_incomplete")["status"], "warn"
        )

    def test_incremental_runs_are_valid_and_never_decide_coverage(self):
        conn, salt = self.create_seeded_db()
        self.add_event(conn, salt, CPD_SOURCE_ID, "SYNTH-INC-1")
        self.add_event(conn, salt, CRIME_SOURCE_ID, "SYNTH-INC-C1")
        conn.execute("BEGIN IMMEDIATE")
        blank = {"source": CPD_SOURCE_ID, "record_type": "", "sortdir": "ASC"}
        incremental = {
            "source": CPD_SOURCE_ID, "record_type": "", "sort": "SOURCE_DEFAULT",
            "sortdir": "SOURCE_DEFAULT", "mode": "incremental",
        }
        for run_id, status, reason, started, signature in (
            ("r-hist", "partial", "budget_reached", "2026-10-07T10:00:00Z", blank),
            ("r-inc", "complete", "overlap_reached", "2026-10-08T10:00:00Z", incremental),
            ("r-inc2", "partial", "ordering_unverified", "2026-10-07T20:00:00Z", incremental),
        ):
            conn.execute(
                "INSERT INTO import_runs (id, source_id, status, reason, started_at, heartbeat_at, "
                "finished_at, schema_version, query_signature, cursor) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '1', ?, '{}')",
                (run_id, CPD_SOURCE_ID, status, reason, started, started, started, json.dumps(signature)),
            )
        conn.execute("COMMIT")
        conn.close()
        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(check_by_id(report, "import_runs_valid")["status"], "pass")
        # The historical partial run still decides coverage; the later complete incremental
        # run does not turn it complete.
        self.assertEqual(
            source_by_id(report, CPD_SOURCE_ID)["coverage_run_status"], "partial"
        )

    def test_healthy_populated_database_passes_and_is_deterministic(self):
        conn, salt = self.create_seeded_db()
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            latitude=41.88,
            longitude=-87.63,
            case_key="RD100",
        )
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T1",
            record_type="TOW",
            occurred_at="2026-09-16",
            occurred_date="2026-09-16",
            seen_at="2026-10-08T10:00:00Z",
        )
        geocode(conn)
        r1 = start_run(conn, CRIME_SOURCE_ID, {"source": CRIME_SOURCE_ID})
        finish_run(conn, r1, "complete", "traversal_complete")
        r2 = start_run(conn, CPD_SOURCE_ID, {"source": CPD_SOURCE_ID, "record_type": ""})
        finish_run(conn, r2, "complete", "traversal_complete")
        conn.close()

        first = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        second = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(
            json.dumps(first, sort_keys=True),
            json.dumps(second, sort_keys=True),
        )
        self.assertEqual(first["status"], "pass")
        self.assertEqual(first["reason"], "checks_passed")
        self.assertEqual(quality.exit_code(first), 0)
        self.assertEqual(first["counting"]["raw_total"], 2)
        self.assertEqual(first["counting"]["analytics_total"], 2)
        self.assertEqual(first["counting"]["suppressed"], 0)


class SuppressionAndCorrectionTests(QualityBaseTestCase):
    def test_exact_case_suppression_matches_server_semantics(self):
        conn, salt = self.create_seeded_db()
        # Official crime report with case key RD555.
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            record_type="STLVEH",
            latitude=41.88,
            longitude=-87.63,
            case_key="RD555",
        )
        # Two CPD STLVEH rows sharing RD555 (multiple vehicles on one case): both suppressed.
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "S1",
            record_type="STLVEH",
            occurred_at=None,
            occurred_date=None,
            case_key="RD555",
        )
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "S2",
            record_type="STLVEH",
            occurred_at=None,
            occurred_date=None,
            case_key="RD555",
        )
        # One CPD TOW row sharing RD555: tows are NEVER suppressed.
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T1",
            record_type="TOW",
            occurred_at="2026-09-16",
            occurred_date="2026-09-16",
            case_key="RD555",
        )
        # One CPD STLVEH row with a different case key: not suppressed.
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "S3",
            record_type="STLVEH",
            occurred_at=None,
            occurred_date=None,
            case_key="RD999",
        )
        geocode(conn)

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["counting"]["raw_total"], 5)
        self.assertEqual(report["counting"]["suppressed"], 2)
        self.assertEqual(report["counting"]["analytics_total"], 3)
        self.assertEqual(report["totals"]["raw"]["undated"], 3)
        self.assertEqual(report["totals"]["analytics"]["undated"], 1)

        cpd_source = source_by_id(report, CPD_SOURCE_ID)
        self.assertEqual(cpd_source["raw_total"], 4)
        self.assertEqual(cpd_source["suppressed"], 2)
        self.assertEqual(cpd_source["analytics_total"], 2)

        # If the crime report is corrected to lose its case key, suppression updates immediately.
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            record_type="STLVEH",
            latitude=41.88,
            longitude=-87.63,
            case_key=None,
        )
        conn.close()

        after = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(after["counting"]["raw_total"], 5)
        self.assertEqual(after["counting"]["suppressed"], 0)
        self.assertEqual(after["counting"]["analytics_total"], 5)


class UnmappedReasonsPartitionTests(QualityBaseTestCase):
    def test_unmapped_rows_partition_exclusively_into_three_reasons(self):
        conn, salt = self.create_seeded_db()
        # Supporting crime row on 022XX N EXAMPLE AVE.
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C_SUPPORT",
            address="2205 N EXAMPLE AVE",
            latitude=41.88,
            longitude=-87.63,
        )
        geocode(conn)

        # 1. Unusable block (no address).
        self.add_event(conn, salt, CPD_SOURCE_ID, "U_NO_BLOCK", address=None)
        # 2. No supported centroid (valid block, no crime centroid on that block).
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "U_NO_CENTROID",
            address="9901 W NOWHERE BLVD",
        )
        # 3. Supported centroid awaiting assignment (added after geocode pass on 022XX N EXAMPLE AVE).
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "U_AWAITING",
            address="2211 N EXAMPLE AVE",
        )
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(quality.exit_code(report), 0)

        cpd_reasons = report["unmapped_reasons"]["by_source"][CPD_SOURCE_ID]
        self.assertEqual(cpd_reasons["unmapped_total"], 3)
        self.assertEqual(cpd_reasons["genuinely_unmapped"], 3)
        self.assertEqual(cpd_reasons["unusable_block"], 1)
        self.assertEqual(cpd_reasons["no_supported_centroid"], 1)
        self.assertEqual(cpd_reasons["awaiting_centroid_assignment"], 1)
        self.assertEqual(cpd_reasons["invalid_coordinate_or_method_state"], 0)
        self.assertEqual(
            check_by_id(report, "unmapped_awaiting_centroid_assignment")["status"],
            "warn",
        )


class InvariantFailureTests(QualityBaseTestCase):
    def test_half_null_and_out_of_bounds_coordinates_fail_invariant(self):
        conn, salt = self.create_seeded_db()
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C_HALF",
            latitude=41.88,
            longitude=None,
            location_method="source",
        )
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C_OOB",
            latitude=45.00,
            longitude=-87.63,
            location_method="source",
        )
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(quality.exit_code(report), 1)
        coord_check = check_by_id(report, "paired_finite_in_bounds_coordinates")
        self.assertEqual(coord_check["status"], "fail")
        self.assertEqual(coord_check["details"]["half_null_coordinates"], 1)
        self.assertEqual(coord_check["details"]["out_of_bounds_or_nonfinite_events"], 1)

    def test_coordinate_method_inconsistency_and_cpd_source_method_fail(self):
        conn, salt = self.create_seeded_db()
        # Unmapped method with non-null coordinates + CPD row claiming 'source' coordinates.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO events (public_id, source_id, source_row_key, record_type, "
            "latitude, longitude, location_method, first_seen_at, last_seen_at) "
            "VALUES ('pub1', ?, 'k1', 'TOW', 41.88, -87.63, 'unmapped', ?, ?), "
            "('pub2', ?, 'k2', 'TOW', 41.88, -87.63, 'source', ?, ?)",
            (
                CPD_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
                CPD_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
            ),
        )
        conn.execute("COMMIT")
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(quality.exit_code(report), 1)
        self.assertEqual(
            check_by_id(report, "coordinate_method_consistency")["status"], "fail"
        )
        self.assertEqual(
            check_by_id(report, "source_coordinates_provenance")["status"], "fail"
        )

    def test_unsupported_derived_centroid_fails_invariant(self):
        conn, salt = self.create_seeded_db()
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            address="2205 N EXAMPLE AVE",
            latitude=41.88,
            longitude=-87.63,
        )
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T1",
            address="2205 N EXAMPLE AVE",
        )
        geocode(conn)
        # Remove the supporting crime row without running geocode to invalidate derived points.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM events WHERE source_id = ?", (CRIME_SOURCE_ID,))
        conn.execute("COMMIT")
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(quality.exit_code(report), 1)
        derived = check_by_id(report, "derived_coordinates_supported")
        self.assertEqual(derived["status"], "fail")
        self.assertGreaterEqual(derived["affected_records"], 1)

    def test_invalid_dates_future_dates_and_timestamp_order_fail(self):
        conn, salt = self.create_seeded_db()
        conn.execute("BEGIN IMMEDIATE")
        # Row 1: impossible date 2025-02-29 and mismatched occurred_at/date.
        # Row 2: future date 2026-10-09 relative to FIXED_AS_OF (2026-10-08 in Chicago) and inverted seen order.
        conn.execute(
            "INSERT INTO events (public_id, source_id, source_row_key, record_type, "
            "occurred_at, occurred_date, location_method, first_seen_at, last_seen_at) "
            "VALUES "
            "('p1', ?, 'k1', 'STLVEH', '2025-02-28T10:00:00', '2025-02-29', 'unmapped', '2026-10-08T10:00:00Z', '2026-10-08T11:00:00Z'), "
            "('p2', ?, 'k2', 'TOW', '2026-10-09', '2026-10-09', 'unmapped', '2026-10-08T12:00:00Z', '2026-10-08T11:00:00Z')",
            (CRIME_SOURCE_ID, CPD_SOURCE_ID),
        )
        conn.execute("COMMIT")
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(quality.exit_code(report), 1)
        self.assertEqual(
            check_by_id(report, "event_dates_and_consistency")["status"], "fail"
        )
        self.assertEqual(check_by_id(report, "no_future_event_dates")["status"], "fail")
        self.assertEqual(
            check_by_id(report, "observation_timestamps_valid")["status"], "fail"
        )

    def test_corrupt_import_run_signature_and_case_key_fail(self):
        conn, salt = self.create_seeded_db()
        event_id = self.add_event(conn, salt, CPD_SOURCE_ID, "T1", record_type="TOW")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO event_case_keys (event_id, case_key) VALUES (?, '  unnormalized  ')",
            (event_id,),
        )
        conn.execute(
            "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
            "schema_version, query_signature, cursor) "
            "VALUES ('r1', ?, 'running', '2026-10-08T10:00:00Z', '2026-10-08T10:00:00Z', '1', '{bad json', '[]')",
            (CPD_SOURCE_ID,),
        )
        conn.execute("COMMIT")
        conn.close()

        report = quality.run_quality(self.db_path, as_of=FIXED_AS_OF)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(
            check_by_id(report, "source_and_case_key_integrity")["status"], "fail"
        )
        self.assertEqual(check_by_id(report, "import_runs_valid")["status"], "fail")


class TimezoneAndTtlBoundaryTests(QualityBaseTestCase):
    def test_chicago_timezone_and_ttl_cutoff_use_exact_utc_instant(self):
        conn, salt = self.create_seeded_db()
        # At 2026-09-20T01:00:00Z it is 2026-09-19 20:00 CDT in America/Chicago.
        # So an event dated 2026-09-20 is in the future in Chicago at 01:00Z,
        # but current at 2026-09-20T06:00:00Z (01:00 CDT on 2026-09-20).
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T_BOUNDARY",
            record_type="TOW",
            occurred_at="2026-09-20",
            occurred_date="2026-09-20",
            seen_at="2026-09-18T01:00:00Z",
        )
        conn.close()

        before_chicago_midnight = quality.run_quality(
            self.db_path, as_of="2026-09-20T01:00:00Z"
        )
        self.assertEqual(before_chicago_midnight["as_of_chicago_date"], "2026-09-19")
        self.assertEqual(
            check_by_id(before_chicago_midnight, "no_future_event_dates")["status"],
            "fail",
        )
        # Exactly 48 hours (172800s) after 2026-09-18T01:00:00Z -> still recent_observation.
        cpd_before = source_by_id(before_chicago_midnight, CPD_SOURCE_ID)
        self.assertEqual(cpd_before["freshness"]["recent_observation_count"], 1)
        self.assertEqual(cpd_before["freshness"]["stale_count"], 0)

        after_chicago_midnight = quality.run_quality(
            self.db_path, as_of="2026-09-20T06:00:00Z"
        )
        self.assertEqual(after_chicago_midnight["as_of_chicago_date"], "2026-09-20")
        self.assertEqual(
            check_by_id(after_chicago_midnight, "no_future_event_dates")["status"],
            "pass",
        )
        # 5 hours past the 48-hour TTL -> stale.
        cpd_after = source_by_id(after_chicago_midnight, CPD_SOURCE_ID)
        self.assertEqual(cpd_after["freshness"]["recent_observation_count"], 0)
        self.assertEqual(cpd_after["freshness"]["stale_count"], 1)


class SafetySchemaAndEncodedPathTests(QualityBaseTestCase):
    def test_missing_database_is_never_created_and_exits_two(self):
        missing = os.path.join(self.directory, "nested", "absent.sqlite")
        code, out, err = self.run_cli(["quality", "--db", missing, "--as-of", FIXED_AS_OF])
        self.assertEqual(code, 2)
        self.assertEqual(err, "")
        self.assertFalse(os.path.exists(os.path.dirname(missing)))
        report = json.loads(out)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["reason"], "database_missing")

    def test_encoded_uri_path_with_hash_and_question_mark_opens_read_only(self):
        weird_dir = os.path.join(self.directory, "dir #1?test")
        os.makedirs(weird_dir)
        weird_db = os.path.join(weird_dir, "vehicles #2.sqlite")
        conn, _ = self.create_seeded_db(weird_db)
        conn.close()

        code, out, _ = self.run_cli(["quality", "--db", weird_db, "--as-of", FIXED_AS_OF])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "pass")

    def test_missing_table_or_column_or_wrong_schema_version_exits_two(self):
        bad_db = os.path.join(self.directory, "bad_schema.sqlite")
        raw = sqlite3.connect(bad_db)
        raw.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        raw.execute("INSERT INTO schema_meta VALUES ('schema_version', '1')")
        raw.commit()
        raw.close()

        code, out, _ = self.run_cli(["quality", "--db", bad_db, "--as-of", FIXED_AS_OF])
        self.assertEqual(code, 2)
        report = json.loads(out)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["reason"], "schema_mismatch")

        # Valid tables, wrong schema_version.
        conn, _ = self.create_seeded_db()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE schema_meta SET value = '999' WHERE key = 'schema_version'")
        conn.execute("COMMIT")
        conn.close()

        code2, out2, _ = self.run_cli(["quality", "--db", self.db_path, "--as-of", FIXED_AS_OF])
        self.assertEqual(code2, 2)
        self.assertEqual(json.loads(out2)["reason"], "schema_mismatch")

    def test_timeout_and_interruption_never_report_pass(self):
        conn, _ = self.create_seeded_db()
        conn.close()

        # Timeout via clock exceeding budget.
        ticks = iter([0.0, 0.0, 100.0, 100.0])
        timed_out = quality.run_quality(
            self.db_path,
            as_of=FIXED_AS_OF,
            max_seconds=1.0,
            clock=lambda: next(ticks, 100.0),
        )
        self.assertEqual(timed_out["status"], "incomplete")
        self.assertEqual(timed_out["reason"], "budget_exceeded")
        self.assertEqual(quality.exit_code(timed_out), 2)

        # Interruption via stop flag.
        cli._stop_requested = True
        code, out, _ = self.run_cli(["quality", "--db", self.db_path, "--as-of", FIXED_AS_OF])
        self.assertEqual(code, 130)
        interrupted = json.loads(out)
        self.assertEqual(interrupted["status"], "incomplete")
        self.assertEqual(interrupted["reason"], "interrupted")

    def test_immutability_and_forbidden_entry_points(self):
        conn, salt = self.create_seeded_db()
        self.add_event(
            conn,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            latitude=41.88,
            longitude=-87.63,
        )
        conn.close()

        before_hash = file_sha256(self.db_path)

        def forbidden(*args, **kwargs):
            raise AssertionError("quality must never call writable or network entry points")

        with mock.patch.object(db_module, "connect", forbidden), mock.patch.object(
            cli, "connect", forbidden
        ), mock.patch.object(cli, "HttpClient", forbidden), mock.patch.object(
            cli, "recover_abandoned_runs", forbidden
        ), mock.patch.object(cli, "source_lock", forbidden):
            code, out, _ = self.run_cli(
                ["quality", "--db", self.db_path, "--as-of", FIXED_AS_OF]
            )

        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "pass")
        self.assertEqual(file_sha256(self.db_path), before_hash)


class PrivacySentinelTests(QualityBaseTestCase):
    def test_no_sentinel_reaches_stdout_or_stderr_on_pass_fail_or_incomplete(self):
        conn, _ = self.create_seeded_db()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO events (public_id, source_id, source_row_key, record_type, "
            "occurred_at, occurred_date, block, block_key, latitude, longitude, "
            "location_method, description, vehicle_make, vehicle_year, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, 'STLVEH', '2099-01-01', '2099-01-01', ?, ?, ?, ?, 'unmapped', ?, ?, 2020, ?, ?)",
            (
                SENTINEL_PUBLIC_ID,
                CPD_SOURCE_ID,
                SENTINEL_ROW_KEY,
                SENTINEL_BLOCK,
                SENTINEL_BLOCK,
                float(SENTINEL_LAT),
                float(SENTINEL_LON),
                "{} {} {}".format(SENTINEL_DESC, SENTINEL_VIN, SENTINEL_PLATE),
                SENTINEL_PLATE,
                FIXED_AS_OF,
                FIXED_AS_OF,
            ),
        )
        event_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO event_case_keys (event_id, case_key) VALUES (?, ?)",
            (event_id, SENTINEL_CASE),
        )
        conn.execute(
            "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
            "schema_version, query_signature, cursor) "
            "VALUES (?, ?, 'failed', ?, ?, '1', ?, ?)",
            (
                SENTINEL_ROW_KEY,
                CPD_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
                json.dumps({"source": CPD_SOURCE_ID, "secret": SENTINEL_VIN}),
                json.dumps({"cursor_secret": SENTINEL_CURSOR}),
            ),
        )
        conn.execute("COMMIT")
        conn.close()

        code, out, err = self.run_cli(
            ["quality", "--db", self.db_path, "--as-of", FIXED_AS_OF]
        )
        self.assertEqual(code, 1)
        combined = (out + " " + err).upper()
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel.upper(), combined)


class SnapshotLayoutSafetyTests(QualityBaseTestCase):
    def create_checkpointed_wal_fixture(self, subdir_name, simulate_close_cleanup=False):
        sub_dir = os.path.join(self.directory, subdir_name)
        os.makedirs(sub_dir)
        wal_db = os.path.join(sub_dir, "vehicles.sqlite")
        conn, salt = self.create_seeded_db(wal_db, wal=True)
        wal_bytes = b""
        shm_bytes = b""
        try:
            self.add_event(
                conn,
                salt,
                CRIME_SOURCE_ID,
                SENTINEL_ROW_KEY,
                address=SENTINEL_BLOCK,
                latitude=float(SENTINEL_LAT),
                longitude=float(SENTINEL_LON),
                description="{} {}".format(SENTINEL_DESC, SENTINEL_VIN),
                case_key=SENTINEL_CASE,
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
        for suffix, payload in (("-wal", wal_bytes), ("-shm", shm_bytes)):
            with open(wal_db + suffix, "wb") as handle:
                handle.write(payload)
        with open(wal_db, "rb") as handle:
            header = handle.read(100)
        self.assertEqual(header[18:20], b"\x02\x02")
        self.assertTrue(os.path.isfile(wal_db + "-wal"))
        self.assertTrue(os.path.isfile(wal_db + "-shm"))
        return sub_dir, wal_db

    def test_wal_missing_sidecar_variants_refuse_before_connect_and_create_no_files(self):
        variants = (
            ("wal_no_shm", ("-shm",), False),
            ("shm_no_wal", ("-wal",), False),
            ("neither_companion", ("-wal", "-shm"), False),
            ("wal_no_shm_after_close_cleanup", ("-shm",), True),
            ("neither_after_close_cleanup", ("-wal", "-shm"), True),
        )
        for name, to_remove, simulate_cleanup in variants:
            with self.subTest(variant=name):
                sub_dir, wal_db = self.create_checkpointed_wal_fixture(
                    name, simulate_close_cleanup=simulate_cleanup
                )
                for suffix in to_remove:
                    os.remove(wal_db + suffix)

                before_entries = sorted(os.listdir(sub_dir))
                before_hashes = {
                    entry: file_sha256(os.path.join(sub_dir, entry))
                    for entry in before_entries
                }

                # First run without mocking sqlite3.connect so any accidental connect()
                # would hit disk and create a companion in sub_dir.
                code, out, err = self.run_cli(
                    ["quality", "--db", wal_db, "--as-of", FIXED_AS_OF]
                )
                self.assertEqual(code, 2)
                self.assertEqual(err, "")
                report = json.loads(out)
                self.assertEqual(report["status"], "incomplete")
                self.assertEqual(report["reason"], "wal_sidecar_missing")
                self.assertIsNone(report["totals"])
                self.assertEqual(report["sources"], [])
                self.assertEqual(report["checks"], [])
                self.assertEqual(sorted(os.listdir(sub_dir)), before_entries)
                self.assertEqual(
                    {
                        entry: file_sha256(os.path.join(sub_dir, entry))
                        for entry in before_entries
                    },
                    before_hashes,
                )
                combined = (out + " " + err).upper()
                for sentinel in SENTINELS:
                    self.assertNotIn(sentinel.upper(), combined)

                # Also verify sqlite3.connect is never invoked during preflight refusal.
                with mock.patch(
                    "ingestion.quality.sqlite3.connect",
                    side_effect=AssertionError("sqlite3.connect must not be called"),
                ):
                    code2, out2, err2 = self.run_cli(
                        ["quality", "--db", wal_db, "--as-of", FIXED_AS_OF]
                    )
                self.assertEqual(code2, 2)
                self.assertEqual(err2, "")
                self.assertEqual(json.loads(out2)["reason"], "wal_sidecar_missing")

    def test_malformed_headers_and_companion_path_failures_refuse_safely(self):
        # 1. Empty 0-byte file, truncated header, bad magic with sentinel, unsupported version bytes.
        header_cases = (
            ("empty.sqlite", b""),
            ("truncated.sqlite", b"SQLite format 3\x00\x10\x00\x01\x01"),
            (
                "bad_magic.sqlite",
                ("NOT_SQLITE_" + SENTINEL_VIN).encode("utf-8").ljust(100, b"\x00"),
            ),
            (
                "bad_ver_12.sqlite",
                b"SQLite format 3\x00\x10\x00\x01\x02" + b"\x00" * 80,
            ),
            (
                "bad_ver_21.sqlite",
                b"SQLite format 3\x00\x10\x00\x02\x01" + b"\x00" * 80,
            ),
            (
                "bad_ver_00.sqlite",
                b"SQLite format 3\x00\x10\x00\x00\x00" + b"\x00" * 80,
            ),
        )
        for filename, payload in header_cases:
            with self.subTest(header_case=filename):
                sub_dir = os.path.join(self.directory, "hdr_" + filename)
                os.makedirs(sub_dir)
                target = os.path.join(sub_dir, filename)
                with open(target, "wb") as handle:
                    handle.write(payload)
                before_entries = sorted(os.listdir(sub_dir))
                with mock.patch(
                    "ingestion.quality.sqlite3.connect",
                    side_effect=AssertionError("sqlite3.connect must not be called"),
                ):
                    code, out, err = self.run_cli(
                        ["quality", "--db", target, "--as-of", FIXED_AS_OF]
                    )
                self.assertEqual(code, 2)
                self.assertEqual(err, "")
                report = json.loads(out)
                self.assertEqual(report["status"], "incomplete")
                self.assertEqual(report["reason"], "open_failed")
                self.assertEqual(sorted(os.listdir(sub_dir)), before_entries)
                for sentinel in SENTINELS:
                    self.assertNotIn(sentinel.upper(), (out + " " + err).upper())

        # 2. Directory or symlink passed as --db.
        dir_db = os.path.join(self.directory, "dir_as_db.sqlite")
        os.makedirs(dir_db)
        with mock.patch(
            "ingestion.quality.sqlite3.connect",
            side_effect=AssertionError("sqlite3.connect must not be called"),
        ):
            code_dir, out_dir, err_dir = self.run_cli(
                ["quality", "--db", dir_db, "--as-of", FIXED_AS_OF]
            )
        self.assertEqual(code_dir, 2)
        self.assertEqual(err_dir, "")
        self.assertEqual(json.loads(out_dir)["reason"], "open_failed")

        # 3. WAL companion is a directory, symlink, or unreadable file.
        sub_dir_comp, wal_db_comp = self.create_checkpointed_wal_fixture("comp_dir")
        os.remove(wal_db_comp + "-shm")
        os.mkdir(wal_db_comp + "-shm")
        with mock.patch(
            "ingestion.quality.sqlite3.connect",
            side_effect=AssertionError("sqlite3.connect must not be called"),
        ):
            code_cdir, out_cdir, err_cdir = self.run_cli(
                ["quality", "--db", wal_db_comp, "--as-of", FIXED_AS_OF]
            )
        self.assertEqual(code_cdir, 2)
        self.assertEqual(err_cdir, "")
        self.assertEqual(json.loads(out_cdir)["reason"], "wal_sidecar_missing")

        sub_dir_sym, wal_db_sym = self.create_checkpointed_wal_fixture("comp_sym")
        real_wal_copy = os.path.join(sub_dir_sym, "moved.wal")
        os.rename(wal_db_sym + "-wal", real_wal_copy)
        os.symlink(real_wal_copy, wal_db_sym + "-wal")
        with mock.patch(
            "ingestion.quality.sqlite3.connect",
            side_effect=AssertionError("sqlite3.connect must not be called"),
        ):
            code_csym, out_csym, err_csym = self.run_cli(
                ["quality", "--db", wal_db_sym, "--as-of", FIXED_AS_OF]
            )
        self.assertEqual(code_csym, 2)
        self.assertEqual(err_csym, "")
        self.assertEqual(json.loads(out_csym)["reason"], "wal_sidecar_missing")

        sub_dir_perm, wal_db_perm = self.create_checkpointed_wal_fixture("comp_perm")
        os.chmod(wal_db_perm + "-shm", 0)
        self.addCleanup(os.chmod, wal_db_perm + "-shm", 0o600)
        if os.geteuid() != 0:
            with mock.patch(
                "ingestion.quality.sqlite3.connect",
                side_effect=AssertionError("sqlite3.connect must not be called"),
            ):
                code_cperm, out_cperm, err_cperm = self.run_cli(
                    ["quality", "--db", wal_db_perm, "--as-of", FIXED_AS_OF]
                )
            self.assertEqual(code_cperm, 2)
            self.assertEqual(err_cperm, "")
            self.assertEqual(json.loads(out_cperm)["reason"], "wal_sidecar_missing")

        # 4. Rollback-format (01 01) database with stray -wal or -shm or -journal companion.
        for stray_suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(stray_rollback_companion=stray_suffix):
                rb_dir = os.path.join(self.directory, "rb_stray_" + stray_suffix.strip("-"))
                os.makedirs(rb_dir)
                rb_db = os.path.join(rb_dir, "vehicles.sqlite")
                rb_conn, _ = self.create_seeded_db(rb_db, wal=False)
                rb_conn.close()
                with open(rb_db + stray_suffix, "wb") as handle:
                    handle.write(b"stray companion bytes")
                before_rb_entries = sorted(os.listdir(rb_dir))
                code_rb, out_rb, err_rb = self.run_cli(
                    ["quality", "--db", rb_db, "--as-of", FIXED_AS_OF]
                )
                self.assertEqual(code_rb, 2)
                self.assertEqual(err_rb, "")
                self.assertEqual(json.loads(out_rb)["reason"], "open_failed")
                self.assertEqual(sorted(os.listdir(rb_dir)), before_rb_entries)

        # 5. Layout/file-identity change detected around snapshot establishment.
        sub_dir_race, wal_db_race = self.create_checkpointed_wal_fixture("comp_race")
        real_inspect = quality._inspect_layout
        inspect_calls = [0]

        def mutated_inspect(path):
            result = real_inspect(path)
            inspect_calls[0] += 1
            if inspect_calls[0] == 2:
                # Simulate companion inode replacement between preflight and post-snapshot check.
                return (result[0], result[1], result[2], (result[3][0], result[3][1] + 1))
            return result

        with mock.patch("ingestion.quality._inspect_layout", side_effect=mutated_inspect):
            code_race, out_race, err_race = self.run_cli(
                ["quality", "--db", wal_db_race, "--as-of", FIXED_AS_OF]
            )
        self.assertEqual(code_race, 2)
        self.assertEqual(err_race, "")
        self.assertEqual(json.loads(out_race)["reason"], "open_failed")

    def test_rollback_backup_and_live_wal_read_without_immutable_or_logical_mutation(self):
        # 1. Positive live WAL case with WAL-only committed rows and controlled writer commit.
        live_dir = os.path.join(self.directory, "live_wal")
        os.makedirs(live_dir)
        live_db = os.path.join(live_dir, "vehicles.sqlite")
        writer, salt = self.create_seeded_db(live_db, wal=True)
        self.add_event(
            writer,
            salt,
            CRIME_SOURCE_ID,
            "C1",
            address="2205 N EXAMPLE AVE",
            latitude=41.88,
            longitude=-87.63,
            case_key="RD100",
        )
        geocode(writer)
        r_crime = start_run(writer, CRIME_SOURCE_ID, {"source": CRIME_SOURCE_ID})
        finish_run(writer, r_crime, "complete", "traversal_complete")
        r_cpd = start_run(
            writer, CPD_SOURCE_ID, {"source": CPD_SOURCE_ID, "record_type": ""}
        )
        finish_run(writer, r_cpd, "complete", "traversal_complete")

        # Checkpoint existing pages to main DB, then disable autocheckpoint so the next
        # committed row resides solely in the -wal companion file.
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        writer.execute("PRAGMA wal_autocheckpoint = 0").fetchall()
        main_size_before = os.path.getsize(live_db)

        self.add_event(
            writer,
            salt,
            CPD_SOURCE_ID,
            "T_WAL_ONLY",
            record_type="TOW",
            occurred_at="2026-09-16",
            occurred_date="2026-09-16",
            address="2205 N EXAMPLE AVE",
            latitude=41.88,
            longitude=-87.63,
            location_method="block-centroid",
            seen_at="2026-10-08T10:00:00Z",
        )
        self.assertEqual(os.path.getsize(live_db), main_size_before)
        self.assertGreater(os.path.getsize(live_db + "-wal"), 0)

        connect_uris = []
        real_sqlite_connect = sqlite3.connect

        def spy_connect(database, *args, **kwargs):
            connect_uris.append(str(database))
            return real_sqlite_connect(database, *args, **kwargs)

        stop_calls = [0]

        def writer_commit_mid_audit():
            stop_calls[0] += 1
            if stop_calls[0] == 2:
                # Snapshot is already established; commit a third event and recompute centroids
                # on the writer to verify multi-table snapshot isolation across queries.
                self.add_event(
                    writer,
                    salt,
                    CRIME_SOURCE_ID,
                    "C2_MID_AUDIT",
                    address="2205 N EXAMPLE AVE",
                    latitude=41.90,
                    longitude=-87.65,
                )
                geocode(writer)
            return False

        with mock.patch("ingestion.quality.sqlite3.connect", side_effect=spy_connect):
            first_live = quality.run_quality(
                live_db, as_of=FIXED_AS_OF, should_stop=writer_commit_mid_audit
            )
            second_live = quality.run_quality(live_db, as_of=FIXED_AS_OF)

        self.assertTrue(connect_uris)
        for uri in connect_uris:
            self.assertIn("mode=ro", uri)
            self.assertNotIn("immutable", uri)

        # First report sees the WAL-only row (raw_total=2) and stays isolated from C2_MID_AUDIT.
        self.assertEqual(first_live["status"], "pass")
        self.assertEqual(first_live["reason"], "checks_passed")
        self.assertEqual(first_live["counting"]["raw_total"], 2)
        self.assertEqual(source_by_id(first_live, CPD_SOURCE_ID)["raw_total"], 1)
        self.assertEqual(source_by_id(first_live, CRIME_SOURCE_ID)["raw_total"], 1)

        # Second report sees the committed C2_MID_AUDIT row (raw_total=3).
        self.assertEqual(second_live["status"], "pass")
        self.assertEqual(second_live["counting"]["raw_total"], 3)
        self.assertEqual(source_by_id(second_live, CRIME_SOURCE_ID)["raw_total"], 2)

        # Verify logical database rows on the live writer were never modified by quality.
        logical_count = writer.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(logical_count, 3)

        # 2. Positive standalone rollback-mode backup derived from the live WAL database.
        backup_dir = os.path.join(self.directory, "rollback_backup")
        os.makedirs(backup_dir)
        backup_db = os.path.join(backup_dir, "vehicles-backup.sqlite")
        backup_conn = sqlite3.connect(backup_db)
        writer.backup(backup_conn)
        backup_conn.close()
        writer.close()

        # Convert backup to rollback journal mode (01 01) and remove any tempdir sidecars.
        prep_conn = sqlite3.connect(backup_db, isolation_level=None)
        prep_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        prep_conn.execute("PRAGMA journal_mode = DELETE").fetchall()
        prep_conn.close()
        for suffix in ("-wal", "-shm"):
            if os.path.exists(backup_db + suffix):
                os.remove(backup_db + suffix)

        self.assertEqual(os.listdir(backup_dir), ["vehicles-backup.sqlite"])
        with open(backup_db, "rb") as handle:
            self.assertEqual(handle.read(100)[18:20], b"\x01\x01")
        backup_hash_before = file_sha256(backup_db)

        backup_uris = []

        def spy_backup_connect(database, *args, **kwargs):
            backup_uris.append(str(database))
            return real_sqlite_connect(database, *args, **kwargs)

        with mock.patch(
            "ingestion.quality.sqlite3.connect", side_effect=spy_backup_connect
        ):
            code_b1, out_b1, err_b1 = self.run_cli(
                ["quality", "--db", backup_db, "--as-of", FIXED_AS_OF]
            )
            code_b2, out_b2, err_b2 = self.run_cli(
                ["quality", "--db", backup_db, "--as-of", FIXED_AS_OF]
            )

        self.assertEqual(code_b1, 0)
        self.assertEqual(code_b2, 0)
        self.assertEqual(err_b1, "")
        self.assertEqual(err_b2, "")
        self.assertEqual(out_b1, out_b2)
        backup_report = json.loads(out_b1)
        self.assertEqual(backup_report["status"], "pass")
        self.assertEqual(backup_report["counting"]["raw_total"], 3)
        self.assertEqual(os.listdir(backup_dir), ["vehicles-backup.sqlite"])
        self.assertEqual(file_sha256(backup_db), backup_hash_before)
        for uri in backup_uris:
            self.assertIn("mode=ro", uri)
            self.assertNotIn("immutable", uri)


class NumericValidationAndTtlTests(QualityBaseTestCase):
    def test_import_run_counters_require_nonnegative_sqlite_integers(self):
        counter_columns = ("pages_committed", "rows_seen", "rows_written")
        invalid_cases = (
            ("sentinel_text", "SENTINEL_CNT_TXT_" + SENTINEL_VIN, "text"),
            ("sentinel_blob", ("SENTINEL_CNT_BLOB_" + SENTINEL_PLATE).encode("utf-8"), "blob"),
            ("negative_float", -0.5, "real"),
            ("fractional_float", 12.75, "real"),
            ("huge_float", 1e50, "real"),
            ("inf_float", float("inf"), "real"),
            ("minus_one", -1, "integer"),
            ("min_int64", -(2**63), "integer"),
        )
        for col in counter_columns:
            for label, bad_val, expected_type in invalid_cases:
                with self.subTest(column=col, case=label):
                    db_file = os.path.join(
                        self.directory, "cnt_{}_{}.sqlite".format(col, label)
                    )
                    conn, _ = self.create_seeded_db(db_file)
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
                        "pages_committed, rows_seen, rows_written, schema_version, query_signature) "
                        "VALUES ('r_bad', ?, 'complete', ?, ?, 1, 1, 1, '1', ?)",
                        (
                            CRIME_SOURCE_ID,
                            FIXED_AS_OF,
                            FIXED_AS_OF,
                            json.dumps({"source": CRIME_SOURCE_ID}),
                        ),
                    )
                    conn.execute(
                        "UPDATE import_runs SET {} = ? WHERE id = 'r_bad'".format(col),
                        (bad_val,),
                    )
                    actual_type = conn.execute(
                        "SELECT typeof({}) FROM import_runs WHERE id = 'r_bad'".format(col)
                    ).fetchone()[0]
                    self.assertEqual(actual_type, expected_type)
                    conn.execute("COMMIT")
                    conn.close()

                    code, out, err = self.run_cli(
                        ["quality", "--db", db_file, "--as-of", FIXED_AS_OF]
                    )
                    self.assertEqual(code, 1)
                    self.assertEqual(err, "")
                    report = json.loads(out)
                    self.assertEqual(report["status"], "fail")
                    run_check = check_by_id(report, "import_runs_valid")
                    self.assertEqual(run_check["status"], "fail")
                    self.assertEqual(run_check["affected_records"], 1)
                    self.assertEqual(
                        run_check["details"]["negative_or_null_run_counts"], 1
                    )
                    combined = (out + " " + err).upper()
                    self.assertNotIn("TRACEBACK", combined)
                    for sentinel in SENTINELS:
                        self.assertNotIn(sentinel.upper(), combined)

        # Multiple bad counters on the same run count once under negative_or_null_run_counts.
        multi_db = os.path.join(self.directory, "cnt_multi_bad.sqlite")
        conn, _ = self.create_seeded_db(multi_db)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
            "pages_committed, rows_seen, rows_written, schema_version, query_signature) "
            "VALUES ('r_multi', ?, 'complete', ?, ?, ?, ?, ?, '1', ?)",
            (
                CRIME_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
                -0.5,
                "SENTINEL_CNT_" + SENTINEL_VIN,
                b"SENTINEL_BLOB",
                json.dumps({"source": CRIME_SOURCE_ID}),
            ),
        )
        conn.execute("COMMIT")
        conn.close()
        code_m, out_m, err_m = self.run_cli(
            ["quality", "--db", multi_db, "--as-of", FIXED_AS_OF]
        )
        self.assertEqual(code_m, 1)
        self.assertEqual(err_m, "")
        run_check_m = check_by_id(json.loads(out_m), "import_runs_valid")
        self.assertEqual(run_check_m["details"]["negative_or_null_run_counts"], 1)

        # Permitted integer boundaries: 0 and max signed 64-bit integer (2**63 - 1).
        bound_db = os.path.join(self.directory, "cnt_bounds_ok.sqlite")
        conn, _ = self.create_seeded_db(bound_db)
        max_i64 = 2**63 - 1
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
            "pages_committed, rows_seen, rows_written, schema_version, query_signature) "
            "VALUES "
            "('r_zero', ?, 'complete', ?, ?, 0, 0, 0, '1', ?), "
            "('r_max', ?, 'complete', ?, ?, ?, ?, ?, '1', ?)",
            (
                CRIME_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
                json.dumps({"source": CRIME_SOURCE_ID}),
                CPD_SOURCE_ID,
                FIXED_AS_OF,
                FIXED_AS_OF,
                max_i64,
                max_i64,
                max_i64,
                json.dumps({"source": CPD_SOURCE_ID}),
            ),
        )
        types_row = conn.execute(
            "SELECT typeof(pages_committed), typeof(rows_seen), typeof(rows_written) "
            "FROM import_runs WHERE id = 'r_max'"
        ).fetchone()
        self.assertEqual(tuple(types_row), ("integer", "integer", "integer"))
        conn.execute("COMMIT")
        conn.close()

        code_ok, out_ok, err_ok = self.run_cli(
            ["quality", "--db", bound_db, "--as-of", FIXED_AS_OF]
        )
        self.assertEqual(code_ok, 0)
        self.assertEqual(err_ok, "")
        report_ok = json.loads(out_ok)
        self.assertEqual(report_ok["status"], "pass")
        self.assertEqual(
            check_by_id(report_ok, "import_runs_valid")["details"][
                "negative_or_null_run_counts"
            ],
            0,
        )

    def test_null_import_run_counters_in_malformed_nullable_schema_fail_invariant(self):
        for col in ("pages_committed", "rows_seen", "rows_written"):
            with self.subTest(null_column=col):
                null_db = os.path.join(self.directory, "null_cnt_{}.sqlite".format(col))
                conn, _ = self.create_seeded_db(null_db)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DROP TABLE import_runs")
                conn.execute(
                    """
                    CREATE TABLE import_runs (
                      id               TEXT PRIMARY KEY,
                      source_id        TEXT,
                      status           TEXT,
                      started_at       TEXT,
                      heartbeat_at     TEXT,
                      finished_at      TEXT,
                      requested_from   TEXT,
                      requested_to     TEXT,
                      page_budget      INTEGER,
                      pages_committed  INTEGER,
                      rows_seen        INTEGER,
                      rows_written     INTEGER,
                      reason           TEXT,
                      schema_version   TEXT,
                      query_signature  TEXT,
                      cursor           TEXT
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
                    "pages_committed, rows_seen, rows_written, schema_version, query_signature) "
                    "VALUES ('r_null', ?, 'complete', ?, ?, 0, 0, 0, '1', ?)",
                    (
                        CRIME_SOURCE_ID,
                        FIXED_AS_OF,
                        FIXED_AS_OF,
                        json.dumps({"source": CRIME_SOURCE_ID}),
                    ),
                )
                conn.execute(
                    "UPDATE import_runs SET {} = NULL WHERE id = 'r_null'".format(col)
                )
                actual_type = conn.execute(
                    "SELECT typeof({}) FROM import_runs WHERE id = 'r_null'".format(col)
                ).fetchone()[0]
                self.assertEqual(actual_type, "null")
                conn.execute("COMMIT")
                conn.close()

                code, out, err = self.run_cli(
                    ["quality", "--db", null_db, "--as-of", FIXED_AS_OF]
                )
                self.assertEqual(code, 1)
                self.assertEqual(err, "")
                report = json.loads(out)
                self.assertEqual(report["status"], "fail")
                run_check = check_by_id(report, "import_runs_valid")
                self.assertEqual(run_check["status"], "fail")
                self.assertEqual(run_check["details"]["negative_or_null_run_counts"], 1)

    def test_ttl_valid_boundaries_and_four_digit_year_cutoffs(self):
        # 1. TTL = 0 boundary: exact match is recent, 1 second older is stale.
        zero_db = os.path.join(self.directory, "ttl_zero.sqlite")
        conn, salt = self.create_seeded_db(zero_db)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE sources SET freshness_ttl_seconds = 0 WHERE id = ?",
            (CPD_SOURCE_ID,),
        )
        ttl_type = conn.execute(
            "SELECT typeof(freshness_ttl_seconds) FROM sources WHERE id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()[0]
        self.assertEqual(ttl_type, "integer")
        conn.execute("COMMIT")
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T_EXACT",
            seen_at=FIXED_AS_OF,
        )
        self.add_event(
            conn,
            salt,
            CPD_SOURCE_ID,
            "T_OLDER",
            seen_at="2026-10-08T17:59:59Z",
        )
        conn.close()

        report_zero = quality.run_quality(zero_db, as_of=FIXED_AS_OF)
        self.assertEqual(report_zero["status"], "pass")
        cpd_zero = source_by_id(report_zero, CPD_SOURCE_ID)["freshness"]
        self.assertEqual(cpd_zero["ttl_seconds"], 0)
        self.assertEqual(cpd_zero["cutoff_utc"], FIXED_AS_OF)
        self.assertEqual(cpd_zero["recent_observation_count"], 1)
        self.assertEqual(cpd_zero["stale_count"], 1)
        self.assertEqual(cpd_zero["not_applicable_count"], 0)

        crime_null = source_by_id(report_zero, CRIME_SOURCE_ID)["freshness"]
        self.assertIsNone(crime_null["ttl_seconds"])
        self.assertIsNone(crime_null["cutoff_utc"])

        # 2. Multi-century TTL producing a year < 1000 formats with explicit 4-digit year
        # and exact minimum representable datetime (0001-01-01T00:00:00Z).
        as_of_dt = datetime(2026, 10, 8, 18, 0, 0, tzinfo=timezone.utc)
        target_500_dt = datetime(500, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        ttl_year_500 = int((as_of_dt - target_500_dt).total_seconds())
        min_dt = datetime(1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        max_valid_ttl = int((as_of_dt - min_dt).total_seconds())

        for ttl_val, expected_cutoff in (
            (ttl_year_500, "0500-01-01T00:00:00Z"),
            (max_valid_ttl, "0001-01-01T00:00:00Z"),
        ):
            with self.subTest(valid_large_ttl=ttl_val):
                conn = sqlite3.connect(zero_db, isolation_level=None)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "UPDATE sources SET freshness_ttl_seconds = ? WHERE id = ?",
                    (ttl_val, CPD_SOURCE_ID),
                )
                conn.execute("COMMIT")
                conn.close()

                rep = quality.run_quality(zero_db, as_of=FIXED_AS_OF)
                self.assertEqual(rep["status"], "pass")
                fresh = source_by_id(rep, CPD_SOURCE_ID)["freshness"]
                self.assertEqual(fresh["ttl_seconds"], ttl_val)
                self.assertEqual(fresh["cutoff_utc"], expected_cutoff)
                self.assertEqual(len(fresh["cutoff_utc"]), 20)
                self.assertEqual(fresh["recent_observation_count"], 2)
                self.assertEqual(fresh["stale_count"], 0)

    def test_invalid_or_overflowing_ttl_returns_sanitized_incomplete_report(self):
        as_of_dt = datetime(2026, 10, 8, 18, 0, 0, tzinfo=timezone.utc)
        min_dt = datetime(1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        overflow_by_one_ttl = int((as_of_dt - min_dt).total_seconds()) + 1

        invalid_ttls = (
            ("sentinel_text", "SENTINEL_TTL_TXT_" + SENTINEL_VIN, "text"),
            ("sentinel_blob", ("SENTINEL_TTL_BLOB_" + SENTINEL_PLATE).encode("utf-8"), "blob"),
            ("negative_float", -0.5, "real"),
            ("positive_float", 0.5, "real"),
            ("fractional_ttl", 172800.5, "real"),
            ("huge_float", 1e50, "real"),
            ("inf_float", float("inf"), "real"),
            ("minus_one", -1, "integer"),
            ("min_int64", -(2**63), "integer"),
            ("cutoff_overflow_by_one", overflow_by_one_ttl, "integer"),
            ("huge_int", 10**15, "integer"),
            ("max_int64", 2**63 - 1, "integer"),
        )
        for label, bad_ttl, expected_type in invalid_ttls:
            with self.subTest(ttl_case=label):
                db_file = os.path.join(self.directory, "ttl_bad_{}.sqlite".format(label))
                conn, salt = self.create_seeded_db(db_file)
                self.add_event(conn, salt, CPD_SOURCE_ID, "T1", seen_at=FIXED_AS_OF)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "UPDATE sources SET freshness_ttl_seconds = ? WHERE id = ?",
                    (bad_ttl, CPD_SOURCE_ID),
                )
                actual_type = conn.execute(
                    "SELECT typeof(freshness_ttl_seconds) FROM sources WHERE id = ?",
                    (CPD_SOURCE_ID,),
                ).fetchone()[0]
                self.assertEqual(actual_type, expected_type)
                conn.execute("COMMIT")
                conn.close()

                code, out, err = self.run_cli(
                    ["quality", "--db", db_file, "--as-of", FIXED_AS_OF]
                )
                self.assertEqual(code, 2)
                self.assertEqual(err, "")
                report = json.loads(out)
                self.assertEqual(report["status"], "incomplete")
                self.assertEqual(report["reason"], "invalid_stored_value")
                self.assertIsNone(report["totals"])
                self.assertEqual(report["sources"], [])
                self.assertEqual(report["checks"], [])
                combined = (out + " " + err).upper()
                self.assertNotIn("TRACEBACK", combined)
                for sentinel in SENTINELS:
                    self.assertNotIn(sentinel.upper(), combined)

        # Integral float (172800.0) stored with REAL storage class in a REAL-affinity column.
        real_ttl_db = os.path.join(self.directory, "ttl_real_affinity.sqlite")
        conn, _ = self.create_seeded_db(real_ttl_db)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DROP TABLE sources")
        conn.execute(
            """
            CREATE TABLE sources (
              id                    TEXT PRIMARY KEY,
              name                  TEXT NOT NULL,
              url                   TEXT,
              coverage              TEXT NOT NULL DEFAULT '',
              freshness_ttl_seconds REAL
            )
            """
        )
        conn.execute(
            "INSERT INTO sources (id, name, url, coverage, freshness_ttl_seconds) "
            "VALUES (?, 'Crimes', '', '', NULL), (?, 'CPD', '', '', 172800.0)",
            (CRIME_SOURCE_ID, CPD_SOURCE_ID),
        )
        real_type = conn.execute(
            "SELECT typeof(freshness_ttl_seconds) FROM sources WHERE id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()[0]
        self.assertEqual(real_type, "real")
        conn.execute("COMMIT")
        conn.close()

        code_r, out_r, err_r = self.run_cli(
            ["quality", "--db", real_ttl_db, "--as-of", FIXED_AS_OF]
        )
        self.assertEqual(code_r, 2)
        self.assertEqual(err_r, "")
        rep_r = json.loads(out_r)
        self.assertEqual(rep_r["status"], "incomplete")
        self.assertEqual(rep_r["reason"], "invalid_stored_value")

    def test_final_exception_boundary_sanitizes_sentinel_exceptions(self):
        conn, _ = self.create_seeded_db()
        conn.close()

        for exc in (
            ValueError("value leak " + SENTINEL_VIN),
            TypeError("type leak " + SENTINEL_PLATE),
            OverflowError("overflow leak " + SENTINEL_CURSOR),
        ):
            with self.subTest(exception=type(exc).__name__):
                with mock.patch(
                    "ingestion.quality._check_entry", side_effect=exc
                ):
                    code, out, err = self.run_cli(
                        ["quality", "--db", self.db_path, "--as-of", FIXED_AS_OF]
                    )
                self.assertEqual(code, 2)
                self.assertEqual(err, "")
                report = json.loads(out)
                self.assertEqual(report["status"], "incomplete")
                self.assertEqual(report["reason"], "invalid_stored_value")
                self.assertIsNone(report["totals"])
                self.assertEqual(report["sources"], [])
                self.assertEqual(report["checks"], [])
                combined = (out + " " + err).upper()
                self.assertNotIn("TRACEBACK", combined)
                for sentinel in SENTINELS:
                    self.assertNotIn(sentinel.upper(), combined)


if __name__ == "__main__":
    unittest.main()
