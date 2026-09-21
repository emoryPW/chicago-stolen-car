"""Find My Car adapter (bounded, explicitly partial supplement).

Parses the server-rendered results table verified in docs/SOURCES.md. Vehicle identifiers
(VIN, plate, RD/inventory number) are used only to build a private stable row identity and a
private case key; they are never stored as readable columns and never published. Occurrence
addresses are reduced to hundred blocks before anything is written. Pound locations are read
and discarded.
"""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

from . import CPD_SOURCE_ID
from .crimes import chicago_today
from .db import EventRecord, Run, commit_page, ensure_salt, finish_run, resume_or_start_run
from .http_client import AccessDenied, HttpClient, RequestFailed
from .normalize import (
    ParseError,
    block_key,
    hundred_block,
    normalize_case_key,
    parse_cpd_date,
    parse_year,
    public_id,
    row_key,
    squash,
)

RESULTS_URL = "https://publicsearch2.chicagopolice.org/FindMyCar/Vehicle/Results"
PAGE_SIZE = 20
DEFAULT_MAX_PAGES = 10

# Verified column order. A different header set means the page changed and the run must halt.
EXPECTED_HEADERS = (
    "Record Type",
    "RD Number",
    "Inventory Number",
    "VIN",
    "License Plate",
    "License Plate State",
    "Vehicle Year",
    "Vehicle Make",
    "Top Color",
    "Bottom Color",
    "Tow Date",
    "Tow Block Occurence",  # source spelling
    "Pound Location",
)

FIELD_NAMES = (
    "record_type",
    "rd_number",
    "inventory_number",
    "vin",
    "license_plate",
    "license_plate_state",
    "vehicle_year",
    "vehicle_make",
    "top_color",
    "bottom_color",
    "tow_date",
    "tow_occurrence",
    "pound_location",
)

# Class names observed on some cells; used as a cross-check, never as the only mapping.
EXPECTED_CLASSES = {
    0: "recordtype",
    1: "rdnumber",
    2: "inventorynumber",
    3: "vin",
    5: "licenseplatestate",
    6: "vehicleyear",
    7: "vehiclemake",
    10: "towdate",
    11: "towoccurence",
}


class _ResultsParser(HTMLParser):
    """Minimal table reader for the results grid."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headers: List[str] = []
        self.rows: List[List[Dict[str, Optional[str]]]] = []
        self.total_count: Optional[int] = None
        self.has_next = False
        self._in_table = 0
        self._in_head = False
        self._in_body = False
        self._cell: Optional[Dict[str, Optional[str]]] = None
        self._row: Optional[List[Dict[str, Optional[str]]]] = None
        self._badge_depth = 0
        self._badge_text: List[str] = []
        self._next_li = 0
        self._in_next_anchor = False

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {name.lower(): (value or "") for name, value in attrs}
        classes = attributes.get("class", "").lower().split()

        if tag == "table":
            self._in_table += 1
        elif tag == "thead" and self._in_table:
            self._in_head = True
        elif tag == "tbody" and self._in_table:
            self._in_body = True
        elif tag == "tr" and self._in_body:
            self._row = []
        elif tag in ("th", "td") and self._in_table:
            self._cell = {"class": attributes.get("class", "").strip().lower(), "text": ""}
        elif tag == "span" and "badge" in classes:
            self._badge_depth = 1
            self._badge_text = []
        elif tag == "li" and "next" in classes:
            self._next_li = 1
        elif tag == "a" and self._next_li:
            self._in_next_anchor = True
            self.has_next = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._in_table:
            self._in_table -= 1
        elif tag == "thead":
            self._in_head = False
        elif tag == "tbody":
            self._in_body = False
        elif tag == "tr":
            if self._row is not None:
                self.rows.append(self._row)
                self._row = None
        elif tag in ("th", "td"):
            if self._cell is not None:
                text = squash(self._cell["text"])
                if tag == "th" and self._in_head:
                    self.headers.append(text)
                elif self._row is not None:
                    self._row.append({"class": self._cell["class"], "text": text})
                self._cell = None
        elif tag == "span" and self._badge_depth:
            self._badge_depth = 0
            digits = re.sub(r"[^0-9]", "", "".join(self._badge_text))
            if digits and self.total_count is None:
                self.total_count = int(digits)
        elif tag == "a" and self._in_next_anchor:
            self._in_next_anchor = False
        elif tag == "li" and self._next_li:
            self._next_li = 0

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell["text"] = (self._cell["text"] or "") + data
        if self._badge_depth:
            self._badge_text.append(data)


class ParsedPage:
    def __init__(self, total_count: Optional[int], rows: List[Dict[str, Optional[str]]], has_next: bool):
        self.total_count = total_count
        self.rows = rows
        self.has_next = has_next


def parse_results(html: str) -> ParsedPage:
    """Parses one results page, raising ParseError on any structural surprise.

    An unreadable page is never treated as "zero results": only a well-formed table with an
    empty body means the traversal reached its end.
    """
    parser = _ResultsParser()
    parser.feed(html)
    parser.close()

    if not parser.headers:
        raise ParseError("results table headers not found")
    if tuple(parser.headers) != EXPECTED_HEADERS:
        raise ParseError("results table columns changed")

    rows: List[Dict[str, Optional[str]]] = []
    for cells in parser.rows:
        if not cells:
            continue
        if len(cells) != len(EXPECTED_HEADERS):
            raise ParseError("unexpected number of cells in a results row")
        for index, expected_class in EXPECTED_CLASSES.items():
            actual = (cells[index]["class"] or "").replace(" ", "")
            if actual and actual != expected_class:
                raise ParseError("results column classes changed")
        rows.append({name: cells[index]["text"] for index, name in enumerate(FIELD_NAMES)})

    return ParsedPage(parser.total_count, rows, parser.has_next)


def build_url(page: int, record_type: Optional[str] = None) -> str:
    """Full filter set is repeated on every request rather than relying on server state."""
    params = [
        ("VIN", ""),
        ("LCS_PLT", ""),
        ("LCS_PLT_ST", ""),
        ("YEAR", ""),  # vehicle model year, never an event-year filter
        ("MAKE", ""),
        ("RD_NUM", ""),
        ("RECORD_TYPE", record_type or ""),
        ("TOP_COLOR", ""),
        ("BOTTOM_COLOR", ""),
        ("submit", "Results"),
        ("sort", "TOW_DATE"),
        ("sortdir", "DESC"),
        ("page", str(int(page))),
    ]
    return "{}?{}".format(RESULTS_URL, urlencode(params))


# Observed live rows carry tow dates decades in the future (2032, 2091, 2093). They are real
# source rows and are kept, but they cannot be treated as historical event dates: they would
# stretch the loaded date range and every trend. The date is not corrected or guessed - it is
# moved out of occurred_at/occurred_date and stated verbatim in the public description.
FUTURE_DATE_NOTE = (
    "Reported tow date {} in the source is later than today's Chicago date: future-dated and "
    "unverified, so this record has no event date and is excluded from date filters and trends."
)


def future_date_note(iso_date: str, previous: Optional[str] = None) -> str:
    """Description text preserving the original ISO source date.

    An existing description is kept and the note appended once, so applying the policy twice to
    the same record produces the same text.
    """
    note = FUTURE_DATE_NOTE.format(iso_date)
    existing = squash(previous)
    if not existing:
        return note
    if note in existing:
        return existing
    return "{} {}".format(existing, note)


def to_record(row: Dict[str, Optional[str]], today: Optional[date] = None) -> EventRecord:
    """Maps one parsed row to a publishable event record.

    The stable identity prefers the source's own identifiers; when a row carries none, the
    remaining descriptive fields are folded in to reduce collisions. Rows that are identical
    in every identity field collapse into one record. That limit is documented in
    docs/BACKEND-STEPS.md and covered by tests.

    ``today`` is the Chicago calendar date a tow date is compared against; it is injectable so
    tests are deterministic, and defaults to the real Chicago date. The identity always hashes
    the raw source ``tow_date``, so the future-date policy never changes a row's identity.
    """
    identity = [
        row.get("record_type"),
        row.get("rd_number"),
        row.get("inventory_number"),
        row.get("vin"),
        row.get("license_plate"),
        row.get("license_plate_state"),
        row.get("tow_date"),
    ]
    if not any(squash(row.get(name)) for name in ("rd_number", "inventory_number", "vin", "license_plate")):
        identity.extend(
            [
                row.get("tow_occurrence"),
                row.get("vehicle_make"),
                row.get("vehicle_year"),
                row.get("top_color"),
                row.get("bottom_color"),
            ]
        )

    occurred_at, occurred_date = parse_cpd_date(row.get("tow_date"))
    description = None
    if occurred_date is not None and occurred_date > (today or chicago_today()).isoformat():
        description = future_date_note(occurred_date)
        occurred_at, occurred_date = None, None
    block = hundred_block(row.get("tow_occurrence"))
    record_type = squash(row.get("record_type")).upper()
    if not record_type:
        raise ParseError("row is missing a record type")

    return EventRecord(
        source_id=CPD_SOURCE_ID,
        source_row_key=row_key(identity),
        record_type=record_type,
        occurred_at=occurred_at,
        occurred_date=occurred_date,
        block=block,
        block_key=block_key(block),
        # Coordinates are assigned later, and only from locally derived block centroids.
        latitude=None,
        longitude=None,
        location_method="unmapped",
        description=description,
        vehicle_make=squash(row.get("vehicle_make")) or None,
        vehicle_year=parse_year(row.get("vehicle_year")),
        case_key=normalize_case_key(row.get("rd_number")) or None,
    )


def repair_future_dates(conn, today: Optional[date] = None) -> int:
    """Applies the future-date policy to Find My Car rows already stored by an earlier import.

    Only rows of this source whose stored ``occurred_date`` is after the Chicago calendar date
    are touched, in one transaction. The row keeps its ``id``, ``source_row_key``, seen
    timestamps, coordinates and every other column; only the two event-date columns and the
    description change, and the original ISO date is preserved in that description. No date is
    inferred. Returns the affected count only - never an identifier.
    """
    as_of = (today or chicago_today()).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            "SELECT id, occurred_date, description FROM events "
            "WHERE source_id = ? AND occurred_date IS NOT NULL AND occurred_date > ?",
            (CPD_SOURCE_ID, as_of),
        ).fetchall()
        for row in rows:
            conn.execute(
                "UPDATE events SET occurred_at = NULL, occurred_date = NULL, description = ? "
                "WHERE id = ?",
                (future_date_note(row["occurred_date"], row["description"]), row["id"]),
            )
        conn.execute("COMMIT")
        return len(rows)
    except Exception:
        conn.execute("ROLLBACK")
        raise


def query_signature(record_type: Optional[str]) -> Dict[str, Any]:
    return {
        "source": CPD_SOURCE_ID,
        "endpoint": RESULTS_URL,
        "record_type": record_type or "",
        "sort": "TOW_DATE",
        "sortdir": "DESC",
        "page_size": PAGE_SIZE,
    }


def import_cpd(
    conn,
    client: HttpClient,
    max_pages: Optional[int] = DEFAULT_MAX_PAGES,
    record_type: Optional[str] = None,
    refresh: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
    log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """Bounded page-budgeted collection.

    Offset pagination over changing operational results cannot produce a consistent snapshot,
    so a resume re-fetches the last committed page and the result is never described as a
    complete archive.
    """
    salt = ensure_salt(conn)
    # One date for the whole run, so a run spanning local midnight classifies consistently.
    today = chicago_today()
    signature = query_signature(record_type)
    run: Run = resume_or_start_run(
        conn,
        CPD_SOURCE_ID,
        signature,
        page_budget=max_pages,
        refresh=refresh,
    )
    # Replay the last committed page: offsets shift between requests, so the overlap is
    # deliberate. Residual skips remain possible and are reported, not hidden.
    page = int(run.cursor.get("committed_page", 0) or 0) or 1
    pages = 0
    status, reason = "partial", "interrupted"
    total_count: Optional[int] = None

    try:
        while True:
            if should_stop is not None and should_stop():
                status, reason = "partial", "interrupted"
                break
            if max_pages is not None and pages >= max_pages:
                status, reason = "partial", "budget_reached"
                break

            response = client.get(build_url(page, record_type))
            parsed = parse_results(response.body)
            if total_count is None:
                total_count = parsed.total_count
            if not parsed.rows:
                if page == 1 and (parsed.total_count or 0) > 0:
                    # A populated Total Count with no rows means the page did not parse as
                    # expected; that is a failure, not an empty success.
                    raise ParseError("total count present but no rows parsed")
                status, reason = "complete", "traversal_complete"
                break

            records = [to_record(row, today) for row in parsed.rows]
            commit_page(conn, run, records, salt, False, {"committed_page": page}, public_id)
            pages += 1
            log("[cpd] committed page {} ({} rows)".format(page, len(records)))

            if not parsed.has_next:
                status, reason = "complete", "traversal_complete"
                break
            page += 1
    except ParseError:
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
        "source": CPD_SOURCE_ID,
        "status": status,
        "reason": reason,
        "pages_committed": run.pages_committed,
        "rows_seen": run.rows_seen,
        "rows_written": run.rows_written,
        "observed_total_count": total_count,
        "record_type": record_type or "",
    }
