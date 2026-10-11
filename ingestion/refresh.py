"""Safe recurring refresh orchestration for Chicago Vehicle Atlas.

Supports daily (1-day) or true 72-hour (3-day) cadence with versioned, atomic private state
stored beside the SQLite database. Enforces global workflow and per-source lock ordering,
resumes fixed unfinished crime scopes before opening a 35-day overlap (expanded after
downtime), schedules CPD dates through a fair recent+repair queue with honest backlog counts,
backs up the database before writes via ``scripts/backup.py --db --output``, and runs
``geocode`` plus guarded local quality checks after committed writes (including partial runs).
"""

from __future__ import annotations

import calendar
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import CPD_SOURCE_ID, CRIME_SOURCE_ID
from .budget import (
    DEFAULT_CPD_MAX_ATTEMPTS,
    DEFAULT_CPD_MAX_SECONDS,
    DEFAULT_CRIME_MAX_ATTEMPTS,
    DEFAULT_CRIME_MAX_PAGES,
    DEFAULT_CRIME_MAX_SECONDS,
    MAX_COMBINED_ATTEMPTS,
    MAX_COMBINED_SECONDS,
    MIN_DELAY,
    BudgetExceeded,
    BudgetTracker,
    BudgetedHttpClient,
    validate_budget_overrides,
)
from .cpd import TransientSourceFault
from .crimes import DEFAULT_PAGE_SIZE, chicago_today, import_crimes
from .db import (
    DEFAULT_DB_PATH,
    ResumeMismatch,
    Run,
    SchemaMismatch,
    connect,
    find_resumable_run,
    recover_abandoned_runs,
    retired_through,
    signature_scope,
    stored_signature,
    utcnow,
)
from .geocode import geocode
from .http_client import AccessDenied, DEFAULT_TIMEOUT, RequestFailed
from .locks import LockUnavailable, source_lock, workflow_lock
from .normalize import ParseError
from . import quality as local_quality
from . import recheck as cpd_recheck

STATE_VERSION = "refresh-state/1"
VALID_INTERVAL_DAYS = (1, 3)
VALID_SOURCES = ("crimes", "cpd", "both")
DEFAULT_INTERVAL_DAYS = 1
DEFAULT_OVERLAP_DAYS = 35
DEFAULT_MAX_DATES = 5
MAX_MAX_DATES = 60

BACKUP_SCRIPT_REL = os.path.join("scripts", "backup.py")


class RefreshError(RuntimeError):
    """Sanitized operational failure during refresh preflight, backup, or execution."""

    def __init__(self, message: str, reason: str = "refresh_failed", exit_code: int = 2):
        super().__init__(message)
        self.reason = reason
        self.exit_code = exit_code


def state_path(db_path: str) -> str:
    """Path to the private refresh-state JSON beside the database."""
    absolute = os.path.abspath(db_path)
    directory = os.path.dirname(absolute)
    return os.path.join(
        directory,
        ".{}.refresh-state.json".format(os.path.basename(absolute)),
    )


def _empty_state() -> Dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "last_attempt_at": None,
        "last_attempt_scope": None,
        "last_success_at": None,
        "last_success_scope": None,
        "last_check_at": None,
        "last_check_scope": None,
        "maintenance_pending": False,
        "crimes": {
            "last_attempt_at": None,
            "last_attempt_run_id": None,
            "last_attempt_scope": None,
            "last_success_at": None,
            "last_success_run_id": None,
            "last_success_scope": None,
            "last_check_at": None,
            "last_check_scope": None,
            "operator_review_required": False,
            "latched_fault": None,
        },
        "cpd": {
            "last_attempt_at": None,
            "last_attempt_run_id": None,
            "last_attempt_dates": [],
            "last_success_at": None,
            "last_success_run_id": None,
            "last_success_dates": [],
            "last_check_at": None,
            "last_check_scope": None,
            "date_queue": [],
            "date_queue_run_id": None,
            "date_queue_history": {},
            "operator_review_required": False,
            "latched_fault": None,
        },
        "note": (
            "Private operational refresh state. Reconciled against database import_runs on load "
            "so a restored database never inherits phantom scopes from a newer state file."
        ),
    }


def load_raw_state(db_path: str) -> Dict[str, Any]:
    """Reads the private state file if present and valid, without touching or creating it."""
    path = state_path(db_path)
    if not os.path.exists(path):
        return _empty_state()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
            return _empty_state()
        base = _empty_state()
        for key in (
            "last_attempt_at",
            "last_attempt_scope",
            "last_success_at",
            "last_success_scope",
            "last_check_at",
            "last_check_scope",
            "maintenance_pending",
        ):
            if key in data:
                base[key] = data[key]
        if isinstance(data.get("crimes"), dict):
            base["crimes"].update(data["crimes"])
        if isinstance(data.get("cpd"), dict):
            base["cpd"].update(data["cpd"])
            if not isinstance(base["cpd"].get("date_queue_history"), dict):
                base["cpd"]["date_queue_history"] = {}
            if not isinstance(base["cpd"].get("date_queue"), list):
                base["cpd"]["date_queue"] = []
        return base
    except Exception:
        return _empty_state()


def save_state_atomic(db_path: str, state: Dict[str, Any]) -> None:
    """Atomically writes the private refresh state beside the database with mode 0600."""
    path = state_path(db_path)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = os.path.join(
        directory,
        ".tmp-{}-{}.json".format(os.path.basename(path), secrets.token_hex(6)),
    )
    payload = dict(state)
    payload["version"] = STATE_VERSION
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _parse_utc_timestamp(ts: Optional[str]) -> Optional[int]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def reconcile_state_with_db(conn: sqlite3.Connection, state: Dict[str, Any]) -> Dict[str, Any]:
    """Reconciles external refresh state against the actual database import_runs ledger.

    If a database was restored from an earlier backup, the external state file might name
    run IDs or scopes absent from the restored database, or runs that are not complete.
    Any claim not backed by truthful database ledger evidence is cleared. Never reconstructs
    operational success from an import's complete status alone, bypassing pending/failed maintenance.
    """
    reconciled = json.loads(json.dumps(state))
    run_rows = conn.execute(
        "SELECT rowid AS run_rowid, id, source_id, status, reason, started_at, heartbeat_at, "
        "finished_at, requested_from, requested_to, pages_committed, rows_seen, rows_written, "
        "query_signature, cursor, schema_version "
        "FROM import_runs ORDER BY started_at DESC, rowid DESC"
    ).fetchall()
    runs_by_id = {row["id"]: row for row in run_rows}
    has_any_runs = bool(runs_by_id)

    c_succ_invalidated = False
    p_succ_invalidated = False

    # 1. Reconcile crimes state against stored runs
    c_state = reconciled["crimes"]
    c_succ_id = c_state.get("last_success_run_id")
    if c_succ_id:
        c_row = runs_by_id.get(c_succ_id)
        valid_c_succ = False
        if c_row and c_row["source_id"] == CRIME_SOURCE_ID and c_row["status"] == "complete":
            if c_row["finished_at"]:
                try:
                    c_sig = stored_signature(c_row)
                    if signature_scope(c_sig) == "":
                        c_retired = retired_through(conn, CRIME_SOURCE_ID)
                        if c_retired is None or int(c_row["run_rowid"]) > c_retired:
                            valid_c_succ = True
                except Exception:
                    valid_c_succ = False
        if not valid_c_succ:
            c_succ_invalidated = True
            c_state["last_success_run_id"] = None
            c_state["last_success_at"] = None
            c_state["last_success_scope"] = None
    elif has_any_runs and (c_state.get("last_success_at") or c_state.get("last_success_scope")):
        # On a database with runs, crimes success without a valid run ID is invalid
        c_succ_invalidated = True
        c_state["last_success_at"] = None
        c_state["last_success_scope"] = None

    c_att_id = c_state.get("last_attempt_run_id")
    if c_att_id and (c_att_id not in runs_by_id or runs_by_id[c_att_id]["source_id"] != CRIME_SOURCE_ID):
        c_state["last_attempt_run_id"] = None
        c_state["last_attempt_at"] = None
        c_state["last_attempt_scope"] = None

    if c_succ_invalidated:
        # DB rollback detected for crimes: clear post-restore attempt anchor so restored run is eligible
        c_state["last_attempt_run_id"] = None
        c_state["last_attempt_at"] = None
        c_state["last_attempt_scope"] = None
        c_state["operator_review_required"] = False
        c_state["latched_fault"] = None

    # 2. Reconcile CPD state against stored runs
    cpd_state = reconciled["cpd"]
    p_succ_id = cpd_state.get("last_success_run_id")
    if p_succ_id:
        p_row = runs_by_id.get(p_succ_id)
        valid_p_succ = False
        if p_row and p_row["source_id"] == CPD_SOURCE_ID and p_row["status"] == "complete":
            if p_row["finished_at"]:
                try:
                    p_sig = stored_signature(p_row)
                    if cpd_recheck.is_recheck_signature(p_sig):
                        p_retired = retired_through(conn, CPD_SOURCE_ID)
                        if p_retired is None or int(p_row["run_rowid"]) > p_retired:
                            p_cur = json.loads(p_row["cursor"]) if p_row["cursor"] else {}
                            p_dates = cpd_recheck.parse_date_results(p_cur.get("dates"))
                            succ_dates = cpd_state.get("last_success_dates") or []
                            if all(
                                dt in p_dates
                                and p_dates[dt].get("status") == cpd_recheck.STATUS_VERIFIED
                                and not p_dates[dt].get("interrupted")
                                for dt in succ_dates
                            ):
                                valid_p_succ = True
                except Exception:
                    valid_p_succ = False
        if not valid_p_succ:
            p_succ_invalidated = True
            cpd_state["last_success_run_id"] = None
            cpd_state["last_success_at"] = None
            cpd_state["last_success_dates"] = []
    elif has_any_runs and (cpd_state.get("last_success_at") or cpd_state.get("last_success_dates")):
        p_succ_invalidated = True
        cpd_state["last_success_at"] = None
        cpd_state["last_success_dates"] = []

    p_att_id = cpd_state.get("last_attempt_run_id")
    if p_att_id and (p_att_id not in runs_by_id or runs_by_id[p_att_id]["source_id"] != CPD_SOURCE_ID):
        cpd_state["last_attempt_run_id"] = None
        cpd_state["last_attempt_at"] = None
        cpd_state["last_attempt_dates"] = []

    if p_succ_invalidated:
        cpd_state["last_attempt_run_id"] = None
        cpd_state["last_attempt_at"] = None
        cpd_state["last_attempt_dates"] = []
        cpd_state["last_check_at"] = None
        cpd_state["last_check_scope"] = None
        cpd_state["date_queue"] = []
        cpd_state["date_queue_run_id"] = None
        cpd_state["operator_review_required"] = False
        cpd_state["latched_fault"] = None

    q_run_id = cpd_state.get("date_queue_run_id")
    if q_run_id and (
        q_run_id not in runs_by_id
        or runs_by_id[q_run_id]["source_id"] != CPD_SOURCE_ID
        or not cpd_recheck.is_recheck_run(runs_by_id[q_run_id])
    ):
        cpd_state["date_queue_run_id"] = None
        cpd_state["date_queue"] = []

    raw_queue = cpd_state.get("date_queue")
    clean_queue: List[str] = []
    seen_queue: Set[str] = set()
    if isinstance(raw_queue, list):
        for dt_item in raw_queue:
            if isinstance(dt_item, str) and dt_item not in seen_queue:
                try:
                    cpd_recheck.day_number(dt_item)
                    clean_queue.append(dt_item)
                    seen_queue.add(dt_item)
                except ValueError:
                    continue
    cpd_state["date_queue"] = clean_queue

    # 3. Validate date_queue_history against stored recheck runs and non-interrupted verdicts
    history = cpd_state.get("date_queue_history") or {}
    clean_history: Dict[str, Any] = {}
    recheck_runs_list = [
        r for r in run_rows
        if r["source_id"] == CPD_SOURCE_ID and cpd_recheck.is_recheck_run(r)
    ]
    for dt_key, entry in history.items():
        if not isinstance(entry, dict):
            continue
        try:
            cpd_recheck.day_number(dt_key)
        except ValueError:
            continue

        rid = entry.get("last_run_id")
        if rid:
            if rid not in runs_by_id:
                continue
            r_row = runs_by_id[rid]
            if r_row["source_id"] != CPD_SOURCE_ID or not cpd_recheck.is_recheck_run(r_row):
                continue
            try:
                r_cur = json.loads(r_row["cursor"]) if r_row["cursor"] else {}
                r_dates = cpd_recheck.parse_date_results(r_cur.get("dates"))
                dt_entry = r_dates.get(dt_key)
                if not cpd_recheck._is_completed_verdict(dt_key, dt_entry):
                    continue
                exp_status = entry.get("last_status")
                if exp_status and dt_entry.get("status") != exp_status:
                    continue
            except Exception:
                continue

        # Count actual distinct completed non-interrupted verdicts in DB for this date
        actual_verdicts = 0
        for r_row in recheck_runs_list:
            try:
                r_cur = json.loads(r_row["cursor"]) if r_row["cursor"] else {}
                r_dates = cpd_recheck.parse_date_results(r_cur.get("dates"))
                d_rec = r_dates.get(dt_key)
                if cpd_recheck._is_completed_verdict(dt_key, d_rec):
                    actual_verdicts += 1
            except Exception:
                pass

        if has_any_runs and actual_verdicts == 0:
            continue

        att_count = int(entry.get("attempts", 0) or 0)
        if has_any_runs and actual_verdicts > 0:
            att_count = min(att_count, actual_verdicts) if att_count > 0 else actual_verdicts
        entry["attempts"] = max(1, att_count)
        clean_history[dt_key] = entry

    cpd_state["date_queue_history"] = clean_history

    # Validate private no-work check state against current database eligibility
    chk_at = cpd_state.get("last_check_at")
    chk_scope = cpd_state.get("last_check_scope")
    if chk_at or chk_scope:
        valid_chk = False
        if chk_at and isinstance(chk_scope, dict):
            chk_reason = chk_scope.get("reason")
            chk_cov_id = chk_scope.get("coverage_run_id")
            try:
                curr_plan = plan_cpd_queue(conn, reconciled, max_dates=DEFAULT_MAX_DATES)
                if chk_reason == "no_coverage_run":
                    if not curr_plan.get("available") and curr_plan.get("reason") == "no_coverage_run":
                        valid_chk = True
                elif chk_reason in ("no_results", "no_eligible_dates"):
                    if (
                        curr_plan.get("available")
                        and curr_plan.get("coverage_run_id") == chk_cov_id
                        and not curr_plan.get("selected_dates")
                    ):
                        valid_chk = True
            except Exception:
                valid_chk = False
        if not valid_chk:
            cpd_state["last_check_at"] = None
            cpd_state["last_check_scope"] = None
            reconciled["last_check_at"] = None
            reconciled["last_check_scope"] = None

    # 4. Top-level timestamps reconciliation
    if reconciled.get("maintenance_pending") or c_succ_invalidated or p_succ_invalidated:
        reconciled["last_success_at"] = None
        reconciled["last_success_scope"] = None
    else:
        top_scope = reconciled.get("last_success_scope")
        req_sources = top_scope.get("sources") if isinstance(top_scope, dict) else "both"
        c_ts = c_state.get("last_success_at")
        p_ts = cpd_state.get("last_success_at")
        if req_sources == "both":
            if c_ts and p_ts:
                reconciled["last_success_at"] = min(c_ts, p_ts)
            else:
                reconciled["last_success_at"] = None
                reconciled["last_success_scope"] = None
        elif req_sources == "crimes":
            reconciled["last_success_at"] = c_ts
            if not c_ts:
                reconciled["last_success_scope"] = None
        elif req_sources == "cpd":
            reconciled["last_success_at"] = p_ts
            if not p_ts:
                reconciled["last_success_scope"] = None
        else:
            reconciled["last_success_at"] = None
            reconciled["last_success_scope"] = None

    if c_succ_invalidated and p_succ_invalidated:
        reconciled["last_attempt_at"] = None
        reconciled["last_attempt_scope"] = None

    return reconciled


def check_source_cadence(
    source_state: Dict[str, Any],
    interval_days: int,
    force: bool = False,
    now_epoch: Optional[float] = None,
) -> Dict[str, Any]:
    now_sec = int(now_epoch if now_epoch is not None else time.time())
    required_seconds = interval_days * 86400

    if not force and source_state.get("operator_review_required"):
        return {
            "due": False,
            "forced": False,
            "interval_days": interval_days,
            "interval_seconds": required_seconds,
            "latched_fault": source_state.get("latched_fault"),
            "reason": "operator_review_required",
            "seconds_until_due": required_seconds,
        }

    succ_ts = _parse_utc_timestamp(source_state.get("last_success_at"))
    att_ts = _parse_utc_timestamp(source_state.get("last_attempt_at"))
    chk_ts = _parse_utc_timestamp(source_state.get("last_check_at"))

    if force:
        return {
            "due": True,
            "forced": True,
            "interval_days": interval_days,
            "interval_seconds": required_seconds,
            "seconds_since_last_success": max(0, now_sec - succ_ts) if succ_ts else None,
            "seconds_since_last_attempt": max(0, now_sec - att_ts) if att_ts else None,
            "seconds_until_due": 0,
        }

    if not succ_ts and not att_ts and not chk_ts:
        return {
            "due": True,
            "forced": False,
            "interval_days": interval_days,
            "interval_seconds": required_seconds,
            "seconds_since_last_success": None,
            "seconds_since_last_attempt": None,
            "seconds_until_due": 0,
        }

    anchor = max(succ_ts or 0, att_ts or 0, chk_ts or 0)
    elapsed = max(0, now_sec - anchor)
    is_due = elapsed >= required_seconds
    return {
        "due": is_due,
        "forced": False,
        "interval_days": interval_days,
        "interval_seconds": required_seconds,
        "seconds_since_last_success": max(0, now_sec - succ_ts) if succ_ts else None,
        "seconds_since_last_attempt": max(0, now_sec - att_ts) if att_ts else None,
        "seconds_until_due": 0 if is_due else (required_seconds - elapsed),
    }


def check_cadence(
    state: Dict[str, Any],
    interval_days: int,
    sources: str,
    force: bool = False,
    now_epoch: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluates whether a refresh is due under 1-day (24h) or 3-day (true 72h) cadence."""
    if interval_days not in VALID_INTERVAL_DAYS:
        raise ValueError("interval_days must be 1 or 3")
    now_sec = int(now_epoch if now_epoch is not None else time.time())
    required_seconds = interval_days * 86400

    crimes_cadence = (
        check_source_cadence(state.get("crimes", {}), interval_days, force=force, now_epoch=now_epoch)
        if sources in ("crimes", "both")
        else None
    )
    cpd_cadence = (
        check_source_cadence(state.get("cpd", {}), interval_days, force=force, now_epoch=now_epoch)
        if sources in ("cpd", "both")
        else None
    )

    sources_due: List[str] = []
    if crimes_cadence and crimes_cadence["due"]:
        sources_due.append("crimes")
    if cpd_cadence and cpd_cadence["due"]:
        sources_due.append("cpd")

    is_overall_due = bool(force or sources_due)

    rem_list = []
    if crimes_cadence and not crimes_cadence["due"]:
        rem_list.append(crimes_cadence["seconds_until_due"])
    if cpd_cadence and not cpd_cadence["due"]:
        rem_list.append(cpd_cadence["seconds_until_due"])

    seconds_until_due = 0 if is_overall_due else (min(rem_list) if rem_list else 0)

    succ_epochs = []
    if sources in ("crimes", "both"):
        ts = _parse_utc_timestamp(state.get("crimes", {}).get("last_success_at"))
        if ts is not None:
            succ_epochs.append(ts)
    if sources in ("cpd", "both"):
        ts = _parse_utc_timestamp(state.get("cpd", {}).get("last_success_at"))
        if ts is not None:
            succ_epochs.append(ts)
    min_succ = min(succ_epochs) if succ_epochs else None
    elapsed_succ = max(0, now_sec - min_succ) if min_succ is not None else None

    return {
        "due": is_overall_due,
        "forced": bool(force),
        "interval_days": interval_days,
        "interval_seconds": required_seconds,
        "sources_due": sources_due,
        "sources_requested": sources,
        "crimes_cadence": crimes_cadence,
        "cpd_cadence": cpd_cadence,
        "seconds_since_last_success": elapsed_succ,
        "seconds_until_due": seconds_until_due,
    }


def plan_crime_scope(
    conn: sqlite3.Connection,
    state: Dict[str, Any],
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Determines the crime import scope.

    1. Checks for the latest resumable run for the broad scope via db.find_resumable_run.
       Reuses recorded bounds and page size, validates the stored signature, and fails
       visibly on incompatibility. Newer completed runs supersede older partial runs.
    2. Otherwise, a new 35-day overlap scope is planned ending on Chicago today,
       expanded backwards if downtime left loaded events or completed imports older than 35 days.
    """
    current_day = today or chicago_today()
    today_iso = current_day.isoformat()

    unfinished = find_resumable_run(conn, CRIME_SOURCE_ID, "")
    if unfinished is not None:
        stored = stored_signature(unfinished)
        since = unfinished["requested_from"] or stored.get("since")
        until = unfinished["requested_to"] or stored.get("until")
        page_size = stored.get("page_size", DEFAULT_PAGE_SIZE)
        if (
            not since
            or not until
            or not isinstance(since, str)
            or not isinstance(until, str)
            or not isinstance(page_size, int)
            or isinstance(page_size, bool)
            or page_size < 1
            or page_size > 50000
        ):
            raise ResumeMismatch(
                "unfinished crime run has invalid recorded bounds; rerun with --refresh to start a new run"
            )
        from .crimes import query_signature as make_crime_signature

        expected_sig = make_crime_signature(since, until, page_size)
        if stored != expected_sig:
            raise ResumeMismatch(
                "an unfinished run for this source used different query signature settings; "
                "rerun with --refresh to start a new run"
            )
        return {
            "mode": "resume_unfinished",
            "resume_run_id": unfinished["id"],
            "since": since,
            "until": until,
            "refresh": False,
            "max_pages": DEFAULT_CRIME_MAX_PAGES,
            "page_size": page_size,
        }

    overlap_start = (current_day - timedelta(days=DEFAULT_OVERLAP_DAYS)).isoformat()
    candidates = [overlap_start]

    last_succ_scope = state.get("crimes", {}).get("last_success_scope")
    if isinstance(last_succ_scope, dict) and isinstance(last_succ_scope.get("until"), str):
        try:
            prev_until = date.fromisoformat(last_succ_scope["until"])
            candidates.append((prev_until - timedelta(days=7)).isoformat())
        except ValueError:
            pass

    # Check latest completed crime run in import_runs for downtime catch-up
    latest_comp = conn.execute(
        "SELECT requested_to, query_signature FROM import_runs "
        "WHERE source_id = ? AND status = 'complete' "
        "ORDER BY started_at DESC, rowid DESC LIMIT 1",
        (CRIME_SOURCE_ID,),
    ).fetchone()
    if latest_comp:
        prev_until_str = latest_comp["requested_to"]
        if not prev_until_str:
            try:
                prev_until_str = stored_signature(latest_comp).get("until")
            except Exception:
                pass
        if isinstance(prev_until_str, str):
            try:
                pu = date.fromisoformat(prev_until_str)
                candidates.append((pu - timedelta(days=7)).isoformat())
            except ValueError:
                pass

    max_loaded_row = conn.execute(
        "SELECT MAX(occurred_date) AS max_date FROM events WHERE source_id = ?",
        (CRIME_SOURCE_ID,),
    ).fetchone()
    if max_loaded_row and max_loaded_row["max_date"]:
        try:
            max_loaded = date.fromisoformat(max_loaded_row["max_date"])
            candidates.append((max_loaded - timedelta(days=7)).isoformat())
        except ValueError:
            pass

    since_iso = min(candidates)
    if since_iso > today_iso:
        since_iso = overlap_start

    return {
        "mode": "overlap_window",
        "resume_run_id": None,
        "since": since_iso,
        "until": today_iso,
        "refresh": True,
        "max_pages": DEFAULT_CRIME_MAX_PAGES,
        "page_size": DEFAULT_PAGE_SIZE,
    }


def plan_cpd_queue(
    conn: sqlite3.Connection,
    state: Dict[str, Any],
    max_dates: int = DEFAULT_MAX_DATES,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Plans a fair CPD catch-up and repair queue from recent and rebuild-affected dates."""
    current_day = (today or chicago_today()).isoformat()
    history: Dict[str, Any] = state.get("cpd", {}).get("date_queue_history") or {}

    try:
        run = cpd_recheck.coverage_run(conn)
    except cpd_recheck.NoCoverageRun:
        return {
            "available": False,
            "reason": "no_coverage_run",
            "coverage_run_id": None,
            "selected_dates": [],
            "selected_recent_dates": [],
            "eligible_dates": [],
            "floor_rows": 0,
            "backlog": {
                "recent_dates": 0,
                "repair_dates": 0,
                "retired_dates": 0,
                "total_eligible": 0,
                "total": 0,
            },
        }

    frontier = run.cursor.get("frontier_date")
    valid_frontier = frontier if isinstance(frontier, str) else None
    try:
        if valid_frontier:
            cpd_recheck.day_number(valid_frontier)
    except ValueError:
        valid_frontier = None

    verified = cpd_recheck.verified_dates(conn)
    first_seen = cpd_recheck.coverage_first_seen(conn, run)
    repair_candidates = cpd_recheck.candidate_dates(
        first_seen, valid_frontier, verified, limit=None
    )

    recent_candidates: List[str] = []
    retired_list: List[str] = []
    if valid_frontier and cpd_recheck.boundary_reached(run):
        settled = cpd_recheck.settled_dates(conn, cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS)
        unv_attempts = cpd_recheck.unverified_attempts(conn)
        retired_set = cpd_recheck.retired_dates(
            valid_frontier,
            current_day,
            settled,
            cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS,
            unv_attempts,
        )
        retired_list = sorted(retired_set)
        recent_candidates = cpd_recheck.recent_dates(
            valid_frontier,
            current_day,
            settled,
            cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS,
            retired_set,
        )

    recent_set = set(recent_candidates)
    repair_only = [d for d in repair_candidates if d not in recent_set]
    eligible_set = recent_set | set(repair_only)

    def _bootstrap_key(d: str) -> Tuple[int, str, int]:
        meta = history.get(d) if isinstance(history.get(d), dict) else {}
        att = int(meta.get("attempts", 0) or 0)
        last_at = str(meta.get("last_attempt_at") or "")
        return (att, last_at, cpd_recheck.day_number(d))

    stored_queue = state.get("cpd", {}).get("date_queue")
    kept_queue: List[str] = []
    seen_in_queue: Set[str] = set()
    if isinstance(stored_queue, list):
        for d in stored_queue:
            if isinstance(d, str) and d in eligible_set and d not in seen_in_queue:
                kept_queue.append(d)
                seen_in_queue.add(d)

    missing_recent = sorted(
        [d for d in recent_candidates if d not in seen_in_queue],
        key=_bootstrap_key,
    )
    missing_repair = sorted(
        [d for d in repair_only if d not in seen_in_queue],
        key=_bootstrap_key,
    )

    interleaved_missing: List[str] = []
    i_rec, i_rep = 0, 0
    while i_rec < len(missing_recent) or i_rep < len(missing_repair):
        if i_rec < len(missing_recent):
            interleaved_missing.append(missing_recent[i_rec])
            i_rec += 1
        if i_rep < len(missing_repair):
            interleaved_missing.append(missing_repair[i_rep])
            i_rep += 1

    if not kept_queue:
        def _combined_bootstrap_key(item: Tuple[int, str]) -> Tuple[int, str, int]:
            idx, d = item
            meta = history.get(d) if isinstance(history.get(d), dict) else {}
            att = int(meta.get("attempts", 0) or 0)
            last_at = str(meta.get("last_attempt_at") or "")
            return (att, last_at, idx)

        interleaved_missing = [
            d for _, d in sorted(enumerate(interleaved_missing), key=_combined_bootstrap_key)
        ]

    fifo_queue = kept_queue + interleaved_missing
    limit = max(1, int(max_dates))

    if limit == 1 or len(fifo_queue) <= limit:
        selected = list(fifo_queue[:limit])
        fair_queue = list(fifo_queue)
    else:
        last_attempted_set = set(state.get("cpd", {}).get("last_attempt_dates") or [])
        fresh_candidates = [
            d
            for d in recent_candidates
            if int((history.get(d) if isinstance(history.get(d), dict) else {}).get("attempts", 0) or 0) == 0
            and (d not in seen_in_queue or d not in last_attempted_set)
        ]
        if fresh_candidates:
            fresh_date = max(fresh_candidates, key=cpd_recheck.day_number)
            backlog_slots = [d for d in fifo_queue if d != fresh_date][: limit - 1]
            selected = backlog_slots + [fresh_date]
            selected_set = set(selected)
            fair_queue = selected + [d for d in fifo_queue if d not in selected_set]
        else:
            selected = list(fifo_queue[:limit])
            fair_queue = list(fifo_queue)

    selected_recent = [d for d in selected if d in recent_set]

    floor_rows = 0
    if selected_recent and valid_frontier and cpd_recheck.boundary_reached(run):
        floor_rows = max(cpd_recheck.day_rows_ceiling(conn, d) for d in selected_recent)
    cost_plan = cpd_recheck.plan(
        conn,
        selected,
        floor=floor_rows,
        retired=len(retired_list),
        floor_dates=set(selected_recent),
    )

    return {
        "available": True,
        "reason": "ready" if selected else "no_results",
        "coverage_run_id": run.id,
        "selected_dates": selected,
        "selected_recent_dates": selected_recent,
        "eligible_dates": fair_queue,
        "floor_rows": floor_rows,
        "estimated_cost": cost_plan["totals"],
        "backlog": {
            "recent_dates": len(recent_candidates),
            "repair_dates": len(repair_only),
            "retired_dates": len(retired_list),
            "total_eligible": len(fair_queue),
            "total": len(fair_queue),
            "remaining_after_selection": max(0, len(fair_queue) - len(selected)),
        },
    }


def _wall_utc_iso(wall_now_fn: Optional[Callable[[], float]] = None) -> str:
    if wall_now_fn is None or wall_now_fn is time.time:
        return utcnow()
    try:
        val = float(wall_now_fn())
        return datetime.fromtimestamp(val, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return utcnow()


def _open_readonly_snapshot(db_path: str) -> sqlite3.Connection:
    """Opens a guarded read-only snapshot using local_quality preflight checks."""
    absolute = os.path.abspath(db_path)
    try:
        conn, _ = local_quality._open_snapshot(
            absolute,
            local_quality.DEFAULT_BUSY_TIMEOUT_MS,
            lambda: 0,
        )
    except local_quality._QualityAbort as abort:
        raise RefreshError(
            "cannot open database for refresh preflight ({})".format(abort.reason),
            reason=abort.reason,
            exit_code=2,
        )
    except sqlite3.Error:
        raise RefreshError(
            "cannot open database for refresh preflight (open_failed)",
            reason="open_failed",
            exit_code=2,
        )
    conn.row_factory = sqlite3.Row
    return conn


def run_backup_before_write(
    db_path: str,
    backup_runner: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """Invokes deployment scripts/backup.py --db <db> --output <unique_path> before writes."""
    abs_db = os.path.abspath(db_path)
    backup_dir = os.path.join(os.path.dirname(abs_db), "backups")
    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output_path = os.path.join(
        backup_dir,
        "cva-backup-{}-{}.sqlite".format(stamp, secrets.token_hex(4)),
    )

    if backup_runner is not None:
        backup_runner(abs_db, output_path)
        return {"status": "ok", "output_created": True}

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script_path = os.path.join(repo_root, BACKUP_SCRIPT_REL)
    if not os.path.isfile(script_path):
        raise RefreshError(
            "backup helper scripts/backup.py is missing; refusing to write without backup",
            reason="backup_failed",
            exit_code=2,
        )

    cmd = [sys.executable, "-B", "-s", script_path, "--db", abs_db, "--output", output_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RefreshError(
            "pre-write database backup failed with exit code {}".format(proc.returncode),
            reason="backup_failed",
            exit_code=2,
        )
    return {"status": "ok", "output_created": True}


def run_refresh(
    db_path: str = DEFAULT_DB_PATH,
    interval_days: int = DEFAULT_INTERVAL_DAYS,
    dry_run: bool = False,
    force: bool = False,
    sources: str = "both",
    max_dates: int = DEFAULT_MAX_DATES,
    max_requests: Optional[int] = None,
    max_seconds: Optional[float] = None,
    delay: float = MIN_DELAY,
    timeout: float = DEFAULT_TIMEOUT,
    should_stop: Optional[Callable[[], bool]] = None,
    now_fn: Callable[[], float] = time.monotonic,
    wall_now_fn: Callable[[], float] = time.time,
    sleep_fn: Callable[[float], None] = time.sleep,
    opener: Optional[Any] = None,
    backup_runner: Optional[Callable[[str, str], None]] = None,
    log: Callable[[str], None] = lambda msg: None,
) -> Dict[str, Any]:
    """Executes or plans a bounded, lock-serialized refresh run."""
    if interval_days not in VALID_INTERVAL_DAYS:
        raise ValueError("interval_days must be 1 or 3")
    if sources not in VALID_SOURCES:
        raise ValueError("sources must be crimes, cpd, or both")
    if max_dates < 1 or max_dates > MAX_MAX_DATES:
        raise ValueError("max_dates must be between 1 and {}".format(MAX_MAX_DATES))

    combined_requests, combined_seconds = validate_budget_overrides(max_requests, max_seconds)
    effective_delay = max(MIN_DELAY, float(delay))
    stop_cb = should_stop or (lambda: False)
    today = chicago_today()

    # Preflight database via guarded read-only snapshot first
    ro_conn = _open_readonly_snapshot(db_path)
    try:
        raw_state = load_raw_state(db_path)
        state = reconcile_state_with_db(ro_conn, raw_state)
        cadence = check_cadence(
            state, interval_days=interval_days, sources=sources, force=force, now_epoch=wall_now_fn()
        )
        crime_plan = (
            plan_crime_scope(ro_conn, state, today=today)
            if sources in ("crimes", "both")
            else None
        )
        cpd_plan = (
            plan_cpd_queue(ro_conn, state, max_dates=max_dates, today=today)
            if sources in ("cpd", "both")
            else None
        )
    finally:
        ro_conn.close()

    crime_budget_att = (
        min(DEFAULT_CRIME_MAX_ATTEMPTS, combined_requests)
        if sources in ("crimes", "both")
        else 0
    )
    crime_budget_sec = (
        min(DEFAULT_CRIME_MAX_SECONDS, combined_seconds)
        if sources in ("crimes", "both")
        else 0.0
    )
    cpd_budget_att = (
        min(DEFAULT_CPD_MAX_ATTEMPTS, combined_requests)
        if sources in ("cpd", "both")
        else 0
    )
    cpd_budget_sec = (
        min(DEFAULT_CPD_MAX_SECONDS, combined_seconds)
        if sources in ("cpd", "both")
        else 0.0
    )

    if dry_run:
        return {
            "mode": "dry_run",
            "status": "planned",
            "reason": "dry_run" if cadence["due"] else "not_due",
            "sources_requested": sources,
            "cadence": cadence,
            "budgets": {
                "combined_max_attempts": combined_requests,
                "combined_max_seconds": combined_seconds,
                "crimes_max_attempts": crime_budget_att,
                "crimes_max_seconds": crime_budget_sec,
                "cpd_max_attempts": cpd_budget_att,
                "cpd_max_seconds": cpd_budget_sec,
                "max_attempts_per_request": 2,
                "delay_seconds": effective_delay,
            },
            "crimes_plan": crime_plan,
            "cpd_plan": cpd_plan,
            "writes_performed": False,
        }

    if not cadence["due"]:
        return {
            "mode": "live",
            "status": "skipped",
            "reason": "not_due",
            "sources_requested": sources,
            "cadence": cadence,
            "crimes_plan": crime_plan,
            "cpd_plan": cpd_plan,
            "writes_performed": False,
        }

    shared_budget = BudgetTracker(
        max_attempts=combined_requests,
        max_seconds=combined_seconds,
        delay=effective_delay,
        now_fn=now_fn,
        sleep_fn=sleep_fn,
    )

    with workflow_lock(db_path):
        # Re-check under the workflow lock
        ro_conn = _open_readonly_snapshot(db_path)
        try:
            state = reconcile_state_with_db(ro_conn, load_raw_state(db_path))
            cadence = check_cadence(
                state, interval_days=interval_days, sources=sources, force=force, now_epoch=wall_now_fn()
            )
            if not cadence["due"]:
                return {
                    "mode": "live",
                    "status": "skipped",
                    "reason": "not_due",
                    "sources_requested": sources,
                    "cadence": cadence,
                    "writes_performed": False,
                }
            crime_plan = (
                plan_crime_scope(ro_conn, state, today=today)
                if sources in ("crimes", "both")
                else None
            )
            cpd_plan = (
                plan_cpd_queue(ro_conn, state, max_dates=max_dates, today=today)
                if sources in ("cpd", "both")
                else None
            )
        finally:
            ro_conn.close()

        sources_to_run = cadence["sources_due"] if not force else (
            ["crimes", "cpd"] if sources == "both" else [sources]
        )

        crimes_due = "crimes" in sources_to_run and crime_plan is not None
        cpd_due = "cpd" in sources_to_run and cpd_plan is not None
        cpd_has_work = bool(cpd_due and cpd_plan.get("available") and cpd_plan.get("selected_dates"))

        crimes_result: Optional[Dict[str, Any]] = None
        cpd_result: Optional[Dict[str, Any]] = None
        geocode_result: Optional[Dict[str, Any]] = None
        quality_result: Optional[Dict[str, Any]] = None
        committed_writes = False
        fatal_error: Optional[BaseException] = None

        crime_completed_info: Optional[Tuple[str, str, str]] = None
        cpd_completed_info: Optional[Tuple[str, List[str]]] = None
        now_ts = _wall_utc_iso(wall_now_fn)

        if cpd_due and not cpd_has_work:
            cpd_no_work_reason = (
                cpd_plan.get("reason", "no_results")
                if (cpd_plan and not cpd_plan.get("available"))
                else "no_results"
            )
            state["cpd"]["last_check_at"] = now_ts
            state["cpd"]["last_check_scope"] = {
                "reason": cpd_no_work_reason,
                "coverage_run_id": cpd_plan.get("coverage_run_id") if cpd_plan else None,
            }
            cpd_result = {
                "status": "skipped",
                "reason": cpd_no_work_reason,
                "dates_requested": 0,
                "pages_committed": 0,
                "rows_written": 0,
                "backlog": cpd_plan.get("backlog", {}) if cpd_plan else {},
            }

        had_prior_maintenance_pending = bool(state.get("maintenance_pending"))
        needs_writes = crimes_due or cpd_has_work or had_prior_maintenance_pending

        if not needs_writes:
            if force:
                state["crimes"]["operator_review_required"] = False
                state["crimes"]["latched_fault"] = None
                state["cpd"]["operator_review_required"] = False
                state["cpd"]["latched_fault"] = None
            state["last_check_at"] = now_ts
            state["last_check_scope"] = {"sources": sources, "interval_days": interval_days}
            save_state_atomic(db_path, state)
            return {
                "mode": "live",
                "status": "skipped",
                "reason": cpd_result.get("reason", "no_eligible_work") if cpd_result else "no_eligible_work",
                "sources_requested": sources,
                "cadence": cadence,
                "crimes_plan": crime_plan,
                "cpd_plan": cpd_plan,
                "crimes": crimes_result,
                "cpd": cpd_result,
                "writes_performed": False,
                "budget": shared_budget.summary(),
            }

        # Pre-write backup
        backup_info = run_backup_before_write(db_path, backup_runner=backup_runner)

        # Operator override via force clears latched faults
        if force:
            state["crimes"]["operator_review_required"] = False
            state["crimes"]["latched_fault"] = None
            state["cpd"]["operator_review_required"] = False
            state["cpd"]["latched_fault"] = None

        attempt_ts = _wall_utc_iso(wall_now_fn)
        state["last_attempt_at"] = attempt_ts
        state["last_attempt_scope"] = {"sources": sources, "interval_days": interval_days}
        state["maintenance_pending"] = True
        save_state_atomic(db_path, state)

        conn = connect(db_path)
        try:
            # --- Source 1: chicago-crimes ---
            if crimes_due and crime_plan is not None:
                with source_lock(db_path, CRIME_SOURCE_ID):
                    recover_abandoned_runs(conn, CRIME_SOURCE_ID)
                    c_budget = BudgetTracker(
                        max_attempts=DEFAULT_CRIME_MAX_ATTEMPTS,
                        max_seconds=DEFAULT_CRIME_MAX_SECONDS,
                        delay=effective_delay,
                        now_fn=now_fn,
                        sleep_fn=sleep_fn,
                        parent=shared_budget,
                    )
                    headers: Dict[str, str] = {}
                    token = os.environ.get("SOCRATA_APP_TOKEN", "").strip()
                    if token:
                        headers["X-App-Token"] = token
                    c_client = BudgetedHttpClient(
                        budget=c_budget,
                        base_timeout=min(timeout, 30.0),
                        should_stop=stop_cb,
                        opener=opener,
                        extra_headers=headers,
                    )
                    state["crimes"]["last_attempt_at"] = attempt_ts
                    state["crimes"]["last_attempt_run_id"] = None
                    state["crimes"]["last_attempt_scope"] = {
                        "since": crime_plan["since"],
                        "until": crime_plan["until"],
                    }
                    save_state_atomic(db_path, state)

                    reg_c_id: Optional[str] = None
                    init_c_pages = 0
                    init_c_seen = 0
                    init_c_written = 0

                    def _on_crime_run_start(run_obj: Run) -> None:
                        nonlocal reg_c_id, init_c_pages, init_c_seen, init_c_written
                        reg_c_id = run_obj.id
                        init_c_pages = int(run_obj.pages_committed)
                        init_c_seen = int(run_obj.rows_seen)
                        init_c_written = int(run_obj.rows_written)
                        state["crimes"]["last_attempt_run_id"] = reg_c_id
                        save_state_atomic(db_path, state)

                    try:
                        c_summary = import_crimes(
                            conn,
                            c_client,
                            since=crime_plan["since"],
                            until=crime_plan["until"],
                            page_size=crime_plan["page_size"],
                            max_pages=crime_plan["max_pages"],
                            refresh=crime_plan["refresh"],
                            should_stop=stop_cb,
                            log=log,
                            preflight=True,
                            on_run_start=_on_crime_run_start,
                        )
                        run_row = conn.execute(
                            "SELECT pages_committed, rows_seen, rows_written FROM import_runs WHERE id = ?",
                            (c_summary["run_id"],),
                        ).fetchone()
                        delta_pages = max(0, int(run_row["pages_committed"] or 0) - init_c_pages)
                        delta_seen = max(0, int(run_row["rows_seen"] or 0) - init_c_seen)
                        delta_written = max(0, int(run_row["rows_written"] or 0) - init_c_written)
                        if delta_pages > 0 or delta_written > 0:
                            committed_writes = True

                        crimes_result = {
                            "status": c_summary["status"],
                            "reason": c_summary["reason"],
                            "run_id": c_summary["run_id"],
                            "pages_committed": delta_pages,
                            "rows_seen": delta_seen,
                            "rows_written": delta_written,
                            "requested_from": c_summary["requested_from"],
                            "requested_to": c_summary["requested_to"],
                            "budget": c_budget.summary(),
                        }
                        if c_summary["status"] == "complete":
                            crime_completed_info = (
                                c_summary["run_id"],
                                c_summary["requested_from"],
                                c_summary["requested_to"],
                            )
                        save_state_atomic(db_path, state)
                    except BudgetExceeded as exc:
                        delta_pages = 0
                        delta_seen = 0
                        delta_written = 0
                        if reg_c_id:
                            run_row = conn.execute(
                                "SELECT pages_committed, rows_seen, rows_written FROM import_runs WHERE id = ?",
                                (reg_c_id,),
                            ).fetchone()
                            if run_row:
                                delta_pages = max(0, int(run_row["pages_committed"] or 0) - init_c_pages)
                                delta_seen = max(0, int(run_row["rows_seen"] or 0) - init_c_seen)
                                delta_written = max(0, int(run_row["rows_written"] or 0) - init_c_written)
                        if delta_pages > 0 or delta_written > 0:
                            committed_writes = True
                        crimes_result = {
                            "status": "partial",
                            "reason": exc.reason,
                            "run_id": reg_c_id,
                            "pages_committed": delta_pages,
                            "rows_seen": delta_seen,
                            "rows_written": delta_written,
                            "requested_from": crime_plan["since"],
                            "requested_to": crime_plan["until"],
                            "budget": c_budget.summary(),
                        }
                    except (ParseError, AccessDenied, RequestFailed) as exc:
                        fatal_error = exc
                        delta_pages = 0
                        delta_seen = 0
                        delta_written = 0
                        if reg_c_id:
                            run_row = conn.execute(
                                "SELECT pages_committed, rows_seen, rows_written FROM import_runs WHERE id = ?",
                                (reg_c_id,),
                            ).fetchone()
                            if run_row:
                                delta_pages = max(0, int(run_row["pages_committed"] or 0) - init_c_pages)
                                delta_seen = max(0, int(run_row["rows_seen"] or 0) - init_c_seen)
                                delta_written = max(0, int(run_row["rows_written"] or 0) - init_c_written)
                        if delta_pages > 0 or delta_written > 0:
                            committed_writes = True

                        reason_val = getattr(exc, "reason", "schema_changed")
                        if isinstance(exc, AccessDenied):
                            state["crimes"]["operator_review_required"] = True
                            state["crimes"]["latched_fault"] = {"reason": "access_denied", "at": utcnow()}
                        elif isinstance(exc, ParseError) and not isinstance(exc, TransientSourceFault):
                            state["crimes"]["operator_review_required"] = True
                            state["crimes"]["latched_fault"] = {"reason": "schema_changed", "at": utcnow()}
                        save_state_atomic(db_path, state)

                        crimes_result = {
                            "status": "failed" if not isinstance(exc, AccessDenied) else "unavailable",
                            "reason": reason_val,
                            "run_id": reg_c_id,
                            "pages_committed": delta_pages,
                            "rows_seen": delta_seen,
                            "rows_written": delta_written,
                            "requested_from": crime_plan["since"],
                            "requested_to": crime_plan["until"],
                            "budget": c_budget.summary(),
                        }

            # --- Source 2: cpd-find-my-car ---
            if (
                fatal_error is None
                and not stop_cb()
                and not shared_budget.is_exhausted
                and cpd_has_work
                and cpd_plan is not None
            ):
                with source_lock(db_path, CPD_SOURCE_ID):
                    recover_abandoned_runs(conn, CPD_SOURCE_ID)
                    p_budget = BudgetTracker(
                        max_attempts=DEFAULT_CPD_MAX_ATTEMPTS,
                        max_seconds=DEFAULT_CPD_MAX_SECONDS,
                        delay=effective_delay,
                        now_fn=now_fn,
                        sleep_fn=sleep_fn,
                        parent=shared_budget,
                    )
                    selected_dates = list(cpd_plan["selected_dates"])
                    selected_recent = list(cpd_plan.get("selected_recent_dates") or [])
                    pre_run_queue = list(cpd_plan.get("eligible_dates") or [])
                    pre_run_set = set(pre_run_queue)
                    selected_set = set(selected_dates)
                    recent_window = None
                    if selected_recent:
                        recent_window = {
                            "lookback": cpd_recheck.DEFAULT_RECENT_LOOKBACK_DAYS,
                            "through": today.isoformat(),
                            "floor_rows": int(cpd_plan.get("floor_rows") or 0),
                            "retired": int(cpd_plan["backlog"].get("retired_dates") or 0),
                            "dates": selected_recent,
                        }

                    state["cpd"]["last_attempt_at"] = attempt_ts
                    state["cpd"]["last_attempt_run_id"] = None
                    state["cpd"]["last_attempt_dates"] = selected_dates
                    save_state_atomic(db_path, state)

                    def _make_cpd_client() -> BudgetedHttpClient:
                        return BudgetedHttpClient(
                            budget=p_budget,
                            base_timeout=timeout,
                            should_stop=stop_cb,
                            opener=opener,
                        )

                    def _cpd_sleep(secs: float) -> None:
                        ok = p_budget.budgeted_sleep(secs, should_stop=stop_cb)
                        if not ok or p_budget.is_exhausted:
                            if stop_cb():
                                raise BudgetExceeded("stop requested during CPD wait", reason="interrupted")
                            raise BudgetExceeded("CPD budget exhausted during wait", reason="budget_reached")

                    reg_p_id: Optional[str] = None
                    init_p_pages = 0
                    init_p_seen = 0
                    init_p_written = 0

                    def _on_cpd_run_start(run_obj: Run) -> None:
                        nonlocal reg_p_id, init_p_pages, init_p_seen, init_p_written
                        reg_p_id = run_obj.id
                        init_p_pages = int(run_obj.pages_committed)
                        init_p_seen = int(run_obj.rows_seen)
                        init_p_written = int(run_obj.rows_written)
                        state["cpd"]["last_attempt_run_id"] = reg_p_id
                        state["cpd"]["date_queue_run_id"] = reg_p_id
                        state["cpd"]["date_queue"] = [
                            d for d in pre_run_queue if d not in selected_set
                        ] + [d for d in selected_dates if d in pre_run_set]
                        save_state_atomic(db_path, state)

                    p_summary: Optional[Dict[str, Any]] = None
                    try:
                        p_summary = cpd_recheck.recheck(
                            conn,
                            _make_cpd_client,
                            dates=selected_dates,
                            max_attempts=2,
                            should_stop=stop_cb,
                            log=log,
                            now=wall_now_fn,
                            sleep=_cpd_sleep,
                            on_run_start=_on_cpd_run_start,
                            recent_window=recent_window,
                        )
                    except (TransientSourceFault, ParseError, AccessDenied, RequestFailed) as exc:
                        fatal_error = exc
                        if isinstance(exc, AccessDenied):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "access_denied", "at": attempt_ts}
                        elif isinstance(exc, ParseError) and not isinstance(exc, TransientSourceFault):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "schema_changed", "at": attempt_ts}
                    finally:
                        delta_p_pages = 0
                        delta_p_seen = 0
                        delta_p_written = 0
                        verified_in_run: List[str] = []
                        completed_in_run: Set[str] = set()
                        dates_in_cursor: Dict[str, Dict[str, Any]] = {}

                        if reg_p_id:
                            r_row = conn.execute(
                                "SELECT source_id, query_signature, cursor, pages_committed, rows_seen, rows_written "
                                "FROM import_runs WHERE id = ?",
                                (reg_p_id,),
                            ).fetchone()
                            if (
                                r_row
                                and r_row["source_id"] == CPD_SOURCE_ID
                                and cpd_recheck.is_recheck_run(r_row)
                            ):
                                delta_p_pages = max(0, int(r_row["pages_committed"] or 0) - init_p_pages)
                                delta_p_seen = max(0, int(r_row["rows_seen"] or 0) - init_p_seen)
                                delta_p_written = max(0, int(r_row["rows_written"] or 0) - init_p_written)
                                try:
                                    r_cur = json.loads(r_row["cursor"]) if r_row["cursor"] else {}
                                except ValueError:
                                    r_cur = {}
                                dates_in_cursor = cpd_recheck.parse_date_results(r_cur.get("dates"))
                                history = state["cpd"].setdefault("date_queue_history", {})
                                for dt_key, dt_rec in dates_in_cursor.items():
                                    if not cpd_recheck._is_completed_verdict(dt_key, dt_rec):
                                        continue
                                    completed_in_run.add(dt_key)
                                    dt_status = dt_rec.get("status")
                                    if dt_status == cpd_recheck.STATUS_VERIFIED:
                                        verified_in_run.append(dt_key)
                                    prev = history.get(dt_key) if isinstance(history.get(dt_key), dict) else {}
                                    if prev.get("last_run_id") != reg_p_id:
                                        history[dt_key] = {
                                            "attempts": int(prev.get("attempts", 0) or 0) + 1,
                                            "last_attempt_at": attempt_ts,
                                            "last_status": dt_status,
                                            "last_run_id": reg_p_id,
                                        }

                                unfinished_selected = [
                                    d
                                    for d in selected_dates
                                    if d in pre_run_set
                                    and d not in completed_in_run
                                    and (d not in dates_in_cursor or dates_in_cursor[d].get("interrupted"))
                                ]
                                if unfinished_selected and len(unfinished_selected) < len(selected_dates):
                                    finished_selected = [
                                        d
                                        for d in selected_dates
                                        if d in pre_run_set and d not in set(unfinished_selected)
                                    ]
                                    finished_set = set(finished_selected)
                                    state["cpd"]["date_queue"] = [
                                        d for d in pre_run_queue if d not in finished_set
                                    ] + finished_selected
                                elif len(unfinished_selected) == len(selected_dates) and not dates_in_cursor:
                                    state["cpd"]["date_queue"] = list(pre_run_queue)

                        if p_summary is not None:
                            if p_summary.get("pages_committed", 0) > 0 or p_summary.get("rows_written", 0) > 0:
                                committed_writes = True
                        if delta_p_pages > 0 or delta_p_written > 0:
                            committed_writes = True

                        updated_cpd_plan = plan_cpd_queue(conn, state, max_dates=max_dates, today=today)
                        eligible_after = set(updated_cpd_plan.get("eligible_dates") or [])
                        state["cpd"]["date_queue"] = [
                            d for d in (state["cpd"].get("date_queue") or []) if d in eligible_after
                        ]
                        history_ref = state["cpd"].get("date_queue_history") or {}
                        state["cpd"]["date_queue_history"] = {
                            k: v for k, v in history_ref.items() if k in eligible_after
                        }
                        save_state_atomic(db_path, state)

                        if p_summary is not None and fatal_error is None:
                            if p_summary["status"] == "complete":
                                cpd_completed_info = (p_summary["run_id"], verified_in_run)
                            cpd_result = {
                                "status": p_summary["status"],
                                "reason": p_summary["reason"],
                                "run_id": p_summary["run_id"],
                                "dates_requested": p_summary["dates_requested"],
                                "dates_completed": len(completed_in_run),
                                "dates_verified": len(verified_in_run),
                                "pages_committed": p_summary["pages_committed"],
                                "rows_seen": p_summary["rows_seen"],
                                "rows_written": p_summary["rows_written"],
                                "backlog": updated_cpd_plan["backlog"],
                                "budget": p_budget.summary(),
                            }
                        elif fatal_error is not None:
                            cpd_result = {
                                "status": "failed" if not isinstance(fatal_error, AccessDenied) else "unavailable",
                                "reason": getattr(fatal_error, "reason", "source_fault"),
                                "run_id": reg_p_id,
                                "dates_requested": len(selected_dates),
                                "dates_completed": len(completed_in_run),
                                "dates_verified": len(verified_in_run),
                                "pages_committed": delta_p_pages,
                                "rows_seen": delta_p_seen,
                                "rows_written": delta_p_written,
                                "backlog": updated_cpd_plan["backlog"],
                                "budget": p_budget.summary(),
                            }
        finally:
            needs_maintenance = committed_writes or had_prior_maintenance_pending
            maintenance_passed = True
            if needs_maintenance:
                geocode_err = None
                try:
                    with source_lock(db_path, "geocode"):
                        geocode_result = geocode(conn)
                except Exception as exc:
                    geocode_err = exc
                    geocode_result = {"status": "failed", "error": "geocode_failed"}

                q_rep = local_quality.run_quality(db_path=db_path)
                q_status = q_rep.get("status")
                q_passed = (q_status == local_quality.STATUS_PASS)
                quality_result = {
                    "status": q_status,
                    "reason": q_rep.get("reason"),
                    "passed": q_passed,
                }
                if geocode_err is None and q_passed:
                    state["maintenance_pending"] = False
                    maintenance_passed = True
                else:
                    state["maintenance_pending"] = True
                    maintenance_passed = False
            else:
                state["maintenance_pending"] = False
                maintenance_passed = True
            save_state_atomic(db_path, state)
            conn.close()

        # Evaluate overall refresh completion and publish success timestamps ONLY after maintenance passes
        all_requested_complete = True
        if crimes_due:
            if not crimes_result or crimes_result.get("status") != "complete":
                all_requested_complete = False
        if cpd_due:
            if not cpd_result or cpd_result.get("status") != "complete":
                all_requested_complete = False

        if maintenance_passed:
            now_success_iso = _wall_utc_iso(wall_now_fn)
            if crime_completed_info:
                r_id, r_from, r_to = crime_completed_info
                state["crimes"]["last_success_at"] = now_success_iso
                state["crimes"]["last_success_run_id"] = r_id
                state["crimes"]["last_success_scope"] = {"since": r_from, "until": r_to}
                state["crimes"]["last_check_at"] = None
                state["crimes"]["last_check_scope"] = None
            if cpd_completed_info:
                p_id, v_dates = cpd_completed_info
                state["cpd"]["last_success_at"] = now_success_iso
                state["cpd"]["last_success_run_id"] = p_id
                state["cpd"]["last_success_dates"] = v_dates
                state["cpd"]["last_check_at"] = None
                state["cpd"]["last_check_scope"] = None

            if all_requested_complete and fatal_error is None:
                state["last_success_at"] = now_success_iso
                state["last_success_scope"] = {"sources": sources, "interval_days": interval_days}
                state["last_check_at"] = None
                state["last_check_scope"] = None
            save_state_atomic(db_path, state)

        if fatal_error is not None:
            raise fatal_error

        if not maintenance_passed:
            overall_status = "failed"
            overall_reason = (quality_result.get("reason") if quality_result else None) or "maintenance_failed"
        elif stop_cb():
            overall_status = "partial"
            overall_reason = "interrupted"
        elif shared_budget.is_exhausted:
            overall_status = "partial"
            overall_reason = "budget_reached"
        elif all_requested_complete:
            overall_status = "complete"
            overall_reason = "refresh_complete"
        elif (crimes_result and crimes_result.get("status") == "complete") and (cpd_result and cpd_result.get("status") == "skipped"):
            overall_status = "complete"
            overall_reason = "refresh_complete"
        else:
            overall_status = "partial"
            if crimes_result and crimes_result.get("status") != "complete":
                overall_reason = crimes_result.get("reason") or "partial"
            elif cpd_result and cpd_result.get("status") != "complete":
                overall_reason = cpd_result.get("reason") or "partial"
            else:
                overall_reason = "partial"

        return {
            "mode": "live",
            "status": overall_status,
            "reason": overall_reason,
            "sources_requested": sources,
            "cadence": cadence,
            "backup": backup_info,
            "crimes": crimes_result,
            "cpd": cpd_result,
            "geocode": geocode_result,
            "quality": quality_result,
            "writes_performed": committed_writes,
            "budget": shared_budget.summary(),
        }
