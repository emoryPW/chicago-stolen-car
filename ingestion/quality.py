"""Read-only local database quality check.

    python3 -B -s -m ingestion quality --db data/vehicles.sqlite

Opens an existing SQLite database read-only via an encoded URI (`mode=ro`, `PRAGMA query_only = ON`)
inside one explicit read transaction, enforces a bounded progress-handler time budget, verifies the
required schema and columns, and emits a deterministic aggregate-only JSON report.

Never creates a missing database or parent directory, never opens a writable connection, never uses
`immutable=1`, never recovers runs or rebuilds centroids, never makes a network request, and never
serializes row identifiers, occurrence blocks, coordinates, descriptions, case keys, cursors or raw
SQLite error strings.

Exit codes:
* 0: all invariant checks completed and passed (coverage or mapping warnings may still be present)
* 1: all checks completed and at least one invariant check failed
* 2: checks could not be completed (missing/unreadable database, missing WAL sidecars, schema mismatch, invalid stored config/value, lock/timeout)
* 130: interrupted
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID, SCHEMA_VERSION
from .cpd import SAFE_RECORD_TYPE
from .crimes import MAX_YEAR, MIN_YEAR, chicago_today
from .db import DEFAULT_DB_PATH, utcnow
from .normalize import CHICAGO_BBOX, block_key as normalize_block_key, hundred_block, normalize_case_key, valid_date

REPORT_VERSION = "local-quality/1"

DEFAULT_MAX_SECONDS = 30.0
MIN_MAX_SECONDS = 0.1
MAX_MAX_SECONDS = 600.0
DEFAULT_BUSY_TIMEOUT_MS = 5000
PROGRESS_HANDLER_STEPS = 10000

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_INCOMPLETE = "incomplete"

REASON_CHECKS_PASSED = "checks_passed"
REASON_PASSED_WITH_WARNINGS = "checks_passed_with_warnings"
REASON_INVARIANT_FAILED = "invariant_failed"
REASON_DATABASE_MISSING = "database_missing"
REASON_WAL_SIDECAR_MISSING = "wal_sidecar_missing"
REASON_OPEN_FAILED = "open_failed"
REASON_SCHEMA_MISMATCH = "schema_mismatch"
REASON_INVALID_STORED_VALUE = "invalid_stored_value"
REASON_BUDGET_EXCEEDED = "budget_exceeded"
REASON_INTERRUPTED = "interrupted"

REGISTERED_SOURCES = (CRIME_SOURCE_ID, CPD_SOURCE_ID)
VALID_LOCATION_METHODS = ("source", "block-centroid", "unmapped")
VALID_RUN_STATUSES = ("running", "partial", "complete", "failed", "unavailable")
VALID_RUN_REASONS = (
    "budget_reached",
    "schema_changed",
    "access_denied",
    "interrupted",
    "request_failed",
    "source_fault",
    "no_results",
    "traversal_complete",
    "dates_unverified",
    # Private incremental head-refresh outcomes (ingestion/cpd_incremental.py).
    "overlap_reached",
    "ordering_unverified",
    "baseline_invalid",
    "resume_unverified",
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

PLANNED_INVARIANT_IDS = (
    "paired_finite_in_bounds_coordinates",
    "coordinate_method_consistency",
    "source_coordinates_provenance",
    "derived_coordinates_supported",
    "event_dates_and_consistency",
    "no_future_event_dates",
    "observation_timestamps_valid",
    "source_and_case_key_integrity",
    "import_runs_valid",
)

_AS_OF_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$")
_SQLITE_HEADER_PREFIX = b"SQLite format 3\x00"
_SQLITE_HEADER_BYTES = 100
_JOURNAL_ROLLBACK = b"\x01\x01"
_JOURNAL_WAL = b"\x02\x02"

_LayoutIdentity = Tuple[
    bytes,
    Tuple[int, int],
    Optional[Tuple[int, int]],
    Optional[Tuple[int, int]],
]

LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = CHICAGO_BBOX

# Exact-case suppression rule shared with server/query.ts.
_SUPPRESSED_SQL = """(
  e.source_id = '{cpd}' AND e.record_type = 'STLVEH' AND EXISTS (
    SELECT 1
      FROM event_case_keys ck
      JOIN event_case_keys mk ON mk.case_key = ck.case_key
      JOIN events ce ON ce.id = mk.event_id AND ce.source_id = '{crime}'
     WHERE ck.event_id = e.id AND ck.case_key <> ''
  )
)""".format(cpd=CPD_SOURCE_ID, crime=CRIME_SOURCE_ID)


def _valid_date_sql(expr: str) -> str:
    """SQLite expression evaluating whether `expr` is a real calendar date YYYY-MM-DD in 1900..2999."""
    y = "CAST(substr({e}, 1, 4) AS INTEGER)".format(e=expr)
    m = "CAST(substr({e}, 6, 2) AS INTEGER)".format(e=expr)
    d = "CAST(substr({e}, 9, 2) AS INTEGER)".format(e=expr)
    leap = "(({y} % 4 = 0 AND {y} % 100 <> 0) OR ({y} % 400 = 0))".format(y=y)
    return (
        "(typeof({e}) = 'text' AND length({e}) = 10 "
        "AND {e} GLOB '[1-2][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]' "
        "AND {e} >= '{min_y:04d}-01-01' AND {e} <= '{max_y:04d}-12-31' "
        "AND {m} BETWEEN 1 AND 12 AND {d} >= 1 "
        "AND {d} <= CASE {m} "
        "WHEN 2 THEN CASE WHEN {leap} THEN 29 ELSE 28 END "
        "WHEN 4 THEN 30 WHEN 6 THEN 30 WHEN 9 THEN 30 WHEN 11 THEN 30 ELSE 31 END)"
    ).format(e=expr, min_y=MIN_YEAR, max_y=MAX_YEAR, m=m, d=d, leap=leap)


def _valid_utc_ts_sql(expr: str) -> str:
    """SQLite expression evaluating whether `expr` is a valid UTC instant YYYY-MM-DDTHH:MM:SSZ."""
    return (
        "(typeof({e}) = 'text' AND length({e}) = 20 "
        "AND substr({e}, 11, 10) GLOB 'T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z' "
        "AND substr({e}, 12, 2) <= '23' "
        "AND {d})"
    ).format(e=expr, d=_valid_date_sql("substr({}, 1, 10)".format(expr)))


def _valid_occurred_at_sql(expr: str) -> str:
    """SQLite expression evaluating whether `expr` is YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS."""
    return (
        "(typeof({e}) = 'text' AND ("
        "length({e}) = 10 OR ("
        "length({e}) = 19 "
        "AND substr({e}, 11, 9) GLOB 'T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]' "
        "AND substr({e}, 12, 2) <= '23'"
        ")) AND {d})"
    ).format(e=expr, d=_valid_date_sql("substr({}, 1, 10)".format(expr)))


def _finite_in_bounds_sql(lat_expr: str, lon_expr: str) -> str:
    """SQLite expression for paired finite numeric coordinates inside CHICAGO_BBOX."""
    return (
        "(typeof({lat}) IN ('real', 'integer') AND typeof({lon}) IN ('real', 'integer') "
        "AND {lat} >= {lat_min} AND {lat} <= {lat_max} "
        "AND {lon} >= {lon_min} AND {lon} <= {lon_max})"
    ).format(
        lat=lat_expr,
        lon=lon_expr,
        lat_min=LAT_MIN,
        lat_max=LAT_MAX,
        lon_min=LON_MIN,
        lon_max=LON_MAX,
    )


class _QualityAbort(Exception):
    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def parse_as_of(value: Optional[str] = None) -> Tuple[str, datetime, str]:
    """Validates an explicit UTC `Z` instant and derives the corresponding Chicago calendar date."""
    text = utcnow() if value is None else str(value).strip()
    match = _AS_OF_RE.match(text)
    if not match:
        raise ValueError("as-of must be a UTC instant in YYYY-MM-DDTHH:MM:SSZ form")
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    if not valid_date(year, month, day):
        raise ValueError("as-of is not a real calendar date")
    if year < MIN_YEAR or year > MAX_YEAR:
        raise ValueError("as-of year must fall between {} and {}".format(MIN_YEAR, MAX_YEAR))
    if hour > 23 or minute > 59 or second > 59:
        raise ValueError("as-of time is out of range")
    instant = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    canonical = "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
        year, month, day, hour, minute, second
    )
    return canonical, instant, chicago_today(instant).isoformat()


def validate_max_seconds(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("max-seconds must be a finite number")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("max-seconds must be a finite number")
    if number < MIN_MAX_SECONDS or number > MAX_MAX_SECONDS:
        raise ValueError(
            "max-seconds must be between {} and {}".format(MIN_MAX_SECONDS, MAX_MAX_SECONDS)
        )
    return number


def _stat_regular_file(path: str) -> os.stat_result:
    """Stats `path` without following a symlink; raises OSError if not a regular file."""
    lst = os.lstat(path)
    if not stat.S_ISREG(lst.st_mode):
        raise OSError("not a regular file")
    st = os.stat(path)
    if not stat.S_ISREG(st.st_mode) or (lst.st_dev, lst.st_ino) != (st.st_dev, st.st_ino):
        raise OSError("not a regular file")
    return st


def _read_regular_prefix(path: str, expected_stat: os.stat_result, nbytes: int) -> bytes:
    """Reads up to `nbytes` from a verified regular file matching `expected_stat`."""
    with open(path, "rb") as handle:
        fstat = os.fstat(handle.fileno())
        if not stat.S_ISREG(fstat.st_mode) or (fstat.st_dev, fstat.st_ino) != (
            expected_stat.st_dev,
            expected_stat.st_ino,
        ):
            raise OSError("file identity changed")
        return handle.read(nbytes)


def _inspect_layout(absolute: str) -> _LayoutIdentity:
    """Validates SQLite header, journal version bytes, and companion files before/around connect."""
    if not os.path.lexists(absolute):
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_DATABASE_MISSING)
    try:
        db_stat = _stat_regular_file(absolute)
    except FileNotFoundError:
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_DATABASE_MISSING)
    except OSError:
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)

    try:
        header = _read_regular_prefix(absolute, db_stat, _SQLITE_HEADER_BYTES)
    except OSError:
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)

    if len(header) < _SQLITE_HEADER_BYTES or header[:16] != _SQLITE_HEADER_PREFIX:
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)
    journal_versions = header[18:20]
    if journal_versions not in (_JOURNAL_ROLLBACK, _JOURNAL_WAL):
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)

    if os.path.lexists(absolute + "-journal"):
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)

    wal_path = absolute + "-wal"
    shm_path = absolute + "-shm"
    db_identity = (db_stat.st_dev, db_stat.st_ino)

    if journal_versions == _JOURNAL_WAL:
        try:
            wal_stat = _stat_regular_file(wal_path)
            _read_regular_prefix(wal_path, wal_stat, 1)
            shm_stat = _stat_regular_file(shm_path)
            _read_regular_prefix(shm_path, shm_stat, 1)
        except OSError:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_WAL_SIDECAR_MISSING)
        return (
            journal_versions,
            db_identity,
            (wal_stat.st_dev, wal_stat.st_ino),
            (shm_stat.st_dev, shm_stat.st_ino),
        )

    if os.path.lexists(wal_path) or os.path.lexists(shm_path):
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)
    return (journal_versions, db_identity, None, None)


def _open_snapshot(
    db_path: str,
    busy_timeout_ms: int,
    progress_callback: Callable[[], int],
) -> Tuple[sqlite3.Connection, _LayoutIdentity]:
    """Opens a read-only SQLite connection in a single explicit read transaction."""
    absolute = os.path.abspath(db_path)
    before_layout = _inspect_layout(absolute)

    encoded = quote(absolute)
    uri = "file:{}?mode=ro".format(encoded)
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(
            uri,
            timeout=max(0.1, busy_timeout_ms / 1000.0),
            uri=True,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = {}".format(int(busy_timeout_ms)))
        conn.execute("PRAGMA query_only = ON")
        conn.set_progress_handler(progress_callback, PROGRESS_HANDLER_STEPS)
        conn.execute("BEGIN")
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        after_layout = _inspect_layout(absolute)
        if after_layout != before_layout:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)
        return conn, before_layout
    except _QualityAbort:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass
        raise
    except sqlite3.Error:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass
        raise


def _verify_schema(conn: sqlite3.Connection) -> None:
    """Verifies all required tables, required columns, and schema_version == '1'."""
    for table, required_columns in REQUIRED_TABLES.items():
        rows = conn.execute("PRAGMA table_info({})".format(table)).fetchall()
        if not rows:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_SCHEMA_MISMATCH)
        present = {str(row["name"]) for row in rows}
        if not all(column in present for column in required_columns):
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_SCHEMA_MISMATCH)

    version_row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'schema_version'"
    ).fetchone()
    if version_row is None or str(version_row["value"]) != SCHEMA_VERSION:
        raise _QualityAbort(STATUS_INCOMPLETE, REASON_SCHEMA_MISMATCH)


def _is_valid_utc_ts(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    match = _AS_OF_RE.match(value)
    if not match:
        return False
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    return (
        MIN_YEAR <= year <= MAX_YEAR
        and valid_date(year, month, day)
        and hour <= 23
        and minute <= 59
        and second <= 59
    )


def _is_nonnegative_sqlite_int(value: Any, storage_type: Any) -> bool:
    return storage_type == "integer" and type(value) is int and value >= 0


def _validate_source_ttl(
    raw_ttl: Any,
    ttl_type: Any,
    as_of_dt: datetime,
) -> Tuple[Optional[int], Optional[str]]:
    if ttl_type == "null" and raw_ttl is None:
        return None, None
    if _is_nonnegative_sqlite_int(raw_ttl, ttl_type):
        try:
            cutoff_dt = as_of_dt - timedelta(seconds=raw_ttl)
        except (OverflowError, ValueError, TypeError):
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_INVALID_STORED_VALUE)
        cutoff_iso = "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
            cutoff_dt.year,
            cutoff_dt.month,
            cutoff_dt.day,
            cutoff_dt.hour,
            cutoff_dt.minute,
            cutoff_dt.second,
        )
        return raw_ttl, cutoff_iso
    raise _QualityAbort(STATUS_INCOMPLETE, REASON_INVALID_STORED_VALUE)


def _check_entry(
    check_id: str,
    severity: str,
    failed_count: int,
    reason_code: str,
    details: Dict[str, int],
) -> Dict[str, Any]:
    if severity == "invariant":
        status = STATUS_PASS if failed_count == 0 else STATUS_FAIL
    else:
        status = STATUS_PASS if failed_count == 0 else "warn"
    return {
        "id": check_id,
        "severity": severity,
        "status": status,
        "affected_records": int(failed_count),
        "reason_code": "ok" if failed_count == 0 else reason_code,
        "details": {key: int(val) for key, val in sorted(details.items())},
    }


def exit_code(report: Dict[str, Any]) -> int:
    status = report.get("status")
    reason = report.get("reason")
    if reason == REASON_INTERRUPTED:
        return 130
    if status == STATUS_PASS:
        return 0
    if status == STATUS_FAIL:
        return 1
    return 2


def _empty_report(
    as_of: str,
    as_of_chicago_date: str,
    max_seconds: float,
    status: str,
    reason: str,
    checks: Sequence[Dict[str, Any]] = (),
    warnings: Sequence[str] = (),
) -> Dict[str, Any]:
    completed_invariants = sum(
        1 for check in checks if check.get("severity") == "invariant"
    )
    failed_invariants = sum(
        1
        for check in checks
        if check.get("severity") == "invariant" and check.get("status") == STATUS_FAIL
    )
    warning_checks = sum(
        1
        for check in checks
        if check.get("severity") == "warning" and check.get("status") == "warn"
    )
    return {
        "report_version": REPORT_VERSION,
        "status": status,
        "reason": reason,
        "as_of": as_of,
        "as_of_chicago_date": as_of_chicago_date,
        "budget": {
            "max_seconds": float(max_seconds),
            "read_only": True,
            "single_snapshot": True,
        },
        "counting": {
            "unit": "source_records",
            "raw_total": None,
            "analytics_total": None,
            "suppressed": None,
        },
        "totals": None,
        "sources": [],
        "unmapped_reasons": None,
        "checks_summary": {
            "planned_invariants": len(PLANNED_INVARIANT_IDS),
            "completed_invariants": completed_invariants,
            "failed_invariants": failed_invariants,
            "warning_checks": warning_checks,
        },
        "checks": list(checks),
        "deferred_checks": [],
        "warnings": list(warnings),
    }


def run_quality(
    db_path: str = DEFAULT_DB_PATH,
    as_of: Optional[str] = None,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    should_stop: Optional[Callable[[], bool]] = None,
    clock: Callable[[], float] = time.monotonic,
) -> Dict[str, Any]:
    """Runs the bounded read-only local data-quality check and returns a sanitized report."""
    as_of_iso, as_of_dt, chicago_date = parse_as_of(as_of)
    budget = validate_max_seconds(max_seconds)
    started = clock()
    deadline = started + budget

    abort_reason: List[str] = []

    def check_interrupt_or_budget() -> None:
        if should_stop is not None and should_stop():
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_INTERRUPTED)
        if clock() > deadline:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_BUDGET_EXCEEDED)

    def progress_handler() -> int:
        if should_stop is not None and should_stop():
            abort_reason.append(REASON_INTERRUPTED)
            return 1
        if clock() > deadline:
            abort_reason.append(REASON_BUDGET_EXCEEDED)
            return 1
        return 0

    conn: Optional[sqlite3.Connection] = None
    try:
        check_interrupt_or_budget()
        conn, initial_layout = _open_snapshot(db_path, busy_timeout_ms, progress_handler)
        _verify_schema(conn)
        check_interrupt_or_budget()

        # Verify query_only pragma is active on the connection.
        query_only = int(conn.execute("PRAGMA query_only").fetchone()[0])
        if query_only != 1:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)

        # 1. Sources metadata and strict TTL storage/cutoff validation.
        source_rows = conn.execute(
            "SELECT id, name, freshness_ttl_seconds, "
            "typeof(freshness_ttl_seconds) AS ttl_type "
            "FROM sources ORDER BY id"
        ).fetchall()
        sources_by_id: Dict[str, sqlite3.Row] = {}
        validated_ttls: Dict[str, Tuple[Optional[int], Optional[str]]] = {}
        for s_row in source_rows:
            sid_key = str(s_row["id"])
            sources_by_id[sid_key] = s_row
            validated_ttls[sid_key] = _validate_source_ttl(
                s_row["freshness_ttl_seconds"], s_row["ttl_type"], as_of_dt
            )

        # 2. Aggregate raw & analytics totals and per-source event scans in SQL.
        valid_coords = _finite_in_bounds_sql("e.latitude", "e.longitude")
        valid_occ_date = _valid_date_sql("e.occurred_date")
        valid_occ_at = _valid_occurred_at_sql("e.occurred_at")
        valid_first_seen = _valid_utc_ts_sql("e.first_seen_at")
        valid_last_seen = _valid_utc_ts_sql("e.last_seen_at")
        has_supported_crime_centroid = (
            "EXISTS (SELECT 1 FROM events sc WHERE sc.source_id = '{crime}' "
            "AND sc.location_method = 'source' AND sc.block_key = e.block_key "
            "AND sc.latitude IS NOT NULL AND sc.longitude IS NOT NULL "
            "AND {sc_coords})"
        ).format(
            crime=CRIME_SOURCE_ID,
            sc_coords=_finite_in_bounds_sql("sc.latitude", "sc.longitude"),
        )
        has_centroid_row = (
            "EXISTS (SELECT 1 FROM block_centroids c WHERE c.block_key = e.block_key)"
        )
        centroid_supported = has_supported_crime_centroid

        # Identify any invalid (block, block_key) pairs over distinct non-null combinations.
        distinct_blocks = conn.execute(
            "SELECT block, block_key, COUNT(*) AS c FROM events "
            "WHERE block IS NOT NULL OR block_key IS NOT NULL "
            "GROUP BY block, block_key"
        ).fetchall()
        check_interrupt_or_budget()

        invalid_block_pairs = 0
        invalid_unmapped_block_keys = set()
        for b_row in distinct_blocks:
            b_val = b_row["block"]
            bk_val = b_row["block_key"]
            c_val = int(b_row["c"])
            if (
                not isinstance(b_val, str)
                or not isinstance(bk_val, str)
                or not b_val
                or not bk_val
                or hundred_block(b_val) != b_val
                or normalize_block_key(b_val) != bk_val
            ):
                invalid_block_pairs += c_val
                if isinstance(bk_val, str):
                    invalid_unmapped_block_keys.add(bk_val)

        # Overall and per-source event scan.
        event_scan_sql = """
        SELECT
            e.source_id AS source_id,
            COUNT(*) AS raw_total,
            SUM(CASE WHEN {suppressed} THEN 1 ELSE 0 END) AS suppressed_count,
            SUM(CASE WHEN e.latitude IS NOT NULL AND e.longitude IS NOT NULL THEN 1 ELSE 0 END) AS raw_mapped,
            SUM(CASE WHEN NOT {suppressed} AND e.latitude IS NOT NULL AND e.longitude IS NOT NULL THEN 1 ELSE 0 END) AS analytics_mapped,
            SUM(CASE WHEN e.occurred_date IS NULL THEN 1 ELSE 0 END) AS raw_undated,
            SUM(CASE WHEN NOT {suppressed} AND e.occurred_date IS NULL THEN 1 ELSE 0 END) AS analytics_undated,
            MIN(CASE WHEN {valid_occ_date} THEN e.occurred_date ELSE NULL END) AS raw_min_date,
            MAX(CASE WHEN {valid_occ_date} THEN e.occurred_date ELSE NULL END) AS raw_max_date,
            MIN(CASE WHEN NOT {suppressed} AND {valid_occ_date} THEN e.occurred_date ELSE NULL END) AS analytics_min_date,
            MAX(CASE WHEN NOT {suppressed} AND {valid_occ_date} THEN e.occurred_date ELSE NULL END) AS analytics_max_date,
            MIN(e.first_seen_at) AS min_first_seen_at,
            MAX(e.last_seen_at) AS max_last_seen_at,
            SUM(CASE WHEN e.location_method = 'source' AND e.latitude IS NOT NULL AND e.longitude IS NOT NULL THEN 1 ELSE 0 END) AS method_source_count,
            SUM(CASE WHEN e.location_method = 'block-centroid' AND e.latitude IS NOT NULL AND e.longitude IS NOT NULL THEN 1 ELSE 0 END) AS method_centroid_count,
            SUM(CASE WHEN e.latitude IS NULL AND e.longitude IS NULL AND e.location_method = 'unmapped' THEN 1 ELSE 0 END) AS clean_unmapped_count,
            SUM(CASE WHEN e.latitude IS NULL AND e.longitude IS NULL AND e.location_method = 'unmapped'
                      AND (e.block_key IS NULL OR e.block IS NULL OR TRIM(e.block_key) = '' OR TRIM(e.block) = '') THEN 1 ELSE 0 END) AS unmapped_unusable_block,
            SUM(CASE WHEN e.latitude IS NULL AND e.longitude IS NULL AND e.location_method = 'unmapped'
                      AND e.block_key IS NOT NULL AND e.block IS NOT NULL AND TRIM(e.block_key) <> '' AND TRIM(e.block) <> ''
                      AND {centroid_supported} THEN 1 ELSE 0 END) AS unmapped_awaiting_centroid,
            SUM(CASE WHEN e.latitude IS NULL AND e.longitude IS NULL AND e.location_method = 'unmapped'
                      AND e.block_key IS NOT NULL AND e.block IS NOT NULL AND TRIM(e.block_key) <> '' AND TRIM(e.block) <> ''
                      AND NOT {centroid_supported} THEN 1 ELSE 0 END) AS unmapped_no_centroid,
            SUM(CASE WHEN (e.latitude IS NULL) <> (e.longitude IS NULL) THEN 1 ELSE 0 END) AS half_null_coords,
            SUM(CASE WHEN e.latitude IS NOT NULL AND e.longitude IS NOT NULL AND NOT {valid_coords} THEN 1 ELSE 0 END) AS out_of_bounds_or_nonfinite_coords,
            SUM(CASE WHEN e.location_method NOT IN ('source', 'block-centroid', 'unmapped') THEN 1 ELSE 0 END) AS unknown_location_method,
            SUM(CASE WHEN e.location_method = 'unmapped' AND (e.latitude IS NOT NULL OR e.longitude IS NOT NULL) THEN 1 ELSE 0 END) AS unmapped_with_coords,
            SUM(CASE WHEN e.location_method IN ('source', 'block-centroid') AND (e.latitude IS NULL OR e.longitude IS NULL) THEN 1 ELSE 0 END) AS mapped_method_without_coords,
            SUM(CASE WHEN e.location_method = 'source' AND e.source_id <> '{crime}' THEN 1 ELSE 0 END) AS non_crime_source_coords,
            SUM(CASE WHEN e.location_method = 'block-centroid' AND (
                e.block_key IS NULL
                OR NOT EXISTS (
                    SELECT 1 FROM block_centroids c
                     WHERE c.block_key = e.block_key
                       AND ABS(c.latitude - e.latitude) <= 1e-9
                       AND ABS(c.longitude - e.longitude) <= 1e-9
                )
                OR NOT {has_supported_crime_centroid}
            ) THEN 1 ELSE 0 END) AS unsupported_or_mismatched_derived_coords,
            SUM(CASE WHEN (e.occurred_at IS NULL) <> (e.occurred_date IS NULL) THEN 1 ELSE 0 END) AS half_null_dates,
            SUM(CASE WHEN e.occurred_date IS NOT NULL AND NOT {valid_occ_date} THEN 1 ELSE 0 END) AS invalid_occurred_date,
            SUM(CASE WHEN e.occurred_at IS NOT NULL AND NOT {valid_occ_at} THEN 1 ELSE 0 END) AS invalid_occurred_at,
            SUM(CASE WHEN e.occurred_at IS NOT NULL AND e.occurred_date IS NOT NULL AND substr(e.occurred_at, 1, 10) <> e.occurred_date THEN 1 ELSE 0 END) AS occurred_at_date_mismatch,
            SUM(CASE WHEN e.occurred_date IS NOT NULL AND {valid_occ_date} AND e.occurred_date > ? THEN 1 ELSE 0 END) AS future_event_dates,
            SUM(CASE WHEN e.occurred_date IS NULL AND e.description LIKE '%later than today''s Chicago date: future-dated and unverified%' THEN 1 ELSE 0 END) AS retained_repaired_future_notes,
            SUM(CASE WHEN NOT {valid_first_seen} THEN 1 ELSE 0 END) AS invalid_first_seen,
            SUM(CASE WHEN NOT {valid_last_seen} THEN 1 ELSE 0 END) AS invalid_last_seen,
            SUM(CASE WHEN {valid_first_seen} AND {valid_last_seen} AND e.first_seen_at > e.last_seen_at THEN 1 ELSE 0 END) AS seen_order_inverted,
            SUM(CASE WHEN typeof(e.public_id) <> 'text' OR TRIM(e.public_id) = '' OR typeof(e.source_row_key) <> 'text' OR TRIM(e.source_row_key) = '' THEN 1 ELSE 0 END) AS blank_identity_fields
        FROM events e
        GROUP BY e.source_id
        ORDER BY e.source_id
        """.format(
            suppressed=_SUPPRESSED_SQL,
            centroid_supported=centroid_supported,
            valid_coords=valid_coords,
            crime=CRIME_SOURCE_ID,
            has_supported_crime_centroid=has_supported_crime_centroid,
            valid_occ_date=valid_occ_date,
            valid_occ_at=valid_occ_at,
            valid_first_seen=valid_first_seen,
            valid_last_seen=valid_last_seen,
        )
        scan_rows = conn.execute(event_scan_sql, (chicago_date,)).fetchall()
        check_interrupt_or_budget()

        # If any distinct non-null (block, block_key) pair was malformed on an unmapped row,
        # reclassify those unmapped rows into unusable_block so the 3 unmapped reasons remain exact.
        reclassified_by_source: Dict[str, Tuple[int, int]] = {}
        if invalid_unmapped_block_keys:
            for src_row in scan_rows:
                sid = str(src_row["source_id"])
                placeholders = ",".join("?" for _ in invalid_unmapped_block_keys)
                fix_row = conn.execute(
                    "SELECT "
                    "SUM(CASE WHEN {cs} THEN 1 ELSE 0 END) AS from_awaiting, "
                    "SUM(CASE WHEN NOT {cs} THEN 1 ELSE 0 END) AS from_no_centroid "
                    "FROM events e "
                    "WHERE e.source_id = ? AND e.latitude IS NULL AND e.longitude IS NULL "
                    "AND e.location_method = 'unmapped' AND e.block_key IS NOT NULL "
                    "AND e.block IS NOT NULL AND TRIM(e.block_key) <> '' AND TRIM(e.block) <> '' "
                    "AND e.block_key IN ({ph})".format(cs=centroid_supported, ph=placeholders),
                    [sid] + sorted(invalid_unmapped_block_keys),
                ).fetchone()
                reclassified_by_source[sid] = (
                    int(fix_row["from_awaiting"] or 0),
                    int(fix_row["from_no_centroid"] or 0),
                )

        # Check record_type codes across distinct values.
        distinct_types = conn.execute(
            "SELECT record_type, COUNT(*) AS c FROM events GROUP BY record_type"
        ).fetchall()
        invalid_record_types = sum(
            int(r["c"])
            for r in distinct_types
            if not isinstance(r["record_type"], str) or not SAFE_RECORD_TYPE.match(r["record_type"])
        )

        # 3. Check block_centroids integrity against official crime source coordinates.
        centroid_check_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_centroids,
                SUM(CASE WHEN NOT {valid_c_coords} OR typeof(c.sample_count) <> 'integer' OR c.sample_count < 1 OR c.block_key IS NULL OR TRIM(c.block_key) = '' OR c.block IS NULL OR TRIM(c.block) = '' THEN 1 ELSE 0 END) AS invalid_centroid_rows,
                SUM(CASE WHEN NOT {valid_c_updated} THEN 1 ELSE 0 END) AS invalid_centroid_timestamps
            FROM block_centroids c
            """.format(
                valid_c_coords=_finite_in_bounds_sql("c.latitude", "c.longitude"),
                valid_c_updated=_valid_utc_ts_sql("c.updated_at"),
            )
        ).fetchone()
        invalid_centroid_rows = int(centroid_check_row["invalid_centroid_rows"] or 0)
        invalid_centroid_timestamps = int(centroid_check_row["invalid_centroid_timestamps"] or 0)

        # Compare stored block_centroids with live crime-source aggregation.
        unsupported_centroids = int(
            conn.execute(
                """
                SELECT COUNT(*) AS c
                  FROM block_centroids bc
                  LEFT JOIN (
                    SELECT block_key,
                           AVG(latitude) AS lat,
                           AVG(longitude) AS lon,
                           COUNT(*) AS cnt
                      FROM events e
                     WHERE e.source_id = ?
                       AND e.block_key IS NOT NULL
                       AND e.latitude IS NOT NULL
                       AND e.longitude IS NOT NULL
                       AND e.location_method = 'source'
                       AND {valid_coords}
                     GROUP BY block_key
                  ) src ON src.block_key = bc.block_key
                 WHERE src.block_key IS NULL
                    OR src.cnt <> bc.sample_count
                    OR ABS(src.lat - bc.latitude) > 1e-9
                    OR ABS(src.lon - bc.longitude) > 1e-9
                """.format(valid_coords=valid_coords),
                (CRIME_SOURCE_ID,),
            ).fetchone()["c"]
            or 0
        )
        missing_centroids = int(
            conn.execute(
                """
                SELECT COUNT(*) AS c
                  FROM (
                    SELECT e.block_key
                      FROM events e
                     WHERE e.source_id = ?
                       AND e.block_key IS NOT NULL
                       AND e.latitude IS NOT NULL
                       AND e.longitude IS NOT NULL
                       AND e.location_method = 'source'
                       AND {valid_coords}
                     GROUP BY e.block_key
                  ) src
                  LEFT JOIN block_centroids bc ON bc.block_key = src.block_key
                 WHERE bc.block_key IS NULL
                """.format(valid_coords=valid_coords),
                (CRIME_SOURCE_ID,),
            ).fetchone()["c"]
            or 0
        )
        check_interrupt_or_budget()

        # 4. Check event_case_keys referential and normalization integrity.
        orphan_case_keys = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM event_case_keys ck "
                "LEFT JOIN events e ON e.id = ck.event_id WHERE e.id IS NULL"
            ).fetchone()["c"]
            or 0
        )
        unnormalized_case_keys = 0
        for ck_row in conn.execute(
            "SELECT case_key, COUNT(*) AS c FROM event_case_keys "
            "WHERE typeof(case_key) <> 'text' OR case_key = '' OR case_key <> UPPER(TRIM(case_key)) "
            "GROUP BY case_key"
        ):
            unnormalized_case_keys += int(ck_row["c"])

        # 5. Check import_runs schema, timestamps, statuses, reasons, and JSON signatures/cursors.
        run_rows = conn.execute(
            "SELECT id, source_id, status, started_at, heartbeat_at, finished_at, "
            "pages_committed, typeof(pages_committed) AS pages_committed_type, "
            "rows_seen, typeof(rows_seen) AS rows_seen_type, "
            "rows_written, typeof(rows_written) AS rows_written_type, "
            "reason, schema_version, "
            "query_signature, cursor FROM import_runs ORDER BY source_id, started_at DESC, rowid DESC"
        ).fetchall()

        invalid_run_schema = 0
        invalid_run_status_or_reason = 0
        invalid_run_timestamps = 0
        invalid_run_counts = 0
        invalid_run_signatures = 0
        invalid_run_cursors = 0
        unregistered_run_sources = 0

        for r_row in run_rows:
            r_source = r_row["source_id"] if isinstance(r_row["source_id"], str) else ""
            if r_source not in sources_by_id or r_source not in REGISTERED_SOURCES:
                unregistered_run_sources += 1
            if (
                not isinstance(r_row["schema_version"], str)
                or r_row["schema_version"] != SCHEMA_VERSION
            ):
                invalid_run_schema += 1
            r_status = r_row["status"]
            r_reason = r_row["reason"]
            if r_status not in VALID_RUN_STATUSES or (
                r_reason is not None and r_reason not in VALID_RUN_REASONS
            ):
                invalid_run_status_or_reason += 1

            s_at = r_row["started_at"]
            h_at = r_row["heartbeat_at"]
            f_at = r_row["finished_at"]
            if (
                not _is_valid_utc_ts(s_at)
                or not _is_valid_utc_ts(h_at)
                or str(s_at) > str(h_at)
                or (f_at is not None and (not _is_valid_utc_ts(f_at) or str(s_at) > str(f_at)))
            ):
                invalid_run_timestamps += 1

            if not (
                _is_nonnegative_sqlite_int(
                    r_row["pages_committed"], r_row["pages_committed_type"]
                )
                and _is_nonnegative_sqlite_int(r_row["rows_seen"], r_row["rows_seen_type"])
                and _is_nonnegative_sqlite_int(
                    r_row["rows_written"], r_row["rows_written_type"]
                )
            ):
                invalid_run_counts += 1

            try:
                sig = (
                    json.loads(r_row["query_signature"])
                    if isinstance(r_row["query_signature"], str)
                    else None
                )
            except (TypeError, ValueError):
                sig = None
            if not isinstance(sig, dict) or sig.get("source") not in (None, r_source):
                invalid_run_signatures += 1

            if r_row["cursor"] is not None:
                try:
                    cur = (
                        json.loads(r_row["cursor"])
                        if isinstance(r_row["cursor"], str)
                        else None
                    )
                except (TypeError, ValueError):
                    cur = None
                if not isinstance(cur, dict):
                    invalid_run_cursors += 1

        check_interrupt_or_budget()

        # 6. Build per-source summaries (including unregistered event sources if any exist).
        scan_by_source = {str(r["source_id"]): r for r in scan_rows}
        all_source_ids = sorted(set(REGISTERED_SOURCES) | set(sources_by_id) | set(scan_by_source))

        unregistered_event_rows = sum(
            int(r["raw_total"])
            for r in scan_rows
            if str(r["source_id"]) not in sources_by_id
            or str(r["source_id"]) not in REGISTERED_SOURCES
        )
        missing_registered_sources = sum(
            1 for sid in REGISTERED_SOURCES if sid not in sources_by_id
        )

        raw_total = 0
        raw_mapped = 0
        raw_undated = 0
        analytics_total = 0
        analytics_mapped = 0
        analytics_undated = 0
        suppressed_total = 0
        raw_min_dates: List[str] = []
        raw_max_dates: List[str] = []
        analytics_min_dates: List[str] = []
        analytics_max_dates: List[str] = []

        total_unusable_block = 0
        total_no_centroid = 0
        total_awaiting_centroid = 0
        total_invalid_coord_method = 0

        half_null_coords = 0
        out_of_bounds_coords = 0
        unknown_location_method = 0
        unmapped_with_coords = 0
        mapped_method_without_coords = 0
        non_crime_source_coords = 0
        unsupported_derived_coords = 0
        half_null_dates = 0
        invalid_occurred_date = 0
        invalid_occurred_at = 0
        occurred_at_date_mismatch = 0
        future_event_dates = 0
        retained_repaired_future_notes = 0
        invalid_first_seen = 0
        invalid_last_seen = 0
        seen_order_inverted = 0
        blank_identity_fields = 0

        sources_report: List[Dict[str, Any]] = []
        unmapped_by_source: Dict[str, Dict[str, int]] = {}
        incomplete_coverage_sources = 0
        stale_observation_total = 0

        for sid in all_source_ids:
            s_scan = scan_by_source.get(sid)
            ttl, cutoff_iso = validated_ttls.get(sid, (None, None))

            s_raw_total = int(s_scan["raw_total"] or 0) if s_scan is not None else 0
            s_suppressed = int(s_scan["suppressed_count"] or 0) if s_scan is not None else 0
            s_analytics_total = s_raw_total - s_suppressed
            s_raw_mapped = int(s_scan["raw_mapped"] or 0) if s_scan is not None else 0
            s_raw_unmapped = s_raw_total - s_raw_mapped
            s_analytics_mapped = int(s_scan["analytics_mapped"] or 0) if s_scan is not None else 0
            s_analytics_unmapped = s_analytics_total - s_analytics_mapped
            s_raw_undated = int(s_scan["raw_undated"] or 0) if s_scan is not None else 0
            s_analytics_undated = int(s_scan["analytics_undated"] or 0) if s_scan is not None else 0

            s_unusable = int(s_scan["unmapped_unusable_block"] or 0) if s_scan is not None else 0
            s_awaiting = int(s_scan["unmapped_awaiting_centroid"] or 0) if s_scan is not None else 0
            s_no_centroid = int(s_scan["unmapped_no_centroid"] or 0) if s_scan is not None else 0
            if sid in reclassified_by_source:
                from_awaiting, from_no_centroid = reclassified_by_source[sid]
                s_awaiting -= from_awaiting
                s_no_centroid -= from_no_centroid
                s_unusable += from_awaiting + from_no_centroid

            s_clean_unmapped = int(s_scan["clean_unmapped_count"] or 0) if s_scan is not None else 0
            s_half_null = int(s_scan["half_null_coords"] or 0) if s_scan is not None else 0
            s_oob = int(s_scan["out_of_bounds_or_nonfinite_coords"] or 0) if s_scan is not None else 0
            s_unk_method = int(s_scan["unknown_location_method"] or 0) if s_scan is not None else 0
            s_unmapped_coords = int(s_scan["unmapped_with_coords"] or 0) if s_scan is not None else 0
            s_mapped_no_coords = int(s_scan["mapped_method_without_coords"] or 0) if s_scan is not None else 0
            s_invalid_state = s_half_null + s_oob + s_unk_method + s_unmapped_coords + s_mapped_no_coords

            if s_scan is not None:
                if s_scan["raw_min_date"]:
                    raw_min_dates.append(str(s_scan["raw_min_date"]))
                if s_scan["raw_max_date"]:
                    raw_max_dates.append(str(s_scan["raw_max_date"]))
                if s_scan["analytics_min_date"]:
                    analytics_min_dates.append(str(s_scan["analytics_min_date"]))
                if s_scan["analytics_max_date"]:
                    analytics_max_dates.append(str(s_scan["analytics_max_date"]))

                half_null_coords += s_half_null
                out_of_bounds_coords += s_oob
                unknown_location_method += s_unk_method
                unmapped_with_coords += s_unmapped_coords
                mapped_method_without_coords += s_mapped_no_coords
                non_crime_source_coords += int(s_scan["non_crime_source_coords"] or 0)
                unsupported_derived_coords += int(
                    s_scan["unsupported_or_mismatched_derived_coords"] or 0
                )
                half_null_dates += int(s_scan["half_null_dates"] or 0)
                invalid_occurred_date += int(s_scan["invalid_occurred_date"] or 0)
                invalid_occurred_at += int(s_scan["invalid_occurred_at"] or 0)
                occurred_at_date_mismatch += int(s_scan["occurred_at_date_mismatch"] or 0)
                future_event_dates += int(s_scan["future_event_dates"] or 0)
                retained_repaired_future_notes += int(
                    s_scan["retained_repaired_future_notes"] or 0
                )
                invalid_first_seen += int(s_scan["invalid_first_seen"] or 0)
                invalid_last_seen += int(s_scan["invalid_last_seen"] or 0)
                seen_order_inverted += int(s_scan["seen_order_inverted"] or 0)
                blank_identity_fields += int(s_scan["blank_identity_fields"] or 0)

            # Observation freshness evaluation against explicit as_of UTC instant.
            recent_obs = 0
            stale_obs = 0
            unknown_obs = int(s_scan["invalid_last_seen"] or 0) if s_scan is not None else 0
            if ttl is not None and cutoff_iso is not None:
                if s_raw_total > 0:
                    f_row = conn.execute(
                        "SELECT "
                        "SUM(CASE WHEN {valid_ls} AND e.last_seen_at >= ? THEN 1 ELSE 0 END) AS recent_c, "
                        "SUM(CASE WHEN {valid_ls} AND e.last_seen_at < ? THEN 1 ELSE 0 END) AS stale_c "
                        "FROM events e WHERE e.source_id = ?".format(valid_ls=valid_last_seen),
                        (cutoff_iso, cutoff_iso, sid),
                    ).fetchone()
                    recent_obs = int(f_row["recent_c"] or 0)
                    stale_obs = int(f_row["stale_c"] or 0)
                    stale_observation_total += stale_obs

            # Coverage run status for this source (excluding private recheck and incremental runs).
            cov_status = "not_imported" if s_raw_total == 0 else "partial"
            for r_row in run_rows:
                if str(r_row["source_id"]) != sid:
                    continue
                try:
                    sig = (
                        json.loads(r_row["query_signature"])
                        if isinstance(r_row["query_signature"], str)
                        else {}
                    )
                except (TypeError, ValueError):
                    sig = {}
                # Private maintenance runs (recheck, incremental head refresh) never describe
                # historical coverage.
                if isinstance(sig, dict) and sig.get("mode") in ("recheck", "incremental"):
                    continue
                scope = str(sig.get("record_type") or "") if isinstance(sig, dict) else ""
                if scope == "":
                    r_status_val = r_row["status"]
                    cov_status = (
                        r_status_val
                        if isinstance(r_status_val, str) and r_status_val in VALID_RUN_STATUSES
                        else "partial"
                    )
                    break
            if cov_status != "complete" or s_raw_total == 0:
                incomplete_coverage_sources += 1

            raw_total += s_raw_total
            raw_mapped += s_raw_mapped
            raw_undated += s_raw_undated
            analytics_total += s_analytics_total
            analytics_mapped += s_analytics_mapped
            analytics_undated += s_analytics_undated
            suppressed_total += s_suppressed

            total_unusable_block += s_unusable
            total_no_centroid += s_no_centroid
            total_awaiting_centroid += s_awaiting
            total_invalid_coord_method += s_invalid_state

            unmapped_entry = {
                "unmapped_total": s_raw_unmapped,
                "genuinely_unmapped": s_clean_unmapped,
                "unusable_block": s_unusable,
                "no_supported_centroid": s_no_centroid,
                "awaiting_centroid_assignment": s_awaiting,
                "invalid_coordinate_or_method_state": s_invalid_state,
            }
            unmapped_by_source[sid] = unmapped_entry

            sources_report.append(
                {
                    "id": sid,
                    "registered": sid in REGISTERED_SOURCES and sid in sources_by_id,
                    "raw_total": s_raw_total,
                    "analytics_total": s_analytics_total,
                    "suppressed": s_suppressed,
                    "dated": s_raw_total - s_raw_undated,
                    "undated": s_raw_undated,
                    "analytics_dated": s_analytics_total - s_analytics_undated,
                    "analytics_undated": s_analytics_undated,
                    "loaded_date_range": {
                        "from": str(s_scan["raw_min_date"])
                        if s_scan is not None and s_scan["raw_min_date"]
                        else None,
                        "to": str(s_scan["raw_max_date"])
                        if s_scan is not None and s_scan["raw_max_date"]
                        else None,
                    },
                    "mapping": {
                        "mapped": s_raw_mapped,
                        "unmapped": s_raw_unmapped,
                        "analytics_mapped": s_analytics_mapped,
                        "analytics_unmapped": s_analytics_unmapped,
                        "source_coordinates": int(s_scan["method_source_count"] or 0)
                        if s_scan is not None
                        else 0,
                        "block_centroid_coordinates": int(s_scan["method_centroid_count"] or 0)
                        if s_scan is not None
                        else 0,
                        "unmapped_reasons": unmapped_entry,
                    },
                    "freshness": {
                        "ttl_seconds": ttl,
                        "cutoff_utc": cutoff_iso,
                        "recent_observation_count": recent_obs if ttl is not None else 0,
                        "stale_count": stale_obs if ttl is not None else 0,
                        "unknown_count": unknown_obs if ttl is not None else 0,
                        "not_applicable_count": s_raw_total if ttl is None else 0,
                    },
                    "coverage_run_status": cov_status,
                }
            )

        check_interrupt_or_budget()

        # 7. Assemble fixed invariant and warning checks.
        coord_bounds_failures = half_null_coords + out_of_bounds_coords + invalid_centroid_rows
        coord_method_failures = (
            unknown_location_method + unmapped_with_coords + mapped_method_without_coords
        )
        derived_support_failures = unsupported_derived_coords + unsupported_centroids
        date_consistency_failures = (
            half_null_dates
            + invalid_occurred_date
            + invalid_occurred_at
            + occurred_at_date_mismatch
            + invalid_block_pairs
        )
        obs_ts_failures = (
            invalid_first_seen
            + invalid_last_seen
            + seen_order_inverted
            + invalid_centroid_timestamps
        )
        ref_integrity_failures = (
            unregistered_event_rows
            + missing_registered_sources
            + orphan_case_keys
            + unnormalized_case_keys
            + blank_identity_fields
            + invalid_record_types
        )
        runs_failures = (
            unregistered_run_sources
            + invalid_run_schema
            + invalid_run_status_or_reason
            + invalid_run_timestamps
            + invalid_run_counts
            + invalid_run_signatures
            + invalid_run_cursors
        )

        checks: List[Dict[str, Any]] = [
            _check_entry(
                "paired_finite_in_bounds_coordinates",
                "invariant",
                coord_bounds_failures,
                "invalid_coordinates",
                {
                    "half_null_coordinates": half_null_coords,
                    "out_of_bounds_or_nonfinite_events": out_of_bounds_coords,
                    "invalid_centroid_rows": invalid_centroid_rows,
                },
            ),
            _check_entry(
                "coordinate_method_consistency",
                "invariant",
                coord_method_failures,
                "coordinate_method_mismatch",
                {
                    "unknown_location_method": unknown_location_method,
                    "unmapped_with_coordinates": unmapped_with_coords,
                    "mapped_method_without_coordinates": mapped_method_without_coords,
                },
            ),
            _check_entry(
                "source_coordinates_provenance",
                "invariant",
                non_crime_source_coords,
                "unauthorized_source_coordinates",
                {"non_crime_source_coordinates": non_crime_source_coords},
            ),
            _check_entry(
                "derived_coordinates_supported",
                "invariant",
                derived_support_failures,
                "unsupported_or_stale_centroids",
                {
                    "unsupported_or_mismatched_events": unsupported_derived_coords,
                    "unsupported_or_mismatched_centroids": unsupported_centroids,
                },
            ),
            _check_entry(
                "event_dates_and_consistency",
                "invariant",
                date_consistency_failures,
                "invalid_event_date_or_block",
                {
                    "half_null_event_dates": half_null_dates,
                    "invalid_occurred_date": invalid_occurred_date,
                    "invalid_occurred_at": invalid_occurred_at,
                    "occurred_at_date_mismatch": occurred_at_date_mismatch,
                    "noncanonical_block_or_key": invalid_block_pairs,
                },
            ),
            _check_entry(
                "no_future_event_dates",
                "invariant",
                future_event_dates,
                "future_event_dates_present",
                {
                    "future_dated_events": future_event_dates,
                    "retained_repaired_future_notes": retained_repaired_future_notes,
                },
            ),
            _check_entry(
                "observation_timestamps_valid",
                "invariant",
                obs_ts_failures,
                "invalid_observation_timestamps",
                {
                    "invalid_first_seen_at": invalid_first_seen,
                    "invalid_last_seen_at": invalid_last_seen,
                    "first_seen_after_last_seen": seen_order_inverted,
                    "invalid_centroid_updated_at": invalid_centroid_timestamps,
                },
            ),
            _check_entry(
                "source_and_case_key_integrity",
                "invariant",
                ref_integrity_failures,
                "referential_or_identity_violation",
                {
                    "unregistered_event_source_rows": unregistered_event_rows,
                    "missing_registered_sources": missing_registered_sources,
                    "orphan_case_keys": orphan_case_keys,
                    "unnormalized_or_empty_case_keys": unnormalized_case_keys,
                    "blank_identity_fields": blank_identity_fields,
                    "invalid_record_types": invalid_record_types,
                },
            ),
            _check_entry(
                "import_runs_valid",
                "invariant",
                runs_failures,
                "invalid_import_runs",
                {
                    "unregistered_run_sources": unregistered_run_sources,
                    "schema_version_mismatch": invalid_run_schema,
                    "invalid_status_or_reason": invalid_run_status_or_reason,
                    "invalid_run_timestamps": invalid_run_timestamps,
                    "negative_or_null_run_counts": invalid_run_counts,
                    "invalid_query_signature": invalid_run_signatures,
                    "invalid_cursor_json": invalid_run_cursors,
                },
            ),
            _check_entry(
                "unmapped_awaiting_centroid_assignment",
                "warning",
                total_awaiting_centroid + missing_centroids,
                "awaiting_centroid_assignment",
                {
                    "awaiting_centroid_assignment": total_awaiting_centroid,
                    "unmaterialized_crime_centroids": missing_centroids,
                },
            ),
            _check_entry(
                "unmapped_without_local_support",
                "warning",
                total_no_centroid + total_unusable_block,
                "unmapped_records_present",
                {
                    "no_supported_centroid": total_no_centroid,
                    "unusable_block": total_unusable_block,
                },
            ),
            _check_entry(
                "source_coverage_incomplete",
                "warning",
                incomplete_coverage_sources,
                "incomplete_source_coverage",
                {"incomplete_sources": incomplete_coverage_sources},
            ),
            _check_entry(
                "stale_observations_present",
                "warning",
                stale_observation_total,
                "stale_observations",
                {"stale_observations": stale_observation_total},
            ),
        ]

        # Final stop and layout check so a signal or layout change during reads is never swallowed.
        if _inspect_layout(os.path.abspath(db_path)) != initial_layout:
            raise _QualityAbort(STATUS_INCOMPLETE, REASON_OPEN_FAILED)
        check_interrupt_or_budget()

        failed_invariants = sum(
            1
            for check in checks
            if check["severity"] == "invariant" and check["status"] == STATUS_FAIL
        )
        warning_checks = sum(
            1
            for check in checks
            if check["severity"] == "warning" and check["status"] == "warn"
        )
        overall_status = STATUS_PASS if failed_invariants == 0 else STATUS_FAIL
        if failed_invariants > 0:
            overall_reason = REASON_INVARIANT_FAILED
        elif warning_checks > 0:
            overall_reason = REASON_PASSED_WITH_WARNINGS
        else:
            overall_reason = REASON_CHECKS_PASSED

        warnings = [
            "Counts measure retained source records, not unique incidents or unique vehicles.",
            "Missing centroid support requires a verified local or licensed reference; unusable blocks remain unmapped.",
            "A passed quality check means stored rows satisfy local invariants, not that upstream archives are complete or current.",
        ]

        return {
            "report_version": REPORT_VERSION,
            "status": overall_status,
            "reason": overall_reason,
            "as_of": as_of_iso,
            "as_of_chicago_date": chicago_date,
            "budget": {
                "max_seconds": budget,
                "read_only": True,
                "single_snapshot": True,
            },
            "counting": {
                "unit": "source_records",
                "raw_total": raw_total,
                "analytics_total": analytics_total,
                "suppressed": suppressed_total,
            },
            "totals": {
                "unit": "source_records",
                "raw": {
                    "total": raw_total,
                    "mapped": raw_mapped,
                    "unmapped": raw_total - raw_mapped,
                    "dated": raw_total - raw_undated,
                    "undated": raw_undated,
                    "date_range": {
                        "from": min(raw_min_dates) if raw_min_dates else None,
                        "to": max(raw_max_dates) if raw_max_dates else None,
                    },
                },
                "analytics": {
                    "total": analytics_total,
                    "mapped": analytics_mapped,
                    "unmapped": analytics_total - analytics_mapped,
                    "dated": analytics_total - analytics_undated,
                    "undated": analytics_undated,
                    "date_range": {
                        "from": min(analytics_min_dates) if analytics_min_dates else None,
                        "to": max(analytics_max_dates) if analytics_max_dates else None,
                    },
                },
                "suppressed": suppressed_total,
            },
            "sources": sources_report,
            "unmapped_reasons": {
                "unmapped_total": raw_total - raw_mapped,
                "genuinely_unmapped": total_unusable_block
                + total_no_centroid
                + total_awaiting_centroid,
                "unusable_block": total_unusable_block,
                "no_supported_centroid": total_no_centroid,
                "awaiting_centroid_assignment": total_awaiting_centroid,
                "invalid_coordinate_or_method_state": total_invalid_coord_method,
                "by_source": unmapped_by_source,
            },
            "checks_summary": {
                "planned_invariants": len(PLANNED_INVARIANT_IDS),
                "completed_invariants": len(PLANNED_INVARIANT_IDS),
                "failed_invariants": failed_invariants,
                "warning_checks": warning_checks,
            },
            "checks": checks,
            "deferred_checks": [],
            "warnings": warnings,
        }
    except _QualityAbort as abort:
        return _empty_report(
            as_of_iso,
            chicago_date,
            budget,
            abort.status,
            abort.reason,
            warnings=[
                "Quality checks did not complete; partial or aborted diagnostics are never treated as a pass."
            ],
        )
    except KeyboardInterrupt:
        return _empty_report(
            as_of_iso,
            chicago_date,
            budget,
            STATUS_INCOMPLETE,
            REASON_INTERRUPTED,
            warnings=[
                "Quality check was interrupted before completion; partial diagnostics are never treated as a pass."
            ],
        )
    except sqlite3.Error:
        if abort_reason:
            reason = abort_reason[-1]
        elif should_stop is not None and should_stop():
            reason = REASON_INTERRUPTED
        elif clock() > deadline:
            reason = REASON_BUDGET_EXCEEDED
        else:
            reason = REASON_OPEN_FAILED
        return _empty_report(
            as_of_iso,
            chicago_date,
            budget,
            STATUS_INCOMPLETE,
            reason,
            warnings=[
                "Quality checks did not complete; partial or aborted diagnostics are never treated as a pass."
            ],
        )
    except (ValueError, TypeError, OverflowError):
        return _empty_report(
            as_of_iso,
            chicago_date,
            budget,
            STATUS_INCOMPLETE,
            REASON_INVALID_STORED_VALUE,
            warnings=[
                "Quality checks did not complete; partial or aborted diagnostics are never treated as a pass."
            ],
        )
    finally:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass
