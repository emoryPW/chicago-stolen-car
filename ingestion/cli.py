"""Command line entry point for Chicago Vehicle Atlas ingestion.

    python3 -m ingestion.cli --help

Every collection subcommand is bounded by default. Large crawls require an explicit operator
opt-in (--all-pages), and interruption records a partial run rather than a fake success.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from typing import Any, Dict, List, Optional

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID
from .cpd import DEFAULT_MAX_PAGES as CPD_DEFAULT_MAX_PAGES
from .cpd import import_cpd
from .crimes import DEFAULT_PAGE_SIZE, default_since, import_crimes
from .db import DEFAULT_DB_PATH, ResumeMismatch, SchemaMismatch, connect, delete_source_rows, recover_abandoned_runs
from .geocode import geocode
from .http_client import DEFAULT_DELAY, AccessDenied, HttpClient, RequestFailed
from .normalize import ParseError, valid_date

_stop_requested = False


def _install_signal_handler() -> None:
    def handler(signum, frame):  # noqa: ANN001 - signal handler signature
        global _stop_requested
        if _stop_requested:
            print("\n[ingest] second interrupt: exiting immediately", file=sys.stderr)
            raise KeyboardInterrupt
        _stop_requested = True
        print(
            "\n[ingest] interrupt received: finishing the current page, then recording a partial run",
            file=sys.stderr,
        )

    signal.signal(signal.SIGINT, handler)


def _should_stop() -> bool:
    return _stop_requested


def _parse_date_arg(value: str, name: str) -> str:
    parts = value.split("-")
    if len(parts) != 3 or len(value) != 10 or not all(part.isdigit() for part in parts):
        raise SystemExit("--{} must be a date in YYYY-MM-DD form".format(name))
    year, month, day = (int(part) for part in parts)
    if not valid_date(year, month, day):
        raise SystemExit("--{} is not a real calendar date".format(name))
    return value


def _client(args: argparse.Namespace, extra_headers: Optional[Dict[str, str]] = None) -> HttpClient:
    return HttpClient(delay=args.delay, timeout=args.timeout, max_attempts=args.retries, extra_headers=extra_headers)


def _print_summary(summary: Dict[str, Any]) -> None:
    print(json.dumps(summary, indent=2, sort_keys=True))


def cmd_init_db(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        print("[ingest] schema ready at {}".format(os.path.abspath(args.db)))
        return 0
    finally:
        conn.close()


def cmd_crimes(args: argparse.Namespace) -> int:
    since = _parse_date_arg(args.since, "since") if args.since else default_since()
    until = _parse_date_arg(args.until, "until") if args.until else None
    if until and until < since:
        raise SystemExit("--until must not be earlier than --since")

    conn = connect(args.db)
    try:
        recover_abandoned_runs(conn, CRIME_SOURCE_ID)
        if args.reset:
            removed = delete_source_rows(conn, CRIME_SOURCE_ID)
            print("[crimes] reset removed {} previously imported rows".format(removed))
        headers = {}
        token = os.environ.get("SOCRATA_APP_TOKEN", "").strip()
        if token:
            headers["X-App-Token"] = token
        max_pages = None if args.all_pages else args.max_pages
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
            _print_summary(geocode(conn))
        return 0 if summary["status"] in ("complete", "partial") else 1
    finally:
        conn.close()


def cmd_cpd(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        recover_abandoned_runs(conn, CPD_SOURCE_ID)
        if args.reset:
            removed = delete_source_rows(conn, CPD_SOURCE_ID)
            print("[cpd] reset removed {} previously imported rows".format(removed))
        max_pages = None if args.all_pages else args.max_pages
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
        )
        _print_summary(summary)
        if args.geocode:
            _print_summary(geocode(conn))
        return 0 if summary["status"] in ("complete", "partial") else 1
    finally:
        conn.close()


def cmd_geocode(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        _print_summary(geocode(conn))
        return 0
    finally:
        conn.close()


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
            run = conn.execute(
                "SELECT id, status, reason, started_at, finished_at, pages_committed, rows_written "
                "FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (source["id"],),
            ).fetchone()
            report["sources"].append(
                {
                    "id": source["id"],
                    "records": int(counts["total"] or 0),
                    "undated": int(counts["undated"] or 0),
                    "mapped": int(counts["mapped"] or 0),
                    "loaded_date_range": {"from": counts["lo"], "to": counts["hi"]},
                    "latest_run": dict(run) if run else None,
                }
            )
        _print_summary(report)
        return 0
    finally:
        conn.close()


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH), help="SQLite path")


def _add_http(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_DELAY, help="seconds between sequential requests (default 2.0)"
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout in seconds")
    parser.add_argument("--retries", type=int, default=4, help="bounded attempts per request")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ingestion", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-db", help="create or upgrade the local database schema")
    _add_common(init)
    init.set_defaults(func=cmd_init_db)

    crimes = sub.add_parser("crimes", help="import official motor vehicle theft reports")
    _add_common(crimes)
    _add_http(crimes)
    crimes.add_argument("--since", help="inclusive start date YYYY-MM-DD (default: five years ago)")
    crimes.add_argument("--until", help="inclusive end date YYYY-MM-DD (default: no upper bound)")
    crimes.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE, help="rows per request")
    crimes.add_argument("--max-pages", type=int, default=10, help="page budget for this run (default 10)")
    crimes.add_argument("--all-pages", action="store_true", help="operator opt-in: no page budget")
    crimes.add_argument("--refresh", action="store_true", help="start a new run from the beginning")
    crimes.add_argument("--reset", action="store_true", help="delete this source's rows, then reimport")
    crimes.add_argument("--geocode", action="store_true", help="rebuild block centroids after import")
    crimes.set_defaults(func=cmd_crimes)

    cpd = sub.add_parser("cpd", help="bounded Find My Car collection")
    _add_common(cpd)
    _add_http(cpd)
    cpd.add_argument(
        "--max-pages", type=int, default=CPD_DEFAULT_MAX_PAGES, help="page budget for this run (default 10)"
    )
    cpd.add_argument("--all-pages", action="store_true", help="operator opt-in: no page budget (very long)")
    cpd.add_argument("--type", help="record type filter, e.g. STLVEH, TOW, PVTTOW")
    cpd.add_argument("--refresh", action="store_true", help="start a new run from page 1")
    cpd.add_argument("--reset", action="store_true", help="delete this source's rows, then recollect")
    cpd.add_argument("--geocode", action="store_true", help="assign block centroids after import")
    cpd.set_defaults(func=cmd_cpd)

    geo = sub.add_parser("geocode", help="rebuild block centroids and assign them")
    _add_common(geo)
    geo.set_defaults(func=cmd_geocode)

    status = sub.add_parser("status", help="print loaded coverage and the latest run per source")
    _add_common(status)
    status.set_defaults(func=cmd_status)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _install_signal_handler()
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except ResumeMismatch as error:
        print("[ingest] cannot resume: {}".format(error), file=sys.stderr)
        return 2
    except SchemaMismatch as error:
        print("[ingest] schema problem: {}".format(error), file=sys.stderr)
        return 2
    except ParseError as error:
        # Loud failure: the run is recorded as failed/schema_changed without advancing.
        print("[ingest] source structure changed, run halted: {}".format(error), file=sys.stderr)
        return 3
    except AccessDenied as error:
        print("[ingest] access refused by the source, run halted: {}".format(error), file=sys.stderr)
        return 4
    except RequestFailed as error:
        print("[ingest] request failed after bounded retries: {}".format(error), file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("[ingest] interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
