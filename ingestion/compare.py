"""Economical, read-only original-source comparator for Chicago Vehicle Atlas.

Makes at most 8 fixed logical requests (at most 16 HTTP attempts within 360 seconds):
1. Crime dataset column metadata preflight
2. Yearly crime aggregate by calendar year within [since, until]
3. Recent-month crime aggregate
4-6. Up to 3 stratified batches of at most 20 numeric crime IDs each (<= 60 total),
     queried without a primary_type filter to detect upstream reclassifications
7. Find My Car TOW first page (DESC)
8. Find My Car PVTTOW first page (DESC)

Opens the local SQLite database as a guarded read-only snapshot (mode=ro, query_only=ON).
Compares normalized fields internally and emits aggregate outcomes only — never raw row IDs,
case numbers, VINs, plates, blocks, URLs, or upstream error text. Distinguishes source
agreement on shared records from coverage incompleteness/currency without destructive inference.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID
from .budget import (
    MIN_DELAY,
    BudgetExceeded,
    BudgetTracker,
    BudgetedHttpClient,
)
from . import cpd
from .crimes import (
    CRIME_REQUIRED_COLUMNS,
    ENDPOINT as CRIME_ENDPOINT,
    PRIMARY_TYPE as CRIME_PRIMARY_TYPE,
    chicago_today,
    preflight_crime_schema,
    row_id as parse_crime_row_id,
)
from .db import DEFAULT_DB_PATH, utcnow
from .http_client import AccessDenied, DEFAULT_TIMEOUT, RequestFailed
from .normalize import (
    ParseError,
    clean_coordinates,
    hundred_block,
    normalize_case_key,
    parse_iso_datetime,
    squash,
)
from . import quality as local_quality

REPORT_VERSION = "source-compare/1"
DEFAULT_SINCE = "2001-01-01"
DEFAULT_SAMPLE_SIZE = 60
MAX_SAMPLE_SIZE = 60
BATCH_SIZE = 20
MAX_BATCHES = 3
MAX_LOGICAL_REQUESTS = 8
DEFAULT_MAX_ATTEMPTS = 16
MAX_ALLOWED_ATTEMPTS = 16
DEFAULT_MAX_SECONDS = 360.0
MAX_ALLOWED_SECONDS = 360.0
COORD_TOLERANCE = 1e-4

COMPARE_SELECT_FIELDS = (
    "id,case_number,date,block,description,latitude,longitude,updated_on,primary_type"
)
CPD_SAMPLE_TYPES = ("TOW", "PVTTOW")


class CompareError(RuntimeError):
    """Sanitized failure when opening the local snapshot or validating comparator bounds."""

    def __init__(self, message: str, reason: str = "compare_failed", exit_code: int = 2):
        super().__init__(message)
        self.reason = reason
        self.exit_code = exit_code


def _open_readonly_snapshot(db_path: str) -> sqlite3.Connection:
    absolute = os.path.abspath(db_path)
    try:
        conn, _ = local_quality._open_snapshot(
            absolute,
            local_quality.DEFAULT_BUSY_TIMEOUT_MS,
            lambda: 0,
        )
    except local_quality._QualityAbort as abort:
        raise CompareError(
            "cannot open database read-only for comparison ({})".format(abort.reason),
            reason=abort.reason,
            exit_code=2,
        )
    except sqlite3.Error:
        raise CompareError(
            "cannot open database read-only for comparison (open_failed)",
            reason="open_failed",
            exit_code=2,
        )
    conn.row_factory = sqlite3.Row
    return conn


def select_stratified_crime_sample(
    conn: sqlite3.Connection,
    since: str,
    until: str,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
) -> List[Dict[str, Any]]:
    """Selects up to ``sample_size`` deterministic, history-stratified crime rows from local DB.

    Only numeric source_row_key values are eligible. Rows are ordered by
    (occurred_date ASC, CAST(source_row_key AS INTEGER) ASC) and evenly spaced across
    the full historical population in [since, until].
    """
    k = max(0, min(int(sample_size), MAX_SAMPLE_SIZE))
    if k == 0:
        return []

    rows = conn.execute(
        "SELECT e.id, e.source_row_key, e.occurred_at, e.occurred_date, e.block, "
        "e.description, e.latitude, e.longitude, e.location_method, k.case_key "
        "FROM events e "
        "LEFT JOIN event_case_keys k ON k.event_id = e.id "
        "WHERE e.source_id = ? AND e.occurred_date >= ? AND e.occurred_date <= ? "
        "ORDER BY e.occurred_date ASC, CAST(e.source_row_key AS INTEGER) ASC, e.source_row_key ASC",
        (CRIME_SOURCE_ID, since, until),
    ).fetchall()

    eligible: List[Dict[str, Any]] = []
    for r in rows:
        try:
            numeric_id = parse_crime_row_id(r["source_row_key"])
        except ParseError:
            continue
        eligible.append(
            {
                "numeric_id": str(numeric_id),
                "occurred_at": r["occurred_at"],
                "occurred_date": r["occurred_date"],
                "block": r["block"],
                "description": r["description"],
                "latitude": r["latitude"],
                "longitude": r["longitude"],
                "location_method": r["location_method"],
                "case_key": r["case_key"],
            }
        )

    total = len(eligible)
    if total <= k:
        return eligible

    selected: List[Dict[str, Any]] = []
    for i in range(k):
        idx = (i * total) // k
        selected.append(eligible[idx])
    return selected


def _local_crime_yearly_counts(
    conn: sqlite3.Connection,
    since: str,
    until: str,
) -> Dict[str, int]:
    rows = conn.execute(
        "SELECT SUBSTR(occurred_date, 1, 4) AS yr, COUNT(*) AS cnt "
        "FROM events "
        "WHERE source_id = ? AND occurred_date >= ? AND occurred_date <= ? "
        "GROUP BY yr ORDER BY yr ASC",
        (CRIME_SOURCE_ID, since, until),
    ).fetchall()
    return {str(r["yr"]): int(r["cnt"]) for r in rows if r["yr"]}


def _local_crime_window_count(
    conn: sqlite3.Connection,
    since: str,
    until: str,
) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT COUNT(*) AS cnt, MIN(occurred_date) AS lo, MAX(occurred_date) AS hi "
        "FROM events "
        "WHERE source_id = ? AND occurred_date >= ? AND occurred_date <= ?",
        (CRIME_SOURCE_ID, since, until),
    ).fetchone()
    return {
        "count": int(row["cnt"] or 0),
        "earliest_date": row["lo"],
        "latest_date": row["hi"],
    }


def _build_yearly_aggregate_url(since: str, until: str) -> str:
    end = (date.fromisoformat(until) + timedelta(days=1)).isoformat()
    where = (
        "primary_type='{}' AND date >= '{}T00:00:00' AND date < '{}T00:00:00'".format(
            CRIME_PRIMARY_TYPE, since, end
        )
    )
    params = {
        "$select": "date_extract_y(date) AS year, count(1) AS report_count",
        "$where": where,
        "$group": "year",
        "$order": "year ASC",
    }
    return "{}?{}".format(CRIME_ENDPOINT, urlencode(params))


def _build_recent_aggregate_url(recent_since: str, until: str) -> str:
    end = (date.fromisoformat(until) + timedelta(days=1)).isoformat()
    where = (
        "primary_type='{}' AND date >= '{}T00:00:00' AND date < '{}T00:00:00'".format(
            CRIME_PRIMARY_TYPE, recent_since, end
        )
    )
    params = {
        "$select": "count(1) AS report_count, min(date) AS earliest, max(date) AS latest",
        "$where": where,
    }
    return "{}?{}".format(CRIME_ENDPOINT, urlencode(params))


def _build_sample_batch_url(numeric_ids: Sequence[str]) -> str:
    # Deliberately omits primary_type='MOTOR VEHICLE THEFT' so reclassified crimes are returned
    # and identified as reclassified rather than misreported as deleted.
    quoted = ",".join("'{}'".format(int(nid)) for nid in numeric_ids)
    params = {
        "$select": COMPARE_SELECT_FIELDS,
        "$where": "id in ({})".format(quoted),
        "$order": "id ASC",
        "$limit": str(len(numeric_ids)),
    }
    return "{}?{}".format(CRIME_ENDPOINT, urlencode(params))


def _parse_yearly_aggregate(body: str) -> Dict[str, int]:
    try:
        payload = json.loads(body)
    except ValueError as err:
        raise ParseError("yearly aggregate response was not valid JSON") from err
    if not isinstance(payload, list):
        raise ParseError("unexpected yearly aggregate response shape")
    result: Dict[str, int] = {}
    for item in payload:
        if not isinstance(item, dict):
            raise ParseError("unexpected item shape in yearly aggregate")
        raw_yr = item.get("year") if "year" in item else item.get("yr")
        raw_cnt = item.get("report_count") if "report_count" in item else item.get("cnt")
        if raw_yr is None or raw_cnt is None:
            raise ParseError("missing year or report_count in yearly aggregate")
        try:
            yr = str(int(raw_yr))
            cnt = int(raw_cnt)
        except (TypeError, ValueError) as err:
            raise ParseError("non-numeric year or report_count in yearly aggregate") from err
        if cnt < 0:
            raise ParseError("negative report_count in yearly aggregate")
        result[yr] = cnt
    return result


def _parse_recent_aggregate(body: str) -> Dict[str, Any]:
    try:
        payload = json.loads(body)
    except ValueError as err:
        raise ParseError("recent aggregate response was not valid JSON") from err
    if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
        raise ParseError("unexpected recent aggregate response shape")
    row = payload[0]
    raw_cnt = row.get("report_count") if "report_count" in row else row.get("cnt")
    if raw_cnt is None:
        raise ParseError("missing report_count in recent aggregate")
    try:
        cnt = int(raw_cnt)
    except (TypeError, ValueError) as err:
        raise ParseError("non-numeric report_count in recent aggregate") from err
    _, min_d = parse_iso_datetime(row.get("earliest")) if row.get("earliest") else (None, None)
    _, max_d = parse_iso_datetime(row.get("latest")) if row.get("latest") else (None, None)
    return {
        "count": cnt,
        "earliest_date": min_d,
        "latest_date": max_d,
    }


def _parse_sample_batch(body: str) -> Dict[str, Dict[str, Any]]:
    try:
        payload = json.loads(body)
    except ValueError as err:
        raise ParseError("crime sample batch response was not valid JSON") from err
    if not isinstance(payload, list):
        raise ParseError("unexpected crime sample batch response shape")
    by_id: Dict[str, Dict[str, Any]] = {}
    for row in payload:
        if not isinstance(row, dict) or "id" not in row or "date" not in row:
            raise ParseError("crime sample row missing required id or date")
        nid = str(parse_crime_row_id(row["id"]))
        by_id[nid] = row
    return by_id


def _compare_crime_sample_row(
    local_row: Dict[str, Any],
    upstream_row: Dict[str, Any],
) -> Dict[str, Any]:
    """Compares one local crime record against its upstream Socrata row.

    Returns aggregate flags only (never raw values).
    """
    primary_type = squash(upstream_row.get("primary_type")) or ""
    if primary_type != CRIME_PRIMARY_TYPE:
        return {
            "outcome": "reclassified",
            "mismatched_fields": ["primary_type"],
            "centroid_skipped": local_row.get("location_method") == "block-centroid",
        }

    up_at, up_date = parse_iso_datetime(upstream_row.get("date"))
    up_block = hundred_block(upstream_row.get("block"))
    up_desc = squash(upstream_row.get("description")) or None
    up_case = normalize_case_key(upstream_row.get("case_number")) or None
    up_lat, up_lon = clean_coordinates(upstream_row.get("latitude"), upstream_row.get("longitude"))

    mismatches: List[str] = []
    if up_at != local_row.get("occurred_at") or up_date != local_row.get("occurred_date"):
        mismatches.append("datetime")
    if up_block != local_row.get("block"):
        mismatches.append("block")
    if up_desc != local_row.get("description"):
        mismatches.append("description")
    if up_case != local_row.get("case_key"):
        mismatches.append("case_key")

    # Coordinate comparison: ONLY when local record has source coordinates (never block-centroid!)
    loc_method = local_row.get("location_method")
    centroid_skipped = loc_method == "block-centroid"
    if not centroid_skipped:
        loc_lat = local_row.get("latitude")
        loc_lon = local_row.get("longitude")
        if loc_lat is None and up_lat is None:
            pass
        elif loc_lat is None or up_lat is None or loc_lon is None or up_lon is None:
            mismatches.append("coordinates")
        else:
            if (
                abs(float(loc_lat) - float(up_lat)) > COORD_TOLERANCE
                or abs(float(loc_lon) - float(up_lon)) > COORD_TOLERANCE
            ):
                mismatches.append("coordinates")

    return {
        "outcome": "mismatched" if mismatches else "matched",
        "mismatched_fields": mismatches,
        "centroid_skipped": centroid_skipped,
    }


def _compare_cpd_page(
    conn: sqlite3.Connection,
    record_type: str,
    body: str,
    today: date,
) -> Dict[str, Any]:
    """Validates and compares one CPD first page against local records without writing."""
    parsed = cpd.parse_results(body)
    cpd.validate_page(parsed, 1, record_type=record_type)
    records = [cpd.to_record(r, today=today) for r in parsed.rows]

    matched = 0
    mismatched = 0
    unmatched_upstream = 0
    field_mismatches = {
        "record_type": 0,
        "occurred_date": 0,
        "block": 0,
        "vehicle_make": 0,
        "vehicle_year": 0,
    }

    for rec in records:
        local = conn.execute(
            "SELECT record_type, occurred_date, block, vehicle_make, vehicle_year "
            "FROM events WHERE source_id = ? AND source_row_key = ?",
            (CPD_SOURCE_ID, rec.source_row_key),
        ).fetchone()
        if local is None:
            unmatched_upstream += 1
            continue
        diffs = 0
        for col, val in (
            ("record_type", rec.record_type),
            ("occurred_date", rec.occurred_date),
            ("block", rec.block),
            ("vehicle_make", rec.vehicle_make),
            ("vehicle_year", rec.vehicle_year),
        ):
            if local[col] != val:
                field_mismatches[col] += 1
                diffs += 1
        if diffs == 0:
            matched += 1
        else:
            mismatched += 1

    return {
        "record_type": record_type,
        "advertised_total": parsed.total_count,
        "rows_sampled": len(records),
        "matched": matched,
        "mismatched": mismatched,
        "unmatched_upstream": unmatched_upstream,
        "field_mismatches": field_mismatches,
    }


def run_compare(
    db_path: str = DEFAULT_DB_PATH,
    since: str = DEFAULT_SINCE,
    until: Optional[str] = None,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    max_requests: int = DEFAULT_MAX_ATTEMPTS,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    delay: float = MIN_DELAY,
    timeout: float = DEFAULT_TIMEOUT,
    dry_run: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
    now_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    opener: Optional[Any] = None,
) -> Dict[str, Any]:
    """Runs or plans the bounded 8-request source comparison against a guarded local snapshot."""
    today = chicago_today()
    until_iso = until or today.isoformat()
    if until_iso < since:
        raise ValueError("--until must not be earlier than --since")
    if sample_size < 1 or sample_size > MAX_SAMPLE_SIZE:
        raise ValueError("--sample-size must be between 1 and {}".format(MAX_SAMPLE_SIZE))
    if max_requests < 1 or max_requests > MAX_ALLOWED_ATTEMPTS:
        raise ValueError("--max-requests must be between 1 and {}".format(MAX_ALLOWED_ATTEMPTS))
    if max_seconds <= 0.0 or max_seconds > MAX_ALLOWED_SECONDS:
        raise ValueError("--max-seconds must be between 0.1 and {}".format(MAX_ALLOWED_SECONDS))

    effective_delay = max(MIN_DELAY, float(delay))
    stop_cb = should_stop or (lambda: False)
    recent_since = max(
        since,
        (date.fromisoformat(until_iso) - timedelta(days=30)).isoformat(),
    )

    conn = _open_readonly_snapshot(db_path)
    try:
        local_yearly = _local_crime_yearly_counts(conn, since, until_iso)
        local_total = _local_crime_window_count(conn, since, until_iso)
        local_recent = _local_crime_window_count(conn, recent_since, until_iso)
        sample_rows = select_stratified_crime_sample(conn, since, until_iso, sample_size=sample_size)

        batches: List[List[Dict[str, Any]]] = []
        for idx in range(0, len(sample_rows), BATCH_SIZE):
            if len(batches) >= MAX_BATCHES:
                break
            batches.append(sample_rows[idx : idx + BATCH_SIZE])

        planned_logical_requests = 1 + 1 + 1 + len(batches) + len(CPD_SAMPLE_TYPES)

        if dry_run:
            return {
                "report_version": REPORT_VERSION,
                "mode": "dry_run",
                "status": "planned",
                "reason": "dry_run",
                "scope": {
                    "since": since,
                    "until": until_iso,
                    "recent_since": recent_since,
                    "sample_size_requested": sample_size,
                    "sample_size_selected": len(sample_rows),
                    "sample_batches": len(batches),
                    "cpd_types": list(CPD_SAMPLE_TYPES),
                },
                "budget": {
                    "planned_logical_requests": planned_logical_requests,
                    "max_logical_requests": MAX_LOGICAL_REQUESTS,
                    "max_attempts": max_requests,
                    "max_seconds": max_seconds,
                    "delay_seconds": effective_delay,
                },
                "local_baseline": {
                    "crimes_in_scope": local_total["count"],
                    "crimes_recent_window": local_recent["count"],
                    "years_present": len(local_yearly),
                },
                "writes_performed": False,
            }

        budget = BudgetTracker(
            max_attempts=max_requests,
            max_seconds=max_seconds,
            delay=effective_delay,
            now_fn=now_fn,
            sleep_fn=sleep_fn,
        )
        headers: Dict[str, str] = {}
        token = os.environ.get("SOCRATA_APP_TOKEN", "").strip()
        if token:
            headers["X-App-Token"] = token

        crime_client = BudgetedHttpClient(
            budget=budget,
            base_timeout=min(timeout, 30.0),
            should_stop=stop_cb,
            opener=opener,
            extra_headers=headers,
        )
        cpd_client = BudgetedHttpClient(
            budget=budget,
            base_timeout=timeout,
            should_stop=stop_cb,
            opener=opener,
        )

        logical_requests_made = 0

        # 1. Schema metadata preflight
        logical_requests_made += 1
        schema_info = preflight_crime_schema(crime_client)

        # 2. Yearly crime aggregate
        logical_requests_made += 1
        yearly_resp = crime_client.get(_build_yearly_aggregate_url(since, until_iso))
        upstream_yearly = _parse_yearly_aggregate(yearly_resp.body)

        # 3. Recent-month crime aggregate
        logical_requests_made += 1
        recent_resp = crime_client.get(_build_recent_aggregate_url(recent_since, until_iso))
        upstream_recent = _parse_recent_aggregate(recent_resp.body)

        # 4-6. Stratified crime ID sample batches (without primary_type predicate)
        upstream_sample_by_id: Dict[str, Dict[str, Any]] = {}
        for batch in batches:
            logical_requests_made += 1
            batch_ids = [item["numeric_id"] for item in batch]
            batch_resp = crime_client.get(_build_sample_batch_url(batch_ids))
            upstream_sample_by_id.update(_parse_sample_batch(batch_resp.body))

        # Evaluate crime sample agreement
        crime_matched = 0
        crime_mismatched = 0
        crime_reclassified = 0
        crime_missing_upstream = 0
        centroid_skipped_count = 0
        crime_field_mismatches = {
            "datetime": 0,
            "block": 0,
            "description": 0,
            "case_key": 0,
            "coordinates": 0,
            "primary_type": 0,
        }

        for local_item in sample_rows:
            nid = local_item["numeric_id"]
            up_item = upstream_sample_by_id.get(nid)
            if up_item is None:
                crime_missing_upstream += 1
                continue
            comp = _compare_crime_sample_row(local_item, up_item)
            if comp["centroid_skipped"]:
                centroid_skipped_count += 1
            if comp["outcome"] == "reclassified":
                crime_reclassified += 1
                crime_field_mismatches["primary_type"] += 1
            elif comp["outcome"] == "mismatched":
                crime_mismatched += 1
                for fname in comp["mismatched_fields"]:
                    if fname in crime_field_mismatches:
                        crime_field_mismatches[fname] += 1
            else:
                crime_matched += 1

        # 7-8. CPD TOW and PVTTOW first pages
        cpd_comparisons: List[Dict[str, Any]] = []
        for rtype in CPD_SAMPLE_TYPES:
            logical_requests_made += 1
            page_url = cpd.build_url(1, rtype, "DESC")
            page_resp = cpd_client.get(page_url)
            cpd_comparisons.append(_compare_cpd_page(conn, rtype, page_resp.body, today=today))

        # Compute yearly differences
        all_years = sorted(set(local_yearly.keys()) | set(upstream_yearly.keys()))
        yearly_diffs: List[Dict[str, Any]] = []
        matching_years = 0
        for yr in all_years:
            l_cnt = local_yearly.get(yr, 0)
            u_cnt = upstream_yearly.get(yr, 0)
            diff = l_cnt - u_cnt
            if diff == 0:
                matching_years += 1
            else:
                yearly_diffs.append(
                    {
                        "year": yr,
                        "local_count": l_cnt,
                        "upstream_count": u_cnt,
                        "local_minus_upstream": diff,
                    }
                )

        upstream_total_count = sum(upstream_yearly.values())
        cpd_total_sampled = sum(c["rows_sampled"] for c in cpd_comparisons)
        cpd_total_matched = sum(c["matched"] for c in cpd_comparisons)
        cpd_total_mismatched = sum(c["mismatched"] for c in cpd_comparisons)
        cpd_total_unmatched = sum(c["unmatched_upstream"] for c in cpd_comparisons)

        return {
            "report_version": REPORT_VERSION,
            "mode": "live",
            "status": "complete",
            "reason": "comparison_complete",
            "observed_at": utcnow(),
            "scope": {
                "since": since,
                "until": until_iso,
                "recent_since": recent_since,
                "sample_size": len(sample_rows),
                "sample_batches": len(batches),
                "cpd_types": list(CPD_SAMPLE_TYPES),
            },
            "schema_preflight": schema_info,
            "source_agreement": {
                "crimes_sample": {
                    "sampled": len(sample_rows),
                    "matched": crime_matched,
                    "mismatched": crime_mismatched,
                    "reclassified": crime_reclassified,
                    "missing_upstream": crime_missing_upstream,
                    "derived_centroids_excluded_from_coord_check": centroid_skipped_count,
                    "field_mismatches": crime_field_mismatches,
                },
                "cpd_shared_records": {
                    "sampled": cpd_total_sampled,
                    "present_locally": cpd_total_matched + cpd_total_mismatched,
                    "matched": cpd_total_matched,
                    "mismatched": cpd_total_mismatched,
                    "by_type": cpd_comparisons,
                },
            },
            "incompleteness_and_currency": {
                "crimes_scope_totals": {
                    "local_count": local_total["count"],
                    "upstream_count": upstream_total_count,
                    "local_minus_upstream": local_total["count"] - upstream_total_count,
                    "years_compared": len(all_years),
                    "years_matching_exactly": matching_years,
                    "year_differences": yearly_diffs,
                },
                "crimes_recent_window": {
                    "since": recent_since,
                    "until": until_iso,
                    "local_count": local_recent["count"],
                    "upstream_count": upstream_recent["count"],
                    "local_minus_upstream": local_recent["count"] - upstream_recent["count"],
                    "local_latest_date": local_total["latest_date"],
                    "upstream_latest_date": upstream_recent["latest_date"],
                },
                "cpd_recent_first_pages": {
                    "sampled": cpd_total_sampled,
                    "uncollected_new_upstream_rows": cpd_total_unmatched,
                },
            },
            "budget": {
                "logical_requests_made": logical_requests_made,
                "max_logical_requests": MAX_LOGICAL_REQUESTS,
                **budget.summary(),
            },
            "writes_performed": False,
            "note": (
                "Source agreement measures normalized field fidelity on records held in common. "
                "Incompleteness and currency measure uncollected recent rows or upstream revisions. "
                "Neither count equality nor sample agreement certifies full archive completeness, "
                "and upstream absence or reclassification never triggers automatic local deletion."
            ),
        }
    finally:
        conn.close()
