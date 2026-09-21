"""Read-only source audit.

    python3 -B -m ingestion source-audit --timeout 90 --delay 2 --retries 2

Answers one question: what do the two sources advertise right now, and what do those
observations *not* establish. It is deliberately the smallest thing that can answer it.

What this module never does:

* open a database - no connection, no schema creation, no lock, no run recovery, no
  checkpoint, no import, no geocoding, and no reading of locally stored counts;
* save a raw response, write a file, or offer an option to;
* follow pagination, discover new queries, or grow its request list for any reason;
* send an application token, a vehicle identifier, or any filter beyond the fixed scope
  below.

The request budget is fixed at :data:`PLANNED_REQUESTS` logical GETs: one blank Find My Car
results page, one first page for each of the ten record-type codes observed so far, and one
Socrata aggregate over motor-vehicle-theft reports. Each of those may be attempted up to the
configured retry bound, which the report states.

Only allowlisted aggregates leave this module. Source HTML and JSON are parsed transiently;
rows, identifiers, addresses, response excerpts and request URLs never reach the report,
stdout or stderr. Failures are reported as sanitized reason codes, never as source text.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID
from .cpd import PAGE_SIZE
from .cpd import PARSER_VERSION as CPD_PARSER_VERSION
from .cpd import QUERY_VERSION as CPD_QUERY_VERSION
from .cpd import build_url as cpd_page_url
from .cpd import parse_results, safe_record_type, validate_page
from .crimes import ENDPOINT as CRIME_ENDPOINT
from .crimes import PRIMARY_TYPE, default_until
from .http_client import AccessDenied, RequestFailed
from .normalize import ParseError, parse_iso_datetime, squash

REPORT_VERSION = "source-audit/1"
CRIME_QUERY_VERSION = "socrata-mvt-aggregate/1"
CRIME_PARSER_VERSION = "socrata-aggregate/1"

# Endpoints are named, not spelled out: a report never carries a request URL.
CPD_ENDPOINT_ID = "cpd-find-my-car-results"
CRIME_ENDPOINT_ID = "chicago-crimes-socrata-aggregate"
CRIME_DATASET_ID = "ijzp-q8t2"

# The ten codes observed so far: the six offered by the search form plus four seen only in
# collected pages and saved research. This list is what gets queried; it is not a proven
# inventory of every code the source can return.
OBSERVED_RECORD_TYPES = (
    "TOW",
    "PVTTOW",
    "STLVEH",
    "STLPLT",
    "LSTPLT",
    "REPOSS",
    "CTYTAG",
    "SIRVEH",
    "FLNYVEH",
    "FRGNREC",
)

# Only the six labels the search form itself publishes. The other four observed codes get no
# label at all rather than a plausible guess.
OFFICIAL_LABELS = {
    "TOW": "Tow",
    "PVTTOW": "Private Tow",
    "STLVEH": "Stolen Vehicle",
    "STLPLT": "Stolen Plates",
    "LSTPLT": "Lost Plates",
    "REPOSS": "Repossession",
}

AUDIT_PAGE = 1
PLANNED_REQUESTS = 1 + len(OBSERVED_RECORD_TYPES) + 1  # blank + per code + crime aggregate

DEFAULT_SINCE = "2001-01-01"
DEFAULT_TIMEOUT = 90.0  # a verified filtered page took 32.6 s; 30 s was too short
DEFAULT_RETRIES = 2

COUNT_FIELD = "report_count"
EARLIEST_FIELD = "earliest"
LATEST_FIELD = "latest"
AGGREGATE_SELECT = "count(1) AS {}, min(date) AS {}, max(date) AS {}".format(
    COUNT_FIELD, EARLIEST_FIELD, LATEST_FIELD
)

_COUNT_VALUE = re.compile(r"^\d{1,15}$")
_SAFE_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?$")

SUCCESS_REASON = "planned_checks_finished"

# Anticipated outcomes reuse the collector's exit-code conventions (see ingestion.cli); an
# audit records nothing, so none of them implies a run was written.
EXIT_CODES = {
    SUCCESS_REASON: 0,
    "schema_changed": 3,
    "access_denied": 4,
    "request_failed": 5,
    "interrupted": 130,
}

STORED_DATA_NOTE = (
    "This audit opens no database and reads no locally stored counts. Loaded coverage is a "
    "separate question; use the collector status command or the API metadata for it."
)

COMPLETION_NOTE = (
    "Complete means the planned audit checks finished. It says nothing about whether either "
    "source has been fully collected, or whether either archive is complete."
)

SAMPLE_NOTE = (
    "First requested page only. A non-blank Tow Date cell is a label on a sampled row, not a "
    "validated event date, and says nothing about the date coverage of the whole source."
)

DIFFERENCE_NOTE = (
    "The blank search and the per-type searches are separate, non-atomic requests against a "
    "live system. A difference is unexplained: it is not a count of records of some other "
    "type. Equality would not prove the observed type inventory is exhaustive either."
)

WARNINGS = (
    "Advertised counts are live operational observations, not a complete or stable archive.",
    "These requests are not atomic, so the observations together are not a consistent snapshot.",
    "Samples cover one page per query; sampled type and date-cell counts are not source-wide statistics.",
    "A non-blank Tow Date cell does not establish historical coverage for that record type.",
    "The observed record-type inventory is not exhaustive, and four observed codes have no verified label.",
    "Locally stored data was not read or compared; upstream counts are not loaded coverage.",
    "Crime reports are preliminary reported incidents, including attempts, and are not Find My Car operational records.",
    "Neither a crime report nor a Find My Car record establishes that a vehicle is currently missing or currently held.",
)


def utcnow() -> str:
    """Observation timestamps are real UTC instants; they are never event dates."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def aggregate_url(since: str, until: str) -> str:
    """The one Socrata request: counts and bounds only, never rows or case numbers.

    ``until`` is an inclusive calendar day, matching the collector's fixed upper bound.
    """
    end = date.fromisoformat(until) + timedelta(days=1)
    where = " AND ".join(
        [
            "primary_type='{}'".format(PRIMARY_TYPE),
            "date >= '{}T00:00:00'".format(since),
            "date < '{}T00:00:00'".format(end.isoformat()),
        ]
    )
    return "{}?{}".format(CRIME_ENDPOINT, urlencode({"$select": AGGREGATE_SELECT, "$where": where}))


def _aggregate_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    occurred_at, _ = parse_iso_datetime(value if isinstance(value, str) else str(value))
    if occurred_at is None:
        return None
    if not _SAFE_TIMESTAMP.match(occurred_at):  # belt and braces before serialization
        raise ParseError("aggregate timestamp is not a plain timestamp")
    return occurred_at


def parse_aggregate(body: str) -> Dict[str, Any]:
    """Reads the aggregate row, failing loudly on anything unexpected.

    A missing count never becomes zero, and a zero count must not arrive with event dates.
    """
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise ParseError("aggregate response was not valid JSON") from error
    if isinstance(payload, dict):
        # Socrata reports query errors as an object, never as an empty result.
        raise ParseError("aggregate endpoint returned an error object instead of a row")
    if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
        raise ParseError("unexpected aggregate response shape")

    row = payload[0]
    if COUNT_FIELD not in row:
        raise ParseError("aggregate response is missing the count field")
    raw = row[COUNT_FIELD]
    if raw is None or isinstance(raw, bool):
        raise ParseError("aggregate count is missing")
    text = squash(str(raw))
    if not _COUNT_VALUE.match(text):
        raise ParseError("aggregate count is not a non-negative integer")
    count = int(text)

    earliest = _aggregate_timestamp(row.get(EARLIEST_FIELD))
    latest = _aggregate_timestamp(row.get(LATEST_FIELD))
    if count == 0:
        if earliest is not None or latest is not None:
            raise ParseError("aggregate reported no rows but returned event dates")
    else:
        if earliest is None or latest is None:
            raise ParseError("aggregate reported rows without event dates")
        if latest < earliest:
            raise ParseError("aggregate reported a latest event date before the earliest")
    return {"count": count, "earliest": earliest, "latest": latest}


def _cpd_scope(record_type: Optional[str]) -> Dict[str, Any]:
    """Structured, allowlisted description of a request. Deliberately not a URL.

    Version provenance is part of the scope, not of the result, so a failed observation says
    just as clearly which query and which parser produced it.
    """
    return {
        "source": CPD_SOURCE_ID,
        "endpoint_id": CPD_ENDPOINT_ID,
        "record_type": record_type or None,
        "record_type_filter": "single_type" if record_type else "all_types",
        "page": AUDIT_PAGE,
        "page_size": PAGE_SIZE,
        "sort": "TOW_DATE",
        "sortdir": "DESC",
        "identifier_filters": "blank",
        "app_token_sent": False,
        "query_version": CPD_QUERY_VERSION,
        "parser_version": CPD_PARSER_VERSION,
    }


def _crime_scope(since: str, until: str) -> Dict[str, Any]:
    return {
        "source": CRIME_SOURCE_ID,
        "endpoint_id": CRIME_ENDPOINT_ID,
        "dataset_id": CRIME_DATASET_ID,
        "primary_type": PRIMARY_TYPE,
        "since": since,
        "until": until,
        "until_bound": "inclusive_calendar_day",
        "aggregates": ["count", "min_event_date", "max_event_date"],
        "rows_requested": False,
        "app_token_sent": False,
        "query_version": CRIME_QUERY_VERSION,
        "parser_version": CRIME_PARSER_VERSION,
    }


def _observation(scope: Dict[str, Any], requested_at: str, observed_at: str, **extra: Any) -> Dict[str, Any]:
    observation = {
        "scope": scope,
        "requested_at": requested_at,
        "observed_at": observed_at,
        "status": "ok",
        "reason": None,
        "http_attempts": None,  # filled in by run_audit from the client's own counter
        "upstream": None,
        "sample": None,
        "pagination": None,
    }
    observation.update(extra)
    return observation


def observe_cpd(client, record_type: Optional[str], clock: Callable[[], str] = utcnow) -> Dict[str, Any]:
    """One Find My Car page: advertised count plus safe aggregates over the sampled rows."""
    scope = _cpd_scope(record_type)
    requested_at = clock()
    response = client.get(cpd_page_url(AUDIT_PAGE, record_type))
    parsed = parse_results(response.body)
    validate_page(parsed, AUDIT_PAGE, record_type)

    counts: Dict[str, int] = {}
    dated_rows = 0
    for row in parsed.rows:
        code = safe_record_type(row.get("record_type"))
        counts[code] = counts.get(code, 0) + 1
        if squash(row.get("tow_date")):
            dated_rows += 1

    return _observation(
        scope,
        requested_at,
        clock(),
        upstream={"advertised_total": parsed.total_count},
        sample={
            "pages_fetched": 1,
            "rows": len(parsed.rows),
            "record_types": [{"code": code, "rows": counts[code]} for code in sorted(counts)],
            "rows_with_nonblank_tow_date_cell": dated_rows,
            "note": SAMPLE_NOTE,
        },
        pagination={
            "page_size": PAGE_SIZE,
            "offers_next_page": parsed.has_next,
            "next_page": parsed.next_page,
            "active_page": parsed.active_page,
            "followed": False,
        },
    )


def check_window(aggregate: Dict[str, Any], since: str, until: str) -> None:
    """The returned bounds must lie inside the window that was asked for.

    An aggregate spanning dates outside the filter means the filter was not applied, so the
    count answers a different question than the one asked. That is a changed source contract,
    not a number to report.
    """
    if not aggregate["count"]:
        return
    for key in ("earliest", "latest"):
        day = (aggregate[key] or "")[:10]
        if day < since or day > until:
            raise ParseError("aggregate event dates fall outside the requested date window")


def observe_crimes(client, since: str, until: str, clock: Callable[[], str] = utcnow) -> Dict[str, Any]:
    scope = _crime_scope(since, until)
    requested_at = clock()
    response = client.get(aggregate_url(since, until))
    aggregate = parse_aggregate(response.body)
    check_window(aggregate, since, until)
    return _observation(
        scope,
        requested_at,
        clock(),
        upstream={
            "report_count": aggregate["count"],
            "earliest_event_at": aggregate["earliest"],
            "latest_event_at": aggregate["latest"],
        },
    )


def _failed(scope: Dict[str, Any], requested_at: str, observed_at: str, reason: str) -> Dict[str, Any]:
    observation = _observation(scope, requested_at, observed_at)
    observation["status"] = "failed"
    observation["reason"] = reason  # sanitized code only; never the source's own words
    return observation


def _inventory(observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Observed codes, with labels only where they are published.

    ``queried`` records the requests that actually ran, never the plan: an audit that stopped
    after its first refusal must not present its untried codes as evidence.
    """
    seen: Dict[str, bool] = {}
    queried: Dict[str, bool] = {}
    counted: Dict[str, bool] = {}
    for observation in observations:
        code = observation["scope"].get("record_type")
        if code:
            queried[code] = True
            if observation["status"] == "ok":
                counted[code] = True
        for entry in (observation.get("sample") or {}).get("record_types", []):
            seen[entry["code"]] = True
    extra = sorted(code for code in set(seen) | set(queried) if code not in OBSERVED_RECORD_TYPES)
    return {
        "codes": [
            {
                "code": code,
                "label": OFFICIAL_LABELS.get(code),
                "label_source": "search_form_option" if code in OFFICIAL_LABELS else "unverified",
                "planned": code in OBSERVED_RECORD_TYPES,
                "queried": bool(queried.get(code)),
                "count_observed": bool(counted.get(code)),
                "seen_in_sample": bool(seen.get(code)),
            }
            for code in list(OBSERVED_RECORD_TYPES) + extra
        ],
        "planned": list(OBSERVED_RECORD_TYPES),
        "queried": sorted(queried),
        "exhaustive": False,
        "note": (
            "Planned codes are the ones observed so far; queried codes are the requests this "
            "run actually made. A code seen only in a sample was not separately queried, and "
            "no list here is proven complete."
        ),
    }


def _totals(blank_total: Optional[int], type_totals: Dict[str, int]) -> Dict[str, Any]:
    """Compares the blank count with the sum of the type counts, only when all of them ran."""
    comparable = blank_total is not None and len(type_totals) == len(OBSERVED_RECORD_TYPES)
    summed = sum(type_totals.values()) if comparable else None
    return {
        "comparable": comparable,
        "blank_search_total": blank_total,
        "queried_type_sum": summed,
        "difference": (blank_total - summed) if comparable else None,
        "types_compared": sorted(type_totals) if comparable else [],
        "note": DIFFERENCE_NOTE if comparable else "Not every planned type query succeeded, so no comparison was made.",
    }


# Anticipated outcomes of a single request. KeyboardInterrupt is included deliberately: the
# collector's graceful stop handler is not installed for every entry point, and a second
# signal raises here, which must still produce an honest partial report.
_EXPECTED_FAILURES = (ParseError, AccessDenied, RequestFailed, KeyboardInterrupt)


def _reason_for(error: BaseException) -> str:
    if isinstance(error, ParseError):
        return "schema_changed"
    if isinstance(error, AccessDenied):
        return "access_denied"
    if isinstance(error, RequestFailed):
        return "request_failed"
    return "interrupted"


def _attempts(client) -> Optional[int]:
    """The client's own attempt counter, when it keeps one. None is 'not measured'."""
    value = getattr(client, "requests_made", None)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _attempts_since(client, before: Optional[int]) -> Optional[int]:
    after = _attempts(client)
    if before is None or after is None:
        return None
    return max(0, after - before)


def run_audit(
    client,
    since: str = DEFAULT_SINCE,
    until: Optional[str] = None,
    max_attempts: int = DEFAULT_RETRIES,
    should_stop: Optional[Callable[[], bool]] = None,
    clock: Callable[[], str] = utcnow,
) -> Dict[str, Any]:
    """Performs the fixed set of checks and returns one privacy-safe report.

    Anticipated failures - a changed page, a refusal, an exhausted retry budget, an
    interruption - stop the audit at that point and are reported. The report is always
    returned, always says how many planned checks were skipped, and is never described as
    complete when it is not: a stop requested while the last request was still in flight is
    checked for after it returns, so it cannot be swallowed into a clean exit.
    """
    until = until or default_until()
    started_at = clock()
    opening_attempts = _attempts(client)
    plan: List[Optional[str]] = [None] + list(OBSERVED_RECORD_TYPES)
    observations: List[Dict[str, Any]] = []
    blank_total: Optional[int] = None
    type_totals: Dict[str, int] = {}
    status, reason = "complete", SUCCESS_REASON
    attempted = 0

    for record_type in plan:
        if should_stop is not None and should_stop():
            status, reason = "incomplete", "interrupted"
            break
        attempted += 1
        before = _attempts(client)
        requested_at = clock()
        try:
            observation = observe_cpd(client, record_type, clock)
        except _EXPECTED_FAILURES as error:
            reason = _reason_for(error)
            status = "incomplete" if reason == "interrupted" else "failed"
            observation = _failed(_cpd_scope(record_type), requested_at, clock(), reason)
            observation["http_attempts"] = _attempts_since(client, before)
            observations.append(observation)
            break
        observation["http_attempts"] = _attempts_since(client, before)
        observations.append(observation)
        total = observation["upstream"]["advertised_total"]
        if record_type is None:
            blank_total = total
        elif total is not None:
            type_totals[record_type] = total

    if status == "complete":
        if should_stop is not None and should_stop():
            status, reason = "incomplete", "interrupted"
        else:
            attempted += 1
            before = _attempts(client)
            requested_at = clock()
            try:
                observation = observe_crimes(client, since, until, clock)
            except _EXPECTED_FAILURES as error:
                reason = _reason_for(error)
                status = "incomplete" if reason == "interrupted" else "failed"
                observation = _failed(_crime_scope(since, until), requested_at, clock(), reason)
            observation["http_attempts"] = _attempts_since(client, before)
            observations.append(observation)

    if status == "complete" and should_stop is not None and should_stop():
        # A stop requested while the last request was in flight is still a stop: the checks
        # all ran, but the operator asked to stop, so this is not reported as a clean finish.
        status, reason = "incomplete", "interrupted"

    successful = sum(1 for observation in observations if observation["status"] == "ok")
    inventory = _inventory(observations)
    return {
        "report_version": REPORT_VERSION,
        "status": status,
        "reason": reason,
        "started_at": started_at,
        "finished_at": clock(),
        "requests": {
            "planned": PLANNED_REQUESTS,
            "attempted": attempted,
            "succeeded": successful,
            "skipped": PLANNED_REQUESTS - attempted,
            "max_attempts_per_request": int(max_attempts),
            "attempt_upper_bound": PLANNED_REQUESTS * int(max_attempts),
            # Actual HTTP attempts the client counted, retries included, so this can exceed
            # the number of logical requests. None when the client keeps no counter.
            "http_attempts_made": _attempts_since(client, opening_attempts),
            "pagination_followed": False,
        },
        "scope": {
            "cpd_record_types_planned": list(OBSERVED_RECORD_TYPES),
            "cpd_record_types_queried": inventory["queried"],
            "cpd_pages_per_query": 1,
            "crime_since": since,
            "crime_until": until,
            "date_filters_apply_to": CRIME_SOURCE_ID,
        },
        "stored_data": {"status": "not_read", "note": STORED_DATA_NOTE},
        "observations": observations,
        "cpd_inventory": inventory,
        "cpd_totals": _totals(blank_total, type_totals),
        "interpretation": {
            "inventory_exhaustive": False,
            "consistent_snapshot": False,
            "stored_data_compared": False,
            "completion_means": COMPLETION_NOTE,
        },
        "warnings": list(WARNINGS),
    }


def exit_code(report: Dict[str, Any]) -> int:
    """Anticipated outcomes map to the collector's exit codes; anything else is a plain 1."""
    return EXIT_CODES.get(report.get("reason"), 1)
