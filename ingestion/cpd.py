"""Find My Car adapter (bounded, explicitly partial supplement).

Parses the server-rendered results table verified in docs/SOURCES.md. Vehicle identifiers
(VIN, plate, RD/inventory number) are used only to build a private stable row identity and a
private case key; they are never stored as readable columns and never published. Occurrence
addresses are reduced to hundred blocks before anything is written. Pound locations are read
and discarded.

Two layers of checking:

* ``parse_results`` reads one page and fails on any structural surprise - a missing or
  truncated table body, an unclosed row, a Total Count badge that is not a plain number, a
  record type that is not a safe short code, or a broken Next link.
* ``validate_page`` adds the caller's context - which page and which record type were
  requested - and is used identically by the collector and by the read-only source audit.
  It runs before anything is committed, so a contradictory page fails without advancing a
  checkpoint.
"""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Optional, Sequence
from urllib.parse import parse_qs, urlencode, urlparse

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

# Traversal order matters for any run long enough that the source changes underneath it.
# Results are offset-paginated over a live table, so with the newest row first ("DESC") each
# new tow inserted upstream pushes every later row one position down: a crawl that takes days
# re-reads rows it already has and steps over rows it never saw. Oldest-first ("ASC") appends
# new rows past the end instead, so pages already traversed keep their contents. DESC stays
# the default for short recent-activity samples; a full historical traversal should use ASC.
# Neither order makes offset pagination a consistent snapshot, and residual skips are still
# reported rather than hidden.
SORT_DIRECTIONS = ("ASC", "DESC")
DEFAULT_SORTDIR = "DESC"

# The source's own wording when it declines to return a result set. It is the legitimate
# answer to a search that genuinely matches nothing, and also what it emits when it fails
# transiently mid-traversal; only the caller's page context tells the two apart.
NO_RESULTS_MARKER = "No Results Found"


class TransientSourceFault(ParseError):
    """The source served an error page instead of results. Worth retrying; not a contract change."""


def normalize_sortdir(value: Optional[str]) -> str:
    """Accepts only the two orders the source is known to honor; never passes text through."""
    text = (value or DEFAULT_SORTDIR).strip().upper()
    if text not in SORT_DIRECTIONS:
        raise ValueError("sortdir must be one of {}".format(", ".join(SORT_DIRECTIONS)))
    return text

# Bumped when the page contract this module accepts changes, so an audit report can say which
# parser produced an observation.
QUERY_VERSION = "cpd-results-page/1"
PARSER_VERSION = "cpd-results-table/2"

# Same short-code convention the API enforces (TYPE_PATTERN in server/validate.ts). Unknown
# codes are preserved; only unsafe text is refused.
SAFE_RECORD_TYPE = re.compile(r"^[A-Z0-9_-]{1,16}$")

# The advertised count is read from the badge that carries the Total Count label, never from
# whichever badge happens to appear first, and never by stripping digits out of arbitrary text.
# Every page inspected so far puts the label immediately before its badge, so only that layout
# is read: a label placed after a badge is unverified, and accepting it would let an unrelated
# badge earlier on the page be bound to the label belonging to the real one.
_TOTAL_COUNT_LABEL = "TOTAL COUNT"
_TOTAL_COUNT_VALUE = re.compile(r"^(?:\d{1,3}(?:,\d{3})*|\d{1,12})$")
_LABEL_TRIM = " :"
_PAGE_PARAM = re.compile(r"^\d{1,9}$")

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
    """Minimal table reader for the results grid.

    Collects raw evidence only. Every judgement about whether that evidence is acceptable is
    made in ``parse_results`` so the rules stay in one readable place.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headers: List[str] = []
        self.rows: List[List[Dict[str, Optional[str]]]] = []
        # Each badge keeps the text immediately before it, which is how the Total Count badge
        # is told apart from any other badge on the page.
        self.badges: List[Dict[str, str]] = []
        self.next_present = False
        self.next_disabled = False
        self.next_hrefs: List[str] = []
        self.active_hrefs: List[str] = []
        self.tables_opened = 0
        self.tables_closed = 0
        self.heads_opened = 0
        self.heads_closed = 0
        self.bodies_opened = 0
        self.bodies_closed = 0
        self._in_table = 0
        self._in_head = False
        self._in_body = False
        self._cell: Optional[Dict[str, Optional[str]]] = None
        self._row: Optional[List[Dict[str, Optional[str]]]] = None
        self._badge: Optional[Dict[str, str]] = None
        self._loose: List[str] = []
        self._next_li = 0
        self._active_li = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {name.lower(): (value or "") for name, value in attrs}
        classes = attributes.get("class", "").lower().split()

        if tag == "table":
            self._in_table += 1
            self.tables_opened += 1
        elif tag == "thead" and self._in_table:
            self._in_head = True
            self.heads_opened += 1
        elif tag == "tbody" and self._in_table:
            self._in_body = True
            self.bodies_opened += 1
        elif tag == "tr" and self._in_body:
            self._row = []
        elif tag in ("th", "td") and self._in_table:
            self._cell = {"class": attributes.get("class", "").strip().lower(), "text": ""}
        elif tag == "span" and "badge" in classes:
            self._badge = {"text": "", "before": squash("".join(self._loose))[-64:]}
            self._loose = []
        elif tag == "li":
            if "next" in classes:
                self._next_li = 1
                self.next_present = True
                if "disabled" in classes:
                    self.next_disabled = True
            elif "active" in classes:
                self._active_li = 1
        elif tag == "a":
            if self._next_li:
                self.next_hrefs.append(attributes.get("href", ""))
                if "disabled" in attributes or "disabled" in classes:
                    self.next_disabled = True
            elif self._active_li:
                self.active_hrefs.append(attributes.get("href", ""))

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._in_table:
            self._in_table -= 1
            self.tables_closed += 1
        elif tag == "thead":
            if self._in_head:
                self.heads_closed += 1
            self._in_head = False
        elif tag == "tbody":
            if self._in_body:
                self.bodies_closed += 1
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
        elif tag == "span" and self._badge is not None:
            self.badges.append(self._badge)
            self._badge = None
        elif tag == "li":
            self._next_li = 0
            self._active_li = 0

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell["text"] = (self._cell["text"] or "") + data
        if self._badge is not None:
            self._badge["text"] += data
        if self._cell is None and self._badge is None:
            self._loose.append(data)
            if len(self._loose) > 16:
                del self._loose[0]


class ParsedPage:
    def __init__(
        self,
        total_count: Optional[int],
        rows: List[Dict[str, Optional[str]]],
        has_next: bool,
        next_page: Optional[int] = None,
        active_page: Optional[int] = None,
    ):
        self.total_count = total_count
        self.rows = rows
        self.has_next = has_next
        # Pagination evidence, for callers that check it against the page they asked for.
        self.next_page = next_page
        self.active_page = active_page


def safe_record_type(value: Optional[str]) -> str:
    """Uppercased record type, or ParseError.

    Undocumented codes are preserved - only a missing code or text that is not a safe short
    code is refused, because such a value would mean the column no longer holds a type.
    """
    code = squash(value).upper()
    if not SAFE_RECORD_TYPE.match(code):
        raise ParseError("row record type is missing or is not a safe short code")
    return code


def parse_total_count(text: Optional[str]) -> int:
    """Strict reading of a Total Count badge.

    Only a plain non-negative number, optionally with thousands separators, is accepted. A
    negative, empty, decimal or decorated value is a changed page, not a number to salvage.
    """
    value = squash(text)
    if not _TOTAL_COUNT_VALUE.match(value):
        raise ParseError("total count badge is not a plain non-negative number")
    return int(value.replace(",", ""))


def href_page(href: Optional[str]) -> Optional[int]:
    """The ``page`` parameter of a pagination link, or None when it carries no usable one.

    Only the number is read. The link itself is never followed: the next request is rebuilt
    from this module's own URL template, so a rewritten or foreign target cannot redirect the
    collector anywhere.
    """
    values = parse_qs(urlparse(squash(href)).query).get("page") or []
    if len(values) != 1:
        return None
    text = squash(values[0])
    if not _PAGE_PARAM.match(text):
        return None
    page = int(text)
    return page if page >= 1 else None


def _total_count(badges: List[Dict[str, str]]) -> Optional[int]:
    values = []
    for badge in badges:
        before = squash(badge["before"]).upper().rstrip(_LABEL_TRIM)
        if before.endswith(_TOTAL_COUNT_LABEL):
            values.append(parse_total_count(badge["text"]))
    if not values:
        return None
    if len(set(values)) > 1:
        raise ParseError("results page advertised more than one total count")
    return values[0]


def _next_page(parser: _ResultsParser) -> Optional[int]:
    """Page number a usable Next link points at, or None when this page offers none."""
    if not parser.next_present or parser.next_disabled:
        return None
    targets = [squash(href) for href in parser.next_hrefs]
    targets = [href for href in targets if href and href != "#"]
    if not targets:
        raise ParseError("pagination next link has no target")
    pages = {href_page(href) for href in targets}
    if len(pages) != 1 or None in pages:
        raise ParseError("pagination next link does not point at a single page number")
    return pages.pop()


def _active_page(parser: _ResultsParser) -> Optional[int]:
    pages = {href_page(href) for href in parser.active_hrefs}
    pages.discard(None)  # an active item without a page parameter is simply no evidence
    if not pages:
        return None
    if len(pages) > 1:
        raise ParseError("results page marked more than one active page")
    return pages.pop()


def parse_results(html: str) -> ParsedPage:
    """Parses one results page, raising ParseError on any structural surprise.

    An unreadable page is never treated as "zero results": only a complete, closed table with
    an empty body can mean the traversal reached its end. A truncated response - a body that
    never closes, a row cut in half - is a failure.
    """
    parser = _ResultsParser()
    parser.feed(html)
    parser.close()

    if not parser.headers:
        # The source intermittently answers a perfectly valid offset with HTTP 200, the usual
        # Results chrome and "Error: No Results Found" in place of the table. Observed twice
        # on 2026-09-21, at pages 85 and 340; both offsets returned their 20 rows minutes
        # later from the identical URL. That is the source failing, not its contract changing,
        # and calling it a schema change halts a multi-day traversal over a blip. Raised as a
        # distinct fault so the caller can wait and retry; still a ParseError subclass, so
        # anything that does not know about it keeps failing closed.
        if NO_RESULTS_MARKER in html:
            raise TransientSourceFault("source returned its own 'No Results Found' error page")
        raise ParseError("results table headers not found")
    if tuple(parser.headers) != EXPECTED_HEADERS:
        raise ParseError("results table columns changed")
    if parser.heads_opened != parser.heads_closed:
        raise ParseError("results table header was not closed")
    if parser.bodies_opened == 0:
        raise ParseError("results table body not found")
    if parser.bodies_opened != parser.bodies_closed:
        raise ParseError("results table body was not closed")
    if parser.tables_opened != parser.tables_closed:
        raise ParseError("results table was not closed")
    if parser._row is not None or parser._cell is not None:
        raise ParseError("results table row was not closed")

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
        row = {name: cells[index]["text"] for index, name in enumerate(FIELD_NAMES)}
        safe_record_type(row["record_type"])  # the type column must still hold a type code
        rows.append(row)

    next_page = _next_page(parser)
    return ParsedPage(_total_count(parser.badges), rows, next_page is not None, next_page, _active_page(parser))


def validate_page(
    parsed: ParsedPage,
    page: int,
    record_type: Optional[str] = None,
    require_total: bool = True,
) -> None:
    """Checks one parsed page against the request that produced it.

    Callers run this before using a page for anything. It answers the questions the parser
    alone cannot:

    * Is this the page that was asked for, and does a filtered response actually carry the
      requested type?
    * Does the advertised count still reach past this page's offset? If so, an empty page or
      a missing Next link is a contradiction, not the end of the results.
    * Does this response agree with itself - the count reaching at least as far as the rows it
      returned, and a Next link only where the count continues past them?
    * If there is a Next link, does it lead to the following page?

    Counts are read per response: the source is live, so the advertised total legitimately
    moves between requests and is never required to stay constant across a run.
    """
    page = int(page)
    if page < 1:
        raise ValueError("page numbers start at 1")
    offset = (page - 1) * PAGE_SIZE
    total = parsed.total_count

    if total is None and require_total:
        raise ParseError("results page did not advertise a total count")

    if record_type:
        wanted = squash(record_type).upper()
        for row in parsed.rows:
            if safe_record_type(row.get("record_type")) != wanted:
                raise ParseError("filtered results contain a record type that was not requested")

    if parsed.active_page is not None and parsed.active_page != page:
        raise ParseError("results page number does not match the requested page")

    if parsed.rows:
        if len(parsed.rows) > PAGE_SIZE:
            raise ParseError("results page returned more rows than the verified page size")
        reached = offset + len(parsed.rows)
        if total is not None and total < reached:
            # The rows themselves outrun the count this very response advertised.
            raise ParseError("results page returned more rows than its own advertised count")
        if parsed.has_next:
            if len(parsed.rows) != PAGE_SIZE:
                raise ParseError("a page offering a next page returned a short row set")
            if parsed.next_page != page + 1:
                raise ParseError("pagination next link does not lead to the following page")
            if total is not None and total <= reached:
                raise ParseError("a next page is offered although the advertised count ends here")
        elif total is not None and total > reached:
            raise ParseError("no next page although the advertised count continues past this page")
    else:
        if parsed.has_next:
            raise ParseError("a page with no rows still offers a next page")
        if total is not None and total > offset:
            raise ParseError("no rows although the advertised count still covers this page")


def build_url(page: int, record_type: Optional[str] = None, sortdir: Optional[str] = None) -> str:
    """Full filter set is repeated on every request rather than relying on server state."""
    direction = normalize_sortdir(sortdir)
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
        ("sortdir", direction),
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
    record_type = safe_record_type(row.get("record_type"))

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


def query_signature(record_type: Optional[str], sortdir: Optional[str] = None) -> Dict[str, Any]:
    """Traversal order is part of the run identity.

    Page 4,000 of an ascending traversal and page 4,000 of a descending one are different
    parts of the archive, so resuming one as the other would leave an unreported hole. The
    signature carries the direction, which makes that a rejected ResumeMismatch instead.
    """
    return {
        "source": CPD_SOURCE_ID,
        "endpoint": RESULTS_URL,
        "record_type": record_type or "",
        "sort": "TOW_DATE",
        "sortdir": normalize_sortdir(sortdir),
        "page_size": PAGE_SIZE,
    }


def advance_frontier(
    previous: Optional[str], dates: Sequence[Optional[str]], sortdir: str
) -> Optional[str]:
    """How far into the archive this run has got, in the direction it is travelling.

    An ascending traversal's frontier is the newest accepted event date it has committed; a
    descending one's is the oldest. It only ever moves forward: a page whose rows sit behind
    the frontier - the source reordering under a live traversal, a stray earlier date - leaves
    it where it was, so the published "collected up to" never walks backwards.

    Rows with no accepted date are ignored, which includes tow dates rejected as future: those
    are not evidence that the traversal reached that year.
    """
    accepted = [value for value in dates if value]
    if not accepted:
        return previous
    edge = max(accepted) if sortdir == "ASC" else min(accepted)
    if previous is None:
        return edge
    if sortdir == "ASC":
        return max(previous, edge)
    return min(previous, edge)


def dated_row_count(rows: Sequence[Dict[str, Optional[str]]]) -> int:
    """How many rows carry a tow date at all, before any judgement about that date.

    Counted from the raw column rather than from the normalized record so that a date rejected
    as future still counts as dated. The number exists to find the source's own boundary
    between its dated rows and its undated tail, and a future date is on the dated side of it.
    """
    return sum(1 for row in rows if squash(row.get("tow_date")))


def import_cpd(
    conn,
    client: HttpClient,
    max_pages: Optional[int] = DEFAULT_MAX_PAGES,
    record_type: Optional[str] = None,
    refresh: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
    log: Callable[[str], None] = print,
    sortdir: Optional[str] = None,
) -> Dict[str, Any]:
    """Bounded page-budgeted collection.

    Offset pagination over changing operational results cannot produce a consistent snapshot,
    so a resume re-fetches the last committed page and the result is never described as a
    complete archive.
    """
    salt = ensure_salt(conn)
    # One date for the whole run, so a run spanning local midnight classifies consistently.
    today = chicago_today()
    direction = normalize_sortdir(sortdir)
    signature = query_signature(record_type, direction)
    run: Run = resume_or_start_run(
        conn,
        CPD_SOURCE_ID,
        signature,
        page_budget=max_pages,
        refresh=refresh,
    )
    # Replay the last committed page: offsets shift between requests, so the overlap is
    # deliberate. Residual skips remain possible and are reported, not hidden.
    committed_page = int(run.cursor.get("committed_page", 0) or 0)
    page = committed_page or 1
    # The one page this invocation refetches on purpose. Its rows are re-served because this
    # collector asked for them again, not because the source shifted, so they are kept out of
    # the repeat counters. Only the first iteration can be this page; later pages are higher.
    replay_page = committed_page or None
    # Private cursor state, carried across pages and across invocations. A cursor written
    # before these keys existed holds only committed_page; the rest are established from the
    # next page this run commits, and counted_from_page records where that was.
    frontier = run.cursor.get("frontier_date")
    frontier = frontier if isinstance(frontier, str) else None
    repeats = int(run.cursor.get("repeats") or 0)
    already_held = int(run.cursor.get("already_held") or 0)
    counted_from = run.cursor.get("counted_from_page")
    # Established by the resume itself: the stretches in which another scope's pass, and not
    # this run, was the collector writing. Carried through every checkpoint this run stores,
    # and left out while there are none, so an uninterrupted traversal's cursor keeps exactly
    # the shape it has always had.
    dormant_gaps = run.dormant_gaps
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

            response = client.get(build_url(page, record_type, direction))
            try:
                parsed = parse_results(response.body)
            except TransientSourceFault:
                # On the first page of a run that has never seen a row, "No Results Found" is
                # the honest answer to a search matching nothing, so the run is complete and
                # empty. Any deeper page was reached by following a Next link from the page
                # before it, so the same answer there contradicts that link and is the source
                # faulting. Resumed runs carry rows_seen > 0 and so are never read as empty.
                if page == 1 and run.rows_seen == 0:
                    status, reason = "complete", "no_results"
                    break
                raise
            # Context check before any record is built or committed: a page that contradicts
            # the request fails here, so the checkpoint never advances past it.
            validate_page(parsed, page, record_type)
            if total_count is None:
                total_count = parsed.total_count
            if not parsed.rows:
                # Reachable only once the advertised count no longer reaches this offset.
                status, reason = "complete", "traversal_complete"
                break

            records = [to_record(row, today) for row in parsed.rows]
            replayed = page == replay_page
            page_frontier = advance_frontier(
                frontier, [record.occurred_date for record in records], direction
            )
            dated = dated_row_count(parsed.rows)

            def page_cursor(
                census, page=page, replayed=replayed, reached=page_frontier, dated=dated
            ):
                # Built inside the page transaction from the census taken before the upsert,
                # so the counters and the rows they describe commit together or not at all.
                checkpoint = {
                    "committed_page": page,
                    "frontier_date": reached,
                    "last_page_rows": len(records),
                    "last_page_dated_rows": dated,
                    "repeats": repeats if replayed else repeats + census.repeats,
                    "already_held": already_held if replayed else already_held + census.already_held,
                    # A legacy cursor upgraded on its replayed page counts from the first
                    # forward page instead, since the replay itself is never counted.
                    "counted_from_page": counted_from
                    if counted_from is not None
                    else (page + 1 if replayed else page),
                }
                if dormant_gaps:
                    checkpoint["dormant_gaps"] = dormant_gaps
                return checkpoint

            commit_page(conn, run, records, salt, False, page_cursor, public_id)
            pages += 1
            written = run.cursor  # the checkpoint commit_page actually stored
            if replayed:
                log("[cpd] replayed page {} ({} rows)".format(page, len(records)))
            else:
                log(
                    "[cpd] committed page {} ({} rows, {} repeats, {} already held)".format(
                        page,
                        len(records),
                        int(written["repeats"]) - repeats,
                        int(written["already_held"]) - already_held,
                    )
                )
            frontier = written["frontier_date"]
            repeats = int(written["repeats"])
            already_held = int(written["already_held"])
            counted_from = written["counted_from_page"]

            if not parsed.has_next:
                status, reason = "complete", "traversal_complete"
                break
            page += 1
    except TransientSourceFault:
        # Distinct from schema_changed so an operator can tell "wait and retry" apart from
        # "the page contract moved". Must precede ParseError: this is a subclass of it.
        finish_run(conn, run, "failed", "source_fault")
        raise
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
        "sortdir": direction,
    }
