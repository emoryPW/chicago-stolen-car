"""Targeted re-read of the Find My Car tow dates a rebuild cost the blank traversal.

Offset paging over a date-only sort loses rows whenever the source reorders a date group
under the traversal. docs/SOURCES.md (2026-09-25) establishes the mechanism: the listing is
rebuilt about every 30 minutes, near :27-:28 and :57-:58, each rebuild reorders the rows that
share a tow date, and between rebuilds the order holds. A date read entirely inside one
stable period is therefore served in full; a date read across a rebuild is served partly
twice and partly never.

This module re-reads whole date groups inside one such period:

* **Which dates.** ``candidate_dates`` derives them from the coverage run's own timestamps: a
  date whose read span contains a rebuild instant is a candidate. It is a pure function of
  that run and the events table, so the derivation is tested without a network.
* **When to read.** The band constants below schedule every request this tool makes - the
  locating search as much as the group read, because a request inside a band can be answered
  with the source's own error page and that fault ends the invocation. The guard that makes
  the result trustworthy is the verification, so a rebuild that drifts costs time, never rows.
* **What is claimed.** A group is ``verified`` only when an immediate re-read returns the
  same row identities in the same order *and* no rebuild instant fell inside the read.
  Anything less is recorded as ``unverified``: the rows are kept, because they are genuine
  source rows, and only the completeness claim is withheld.

* **Past the frontier.** ``--recent`` reads, the same way, the dated rows the traversal never
  reached. The traversal pauses at the source's dated boundary - the first page with no dated
  row, found from the latest blank ascending run's last committed page - and every tow dated
  since is listed ahead of the undated tail, where resuming it never reads. The frontier comes
  from that run, so ``--recent`` needs one whose last committed page is all undated and is
  refused otherwise. Rows read this way carry no map position until a geocode pass.

Runs of this tool are private bookkeeping. Their query signature carries ``"mode":
"recheck"``, which ``db.signature_scope`` maps to a reserved scope, so a recheck run is never
taken for the blank ascending traversal whose cursor a multi-day crawl depends on, and the
API never reports one as a coverage or latest run.

Only dates, page numbers and counts are logged or stored - never a VIN, plate, RD number,
inventory number, row key, public id or any of the source's own HTML.
"""

from __future__ import annotations

import calendar
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import CPD_SOURCE_ID, cpd, crimes
from .budget import BudgetExceeded
from .crimes import chicago_today
from .db import (
    RECHECK_MODE,
    EventRecord,
    Run,
    ensure_salt,
    finish_run,
    parse_dormant_gaps,
    signature_scope,
    start_run,
    utcnow,
    written_by_this_run,
)
from .http_client import AccessDenied, HttpClient, RequestFailed
from .normalize import ParseError, parse_cpd_date

# The recheck only ever re-reads the blank ascending listing: the traversal it repairs is the
# blank ascending one, and a different filter or order is a different result set.
SORTDIR = "ASC"

# Where an undated row sorts. The source lists its undated rows after every dated one in
# ascending order, so a sentinel above every real date is the same comparison.
UNDATED = "9999-12-31"

# The source's rebuild band, as seconds within each 30-minute cycle.
#
# Evidence, from docs/SOURCES.md (2026-09-25). Of the 151 collection chunks that failed with
# exit 5, seventy fell in four clock minutes - :27 twenty, :28 eleven, :57 twenty-five, :58
# fourteen - while every other minute holds one to five. The live probe of 2026-09-25 then
# read eleven dates, each inside one period: the five whose crawl span met a band were missing
# 158 of their 852 rows (19%), the three short and three control dates were missing none, and
# every read returned its first page in the same order.
#
# Chicago's offset from UTC is a whole number of hours, so these clock minutes are the same in
# either zone and epoch seconds can be tested directly.
#
# These constants only schedule reads. What makes a completeness claim true is the
# verification in ``_Reader.verify``, so if the rebuild ever moves, the tool waits in the
# wrong place, fails its verification and re-reads - it does not quietly claim a torn group.
REBUILD_PERIOD_SECONDS = 1800
BAND_START_SECOND = 1590  # :26:30 and :56:30
BAND_SECONDS = 300  # through :31:30 and :01:30
CLEAR_SECONDS = REBUILD_PERIOD_SECONDS - BAND_SECONDS

# A group has to be read between two rebuilds, so a read whose estimate does not fit inside
# the clear stretch can never be scheduled safely and is refused instead of attempted.
MAX_READ_SECONDS = float(CLEAR_SECONDS)

# And a bound on the group itself, so no loop here depends on the source ending one. The
# densest tow dates of 2025-26 run to a few hundred rows across every record type, so 200
# pages - 4,000 rows - is far past any real group and still a number.
MAX_GROUP_PAGES = 200

# How long a request is assumed to take before this invocation has measured one. The 2026-09-25
# probe averaged about six seconds a request (186 requests in 18.6 minutes), so fifteen seconds
# is a deliberately pessimistic seed rather than a measurement: an estimate that runs short
# schedules a read into a rebuild. Every later estimate uses the moving average of what this
# client actually saw.
SEED_REQUEST_SECONDS = 15.0
REQUEST_SAMPLE = 5
# The step-back search, the page before the group that the verification re-reads and the page
# past the end of the group are not in the row count, and an estimate that runs short is an
# estimate that schedules a read into a rebuild. The locating search is not in it either: it
# runs before the group read's wait, so it is scheduled in a window of its own; see
# ``locate_estimate``.
READ_MARGIN_PAGES = 4
VERIFY_REQUESTS = 2
ESTIMATE_MARGIN = 1.25

# The located page is a hint built from rows this database holds, and the source holds rows it
# does not (and the reverse), so the search has to be able to move. Sixteen probes is far more
# than the handful the live probe needed, and it is still a bound.
MAX_LOCATE_PROBES = 16
# How many of those probes may land on a page the source will not render before the search
# gives up on the date the way it used to give up on the first one. A probe is a guess at
# where the date lives and usually lands on an unrelated earlier one, so a page it cannot read
# says nothing about the date being looked for; but each such probe costs the client's bounded
# retries, a neighbour read and a 60 s wait, so a stretch of broken pages would otherwise turn
# one locate into many minutes of them.
MAX_UNREADABLE_PROBES = 2
# A group whose first page still begins on the date after this many steps back is not being
# located, it is being chased; the search restarts once and then gives up on the date.
MAX_BACKSTEPS = 3

DEFAULT_MAX_ATTEMPTS = 3
# The source throttles a sustained client into stalling, so a run of request failures is
# answered with a fresh client and a pause rather than with more attempts on the same one.
FAILED_DATE_BACKOFF_SECONDS = 60.0
MAX_CONSECUTIVE_FAILED_DATES = 3
# Waiting out a rebuild takes minutes, and an operator's stop request must not wait with it.
STOP_CHECK_SECONDS = 10.0

STATUS_VERIFIED = "verified"
STATUS_UNVERIFIED = "unverified"
STATUS_UNLOCATED = "unlocated"
STATUS_TOO_LARGE = "too_large"
STATUS_UNREADABLE = "unreadable"
STATUS_FAILED = "failed"
NON_VERIFIED_STATUSES = (
    STATUS_UNVERIFIED, STATUS_UNLOCATED, STATUS_TOO_LARGE, STATUS_UNREADABLE, STATUS_FAILED,
)
# The statuses that are a verdict on the date itself; a failed run is not one.
DATE_VERDICT_STATUSES = (STATUS_UNVERIFIED, STATUS_UNLOCATED, STATUS_TOO_LARGE, STATUS_UNREADABLE)


def _is_completed_verdict(date_str: Any, record: Any) -> bool:
    """Whether a stored date record is a non-interrupted completed verdict for a valid calendar date."""
    if not isinstance(date_str, str) or not isinstance(record, dict):
        return False
    if record.get("interrupted"):
        return False
    # Decided by the text alone (``is_iso_date``), with nothing converted and nothing caught: a failure
    # converting a date that is one is no property of the record and propagates to the caller's boundary,
    # never a verdict dropped as if the date were malformed.
    if not is_iso_date(date_str):
        return False
    status = record.get("status")
    return status == STATUS_VERIFIED or status in DATE_VERDICT_STATUSES


# Run reasons. The first three are the shared vocabulary the API publishes; the last is
# private to this tool and, like any unlisted code, would publish as null - and a recheck run
# is left out of the public ledger entirely, so it never reaches that surface at all.
REASON_COMPLETE = "traversal_complete"
REASON_NOTHING_TO_DO = "no_results"
REASON_INTERRUPTED = "interrupted"
REASON_UNVERIFIED = "dates_unverified"

# How long a tow date goes on gaining rows after the day itself is not measured yet. The blank
# traversal read 2026-09-23 to 09-25 one to four days after them, inside the one clear stretch of
# 07:31:30-07:56:30Z on 2026-09-27 (measured 2026-09-29 from this database), so what a re-read of those dates adds is rows the source
# listed since, not rows a rebuild cost; the first --recent run measures it. Until then seven
# days is a judgement, not a measurement.
DEFAULT_RECENT_LOOKBACK_DAYS = 7
# Past the frontier the held count says nothing about a date's size, and an estimate that runs
# short schedules a read into a rebuild, so a refresh sizes each read from at least the largest
# date this database holds in this many days before the refresh's first date. A fortnight
# undersized the dates it exists for (measured 2026-09-29 from this database: a 14-day ceiling of
# 380 against dates of 404 and 484 rows),
# so the window is a quarter of a year: the ceiling over it is the largest date this database has
# seen lately, not the largest of a quiet fortnight.
FLOOR_SAMPLE_DAYS = 90
# A date past the frontier that has ended without a verification in this many distinct recheck
# runs, and is older than the lookback, is no longer offered by --recent: every later refresh
# would otherwise pay for it again, and its cost grows with every day. Three is a judgement, not
# a measurement. ``--dates`` still reads it.
RECENT_RETIRE_AFTER_ATTEMPTS = 3


class NoCoverageRun(RuntimeError):
    """No blank ascending traversal to derive dates from, so there is nothing to repair."""


class UnreadablePage(RuntimeError):
    """A results page the source would not render, twice over.

    A page cannot be stepped over inside a date group: the rows on it are exactly the rows
    this tool exists to recover, and a group read with a hole in it proves nothing about the
    date. The date is given up on instead, and reported.

    A locating probe is the other case entirely: the page it could not read is wherever its
    hint pointed, usually an unrelated earlier date, so ``locate`` absorbs a bounded number of
    these and carries on from another page rather than letting one decide the date.
    """


class _StopRequested(Exception):
    """A stop seen inside a locating search, which has no other way to report one.

    ``locate`` returns None for a date it searched for and could not bracket; a stop is a date
    it stopped searching for, which is not the same outcome and must not be recorded as one.
    ``_read_date`` catches this at both of its locate calls and answers it through
    ``stopped_waiting``, exactly as it answers a stop in any other wait.
    """


def in_band(instant: float) -> bool:
    """Whether this instant falls in a rebuild band."""
    return (int(instant) - BAND_START_SECOND) % REBUILD_PERIOD_SECONDS < BAND_SECONDS


def band_in_span(start: float, end: float) -> bool:
    """Whether any rebuild instant falls in the closed span [start, end], in epoch seconds.

    Both the wrap at :56:30-:01:30 and a span longer than one cycle are handled by measuring
    the start's position in the cycle rather than by walking the span a second at a time.
    """
    if end < start:
        return False
    if in_band(start):
        return True
    # Clear at the start, so the next band opens one full cycle on from the last one.
    offset = (int(start) - BAND_START_SECOND) % REBUILD_PERIOD_SECONDS
    return REBUILD_PERIOD_SECONDS - offset <= int(end) - int(start)


def seconds_until_clear(now: float, need: float) -> float:
    """How long to wait so that a read of ``need`` seconds starting then meets no rebuild.

    Zero when the read already fits in what is left of this clear window. A read as long as
    the clear window itself never fits anywhere, which is why ``_read_date`` refuses a group
    read that long before anything waits for it, and why ``wait_for_clear_window`` gives a
    locate that long the opening of the next window instead.
    """
    position = (int(now) - BAND_START_SECOND - BAND_SECONDS) % REBUILD_PERIOD_SECONDS
    if position + int(need) < CLEAR_SECONDS:
        return 0.0
    return float(REBUILD_PERIOD_SECONDS - position)


def epoch_seconds(timestamp: str) -> int:
    """Epoch seconds for a stored 'YYYY-MM-DDTHH:MM:SSZ' instant.

    These are fixed-width UTC instants written by ``db.utcnow``. They are parsed here rather
    than compared against SQLite's ``datetime()``, which renders a space where these carry a
    'T' and would therefore match everything bearing today's date.
    """
    return calendar.timegm(time.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ"))


def group_continues(read: "ReadPage", date: str) -> bool:
    """Whether a date's rows can run past this page.

    A page whose last row is dated after the date, a short page and a page offering no next
    page are the three ways a date group ends. Anything else may continue, so the read does.
    """
    return bool(
        read.has_next
        and read.records
        and read.last_date <= date
        and len(read.records) == cpd.PAGE_SIZE
    )


def unabsorbed_page(
    page: int, low: int, high: Optional[int], absorbed: Dict[int, float]
) -> Optional[int]:
    """The page nearest ``page`` inside the bracket that this search has not already failed on.

    The later of two equally near pages wins, so a search carrying on from a page it could not
    read prefers the neighbour ``read_page`` has just seen render. None when no page between
    the two bounds is left unread, which is the caller's cue to hand the upper bound to the
    group read rather than pay for a broken page a second time.
    """
    reach = high - low if high is not None else len(absorbed) + 2
    for distance in range(max(1, reach)):
        for candidate in (page + distance, page - distance):
            if low < candidate and (high is None or candidate < high):
                if candidate not in absorbed:
                    return candidate
    return None


def describe_statuses(statuses: Sequence[Optional[int]]) -> str:
    """What a bounded run of attempts answered, in order, for a log line.

    An attempt that reached no response at all - a timeout, a reset connection, a DNS failure
    - has no status, and naming it keeps a run of silences from reading as a run of 500s.
    Empty for a failure carrying no attempts, so the caller can leave the whole clause out
    rather than log an empty pair of brackets. Statuses only: never the source's own error
    text, and never the URL.
    """
    return ", ".join("no response" if status is None else str(status) for status in statuses)


def request_estimate(requests: int, durations: Sequence[float]) -> float:
    """Seconds this client is expected to spend on that many requests, margin included."""
    sample = list(durations)[-REQUEST_SAMPLE:] or [SEED_REQUEST_SECONDS]
    return requests * (sum(sample) / len(sample)) * ESTIMATE_MARGIN


def read_estimate(held: int, durations: Sequence[float]) -> float:
    """Seconds a date group is expected to take, from what this client has actually seen."""
    return request_estimate(
        held // cpd.PAGE_SIZE + READ_MARGIN_PAGES + VERIFY_REQUESTS, durations
    )


def locate_estimate(durations: Sequence[float]) -> float:
    """Seconds a locating search is expected to take, sized at the bound it cannot exceed.

    A locate is scheduled exactly as a group read is, because a probe that lands in a band can
    be answered with the source's own error page and that fault ends the whole invocation, not
    just the date. It is sized at the full ``MAX_LOCATE_PROBES`` rather than at the handful of
    probes a locate really needs, because the bound is the only number a search cannot exceed
    and an estimate that runs short is an estimate that schedules a request into a rebuild.
    That costs 16 * 15 * 1.25 = 300 s of the 1500 s clear window at the pessimistic seed, and
    about 120 s at the six seconds a request the 2026-09-25 probe measured: a fifth of a
    window occasionally spent waiting, against an invocation that exits on a rebuild page.
    """
    return request_estimate(MAX_LOCATE_PROBES, durations)


def recheck_signature() -> Dict[str, Any]:
    """This tool's private run signature: the blank ascending query, marked as a recheck.

    The requests really are the blank ascending ones - same endpoint, same sort, same page
    size - so the signature says so. The added ``mode`` is what keeps the runs apart:
    ``db.signature_scope`` maps it to a reserved scope no record type can spell, so the blank
    traversal goes on resuming its own cursor and the API publishes no recheck run.
    """
    signature = cpd.query_signature("", SORTDIR)
    signature["mode"] = RECHECK_MODE
    return signature


def is_recheck_signature(signature: Any) -> bool:
    return isinstance(signature, dict) and signature.get("mode") == RECHECK_MODE


def is_recheck_run(row) -> bool:
    """Whether a stored run row is one of this tool's own.

    A run whose signature cannot be read is not one. An unreadable signature counts as the
    broad scope everywhere else, and reading it as a recheck here would quietly drop a real
    run out of the ledger that reports coverage.
    """
    return is_recheck_signature(_json_object(row["query_signature"]))


def is_coverage_signature(signature: Any) -> bool:
    """Whether a stored signature is the blank ascending traversal this tool repairs."""
    return (
        isinstance(signature, dict)
        and not is_recheck_signature(signature)
        and signature_scope(signature) == ""
        and signature.get("sortdir") == SORTDIR
    )


class _OversizedInteger(Exception):
    """An integer in a stored JSON text with more digits than this interpreter converts (text, not a failure)."""


def _bounded_int(text: str) -> int:
    """``json``'s integer hook: the digit count is checked on the text before ``int`` converts it.

    Python 3.11+ refuses to convert an integer of more than ``sys.get_int_max_str_digits()`` digits
    (ValueError). That is a property of the text, so it is decided here from the text first, and the
    conversion of an integer that passed cannot fail for the text's sake: anything it raises propagates.
    """
    limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
    if limit and len(text.lstrip("-")) > limit:
        raise _OversizedInteger(text[:16])
    return int(text)


def _json_object(text: Any) -> Optional[Dict[str, Any]]:
    """A stored JSON column as a dict, or None when it is absent or unreadable.

    A run whose signature cannot be read cannot be shown to be the coverage run, so it is
    passed over here rather than halting the derivation, exactly as ``traverse.run_state``
    passes over a run it cannot identify.

    Unreadable is decided by the text alone: bytes that are not text in the encoding ``json`` detects,
    what the decoder reports as invalid JSON (``json.JSONDecodeError``), or an integer longer than the
    interpreter converts (checked on the text by ``_bounded_int``). Nothing else is caught: any other
    exception while a readable text is decoded is no property of the text and propagates (to the
    refresh's planning or readback boundary), never a coverage run, a cursor or a signature read as
    absent. A value that is not text raises TypeError, as ``json.loads`` always did here.
    """
    if not text:
        return None
    if isinstance(text, (bytes, bytearray)):
        try:
            text = bytes(text).decode(json.detect_encoding(text), "surrogatepass")
        except UnicodeDecodeError:
            # Narrowed: bytes that are not text (what ``json.loads`` raises for them, decided by the bytes).
            return None
    if not isinstance(text, str):
        raise TypeError("the JSON object must be str, bytes or bytearray, not {}".format(type(text).__name__))
    try:
        parsed = json.loads(text, parse_int=_bounded_int)
    except (json.JSONDecodeError, _OversizedInteger):
        # Narrowed: the decoder's own verdict that the text is not JSON, and an integer the text makes too
        # long to convert. A plain ValueError (or anything else) from inside the decoder propagates.
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_date_results(value: Any) -> Dict[str, Dict[str, Any]]:
    """The per-date record from a stored recheck cursor, ignoring anything not shaped like one.

    Read the way ``db.parse_dormant_gaps`` and ``cpd.parse_skipped_pages`` read theirs: a
    malformed private record makes a date look unread, which costs one re-read, and is not
    worth failing an invocation over.
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not isinstance(value, dict):
        return results
    for date, record in value.items():
        if isinstance(date, str) and isinstance(record, dict):
            results[date] = record
    return results


def load_run(row) -> Run:
    """A stored run row as the ``Run`` the census and the gap rules already understand.

    A run that is not ``running`` is dormant right now, in a stretch that begins at its last
    heartbeat and that no resume has closed, so no cursor holds it. It is carried as
    ``dormant_since`` rather than as a gap for exactly that reason: it has no end yet. A run
    still marked ``running`` is left without one, because a collector may be advancing it as
    this reads - the plan path derives dates without the source lock - and its rows really
    are its own.
    """
    cursor = _json_object(row["cursor"]) or {}
    return Run(
        id=row["id"],
        source_id=row["source_id"],
        query_signature=_json_object(row["query_signature"]) or {},
        cursor=cursor,
        pages_committed=int(row["pages_committed"] or 0),
        rows_seen=int(row["rows_seen"] or 0),
        rows_written=int(row["rows_written"] or 0),
        started_at=row["started_at"],
        dormant_gaps=parse_dormant_gaps(cursor.get("dormant_gaps")),
        dormant_since=None if row["status"] == "running" else row["heartbeat_at"],
    )


def coverage_run(conn, run_id: Optional[str] = None) -> Run:
    """The traversal whose losses this recheck repairs.

    By default the source's latest blank ascending run, which is the only pass that describes
    every record type. A run named explicitly has to be one of those too: deriving dates from
    a typed pass or from an earlier recheck would name dates neither of them lost.
    """
    if run_id:
        row = conn.execute(
            "SELECT * FROM import_runs WHERE source_id = ? AND id = ?", (CPD_SOURCE_ID, run_id)
        ).fetchone()
        if row is None:
            raise NoCoverageRun("this database holds no Find My Car run with that id")
        if not is_coverage_signature(_json_object(row["query_signature"])):
            raise NoCoverageRun(
                "that run is not the blank ascending traversal, so the dates it passed are "
                "not the dates a rebuild cost this collection"
            )
        return load_run(row)
    for row in conn.execute(
        "SELECT * FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC",
        (CPD_SOURCE_ID,),
    ):
        if is_coverage_signature(_json_object(row["query_signature"])):
            return load_run(row)
    raise NoCoverageRun(
        "this database holds no blank ascending Find My Car run to derive dates from"
    )


def coverage_first_seen(conn, run: Run) -> List[Tuple[str, str]]:
    """Each tow date this run first wrote, with the instant it first wrote one of its rows.

    Ascending by date, which is the order an ascending traversal met them in. Rows written
    while the run lay dormant belong to whatever pass was collecting then - a typed pass, or
    an earlier recheck - so ``written_by_this_run`` and not a bare timestamp comparison
    decides, exactly as the page census decides it. That includes the stretch a stopped run
    is dormant in at this moment, which ``load_run`` carries as ``dormant_since``: a recheck
    reading a paused traversal is itself running in that stretch.
    """
    if not run.started_at:
        # Only a run row written before that column existed can land here, and nothing can be
        # said about which of its rows it wrote first.
        return []
    first_seen: Dict[str, str] = {}
    for row in conn.execute(
        "SELECT occurred_date, first_seen_at FROM events "
        "WHERE source_id = ? AND occurred_date IS NOT NULL AND first_seen_at >= ?",
        (CPD_SOURCE_ID, run.started_at),
    ):
        seen = row["first_seen_at"]
        if not written_by_this_run(run, seen):
            continue
        known = first_seen.get(row["occurred_date"])
        if known is None or seen < known:
            first_seen[row["occurred_date"]] = seen
    return sorted(first_seen.items())


def candidate_dates(
    first_seen: Sequence[Tuple[str, str]],
    frontier_date: Optional[str] = None,
    verified: Sequence[str] = (),
    limit: Optional[int] = None,
) -> List[str]:
    """Dates whose read spanned a rebuild, oldest first.

    A date's span runs from the moment the run first wrote a row of that date to the moment it
    first wrote a row of the next date it reached: that is the stretch in which the date's
    pages were being read, and a rebuild inside it reordered the group mid-read. The last date
    has no successor and so no closed span, which is also why a run with no recorded frontier
    simply drops its newest date.

    Only dates the traversal has passed are offered. The frontier date itself may be half
    read, so re-reading it now would only have to be done again.
    """
    already = set(verified)
    dates: List[str] = []
    for index in range(len(first_seen) - 1):
        date, started = first_seen[index]
        if frontier_date is not None and date >= frontier_date:
            continue
        if date in already:
            continue
        if band_in_span(epoch_seconds(started), epoch_seconds(first_seen[index + 1][1])):
            dates.append(date)
    return dates[:limit] if limit else dates


def verified_dates(conn) -> Set[str]:
    """Dates an earlier recheck run read and verified, which --auto need not read again.

    Only a verified date is skipped. An unverified, unreadable, unlocated or too-large date
    was not shown to be complete, so it stays a candidate until a read proves it.
    """
    done: Set[str] = set()
    for row in conn.execute(
        "SELECT cursor, query_signature FROM import_runs WHERE source_id = ?", (CPD_SOURCE_ID,)
    ):
        if not is_recheck_signature(_json_object(row["query_signature"])):
            continue
        cursor = _json_object(row["cursor"]) or {}
        for date, record in parse_date_results(cursor.get("dates")).items():
            if _is_completed_verdict(date, record) and record.get("status") == STATUS_VERIFIED:
                done.add(date)
    return done


_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def is_iso_date(value: Any) -> bool:
    """Whether ``value`` is the 'YYYY-MM-DD' text of a real calendar date, decided by the text alone.

    The fixed shape every writer here produces, then arithmetic on the fields (the year 0, month 13 and
    a day past its month are refused, as ``day_number`` refuses them). Nothing is converted and nothing
    caught, so a caller that has validated a date this way converts it with ``day_number`` outside any
    handler: a failure there is no property of the text and propagates instead of making a verified
    date look malformed.
    """
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        return False
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    return year >= 1 and 1 <= month <= 12 and 1 <= day <= calendar.monthrange(year, month)[1]


def day_number(iso: str) -> int:
    """Whole days since 1970-01-01 for a 'YYYY-MM-DD' date. ValueError if it is not one."""
    return calendar.timegm(time.strptime(iso, "%Y-%m-%d")) // 86400


def day_iso(number: int) -> str:
    """The 'YYYY-MM-DD' date ``number`` whole days after 1970-01-01 (zero-padded: glibc's ``%Y`` is not)."""
    moment = time.gmtime(number * 86400)
    return "{:04d}-{:02d}-{:02d}".format(moment.tm_year, moment.tm_mon, moment.tm_mday)


def chicago_day(timestamp: str) -> str:
    """The Chicago calendar date a stored 'YYYY-MM-DDTHH:MM:SSZ' instant fell on."""
    moment = datetime.fromtimestamp(epoch_seconds(timestamp), timezone.utc)
    return crimes.chicago_today(moment).isoformat()


_STORED_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _is_stored_instant(value: Any) -> bool:
    """Whether a stored start is the canonical 'YYYY-MM-DDTHH:MM:SSZ' instant ``db.utcnow`` writes.

    Decided by the text alone, before anything converts it: the fixed shape, then every field in range by
    arithmetic (month 13, a day past its month, the year 0 and second 60 are refused, as ``datetime.strptime``
    refuses them and ``time.strptime`` would roll some over). Nothing that can fail for another reason
    decides it, so a failure is never read as a malformed start.
    """
    if not isinstance(value, str) or not _STORED_INSTANT.fullmatch(value):
        return False
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    hour, minute, second = int(value[11:13]), int(value[14:16]), int(value[17:19])
    return (
        year >= 1
        and 1 <= month <= 12
        and 1 <= day <= calendar.monthrange(year, month)[1]
        and hour <= 23
        and minute <= 59
        and second <= 59
    )


def _recheck_records(conn):
    """Every stored recheck run's per-date records, oldest run first, as (read_on, records).

    ``read_on`` is the Chicago day number the run started on, or None when its start is not a stored
    instant (``_is_stored_instant``). A run starts before it reads, so a date counted from it errs
    towards reading again. Malformed anything is passed over: it makes a date look unread, which costs
    one re-read. Whether a start is malformed is decided by its text before it is converted, so a
    failure converting a start that is a stored instant is no property of the ledger: it propagates to
    the caller (the refresh planner's gate) instead of making a settled date look unread.
    """
    runs = []
    for row in conn.execute(
        "SELECT started_at, cursor, query_signature FROM import_runs "
        "WHERE source_id = ? ORDER BY started_at, rowid",
        (CPD_SOURCE_ID,),
    ):
        if not is_recheck_signature(_json_object(row["query_signature"])):
            continue
        started = row["started_at"]
        read_on = day_number(chicago_day(started)) if _is_stored_instant(started) else None
        cursor = _json_object(row["cursor"]) or {}
        runs.append((read_on, parse_date_results(cursor.get("dates"))))
    return runs


def settled_dates(conn, lookback: int) -> Set[str]:
    """Dates a recheck verified once they were at least ``lookback`` days old.

    Past the frontier a verified read is a whole read of what the source listed then, and a
    date goes on gaining rows after its own day, so verified alone does not finish one. The
    run's start stands for when its reads were made; a run starts before it reads, so this
    errs towards reading a date again.
    """
    done: Set[str] = set()
    for read_on, records in _recheck_records(conn):
        if read_on is None:
            continue
        for date, record in records.items():
            # ``_is_completed_verdict`` has validated the date's text (``is_iso_date``), so converting it cannot
            # fail on the text: a failure here is no property of the record and propagates.
            if not _is_completed_verdict(date, record) or record.get("status") != STATUS_VERIFIED:
                continue
            if read_on - day_number(date) >= lookback:
                done.add(date)
    return done


def unverified_attempts(conn) -> Dict[str, int]:
    """Per date, the distinct recheck runs that ended it with a verdict short of verified.

    Only a verdict on the date counts: unverified, unlocated, too large or unreadable. A
    ``failed`` run is a transient outcome (bounded retries exhausted by an outage or throttling)
    and says nothing about the date, so it neither adds to the count nor resets it; a few bad
    runs must not retire healthy dates. A run counts once however many times it tried the date.
    A verified read starts the count again, because a date that has since been shown complete is
    not a date being given up on.
    A record with no status says nothing about the date (a stop before its first read removes
    one), so it counts as neither.
    """
    counts: Dict[str, int] = {}
    for _, records in _recheck_records(conn):
        for date, record in records.items():
            if not _is_completed_verdict(date, record):
                continue
            status = record.get("status")
            if status == STATUS_VERIFIED:
                counts[date] = 0
            elif status in DATE_VERDICT_STATUSES:
                counts[date] = counts.get(date, 0) + 1
    return counts


def recent_dates(
    frontier: str, today: str, settled: Set[str], lookback: int,
    retired: Optional[Set[str]] = None,
) -> List[str]:
    """The dates a refresh past the coverage run's frontier reads, oldest first.

    Every date from the frontier through today that no recheck has settled, and every date of
    the last ``lookback`` days whether or not one has. The first are the dated rows the
    traversal stopped short of: it paused where the source stops dating its rows, and each tow
    dated since is listed ahead of that page, where resuming it never reads. The second are
    rows listed late on dates already read. A refresh that lapses reads every unsettled date
    since, so no date past the frontier goes unread for being old - except a ``retired`` one,
    which is older than the lookback by definition and left to ``--dates``.
    """
    first_recent = day_number(today) - lookback
    skip = retired or set()
    dates: List[str] = []
    for number in range(min(day_number(frontier), first_recent), day_number(today) + 1):
        date = day_iso(number)
        if number >= first_recent or (date not in settled and date not in skip):
            dates.append(date)
    return dates


def retired_dates(
    frontier: str, today: str, settled: Set[str], lookback: int, attempts: Dict[str, int],
) -> Set[str]:
    """Dates ``recent_dates`` would offer but for ``RECENT_RETIRE_AFTER_ATTEMPTS``."""
    first_recent = day_number(today) - lookback
    retired: Set[str] = set()
    for number in range(min(day_number(frontier), first_recent), first_recent):
        date = day_iso(number)
        if date not in settled and attempts.get(date, 0) >= RECENT_RETIRE_AFTER_ATTEMPTS:
            retired.add(date)
    return retired


def day_rows_ceiling(conn, before: str, days: int = FLOOR_SAMPLE_DAYS) -> int:
    """The most rows this database holds for any one of the ``days`` dates before ``before``."""
    row = conn.execute(
        "SELECT MAX(held) AS ceiling FROM (SELECT COUNT(*) AS held FROM events "
        "WHERE source_id = ? AND occurred_date >= ? AND occurred_date < ? "
        "GROUP BY occurred_date)",
        (CPD_SOURCE_ID, day_iso(day_number(before) - days), before),
    ).fetchone()
    return int(row["ceiling"] or 0)


def boundary_reached(run: Run) -> bool:
    """Whether the run's last committed page held rows and not one of them carried a tow date.

    The same question of the same cursor keys as ``traverse.dated_boundary_reached``, which
    pauses the traversal there.
    """
    rows = run.cursor.get("last_page_rows")
    dated = run.cursor.get("last_page_dated_rows")
    return isinstance(rows, int) and isinstance(dated, int) and rows > 0 and dated == 0


def held_on(conn, date: str) -> int:
    """Rows of this source this database holds for one tow date."""
    return int(
        conn.execute(
            "SELECT COUNT(*) AS held FROM events WHERE source_id = ? AND occurred_date = ?",
            (CPD_SOURCE_ID, date),
        ).fetchone()["held"]
    )


def held_before(conn, date: str) -> int:
    """Rows this database holds dated before one tow date; the first guess at its page."""
    return int(
        conn.execute(
            "SELECT COUNT(*) AS held FROM events WHERE source_id = ? AND occurred_date < ?",
            (CPD_SOURCE_ID, date),
        ).fetchone()["held"]
    )


def held_between(conn, low: str, high: str) -> int:
    """Rows dated in [low, high). Used to turn a page distance into a row distance."""
    return int(
        conn.execute(
            "SELECT COUNT(*) AS held FROM events "
            "WHERE source_id = ? AND occurred_date >= ? AND occurred_date < ?",
            (CPD_SOURCE_ID, low, high),
        ).fetchone()["held"]
    )


def plan(
    conn,
    dates: Sequence[str],
    floor: int = 0,
    retired: Optional[int] = None,
    floor_dates: Optional[Sequence[str] | Set[str]] = None,
) -> Dict[str, Any]:
    """What reading these dates is expected to cost, from held counts alone.

    No client is built and nothing is written: this is what ``--dry-run`` prints, and it runs
    against a read-only connection. ``floor`` sizes a date this database holds fewer rows of
    than that, as a refresh past the frontier sizes its reads; at 0 the plan is exactly what it
    was. ``retired`` is that refresh's count of dates it no longer offers, None for any other.
    ``floor_dates`` restricts the floor sizing to only those dates when specified.
    """
    entries = []
    pages = 0
    requests = 0
    floor_set = set(floor_dates) if floor_dates is not None else None
    for date in dates:
        held = held_on(conn, date)
        sized = max(held, floor) if (floor > 0 and (floor_set is None or date in floor_set)) else held
        date_pages = sized // cpd.PAGE_SIZE + 1
        date_requests = sized // cpd.PAGE_SIZE + READ_MARGIN_PAGES + VERIFY_REQUESTS
        entries.append({"date": date, "held": held, "pages": date_pages})
        pages += date_pages
        requests += date_requests
    report = {
        "dates": entries,
        "totals": {
            "dates": len(entries),
            "held": sum(entry["held"] for entry in entries),
            "pages": pages,
            "requests": requests,
            # At the pessimistic seed pace: nothing has timed a request yet, and these page
            # and request counts are a lower bound anyway - they come from the rows this
            # database holds, and the rows a band date is missing are the point.
            "estimated_seconds": int(requests * SEED_REQUEST_SECONDS),
        },
    }
    if floor:
        report["totals"]["floor_rows"] = floor
    if retired is not None:
        report["totals"]["retired"] = retired
    return report


def resolve_recent(
    conn, run_id: Optional[str] = None, limit: Optional[int] = None,
    lookback: int = DEFAULT_RECENT_LOOKBACK_DAYS, today: Optional[str] = None,
) -> Tuple[List[str], List[str], str]:
    """The dates a refresh past the frontier reads, those it has retired, and the coverage run.

    The frontier is the coverage run's own, and a run that has not reached the source's dated
    boundary has not left anything past it for this to read. ``limit`` keeps the oldest dates;
    the retired ones are counted before it.
    """
    run = coverage_run(conn, run_id)
    frontier = run.cursor.get("frontier_date")
    if not is_iso_date(frontier):
        frontier = None  # decided by the text; a frontier that is a date is converted below with nothing caught
    if frontier is None or not boundary_reached(run):
        raise NoCoverageRun(
            "the coverage run has not reached the source's dated boundary, so the dates "
            "past its frontier are still its own to read"
        )
    through = today or chicago_today().isoformat()
    settled = settled_dates(conn, lookback)
    retired = retired_dates(frontier, through, settled, lookback, unverified_attempts(conn))
    targets = recent_dates(frontier, through, settled, lookback, retired)
    return (targets[:limit] if limit else targets), sorted(retired), run.id


def resolve_dates(
    conn, dates: Optional[Sequence[str]] = None, run_id: Optional[str] = None,
    limit: Optional[int] = None, recent: bool = False,
    lookback: int = DEFAULT_RECENT_LOOKBACK_DAYS, today: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    """The dates to read, and the coverage run they came from.

    An explicit list is always read, even where an earlier recheck verified it: an operator
    naming a date is asking for that date to be read now. ``recent`` reads past the coverage
    run's frontier instead; see ``recent_dates``.
    """
    if dates is not None:
        return list(dates[:limit] if limit else dates), None
    if recent:
        targets, _, coverage = resolve_recent(conn, run_id, limit, lookback, today)
        return targets, coverage
    run = coverage_run(conn, run_id)
    frontier = run.cursor.get("frontier_date")
    return (
        candidate_dates(
            coverage_first_seen(conn, run),
            frontier if isinstance(frontier, str) else None,
            verified_dates(conn),
            limit,
        ),
        run.id,
    )


@dataclass
class ReadPage:
    """One results page as a group read needs it: its rows in order, and what follows."""

    page: int
    records: List[EventRecord]
    # The source's own sort key per row, read from the raw tow date rather than from the
    # stored event date, so a row the future-date policy leaves undated still sorts where the
    # source put it.
    order_dates: List[str] = field(default_factory=list)
    has_next: bool = False

    @property
    def first_date(self) -> str:
        return self.order_dates[0] if self.order_dates else UNDATED

    @property
    def last_date(self) -> str:
        return self.order_dates[-1] if self.order_dates else UNDATED

    def identities(self) -> List[str]:
        return [record.source_row_key for record in self.records]


class _Reader:
    """One invocation's reading state: its client, its timing and the run it writes into.

    The clock and the sleeper are injected, so every wait in here is a value in a test rather
    than a pause. Each page is committed as it arrives, through the collector's own record
    path, so an interruption keeps whatever the source has already served.
    """

    def __init__(
        self,
        conn,
        run: Run,
        salt: str,
        today,
        client_factory: Callable[[], HttpClient],
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        log: Callable[[str], None] = print,
        should_stop: Optional[Callable[[], bool]] = None,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        window: Optional[Dict[str, Any]] = None,
    ):
        self.conn = conn
        self.run = run
        self.salt = salt
        self.today = today
        self.client_factory = client_factory
        self.client = client_factory()
        self.max_attempts = max_attempts
        self.log = log
        self.should_stop = should_stop or (lambda: False)
        self.now = now
        self.sleep = sleep
        self.durations: List[float] = [SEED_REQUEST_SECONDS]
        # What each page the last locating search could not read cost it. ``read_budget``
        # spends it again on any of those pages the group read has to ask for itself.
        self.absorbed: Dict[int, float] = {}
        self.results: Dict[str, Dict[str, Any]] = {}
        # Whether a stop request ended a date's read. A date that had already been read once
        # keeps that attempt's record, so it comes back from ``read_date`` looking like any
        # other outcome; without this flag an invocation stopped on its last target would be
        # reported unverified rather than interrupted.
        self.stopped = False
        self.budget_exceeded = False
        # A refresh past the frontier: its lookback, its last date and the row count its reads
        # are sized from at least. None for a recheck of torn dates, whose cursor keeps its shape.
        self.window = dict(window) if window else None
        self.floor_rows = int(self.window["floor_rows"]) if self.window else 0
        if self.window and "dates" in self.window:
            self.floor_dates: Optional[Set[str]] = set(self.window["dates"])
        elif self.window and self.floor_rows > 0:
            self.floor_dates = None
        else:
            self.floor_dates = set()

    # ----- bookkeeping -------------------------------------------------------------

    def checkpoint(self) -> Dict[str, Any]:
        """The run's private cursor: what each date's read found, and the totals over them."""
        totals = {
            "dates": len(self.results),
            "new": sum(int(record.get("new") or 0) for record in self.results.values()),
            "pages": sum(int(record.get("pages") or 0) for record in self.results.values()),
        }
        for status in (
            STATUS_VERIFIED, STATUS_UNVERIFIED, STATUS_UNLOCATED,
            STATUS_TOO_LARGE, STATUS_UNREADABLE, STATUS_FAILED,
        ):
            totals[status] = sum(
                1 for record in self.results.values() if record.get("status") == status
            )
        checkpoint = {"dates": dict(self.results), "totals": totals}
        if self.window:
            checkpoint["recent"] = dict(self.window)
        return checkpoint

    def record(self, date: str, **fields: Any) -> Dict[str, Any]:
        entry = self.results.setdefault(date, {})
        entry.update(fields)
        return entry

    def save(self) -> None:
        """Writes the run's cursor when no page is left to carry it.

        A date's record is only complete once its read is, and the last page of that read was
        committed before it. Without this the outcome would live in this process alone, and a
        later --auto would offer a verified date all over again.
        """
        checkpoint = self.checkpoint()
        if checkpoint == self.run.cursor:
            return
        self.run.cursor = checkpoint
        self.conn.execute(
            "UPDATE import_runs SET cursor = ?, heartbeat_at = ? WHERE id = ?",
            (json.dumps(checkpoint, sort_keys=True), utcnow(), self.run.id),
        )

    # ----- requests ----------------------------------------------------------------

    def read_page(self, page: int) -> ReadPage:
        """Fetches, validates and commits one results page.

        Parsed and validated exactly as the collector does, so a changed page fails visibly
        here too. A page the source will not render, whose neighbour does, is tried once more
        after ``cpd.UNREADABLE_RECHECK_SECONDS`` - the collector's own wait - and then given
        up as ``UnreadablePage`` rather than stepped over. A neighbour that will not render
        either is not one broken page, so that failure is raised as it came.
        """
        for attempt in (1, 2):
            started = self.now()
            try:
                response = self.client.get(cpd.build_url(page, None, SORTDIR))
                parsed = cpd.parse_results(response.body)
            except (RequestFailed, cpd.TransientSourceFault) as failure:
                if isinstance(failure, RequestFailed) and not failure.all_server_error_500:
                    # A mixed run of timeouts, 502s and 429s is the source having a bad
                    # minute, not one page it cannot serve; the date's own policy applies.
                    raise
                if attempt == 2:
                    raise UnreadablePage("page {} could not be read".format(page))
                # One page the source cannot render and a source answering nothing look
                # identical from here and need opposite answers: give up a date, or give up
                # the invocation. ``cpd.neighbour_reads`` is the collector's evidence for
                # telling them apart, and without it a whole-source outage would be reported
                # date by date as unreadable pages and never reach the failure limit.
                if not cpd.neighbour_reads(self.client, page + 1, None, SORTDIR):
                    raise
                self.log(
                    "[recheck] page {} unreadable; rechecking in {:.0f}s before the date is "
                    "given up".format(page, cpd.UNREADABLE_RECHECK_SECONDS)
                )
                self.sleep(cpd.UNREADABLE_RECHECK_SECONDS)
                continue
            self.durations.append(max(0.0, self.now() - started))
            cpd.validate_page(parsed, page)
            records = [cpd.to_record(row, self.today) for row in parsed.rows]
            order = [parse_cpd_date(row.get("tow_date"))[1] or UNDATED for row in parsed.rows]
            read = ReadPage(page, records, order, parsed.has_next)
            cpd.commit_records(self.conn, self.run, records, self.salt, self.checkpoint())
            return read
        raise UnreadablePage("page {} could not be read".format(page))  # pragma: no cover

    # ----- locating ----------------------------------------------------------------

    def locate(self, date: str) -> Optional[int]:
        """The smallest page whose last row is dated on or after ``date``, or None.

        The first guess comes from the rows this database already holds before that date, and
        every later step from the rows it holds between where the probe landed and where it
        is going. That is a hint and nothing more - the source holds rows this database does
        not, and the reverse - so the search keeps the ordinary bracket of a page known to end
        before the date and a page known to reach it, and bisects once the hint would leave
        it. The first probe to land in a group at or after the date steps back by the rows
        held between the date and that group's own date - one page for the date's own group,
        which settles a guess that landed on the group's first page in a single probe and
        costs one probe where it did not. A second probe beginning on that same date says the
        search is walking inside the group, and the step back then counts the group's held
        size as well - measured from the page the search met the group on rather than from
        the probe, and never shorter than twice the stretch already walked down it, so that
        neither the pages behind the probe nor a held count that undercounts the group leaves
        the search stepping one page at a time. The undated tail has no held size at all, so
        a second probe there bisects instead. What is left of the page-at-a-time walk is the
        forward step from a probe short of the date, which is a page at a time wherever this
        database holds few rows between the two.

        A probe the source will not render is absorbed rather than charged to the date: the
        page is wherever the hint pointed, usually an unrelated earlier date, and it says
        nothing about this one. The search carries on from another page inside the bracket and
        the probe still counts against the bound; short of a third such page in one search,
        whether the date is unreadable is left to the group read - ``group_start``,
        ``read_group``, ``verify``. Past ``MAX_UNREADABLE_PROBES`` the failure is raised as it
        came, which gives the date up the way every unreadable page used to - on a page that
        may well belong to another date. No page absorbed here is ever probed again in the
        same search: it would say no more the second time and would cost another 60 s recheck.
        ``_StopRequested`` is raised for a stop seen in the clear window such a probe has to
        be followed by.
        """
        page = max(1, held_before(self.conn, date) // cpd.PAGE_SIZE + 1)
        low = 0  # largest page known to end before the date; page 0 trivially does
        high: Optional[int] = None  # smallest page known to reach it
        beginning: Optional[str] = None  # the date the last high-side probe's page began on
        entered = 0  # the page the search first met ``beginning`` on
        # Pages this search could not read, against what each cost: ``_read_date`` budgets the
        # group read for a page handed on to it, since that page has to be paid for again.
        self.absorbed = {}
        needs_window = False
        for _ in range(MAX_LOCATE_PROBES):
            if needs_window:
                # An absorbed probe cost the client's bounded retries, a neighbour read and a
                # 60 s wait, far more than the locate window reserves for one, so the rest of
                # the search is given a clear window of its own instead of being let walk into
                # a rebuild - where the error page would end the invocation, not the date. It
                # is waited for here, ahead of the probe it protects, so a search with no
                # probe left waits for nothing it can use.
                if not self.wait_for_locate_window():
                    raise _StopRequested()
                needs_window = False
            # Timed, because an absorbed probe's page may be handed to the group read, which
            # then pays the give-up path's retries, neighbour read and 60 s wait over again.
            started = self.now()
            try:
                read = self.read_page(page)
            except UnreadablePage:
                self.absorbed[page] = self.now() - started
                if len(self.absorbed) > MAX_UNREADABLE_PROBES:
                    self.log(
                        "[recheck] {} met {} pages while locating it that the source would "
                        "not render; giving it up".format(date, len(self.absorbed))
                    )
                    raise
                # ``read_page`` has just seen page + 1 render, which is what makes it one
                # broken page rather than a source serving nothing, so it is the page to carry
                # on from wherever the bracket has room for it.
                following = unabsorbed_page(page + 1, low, high, self.absorbed)
                if following is None:
                    # Nothing unread is left between the bracket, so hand ``high`` on:
                    # ``group_start`` and ``verify`` read the page before it only when they
                    # need it, and a page that really does hold the date's first rows and
                    # will not render still ends the date unreadable there.
                    self.log(
                        "[recheck] {} locating probe could not read page {}; handing page {} "
                        "to the group read".format(date, page, high)
                    )
                    return high
                self.log(
                    "[recheck] {} locating probe could not read page {}; carrying on from "
                    "page {}".format(date, page, following)
                )
                page = following
                needs_window = True
                continue
            if read.first_date < date <= read.last_date:
                return page
            # Whether the step back counted a whole group's held size, which is the one hint
            # that can aim past the head of the listing; see the clamp below.
            whole = False
            if read.last_date < date:
                low = max(low, page)
                # The rows of the date the probe landed on are partly behind it already, so
                # this understates the step rather than overshooting the group.
                step = max(1, held_between(self.conn, read.last_date, date) // cpd.PAGE_SIZE)
                following = page + step
            else:
                high = page if high is None else min(high, page)
                # The rows between the date and the date this page begins on. For the date's
                # own page that is none at all and the step is the page before it, which
                # settles a guess that landed on the group's own first page in one probe and
                # costs only one probe where the guess landed somewhere else inside it.
                between = held_between(self.conn, date, read.first_date)
                if read.first_date == beginning:
                    # A second page beginning on the same date says the search is somewhere in
                    # the middle of that group rather than at its head, and the hint above
                    # counts none of the group's own rows lying ahead of the probe. It would
                    # step back one page a probe and walk the whole group down with the
                    # bracket sitting unused - which is how 2026-09-06, eighteen pages of it,
                    # ran the probe bound out, and what a probe deep inside a long later group
                    # does where few rows lie between it and the date. The group's own held
                    # rows are the hint that can leave it; the clamp below bisects whenever
                    # that leaves the bracket instead.
                    whole = True
                    if read.first_date == UNDATED:
                        # Undated rows are stored with no date at all, and a page past the end
                        # of the listing holds none either, so this database has no size to
                        # step the tail back by and the hint alone would walk it a page at a
                        # time: aim at ``low`` and let the clamp below halve the bracket.
                        following = low
                    else:
                        # Measured from the page the search met the group on and not from this
                        # one: counted from here, the step counts every page already walked
                        # down the group a second time, the rows this search itself committed
                        # from those pages included. And never less than twice the stretch
                        # already walked, because a held count that puts the group's end
                        # inside pages already read is one that undercounts it - without that
                        # floor the search steps back a page a probe again.
                        held = (between + held_on(self.conn, read.first_date)) // cpd.PAGE_SIZE
                        following = entered - max(held, 2 * (entered - page))
                else:
                    beginning, entered = read.first_date, page
                    following = page - (between // cpd.PAGE_SIZE + 1)
            if high is not None and high - low == 1:
                return high
            if following <= low or (high is not None and following >= high):
                # The hint left the bracket, so stop trusting it for this step.
                if high is None:
                    following = low + 1
                elif low or whole:
                    # A step back that counted a whole group and still aims past page 1 says
                    # the date lies near the head of the listing, which halving the bracket
                    # reaches and a page at a time does not: the walk this hint exists to stop
                    # would otherwise come back below page 1, where ``low`` is still 0.
                    following = (low + high) // 2
                else:
                    following = max(1, high - 1)
            page = max(1, following)
            if page in self.absorbed:
                # The step or the bisection aimed back at a page this search already failed
                # on, which is the other way one broken page can eat every absorbed probe.
                following = unabsorbed_page(page, low, high, self.absorbed)
                if following is None:
                    return high
                page = following
        return None

    def group_start(self, date: str, located: int) -> Optional[int]:
        """The page the date's rows begin on, stepping back a bounded number of times.

        ``locate`` already returns that page, so this is a guard against the source moving
        under the search: a release ahead of the group shifts it onto an earlier page between
        the locating read and this one. A page whose own first row is dated before the date
        holds the start; a page that begins on the date does too, but only once the page
        before it is known to end earlier. A group that keeps moving is not a group that can
        be read whole, so the search gives up rather than chasing it.
        """
        page = located
        read = self.read_page(page)
        for _ in range(MAX_BACKSTEPS + 1):
            if page == 1 or not read.records or read.first_date < date:
                return page
            before = self.read_page(page - 1)
            if not before.records or before.last_date < date:
                return page
            page -= 1
            read = before
        return None

    # ----- waiting -----------------------------------------------------------------

    def wait_for_clear_window(self, need: float, what: str = "read") -> bool:
        """Sleeps until a read of ``need`` seconds would meet no rebuild. False if stopped.

        Never one long sleep: a stop request has to be seen while the tool is waiting out a
        band, which can be most of five minutes.

        This is the one place a stop can end a read, so it is where ``stopped`` is set.
        """
        # A read as wide as the clear window can never be scheduled. ``_read_date`` refuses a
        # group read that wide before it reaches here. A locate estimated that wide - a client
        # slow enough for the probe bound to outrun a whole window - is given the opening of
        # the next window instead, the most clear time there is, and given it with one stop
        # check of slack: the window less one second fits in the opening second alone, and a
        # last sleep that wakes a moment past it would wait out a whole further cycle.
        slack = STOP_CHECK_SECONDS if what == "locate" else 0.0
        estimate, need = need, min(need, CLEAR_SECONDS - 1 - slack)
        announced = False
        while True:
            if self.should_stop():
                self.stopped = True
                return False
            wait = seconds_until_clear(self.now(), need)
            if wait <= 0:
                return True
            if not announced:
                # The estimate, not the clamped reservation, and named: an operator reading
                # these lines cannot otherwise tell a locate's wait from a group read's.
                self.log(
                    "[recheck] waiting {:.0f}s for a clear window wide enough for a "
                    "{:.0f}s {}".format(wait, estimate, what)
                )
                announced = True
            self.sleep(min(wait, STOP_CHECK_SECONDS))

    def wait_for_locate_window(self) -> bool:
        """``wait_for_clear_window`` for a locating search, sized by ``locate_estimate``."""
        return self.wait_for_clear_window(locate_estimate(self.durations), "locate")

    def read_budget(self, held: int, located: int) -> float:
        """Seconds to reserve for a group read, a page the search left unread included.

        ``locate`` can settle on the page after one it has just failed to read - the corner
        where that page is the only one left between its bounds - and ``group_start``,
        stepping back up to ``MAX_BACKSTEPS`` + 1 pages from there, then pays the give-up
        path's retries, its neighbour read and its 60 s wait for that page all over again.
        ``read_estimate`` is built from reads that succeeded and holds none of that, and an
        estimate that runs short is an estimate that schedules a read into a rebuild. Only the
        pages the group read can actually reach are counted - the pages its step-back can
        reach before the located one and the group's own pages, margin included - since a
        probe that failed far up the listing costs this read nothing.
        """
        reach = located + held // cpd.PAGE_SIZE + READ_MARGIN_PAGES
        return read_estimate(held, self.durations) + sum(
            cost
            for page, cost in self.absorbed.items()
            if located - 1 - MAX_BACKSTEPS <= page <= reach
        )

    def refuse_too_wide(
        self, date: str, estimate: float, attempts: int
    ) -> Optional[Dict[str, Any]]:
        """The ``too_large`` record for a group read no clear window can hold, else None.

        Asked of every estimate a read is scheduled by - the first, and the one a second
        locating search makes - since ``wait_for_clear_window`` only clamps a reservation that
        wide and would start the read at a window's opening, straight into the rebuild that
        follows it.
        """
        # Not ">": a read as long as the whole clear window fits nowhere in it.
        if estimate < MAX_READ_SECONDS:
            return None
        self.log(
            "[recheck] {} needs about {:.0f}s, more than the {:.0f}s between two "
            "rebuilds; skipping it".format(date, estimate, MAX_READ_SECONDS)
        )
        return self.record(date, status=STATUS_TOO_LARGE, attempts=attempts)

    def stopped_waiting(self, date: str, attempts: int) -> Optional[Dict[str, Any]]:
        """What a stop during one of a date's waits leaves behind.

        A date already tried keeps that attempt's record, so it comes back from ``read_date``
        looking like any other outcome. A date not yet read leaves none, because nothing was
        concluded about it, and an entry with no status would be a date the run has on record
        and says nothing about. Every wait a date makes - before its locating search, before
        a group read, before locating again, and inside a search that absorbed an unreadable
        probe - answers a stop this one way.
        """
        if attempts:
            return self.record(date, attempts=attempts, interrupted=True)
        self.results.pop(date, None)
        return None

    # ----- reading one group -------------------------------------------------------

    def read_group(self, date: str, first: int) -> List[ReadPage]:
        """Every page of one tow date, read forward in one sequence.

        Reading stops at the first page whose last row is dated after the date, at a short
        page, or where the listing ends - the three ways a date group can end. Past
        ``MAX_GROUP_PAGES`` it stops anyway rather than trusting the source to end one.
        """
        pages: List[ReadPage] = []
        page = first
        while len(pages) < MAX_GROUP_PAGES:
            read = self.read_page(page)
            pages.append(read)
            if not group_continues(read, date):
                break
            page += 1
        return pages

    def group_starts_here(self, date: str, first: ReadPage) -> bool:
        """Whether the group still begins on the page the read began on.

        ``group_start`` settles that before the read, from reads of its own, and a listing
        that moves in between can put rows of the date on the page before - where nothing
        reads them, while every page that is read agrees with every re-read. So the question
        is asked again inside the verified window. A page that begins before the date answers
        it on its own; otherwise the page before it has to be read and end earlier.
        """
        if first.page == 1 or first.first_date < date:
            return True
        before = self.read_page(first.page - 1)
        return not before.records or before.last_date < date

    def verify(self, date: str, started: float, pages: List[ReadPage]) -> bool:
        """Re-reads the group's edges at once and checks that the order held.

        Two pages answer it. The group's first page is where a reshuffle of the date's rows
        shows up first, and the first page lying wholly inside the date is where a group that
        begins mid-page keeps most of them; a group of one page has only that page to offer.
        The group also has to still begin where the read began, or rows of the date sit on a
        page nothing read. A rebuild between the read's first request and this last response
        invalidates the read whatever those pages say, because a group can be reordered
        between the pages that were checked.
        """
        if not self.group_starts_here(date, pages[0]):
            self.log(
                "[recheck] {} no longer begins on page {}; the listing moved under the "
                "read".format(date, pages[0].page)
            )
            return False
        inside = None
        for read in pages:
            if read.records and all(value == date for value in read.order_dates):
                inside = read
                break
        edges = [pages[0]]
        chosen = inside if inside is not None else pages[-1]
        if chosen.page != pages[0].page:
            edges.append(chosen)
        for read in edges:
            again = self.read_page(read.page)
            if again.identities() != read.identities():
                self.log(
                    "[recheck] {} page {} came back in a different order; the group was read "
                    "across a rebuild".format(date, read.page)
                )
                return False
        return not band_in_span(started, self.now())

    # ----- reading one date --------------------------------------------------------

    def read_date(self, date: str) -> Optional[Dict[str, Any]]:
        """Reads one date to completion and records what it found.

        None means the date was not attempted because a stop was requested first. Every other
        outcome is a record with a status: the rows of an unverified read are kept like any
        other, since they are the source's own records and only the completeness claim
        depends on the verification.
        """
        try:
            return self._read_date(date)
        except BudgetExceeded as budget_exc:
            self.stopped = True
            self.budget_exceeded = (getattr(budget_exc, "reason", "budget_reached") == "budget_reached")
            existing_entry = self.results.get(date)
            if isinstance(existing_entry, dict) and int(existing_entry.get("attempts") or 0) > 0:
                return self.record(date, interrupted=True)
            self.results.pop(date, None)
            return None
        except UnreadablePage:
            self.log(
                "[recheck] {} has a results page the source will not render; moving on "
                "without it".format(date)
            )
            self.results.get(date, {}).pop("interrupted", None)
            return self.record(date, status=STATUS_UNREADABLE)
        except RequestFailed as failure:
            # A fresh client tells a throttled stall from a broken page (see
            # docs/SOURCES.md), and the pause keeps this tool from being the cause. Which of
            # the two it was is readable only from what the attempts answered, so the line
            # carries them: a run of 500s reads differently from a run of silences.
            answered = describe_statuses(failure.statuses)
            self.log(
                "[recheck] {} failed after the client's bounded retries{}; building a fresh "
                "client and pausing {:.0f}s".format(
                    date,
                    " ({})".format(answered) if answered else "",
                    FAILED_DATE_BACKOFF_SECONDS,
                )
            )
            self.client = self.client_factory()
            try:
                self.sleep(FAILED_DATE_BACKOFF_SECONDS)
            except BudgetExceeded as budget_exc:
                self.stopped = True
                self.budget_exceeded = (getattr(budget_exc, "reason", "budget_reached") == "budget_reached")
                existing_entry = self.results.get(date)
                if isinstance(existing_entry, dict) and int(existing_entry.get("attempts") or 0) > 0:
                    return self.record(date, interrupted=True)
                self.results.pop(date, None)
                return None
            self.results.get(date, {}).pop("interrupted", None)
            return self.record(date, status=STATUS_FAILED)

    def _read_date(self, date: str) -> Optional[Dict[str, Any]]:
        before = held_on(self.conn, date)
        # Every exit below sets a status, and the one path that reaches no exit - a stop
        # before the first read - removes this entry again rather than leaving a date in the
        # record with nothing said about it.
        self.record(date, attempts=0, held_before=before)
        # The locating search reads the source too, so it is scheduled between two rebuilds
        # like the group read that follows it: a probe made inside a band can come back as the
        # source's error page, which is a fault this tool deliberately does not catch.
        if not self.wait_for_locate_window():
            return self.stopped_waiting(date, 0)
        try:
            located = self.locate(date)
        except _StopRequested:
            # A stop in the window a search waits for after absorbing an unreadable probe,
            # answered exactly as a stop in the wait above it is.
            return self.stopped_waiting(date, 0)
        if located is None:
            self.log("[recheck] {} could not be located within the probe bound".format(date))
            return self.record(date, status=STATUS_UNLOCATED)

        # Past the frontier a date is held thinly or not at all, so its read is sized from the
        # refresh's floor: built from a held count of nought, a fifteen-page read is estimated
        # as six requests and scheduled into a rebuild, whose error page ends the invocation.
        should_floor = (self.floor_rows > 0) and (self.floor_dates is None or date in self.floor_dates)
        sized_held = max(before, self.floor_rows) if should_floor else before
        estimate = self.read_budget(sized_held, located)
        refused = self.refuse_too_wide(date, estimate, 0)
        if refused is not None:
            return refused

        attempts = 0
        relocated = False
        while attempts < self.max_attempts:
            if not self.wait_for_clear_window(estimate):
                return self.stopped_waiting(date, attempts)
            # The window the verification checks for a rebuild opens here, with the first
            # request of the read: ``group_start`` settles where the group begins, and a
            # listing that moved before that decision is a listing that moved mid-read.
            started = self.now()
            first = self.group_start(date, located)
            if first is None:
                # Locating again is not a read of the group, so it spends no attempt: there
                # is nothing yet to report unverified, and on the last allowed attempt this
                # would otherwise leave the date with no outcome at all.
                if relocated:
                    self.log(
                        "[recheck] {} keeps beginning before every page read for it".format(date)
                    )
                    return self.record(date, status=STATUS_UNLOCATED, attempts=attempts)
                relocated = True
                # Scheduled like the first locating search, and for the same reason: this one
                # begins wherever the group read that failed to start left the clock, which is
                # often close to a band.
                if not self.wait_for_locate_window():
                    return self.stopped_waiting(date, attempts)
                try:
                    located = self.locate(date)
                except _StopRequested:
                    return self.stopped_waiting(date, attempts)
                if located is None:
                    self.log(
                        "[recheck] {} moved out of reach of the probe bound while it was "
                        "being read".format(date)
                    )
                    return self.record(date, status=STATUS_UNLOCATED, attempts=attempts)
                # A search of its own, so a page it left unread is a cost of its own - and an
                # estimate of its own, refused exactly as the first one is: the clock and the
                # client have both moved since, and ``wait_for_clear_window`` can only clamp a
                # read too wide for any window, never find one it fits in.
                should_floor = (self.floor_rows > 0) and (self.floor_dates is None or date in self.floor_dates)
                sized_held = max(before, self.floor_rows) if should_floor else before
                estimate = self.read_budget(sized_held, located)
                refused = self.refuse_too_wide(date, estimate, attempts)
                if refused is not None:
                    return refused
                continue
            attempts += 1
            pages = self.read_group(date, first)
            if group_continues(pages[-1], date):
                # The group ran past the page bound, so it was never read whole and no
                # re-read of its edges could say otherwise.
                self.log(
                    "[recheck] {} runs past {} pages, more than one period can hold; "
                    "skipping it".format(date, MAX_GROUP_PAGES)
                )
                return self.record(date, status=STATUS_TOO_LARGE, attempts=attempts)
            verified = self.verify(date, started, pages)
            entry = self._summarize(date, before, first, pages, attempts, verified)
            if verified:
                return entry
            self.log("[recheck] {} did not verify on attempt {}".format(date, attempts))
        self.log(
            "[recheck] {} was read but not verified in {} attempt(s); its rows are kept and "
            "the date is reported unverified".format(date, attempts)
        )
        # The last attempt's summary already says this; saying it again is what makes "every
        # exit sets a status" true of this one too, whatever a later edit does to the loop.
        self.results.get(date, {}).pop("interrupted", None)
        return self.record(date, status=STATUS_UNVERIFIED, attempts=attempts)

    def _summarize(
        self, date: str, before: int, first: int, pages: List[ReadPage], attempts: int,
        verified: bool,
    ) -> Dict[str, Any]:
        """The counts one read of a date produced. Counts only - never a row identity."""
        served = [
            record.source_row_key
            for read in pages
            for record, value in zip(read.records, read.order_dates)
            if value == date
        ]
        distinct = len(set(served))
        after = held_on(self.conn, date)
        if verified:
            self.results.get(date, {}).pop("interrupted", None)
        entry = self.record(
            date,
            status=STATUS_VERIFIED if verified else STATUS_UNVERIFIED,
            attempts=attempts,
            first_page=first,
            pages=len(pages),
            served=len(served),
            distinct=distinct,
            # Duplicate listings: the source lists some records more than once, identically in
            # all thirteen columns. Counting each identity once is correct and loses nothing.
            repeats=len(served) - distinct,
            new=after - before,
            already_held=distinct - (after - before),
            held_before=before,
            held_after=after,
        )
        self.log(
            "[recheck] {} {}: pages {}-{}, {} served, {} distinct, {} new, {} already "
            "held".format(
                date,
                entry["status"],
                first,
                first + len(pages) - 1,
                len(served),
                distinct,
                entry["new"],
                entry["already_held"],
            )
        )
        return entry


def recheck(
    conn,
    client_factory: Callable[[], HttpClient],
    dates: Optional[Sequence[str]] = None,
    run_id: Optional[str] = None,
    limit: Optional[int] = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    should_stop: Optional[Callable[[], bool]] = None,
    log: Callable[[str], None] = print,
    now: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    recent: bool = False,
    lookback: int = DEFAULT_RECENT_LOOKBACK_DAYS,
    on_run_start: Optional[Callable[[Run], None]] = None,
    recent_window: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Re-reads the given (or derived) tow dates, one whole group at a time.

    Always a new run: there is no cursor to resume, because a half-read date group is the
    fault this tool exists to repair. Re-invoking ``--auto`` is what continues the work, and
    what makes that safe is that a verified date is not offered again. ``recent`` derives the
    dates past the coverage run's frontier instead, and its summary and cursor carry a
    ``recent`` object saying how they were chosen.
    """
    stop = should_stop or (lambda: False)
    # One Chicago date for the whole run, so a run spanning local midnight classifies its
    # future-dated rows consistently, exactly as a collection run does - and so a refresh past
    # the frontier reads through the date it started on.
    today = chicago_today()
    retired: List[str] = []
    if recent and dates is None:
        targets, retired, coverage = resolve_recent(
            conn, run_id, limit, lookback, today.isoformat()
        )
    else:
        targets, coverage = resolve_dates(conn, dates, run_id, limit)
    salt = ensure_salt(conn)
    window = None
    if recent_window is not None:
        window = dict(recent_window)
    elif recent:
        window = {
            "lookback": lookback,
            "through": today.isoformat(),
            "floor_rows": day_rows_ceiling(conn, targets[0]) if targets else 0,
            "retired": len(retired),
        }
    run = start_run(conn, CPD_SOURCE_ID, recheck_signature(), page_budget=None)
    if on_run_start is not None:
        on_run_start(run)
    reader = _Reader(
        conn, run, salt, today, client_factory, max_attempts, log, stop, now, sleep,
        window=window,
    )
    log("[recheck] {} date(s) to read".format(len(targets)))
    if window and targets:
        log(
            "[recheck] past the frontier: {} through {}, lookback {} day(s), reads sized from "
            "at least {} rows".format(targets[0], window["through"], lookback, window["floor_rows"])
        )
    if retired:
        log(
            "[recheck] retired, not offered again (read each with --dates): {}".format(
                ", ".join(retired)
            )
        )

    def _mark_active_interrupted(active_date: Optional[str]) -> None:
        if not active_date or active_date not in reader.results:
            return
        entry = reader.results[active_date]
        if int(entry.get("attempts") or 0) > 0:
            entry["interrupted"] = True
        else:
            reader.results.pop(active_date, None)

    stopped = False
    consecutive_failures = 0
    active_date: Optional[str] = None
    try:
        for date in targets:
            if stop():
                stopped = True
                break
            active_date = date
            outcome = reader.read_date(date)
            active_date = None
            reader.save()
            # ``reader.stopped`` as well as the None: a date stopped in the wait before a
            # second attempt keeps the first attempt's record and so returns one, and this
            # invocation was still ended by a stop - which the next iteration's ``stop()``
            # would only notice if there were a next date.
            if outcome is None or reader.stopped:
                stopped = True
                break
            if reader.results[date].get("status") == STATUS_FAILED:
                consecutive_failures += 1
                if consecutive_failures >= MAX_CONSECUTIVE_FAILED_DATES:
                    reader.save()
                    finish_run(conn, run, "failed", "request_failed")
                    raise RequestFailed(
                        "{} dates in a row failed after bounded retries and a fresh client; "
                        "stopping rather than hammering the source".format(consecutive_failures)
                    )
            else:
                consecutive_failures = 0
    # Each of these ends the invocation, and each first stores what the dates already read
    # found: the rows are committed either way, and a run that could not say so would leave a
    # later --auto reading them all over again. TransientSourceFault must precede ParseError,
    # of which it is a subclass.
    except cpd.TransientSourceFault:
        _mark_active_interrupted(active_date)
        reader.save()
        finish_run(conn, run, "failed", "source_fault")
        raise
    except ParseError:
        _mark_active_interrupted(active_date)
        reader.save()
        finish_run(conn, run, "failed", "schema_changed")
        raise
    except AccessDenied:
        _mark_active_interrupted(active_date)
        reader.save()
        finish_run(conn, run, "unavailable", "access_denied")
        raise
    except KeyboardInterrupt:
        _mark_active_interrupted(active_date)
        reader.save()
        finish_run(conn, run, "partial", "interrupted")
        raise

    reader.save()
    results = reader.results
    verified = [date for date, record in results.items() if record.get("status") == STATUS_VERIFIED]
    if stopped:
        status = "partial"
        reason = "budget_reached" if getattr(reader, "budget_exceeded", False) else REASON_INTERRUPTED
    elif not targets:
        status, reason = "complete", REASON_NOTHING_TO_DO
    elif len(verified) == len(results) == len(targets):
        status, reason = "complete", REASON_COMPLETE
    else:
        status, reason = "partial", REASON_UNVERIFIED
    finish_run(conn, run, status, reason)
    summary = {
        "run_id": run.id,
        "source": CPD_SOURCE_ID,
        "mode": RECHECK_MODE,
        "status": status,
        "reason": reason,
        "coverage_run": coverage,
        "dates_requested": len(targets),
        "dates": dict(results),
        "totals": reader.checkpoint()["totals"],
        "pages_committed": run.pages_committed,
        "rows_seen": run.rows_seen,
        "rows_written": run.rows_written,
        "finished_at": utcnow(),
    }
    if window:
        summary["recent"] = dict(window)
    return summary
