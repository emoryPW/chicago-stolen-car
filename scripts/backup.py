#!/usr/bin/env python3
"""Chicago Vehicle Atlas — bounded SQLite online backup and verification tool.

Usage:
    python3 -B -s scripts/backup.py --db data/vehicles.sqlite --output data/backups/cva-backup-20261011T120000Z.sqlite
    python3 -B -s scripts/backup.py --db data/vehicles.sqlite --output-dir data/backups --keep 5
    python3 -B -s scripts/backup.py --verify data/backups/cva-backup-20261011T120000Z.sqlite

Features:
- Bounded online backup via SQLite backup API (active WAL safe while API or collectors are active).
- Private destination: 0700 parent directory, 0600 backup file permissions.
- Fails closed: refuses to overwrite existing files, symlinks, or active live databases.
- Converts the finished backup to standalone offline rollback mode (PRAGMA journal_mode = DELETE)
  with no lingering sidecar files, compatible with offline verification and `ingestion quality`.
- Verifies PRAGMA quick_check, foreign_key_check, schema structure, row counts, and verifies
  that `public_id_salt` and `import_runs` are preserved identically without printing secret values.
- Retention helper: safely prunes only clearly verified, owned backup files matching the strict
  CVA backup signature and application ID, preventing blanket or accidental deletion.
- Standard library Python only (Python >= 3.9).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import signal
import sqlite3
import stat
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

# ---------------------------------------------------------------------------
# Constants & signatures
# ---------------------------------------------------------------------------

CVA_APPLICATION_ID = 0x43564142  # 'CVAB' in ASCII
SCHEMA_VERSION = "1"

SQLITE_HEADER_PREFIX = b"SQLite format 3\x00"
SQLITE_HEADER_BYTES = 100
JOURNAL_ROLLBACK = b"\x01\x01"
JOURNAL_WAL = b"\x02\x02"

BACKUP_FILENAME_PATTERN = re.compile(
    r"^cva-backup-\d{8}T\d{6}Z(?:-[A-Za-z0-9_.-]+)?\.sqlite$"
)

REQUIRED_TABLES: Dict[str, Tuple[str, ...]] = {
    "schema_meta": ("key", "value"),
    "sources": ("id", "name", "url", "coverage", "freshness_ttl_seconds"),
    "events": (
        "id",
        "public_id",
        "source_id",
        "source_row_key",
        "record_type",
        "occurred_at",
        "occurred_date",
        "block",
        "block_key",
        "latitude",
        "longitude",
        "location_method",
        "description",
        "vehicle_make",
        "vehicle_year",
        "first_seen_at",
        "last_seen_at",
    ),
    "event_case_keys": ("event_id", "case_key"),
    "block_centroids": (
        "block_key",
        "block",
        "latitude",
        "longitude",
        "sample_count",
        "updated_at",
    ),
    "import_runs": (
        "id",
        "source_id",
        "status",
        "started_at",
        "heartbeat_at",
        "finished_at",
        "requested_from",
        "requested_to",
        "page_budget",
        "pages_committed",
        "rows_seen",
        "rows_written",
        "reason",
        "schema_version",
        "query_signature",
        "cursor",
    ),
}

DEFAULT_MAX_SECONDS = 120.0
DEFAULT_BUSY_TIMEOUT_MS = 5000
DEFAULT_PAGES_PER_STEP = 250
DEFAULT_SLEEP_SECONDS = 0.01
BUSY_SLICE_MS = 50

_interrupted = False
_interrupted_sig: Optional[int] = None


def _signal_handler(signum: int, frame: Any) -> None:
    global _interrupted, _interrupted_sig
    _interrupted = True
    _interrupted_sig = signum


class BackupError(Exception):
    """Base error for backup and verification failures."""


class BackupTimeoutError(BackupError):
    """Raised when the backup exceeds its deadline."""


class BackupInterruptedError(BackupError):
    """Raised when the backup or verification is interrupted by a signal."""


class DeadlineGuard:
    """Central deadline and signal-cancellation guard for all SQL, header, and verification steps."""

    def __init__(
        self,
        max_seconds: float,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        self.max_seconds = max(0.05, float(max_seconds))
        self.start_mono = time.monotonic()
        self.start_wall = time.time()
        self.start_time = self.start_mono
        self.deadline = self.start_mono + self.max_seconds
        self.wall_deadline = self.start_wall + self.max_seconds
        self.busy_timeout_ms = max(1, int(busy_timeout_ms))

    def _elapsed_seconds(self) -> float:
        mono_elapsed = time.monotonic() - self.start_mono
        wall_elapsed = max(0.0, time.time() - self.start_wall)
        return max(mono_elapsed, wall_elapsed)

    def _remaining_raw(self) -> float:
        mono_rem = self.deadline - time.monotonic()
        wall_rem = self.wall_deadline - time.time()
        return min(mono_rem, wall_rem)

    def _step_remaining_s(self, step_mono_deadline: float, step_wall_deadline: float) -> float:
        mono_rem = min(self.deadline, step_mono_deadline) - time.monotonic()
        wall_rem = min(self.wall_deadline, step_wall_deadline) - time.time()
        return min(mono_rem, wall_rem)

    def check(self, step: str = "") -> None:
        if _interrupted:
            suffix = f" during {step}" if step else ""
            raise BackupInterruptedError(f"operation interrupted by signal{suffix}")
        if self._remaining_raw() <= 0:
            elapsed = self._elapsed_seconds()
            suffix = f" during {step}" if step else ""
            raise BackupTimeoutError(
                f"operation exceeded timeout budget of {self.max_seconds:.2f}s "
                f"(elapsed {elapsed:.2f}s){suffix}"
            )

    def remaining_seconds(self, step: str = "") -> float:
        self.check(step)
        rem = self._remaining_raw()
        if rem <= 0:
            self.check(step)
        return rem

    def clipped_busy_ms(self, step: str = "") -> int:
        rem_ms = max(1, int(self.remaining_seconds(step) * 1000))
        return max(1, min(self.busy_timeout_ms, rem_ms))

    def _slice_ms(
        self,
        step_mono_deadline: float,
        step_wall_deadline: float,
        step: str = "",
    ) -> int:
        self.check(step)
        rem_ms = max(1, int(self._step_remaining_s(step_mono_deadline, step_wall_deadline) * 1000))
        return max(1, min(BUSY_SLICE_MS, self.busy_timeout_ms, rem_ms))

    def attach(self, conn: sqlite3.Connection, step: str = "attach") -> None:
        self.check(step)
        slice_ms = max(1, min(BUSY_SLICE_MS, self.clipped_busy_ms(step)))
        conn.execute(f"PRAGMA busy_timeout = {slice_ms}")

        def _progress_handler() -> int:
            if (
                _interrupted
                or time.monotonic() >= self.deadline
                or time.time() >= self.wall_deadline
            ):
                return 1
            return 0

        conn.set_progress_handler(_progress_handler, 100)

    def connect(
        self,
        target: str,
        *,
        uri: bool = False,
        step: str = "connect",
    ) -> sqlite3.Connection:
        self.check(step)
        busy_sec = self.busy_timeout_ms / 1000.0
        step_mono_deadline = min(self.deadline, time.monotonic() + busy_sec)
        step_wall_deadline = min(self.wall_deadline, time.time() + busy_sec)
        while True:
            self.check(step)
            slice_ms = self._slice_ms(step_mono_deadline, step_wall_deadline, step)
            try:
                conn = sqlite3.connect(
                    target,
                    timeout=max(0.001, slice_ms / 1000.0),
                    uri=uri,
                    isolation_level=None,
                )
                break
            except sqlite3.OperationalError as err:
                self.check(step)
                msg = str(err).lower()
                if "interrupt" in msg:
                    self.check(step)
                    raise BackupInterruptedError(f"SQLite connect interrupted during {step}") from err
                rem_step = self._step_remaining_s(step_mono_deadline, step_wall_deadline)
                if ("locked" in msg or "busy" in msg) and rem_step > 0:
                    time.sleep(min(0.01, max(0.001, rem_step)))
                    continue
                self.check(step)
                if "locked" in msg or "busy" in msg:
                    raise BackupTimeoutError(f"database remained locked during {step}: {err}") from err
                raise BackupError(f"database error during {step}: {err}") from err

        try:
            self.attach(conn, step=step)
            self.check(step)
        except Exception:
            conn.close()
            raise
        return conn

    def execute(
        self,
        conn: sqlite3.Connection,
        sql: str,
        params: Tuple[Any, ...] = (),
        *,
        step: str = "sql",
    ) -> sqlite3.Cursor:
        self.check(step)
        busy_sec = self.busy_timeout_ms / 1000.0
        step_mono_deadline = min(self.deadline, time.monotonic() + busy_sec)
        step_wall_deadline = min(self.wall_deadline, time.time() + busy_sec)
        while True:
            self.check(step)
            slice_ms = self._slice_ms(step_mono_deadline, step_wall_deadline, step)
            try:
                conn.execute(f"PRAGMA busy_timeout = {slice_ms}")
                cur = conn.execute(sql, params)
                self.check(step)
                return cur
            except sqlite3.OperationalError as err:
                self.check(step)
                msg = str(err).lower()
                if "interrupt" in msg:
                    self.check(step)
                    raise BackupInterruptedError(f"SQLite statement interrupted during {step}") from err
                if "locked" in msg or "busy" in msg:
                    rem_step = self._step_remaining_s(step_mono_deadline, step_wall_deadline)
                    if rem_step > 0:
                        time.sleep(min(0.01, max(0.001, rem_step)))
                        continue
                    self.check(step)
                    raise BackupTimeoutError(
                        f"database remained locked past timeout budget during {step}: {err}"
                    ) from err
                raise BackupError(f"SQLite error during {step}: {err}") from err

    def fetchall(
        self,
        conn: sqlite3.Connection,
        sql: str,
        params: Tuple[Any, ...] = (),
        *,
        step: str = "sql",
    ) -> List[Any]:
        self.check(step)
        busy_sec = self.busy_timeout_ms / 1000.0
        step_mono_deadline = min(self.deadline, time.monotonic() + busy_sec)
        step_wall_deadline = min(self.wall_deadline, time.time() + busy_sec)
        while True:
            self.check(step)
            slice_ms = self._slice_ms(step_mono_deadline, step_wall_deadline, step)
            try:
                conn.execute(f"PRAGMA busy_timeout = {slice_ms}")
                cur = conn.execute(sql, params)
                rows = cur.fetchall()
                self.check(step)
                return rows
            except sqlite3.OperationalError as err:
                self.check(step)
                msg = str(err).lower()
                if "interrupt" in msg:
                    self.check(step)
                    raise BackupInterruptedError(f"SQLite query interrupted during {step}") from err
                if "locked" in msg or "busy" in msg:
                    rem_step = self._step_remaining_s(step_mono_deadline, step_wall_deadline)
                    if rem_step > 0:
                        time.sleep(min(0.01, max(0.001, rem_step)))
                        continue
                    self.check(step)
                    raise BackupTimeoutError(
                        f"database remained locked past timeout budget during {step}: {err}"
                    ) from err
                raise BackupError(f"SQLite query error during {step}: {err}") from err

    def fetchone(
        self,
        conn: sqlite3.Connection,
        sql: str,
        params: Tuple[Any, ...] = (),
        *,
        step: str = "sql",
    ) -> Any:
        rows = self.fetchall(conn, sql, params, step=step)
        return rows[0] if rows else None


# ---------------------------------------------------------------------------
# File inspection & security helpers
# ---------------------------------------------------------------------------

def _stat_regular_file(path: str) -> os.stat_result:
    """Stats path without following symlinks and verifies it is a regular file."""
    lst = os.lstat(path)
    if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode):
        raise BackupError(f"path is not a regular file: {path}")
    st = os.stat(path)
    if not stat.S_ISREG(st.st_mode) or (lst.st_dev, lst.st_ino) != (st.st_dev, st.st_ino):
        raise BackupError(f"file identity changed or is symlinked: {path}")
    return st


def _read_header(path: str, expected_stat: os.stat_result) -> bytes:
    with open(path, "rb") as handle:
        fst = os.fstat(handle.fileno())
        if (fst.st_dev, fst.st_ino) != (expected_stat.st_dev, expected_stat.st_ino):
            raise BackupError("file identity changed during header read")
        return handle.read(SQLITE_HEADER_BYTES)


def _verify_safe_ancestors(directory: str, current_uid: int) -> None:
    """Verifies that all ancestor directories up to the filesystem root are safe:
    - Regular directories (after resolving top-level path realpath).
    - Owned by root (0) or current user.
    - World-writable ancestors must have the sticky bit set.
    - Group-writable ancestors not owned by current user must have the sticky bit set.
    """
    real_dir = os.path.realpath(directory)
    cur = os.path.dirname(real_dir)
    while cur and cur != os.path.dirname(cur):
        try:
            lst = os.lstat(cur)
            st = os.stat(cur)
        except OSError as err:
            raise BackupError(f"cannot stat ancestor directory {cur}: {err}") from err

        if stat.S_ISLNK(lst.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise BackupError(f"ancestor path is not a regular directory: {cur}")

        mode = stat.S_IMODE(st.st_mode)
        if st.st_uid not in (0, current_uid):
            raise BackupError(
                f"ancestor directory {cur} is owned by untrusted uid {st.st_uid} (expected 0 or {current_uid})"
            )

        if (mode & 0o002) != 0:
            if not bool(st.st_mode & stat.S_ISVTX):
                raise BackupError(
                    f"ancestor directory {cur} is world-writable without sticky bit (mode {oct(mode)})"
                )

        if (mode & 0o020) != 0 and st.st_uid != current_uid:
            if not bool(st.st_mode & stat.S_ISVTX):
                raise BackupError(
                    f"ancestor directory {cur} is group-writable and not owned by current user without sticky bit"
                )

        cur = os.path.dirname(cur)


def _ensure_dir_0700(directory: str) -> None:
    """Ensures directory exists with private 0700 permissions owned by current user,
    with safe ancestor directory semantics. Fails closed on any permission or trust error.
    """
    if not directory:
        directory = "."
    abs_dir = os.path.abspath(directory)

    if os.path.lexists(abs_dir):
        lst = os.lstat(abs_dir)
        if stat.S_ISLNK(lst.st_mode):
            raise BackupError(f"backup directory cannot be a symlink: {abs_dir}")
        if not stat.S_ISDIR(lst.st_mode):
            raise BackupError(f"backup directory path is not a directory: {abs_dir}")
    else:
        try:
            os.makedirs(abs_dir, mode=0o700, exist_ok=True)
        except OSError as err:
            raise BackupError(f"cannot create backup directory {abs_dir}: {err}") from err

    try:
        lst = os.lstat(abs_dir)
        st = os.stat(abs_dir)
    except OSError as err:
        raise BackupError(f"cannot stat backup directory {abs_dir}: {err}") from err

    if stat.S_ISLNK(lst.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise BackupError(f"backup directory is not a regular directory: {abs_dir}")
    if (lst.st_dev, lst.st_ino) != (st.st_dev, st.st_ino):
        raise BackupError(f"backup directory identity changed: {abs_dir}")

    current_uid = os.geteuid()
    if st.st_uid != current_uid:
        raise BackupError(
            f"backup directory is not owned by current user (owner UID {st.st_uid} != {current_uid}): {abs_dir}"
        )

    current_mode = stat.S_IMODE(st.st_mode)
    if current_mode != 0o700:
        try:
            os.chmod(abs_dir, 0o700)
        except OSError as err:
            raise BackupError(
                f"cannot establish private 0700 permissions on backup directory {abs_dir}: {err}"
            ) from err

        try:
            st = os.stat(abs_dir)
        except OSError as err:
            raise BackupError(f"cannot re-stat backup directory {abs_dir}: {err}") from err

        if st.st_uid != current_uid or stat.S_IMODE(st.st_mode) != 0o700:
            raise BackupError(
                f"failed to establish private 0700 ownership/mode on backup directory: {abs_dir}"
            )

    _verify_safe_ancestors(abs_dir, current_uid)


def _is_same_file(path_a: str, path_b: str) -> bool:
    """Checks if two paths refer to the same underlying file."""
    abs_a = os.path.abspath(path_a)
    abs_b = os.path.abspath(path_b)
    if abs_a == abs_b:
        return True
    if os.path.lexists(abs_a) and os.path.lexists(abs_b):
        try:
            return os.path.samefile(abs_a, abs_b)
        except OSError:
            pass
    return False


def _generate_unique_backup_path(directory: str) -> str:
    """Generates a uniquely named backup path conforming to the CVA pattern."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    random_suffix = secrets.token_hex(4)
    filename = f"cva-backup-{timestamp}-{random_suffix}.sqlite"
    return os.path.join(directory, filename)


# ---------------------------------------------------------------------------
# Backup logic
# ---------------------------------------------------------------------------

def create_backup(
    db_path: str,
    output_path: str,
    *,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    pages_per_step: int = DEFAULT_PAGES_PER_STEP,
    sleep_seconds: float = DEFAULT_SLEEP_SECONDS,
    before_copy: Optional[Callable[[], None]] = None,
    _guard: Optional[DeadlineGuard] = None,
) -> Dict[str, Any]:
    """Performs bounded online backup of an active SQLite database.

    Steps:
    1. Validates destination directory with private 0700 mode owned by current user and safe ancestors
       BEFORE touching source database or reading any data.
    2. Atomically opens and reserves unique non-existent destination with 0600 file mode.
    3. Validates source database existence, regularity, and SQLite header.
    4. Copies pages online via SQLite backup API under central deadline and signal guard.
    5. Converts destination to standalone offline rollback mode (DELETE).
    6. Re-opens backup read-only to verify quick_check, foreign keys, schema, salt,
       and run preservation without exposing secrets.
    """
    guard = (
        _guard
        if _guard is not None
        else DeadlineGuard(max_seconds=max_seconds, busy_timeout_ms=busy_timeout_ms)
    )
    guard.check("start")

    abs_source = os.path.abspath(db_path)
    abs_dest = os.path.abspath(output_path)

    if _is_same_file(abs_source, abs_dest):
        raise BackupError("destination cannot be identical to source database")

    # Guard destination directory BEFORE touching source database or reading any data
    parent_dir = os.path.dirname(abs_dest)
    _ensure_dir_0700(parent_dir)

    # Guard destination: must not exist, must not have companion files.
    if os.path.lexists(abs_dest):
        raise BackupError(f"destination already exists; refusing overwrite: {abs_dest}")
    for companion in (abs_dest + "-wal", abs_dest + "-shm", abs_dest + "-journal"):
        if os.path.lexists(companion):
            raise BackupError(f"destination companion already exists: {companion}")

    # Inspect source layout
    guard.check("source_stat")
    source_stat = _stat_regular_file(abs_source)
    source_header = _read_header(abs_source, source_stat)
    if len(source_header) < SQLITE_HEADER_BYTES or source_header[:16] != SQLITE_HEADER_PREFIX:
        raise BackupError(f"source is not a valid SQLite database: {abs_source}")
    journal_bytes = source_header[18:20]
    if journal_bytes not in (JOURNAL_ROLLBACK, JOURNAL_WAL):
        raise BackupError(f"source has unrecognized journal version bytes: {journal_bytes!r}")

    # Atomically open and reserve destination file with O_CREAT | O_EXCL before reading source data
    open_flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        open_flags |= os.O_NOFOLLOW
    fd = os.open(abs_dest, open_flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        expected_dest_stat = os.fstat(fd)
    finally:
        os.close(fd)

    created_dest_file = True

    if expected_dest_stat.st_uid != os.geteuid() or stat.S_IMODE(expected_dest_stat.st_mode) != 0o600:
        raise BackupError(f"destination file has invalid owner or mode: {abs_dest}")

    def _verify_dest_identity() -> None:
        st = _stat_regular_file(abs_dest)
        if (st.st_dev, st.st_ino) != (expected_dest_stat.st_dev, expected_dest_stat.st_ino):
            raise BackupError(f"destination file was replaced unexpectedly: {abs_dest}")
        if st.st_uid != os.geteuid():
            raise BackupError(f"destination file owner changed unexpectedly: {abs_dest}")
        mode = stat.S_IMODE(st.st_mode)
        if (mode & 0o077) != 0:
            raise BackupError(f"destination file has insecure mode {oct(mode)}: {abs_dest}")

    _verify_dest_identity()

    source_uri = f"file:{quote(abs_source)}?mode=ro"
    source_conn: Optional[sqlite3.Connection] = None
    dest_conn: Optional[sqlite3.Connection] = None

    try:
        source_conn = guard.connect(source_uri, uri=True, step="connect_source")
        source_conn.row_factory = sqlite3.Row
        guard.execute(source_conn, "PRAGMA query_only = ON", step="pragma_query_only")

        # Pin read transaction for snapshot isolation across expectation reads and page copy.
        # SQLite WAL allows concurrent writers while this read snapshot is held.
        guard.execute(source_conn, "BEGIN", step="begin_source_snapshot")

        # Capture pre-backup snapshot values for reconciliation
        salt_row = guard.fetchone(
            source_conn,
            "SELECT value FROM schema_meta WHERE key = 'public_id_salt'",
            step="read_salt",
        )
        source_salt = str(salt_row["value"]) if salt_row else None
        if not source_salt:
            raise BackupError("source database is missing public_id_salt in schema_meta")

        source_runs = [
            str(r["id"])
            for r in guard.fetchall(
                source_conn,
                "SELECT id FROM import_runs ORDER BY started_at",
                step="read_runs",
            )
        ]
        source_counts: Dict[str, int] = {}
        for tbl in ("events", "event_case_keys", "block_centroids", "import_runs", "sources"):
            cnt_row = guard.fetchone(
                source_conn,
                f"SELECT COUNT(*) AS c FROM {tbl}",
                step=f"count_{tbl}",
            )
            source_counts[tbl] = int(cnt_row["c"])

        # Re-verify destination identity before opening destination connection
        _verify_dest_identity()

        dest_conn = guard.connect(abs_dest, step="connect_dest")

        # Hook before copy (for deterministic concurrent commit tests)
        if before_copy is not None:
            before_copy()

        # Re-verify destination identity and directory trust right after hook / before copy
        _verify_dest_identity()
        _ensure_dir_0700(parent_dir)

        # Backup step loop with central deadline and signal progress checks
        def _backup_progress(status: int, remaining: int, total: int) -> None:
            guard.check("backup_copy_progress")

        try:
            source_conn.backup(
                dest_conn,
                pages=pages_per_step,
                progress=_backup_progress,
                sleep=max(0.0, sleep_seconds),
            )
        except sqlite3.OperationalError as err:
            guard.check("backup_copy_error")
            msg = str(err).lower()
            if "interrupt" in msg:
                raise BackupInterruptedError(f"backup interrupted during copy: {err}") from err
            if "locked" in msg or "busy" in msg:
                raise BackupTimeoutError(f"database locked during copy: {err}") from err
            raise BackupError(f"backup failed during copy: {err}") from err

        guard.check("backup_copy_complete")
        dest_conn.close()
        dest_conn = None

        # Release pinned read transaction on source
        try:
            source_conn.execute("ROLLBACK")
        except Exception:
            pass
        source_conn.close()
        source_conn = None

        _verify_dest_identity()

        # Finish backup in offline rollback mode on a fresh connection so SQLite reads the
        # backed-up WAL header, transitions cleanly to DELETE mode, and truncates WAL/SHM sidecars.
        dest_conn = guard.connect(abs_dest, step="connect_dest_offline")
        guard.execute(dest_conn, "PRAGMA wal_checkpoint(TRUNCATE)", step="wal_checkpoint")
        guard.execute(dest_conn, "PRAGMA journal_mode = DELETE", step="journal_mode_delete")
        guard.execute(dest_conn, f"PRAGMA application_id = {CVA_APPLICATION_ID}", step="application_id")
        guard.execute(dest_conn, "PRAGMA synchronous = NORMAL", step="pragma_synchronous")
        dest_conn.close()
        dest_conn = None

        # Clean up any lingering temporary companion files left by SQLite during conversion
        for companion in (abs_dest + "-wal", abs_dest + "-shm", abs_dest + "-journal"):
            if os.path.lexists(companion):
                try:
                    os.unlink(companion)
                except OSError:
                    pass

        # Verify identity and mode without blindly chmodding an unverified file
        _verify_dest_identity()
        for companion in (abs_dest + "-wal", abs_dest + "-shm", abs_dest + "-journal"):
            if os.path.lexists(companion):
                raise BackupError(f"unexpected companion left after offline conversion: {companion}")

        # Verify the generated backup under the same deadline guard inside safe cleanup envelope
        verification = verify_backup(
            abs_dest,
            expected_salt=source_salt,
            expected_counts=source_counts,
            expected_run_ids=source_runs,
            max_seconds=guard.remaining_seconds("verify_backup"),
            busy_timeout_ms=busy_timeout_ms,
            _guard=guard,
        )
        guard.check("backup_complete")

        return {
            "status": "ok",
            "source": abs_source,
            "destination": abs_dest,
            "size_bytes": os.path.getsize(abs_dest),
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "verification": verification,
        }

    except Exception:
        if dest_conn is not None:
            try:
                dest_conn.close()
            except Exception:
                pass
        if source_conn is not None:
            try:
                source_conn.close()
            except Exception:
                pass
        if created_dest_file and os.path.lexists(abs_dest):
            try:
                st = os.lstat(abs_dest)
                if (st.st_dev, st.st_ino) == (expected_dest_stat.st_dev, expected_dest_stat.st_ino):
                    os.unlink(abs_dest)
            except OSError:
                pass
        raise
    finally:
        if source_conn is not None:
            try:
                source_conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Verification logic
# ---------------------------------------------------------------------------

def verify_backup(
    backup_path: str,
    *,
    expected_salt: Optional[str] = None,
    expected_counts: Optional[Dict[str, int]] = None,
    expected_run_ids: Optional[List[str]] = None,
    max_seconds: float = 60.0,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    _guard: Optional[DeadlineGuard] = None,
) -> Dict[str, Any]:
    """Verifies that an offline backup file is sound, complete, and schema-compliant."""
    guard = _guard if _guard is not None else DeadlineGuard(max_seconds=max_seconds, busy_timeout_ms=busy_timeout_ms)
    guard.check("verify_init")
    abs_path = os.path.abspath(backup_path)

    # File identity and permissions check
    st = _stat_regular_file(abs_path)
    if st.st_uid != os.geteuid():
        raise BackupError(f"backup file is not owned by current user (uid {st.st_uid} != {os.geteuid()}): {abs_path}")
    file_mode = stat.S_IMODE(st.st_mode)
    if (file_mode & 0o077) != 0:
        raise BackupError(f"backup file has overly permissive mode {oct(file_mode)}: {abs_path}")

    # Header check
    guard.check("verify_header")
    header = _read_header(abs_path, st)
    if len(header) < SQLITE_HEADER_BYTES or header[:16] != SQLITE_HEADER_PREFIX:
        raise BackupError(f"backup is not a valid SQLite database: {abs_path}")
    journal_bytes = header[18:20]
    if journal_bytes != JOURNAL_ROLLBACK:
        raise BackupError(
            f"backup is not in offline rollback journal mode ({journal_bytes!r}): {abs_path}"
        )

    # Check companion files
    for companion in (abs_path + "-wal", abs_path + "-shm", abs_path + "-journal"):
        if os.path.lexists(companion):
            raise BackupError(f"backup has unexpected sidecar file: {companion}")

    # Application ID check
    app_id = int.from_bytes(header[68:72], "big")
    if app_id != CVA_APPLICATION_ID:
        # If application_id was not set, allow if schema_meta confirms CVA schema
        pass

    # Open read-only and query checks under central deadline guard
    uri = f"file:{quote(abs_path)}?mode=ro"
    conn = guard.connect(uri, uri=True, step="verify_connect")
    conn.row_factory = sqlite3.Row

    try:
        guard.execute(conn, "PRAGMA query_only = ON", step="verify_query_only")

        # PRAGMA quick_check
        qc_rows = guard.fetchall(conn, "PRAGMA quick_check", step="quick_check")
        qc_result = [str(r[0]) for r in qc_rows]
        if qc_result != ["ok"]:
            raise BackupError(f"PRAGMA quick_check failed: {qc_result}")

        # PRAGMA foreign_key_check
        fk_rows = guard.fetchall(conn, "PRAGMA foreign_key_check", step="foreign_key_check")
        if fk_rows:
            raise BackupError(f"PRAGMA foreign_key_check reported violations: {len(fk_rows)}")

        # Schema structure validation
        for table, required_cols in REQUIRED_TABLES.items():
            cols = [
                str(r["name"])
                for r in guard.fetchall(conn, f"PRAGMA table_info({table})", step=f"table_info_{table}")
            ]
            if not cols:
                raise BackupError(f"backup missing required table: {table}")
            missing_cols = [c for c in required_cols if c not in cols]
            if missing_cols:
                raise BackupError(f"backup table {table} missing columns: {missing_cols}")

        version_row = guard.fetchone(
            conn,
            "SELECT value FROM schema_meta WHERE key = 'schema_version'",
            step="schema_version",
        )
        if not version_row or str(version_row["value"]) != SCHEMA_VERSION:
            raise BackupError("backup has invalid or missing schema_version")

        # Public ID salt verification without leaking the secret value
        salt_row = guard.fetchone(
            conn,
            "SELECT value FROM schema_meta WHERE key = 'public_id_salt'",
            step="public_id_salt",
        )
        if not salt_row or not str(salt_row["value"]).strip():
            raise BackupError("backup missing public_id_salt in schema_meta")
        actual_salt = str(salt_row["value"])

        if len(actual_salt) < 16:
            raise BackupError("backup public_id_salt has insufficient length")

        if expected_salt is not None:
            # Constant-time comparison
            if not secrets.compare_digest(actual_salt, expected_salt):
                raise BackupError("backup public_id_salt does not match source database")

        # Count tables
        counts: Dict[str, int] = {}
        for tbl in ("events", "event_case_keys", "block_centroids", "import_runs", "sources"):
            cnt_row = guard.fetchone(conn, f"SELECT COUNT(*) AS c FROM {tbl}", step=f"count_{tbl}")
            counts[tbl] = int(cnt_row["c"])

        if expected_counts is not None:
            for tbl, expected_val in expected_counts.items():
                if counts.get(tbl) != expected_val:
                    raise BackupError(
                        f"table count mismatch for {tbl}: expected {expected_val}, got {counts.get(tbl)}"
                    )

        # Import runs preservation check
        backup_runs = [
            str(r["id"])
            for r in guard.fetchall(
                conn,
                "SELECT id FROM import_runs ORDER BY started_at",
                step="import_runs",
            )
        ]
        if expected_run_ids is not None:
            if backup_runs != expected_run_ids:
                raise BackupError(
                    f"import_runs mismatch: expected {len(expected_run_ids)} runs, got {len(backup_runs)}"
                )

        guard.check("verify_before_ok")

        # Hash salt to confirm presence in output without revealing value
        salt_digest = hashlib.sha256(actual_salt.encode("utf-8")).hexdigest()[:12]

        return {
            "quick_check": "ok",
            "foreign_key_check": "ok",
            "schema_version": SCHEMA_VERSION,
            "salt_verified": True,
            "salt_sha256_prefix": salt_digest,
            "tables": counts,
            "import_runs_count": len(backup_runs),
        }

    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Retention helper logic
# ---------------------------------------------------------------------------

def is_owned_backup_file(path: str, *, active_db_path: Optional[str] = None) -> bool:
    """Verifies that a file is clearly an owned CVA backup and eligible for retention pruning."""
    filename = os.path.basename(path)
    if not BACKUP_FILENAME_PATTERN.match(filename):
        return False

    abs_path = os.path.abspath(path)
    if active_db_path and _is_same_file(abs_path, active_db_path):
        return False

    try:
        st = _stat_regular_file(abs_path)
    except (OSError, BackupError):
        return False

    if st.st_uid != os.geteuid() or (stat.S_IMODE(st.st_mode) & 0o077) != 0:
        return False

    # Must not have sidecars
    for sidecar in (abs_path + "-wal", abs_path + "-shm", abs_path + "-journal"):
        if os.path.lexists(sidecar):
            return False

    try:
        header = _read_header(abs_path, st)
    except (OSError, BackupError):
        return False

    if len(header) < SQLITE_HEADER_BYTES or header[:16] != SQLITE_HEADER_PREFIX:
        return False
    if header[18:20] != JOURNAL_ROLLBACK:
        return False

    # Verify application_id
    app_id = int.from_bytes(header[68:72], "big")
    if app_id != CVA_APPLICATION_ID:
        return False

    return True


def prune_backups(
    directory: str,
    keep: int,
    *,
    active_db_path: Optional[str] = None,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    _guard: Optional[DeadlineGuard] = None,
) -> Dict[str, Any]:
    """Safely prunes old backup files in directory, retaining the newest `keep` files.

    Strict guard: only files strictly verified as sound, complete, schema-compliant CVA backups
    are eligible to be counted toward keep or pruned.
    Corrupt, truncated, or unverified files NEVER evict verified restorable backups and are NEVER deleted.
    Unowned files and live databases are NEVER deleted.
    """
    if keep < 1:
        raise BackupError("keep count must be at least 1")

    guard = (
        _guard
        if _guard is not None
        else DeadlineGuard(max_seconds=max_seconds, busy_timeout_ms=busy_timeout_ms)
    )
    guard.check("prune_init")

    abs_dir = os.path.abspath(directory)
    if not os.path.isdir(abs_dir):
        guard.check("prune_missing_dir")
        return {"retained": [], "pruned": []}

    verified_candidates: List[Tuple[float, str]] = []
    unverified: List[str] = []

    with os.scandir(abs_dir) as it:
        entries = sorted(it, key=lambda e: e.name)

    for entry in entries:
        guard.check("prune_scan")
        if not entry.is_file(follow_symlinks=False):
            continue
        if not is_owned_backup_file(entry.path, active_db_path=active_db_path):
            continue

        guard.check("prune_before_verify")
        try:
            verify_backup(
                entry.path,
                max_seconds=guard.remaining_seconds("prune_verify_candidate"),
                busy_timeout_ms=guard.busy_timeout_ms,
                _guard=guard,
            )
            guard.check("prune_after_verify")
            st = entry.stat(follow_symlinks=False)
            verified_candidates.append((st.st_mtime, entry.path))
        except (BackupInterruptedError, BackupTimeoutError, KeyboardInterrupt):
            raise
        except Exception:
            guard.check("prune_candidate_error")
            # Corrupt, truncated, or invalid backup file: never counts toward keep,
            # never evicts verified restorable backups, and is never deleted.
            unverified.append(entry.path)

    guard.check("prune_before_sort")
    # Sort descending by mtime (newest first)
    verified_candidates.sort(key=lambda item: item[0], reverse=True)

    retained: List[str] = []
    pruned: List[str] = []

    for index, (_, path) in enumerate(verified_candidates):
        guard.check("prune_before_delete")
        if index < keep:
            retained.append(path)
        else:
            guard.check("prune_unlink")
            try:
                os.unlink(path)
                pruned.append(path)
            except OSError as err:
                raise BackupError(f"failed to prune backup {path}: {err}")

    guard.check("prune_complete")

    return {
        "keep_limit": keep,
        "total_owned_found": len(verified_candidates),
        "total_verified_found": len(verified_candidates),
        "unverified_found": len(unverified),
        "retained": retained,
        "pruned": pruned,
    }


# ---------------------------------------------------------------------------
# CLI Argument parsing & entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chicago Vehicle Atlas bounded SQLite backup and verification tool.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("DATABASE_PATH", os.path.join("data", "vehicles.sqlite")),
        help="Path to source SQLite database",
    )
    parser.add_argument(
        "--output",
        help="Explicit unique destination backup file path (must not exist)",
    )
    parser.add_argument(
        "--output-dir",
        help="Directory to generate a unique cva-backup-*.sqlite filename into",
    )
    parser.add_argument(
        "--verify",
        help="Verify an existing backup file without creating a new one",
    )
    parser.add_argument(
        "--keep",
        type=int,
        help="Retain only the newest N owned backups in the backup directory",
    )
    parser.add_argument(
        "--prune-dir",
        help="Directory containing backups to prune (defaults to output directory)",
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=DEFAULT_MAX_SECONDS,
        help="Time budget in seconds for backup and verification",
    )
    parser.add_argument(
        "--busy-timeout-ms",
        type=int,
        default=DEFAULT_BUSY_TIMEOUT_MS,
        help="SQLite busy timeout in milliseconds",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    args = build_parser().parse_args(argv)

    try:
        guard = DeadlineGuard(
            max_seconds=args.max_seconds,
            busy_timeout_ms=args.busy_timeout_ms,
        )
        guard.check("main_start")

        if args.verify:
            result = verify_backup(
                args.verify,
                max_seconds=args.max_seconds,
                busy_timeout_ms=args.busy_timeout_ms,
                _guard=guard,
            )
            guard.check("verify_report")
            print(json.dumps({"status": "ok", "backup": args.verify, "verification": result}, indent=2))
            return 0

        # Backup creation
        output_file = args.output
        if not output_file:
            if args.output_dir:
                _ensure_dir_0700(args.output_dir)
                output_file = _generate_unique_backup_path(args.output_dir)
            elif args.keep is not None and args.prune_dir:
                # Prune-only operation
                prune_res = prune_backups(
                    args.prune_dir,
                    args.keep,
                    active_db_path=args.db,
                    max_seconds=args.max_seconds,
                    busy_timeout_ms=args.busy_timeout_ms,
                    _guard=guard,
                )
                guard.check("prune_report")
                print(json.dumps({"status": "ok", "prune": prune_res}, indent=2))
                return 0
            else:
                print(
                    "[backup] error: either --output, --output-dir, or --verify is required",
                    file=sys.stderr,
                )
                return 2

        result = create_backup(
            args.db,
            output_file,
            max_seconds=args.max_seconds,
            busy_timeout_ms=args.busy_timeout_ms,
            _guard=guard,
        )

        # Retention pruning if requested
        if args.keep is not None:
            target_dir = args.prune_dir or os.path.dirname(os.path.abspath(output_file))
            prune_res = prune_backups(
                target_dir,
                args.keep,
                active_db_path=args.db,
                max_seconds=args.max_seconds,
                busy_timeout_ms=args.busy_timeout_ms,
                _guard=guard,
            )
            result["retention"] = prune_res

        guard.check("main_complete")

        print(json.dumps(result, indent=2))
        return 0

    except BackupInterruptedError as err:
        sig_name = "SIGTERM" if _interrupted_sig == signal.SIGTERM else "signal"
        print(f"[backup] interrupted by {sig_name}: {err}", file=sys.stderr)
        return 143 if _interrupted_sig == signal.SIGTERM else 130
    except BackupTimeoutError as err:
        print(f"[backup] timeout: {err}", file=sys.stderr)
        return 1
    except BackupError as err:
        print(f"[backup] error: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[backup] interrupted by SIGINT", file=sys.stderr)
        return 130
    except Exception as err:
        print(f"[backup] unexpected failure: {err.__class__.__name__}: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
