"""Synthetic verification tests for scripts/backup.py.

Tests cover:
1. Bounded online backup on an active WAL database with open connections.
2. Strict permission enforcement (0700 parent directory, 0600 backup file).
3. Refusal to overwrite existing destination files or target the active database.
4. Conversion of finished backup to offline rollback mode (01 01) without WAL/SHM sidecars.
5. Preservation of public_id_salt, import_runs, and row counts across backup and restore.
6. Non-exposure of secret salt values or private row keys in CLI stdout/stderr.
7. Safe retention pruning restricted strictly to verified owned CVA backup files.
8. Compatibility of the finished backup with ingestion.quality read-only audit.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import signal
import sqlite3
import stat
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.db import EventRecord, connect, ensure_salt, upsert_event
from ingestion.normalize import block_key as normalize_block_key
from ingestion.quality import run_quality
import scripts.backup as bkp_mod
from scripts.backup import (
    BackupError,
    BackupInterruptedError,
    BackupTimeoutError,
    CVA_APPLICATION_ID,
    JOURNAL_ROLLBACK,
    create_backup,
    is_owned_backup_file,
    main as backup_main,
    prune_backups,
    verify_backup,
)


def _compute_public_id(salt: str, source_id: str, row_key: str) -> str:
    raw = f"{salt}|{source_id}|{row_key}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


class BackupAndRestoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="cva-backup-test-")
        self.db_path = os.path.join(self.temp_dir, "live", "vehicles.sqlite")
        self.backup_dir = os.path.join(self.temp_dir, "backups")
        self.conn = connect(self.db_path)
        self.secret_salt = "SYNTHETIC_SECRET_SALT_VALUE_DO_NOT_PRINT_99887766"
        self.conn.execute(
            "UPDATE schema_meta SET value = ? WHERE key = 'public_id_salt'",
            (self.secret_salt,),
        )
        self._seed_synthetic_data()

    def tearDown(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _seed_synthetic_data(self) -> None:
        salt = ensure_salt(self.conn)
        self.assertEqual(salt, self.secret_salt)

        self.conn.execute("BEGIN IMMEDIATE")
        # Insert synthetic crime event
        crime_rec = EventRecord(
            source_id=CRIME_SOURCE_ID,
            source_row_key="SYNTH-CRIME-ROW-001",
            record_type="STLVEH",
            occurred_at="2026-09-15T10:30:00",
            occurred_date="2026-09-15",
            block="001XX N STATE ST",
            block_key=normalize_block_key("001XX N STATE ST"),
            latitude=41.8840,
            longitude=-87.6278,
            location_method="source",
            description="THEFT: AUTOMOBILE",
            case_key="SYNTHCASE001",
        )
        upsert_event(
            self.conn,
            crime_rec,
            _compute_public_id(salt, CRIME_SOURCE_ID, crime_rec.source_row_key),
            authoritative_location=True,
            seen_at="2026-09-20T12:00:00Z",
        )

        # Insert synthetic CPD event
        cpd_rec = EventRecord(
            source_id=CPD_SOURCE_ID,
            source_row_key="SYNTH-CPD-ROW-002",
            record_type="TOW",
            occurred_at="2026-09-16",
            occurred_date="2026-09-16",
            block="002XX W MADISON ST",
            block_key=normalize_block_key("002XX W MADISON ST"),
            latitude=None,
            longitude=None,
            location_method="unmapped",
            description="MUNICIPAL TOW",
            vehicle_make="TOYOTA",
            vehicle_year=2020,
        )
        upsert_event(
            self.conn,
            cpd_rec,
            _compute_public_id(salt, CPD_SOURCE_ID, cpd_rec.source_row_key),
            authoritative_location=False,
            seen_at="2026-09-20T12:05:00Z",
        )

        # Insert synthetic import runs
        self.conn.execute(
            """INSERT INTO import_runs (
                id, source_id, status, started_at, heartbeat_at, finished_at,
                requested_from, requested_to, page_budget, pages_committed,
                rows_seen, rows_written, reason, query_signature, cursor
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "synth-run-crime-1",
                CRIME_SOURCE_ID,
                "complete",
                "2026-09-20T11:55:00Z",
                "2026-09-20T12:00:00Z",
                "2026-09-20T12:00:00Z",
                "2026-09-01",
                "2026-09-20",
                5,
                1,
                1,
                1,
                "traversal_complete",
                '{"source":"chicago-crimes"}',
                '{"offset":1}',
            ),
        )
        self.conn.execute(
            """INSERT INTO import_runs (
                id, source_id, status, started_at, heartbeat_at, finished_at,
                requested_from, requested_to, page_budget, pages_committed,
                rows_seen, rows_written, reason, query_signature, cursor
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "synth-run-cpd-1",
                CPD_SOURCE_ID,
                "partial",
                "2026-09-20T12:01:00Z",
                "2026-09-20T12:05:00Z",
                "2026-09-20T12:05:00Z",
                None,
                None,
                10,
                2,
                20,
                1,
                "budget_reached",
                '{"record_type":"","sortdir":"ASC"}',
                '{"committed_page":2,"frontier_date":"2026-09-16"}',
            ),
        )
        self.conn.execute("COMMIT")

    def test_online_backup_active_wal_permissions_and_offline_mode(self) -> None:
        # Ensure live database is actively in WAL mode with open handle
        self.assertTrue(os.path.exists(self.db_path + "-wal"))
        self.assertTrue(os.path.exists(self.db_path + "-shm"))

        out_path = os.path.join(self.backup_dir, "cva-backup-20261011T100000Z-aaaa1111.sqlite")
        result = create_backup(self.db_path, out_path)

        self.assertEqual(result["status"], "ok")
        self.assertTrue(os.path.isfile(out_path))

        # Check permissions: 0700 parent, 0600 file
        dir_mode = stat.S_IMODE(os.stat(self.backup_dir).st_mode)
        file_mode = stat.S_IMODE(os.stat(out_path).st_mode)
        self.assertEqual(dir_mode, 0o700)
        self.assertEqual(file_mode, 0o600)

        # Check that finished backup is in offline rollback mode (01 01) with no sidecars
        self.assertFalse(os.path.exists(out_path + "-wal"))
        self.assertFalse(os.path.exists(out_path + "-shm"))
        self.assertFalse(os.path.exists(out_path + "-journal"))
        with open(out_path, "rb") as f:
            header = f.read(100)
        self.assertEqual(header[18:20], JOURNAL_ROLLBACK)
        self.assertEqual(int.from_bytes(header[68:72], "big"), CVA_APPLICATION_ID)

        # Verify that ingestion.quality passes on the offline backup
        q_report = run_quality(out_path, as_of="2026-09-21T00:00:00Z")
        self.assertEqual(q_report["status"], "pass")

    def test_restore_preserves_salt_public_ids_and_runs_without_printing_secrets(self) -> None:
        out_path = os.path.join(self.backup_dir, "cva-backup-20261011T100500Z-bbbb2222.sqlite")
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()

        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            code = backup_main(["--db", self.db_path, "--output", out_path])

        self.assertEqual(code, 0)
        cli_output = stdout_buf.getvalue() + stderr_buf.getvalue()

        # Secret salt and private keys must never appear in output
        self.assertNotIn(self.secret_salt, cli_output)
        self.assertNotIn("SYNTH-CRIME-ROW-001", cli_output)
        self.assertNotIn("SYNTH-CPD-ROW-002", cli_output)
        self.assertNotIn("SYNTHCASE001", cli_output)

        parsed = json.loads(stdout_buf.getvalue())
        self.assertTrue(parsed["verification"]["salt_verified"])
        self.assertEqual(parsed["verification"]["tables"]["events"], 2)
        self.assertEqual(parsed["verification"]["tables"]["import_runs"], 2)

        # Simulate restoration to a fresh isolated directory
        restored_path = os.path.join(self.temp_dir, "restored", "vehicles.sqlite")
        os.makedirs(os.path.dirname(restored_path), exist_ok=True)
        shutil.copy2(out_path, restored_path)

        restored_conn = connect(restored_path)
        try:
            restored_salt = ensure_salt(restored_conn)
            self.assertEqual(restored_salt, self.secret_salt)

            orig_events = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT public_id, source_id, record_type, occurred_date FROM events ORDER BY public_id"
                ).fetchall()
            ]
            rest_events = [
                dict(r)
                for r in restored_conn.execute(
                    "SELECT public_id, source_id, record_type, occurred_date FROM events ORDER BY public_id"
                ).fetchall()
            ]
            self.assertEqual(orig_events, rest_events)

            orig_runs = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT id, source_id, status, reason, pages_committed FROM import_runs ORDER BY id"
                ).fetchall()
            ]
            rest_runs = [
                dict(r)
                for r in restored_conn.execute(
                    "SELECT id, source_id, status, reason, pages_committed FROM import_runs ORDER BY id"
                ).fetchall()
            ]
            self.assertEqual(orig_runs, rest_runs)
        finally:
            restored_conn.close()

    def test_refuses_overwrite_and_same_file(self) -> None:
        out_path = os.path.join(self.backup_dir, "cva-backup-20261011T101000Z-cccc3333.sqlite")
        create_backup(self.db_path, out_path)

        # Second attempt to same destination must fail without corrupting existing backup
        with self.assertRaises(BackupError):
            create_backup(self.db_path, out_path)

        # Verify original backup is still intact
        v = verify_backup(out_path, expected_salt=self.secret_salt)
        self.assertEqual(v["quick_check"], "ok")

        # Attempting to overwrite source DB must fail
        with self.assertRaises(BackupError):
            create_backup(self.db_path, self.db_path)

    def test_retention_prunes_only_owned_backups(self) -> None:
        os.makedirs(self.backup_dir, mode=0o700, exist_ok=True)

        # Create 3 genuine owned backups with distinct timestamps
        b1 = os.path.join(self.backup_dir, "cva-backup-20261009T010000Z-1111.sqlite")
        b2 = os.path.join(self.backup_dir, "cva-backup-20261010T010000Z-2222.sqlite")
        b3 = os.path.join(self.backup_dir, "cva-backup-20261011T010000Z-3333.sqlite")
        create_backup(self.db_path, b1)
        os.utime(b1, (1000, 1000))
        create_backup(self.db_path, b2)
        os.utime(b2, (2000, 2000))
        create_backup(self.db_path, b3)
        os.utime(b3, (3000, 3000))

        # Create non-owned files in the same directory that must NOT be deleted:
        # 1. A plain text file
        notes_file = os.path.join(self.backup_dir, "operator-notes.txt")
        with open(notes_file, "w", encoding="utf-8") as f:
            f.write("keep me")

        # 2. Another SQLite database not named cva-backup-*
        other_sqlite = os.path.join(self.backup_dir, "manual-snapshot.sqlite")
        shutil.copy2(b1, other_sqlite)

        # 3. A file named like a backup but without CVA_APPLICATION_ID
        impostor_backup = os.path.join(
            self.backup_dir, "cva-backup-20261001T010000Z-fake.sqlite"
        )
        fake_conn = sqlite3.connect(impostor_backup)
        fake_conn.execute("CREATE TABLE t (x INT)")
        fake_conn.close()
        os.utime(impostor_backup, (500, 500))

        self.assertTrue(is_owned_backup_file(b1))
        self.assertFalse(is_owned_backup_file(notes_file))
        self.assertFalse(is_owned_backup_file(other_sqlite))
        self.assertFalse(is_owned_backup_file(impostor_backup))

        # Prune with keep=2
        res = prune_backups(self.backup_dir, keep=2, active_db_path=self.db_path)
        self.assertEqual(len(res["retained"]), 2)
        self.assertEqual(res["pruned"], [b1])

        # b1 was pruned; b2 and b3 retained
        self.assertFalse(os.path.exists(b1))
        self.assertTrue(os.path.exists(b2))
        self.assertTrue(os.path.exists(b3))

        # Non-owned files untouched
        self.assertTrue(os.path.exists(notes_file))
        self.assertTrue(os.path.exists(other_sqlite))
        self.assertTrue(os.path.exists(impostor_backup))

    def test_truncated_newer_file_and_keep1_retains_old_valid(self) -> None:
        os.makedirs(self.backup_dir, mode=0o700, exist_ok=True)

        # 1. Create a genuine, valid older backup
        old_valid = os.path.join(self.backup_dir, "cva-backup-20261010T010000Z-1111.sqlite")
        create_backup(self.db_path, old_valid)
        os.utime(old_valid, (1000, 1000))
        self.assertTrue(os.path.exists(old_valid))

        # 2. Create a 100-byte truncated file that satisfies header ownership (prefix, rollback mode, app id)
        # but is completely truncated/corrupt as a database
        corrupt_newer = os.path.join(self.backup_dir, "cva-backup-20261011T010000Z-2222.sqlite")
        header_bytes = bytearray(100)
        header_bytes[:16] = b"SQLite format 3\x00"
        header_bytes[18:20] = JOURNAL_ROLLBACK
        header_bytes[68:72] = CVA_APPLICATION_ID.to_bytes(4, "big")
        with open(corrupt_newer, "wb") as f:
            f.write(header_bytes)
        os.chmod(corrupt_newer, 0o600)
        os.utime(corrupt_newer, (2000, 2000))

        # 3. Add an unowned file that must not be deleted
        notes_file = os.path.join(self.backup_dir, "unowned-notes.txt")
        with open(notes_file, "w", encoding="utf-8") as f:
            f.write("do not delete")

        # Prior header-only check accepts corrupt_newer as owned
        self.assertTrue(is_owned_backup_file(corrupt_newer))
        self.assertTrue(is_owned_backup_file(old_valid))
        self.assertFalse(is_owned_backup_file(notes_file))

        # 4. Prune with keep=1
        res = prune_backups(self.backup_dir, keep=1, active_db_path=self.db_path)

        # Old valid backup MUST be retained and NOT pruned
        self.assertIn(old_valid, res["retained"])
        self.assertNotIn(old_valid, res["pruned"])
        self.assertTrue(os.path.exists(old_valid))

        # Corrupt newer file must never evict the valid backup and is never counted toward keep
        self.assertNotIn(corrupt_newer, res["retained"])
        self.assertTrue(os.path.exists(corrupt_newer))

        # Unowned file must not be deleted
        self.assertTrue(os.path.exists(notes_file))

    def test_concurrent_commit_between_expectation_read_and_copy(self) -> None:
        out_path = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-concurrent.sqlite")

        # Snapshot before concurrent write has 2 events
        initial_events_cnt = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(initial_events_cnt, 2)

        def commit_new_event() -> None:
            # Open a separate writer connection to simulate concurrent write in active WAL
            writer = connect(self.db_path)
            try:
                new_rec = EventRecord(
                    source_id=CRIME_SOURCE_ID,
                    source_row_key="SYNTH-CRIME-ROW-CONCURRENT-999",
                    record_type="STLVEH",
                    occurred_at="2026-09-17T14:00:00",
                    occurred_date="2026-09-17",
                    block="003XX S MICHIGAN AVE",
                    block_key=normalize_block_key("003XX S MICHIGAN AVE"),
                    latitude=41.8800,
                    longitude=-87.6240,
                    location_method="source",
                    description="THEFT: AUTOMOBILE",
                    case_key="SYNTHCASECONCURRENT",
                )
                upsert_event(
                    writer,
                    new_rec,
                    _compute_public_id(self.secret_salt, CRIME_SOURCE_ID, new_rec.source_row_key),
                    authoritative_location=True,
                    seen_at="2026-09-20T13:00:00Z",
                )
                writer.commit()
            finally:
                writer.close()

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            result = create_backup(
                self.db_path,
                out_path,
                before_copy=commit_new_event,
            )

        output = stdout_buf.getvalue() + stderr_buf.getvalue()
        # Secret values must never be printed
        self.assertNotIn(self.secret_salt, output)
        self.assertNotIn("SYNTH-CRIME-ROW-CONCURRENT-999", output)

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["verification"]["salt_verified"])

        # The backup's pinned snapshot must reflect the initial older snapshot (2 events)
        self.assertEqual(result["verification"]["tables"]["events"], initial_events_cnt)

        # The live database must contain the newer commit (3 events) - verifying source was still writable
        live_cnt = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(live_cnt, 3)

        # Restore/verify backup independently
        v = verify_backup(out_path, expected_salt=self.secret_salt)
        self.assertEqual(v["tables"]["events"], 2)

    def test_permission_failure_and_file_replacement_defense_prevents_leaked_copy(self) -> None:
        # 1. Simulate admin-owned 0777 directory where chmod fails with PermissionError
        shared_dir = os.path.join(self.temp_dir, "shared_admin_0777")
        os.makedirs(shared_dir, mode=0o777)
        os.chmod(shared_dir, 0o777)

        target_file = os.path.join(shared_dir, "cva-backup-20261011T120000Z-shared.sqlite")
        orig_chmod = os.chmod

        def mock_chmod(path: str, mode: int) -> None:
            if os.path.abspath(path) == os.path.abspath(shared_dir):
                raise PermissionError("Operation not permitted on admin-owned directory")
            orig_chmod(path, mode)

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with patch("os.chmod", side_effect=mock_chmod):
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                code = backup_main(["--db", self.db_path, "--output", target_file])

        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(target_file))
        cli_output = stdout_buf.getvalue() + stderr_buf.getvalue()
        self.assertNotIn(self.secret_salt, cli_output)

        # 2. World-writable ancestor without sticky bit must fail closed before reading source
        sub_dir = os.path.join(shared_dir, "sub")
        sub_target = os.path.join(sub_dir, "cva-backup-20261011T120000Z-sub.sqlite")
        with self.assertRaises(BackupError):
            create_backup(self.db_path, sub_target)
        self.assertFalse(os.path.exists(sub_target))

        # 3. Simulated attacker replacement of destination file with 0644 file before copy
        safe_out = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-replace.sqlite")
        replaced_marker = b"UNTRUSTED_REPLACED_FILE"

        def attacker_replace() -> None:
            os.unlink(safe_out)
            with open(safe_out, "wb") as f:
                f.write(replaced_marker)
            os.chmod(safe_out, 0o644)

        with self.assertRaises(BackupError):
            create_backup(self.db_path, safe_out, before_copy=attacker_replace)

        # Verify replaced file was NOT overwritten with SQLite data or private salt
        with open(safe_out, "rb") as f:
            content = f.read()
        self.assertEqual(content, replaced_marker)
        self.assertNotIn(self.secret_salt.encode("utf-8"), content)

    def test_real_temp_db_exclusive_lock_1s_budget(self) -> None:
        locked_db = os.path.join(self.temp_dir, "locked_source.sqlite")
        create_backup(self.db_path, locked_db)

        locker = sqlite3.connect(locked_db, isolation_level=None)
        try:
            locker.execute("PRAGMA journal_mode = DELETE")
            locker.execute("BEGIN EXCLUSIVE")
            locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")

            out_path = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-locked.sqlite")
            t0 = time.monotonic()
            with self.assertRaises((BackupTimeoutError, BackupError)):
                create_backup(locked_db, out_path, max_seconds=1.0, busy_timeout_ms=5000)
            elapsed = time.monotonic() - t0

            # Must respect 1s budget rather than waiting 5s SQLite busy timeout
            self.assertLess(elapsed, 2.2)
            # Safe owned cleanup: no partial destination file left behind
            self.assertFalse(os.path.exists(out_path))
        finally:
            locker.close()

    def test_verify_locked_db_1s_budget_and_sigterm_fails_no_success(self) -> None:
        valid_backup = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-valid.sqlite")
        create_backup(self.db_path, valid_backup)

        # 1. Locked verify with 1s budget must fail within ~1s (not 5s)
        locker = sqlite3.connect(valid_backup, isolation_level=None)
        try:
            locker.execute("BEGIN EXCLUSIVE")
            locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")

            t0 = time.monotonic()
            with self.assertRaises((BackupTimeoutError, BackupError)):
                verify_backup(valid_backup, max_seconds=1.0, busy_timeout_ms=5000)
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 2.2)

            # 2. SIGTERM during locked verify must fail nonzero and never report status: ok
            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            bkp_mod._signal_handler(signal.SIGTERM, None)
            try:
                with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                    code = backup_main(["--verify", valid_backup, "--max-seconds", "1.0"])
                self.assertEqual(code, 143)
                self.assertEqual(stdout_buf.getvalue().strip(), "")
                self.assertIn("[backup] interrupted by SIGTERM", stderr_buf.getvalue())
                self.assertNotIn("Traceback", stderr_buf.getvalue())
                self.assertNotIn(self.secret_salt, stderr_buf.getvalue())
            finally:
                bkp_mod._interrupted = False
                bkp_mod._interrupted_sig = None
        finally:
            locker.close()

    def test_sigterm_during_lock_wait_then_released_never_reports_ok(self) -> None:
        valid_backup = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-siglock.sqlite")
        create_backup(self.db_path, valid_backup)

        locker = sqlite3.connect(valid_backup, isolation_level=None)
        locker.execute("BEGIN EXCLUSIVE")
        locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")

        def deliver_sigterm_and_unlock() -> None:
            time.sleep(0.15)
            bkp_mod._signal_handler(signal.SIGTERM, None)
            time.sleep(0.05)
            try:
                locker.execute("ROLLBACK")
                locker.close()
            except Exception:
                pass

        th = threading.Thread(target=deliver_sigterm_and_unlock)
        th.start()

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        try:
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                code = backup_main(["--verify", valid_backup, "--max-seconds", "2.0"])

            # Must fail with nonzero, must never report status ok despite lock release
            self.assertEqual(code, 143)
            self.assertNotIn('"status": "ok"', stdout_buf.getvalue())
            self.assertIn("[backup] interrupted by SIGTERM", stderr_buf.getvalue())
        finally:
            th.join()
            bkp_mod._interrupted = False
            bkp_mod._interrupted_sig = None

    def test_wall_deadline_rejects_late_response(self) -> None:
        valid_backup = os.path.join(self.backup_dir, "cva-backup-20261011T120000Z-lateslow.sqlite")
        create_backup(self.db_path, valid_backup)

        locker = sqlite3.connect(valid_backup, isolation_level=None)
        locker.execute("BEGIN EXCLUSIVE")
        locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")

        def release_after_deadline() -> None:
            time.sleep(0.35)
            try:
                locker.execute("ROLLBACK")
                locker.close()
            except Exception:
                pass

        th = threading.Thread(target=release_after_deadline)
        th.start()

        try:
            # Budget is only 0.2s, while lock is held for 0.35s
            with self.assertRaises(BackupTimeoutError):
                verify_backup(valid_backup, max_seconds=0.2)
        finally:
            th.join()

    def test_retention_sigterm_after_first_two_verified_with_locked_third_deletes_nothing(self) -> None:
        os.makedirs(self.backup_dir, mode=0o700, exist_ok=True)

        b1 = os.path.join(self.backup_dir, "cva-backup-20261009T010000Z-1111.sqlite")
        b2 = os.path.join(self.backup_dir, "cva-backup-20261010T010000Z-2222.sqlite")
        b3 = os.path.join(self.backup_dir, "cva-backup-20261011T010000Z-3333.sqlite")
        create_backup(self.db_path, b1)
        os.utime(b1, (1000, 1000))
        create_backup(self.db_path, b2)
        os.utime(b2, (2000, 2000))
        create_backup(self.db_path, b3)
        os.utime(b3, (3000, 3000))

        # Lock the 3rd backup with in-memory journal so no -journal sidecar exists on disk
        locker = sqlite3.connect(b3, isolation_level=None)
        locker.execute("PRAGMA journal_mode = MEMORY")
        locker.execute("BEGIN EXCLUSIVE")
        locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")
        self.assertFalse(os.path.exists(b3 + "-journal"))
        self.assertTrue(is_owned_backup_file(b3))

        verified_Done: list[str] = []
        orig_verify = bkp_mod.verify_backup

        def tracked_verify(backup_path: str, **kwargs: object) -> dict[str, object]:
            if len(verified_Done) == 2 and os.path.abspath(backup_path) == os.path.abspath(b3):
                # Deliver SIGTERM after first 2 backups verified, while 3rd is locked
                def fire_sigterm() -> None:
                    time.sleep(0.05)
                    bkp_mod._signal_handler(signal.SIGTERM, None)

                threading.Thread(target=fire_sigterm, daemon=True).start()
            res = orig_verify(backup_path, **kwargs)
            verified_Done.append(os.path.abspath(backup_path))
            return res

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        try:
            with patch.object(bkp_mod, "verify_backup", side_effect=tracked_verify):
                with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                    # keep=1 would delete b1 if b3's BackupInterruptedError were caught as unverified
                    code = backup_main(
                        ["--prune-dir", self.backup_dir, "--keep", "1", "--max-seconds", "5.0"]
                    )

            self.assertEqual(code, 143)
            self.assertEqual(len(verified_Done), 2)
            self.assertEqual(stdout_buf.getvalue().strip(), "")
            self.assertIn("[backup] interrupted by SIGTERM", stderr_buf.getvalue())
            # None of the 3 backups may be deleted after cancellation
            self.assertTrue(os.path.exists(b1))
            self.assertTrue(os.path.exists(b2))
            self.assertTrue(os.path.exists(b3))
        finally:
            bkp_mod._interrupted = False
            bkp_mod._interrupted_sig = None
            try:
                locker.execute("ROLLBACK")
            except Exception:
                pass
            locker.close()

        # Also verify signal arriving right after all 3 candidates verify (before unlink loop)
        count = 0

        def verify_then_signal_before_delete(backup_path: str, **kwargs: object) -> dict[str, object]:
            nonlocal count
            res = orig_verify(backup_path, **kwargs)
            count += 1
            if count == 3:
                bkp_mod._signal_handler(signal.SIGTERM, None)
            return res

        try:
            with patch.object(bkp_mod, "verify_backup", side_effect=verify_then_signal_before_delete):
                with self.assertRaises(BackupInterruptedError):
                    prune_backups(self.backup_dir, keep=1, active_db_path=self.db_path)
            self.assertTrue(os.path.exists(b1))
            self.assertTrue(os.path.exists(b2))
            self.assertTrue(os.path.exists(b3))
        finally:
            bkp_mod._interrupted = False
            bkp_mod._interrupted_sig = None

    def test_prune_only_locked_backup_0_1s_budget_fails_promptly_nonzero(self) -> None:
        os.makedirs(self.backup_dir, mode=0o700, exist_ok=True)

        b1 = os.path.join(self.backup_dir, "cva-backup-20261009T010000Z-1111.sqlite")
        b2 = os.path.join(self.backup_dir, "cva-backup-20261010T010000Z-2222.sqlite")
        b3 = os.path.join(self.backup_dir, "cva-backup-20261011T010000Z-3333.sqlite")
        create_backup(self.db_path, b1)
        os.utime(b1, (1000, 1000))
        create_backup(self.db_path, b2)
        os.utime(b2, (2000, 2000))
        create_backup(self.db_path, b3)
        os.utime(b3, (3000, 3000))

        # Default separate create/verify remains valid
        v_separate = verify_backup(b3, expected_salt=self.secret_salt)
        self.assertEqual(v_separate["quick_check"], "ok")

        # Lock b3 with in-memory journal so no -journal sidecar file exists
        locker = sqlite3.connect(b3, isolation_level=None)
        try:
            locker.execute("PRAGMA journal_mode = MEMORY")
            locker.execute("BEGIN EXCLUSIVE")
            locker.execute("UPDATE schema_meta SET value = value WHERE key = 'schema_version'")
            self.assertFalse(os.path.exists(b3 + "-journal"))
            self.assertTrue(is_owned_backup_file(b3))

            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            t0 = time.monotonic()
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                code = backup_main(
                    ["--prune-dir", self.backup_dir, "--keep", "2", "--max-seconds", "0.1"]
                )
            elapsed = time.monotonic() - t0

            # Must exit nonzero promptly (~0.1s, never waiting 5s default busy timeout)
            self.assertEqual(code, 1)
            self.assertLess(elapsed, 1.0)
            self.assertEqual(stdout_buf.getvalue().strip(), "")
            self.assertIn("[backup] timeout:", stderr_buf.getvalue())

            # No backups may be deleted on timeout
            self.assertTrue(os.path.exists(b1))
            self.assertTrue(os.path.exists(b2))
            self.assertTrue(os.path.exists(b3))
        finally:
            try:
                locker.execute("ROLLBACK")
            except Exception:
                pass
            locker.close()

        # Verify dual-clock guard detects wall-clock jump even if monotonic clock has not advanced
        guard = bkp_mod.DeadlineGuard(max_seconds=1.0)
        with patch("time.time", return_value=guard.wall_deadline + 0.5):
            with self.assertRaises(BackupTimeoutError):
                guard.check("wall_clock_sleep_gap")


if __name__ == "__main__":
    unittest.main()
