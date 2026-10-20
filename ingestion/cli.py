"""Command line entry point for Chicago Vehicle Atlas ingestion.

    python3 -m ingestion.cli --help

Every collection subcommand is bounded by default. Large crawls require an explicit operator
opt-in (--all-pages), and interruption records a partial run rather than a fake success.

One collector at a time per source and database: each run takes an advisory lock beside the
database file. Run `geocode` once after the imports you want have finished, not concurrently.

`source-audit` is the exception: it is read-only, opens no database, takes no lock and writes
nothing, so it can run at any time. It reports the same exit codes without recording a run.

`traverse` supervises a multi-day historical collection: it runs `cpd` in bounded chunks as
subprocesses, so the lock, the checkpoint and these exit codes stay with the collector itself.

`recheck` re-reads whole Find My Car tow dates the traversal read across one of the source's
30-minute rebuilds, which is where offset pagination over a date-only sort loses rows. It runs
only while no collector runs - stop the traverse driver first - and its `--dry-run` opens the
database read-only, takes no lock and makes no request at all. `recheck --recent` reads, the
same way, the dates past the traversal's frontier, which its pause at the dated boundary leaves
to no other command.

Exit codes: 0 ok, 1 a recheck that did not come back complete - either it was stopped
(partial / interrupted) or it read every date and could not verify all of them (partial /
dates_unverified), 2 resume/schema problem or no usable coverage run, 3 parse failure, 4
access denied, 5 request failure, 6 another collector holds the lock, 130 interrupted.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import sys
from typing import Any, Dict, List, Optional

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID
from . import audit as source_audit
from . import compare as source_compare
from . import cpd_incremental
from . import quality as local_quality
from . import recheck as cpd_recheck
from . import refresh as data_refresh
from .budget import (
    MAX_COMBINED_ATTEMPTS,
    MAX_COMBINED_SECONDS,
    MIN_DELAY as BUDGET_MIN_DELAY,
)
from .cpd import DEFAULT_MAX_PAGES as CPD_DEFAULT_MAX_PAGES
from .cpd import (
    DEFAULT_SORTDIR,
    SORT_DIRECTIONS,
    TransientSourceFault,
    import_cpd,
    repair_future_dates,
)
from .crimes import (
    DEFAULT_PAGE_SIZE,
    MAX_YEAR,
    MIN_YEAR,
    chicago_today,
    default_since,
    default_until,
    import_crimes,
)
from .db import DEFAULT_DB_PATH, ResumeMismatch, SchemaMismatch, connect, delete_source_rows, recover_abandoned_runs
from .geocode import geocode
from .http_client import DEFAULT_DELAY, DEFAULT_TIMEOUT, AccessDenied, HttpClient, RequestFailed
from .locks import LockUnavailable, source_lock, workflow_lock
from .normalize import ParseError, valid_date
from .traverse import MAX_CONSECUTIVE_FAILURES, Options as TraverseOptions
from .traverse import DEFAULT_RETRIES as TRAVERSE_RETRIES
from .traverse import DEFAULT_TIMEOUT as TRAVERSE_TIMEOUT
from .traverse import env_chunk_pages, env_delay, env_max_chunks, traverse

# Upper bounds exist so a typo cannot turn into an unbounded or absurd request.
MAX_PAGE_SIZE = 50000
MAX_PAGE_BUDGET = 1000000
MAX_DELAY = 3600.0
MIN_TIMEOUT = 0.1
MAX_TIMEOUT = 600.0
MAX_RETRIES = 10
# A recheck re-reads one date group per attempt, and a group that will not verify in a few
# tries is not going to: something other than a rebuild is moving its rows.
MAX_RECHECK_ATTEMPTS = 5
MAX_RECHECK_DATES = 100000
# A refresh past the frontier re-reads every date of its lookback each time, so a typo cannot
# turn into months of whole-date reads.
MAX_RECENT_LOOKBACK_DAYS = 60

_stop_requested = False

STOP_MESSAGE = "\n[ingest] stop requested: finishing the current page, then recording a partial run"
# The audit records nothing, so it must not claim a partial run was written.
AUDIT_STOP_MESSAGE = (
    "\n[audit] stop requested: finishing the current request, then reporting an incomplete audit"
)
QUALITY_STOP_MESSAGE = (
    "\n[quality] stop requested: finishing the current check, then reporting an incomplete quality check"
)
# The driver owns no page and writes no run: the chunk it launched is a separate collector
# process with its own checkpoint, which a terminal interrupt reaches on its own.
TRAVERSE_STOP_MESSAGE = (
    "\n[traverse] stop requested: no further chunk will start once the one now running returns"
)


def _install_signal_handler(message: str = STOP_MESSAGE) -> None:
    def handler(signum, frame):  # noqa: ANN001 - signal handler signature
        global _stop_requested
        if _stop_requested:
            print("\n[ingest] second signal: exiting immediately", file=sys.stderr)
            raise KeyboardInterrupt
        _stop_requested = True
        print(message, file=sys.stderr)

    signal.signal(signal.SIGINT, handler)
    # SIGTERM gets the same graceful treatment, so a supervisor stopping the job still leaves
    # a committed page and an honest partial run rather than a torn checkpoint.
    signal.signal(signal.SIGTERM, handler)


def _should_stop() -> bool:
    return _stop_requested


def _parse_date_arg(value: str, name: str) -> str:
    parts = value.split("-")
    if len(parts) != 3 or len(value) != 10 or not all(part.isdigit() for part in parts):
        raise SystemExit("--{} must be a date in YYYY-MM-DD form".format(name))
    year, month, day = (int(part) for part in parts)
    if not valid_date(year, month, day):
        raise SystemExit("--{} is not a real calendar date".format(name))
    # Rejects 0000-01-01 and other overflow years that a date filter would accept but no
    # source could ever return.
    if year < MIN_YEAR or year > MAX_YEAR:
        raise SystemExit(
            "--{} must fall between {} and {}".format(name, MIN_YEAR, MAX_YEAR)
        )
    return value


def _parse_as_of_arg(value: str) -> str:
    try:
        canonical, _, _ = local_quality.parse_as_of(value)
        return canonical
    except ValueError as error:
        raise SystemExit("--{}".format(error))


def _bounded_int(value: int, name: str, minimum: int, maximum: int) -> int:
    if value < minimum or value > maximum:
        raise SystemExit("--{} must be between {} and {}".format(name, minimum, maximum))
    return value


def _bounded_float(value: float, name: str, minimum: float, maximum: float) -> float:
    # argparse already rejects non-numeric text, but 'inf' and 'nan' parse as floats.
    if value != value or value in (float("inf"), float("-inf")):
        raise SystemExit("--{} must be a finite number".format(name))
    if value < minimum or value > maximum:
        raise SystemExit("--{} must be between {} and {}".format(name, minimum, maximum))
    return value


def _validate_http(args: argparse.Namespace) -> None:
    _bounded_float(args.delay, "delay", 0.0, MAX_DELAY)
    _bounded_float(args.timeout, "timeout", MIN_TIMEOUT, MAX_TIMEOUT)
    _bounded_int(args.retries, "retries", 1, MAX_RETRIES)


def _page_budget(args: argparse.Namespace) -> Optional[int]:
    if args.all_pages:
        return None
    return _bounded_int(args.max_pages, "max-pages", 1, MAX_PAGE_BUDGET)


def _client(args: argparse.Namespace, extra_headers: Optional[Dict[str, str]] = None) -> HttpClient:
    return HttpClient(delay=args.delay, timeout=args.timeout, max_attempts=args.retries, extra_headers=extra_headers)


def _print_summary(summary: Dict[str, Any]) -> None:
    print(json.dumps(summary, indent=2, sort_keys=True))


def _run_geocode(db_path: str, conn) -> None:
    """Geocoding rewrites derived positions for every source, so it serializes on its own
    lock. Always acquired after a source lock, never before, so the order cannot deadlock."""
    with source_lock(db_path, "geocode"):
        _print_summary(geocode(conn))


def cmd_init_db(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        print("[ingest] schema ready at {}".format(os.path.abspath(args.db)))
        return 0
    finally:
        conn.close()


def cmd_crimes(args: argparse.Namespace) -> int:
    _validate_http(args)
    _bounded_int(args.page_size, "page-size", 1, MAX_PAGE_SIZE)
    max_pages = _page_budget(args)
    since = _parse_date_arg(args.since, "since") if args.since else default_since()
    # Both ends are always bound, so the run has one fixed recorded scope. The default upper
    # bound moves with the Chicago calendar day; a run started under a different bound is not
    # silently reused, it fails as a resume mismatch.
    until = _parse_date_arg(args.until, "until") if args.until else default_until()
    if until < since:
        raise SystemExit("--until must not be earlier than --since")

    # The lock is taken before recovery so a running collector cannot be relabelled crashed.
    with workflow_lock(args.db):
        with source_lock(args.db, CRIME_SOURCE_ID):
            conn = connect(args.db)
            try:
                recover_abandoned_runs(conn, CRIME_SOURCE_ID)
                if args.reset:
                    removed = delete_source_rows(conn, CRIME_SOURCE_ID)
                    print(
                        "[crimes] reset removed {} previously imported rows; every unfinished "
                        "run of this source starts again from the beginning".format(removed)
                    )
                headers = {}
                token = os.environ.get("SOCRATA_APP_TOKEN", "").strip()
                if token:
                    headers["X-App-Token"] = token
                summary = import_crimes(
                    conn,
                    _client(args, headers),
                    since=since,
                    until=until,
                    page_size=args.page_size,
                    max_pages=max_pages,
                    refresh=args.refresh or args.reset,
                    should_stop=_should_stop,
                )
                _print_summary(summary)
                if args.geocode:
                    _run_geocode(args.db, conn)
                return 0 if summary["status"] in ("complete", "partial") else 1
            finally:
                conn.close()


def cmd_cpd(args: argparse.Namespace) -> int:
    _validate_http(args)
    max_pages = _page_budget(args)
    with workflow_lock(args.db):
        with source_lock(args.db, CPD_SOURCE_ID):
            conn = connect(args.db)
            try:
                recover_abandoned_runs(conn, CPD_SOURCE_ID)
                if args.reset:
                    removed = delete_source_rows(conn, CPD_SOURCE_ID)
                    print(
                        "[cpd] reset removed {} previously imported rows; every unfinished run "
                        "of this source, in any record-type scope, starts again from page "
                        "1".format(removed)
                    )
                if args.all_pages:
                    print(
                        "[cpd] --all-pages: traversing every offset page sequentially. This source has "
                        "hundreds of thousands of rows at 20 rows per page; expect many hours."
                    )
                summary = import_cpd(
                    conn,
                    _client(args),
                    max_pages=max_pages,
                    record_type=args.type,
                    refresh=args.refresh or args.reset,
                    should_stop=_should_stop,
                    sortdir=args.sortdir,
                )
                _print_summary(summary)
                if args.geocode:
                    _run_geocode(args.db, conn)
                return 0 if summary["status"] in ("complete", "partial") else 1
            finally:
                conn.close()



def cmd_traverse(args: argparse.Namespace) -> int:
    """Supervises a full traversal as a sequence of bounded `cpd` chunks.

    Takes no lock and opens no writable connection of its own: each chunk is a collector
    process that takes the source lock for its own duration, and the driver only ever reads
    the database back read-only to see how far that chunk got. Its exit code is the chunk's.
    """
    _validate_http(args)
    _bounded_int(args.chunk_pages, "chunk-pages", 1, MAX_PAGE_BUDGET)
    _bounded_int(args.max_chunks, "max-chunks", 0, MAX_PAGE_BUDGET)
    options = TraverseOptions(
        # Resolved once here, so every chunk opens the same file this driver reads whatever
        # directory it is started from.
        db=os.path.abspath(args.db),
        record_type=args.type or "",
        sortdir=args.sortdir,
        chunk_pages=args.chunk_pages,
        delay=args.delay,
        timeout=args.timeout,
        retries=args.retries,
        max_chunks=args.max_chunks or None,
        continue_undated=args.continue_undated,
        refresh=args.refresh,
    )
    return traverse(options, should_stop=_should_stop)


def _read_only_connection(path: str):
    """The database as a reader: it is never created, never upgraded and takes no collector/source lock.

    `--dry-run` answers from what is already stored, and the live traversal owns every write
    to this file, so opening it any other way would risk touching a running collector's
    checkpoint to print an estimate.
    """
    absolute = os.path.abspath(path)
    try:
        conn, _ = local_quality._open_snapshot(
            absolute,
            local_quality.DEFAULT_BUSY_TIMEOUT_MS,
            lambda: 0,
        )
    except local_quality._QualityAbort as abort:
        if abort.reason == local_quality.REASON_DATABASE_MISSING:
            raise SystemExit("no database at {}; there is nothing to recheck".format(absolute))
        if abort.reason == local_quality.REASON_WAL_SIDECAR_MISSING:
            # A WAL-format database needs both regular readable -wal and -shm companion files
            # before a read-only --dry-run open, so preflight refuses before calling SQLite
            # rather than letting a connect() create sidecars on disk. For offline analysis,
            # prepare a rollback-format copy; on the live writable database, an explicitly
            # writable command such as `ingestion status` opens it read-write (though a clean
            # close may still remove WAL sidecars on platforms that do not persist them).
            raise SystemExit(
                "cannot open {} read-only: WAL database is missing a regular readable -wal or "
                "-shm sidecar, and --dry-run refuses before connecting so it never creates "
                "companion files. Prepare an offline copy in rollback journal mode "
                "(PRAGMA journal_mode=DELETE), or on the writable database run an explicitly "
                "writable command such as `python3 -B -s -m ingestion status --db {}` "
                "(note that closing the last connection may remove WAL sidecars on some "
                "platforms).".format(absolute, absolute)
            )
        raise SystemExit(
            "cannot open {} read-only: unreadable, truncated, or inconsistent SQLite database "
            "header or companion layout ({})".format(absolute, abort.reason)
        )
    except sqlite3.Error:
        raise SystemExit(
            "cannot open {} read-only: SQLite error while establishing read snapshot".format(
                absolute
            )
        )
    conn.row_factory = sqlite3.Row
    return conn


def _recheck_dates(args: argparse.Namespace) -> Optional[List[str]]:
    """The explicit date list, or None for --auto and --recent. Exactly one of the three is required."""
    if sum(1 for mode in (args.dates, args.auto, args.recent) if mode) != 1:
        raise SystemExit("recheck needs exactly one of --dates, --auto and --recent")
    if not args.dates:
        return None
    # Same validation every other date argument gets, and duplicates collapse so a repeated
    # date is not read twice.
    seen: List[str] = []
    for value in args.dates:
        date = _parse_date_arg(value, "dates")
        if date not in seen:
            seen.append(date)
    return sorted(seen)


def _recent_lookback(args: argparse.Namespace) -> int:
    """--recent's lookback in days. Given with another mode it is a mistake, not a no-op."""
    if args.lookback is None:
        return cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS
    if not args.recent:
        raise SystemExit("--lookback applies only to --recent")
    return _bounded_int(args.lookback, "lookback", 0, MAX_RECENT_LOOKBACK_DAYS)


def cmd_recheck(args: argparse.Namespace) -> int:
    """Re-reads whole Find My Car tow dates that a source rebuild tore in half.

    Takes the same source lock as a collection run, so it can never overlap one; the traverse
    driver and its collector have to be stopped first. `--dry-run` takes no lock, opens the
    database read-only, builds no HTTP client and writes nothing at all.
    """
    _validate_http(args)
    _bounded_int(args.max_attempts, "max-attempts", 1, MAX_RECHECK_ATTEMPTS)
    # `is not None`, so --limit 0 is refused rather than read as "no limit at all".
    limit = None
    if args.limit is not None:
        limit = _bounded_int(args.limit, "limit", 1, MAX_RECHECK_DATES)
    dates = _recheck_dates(args)
    lookback = _recent_lookback(args)
    if args.geocode and args.dry_run:
        raise SystemExit("--geocode writes the database and --dry-run writes nothing; pass one of them")

    if args.dry_run:
        conn = _read_only_connection(args.db)
        try:
            if args.recent:
                planned, retired, coverage = cpd_recheck.resolve_recent(
                    conn, args.run, limit, lookback
                )
                floor = cpd_recheck.day_rows_ceiling(conn, planned[0]) if planned else 0
                report = cpd_recheck.plan(conn, planned, floor, len(retired))
                report["retired_dates"] = retired
                report["note"] = (
                    "rows read this way carry no map position until a geocode pass: add "
                    "--geocode to the real run, or run geocode after it"
                )
            else:
                planned, coverage = cpd_recheck.resolve_dates(conn, dates, args.run, limit)
                report = cpd_recheck.plan(conn, planned)
            report["coverage_run"] = coverage
            _print_summary(report)
            return 0
        finally:
            conn.close()

    try:
        w_lock = workflow_lock(args.db).acquire()
    except LockUnavailable:
        print(
            "[recheck] another collector or refresh workflow is running on this database.",
            file=sys.stderr,
        )
        return 6
    try:
        try:
            lock = source_lock(args.db, CPD_SOURCE_ID).acquire()
        except LockUnavailable:
            print(
                "[recheck] another Find My Car collector is running on this database. A recheck "
                "re-reads dates the traversal has already passed, so it must not run beside it: "
                "stop the traverse driver and then its collector, and run this again.",
                file=sys.stderr,
            )
            return 6
        try:
            conn = connect(args.db)
            try:
                recover_abandoned_runs(conn, CPD_SOURCE_ID)
                summary = cpd_recheck.recheck(
                    conn,
                    lambda: _client(args),
                    dates=dates,
                    run_id=args.run,
                    limit=limit,
                    max_attempts=args.max_attempts,
                    should_stop=_should_stop,
                    recent=args.recent,
                    lookback=lookback,
                )
                _print_summary(summary)
                if args.geocode:
                    # A recheck's rows carry no position until block centroids are assigned, and
                    # only the traverse driver assigns them on its own.
                    _run_geocode(args.db, conn)
                # Exit 1 is "not every requested date was shown to be complete", whether the run
                # was stopped part way (interrupted) or read them all and could not verify some
                # (dates_unverified). The rows are stored either way, and a supervisor must not
                # read a partial verification as a clean pass; the summary says which it was.
                return 0 if summary["status"] == "complete" else 1
            finally:
                conn.close()
        finally:
            lock.release()
    finally:
        w_lock.release()


def cmd_repair_future_dates(args: argparse.Namespace) -> int:
    """Corrects already-imported Find My Car rows whose reported tow date is in the future.

    Takes the same source lock as a collection run, so it cannot overlap one. Only a count is
    printed: the affected rows are never identified.
    """
    as_of = chicago_today()
    with workflow_lock(args.db):
        with source_lock(args.db, CPD_SOURCE_ID):
            conn = connect(args.db)
            try:
                repaired = repair_future_dates(conn, as_of)
                _print_summary(
                    {
                        "source": CPD_SOURCE_ID,
                        "as_of": as_of.isoformat(),
                        "records_repaired": repaired,
                    }
                )
                return 0
            finally:
                conn.close()


def cmd_geocode(args: argparse.Namespace) -> int:
    # Run this once after the imports you want have finished.
    with workflow_lock(args.db):
        conn = connect(args.db)
        try:
            _run_geocode(args.db, conn)
            return 0
        finally:
            conn.close()


def cmd_source_audit(args: argparse.Namespace) -> int:
    """Read-only source check: one JSON report on stdout, no database, no writes.

    Deliberately does not connect, lock, recover runs or read stored counts - not even to
    print them - so it can never create a database or move a checkpoint. The report is
    printed whether the audit finished or stopped early; the exit code carries the outcome.
    """
    _validate_http(args)
    since = _parse_date_arg(args.since, "since") if args.since else source_audit.DEFAULT_SINCE
    # Date bounds scope the crime aggregate only; the Find My Car search has no event-date
    # filter at all. The upper bound is an inclusive Chicago calendar day, as in `crimes`.
    until = _parse_date_arg(args.until, "until") if args.until else default_until()
    if until < since:
        raise SystemExit("--until must not be earlier than --since")

    report = source_audit.run_audit(
        _client(args),
        since=since,
        until=until,
        max_attempts=args.retries,
        should_stop=_should_stop,
    )
    _print_summary(report)
    return source_audit.exit_code(report)


def cmd_quality(args: argparse.Namespace) -> int:
    """Read-only local database quality check: one aggregate JSON report on stdout, no writes."""
    max_seconds = _bounded_float(
        args.max_seconds,
        "max-seconds",
        local_quality.MIN_MAX_SECONDS,
        local_quality.MAX_MAX_SECONDS,
    )
    as_of = _parse_as_of_arg(args.as_of) if args.as_of is not None else None
    report = local_quality.run_quality(
        db_path=args.db,
        as_of=as_of,
        max_seconds=max_seconds,
        should_stop=_should_stop,
    )
    _print_summary(report)
    return local_quality.exit_code(report)


def cmd_refresh(args: argparse.Namespace) -> int:
    """Bounded daily or 72-hour refresh with private state, fair CPD queue, backup, and quality."""
    if args.interval_days not in data_refresh.VALID_INTERVAL_DAYS:
        raise SystemExit("--interval-days must be 1 or 3")
    if args.sources not in data_refresh.VALID_SOURCES:
        raise SystemExit("--sources must be crimes, cpd, or both")
    if args.cpd_mode not in data_refresh.VALID_CPD_MODES:
        raise SystemExit("--cpd-mode must be recheck or incremental")
    max_dates = _bounded_int(
        args.max_dates,
        "max-dates",
        1,
        data_refresh.MAX_MAX_DATES,
    )
    max_requests = None
    if args.max_requests is not None:
        max_requests = _bounded_int(
            args.max_requests,
            "max-requests",
            1,
            MAX_COMBINED_ATTEMPTS,
        )
    max_seconds = None
    if args.max_seconds is not None:
        max_seconds = _bounded_float(
            args.max_seconds,
            "max-seconds",
            0.1,
            MAX_COMBINED_SECONDS,
        )
    delay = _bounded_float(args.delay, "delay", BUDGET_MIN_DELAY, MAX_DELAY)
    timeout = _bounded_float(args.timeout, "timeout", MIN_TIMEOUT, MAX_TIMEOUT)

    report = data_refresh.run_refresh(
        db_path=args.db,
        interval_days=args.interval_days,
        dry_run=args.dry_run,
        force=args.force,
        sources=args.sources,
        max_dates=max_dates,
        cpd_mode=args.cpd_mode,
        max_requests=max_requests,
        max_seconds=max_seconds,
        delay=delay,
        timeout=timeout,
        should_stop=_should_stop,
    )
    _print_summary(report)
    if args.dry_run or report.get("status") in ("complete", "skipped", "planned"):
        return 0
    if report.get("reason") == "interrupted" or _should_stop():
        return 130
    return 1


def cmd_compare(args: argparse.Namespace) -> int:
    """Economical read-only source comparison against guarded local snapshot."""
    since = _parse_date_arg(args.since, "since") if args.since else source_compare.DEFAULT_SINCE
    until = _parse_date_arg(args.until, "until") if args.until else default_until()
    if until < since:
        raise SystemExit("--until must not be earlier than --since")
    sample_size = _bounded_int(
        args.sample_size,
        "sample-size",
        1,
        source_compare.MAX_SAMPLE_SIZE,
    )
    max_requests = _bounded_int(
        args.max_requests,
        "max-requests",
        1,
        source_compare.MAX_ALLOWED_ATTEMPTS,
    )
    max_seconds = _bounded_float(
        args.max_seconds,
        "max-seconds",
        0.1,
        source_compare.MAX_ALLOWED_SECONDS,
    )
    delay = _bounded_float(args.delay, "delay", BUDGET_MIN_DELAY, MAX_DELAY)
    timeout = _bounded_float(args.timeout, "timeout", MIN_TIMEOUT, MAX_TIMEOUT)

    report = source_compare.run_compare(
        db_path=args.db,
        since=since,
        until=until,
        sample_size=sample_size,
        max_requests=max_requests,
        max_seconds=max_seconds,
        delay=delay,
        timeout=timeout,
        dry_run=args.dry_run,
        should_stop=_should_stop,
    )
    _print_summary(report)
    return 0


def _is_incremental_run(row: sqlite3.Row) -> bool:
    """Whether a stored run row is a private incremental head-refresh run.

    As with ``recheck.is_recheck_run``, a signature that cannot be read is not one: it counts
    as the broad scope everywhere else, so reading it as maintenance here would quietly drop a
    real run out of the report.
    """
    try:
        signature = json.loads(row["query_signature"])
    except (TypeError, ValueError):
        return False
    return cpd_incremental.is_incremental_signature(signature)


def cmd_status(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        report: Dict[str, Any] = {"database": os.path.abspath(args.db), "sources": []}
        for source in conn.execute("SELECT id, name FROM sources ORDER BY id").fetchall():
            counts = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN occurred_date IS NULL THEN 1 ELSE 0 END) AS undated, "
                "SUM(CASE WHEN latitude IS NOT NULL THEN 1 ELSE 0 END) AS mapped, "
                "MIN(occurred_date) AS lo, MAX(occurred_date) AS hi "
                "FROM events WHERE source_id = ?",
                (source["id"],),
            ).fetchone()
            # The latest run of any scope, as the API's latestRun means it: a typed pass that
            # finished after the broad traversal is genuinely the latest attempt. A recheck
            # run is not an attempt at coverage at all - it re-reads single dates of a pass
            # that is still running - and neither is an incremental head refresh, which reads
            # only the front of the listing. Both are private maintenance, so both are passed
            # over here exactly as the API passes them over, and this report goes on naming
            # the collection's real latest run.
            run = None
            for row in conn.execute(
                "SELECT id, status, reason, started_at, finished_at, pages_committed, "
                "rows_written, query_signature FROM import_runs WHERE source_id = ? "
                "ORDER BY started_at DESC, rowid DESC",
                (source["id"],),
            ):
                if cpd_recheck.is_recheck_run(row) or _is_incremental_run(row):
                    continue
                # The signature is read to identify the run and then dropped: it is private
                # replay detail, like the cursor, and this report must never print it.
                run = {key: row[key] for key in row.keys() if key != "query_signature"}
                break
            report["sources"].append(
                {
                    "id": source["id"],
                    "records": int(counts["total"] or 0),
                    "undated": int(counts["undated"] or 0),
                    "mapped": int(counts["mapped"] or 0),
                    "loaded_date_range": {"from": counts["lo"], "to": counts["hi"]},
                    "latest_run": run,
                }
            )
        _print_summary(report)
        return 0
    finally:
        conn.close()


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH), help="SQLite path")


def _add_http(
    parser: argparse.ArgumentParser,
    timeout_default: float = DEFAULT_TIMEOUT,
    retries_default: int = 4,
) -> None:
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="seconds between sequential requests, 0-{:.0f} (default {:.1f})".format(MAX_DELAY, DEFAULT_DELAY),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=timeout_default,
        help="per-request timeout in seconds, {:.1f}-{:.0f} (default {:.0f})".format(
            MIN_TIMEOUT, MAX_TIMEOUT, timeout_default
        ),
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=retries_default,
        help="bounded attempts per request, 1-{} (default {})".format(MAX_RETRIES, retries_default),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ingestion", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-db", help="create or upgrade the local database schema")
    _add_common(init)
    init.set_defaults(func=cmd_init_db)

    crimes = sub.add_parser("crimes", help="import official motor vehicle theft reports")
    _add_common(crimes)
    _add_http(crimes)
    crimes.add_argument(
        "--since",
        help="inclusive start date YYYY-MM-DD, {}-{} (default: five years ago)".format(MIN_YEAR, MAX_YEAR),
    )
    crimes.add_argument(
        "--until",
        help="inclusive end date YYYY-MM-DD (default: today's Chicago date). Changing either "
        "bound changes the run scope, so an unfinished run with different bounds is refused "
        "rather than resumed; pass --refresh to start a new one.",
    )
    crimes.add_argument(
        "--page-size",
        type=int,
        default=DEFAULT_PAGE_SIZE,
        help="rows per request, 1-{} (default {})".format(MAX_PAGE_SIZE, DEFAULT_PAGE_SIZE),
    )
    crimes.add_argument(
        "--max-pages",
        type=int,
        default=10,
        help="page budget for this run, 1-{} (default 10)".format(MAX_PAGE_BUDGET),
    )
    crimes.add_argument("--all-pages", action="store_true", help="operator opt-in: no page budget")
    crimes.add_argument("--refresh", action="store_true", help="start a new run from the beginning")
    crimes.add_argument("--reset", action="store_true", help="delete this source's rows, then reimport")
    crimes.add_argument("--geocode", action="store_true", help="rebuild block centroids after import")
    crimes.set_defaults(func=cmd_crimes)

    cpd = sub.add_parser("cpd", help="bounded Find My Car collection")
    _add_common(cpd)
    _add_http(cpd)
    cpd.add_argument(
        "--max-pages",
        type=int,
        default=CPD_DEFAULT_MAX_PAGES,
        help="page budget for this run, 1-{} (default {})".format(MAX_PAGE_BUDGET, CPD_DEFAULT_MAX_PAGES),
    )
    cpd.add_argument("--all-pages", action="store_true", help="operator opt-in: no page budget (very long)")
    cpd.add_argument("--type", help="record type filter, e.g. STLVEH, TOW, PVTTOW")
    cpd.add_argument(
        "--sortdir",
        choices=SORT_DIRECTIONS,
        default=DEFAULT_SORTDIR,
        help=(
            "traversal order (default DESC, newest first). Use ASC for a full historical "
            "traversal: new upstream rows then append past the end instead of shifting every "
            "page already collected. The order is part of the run identity, so switching it "
            "needs --refresh."
        ),
    )
    cpd.add_argument("--refresh", action="store_true", help="start a new run from page 1")
    cpd.add_argument("--reset", action="store_true", help="delete this source's rows, then recollect")
    cpd.add_argument("--geocode", action="store_true", help="assign block centroids after import")
    cpd.set_defaults(func=cmd_cpd)

    traverse_parser = sub.add_parser(
        "traverse",
        help="supervise a full historical Find My Car traversal in bounded chunks",
        description="Runs `cpd` in bounded chunks until the run reports traversal_complete, "
        "retrying transient source and network failures with backoff and stopping for good on "
        "a refused resume, an access denial or a held lock. Each chunk is a separate collector "
        "process that checkpoints every page, so an interruption loses at most the page in "
        "flight. An ascending traversal pauses where the source's dated records end, unless "
        "--continue-undated. It gives up only after {} consecutive failures that made no "
        "progress. Only aggregate progress is logged.".format(MAX_CONSECUTIVE_FAILURES),
    )
    _add_common(traverse_parser)
    _add_http(
        traverse_parser, timeout_default=TRAVERSE_TIMEOUT, retries_default=TRAVERSE_RETRIES
    )
    # The polite delay between the collector's own requests, overridable by CRAWL_DELAY as in
    # the standalone driver. Same bounds as every other command's --delay.
    traverse_parser.set_defaults(delay=env_delay())
    traverse_parser.add_argument(
        "--chunk-pages",
        type=int,
        default=env_chunk_pages(),
        help="page budget per chunk, 1-{} (default {}, or CRAWL_CHUNK_PAGES)".format(
            MAX_PAGE_BUDGET, env_chunk_pages()
        ),
    )
    traverse_parser.add_argument(
        "--max-chunks",
        type=int,
        default=env_max_chunks(),
        help="stop after this many chunks; 0 means no limit (default {}, or CRAWL_MAX_CHUNKS)".format(
            env_max_chunks()
        ),
    )
    traverse_parser.add_argument("--type", help="record type filter, e.g. STLVEH, TOW, PVTTOW")
    traverse_parser.add_argument(
        "--sortdir",
        choices=SORT_DIRECTIONS,
        default="ASC",
        help="traversal order (default ASC, oldest first, which is the only coherent order "
        "for a multi-day historical traversal)",
    )
    traverse_parser.add_argument(
        "--continue-undated",
        action="store_true",
        help="do not stop where the source's dated records end; collect the undated tail too",
    )
    traverse_parser.add_argument(
        "--refresh",
        action="store_true",
        help="start a new pass from page 1 instead of continuing this record type and "
        "direction's unfinished run. Applies to the first chunk only. Needed for a targeted "
        "pass that must cover page 1: without it an old one-page sample of the same scope is "
        "resumed at page 2 and the newest rows are never requested. It discards that run's "
        "resumable cursor, so never pass it for the blank historical traversal.",
    )
    traverse_parser.set_defaults(func=cmd_traverse, stop_message=TRAVERSE_STOP_MESSAGE)

    recheck_parser = sub.add_parser(
        "recheck",
        help="re-read Find My Car tow dates the traversal read across a source rebuild",
        description="Re-reads whole tow-date groups of the blank ascending Find My Car "
        "listing, each inside one of the source's stable 30-minute periods, and stores what "
        "the traversal was never served. Offset pagination over a date-only sort loses rows "
        "whenever the source rebuilds its listing mid-date (docs/SOURCES.md, 2026-09-25); "
        "this reads those dates back. It waits out the rebuild bands, then verifies each "
        "group by re-reading its edges and checking that the row order held and that no "
        "rebuild fell inside the read - a date that does not verify keeps its rows and is "
        "reported unverified, never counted as complete. It takes the source lock, so the "
        "traverse driver and its collector must be stopped first, and its runs carry a "
        "reserved scope so the traversal's own cursor and the public coverage report are "
        "left exactly as they were. Only dates, page numbers and counts are printed. With --recent "
        "it reads the dated listing past the coverage run's frontier the same way, a whole date "
        "at a time: the tows dated after the traversal paused at the source's dated boundary, "
        "which resuming it never reads, and rows listed late on dates it read.",
    )
    _add_common(recheck_parser)
    _add_http(
        recheck_parser, timeout_default=TRAVERSE_TIMEOUT, retries_default=TRAVERSE_RETRIES
    )
    recheck_parser.add_argument(
        "--dates",
        nargs="+",
        metavar="YYYY-MM-DD",
        help="tow dates to re-read. Always read, even where an earlier recheck verified them.",
    )
    recheck_parser.add_argument(
        "--auto",
        action="store_true",
        help="derive the dates from the coverage run: every passed date whose pages were read "
        "across a rebuild band, minus those an earlier recheck verified. Exactly one of "
        "--dates, --auto and --recent is required.",
    )
    recheck_parser.add_argument(
        "--recent",
        action="store_true",
        help="read past the coverage run's frontier: every date from it through today's Chicago "
        "date that no recheck has verified at least --lookback days after the date, and every "
        "date of the last --lookback days. A date older than the lookback that {} rechecks have "
        "ended unverified, unlocated, too large or unreadable is retired and left to --dates "
        "(a transient failure does not count). Needs a coverage run paused at the "
        "source's dated boundary. The rows it stores stay unmapped until a geocode pass (use "
        "--geocode). Exactly one of --dates, --auto and --recent is required.".format(
            cpd_recheck.RECENT_RETIRE_AFTER_ATTEMPTS
        ),
    )
    recheck_parser.add_argument(
        "--lookback",
        type=int,
        help="with --recent: days a date is read again for rows the source lists late, 0-{} "
        "(default {})".format(MAX_RECENT_LOOKBACK_DAYS, cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS),
    )
    recheck_parser.add_argument(
        "--run",
        help="the coverage run to derive --auto dates from (default: the latest blank "
        "ascending Find My Car run). A typed pass or an earlier recheck is refused.",
    )
    recheck_parser.add_argument(
        "--limit",
        type=int,
        help="read at most this many dates in this invocation, 1-{}. Re-run to continue: "
        "--auto does not offer a verified date again, nor --recent a settled one.".format(
            MAX_RECHECK_DATES
        ),
    )
    recheck_parser.add_argument(
        "--max-attempts",
        type=int,
        default=cpd_recheck.DEFAULT_MAX_ATTEMPTS,
        help="reads of one date group, the first included, before it is reported "
        "unverified, 1-{} (default {})".format(
            MAX_RECHECK_ATTEMPTS, cpd_recheck.DEFAULT_MAX_ATTEMPTS
        ),
    )
    recheck_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the dates and what reading them would cost, then stop. Opens the database "
        "read-only, takes no lock, makes no request and writes nothing.",
    )
    recheck_parser.add_argument(
        "--geocode",
        action="store_true",
        help="assign block centroids after the recheck, as `cpd --geocode` does (a --recent "
        "refresh's rows are unmapped until then); refused with --dry-run",
    )
    recheck_parser.set_defaults(func=cmd_recheck)

    repair = sub.add_parser(
        "repair-future-dates",
        help="clear event dates on already-imported Find My Car rows whose reported tow date is "
        "later than today's Chicago date, preserving the original date in the description; "
        "records are kept and no date is inferred",
        description="Repairs Find My Car rows already in the database whose reported tow date "
        "is later than the current Chicago date (America/Chicago). Every record is retained: "
        "the future date is cleared from the event date columns and the original ISO source "
        "date is preserved in the public description, marked future-dated and unverified and "
        "excluded from date filters and trends. No date is inferred, no network request is "
        "made, and only the number of repaired records is reported.",
    )
    _add_common(repair)
    repair.set_defaults(func=cmd_repair_future_dates)

    geo = sub.add_parser(
        "geocode",
        help="rebuild block centroids, drop derived positions that lost their support, and "
        "reassign; run once after imports finish",
    )
    _add_common(geo)
    geo.set_defaults(func=cmd_geocode)

    status = sub.add_parser("status", help="print loaded coverage and the latest run per source")
    _add_common(status)
    status.set_defaults(func=cmd_status)

    quality_parser = sub.add_parser(
        "quality",
        help="read-only local database quality check; emits aggregate JSON without modifying data",
        description="Opens an existing SQLite database read-only via an encoded URI (mode=ro, "
        "PRAGMA query_only = ON) inside one explicit read transaction and checks local schema, "
        "coordinate, location-method, centroid-support, date, observation-timestamp, referential "
        "and import-run invariants, plus exclusive unmapped-record reasons. Never creates a "
        "missing database, never writes or recovers runs, and never makes network requests. "
        "Exit codes: 0 passed invariants (coverage/mapping warnings allowed), 1 invariant "
        "failure, 2 incomplete checks (missing/unreadable database, schema mismatch or timeout), "
        "130 interrupted.",
    )
    _add_common(quality_parser)
    quality_parser.add_argument(
        "--as-of",
        help="explicit UTC instant in YYYY-MM-DDTHH:MM:SSZ form for Chicago future-date and "
        "observation-TTL evaluation (default: current UTC instant)",
    )
    quality_parser.add_argument(
        "--max-seconds",
        type=float,
        default=local_quality.DEFAULT_MAX_SECONDS,
        help="bounded progress-handler runtime budget in seconds, {:.1f}-{:.0f} (default {:.0f})".format(
            local_quality.MIN_MAX_SECONDS,
            local_quality.MAX_MAX_SECONDS,
            local_quality.DEFAULT_MAX_SECONDS,
        ),
    )
    quality_parser.set_defaults(func=cmd_quality, stop_message=QUALITY_STOP_MESSAGE)

    audit = sub.add_parser(
        "source-audit",
        help="read-only check of what the sources advertise right now; no database, no import",
        description="Makes exactly {planned} logical requests - one blank Find My Car results "
        "page, one first page for each of the {types} record-type codes observed so far, and "
        "one motor-vehicle-theft aggregate - and prints a single privacy-safe JSON report. "
        "Pagination is never followed and the request list never grows. Nothing is imported, "
        "no database is opened or created, no lock is taken, no checkpoint moves and no "
        "response is saved. Advertised counts are live observations of the source, not loaded "
        "local coverage and not proof of a complete archive; --since/--until scope the crime "
        "aggregate only. An interruption or failure still prints a report, marked incomplete "
        "or failed, and exits non-zero.".format(
            planned=source_audit.PLANNED_REQUESTS, types=len(source_audit.OBSERVED_RECORD_TYPES)
        ),
    )
    _add_http(
        audit,
        timeout_default=source_audit.DEFAULT_TIMEOUT,
        retries_default=source_audit.DEFAULT_RETRIES,
    )
    audit.add_argument(
        "--since",
        help="inclusive start date YYYY-MM-DD for the crime aggregate only, {}-{} (default {})".format(
            MIN_YEAR, MAX_YEAR, source_audit.DEFAULT_SINCE
        ),
    )
    audit.add_argument(
        "--until",
        help="inclusive end date YYYY-MM-DD for the crime aggregate only (default: today's "
        "Chicago date). Find My Car offers no event-date filter, so these bounds never apply "
        "to it.",
    )
    audit.set_defaults(func=cmd_source_audit, stop_message=AUDIT_STOP_MESSAGE)

    refresh_parser = sub.add_parser(
        "refresh",
        help="bounded daily or 72-hour refresh with private state, fair CPD queue, backup, and quality",
        description="Runs a bounded, lock-serialized refresh for crimes, Find My Car, or both. "
        "Maintains versioned, atomic private state beside the database, checks 1-day or 72-hour "
        "cadence unless --force, resumes unfinished crime scopes before opening a 35-day overlap, "
        "rotates CPD recent and repair dates fairly, backs up before writes, and runs geocode "
        "plus guarded local quality after committed writes.",
    )
    _add_common(refresh_parser)
    refresh_parser.add_argument(
        "--interval-days",
        type=int,
        default=data_refresh.DEFAULT_INTERVAL_DAYS,
        help="refresh cadence in days, 1 (24h) or 3 (true 72h) (default {})".format(
            data_refresh.DEFAULT_INTERVAL_DAYS
        ),
    )
    refresh_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="plan refresh scope and cadence read-only without contacting sources, taking locks, "
        "or writing state",
    )
    refresh_parser.add_argument(
        "--force",
        action="store_true",
        help="run refresh even if the configured interval has not elapsed since last success",
    )
    refresh_parser.add_argument(
        "--sources",
        default="both",
        help="sources to refresh: crimes, cpd, or both (default both)",
    )
    refresh_parser.add_argument(
        "--max-dates",
        type=int,
        default=data_refresh.DEFAULT_MAX_DATES,
        help="maximum CPD dates to attempt in this refresh, 1-{} (default {})".format(
            data_refresh.MAX_MAX_DATES, data_refresh.DEFAULT_MAX_DATES
        ),
    )
    refresh_parser.add_argument(
        "--cpd-mode",
        choices=data_refresh.VALID_CPD_MODES,
        default=data_refresh.DEFAULT_CPD_MODE,
        help="how Find My Car is refreshed: recheck re-reads whole tow dates (default, "
        "unchanged); incremental reads the source's default-ordered head (pages 1-11, then 5 "
        "more at a time), stopping at a completed batch with any row held before the run. "
        "--max-dates applies to recheck only",
    )
    refresh_parser.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="combined HTTP attempt ceiling across sources, retries, and fresh clients, 1-{} "
        "(default {})".format(MAX_COMBINED_ATTEMPTS, MAX_COMBINED_ATTEMPTS),
    )
    refresh_parser.add_argument(
        "--max-seconds",
        type=float,
        default=None,
        help="combined wall-clock deadline in seconds across sources and waits, 0.1-{:.0f} "
        "(default {:.0f})".format(MAX_COMBINED_SECONDS, MAX_COMBINED_SECONDS),
    )
    refresh_parser.add_argument(
        "--delay",
        type=float,
        default=BUDGET_MIN_DELAY,
        help="polite delay in seconds between requests, {:.1f}-{:.0f} (default {:.1f})".format(
            BUDGET_MIN_DELAY, MAX_DELAY, BUDGET_MIN_DELAY
        ),
    )
    refresh_parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="per-request timeout in seconds, {:.1f}-{:.0f} (default {:.0f})".format(
            MIN_TIMEOUT, MAX_TIMEOUT, DEFAULT_TIMEOUT
        ),
    )
    refresh_parser.set_defaults(func=cmd_refresh)

    compare_parser = sub.add_parser(
        "compare",
        help="economical read-only comparison of local database against original sources",
        description="Compares a guarded read-only local database snapshot against original "
        "sources using at most 8 logical requests (16 HTTP attempts within 360 seconds): "
        "crime column metadata, yearly/recent-month crime aggregates, up to three stratified "
        "batches of 20 crime IDs queried without category filtering to detect reclassifications, "
        "and two Find My Car first pages (TOW, PVTTOW). Outputs aggregate outcomes only.",
    )
    _add_common(compare_parser)
    compare_parser.add_argument(
        "--since",
        default=source_compare.DEFAULT_SINCE,
        help="inclusive start date YYYY-MM-DD, {}-{} (default {})".format(
            MIN_YEAR, MAX_YEAR, source_compare.DEFAULT_SINCE
        ),
    )
    compare_parser.add_argument(
        "--until",
        default=None,
        help="inclusive end date YYYY-MM-DD (default: today's Chicago date)",
    )
    compare_parser.add_argument(
        "--sample-size",
        type=int,
        default=source_compare.DEFAULT_SAMPLE_SIZE,
        help="stratified crime ID sample size, 1-{} (default {})".format(
            source_compare.MAX_SAMPLE_SIZE, source_compare.DEFAULT_SAMPLE_SIZE
        ),
    )
    compare_parser.add_argument(
        "--max-requests",
        type=int,
        default=source_compare.DEFAULT_MAX_ATTEMPTS,
        help="maximum HTTP attempts, 1-{} (default {})".format(
            source_compare.MAX_ALLOWED_ATTEMPTS, source_compare.DEFAULT_MAX_ATTEMPTS
        ),
    )
    compare_parser.add_argument(
        "--max-seconds",
        type=float,
        default=source_compare.DEFAULT_MAX_SECONDS,
        help="maximum wall-clock seconds, 0.1-{:.0f} (default {:.0f})".format(
            source_compare.MAX_ALLOWED_SECONDS, source_compare.DEFAULT_MAX_SECONDS
        ),
    )
    compare_parser.add_argument(
        "--delay",
        type=float,
        default=BUDGET_MIN_DELAY,
        help="polite delay in seconds between requests, {:.1f}-{:.0f} (default {:.1f})".format(
            BUDGET_MIN_DELAY, MAX_DELAY, BUDGET_MIN_DELAY
        ),
    )
    compare_parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="per-request timeout in seconds, {:.1f}-{:.0f} (default {:.0f})".format(
            MIN_TIMEOUT, MAX_TIMEOUT, DEFAULT_TIMEOUT
        ),
    )
    compare_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="inspect local snapshot and plan comparison batches without network requests",
    )
    compare_parser.set_defaults(func=cmd_compare, stop_message=AUDIT_STOP_MESSAGE)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    # Installed after parsing so the message matches the command: a read-only audit must not
    # announce a partial run it will never write. The audit still observes the same stop flag
    # and reports an incomplete result rather than letting the interrupt disappear.
    _install_signal_handler(getattr(args, "stop_message", None) or STOP_MESSAGE)
    try:
        return int(args.func(args))
    except ResumeMismatch as error:
        print("[ingest] cannot resume: {}".format(error), file=sys.stderr)
        return 2
    except cpd_recheck.NoCoverageRun as error:
        # Shares exit 2 with a refused resume: both mean the stored runs cannot support what
        # was asked for, and both need an operator decision rather than another attempt.
        print("[recheck] no coverage run to work from: {}".format(error), file=sys.stderr)
        return 2
    except (data_refresh.RefreshError, source_compare.CompareError) as error:
        print("[ingest] {}".format(error), file=sys.stderr)
        return int(getattr(error, "exit_code", 2))
    except SchemaMismatch as error:
        print("[ingest] schema problem: {}".format(error), file=sys.stderr)
        return 2
    except LockUnavailable as error:
        print("[ingest] {}".format(error), file=sys.stderr)
        return 6
    except TransientSourceFault as error:
        # Shares exit 5 with other transient outcomes so a supervisor retries rather than
        # abandoning a multi-day traversal. The checkpoint still did not advance, so the
        # retry re-requests the same page. Must precede ParseError: it is a subclass.
        print("[ingest] source served an error page, run halted: {}".format(error), file=sys.stderr)
        return 5
    except ParseError as error:
        # Loud failure: the run is recorded as failed/schema_changed without advancing.
        print("[ingest] source structure changed, run halted: {}".format(error), file=sys.stderr)
        return 3
    except AccessDenied as error:
        print("[ingest] access refused by the source, run halted: {}".format(error), file=sys.stderr)
        return 4
    except RequestFailed as error:
        # Anticipated transient outcome: a one-line reason, not a stack trace. The run row
        # already carries the safe `request_failed` code.
        print("[ingest] request failed after bounded retries: {}".format(error), file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("[ingest] interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
