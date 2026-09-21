"""SQLite access shared with the API server.

The schema lives in shared/schema.sql and is applied identically by both runtimes. WAL plus a
busy timeout lets the API keep serving reads while a collection run commits pages.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Sequence

from . import SCHEMA_VERSION

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared", "schema.sql")
DEFAULT_DB_PATH = os.path.join("data", "vehicles.sqlite")


class SchemaMismatch(RuntimeError):
    """Raised when the database schema version is not the one this collector understands."""


class ResumeMismatch(RuntimeError):
    """Raised when an existing run cannot be resumed with the requested settings."""


def utcnow() -> str:
    """Import/observation timestamps are real UTC instants; event dates never come from here."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str = DEFAULT_DB_PATH, busy_timeout_ms: int = 10000) -> sqlite3.Connection:
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=busy_timeout_ms / 1000.0)
    conn.row_factory = sqlite3.Row
    # Explicit transaction control: each page commit is one atomic BEGIN/COMMIT.
    conn.isolation_level = None
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = {}".format(int(busy_timeout_ms)))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as handle:
        conn.executescript(handle.read())
    version = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'schema_version'"
    ).fetchone()
    if version is None or version["value"] != SCHEMA_VERSION:
        raise SchemaMismatch(
            "database schema version {} is not supported".format(
                version["value"] if version else "missing"
            )
        )
    ensure_salt(conn)
    return conn


def ensure_salt(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM schema_meta WHERE key = 'public_id_salt'").fetchone()
    if row is not None:
        return row["value"]
    salt = secrets.token_hex(24)
    conn.execute(
        "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('public_id_salt', ?)", (salt,)
    )
    return conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'public_id_salt'"
    ).fetchone()["value"]


@dataclass
class EventRecord:
    """One normalized source record, already reduced to publishable geography."""

    source_id: str
    source_row_key: str
    record_type: str
    occurred_at: Optional[str] = None
    occurred_date: Optional[str] = None
    block: Optional[str] = None
    block_key: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_method: str = "unmapped"
    description: Optional[str] = None
    vehicle_make: Optional[str] = None
    vehicle_year: Optional[int] = None
    # PRIVATE: normalized RD / case number used only for cross-source suppression.
    case_key: Optional[str] = None


_INSERT_EVENT = """
INSERT INTO events (
  public_id, source_id, source_row_key, record_type, occurred_at, occurred_date,
  block, block_key, latitude, longitude, location_method, description,
  vehicle_make, vehicle_year, first_seen_at, last_seen_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (source_id, source_row_key) DO UPDATE SET
  record_type   = excluded.record_type,
  occurred_at   = excluded.occurred_at,
  occurred_date = excluded.occurred_date,
  block         = excluded.block,
  block_key     = excluded.block_key,
  description   = excluded.description,
  vehicle_make  = excluded.vehicle_make,
  vehicle_year  = excluded.vehicle_year,
  last_seen_at  = excluded.last_seen_at,
  latitude = CASE
    WHEN ? = 1 THEN excluded.latitude
    WHEN excluded.block_key IS NOT events.block_key THEN NULL
    ELSE events.latitude END,
  longitude = CASE
    WHEN ? = 1 THEN excluded.longitude
    WHEN excluded.block_key IS NOT events.block_key THEN NULL
    ELSE events.longitude END,
  location_method = CASE
    WHEN ? = 1 THEN excluded.location_method
    WHEN excluded.block_key IS NOT events.block_key THEN 'unmapped'
    ELSE events.location_method END
"""


def upsert_event(
    conn: sqlite3.Connection,
    record: EventRecord,
    public_id: str,
    authoritative_location: bool,
    seen_at: Optional[str] = None,
) -> int:
    """Idempotent within-source upsert keyed on the stable source row identity.

    ``authoritative_location`` marks sources that publish their own coordinates (official
    crime reports). For sources without coordinates, a locally derived block centroid is kept
    across re-imports unless the block itself changed.
    """
    now = seen_at or utcnow()
    flag = 1 if authoritative_location else 0
    conn.execute(
        _INSERT_EVENT,
        (
            public_id,
            record.source_id,
            record.source_row_key,
            record.record_type,
            record.occurred_at,
            record.occurred_date,
            record.block,
            record.block_key,
            record.latitude,
            record.longitude,
            record.location_method,
            record.description,
            record.vehicle_make,
            record.vehicle_year,
            now,
            now,
            flag,
            flag,
            flag,
        ),
    )
    row = conn.execute(
        "SELECT id FROM events WHERE source_id = ? AND source_row_key = ?",
        (record.source_id, record.source_row_key),
    ).fetchone()
    event_id = int(row["id"])
    if record.case_key:
        conn.execute(
            "INSERT INTO event_case_keys (event_id, case_key) VALUES (?, ?) "
            "ON CONFLICT (event_id) DO UPDATE SET case_key = excluded.case_key",
            (event_id, record.case_key),
        )
    else:
        # A corrected record that lost its case number must also lose the private link.
        conn.execute("DELETE FROM event_case_keys WHERE event_id = ?", (event_id,))
    return event_id


@dataclass
class Run:
    id: str
    source_id: str
    query_signature: Dict[str, Any]
    cursor: Dict[str, Any] = field(default_factory=dict)
    pages_committed: int = 0
    rows_seen: int = 0
    rows_written: int = 0


def recover_abandoned_runs(conn: sqlite3.Connection, source_id: str) -> int:
    """Marks previously crashed runs as interrupted partials, never as complete.

    Callers MUST already hold this source's advisory lock (``ingestion.locks.source_lock``).
    Without it a second collector would relabel a live run as crashed and both processes would
    then advance the same cursor.
    """
    cursor = conn.execute(
        "UPDATE import_runs SET status = 'partial', reason = COALESCE(reason, 'interrupted'), "
        "finished_at = COALESCE(finished_at, ?) WHERE source_id = ? AND status = 'running'",
        (utcnow(), source_id),
    )
    return cursor.rowcount or 0


# An unfinished run in any of these states still owns a durable cursor worth continuing.
# A transient network failure must not throw that cursor away and restart from scratch.
RESUMABLE_STATUSES = ("running", "partial", "failed", "unavailable")


def latest_run(conn: sqlite3.Connection, source_id: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
        (source_id,),
    ).fetchone()


def find_resumable_run(conn: sqlite3.Connection, source_id: str) -> Optional[sqlite3.Row]:
    """The latest run for this source, if it is still resumable.

    Only the latest run is ever considered. Scanning further back would let an old partial run
    resurface behind a newer completed refresh and reopen coverage that has since been
    superseded. A run recorded under a different schema version is not resumed either: its
    cursor was written by code this collector cannot vouch for, so a fresh run starts instead.
    """
    row = latest_run(conn, source_id)
    if row is None:
        return None
    if row["status"] not in RESUMABLE_STATUSES:
        return None
    if (row["schema_version"] or "") != SCHEMA_VERSION:
        return None
    return row


def start_run(
    conn: sqlite3.Connection,
    source_id: str,
    query_signature: Dict[str, Any],
    requested_from: Optional[str] = None,
    requested_to: Optional[str] = None,
    page_budget: Optional[int] = None,
) -> Run:
    run = Run(id=str(uuid.uuid4()), source_id=source_id, query_signature=query_signature)
    now = utcnow()
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
        "requested_from, requested_to, page_budget, query_signature, schema_version) "
        "VALUES (?, ?, 'running', ?, ?, ?, ?, ?, ?, ?)",
        (
            run.id,
            source_id,
            now,
            now,
            requested_from,
            requested_to,
            page_budget,
            json.dumps(query_signature, sort_keys=True),
            SCHEMA_VERSION,
        ),
    )
    conn.execute("COMMIT")
    return run


def resume_or_start_run(
    conn: sqlite3.Connection,
    source_id: str,
    query_signature: Dict[str, Any],
    requested_from: Optional[str] = None,
    requested_to: Optional[str] = None,
    page_budget: Optional[int] = None,
    refresh: bool = False,
) -> Run:
    """Resumes the latest compatible unfinished run, or starts a new one.

    A deliberate ``refresh`` always starts a new run from the beginning. Resuming with
    different query settings is rejected rather than silently mixing two scopes, so a changed
    date range or page size is an explicit operator decision.
    """
    if not refresh:
        existing = find_resumable_run(conn, source_id)
        if existing is not None:
            stored = json.loads(existing["query_signature"])
            if stored != query_signature:
                raise ResumeMismatch(
                    "an unfinished run for this source used different settings; "
                    "rerun with --refresh to start a new run"
                )
            conn.execute(
                "UPDATE import_runs SET status = 'running', heartbeat_at = ?, finished_at = NULL, "
                "reason = NULL, page_budget = ? WHERE id = ?",
                (utcnow(), page_budget, existing["id"]),
            )
            return Run(
                id=existing["id"],
                source_id=source_id,
                query_signature=stored,
                cursor=json.loads(existing["cursor"]) if existing["cursor"] else {},
                pages_committed=int(existing["pages_committed"]),
                rows_seen=int(existing["rows_seen"]),
                rows_written=int(existing["rows_written"]),
            )
    return start_run(conn, source_id, query_signature, requested_from, requested_to, page_budget)


def commit_page(
    conn: sqlite3.Connection,
    run: Run,
    records: Sequence[EventRecord],
    salt: str,
    authoritative_location: bool,
    cursor: Dict[str, Any],
    public_id_fn,
) -> int:
    """Writes one page and its checkpoint in a single transaction.

    Either the whole page and the advanced cursor are durable, or neither is: a crash mid-page
    leaves the previous checkpoint intact, and replaying that page upserts the same rows.
    """
    now = utcnow()
    conn.execute("BEGIN IMMEDIATE")
    try:
        written = 0
        for record in records:
            upsert_event(
                conn,
                record,
                public_id_fn(salt, record.source_id, record.source_row_key),
                authoritative_location,
                seen_at=now,
            )
            written += 1
        run.pages_committed += 1
        run.rows_seen += len(records)
        run.rows_written += written
        run.cursor = cursor
        conn.execute(
            "UPDATE import_runs SET pages_committed = ?, rows_seen = ?, rows_written = ?, "
            "cursor = ?, heartbeat_at = ? WHERE id = ?",
            (
                run.pages_committed,
                run.rows_seen,
                run.rows_written,
                json.dumps(cursor, sort_keys=True),
                now,
                run.id,
            ),
        )
        conn.execute("COMMIT")
        return written
    except Exception:
        conn.execute("ROLLBACK")
        raise


def finish_run(conn: sqlite3.Connection, run: Run, status: str, reason: Optional[str]) -> None:
    conn.execute(
        "UPDATE import_runs SET status = ?, reason = ?, finished_at = ?, heartbeat_at = ? "
        "WHERE id = ?",
        (status, reason, utcnow(), utcnow(), run.id),
    )


def delete_source_rows(conn: sqlite3.Connection, source_id: str) -> int:
    """Used only by an explicit operator reset (correction re-import), never by a partial run."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.execute("DELETE FROM events WHERE source_id = ?", (source_id,))
        conn.execute("COMMIT")
        return cursor.rowcount or 0
    except Exception:
        conn.execute("ROLLBACK")
        raise
