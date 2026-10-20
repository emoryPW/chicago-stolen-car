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
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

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
    # When this run first started. Carried so a page can tell rows this same run already wrote
    # apart from rows that were in the table before it began.
    started_at: Optional[str] = None
    # The stretches between this run's invocations in which another run of the same source was
    # writing. Carried so "first seen after this run started" does not mean "this run wrote
    # it"; see ``written_by_this_run``. The resume writes a new stretch into the cursor before
    # handing the run back, and the CPD collector's checkpoints carry it through, so there it
    # is always what the stored cursor holds. The crimes collector builds each checkpoint
    # afresh and drops it again; nothing there reads it.
    dormant_gaps: List[List[str]] = field(default_factory=list)
    # This run's last sign of life, when it is not the one writing now: the open end of the
    # stretch it is dormant in at this moment. A recorded gap always has an end, because a
    # resume is what closes it; a run that has not resumed yet is dormant in a stretch with
    # no end, and nothing it did not already write can be its own. Left None for the run a
    # collector is itself advancing, whose rows are being written right now.
    dormant_since: Optional[str] = None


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

# Where an operator reset of a source is recorded: the highest import_runs rowid that existed
# when its rows were deleted. Every run at or below it predates the reset. Kept in schema_meta
# rather than on the run rows themselves - status is a CHECK-constrained vocabulary and reason
# is published, and this is private bookkeeping that must become neither. A rowid rather than
# an instant because import_runs timestamps have one-second resolution: a reset and the run it
# supersedes can share a second, and rowids are the order the rest of this module already
# reads runs in.
RESET_KEY_PREFIX = "runs_retired_through:"


def retired_through(conn: sqlite3.Connection, source_id: str) -> Optional[int]:
    """The last run rowid superseded by an operator reset of this source, if there was one.

    Raises ResumeMismatch if the marker is there but unreadable.
    """
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = ?", (RESET_KEY_PREFIX + source_id,)
    ).fetchone()
    if row is None:
        return None
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        # Neither silently resuming a run the reset superseded nor silently restarting every
        # traversal from page 1 is acceptable, so this is said out loud.
        raise ResumeMismatch(
            "this source's reset marker cannot be read, so no run can be shown to postdate "
            "the reset; rerun with --refresh to start a new run"
        )


# A targeted recheck (ingestion/recheck.py) re-reads single tow dates of the blank ascending
# listing, so its query signature is the blank ascending one and would otherwise be read as
# that traversal's own - which would hand a multi-day crawl's cursor to a tool that never
# resumes, and publish a recheck run as the source's coverage. The signature carries this mode
# instead, and it scopes to a name no record type can spell: ``cpd.safe_record_type``
# uppercases, so a lowercase scope can never equal a record type, nor the blank scope.
RECHECK_MODE = "recheck"
RECHECK_SCOPE = "recheck"

# The incremental head refresh (ingestion/cpd_incremental.py) reads the source's default-ordered
# listing from page 1 and stops at overlap with what the database already held. It is neither the
# blank traversal nor a recheck, so it takes a reserved scope of its own: nothing historical
# resumes it, and it never resumes or hides a historical run. Lowercase for the same reason as
# RECHECK_SCOPE: no record type can spell it.
INCREMENTAL_MODE = "incremental"
INCREMENTAL_SCOPE = "incremental"


def signature_scope(signature: Dict[str, Any]) -> str:
    """The record-type scope a run covers.

    A run that filters on one record type ("TOW") and a broad run that filters on none ("")
    traverse different result sets, so they are different scopes and each keeps its own
    resumable cursor. Signatures without the key at all - the crime imports - are broad.

    A recheck run is none of those. It reads whole date groups rather than a page range, and
    resuming one would mean resuming a half-read group, so it takes a reserved scope of its
    own: nothing resumes it, and nothing hunting for a traversal finds it.
    """
    if signature.get("mode") == RECHECK_MODE:
        return RECHECK_SCOPE
    if signature.get("mode") == INCREMENTAL_MODE:
        return INCREMENTAL_SCOPE
    value = signature.get("record_type")
    return str(value) if value else ""


def stored_signature(row: sqlite3.Row) -> Dict[str, Any]:
    """The run's stored query signature, or ResumeMismatch.

    A signature that cannot be read is not treated as "some other scope" and skipped: nothing
    can then be said about what that run covered, and continuing past it silently would risk
    resuming the wrong traversal. It fails visibly instead.
    """
    try:
        parsed = json.loads(row["query_signature"])
    except (TypeError, ValueError):
        parsed = None
    if not isinstance(parsed, dict):
        raise ResumeMismatch(
            "a stored run for this source has an unreadable query signature; "
            "rerun with --refresh to start a new run"
        )
    return parsed


def latest_run(
    conn: sqlite3.Connection, source_id: str, scope: Optional[str] = None
) -> Optional[sqlite3.Row]:
    """The source's latest run, or its latest run of one record-type scope.

    ``scope`` None means the latest run of any scope, which is what a reporting caller wants.
    With a scope, runs are walked newest first and the first one of that scope is returned, so
    a finished TOW-only pass never hides the unfinished broad traversal behind it.
    """
    if scope is None:
        return conn.execute(
            "SELECT rowid AS run_rowid, * FROM import_runs WHERE source_id = ? "
            "ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (source_id,),
        ).fetchone()
    for row in conn.execute(
        "SELECT rowid AS run_rowid, * FROM import_runs WHERE source_id = ? "
        "ORDER BY started_at DESC, rowid DESC",
        (source_id,),
    ).fetchall():
        if signature_scope(stored_signature(row)) == scope:
            return row
    return None


def find_resumable_run(
    conn: sqlite3.Connection, source_id: str, scope: Optional[str] = None
) -> Optional[sqlite3.Row]:
    """The latest run for this source and scope, if it is still resumable.

    Only the latest run *of that scope* is ever considered. Scanning further back within the
    scope would let an old partial run resurface behind a newer completed refresh and reopen
    coverage that has since been superseded. A run recorded under a different schema version is
    not resumed either: its cursor was written by code this collector cannot vouch for, so a
    fresh run starts instead.

    Nor is a run that predates an operator reset of this source. Resume is by scope, so a
    reset in one scope no longer ends every other scope's run by becoming the source's latest
    run; without this check a blank traversal would carry on from page 3,472 of a table whose
    first 3,471 pages had just been deleted, and nothing would ever report the hole.
    """
    row = latest_run(conn, source_id, scope)
    if row is None:
        return None
    if row["status"] not in RESUMABLE_STATUSES:
        return None
    if (row["schema_version"] or "") != SCHEMA_VERSION:
        return None
    retired = retired_through(conn, source_id)
    if retired is not None and int(row["run_rowid"]) <= retired:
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
    now = utcnow()
    run = Run(
        id=str(uuid.uuid4()),
        source_id=source_id,
        query_signature=query_signature,
        started_at=now,
    )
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


# Each interleaved pass of another scope adds at most one gap, so this is generous. Beyond it
# the two oldest gaps are merged into the stretch that spans them: that marks a little more
# time as "not this run's", which mistakes a re-served row for one already held - the harmless
# direction - and never the reverse.
MAX_DORMANT_GAPS = 64


def parse_dormant_gaps(value: Any) -> List[List[str]]:
    """The gap list from a stored cursor, ignoring anything not shaped like one.

    A malformed private counter is not worth halting a multi-day traversal for: the run keeps
    collecting and only loses precision in its own re-serve statistics.
    """
    gaps: List[List[str]] = []
    if not isinstance(value, list):
        return gaps
    for item in value:
        if (
            isinstance(item, (list, tuple))
            and len(item) == 2
            and all(isinstance(edge, str) for edge in item)
            and item[0] <= item[1]
        ):
            gaps.append([item[0], item[1]])
    return gaps


def record_dormant_gap(
    conn: sqlite3.Connection,
    source_id: str,
    run_id: str,
    gaps: Sequence[Sequence[str]],
    since: Optional[str],
    until: Optional[str],
) -> List[List[str]]:
    """Adds the stretch this run has just spent dormant, if anything else could have written.

    ``since`` is the run's heartbeat as it stood before this resume - its last sign of life -
    and ``until`` is the moment it is being resumed. One collector holds a source's lock at a
    time, so every row written in between was written by some other run. The gap is only
    recorded when another run of this source actually overlaps it, which keeps the cursor of
    an uninterrupted traversal exactly as small as it was.

    Returns the list to store; the caller writes it, and ``resume_or_start_run`` does so in
    the statement that overwrites the heartbeat this gap was measured from.
    """
    kept = [[start, end] for start, end in gaps]
    if not since or not until or since >= until:
        return kept
    overlapping = conn.execute(
        "SELECT 1 FROM import_runs WHERE source_id = ? AND id <> ? AND started_at <= ? "
        "AND COALESCE(finished_at, heartbeat_at) >= ? LIMIT 1",
        (source_id, run_id, until, since),
    ).fetchone()
    if overlapping is None:
        return kept
    kept.append([since, until])
    while len(kept) > MAX_DORMANT_GAPS:
        kept = [[kept[0][0], kept[1][1]]] + kept[2:]
    return kept


def written_by_this_run(run: Run, first_seen_at: Optional[str]) -> bool:
    """Whether this run is what first wrote a row, judged from timestamps alone.

    "First seen after this run started" is not enough. Resume is by scope, so a TOW-only pass
    can run between two chunks of the blank traversal and write rows the blank traversal has
    not reached yet; counted as re-serves, tens of thousands of them would swamp the ~2% skid
    the counter exists to measure. Those rows were all written while this run was dormant
    between invocations, and the dormant gaps recorded on resume are exactly where they sit.
    Each one is written into the run's cursor by the resume that measured it, so a chunk that
    ends before committing a page still leaves the stretch it was dormant on the record.

    A run read from the table while it is stopped is dormant in one more stretch, the one it
    is in now, which no resume has closed and so no cursor holds: ``dormant_since`` is its
    open start. Without it a reader of a paused or failed traversal counts every row another
    pass has written since as the traversal's own.

    Both boundaries are exclusive, so a row written in the same second as this run's last
    heartbeat or its resume counts as this run's own. That second is where its own last and
    first pages of a chunk land, twenty rows at a time; another run landing in it is a race
    the source lock makes rare.
    """
    if not first_seen_at or not run.started_at or first_seen_at < run.started_at:
        return False
    if run.dormant_since and first_seen_at > run.dormant_since:
        return False
    return not any(start < first_seen_at < end for start, end in run.dormant_gaps)


def resume_or_start_run(
    conn: sqlite3.Connection,
    source_id: str,
    query_signature: Dict[str, Any],
    requested_from: Optional[str] = None,
    requested_to: Optional[str] = None,
    page_budget: Optional[int] = None,
    refresh: bool = False,
    resume_row: Optional[sqlite3.Row] = None,
) -> Run:
    """Resumes the latest compatible unfinished run of this scope, or starts a new one.

    A deliberate ``refresh`` always starts a new run from the beginning. Resuming with
    different query settings *within the same scope* - another sort direction, another page
    size, another date range - is rejected rather than silently mixing two traversals, so it
    stays an explicit operator decision.

    Runs of a different record-type scope are neither resumed nor disturbed. A TOW-only pass
    can therefore run to completion beside an unfinished broad traversal, and the broad
    traversal afterwards continues from its own cursor rather than starting over.

    A caller that has already chosen the run to continue, by rules of its own, passes it as
    ``resume_row``: exactly that run is resumed and the scope search, which reads every stored
    signature (retired runs included), is not repeated. Left out, nothing changes.
    """
    if not refresh:
        existing = (
            resume_row
            if resume_row is not None
            else find_resumable_run(conn, source_id, signature_scope(query_signature))
        )
        if existing is not None:
            stored = stored_signature(existing)
            if stored != query_signature:
                raise ResumeMismatch(
                    "an unfinished run for this source and record type used different "
                    "settings; rerun with --refresh to start a new run"
                )
            cursor = json.loads(existing["cursor"]) if existing["cursor"] else {}
            resumed_at = utcnow()
            # Recorded before the heartbeat is overwritten: afterwards there is no trace of
            # how long this run was dormant, or of who wrote while it was.
            held = parse_dormant_gaps(cursor.get("dormant_gaps"))
            gaps = record_dormant_gap(
                conn,
                source_id,
                existing["id"],
                held,
                existing["heartbeat_at"],
                resumed_at,
            )
            if gaps == held:
                # Nothing new to keep, so the stored cursor is left byte for byte as it was:
                # an uninterrupted traversal's checkpoint stays exactly as small as it was.
                conn.execute(
                    "UPDATE import_runs SET status = 'running', heartbeat_at = ?, "
                    "finished_at = NULL, reason = NULL, page_budget = ? WHERE id = ?",
                    (resumed_at, page_budget, existing["id"]),
                )
            else:
                # A new gap is stored by the same statement that overwrites the heartbeat it
                # was measured from, because that heartbeat is the only record of where the
                # stretch began. Waiting for the next page checkpoint to carry it loses the
                # gap outright whenever the chunk ends before its first commit - the replay
                # of the last committed page met the source's "No Results Found" page and the
                # run failed source_fault (live, 2026-09-25), and equally an interrupt, a
                # parse failure or an access refusal there. The next resume would then
                # measure only from this resume, and the rows another pass wrote in the lost
                # stretch would count as this run's own re-serves.
                cursor = dict(cursor, dormant_gaps=gaps)
                conn.execute(
                    "UPDATE import_runs SET status = 'running', heartbeat_at = ?, "
                    "finished_at = NULL, reason = NULL, page_budget = ?, cursor = ? "
                    "WHERE id = ?",
                    (
                        resumed_at,
                        page_budget,
                        json.dumps(cursor, sort_keys=True),
                        existing["id"],
                    ),
                )
            return Run(
                id=existing["id"],
                source_id=source_id,
                query_signature=stored,
                cursor=cursor,
                pages_committed=int(existing["pages_committed"]),
                rows_seen=int(existing["rows_seen"]),
                rows_written=int(existing["rows_written"]),
                started_at=existing["started_at"],
                dormant_gaps=gaps,
            )
    return start_run(conn, source_id, query_signature, requested_from, requested_to, page_budget)


@dataclass
class PageCensus:
    """What a page's rows already were, read before the page is upserted over them.

    ``repeats`` are rows this same run has already committed once: the source served them
    again at a later offset, which is the skid offset pagination produces over a live table
    and the only local evidence of it. ``already_held`` were written by somebody else - an
    earlier sample, or another record type's run, whether that run went before this one or
    between two of its chunks - and say nothing about pagination.
    """

    repeats: int = 0
    already_held: int = 0


def census_page(
    conn: sqlite3.Connection, records: Sequence[EventRecord], run: Run
) -> PageCensus:
    """Counts how many of these rows the table already holds, and who first wrote them.

    Callers run this inside the page transaction, before the upsert: afterwards every row
    exists and the question can no longer be asked. ``first_seen_at`` is written once by
    ``upsert_event`` and never updated on replay, so it keeps the original arrival.

    Both it and the run's own instants are written by ``utcnow()`` as fixed-width ISO
    'YYYY-MM-DDTHH:MM:SSZ', so the lexicographic comparisons in ``written_by_this_run`` are
    the chronological ones. Never compare these against SQLite's ``datetime()``, which
    renders 'YYYY-MM-DD HH:MM:SS': 'T' sorts above ' ' and such a comparison matches
    everything bearing today's date.
    """
    census = PageCensus()
    if not run.started_at:
        # Without the run's start instant the two cases cannot be told apart, so neither is
        # claimed. Only a run row written before this field existed can land here.
        return census
    for record in records:
        row = conn.execute(
            "SELECT first_seen_at FROM events WHERE source_id = ? AND source_row_key = ?",
            (record.source_id, record.source_row_key),
        ).fetchone()
        if row is None:
            continue
        if written_by_this_run(run, row["first_seen_at"]):
            census.repeats += 1
        else:
            census.already_held += 1
    return census


def commit_page(
    conn: sqlite3.Connection,
    run: Run,
    records: Sequence[EventRecord],
    salt: str,
    authoritative_location: bool,
    cursor: Union[Dict[str, Any], Callable[[PageCensus], Dict[str, Any]]],
    public_id_fn,
) -> int:
    """Writes one page and its checkpoint in a single transaction.

    Either the whole page and the advanced cursor are durable, or neither is: a crash mid-page
    leaves the previous checkpoint intact, and replaying that page upserts the same rows.

    ``cursor`` is the checkpoint to store with the page. A callable is passed a
    ``PageCensus`` of what the page's rows were before the upsert and returns the checkpoint,
    which is how a caller records re-served rows without a second transaction that could
    disagree with the one that wrote them.
    """
    now = utcnow()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if callable(cursor):
            cursor = cursor(census_page(conn, records, run))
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
    """Used only by an explicit operator reset (correction re-import), never by a partial run.

    Every run that exists when the rows go is retired in the same transaction, so none of them
    is ever resumed over the emptied table: a cursor pointing into pages that no longer exist
    would otherwise carry on from where it was and leave those rows uncollected for good, with
    the site still reporting the coverage they represented. Every scope starts again from its
    first page instead.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.execute("DELETE FROM events WHERE source_id = ?", (source_id,))
        highest = conn.execute("SELECT MAX(rowid) AS top FROM import_runs").fetchone()["top"]
        conn.execute(
            "INSERT INTO schema_meta (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (RESET_KEY_PREFIX + source_id, str(int(highest or 0))),
        )
        conn.execute("COMMIT")
        return cursor.rowcount or 0
    except Exception:
        conn.execute("ROLLBACK")
        raise
