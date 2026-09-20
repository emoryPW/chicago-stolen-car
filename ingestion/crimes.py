"""Official historical motor vehicle theft ingestion (Chicago Data Portal, ijzp-q8t2).

Stable keyset pagination on the numeric row id, one page per transaction, idempotent upserts.
Re-running the same bounded scope produces the same rows; an interrupted run resumes from its
checkpoint and replays the boundary page.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

from . import CRIME_SOURCE_ID
from .db import EventRecord, Run, commit_page, ensure_salt, finish_run, resume_or_start_run
from .http_client import AccessDenied, HttpClient, RequestFailed
from .normalize import (
    ParseError,
    block_key,
    clean_coordinates,
    hundred_block,
    normalize_case_key,
    parse_iso_datetime,
    public_id,
    squash,
)

ENDPOINT = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"
PRIMARY_TYPE = "MOTOR VEHICLE THEFT"
SELECT_FIELDS = "id,case_number,date,block,description,latitude,longitude,updated_on"
DEFAULT_PAGE_SIZE = 5000
DEFAULT_YEARS = 5
REQUIRED_FIELDS = ("id", "date")


def default_since(today: Optional[date] = None) -> str:
    today = today or date.today()
    try:
        return today.replace(year=today.year - DEFAULT_YEARS).isoformat()
    except ValueError:  # 29 February
        return today.replace(year=today.year - DEFAULT_YEARS, day=28).isoformat()


def build_url(since: str, until: Optional[str], last_id: int, page_size: int) -> str:
    """Builds one fully URL-encoded keyset page request."""
    clauses = [
        "primary_type='{}'".format(PRIMARY_TYPE),
        "date >= '{}T00:00:00'".format(since),
        "id > {}".format(int(last_id)),
    ]
    if until:
        # `until` is an inclusive calendar day.
        end = date.fromisoformat(until) + timedelta(days=1)
        clauses.append("date < '{}T00:00:00'".format(end.isoformat()))
    params = {
        "$select": SELECT_FIELDS,
        "$where": " AND ".join(clauses),
        "$order": "id ASC",
        "$limit": str(int(page_size)),
    }
    return "{}?{}".format(ENDPOINT, urlencode(params))


def parse_page(body: str) -> List[Dict[str, Any]]:
    """Parses a Socrata JSON page, failing loudly on an unexpected shape."""
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise ParseError("response was not valid JSON") from error
    if isinstance(payload, dict):
        # Socrata reports query errors as an object, never as an empty result set.
        raise ParseError("source returned an error object instead of rows")
    if not isinstance(payload, list):
        raise ParseError("unexpected response shape")
    for row in payload:
        if not isinstance(row, dict):
            raise ParseError("unexpected row shape")
        for required in REQUIRED_FIELDS:
            if required not in row:
                raise ParseError("missing required field: {}".format(required))
    return payload


def to_record(row: Dict[str, Any]) -> EventRecord:
    """Maps one official crime report to a normalized, publishable event record."""
    occurred_at, occurred_date = parse_iso_datetime(row.get("date"))
    latitude, longitude = clean_coordinates(row.get("latitude"), row.get("longitude"))
    block = hundred_block(row.get("block"))
    return EventRecord(
        source_id=CRIME_SOURCE_ID,
        # The dataset row id is stable and unique; it is still hashed into the public id.
        source_row_key=str(squash(str(row.get("id")))),
        record_type="STLVEH",
        occurred_at=occurred_at,
        occurred_date=occurred_date,
        block=block,
        block_key=block_key(block),
        latitude=latitude,
        longitude=longitude,
        location_method="source" if latitude is not None else "unmapped",
        # Preserved verbatim: the theft category can include attempts.
        description=squash(row.get("description")) or None,
        vehicle_make=None,
        vehicle_year=None,
        case_key=normalize_case_key(row.get("case_number")) or None,
    )


def query_signature(since: str, until: Optional[str], page_size: int) -> Dict[str, Any]:
    return {
        "source": CRIME_SOURCE_ID,
        "endpoint": ENDPOINT,
        "primary_type": PRIMARY_TYPE,
        "since": since,
        "until": until,
        "page_size": page_size,
        "select": SELECT_FIELDS,
        "order": "id ASC",
    }


def import_crimes(
    conn,
    client: HttpClient,
    since: str,
    until: Optional[str] = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: Optional[int] = 10,
    refresh: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
    log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """Runs a bounded import and returns a sanitized summary.

    Status is honest: ``complete`` only when the traversal reached the end of the requested
    scope; a budget stop, interruption or failure stays ``partial``/``failed``.
    """
    salt = ensure_salt(conn)
    signature = query_signature(since, until, page_size)
    run: Run = resume_or_start_run(
        conn,
        CRIME_SOURCE_ID,
        signature,
        requested_from=since,
        requested_to=until,
        page_budget=max_pages,
        refresh=refresh,
    )
    # Resume replays the last committed page: upserts are idempotent, so replaying cannot
    # double count, while starting after an uncommitted page cannot lose rows.
    last_id = int(run.cursor.get("prev_id", 0) or 0)
    pages = 0
    status, reason = "partial", "interrupted"

    try:
        while True:
            if should_stop is not None and should_stop():
                status, reason = "partial", "interrupted"
                break
            if max_pages is not None and pages >= max_pages:
                status, reason = "partial", "budget_reached"
                break

            url = build_url(since, until, last_id, page_size)
            response = client.get(url)
            rows = parse_page(response.body)
            if not rows:
                status, reason = "complete", "traversal_complete"
                break

            records = [to_record(row) for row in rows]
            next_id = max(int(float(row["id"])) for row in rows)
            cursor = {"prev_id": last_id, "last_id": next_id}
            commit_page(conn, run, records, salt, True, cursor, public_id)
            pages += 1
            last_id = next_id
            log(
                "[crimes] committed page {} ({} rows, {} total this run)".format(
                    pages, len(records), run.rows_written
                )
            )

            if len(rows) < page_size:
                status, reason = "complete", "traversal_complete"
                break
    except ParseError as error:
        # A changed upstream schema halts without advancing the checkpoint.
        finish_run(conn, run, "failed", "schema_changed")
        raise
    except AccessDenied:
        finish_run(conn, run, "unavailable", "access_denied")
        raise
    except RequestFailed:
        finish_run(conn, run, "failed", "request_failed")
        raise
    except KeyboardInterrupt:
        finish_run(conn, run, "partial", "interrupted")
        raise

    finish_run(conn, run, status, reason)
    return {
        "run_id": run.id,
        "source": CRIME_SOURCE_ID,
        "status": status,
        "reason": reason,
        "pages_committed": run.pages_committed,
        "rows_seen": run.rows_seen,
        "rows_written": run.rows_written,
        "requested_from": since,
        "requested_to": until,
    }
