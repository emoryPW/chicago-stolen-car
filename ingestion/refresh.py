"""Safe recurring refresh orchestration for Chicago Vehicle Atlas.

Supports daily (1-day) or true 72-hour (3-day) cadence with versioned, atomic private state
stored beside the SQLite database. Enforces global workflow and per-source lock ordering,
resumes fixed unfinished crime scopes before opening a 35-day overlap (expanded after
downtime), schedules CPD dates through a fair recent+repair queue with honest backlog counts,
backs up the database before writes via ``scripts/backup.py --db --output``, and runs
``geocode`` plus guarded local quality checks after committed writes (including partial runs).

Two integrity gates decide whether private material may be believed at all; everything below them
is defense in depth.

* Gate A, the state file (``classify_state_file``, one function, bounded memory). Its verdict is a function
  of the file's bytes alone: nothing a file holds makes it raise, and an internal failure while it judges
  one is no verdict on the file and propagates out of ``run_refresh`` before anything is written or
  requested; two readings of the same bytes that disagree fail visibly too (``_one_judgement``). New
  files are version ``refresh-state/2`` and carry ``integrity`` = sha256 over the canonical JSON of
  the document without that field, so what is read is what was written. The file is ABSENT (the
  safeguards are rebuilt conservatively from the ledger, ``recover_state_from_ledger``: the attempt
  cooldown from the latest run activity, the latches the latest attempt earned, owed maintenance
  whenever a refresh run committed pages, never a success), INTACT (version 2 and the digest
  matches: trusted as written, then reconciled with the ledger), LEGACY (``refresh-state/1`` with no
  integrity field that passes every field validation of ``_validate_state``: treated exactly as it
  always was and re-saved as version 2) or DAMAGED. Damaged is everything else: unreadable,
  oversized, not an object, unparseable (truncated, NaN, too deep, or an object that names a member
  twice, at any depth: ``json`` would keep the last and let a trailing member replace a safeguard
  before any validation), an unknown version, a version 2 digest that is missing or does not match, a
  legacy file that fails any validation, and a path that exists but cannot be read (a link to nothing
  is no absent file). A damaged file takes one
  conservative path and none of its fields is trusted: every source is operator-review latched
  ``state_damaged``, maintenance is owed, no success is recorded, and each attempt anchor is the later
  of the latest instant a bounded text scan still finds in the file (every candidate in the bounded
  buffer is judged, however many timestamp-shaped strings are not instants) and the latest readable
  activity of any unretired run of the source in the ledger, a historical traversal included, so
  nothing becomes due earlier than a readable instant says. An absent file is rebuilt from refresh
  activity only.
* Gate B, the run ledger (``check_ledger_integrity``, before any planning, live or dry). Every
  ``import_runs`` row that a valid reset marker has not retired must be exactly what a writer in this
  package produces: a uuid4 id, a registered source, a status/reason pair some writer ends a run with,
  canonical instants (the start not in the future), whole non-negative counters, a positive page
  budget or none, valid ordered request dates, a flat signature of this source and a cursor that are
  JSON objects of bounded size and depth. One invalid row (or an invalid reset marker, which retires
  nothing) blocks the sources it can affect, both for a row of an unknown source or whose signature
  names the other registered source (the row cannot say whose it is), and any source whose state names
  a run that only an invalid row holds: they are latched ``ledger_damaged`` and owe maintenance, with
  no request, no new run and no success. What the gate latched, for a source the run does not request
  as much as for one it does, is saved under the workflow lock before a live run returns, even when
  nothing is due, and before the backup that can fail; what the preflight latched is not forgotten
  when the state is read again under the lock. A dry run reports it and writes nothing. ``--force`` clears the
  latch only once the ledger is valid again (repairing it is an operator decision; inspect it
  read-only with ``python3 -m ingestion quality --db <database>``), and a run of the other source,
  forced or not, neither clears the latch of a source the ledger still blocks nor the maintenance the
  gate owes. Any unexpected exception while planning or reconciling from the ledger is the same latch,
  never a crash: reconciliation catches nothing broadly itself (a malformed claim or cursor is a
  verdict, ``_CLAIM_UNVERIFIABLE``; an exception is not one), so what a claim check or the no-work
  marker's planner raises reaches this gate, and a text cell that is not UTF-8 is read as unreadable
  (damage to its own row), so it never costs the readable instants beside it.

Every broad exception handler left in this module says beside it which of two kinds it is: a gate
boundary that turns the failure into a blocking verdict (Gate B, the gated loader, the contained
loaders, the planner containment, and the ledger readbacks after the requests, which latch the source
``ledger_damaged`` when no fault is in flight and leave one that is to be reported), or cleanup that
preserves a fault already being reported and leaves the writes unverified or the maintenance owed. Gate A
has none: its verdict is the file's own. A reader of untrusted material catches only what that material
can make it raise (``ValueError`` from a parser, ``RecursionError`` from ``json``, ``OSError`` from a
file), never an arbitrary exception, so an internal failure either reaches a gate or leaves
``run_refresh`` as it is before anything is written or requested (the clock, the cadence arithmetic,
the last-resort builders run inside a gate's own handler). A run that cannot read its counters back after
the requests records no success over them.

After the requests one structural guarantee holds at the outermost level (``_CommitGuard``, under the
workflow lock): once a collector was entered, an exception that leaves ``run_refresh`` other than the
collector's own exit (an internal failure in a readback, a conversion, the re-plan, the queue and history,
the maintenance, a save or the outcome) leaves the saved state owing maintenance, with no success at either
level and the affected source latched ``ledger_damaged``, and the exception goes on unchanged. The local
maintenance still runs on that path, but its passing clears nothing. A value read back after the requests
is decided by its shape before anything converts it (``cpd_recheck.is_iso_date``, ``_is_calendar_date``,
the strict ``cpd_recheck._json_object``), so no handler there reads an internal failure as malformed,
absent or empty material.

Healthy ledgers and a valid state behave exactly as they did without the gates. The rest of this
module is what the gates leave to it: the one rule that governs every ledger and state value that
decides a safeguard (a latch, a cadence anchor, owed maintenance, a success marker, which run is the
latest, which runs a reset retired, what a run committed): damage never weakens a safeguard. A value
that cannot be read is never taken for one that clears something, it never raises into the caller,
and it never replaces the exception of an interrupted run. In detail:

* Reading. Stored JSON goes through ``_load_json``: malformed, oversized or absurdly nested text
  (RecursionError included) is unreadable material, not an exception.
* A state document of version 1 or 2 that reaches reconciliation is validated field by field
  (``_validate_state``): types, canonical instants, known enums, and every run identifier (each
  ``*_run_id``, ``date_queue_run_id``, a history entry's ``last_run_id``, the no-work check's
  ``last_check_scope.coverage_run_id``) being a uuid4. Whatever is
  readable keeps working; whatever is present but invalid is replaced by its empty value, never kept
  and never raised on. One invalid safeguard makes the whole file untrustworthy (the same corruption
  may have flipped a boolean to another valid-looking one), so both sources are then merged with the
  ledger (``_apply_damage``): a source that holds the damage, or both when a shared field does, is
  latched ``state_damaged`` (a readable latch of the file, or the ledger's, keeps its own reason);
  the other still takes a latch the ledger shows; each attempt anchor is the later of the readable
  state instant and the readable ledger instant; maintenance is owed. A file with nothing invalid is
  authoritative: the ledger never re-latches what an operator cleared.
* A success marker survives only when all of its metadata is valid and a run with a strictly readable,
  not future finish time and a valid ``complete`` status/reason pair corroborates it; otherwise the
  success is dropped and its readable instant is kept as an attempt anchor. Only a contradiction
  proven by well-formed evidence (the run is absent, belongs to the other source, is known to have
  ended another way with a pair a writer produces, was retired by a reset marker that parses, or its
  recheck cursor lists the claimed date otherwise) clears what the claim anchored, as a restored
  older database does; malformed evidence is never proof.
* A ``failed`` or ``unavailable`` run whose (status, reason) pair is neither a latching fault nor a
  benign transient one latches as ``unreadable_outcome``; so does a fault reason on any other status.
* ``refresh --force`` clears a ``state_damaged`` latch exactly like any other (the scheduler never
  passes it), and a dry run reports every latch in its cadence.
"""

from __future__ import annotations

import calendar
import contextlib
import hashlib
import hmac
import json
import math
import numbers
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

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
from .cpd import TransientSourceFault, query_signature as traversal_signature
from .crimes import DEFAULT_PAGE_SIZE, chicago_today, import_crimes
from .db import (
    DEFAULT_DB_PATH,
    RESET_KEY_PREFIX,
    ResumeMismatch,
    Run,
    SchemaMismatch,
    connect,
    find_resumable_run,
    recover_abandoned_runs,
    signature_scope,
    utcnow,
)
from .geocode import geocode
from .http_client import AccessDenied, DEFAULT_TIMEOUT, RequestFailed
from .locks import LockUnavailable, source_lock, workflow_lock
from .normalize import ParseError
from . import quality as local_quality
from . import recheck as cpd_recheck
from . import cpd_incremental

# Version 2 carries an ``integrity`` digest (Gate A). Version 1, which every live deployment holds
# until its next save, has none and is accepted only when it passes every field validation.
STATE_VERSION = "refresh-state/2"
LEGACY_STATE_VERSION = "refresh-state/1"
VALID_INTERVAL_DAYS = (1, 3)
VALID_SOURCES = ("crimes", "cpd", "both")
# How the CPD source is refreshed. ``recheck`` (the original, and the default so existing callers
# are unchanged) re-reads whole tow dates; ``incremental`` reads the listing head to overlap.
VALID_CPD_MODES = ("recheck", "incremental")
DEFAULT_CPD_MODE = "recheck"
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
            "last_attempt_mode": None,
            "last_success_at": None,
            "last_success_run_id": None,
            "last_success_dates": [],
            "last_success_mode": None,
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


# --- Reading material that decides a safeguard -----------------------------------------------

_UNREADABLE = object()
# A stored JSON text larger than this is read as unreadable rather than parsed: the largest real
# cursor (a recheck's per-date results) is a few hundred kilobytes.
_JSON_MAX_CHARS = 16 * 1024 * 1024
# The private state file is refused above this size (the real one is about 3 KB, and one that queues
# every date since 1991 a few hundred); only its two ends, of ``_STATE_SCAN_BYTES`` each, are searched
# for instants. Its nesting is real depth 4.
_STATE_MAX_BYTES = 4 * 1024 * 1024
_STATE_SCAN_BYTES = 256 * 1024
_STATE_MAX_DEPTH = 64
_INTEGRITY_ALG = "sha256"
_DIGEST_TEXT = re.compile(r"[0-9a-f]{64}")

_STATE_DAMAGED = "state_damaged"
_LEDGER_DAMAGED = "ledger_damaged"
_UNREADABLE_OUTCOME = "unreadable_outcome"
# Every reason a latch carries: what run_refresh latches (access_denied, schema_changed,
# baseline_invalid), what the ledger rebuild adds (unreadable_outcome), and the reasons this module
# gives a state or a ledger it could not believe.
_LATCH_REASONS = frozenset(
    {
        "schema_changed",
        "access_denied",
        cpd_incremental.REASON_BASELINE,
        _UNREADABLE_OUTCOME,
        _STATE_DAMAGED,
        _LEDGER_DAMAGED,
    }
)
_KNOWN_SOURCES = (CRIME_SOURCE_ID, CPD_SOURCE_ID)
_RUN_STATUSES = frozenset({"running", "partial", "complete", "failed", "unavailable"})
# The reasons only a run that completed is given. A status that is not ``complete`` beside one of
# these (or ``complete`` beside any other) is a damaged pair that proves nothing about the run.
_COMPLETE_REASONS = frozenset({"traversal_complete", "no_results", cpd_incremental.REASON_OVERLAP})


def _load_json(text: Any) -> Any:
    """The value of a stored JSON text, or ``_UNREADABLE`` for anything that is not readable JSON.

    Malformed, wrongly typed, oversized or absurdly nested text (``json`` raises RecursionError on
    20,000 levels, MemoryError on some sizes) is unreadable material, and a caller treats that
    conservatively; it is never a crash, and never a value. Only what text can make ``json`` raise is
    read that way: any other exception is no property of the text and propagates to the gate above.
    """
    if not isinstance(text, (str, bytes, bytearray)) or len(text) > _JSON_MAX_CHARS:
        return _UNREADABLE
    try:
        return json.loads(text)
    except (ValueError, RecursionError, MemoryError):
        # Narrowed: what unreadable text raises (UnicodeDecodeError and JSONDecodeError are ValueErrors).
        return _UNREADABLE


def _json_object(text: Any) -> Optional[Dict[str, Any]]:
    """A stored JSON column as a dict, or None when it is absent, unreadable or not an object."""
    value = _load_json(text) if text else _UNREADABLE
    return value if isinstance(value, dict) else None


def _text_or_unreadable(raw: bytes) -> Any:
    """A stored text cell as ``str``, or ``_UNREADABLE`` when its bytes are not UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return _UNREADABLE


@contextlib.contextmanager
def _lenient_text(conn: Any) -> Iterator[None]:
    """While active, a text cell of ``conn`` that is not UTF-8 reads as ``_UNREADABLE`` instead of raising.

    SQLite raises while a row is fetched, which loses the whole read: one damaged cell would take
    every readable instant beside it with it (a bad cursor must not cost the run's own timestamps). A
    cell that reads as ``_UNREADABLE`` is not a ``str``, so every check that decides a safeguard
    already takes it for unreadable material (never a match, an instant or a proof). Nothing else
    about the connection changes, the previous factory is restored, and an object that has no text
    factory to set is used as it is (its reads then raise, which the gates read as damage).
    """
    try:
        previous = conn.text_factory
        conn.text_factory = _text_or_unreadable
        armed = True
    except (AttributeError, TypeError):
        # Narrowed: an object without a settable text factory. Anything else propagates.
        armed = False
    try:
        yield
    finally:
        if armed:
            try:
                conn.text_factory = previous
            except (AttributeError, TypeError):
                # Cleanup that must not replace an exception already on its way out of the block; the
                # factory left in place only reads more leniently, and the connection is closed after use.
                pass


# The tokens that decide how deep, how long and how finite a JSON text is: the opening quote of a
# string (whose body is then skipped whole, whatever brackets it holds), a bracket, a number and the
# constants JSON does not have.
_JSON_TOKEN = re.compile(r'"|[\[\]{}]|-?[0-9][0-9.eE+-]*|-?(?:NaN|Infinity)')
_JSON_STRING_BODY = re.compile(r'[^"\\]*(?:\\.[^"\\]*)*"', re.DOTALL)
_JSON_NUMBER_MAX_CHARS = 64


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def _unique_names(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """An object's members as a dict, refusing a name that appears twice (ValueError).

    ``json`` keeps the last of a repeated name, silently: a file that appends ``"crimes": {}`` or
    ``"maintenance_pending": false`` after the real member would have its safeguard replaced before
    any validation could see it. ``json`` calls this for every object at every depth, with the names
    already unescaped, so ``"a"`` and ``"\\u0061"`` are one name here, as they are to any reader.
    """
    members = dict(pairs)
    if len(members) != len(pairs):
        raise ValueError("an object names a member twice")
    return members


def _bounded_json(text: Any, max_chars: int, max_depth: int) -> Any:
    """The value of a JSON text that passes a non-recursive scan first, else ``_UNREADABLE``.

    ``json`` is only handed text that is short enough, nests no deeper than ``max_depth`` (counted by
    a loop over the brackets outside strings, so no depth can exhaust the interpreter stack), has no
    absurdly long number and no NaN, Infinity or number that overflows to it, and no object (at any
    depth) that names a member twice. Each character is read once: a string that never ends is not
    JSON and ends the scan. Never raises for any text: only an internal failure propagates.
    """
    if not isinstance(text, str) or len(text) > max_chars:
        return _UNREADABLE
    depth = 0
    position = 0
    while True:
        match = _JSON_TOKEN.search(text, position)
        if match is None:
            break
        token = match.group()
        position = match.end()
        head = token[0]
        if head == '"':
            body = _JSON_STRING_BODY.match(text, position)
            if body is None:
                return _UNREADABLE
            position = body.end()
        elif head in "[{":
            depth += 1
            if depth > max_depth:
                return _UNREADABLE
        elif head in "]}":
            depth -= 1
        elif token.endswith(("NaN", "Infinity")) or len(token) > _JSON_NUMBER_MAX_CHARS:
            return _UNREADABLE
    try:
        return json.loads(
            text, parse_constant=_reject_constant, parse_float=_finite_float, object_pairs_hook=_unique_names
        )
    except (ValueError, RecursionError, MemoryError):
        # Narrowed: what the text and the three hooks raise (each hook raises ValueError).
        return _UNREADABLE


def _stored_signature(row: sqlite3.Row) -> Dict[str, Any]:
    """The run's stored query signature, or ResumeMismatch (like ``db.stored_signature``, never raising anything else)."""
    parsed = _load_json(row["query_signature"])
    if not isinstance(parsed, dict):
        raise ResumeMismatch(
            "a stored run for this source has an unreadable query signature; "
            "rerun with --refresh to start a new run"
        )
    return parsed


def _is_recheck_run(row: sqlite3.Row) -> bool:
    """``recheck.is_recheck_run`` through ``_json_object``: an unreadable signature is not a recheck's."""
    return cpd_recheck.is_recheck_signature(_json_object(row["query_signature"]))


def _now_seconds(now_epoch: Optional[float]) -> int:
    try:
        return int(now_epoch) if now_epoch is not None else int(time.time())
    except (TypeError, ValueError, OverflowError):
        return int(time.time())


_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _is_instant(value: Any) -> bool:
    return value is None or _parse_utc_timestamp(value) is not None


# Every run id is ``str(uuid.uuid4())``: version nibble 4, variant 8 to b, lowercase. A state value that
# is not one (a uuid of another version included) is no run's identifier, so it cannot be a claim about
# any run of this ledger or of a restored one: it is damage, never proof that a run is absent. Gate B
# holds the ledger's own ids to the same predicate.
_RUN_ID_V4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def _is_run_id(value: Any) -> bool:
    return value is None or (isinstance(value, str) and _RUN_ID_V4.fullmatch(value) is not None)


def _is_calendar_date(value: Any) -> bool:
    """Whether ``value`` is the 'YYYY-MM-DD' text of a real calendar date, decided by the text alone.

    Arithmetic on the fields, with no conversion that can raise and no handler: a failure while the text
    is then converted is no property of the text, so a caller lets it propagate instead of reading it as
    malformed (which would drop what the value says).
    """
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        return False
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    return year >= 1 and 1 <= month <= 12 and 1 <= day <= calendar.monthrange(year, month)[1]


# The earliest bound a crime plan can widen by its week of overlap: one earlier would leave the calendar.
_OVERLAP_FLOOR = "0001-01-08"


def _overlap_bound(value: Any) -> Optional[str]:
    """The plan bound a recorded crime date gives (a week earlier), or None when the text is no such date.

    Malformed text (``_is_calendar_date``), and a date too early for the week of overlap, are decided by
    the text before anything is converted, and give no bound. A valid date is then converted with nothing
    caught: a failure there propagates to the planning boundary (``_contained_plan``, the ``ledger_damaged``
    latch), never a narrower scope.
    """
    if not _is_calendar_date(value) or value < _OVERLAP_FLOOR:
        return None
    return (date.fromisoformat(value) - timedelta(days=7)).isoformat()


def _is_iso_date(value: Any) -> bool:
    """A recorded date: ``_is_calendar_date``, decided by the text with nothing converted and nothing caught.

    (It used to convert the text with ``day_number`` inside ``except ValueError``, which read an internal
    failure of that conversion as a malformed date.)
    """
    return _is_calendar_date(value)


def _valid_fault(fault: Any) -> bool:
    """Whether a latched fault has the shape this module writes: a known reason and a readable instant or none."""
    return (
        isinstance(fault, dict)
        and isinstance(fault.get("reason"), str)
        and fault["reason"] in _LATCH_REASONS
        and _is_instant(fault.get("at"))
    )


def _copy_json(value: Any, default: Any) -> Any:
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError, RecursionError):
        # Narrowed: a value ``json`` cannot write back (not JSON, circular, nested past its stack).
        return default


_INSTANT_FIELDS = ("last_attempt_at", "last_success_at", "last_check_at")
_SHARED_FIELDS = (
    "last_attempt_at",
    "last_attempt_scope",
    "last_success_at",
    "last_success_scope",
    "last_check_at",
    "last_check_scope",
    "maintenance_pending",
)


def _valid_crime_scope(scope: Any) -> bool:
    """Whether a crimes scope is two real dates in order: a reversed interval is no scope any run read."""
    return (
        isinstance(scope, dict)
        and _is_iso_date(scope.get("since"))
        and _is_iso_date(scope.get("until"))
        and scope["since"] <= scope["until"]
    )


# The reasons a private no-work check is recorded with, and what a check's scope has when this module
# wrote it: a known reason and a coverage run id (a uuid4, like every run id) or none.
_CHECK_REASONS = frozenset({"no_coverage_run", "no_results", "no_eligible_dates"})


def _readable_check_scope(scope: Any) -> bool:
    return (
        isinstance(scope, dict)
        and scope.get("reason") in _CHECK_REASONS
        and _is_run_id(scope.get("coverage_run_id"))
    )


def _sanitize_scope(key: str, scope: Dict[str, Any]) -> Tuple[bool, bool]:
    """Validates one source's merged state in place, replacing what is invalid by its empty value.

    Returns ``(damaged, success_meta_bad)``: whether any safeguard of the source was present but
    invalid (a latch, an instant, an identifier, a success marker's metadata), and whether the success
    marker's own metadata is among them, so that no success can be taken from it. Bookkeeping that is
    not a safeguard (attempt scope and dates, the queue and its history, the no-work check's scope) is
    reset quietly: losing it costs a re-read, never a safeguard.
    """
    damaged = False
    meta_bad = False
    flag = scope.get("operator_review_required")
    if not isinstance(flag, bool):
        damaged = True
        scope["operator_review_required"] = False
    fault = scope.get("latched_fault")
    if fault is not None and not _valid_fault(fault):
        damaged = True
        scope["latched_fault"] = None
    elif fault is not None and not scope["operator_review_required"]:
        damaged = True  # a fault described but not latched: one half of the pair was lost
    for name in _INSTANT_FIELDS:
        if not _is_instant(scope.get(name)):
            damaged = True
            scope[name] = None
            if name == "last_success_at":
                meta_bad = True
    ids = ("last_attempt_run_id", "last_success_run_id") + (("date_queue_run_id",) if key == "cpd" else ())
    for name in ids:
        if not _is_run_id(scope.get(name)):
            damaged = True
            scope[name] = None
            if name == "last_success_run_id":
                meta_bad = True
            if name == "date_queue_run_id":
                scope["date_queue"] = []
    if not isinstance(scope.get("last_check_scope"), dict):
        scope["last_check_scope"] = None
    elif not _is_run_id(scope["last_check_scope"].get("coverage_run_id")):
        # The coverage run a no-work check was recorded against is a run identifier like any other: a
        # value no run can have is damage, never a different coverage run that makes the marker outdated
        # and clears the cooldown it anchors. The scope goes; its instant stays an attempt anchor.
        damaged = True
        scope["last_check_scope"] = None
    if key == "crimes":
        if not isinstance(scope.get("last_attempt_scope"), dict):
            scope["last_attempt_scope"] = None
        success_scope = scope.get("last_success_scope")
        if success_scope is not None and not _valid_crime_scope(success_scope):
            damaged = meta_bad = True
            scope["last_success_scope"] = None
    else:
        if not isinstance(scope.get("last_attempt_dates"), list):
            scope["last_attempt_dates"] = []
        if scope.get("last_attempt_mode") not in (None,) + VALID_CPD_MODES:
            scope["last_attempt_mode"] = None
        dates = scope.get("last_success_dates")
        if not isinstance(dates, list) or not all(_is_iso_date(day) for day in dates):
            damaged = meta_bad = True
            scope["last_success_dates"] = []
        if scope.get("last_success_mode") not in (None,) + VALID_CPD_MODES:
            damaged = meta_bad = True
            scope["last_success_mode"] = None
        if not isinstance(scope.get("date_queue"), list):
            scope["date_queue"] = []
        if not isinstance(scope.get("date_queue_history"), dict):
            scope["date_queue_history"] = {}
        for entry in scope["date_queue_history"].values():
            # The run a history entry last read a date in: an identifier like any other in the state.
            # The entry itself is bookkeeping, so it is kept, but a value no run can have is damage.
            if isinstance(entry, dict) and not _is_run_id(entry.get("last_run_id")):
                damaged = True
                entry["last_run_id"] = None
    return damaged, meta_bad


def _validate_state(state: Any) -> Tuple[Dict[str, Any], Dict[str, bool], Dict[str, bool]]:
    """A canonical copy of a state document, with what was wrong in it.

    Returns ``(clean, damage, meta_bad)``. ``clean`` always has every key ``_empty_state`` has, each
    holding a valid value (an invalid safeguard is replaced by its empty value, never kept and never
    allowed to raise later). ``damage`` says which parts held a safeguard that is present but
    invalid: ``shared`` (the top-level fields), ``crimes`` and ``cpd``. ``meta_bad`` says for each
    source that its success marker's metadata cannot be read. Keys that are simply absent are fine:
    an older file lacks some and the defaults fill them.
    """
    damage = {"shared": False, "crimes": False, "cpd": False}
    meta_bad = {"crimes": False, "cpd": False}
    data = state if isinstance(state, dict) else {}
    if not isinstance(state, dict):
        damage["shared"] = True  # a document that is not even an object says nothing readable
    clean = _empty_state()
    # A value that parsed but cannot be copied (nested past what ``json`` can write back) is not a
    # valid empty value: for a field this module knows it becomes ``_UNREADABLE``, which no validator
    # accepts, so it is replaced and counted as damage like any other invalid value.
    for name in _SHARED_FIELDS:
        if name in data:
            clean[name] = _copy_json(data[name], _UNREADABLE)
    if not isinstance(clean["maintenance_pending"], bool):
        damage["shared"] = True
        clean["maintenance_pending"] = False
    for name in _INSTANT_FIELDS:
        if not _is_instant(clean[name]):
            damage["shared"] = True
            clean[name] = None
    for name in ("last_attempt_scope", "last_success_scope", "last_check_scope"):
        if not isinstance(clean[name], dict):
            clean[name] = None
    for key in ("crimes", "cpd"):
        if key not in data:
            continue
        raw = data[key]
        if not isinstance(raw, dict):
            damage[key] = True
            continue
        scope = clean[key]
        for name, value in raw.items():
            if isinstance(name, str):
                scope[name] = _copy_json(value, _UNREADABLE if name in scope else None)
        damage[key], meta_bad[key] = _sanitize_scope(key, scope)
    return clean, damage, meta_bad


# What a state file on disk is (Gate A): not there, a document this module wrote and that still
# matches its digest, a valid legacy document, or damaged, which is everything else.
_STATE_ABSENT = "absent"
_STATE_INTACT = "intact"
_STATE_LEGACY = "legacy"
_STATE_BROKEN = "damaged"


class _StateRead(NamedTuple):
    """The classification of the private state file.

    ``document`` is the parsed JSON object for ``intact`` and ``legacy``. ``salvaged`` is, for a
    ``damaged`` file, the latest instant (epoch) a bounded text scan still finds in it, else None.
    ``why`` names the kind of damage (never a value from the file). ``fingerprint`` identifies the bytes
    the verdict was derived from (``absent`` for no file), or is None when the path could not be read,
    so that two readings can tell a file another writer changed from one judged two ways.
    """

    kind: str
    document: Optional[Dict[str, Any]]
    salvaged: Optional[int]
    why: str
    fingerprint: Optional[str] = None


_INSTANT_BYTES = re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _latest_instant_in_bytes(data: bytes) -> Optional[int]:
    """The latest readable instant that appears anywhere in a damaged file, whatever surrounds it.

    A file too damaged to parse still holds the instants its cooldowns were anchored on; they are not
    lost because a sibling value is. Canonical instants order as text, so the candidates are tried
    latest first and the first that is a real instant is the latest one. Every candidate in the buffer
    (at most ``_STATE_MAX_BYTES``, or the two scanned ends of a larger file) may be tried: any number
    of timestamp-shaped strings that are not instants (month 13) must not hide one that is.
    """
    for candidate in sorted(set(_INSTANT_BYTES.findall(data)), reverse=True):
        # The pattern only matches ASCII digits, so the decode cannot fail, and the parser never raises.
        stamp = _parse_utc_timestamp(candidate.decode("ascii"))
        if stamp is not None:
            return stamp
    return None


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def state_digest(document: Dict[str, Any]) -> str:
    """The sha256 (hex) of the canonical JSON of a state document without its ``integrity`` field."""
    body = {key: value for key, value in document.items() if key != "integrity"}
    return hashlib.sha256(_canonical_json(body).encode("ascii")).hexdigest()


def _well_formed_integrity(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"alg", "digest"}
        and value["alg"] == _INTEGRITY_ALG
        and isinstance(value["digest"], str)
        and _DIGEST_TEXT.fullmatch(value["digest"]) is not None
    )


def classify_state_file(db_path: str) -> _StateRead:
    """Gate A: what the private state file is, as a function of its bytes. Reads at most a bounded amount.

    ABSENT: no file. INTACT: version 2 whose digest matches its content. LEGACY: version 1 without an
    integrity field that passes every field validation (``_validate_state``). DAMAGED: anything else
    (a path that exists but cannot be read, such as a link to nothing, a file that cannot be read, is
    too large, is not a JSON object, is truncated, holds NaN or nests too deep, names another version,
    whose digest is missing or does not match, or a legacy file that fails validation). Nothing in a
    damaged file is trusted, and it is never parsed past the bounds. No file content makes it raise:
    each reader catches only what that material raises (``OSError``, ``UnicodeDecodeError``, and what
    ``_bounded_json`` reads as unreadable). Any other exception is no verdict on the file, so it is not
    turned into one: it propagates, before anything is written or requested.
    """
    return _classify_state_file(db_path)


def _fingerprint(data: bytes, size: Optional[int] = None) -> str:
    """The identity of the bytes a verdict was derived from (with the size of a file read at its ends)."""
    digest = hashlib.sha256(data).hexdigest()
    return digest if size is None else "{}:{}".format(size, digest)


def _classify_state_file(db_path: str) -> _StateRead:
    path = state_path(db_path)
    try:
        info = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        try:
            os.lstat(path)  # stat follows a link: a directory entry that exists is not an absent file
        except (FileNotFoundError, NotADirectoryError):
            return _StateRead(_STATE_ABSENT, None, None, "absent", "absent")
        except OSError:
            pass
        return _StateRead(_STATE_BROKEN, None, None, "unreadable")  # a link to nothing is no state either
    except OSError:
        return _StateRead(_STATE_BROKEN, None, None, "unreadable")
    if not stat.S_ISREG(info.st_mode):
        return _StateRead(_STATE_BROKEN, None, None, "unreadable")  # a directory or a pipe is no state
    data = b""
    try:
        with open(path, "rb") as handle:
            if info.st_size > _STATE_MAX_BYTES:
                head = handle.read(_STATE_SCAN_BYTES)
                handle.seek(max(0, info.st_size - _STATE_SCAN_BYTES))
                data = head + b"\n" + handle.read(_STATE_SCAN_BYTES)
                return _StateRead(_STATE_BROKEN, None, _latest_instant_in_bytes(data), "oversized",
                                  _fingerprint(data, info.st_size))
            data = handle.read(_STATE_MAX_BYTES + 1)
    except OSError:
        return _StateRead(_STATE_BROKEN, None, None, "unreadable")
    fingerprint = _fingerprint(data)

    def damaged(why: str) -> _StateRead:
        return _StateRead(_STATE_BROKEN, None, _latest_instant_in_bytes(data), why, fingerprint)

    if len(data) > _STATE_MAX_BYTES:
        return damaged("oversized")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return damaged("not_text")
    value = _bounded_json(text, _STATE_MAX_BYTES, _STATE_MAX_DEPTH)
    if value is _UNREADABLE:
        return damaged("unparseable")
    if not isinstance(value, dict):
        return damaged("not_object")
    version = value.get("version")
    if version == STATE_VERSION:
        if "integrity" not in value:
            return damaged("integrity_missing")
        if not _well_formed_integrity(value["integrity"]):
            return damaged("integrity_invalid")
        if not hmac.compare_digest(state_digest(value), value["integrity"]["digest"]):
            return damaged("digest_mismatch")
        return _StateRead(_STATE_INTACT, value, None, "intact", fingerprint)
    if version == LEGACY_STATE_VERSION and "integrity" not in value:
        _, damage, meta_bad = _validate_state(value)
        if any(damage.values()) or any(meta_bad.values()):
            return damaged("legacy_invalid")
        return _StateRead(_STATE_LEGACY, value, None, "legacy", fingerprint)
    return damaged("version")


def _one_judgement(earlier: Sequence[Tuple[_StateRead, Any]], later: Sequence[Tuple[_StateRead, Any]]) -> None:
    """Fails visibly when two readings of the same state file bytes came to different verdicts.

    The verdict on a state file, its classification (Gate A) and what the validation of a trusted document
    finds damaged (``_reconcile``), is a function of the bytes. So the preflight's reading and the one under
    the workflow lock can only differ when another writer changed the file in between, and then the later
    reading is the one that counts (it is the file this invocation goes on to replace). The same bytes
    judged two ways is no property of the file: neither reading is chosen, and nothing is written or
    requested. A reading whose reconciliation raised validated nothing to compare (Gate B latched it).
    """
    if not (earlier and later):
        return
    (before, before_found), (after, after_found) = earlier[-1], later[-1]
    if before.fingerprint is None or before.fingerprint != after.fingerprint:
        return
    if before[:4] != after[:4] or (None not in (before_found, after_found) and before_found != after_found):
        raise RefreshError(
            "the private state file was judged two ways although it did not change; nothing was "
            "requested or written",
            reason="state_unstable",
        )


def _read_state_file(db_path: str) -> Optional[Dict[str, Any]]:
    """The private state file's content as stored, or None when it is absent or damaged.

    The content is returned as stored apart from the defaults of absent keys: a value that is invalid
    is still there, because ``reconcile_state_with_db`` is what reads it (``_validate_state``) and
    what keeps a damaged safeguard from weakening anything.
    """
    read = classify_state_file(db_path)
    if read.kind not in (_STATE_INTACT, _STATE_LEGACY) or read.document is None:
        return None
    data = read.document
    base = _empty_state()
    for key in _SHARED_FIELDS:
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
        if not isinstance(base["cpd"].get("last_attempt_dates"), list):
            base["cpd"]["last_attempt_dates"] = []
    return base


def load_raw_state(db_path: str) -> Dict[str, Any]:
    """Reads the private state file if present and trustworthy, without touching or creating it."""
    state = _read_state_file(db_path)
    return state if state is not None else _empty_state()


def save_state_atomic(db_path: str, state: Dict[str, Any]) -> None:
    """Atomically writes the private refresh state beside the database with mode 0600.

    The file is version 2: the document is signed (``integrity``) as a reader will see it, after a
    JSON round trip, so that the digest a reader recomputes is the one written here. A state that
    cannot be written as canonical JSON (NaN, a non-text key) fails before anything is created.
    """
    path = state_path(db_path)
    directory = os.path.dirname(path)
    payload = dict(state)
    payload["version"] = STATE_VERSION
    payload = json.loads(_canonical_json({key: value for key, value in payload.items() if key != "integrity"}))
    payload["integrity"] = {"alg": _INTEGRITY_ALG, "digest": state_digest(payload)}
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = os.path.join(
        directory,
        ".tmp-{}-{}.json".format(os.path.basename(path), secrets.token_hex(6)),
    )
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        # Cleanup that re-raises: the failed write is the exception, and only the temporary file goes.
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _save_while_reporting(
    db_path: str, state: Dict[str, Any], log: Callable[[str], None], reporting: bool = True
) -> None:
    """Saves the state from code that is, or is about to be, reporting a fault of its own.

    Persisting a latch must not be lost to, and must not replace, the fault it records, so a failed
    save is logged (the type only) and the fault goes on propagating. With nothing to report
    (``reporting`` false) a failed save is the failure and is raised.
    """
    try:
        save_state_atomic(db_path, state)
    except Exception as exc:
        # Fault-preserving: only while another fault is being reported, which goes on propagating.
        if not reporting:
            raise
        log("[refresh] could not save the private state while reporting an earlier fault ({})".format(type(exc).__name__))


_UTC_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _parse_utc_timestamp(ts: Optional[str]) -> Optional[int]:
    """Epoch seconds of a canonical ``YYYY-MM-DDTHH:MM:SSZ`` instant, None for anything else.

    Strict, so that an invalid instant is unreadable and never a different, real one:
    ``time.strptime`` accepts seconds 60 and 61 and ``calendar.timegm`` rolls them into the next
    minute, and strptime also tolerates unpadded fields, Unicode digits and a lowercase marker.
    The pattern fixes the shape every writer here produces, and arithmetic on the fields then
    rejects every one out of range (the year 0, a day past its month, seconds above 59 included),
    exactly what ``datetime.strptime`` rejects. Nothing that can fail for another reason decides
    it, and the conversion of a valid instant is not caught: its failure is no property of the
    text and propagates, never an unreadable anchor (which would read a cooldown as over).
    """
    if not ts or not isinstance(ts, str) or not _UTC_INSTANT.fullmatch(ts):
        return None
    year, month, day = int(ts[0:4]), int(ts[5:7]), int(ts[8:10])
    hour, minute, second = int(ts[11:13]), int(ts[14:16]), int(ts[17:19])
    if not (_is_calendar_date(ts[:10]) and hour <= 23 and minute <= 59 and second <= 59):
        return None
    return calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0))


def _format_instant(epoch: int) -> str:
    """The canonical ``YYYY-MM-DDTHH:MM:SSZ`` text of an epoch second, for any instant the parser accepts.

    Done as arithmetic on the epoch rather than ``datetime.fromtimestamp``, which raises on some
    platforms for years the parser accepts. The fields are formatted explicitly: glibc's ``%Y`` does not
    zero-pad years below 1000, so ``strftime`` would give non-canonical text on Linux.
    """
    moment = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=epoch)
    return "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
        moment.year, moment.month, moment.day, moment.hour, moment.minute, moment.second)


# What reconciliation can say about a success the state file claims for a run.
# PHANTOM: well-formed evidence in the ledger contradicts the claim: there is no such run, it belongs
# to the other source, it is known to have ended some other way (a status/reason pair a writer
# produces), a reset marker that parses retired it, or its recheck cursor is intact and lacks what
# was claimed. That is what a restored older database looks like, so everything the claim anchored
# goes with it.
# UNVERIFIABLE: the claim or the record that would corroborate it is damaged (unreadable signature,
# a complete run with no readable finish time or a damaged status/reason pair, a reset marker that
# cannot be trusted, a cursor that is not what a recheck writes). That is no evidence of a rollback,
# only of damage, so no success is inferred from it but nothing else is erased on its account:
# malformed evidence is never proof.
_CLAIM_VALID = "valid"
_CLAIM_PHANTOM = "phantom"
_CLAIM_UNVERIFIABLE = "unverifiable"

_OUTCOME_COMPLETE = "complete"
_OUTCOME_INCOMPLETE = "incomplete"
_OUTCOME_DAMAGED = "damaged"


def _run_outcome(row: sqlite3.Row) -> str:
    """Whether a ledger run's status/reason pair shows it completed, shows it did not, or is damaged.

    ``complete`` goes with a completion reason and nothing else does, so a status flipped without its
    reason (or a reason that is not text) cannot show either: that is damage, never evidence.
    """
    status, reason = row["status"], row["reason"]
    if status not in _RUN_STATUSES or not (reason is None or isinstance(reason, str)):
        return _OUTCOME_DAMAGED
    claims_complete = reason in _COMPLETE_REASONS
    if status == "complete":
        return _OUTCOME_COMPLETE if claims_complete else _OUTCOME_DAMAGED
    return _OUTCOME_DAMAGED if claims_complete else _OUTCOME_INCOMPLETE


def _finished_before(row: sqlite3.Row, horizon: int) -> bool:
    """Whether a run's finish time is a readable instant that has already happened."""
    finished = _parse_utc_timestamp(row["finished_at"])
    return finished is not None and finished <= horizon


def _crime_success_claim(conn: sqlite3.Connection, row: Optional[sqlite3.Row], horizon: int) -> str:
    """Whether the ledger corroborates the crimes success run the state file names."""
    if row is None:
        return _CLAIM_PHANTOM
    owner = row["source_id"]
    if owner != CRIME_SOURCE_ID:
        return _CLAIM_PHANTOM if owner == CPD_SOURCE_ID else _CLAIM_UNVERIFIABLE
    outcome = _run_outcome(row)
    if outcome == _OUTCOME_INCOMPLETE:
        return _CLAIM_PHANTOM
    if outcome != _OUTCOME_COMPLETE or not _finished_before(row, horizon):
        return _CLAIM_UNVERIFIABLE  # a complete run has a finish time that is an instant, and past
    try:
        signature = _stored_signature(row)
        retired = _retired_boundary(conn, CRIME_SOURCE_ID)
    except ResumeMismatch:
        return _CLAIM_UNVERIFIABLE
    if signature_scope(signature) != "":
        return _CLAIM_UNVERIFIABLE  # no crime run has a scope: a signature that names one is damaged
    if retired is not None and int(row["run_rowid"]) <= retired:
        return _CLAIM_PHANTOM
    return _CLAIM_VALID


def _cpd_success_claim(
    conn: sqlite3.Connection, row: Optional[sqlite3.Row], cpd_state: Dict[str, Any], horizon: int
) -> str:
    """Whether the ledger corroborates the Find My Car success run the state file names."""
    if row is None:
        return _CLAIM_PHANTOM
    owner = row["source_id"]
    if owner != CPD_SOURCE_ID:
        return _CLAIM_PHANTOM if owner == CRIME_SOURCE_ID else _CLAIM_UNVERIFIABLE
    outcome = _run_outcome(row)
    if outcome == _OUTCOME_INCOMPLETE:
        return _CLAIM_PHANTOM
    if outcome != _OUTCOME_COMPLETE or not _finished_before(row, horizon):
        return _CLAIM_UNVERIFIABLE
    try:
        signature = _stored_signature(row)
        retired = _retired_boundary(conn, CPD_SOURCE_ID)
    except ResumeMismatch:
        return _CLAIM_UNVERIFIABLE
    if retired is not None and int(row["run_rowid"]) <= retired:
        return _CLAIM_PHANTOM
    if cpd_incremental.is_incremental_signature(signature):
        # A private head-refresh success: complete for its own reason, and not retired by an
        # operator reset. It carries no per-date verdicts. An incremental run only ever completes
        # for one of these reasons, so another one (or none) on a complete run is a damaged
        # record, not a different outcome.
        if row["reason"] not in cpd_incremental.COMPLETE_REASONS:
            return _CLAIM_UNVERIFIABLE
        # The state's mode is the claim's own record of which refresh this was. A mode that is not
        # "incremental" beside an incremental run contradicts nothing a restore could produce (the
        # run is the same run), so it is one of the two records damaged, never proof.
        return _CLAIM_VALID if cpd_state.get("last_success_mode") == "incremental" else _CLAIM_UNVERIFIABLE
    if cpd_recheck.is_recheck_signature(signature):
        succ_dates = cpd_state.get("last_success_dates") or []
        if not succ_dates:
            return _CLAIM_VALID
        cursor = _json_object(row["cursor"])
        raw_dates = cursor.get("dates") if cursor is not None else None
        if not isinstance(raw_dates, dict):
            return _CLAIM_UNVERIFIABLE  # not the per-date record a recheck writes: nothing to compare to
        contradicted = False
        for day in succ_dates:
            if day not in raw_dates:
                contradicted = True  # an intact record that does not list the claimed date
                continue
            record = raw_dates[day]
            if (
                not isinstance(record, dict)
                or record.get("status") not in _DATE_STATUSES
                or record.get("interrupted") not in (None, True, False)
            ):
                return _CLAIM_UNVERIFIABLE  # a record that cannot say what happened on the date
            if record.get("status") != cpd_recheck.STATUS_VERIFIED or record.get("interrupted"):
                contradicted = True
        return _CLAIM_PHANTOM if contradicted else _CLAIM_VALID
    # Neither refresh marker is left on a run the state names as a refresh success: a damaged
    # mode marker, which corroborates nothing and refutes nothing.
    return _CLAIM_UNVERIFIABLE


_DATE_STATUSES = frozenset({cpd_recheck.STATUS_VERIFIED}) | frozenset(cpd_recheck.NON_VERIFIED_STATUSES)


def _demote_unverified_success(source_state: Dict[str, Any]) -> None:
    """Keeps an unverifiable success's instant as an attempt anchor before the success is dropped.

    It is not a success any more, but the source was still read then, and dropping the instant
    would make the source due earlier than a readable anchor says.
    """
    success = _parse_utc_timestamp(source_state.get("last_success_at"))
    attempt = _parse_utc_timestamp(source_state.get("last_attempt_at"))
    if success is not None and (attempt is None or success > attempt):
        source_state["last_attempt_at"] = source_state["last_success_at"]


def _attempt_run_gone(runs_by_id: Dict[Any, sqlite3.Row], run_id: str, source_id: str) -> bool:
    """Whether the run a state names as its last attempt is provably not this source's run in this ledger.

    Absent, or a run of the other source: what a restored older database looks like. A run whose
    owner reads as neither source is damage, which proves nothing, so the attempt stands.
    """
    row = runs_by_id.get(run_id)
    if row is None:
        return True
    owner = row["source_id"]
    return owner != source_id and owner in _KNOWN_SOURCES


def reconcile_state_with_db(
    conn: sqlite3.Connection, state: Dict[str, Any], now_epoch: Optional[float] = None
) -> Dict[str, Any]:
    """Reconciles external refresh state against the actual database import_runs ledger.

    If a database was restored from an earlier backup, the external state file might name
    run IDs or scopes absent from the restored database, or runs that are not complete.
    Any claim the ledger contradicts with well-formed evidence is cleared. Never reconstructs
    operational success from an import's complete status alone, bypassing pending/failed maintenance.
    The state is validated first (``_validate_state``) and a damaged safeguard keeps its source
    latched (``_apply_damage``). Whatever raises while it reconciles is the ledger latch on both sources
    (``_contained_failure_state``), never a crash and never a guess; only a failure of that last-resort
    builder itself propagates.
    """
    now = _now_seconds(now_epoch)
    with _lenient_text(conn):
        try:
            return _reconcile(conn, state, now)
        except Exception:
            # Gated boundary (contained loader): the failure is the ``ledger_damaged`` verdict for both
            # sources, with every readable instant of the state kept, never a plan or a cadence.
            return _contained_failure_state(conn, state, now)


def _reconcile(
    conn: sqlite3.Connection, state: Dict[str, Any], now: int, judged: Optional[List[Any]] = None
) -> Dict[str, Any]:
    reconciled, damage, meta_bad = _validate_state(state)
    # Evidence that a run finished "in the future" is judged by the clock this process can see, not
    # the injected wall clock the cadence runs on: the ledger's instants are the system clock's.
    horizon = max(now, int(time.time()))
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
    c_unverifiable = False
    if c_succ_id:
        if c_state.get("last_success_at") is None:
            damage["crimes"] = True  # a run named with no instant: one half of the marker was lost
        if meta_bad["crimes"] or c_state.get("last_success_at") is None:
            c_claim = _CLAIM_UNVERIFIABLE
        else:
            # Malformed evidence is a verdict (``_CLAIM_UNVERIFIABLE``), not an exception: whatever a
            # claim check raises beyond that is no ordinary outcome and is not caught here. It leaves
            # ``_reconcile``, so that the caller names it (Gate B: ``ledger_damaged``; the contained
            # loaders: the conservative state) and never reads it as a source that is merely unverified.
            c_claim = _crime_success_claim(conn, runs_by_id.get(c_succ_id), horizon)
        if c_claim != _CLAIM_VALID:
            c_succ_invalidated = True
            if c_claim == _CLAIM_UNVERIFIABLE:
                c_unverifiable = True
                _demote_unverified_success(c_state)
            c_state["last_success_run_id"] = None
            c_state["last_success_at"] = None
            c_state["last_success_scope"] = None
    elif has_any_runs and (c_state.get("last_success_at") or c_state.get("last_success_scope")):
        # On a database with runs, a crimes success that names no run cannot be corroborated. It says
        # nothing against any run either, so it is dropped (its instant stays an attempt anchor).
        c_succ_invalidated = True
        c_unverifiable = True
        _demote_unverified_success(c_state)
        c_state["last_success_at"] = None
        c_state["last_success_scope"] = None

    c_att_id = c_state.get("last_attempt_run_id")
    if c_att_id and _attempt_run_gone(runs_by_id, c_att_id, CRIME_SOURCE_ID):
        c_state["last_attempt_run_id"] = None
        c_state["last_attempt_at"] = None
        c_state["last_attempt_scope"] = None

    if c_succ_invalidated and not c_unverifiable:
        # DB rollback detected for crimes: clear post-restore attempt anchor so restored run is eligible
        c_state["last_attempt_run_id"] = None
        c_state["last_attempt_at"] = None
        c_state["last_attempt_scope"] = None
        c_state["operator_review_required"] = False
        c_state["latched_fault"] = None

    # 2. Reconcile CPD state against stored runs
    cpd_state = reconciled["cpd"]
    p_succ_id = cpd_state.get("last_success_run_id")
    p_unverifiable = False
    if p_succ_id:
        if cpd_state.get("last_success_at") is None:
            damage["cpd"] = True
        if meta_bad["cpd"] or cpd_state.get("last_success_at") is None:
            p_claim = _CLAIM_UNVERIFIABLE
        else:
            p_claim = _cpd_success_claim(conn, runs_by_id.get(p_succ_id), cpd_state, horizon)  # raises: see crimes
        if p_claim != _CLAIM_VALID:
            p_succ_invalidated = True
            if p_claim == _CLAIM_UNVERIFIABLE:
                p_unverifiable = True
                _demote_unverified_success(cpd_state)
            cpd_state["last_success_run_id"] = None
            cpd_state["last_success_at"] = None
            cpd_state["last_success_dates"] = []
    elif has_any_runs and (cpd_state.get("last_success_at") or cpd_state.get("last_success_dates")):
        p_succ_invalidated = True
        p_unverifiable = True
        _demote_unverified_success(cpd_state)
        cpd_state["last_success_at"] = None
        cpd_state["last_success_dates"] = []

    p_att_id = cpd_state.get("last_attempt_run_id")
    if p_att_id and _attempt_run_gone(runs_by_id, p_att_id, CPD_SOURCE_ID):
        cpd_state["last_attempt_run_id"] = None
        cpd_state["last_attempt_at"] = None
        cpd_state["last_attempt_dates"] = []

    if p_succ_invalidated and not p_unverifiable:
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
        or not _is_recheck_run(runs_by_id[q_run_id])
    ):
        cpd_state["date_queue_run_id"] = None
        cpd_state["date_queue"] = []

    raw_queue = cpd_state.get("date_queue")
    clean_queue: List[str] = []
    seen_queue: Set[str] = set()
    if isinstance(raw_queue, list):
        for dt_item in raw_queue:
            # A queued date is judged by its text (``is_iso_date``): nothing is converted, so nothing is caught.
            if cpd_recheck.is_iso_date(dt_item) and dt_item not in seen_queue:
                clean_queue.append(dt_item)
                seen_queue.add(dt_item)
    cpd_state["date_queue"] = clean_queue

    # 3. Validate date_queue_history against stored recheck runs and non-interrupted verdicts
    history = cpd_state.get("date_queue_history") or {}
    clean_history: Dict[str, Any] = {}
    recheck_runs_list = [
        r for r in run_rows
        if r["source_id"] == CPD_SOURCE_ID and _is_recheck_run(r)
    ]
    for dt_key, entry in history.items():
        if not isinstance(entry, dict) or not cpd_recheck.is_iso_date(dt_key):
            continue  # judged by the text, with nothing converted and nothing caught

        rid = entry.get("last_run_id")
        if rid:
            if not isinstance(rid, str) or rid not in runs_by_id:
                continue
            r_row = runs_by_id[rid]
            if r_row["source_id"] != CPD_SOURCE_ID or not _is_recheck_run(r_row):
                continue
            r_cur = _json_object(r_row["cursor"]) or {}
            r_dates = cpd_recheck.parse_date_results(r_cur.get("dates"))
            dt_entry = r_dates.get(dt_key)
            if not cpd_recheck._is_completed_verdict(dt_key, dt_entry):
                continue
            exp_status = entry.get("last_status")
            if exp_status and dt_entry.get("status") != exp_status:
                continue

        # Count actual distinct completed non-interrupted verdicts in DB for this date
        actual_verdicts = 0
        for r_row in recheck_runs_list:
            r_cur = _json_object(r_row["cursor"]) or {}
            r_dates = cpd_recheck.parse_date_results(r_cur.get("dates"))
            d_rec = r_dates.get(dt_key)
            if cpd_recheck._is_completed_verdict(dt_key, d_rec):
                actual_verdicts += 1

        if has_any_runs and actual_verdicts == 0:
            continue

        att_count = _read_counter(entry.get("attempts")) or 0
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
            # A planner that raises is not a plan that says the marker is stale: its exception leaves
            # ``_reconcile`` (see the success claims above), so the cooldown the marker anchors is never
            # cleared on a failure nobody named.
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
        if not valid_chk:
            if _parse_utc_timestamp(chk_at) is not None and not _readable_check_scope(chk_scope):
                # A marker whose scope is gone or cannot be read is damaged, not outdated: its readable
                # instant still anchors the cadence. (One the database no longer supports is cleared
                # outright.)
                attempt = _parse_utc_timestamp(cpd_state.get("last_attempt_at"))
                if attempt is None or _parse_utc_timestamp(chk_at) > attempt:
                    cpd_state["last_attempt_at"] = chk_at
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

    if c_succ_invalidated and not c_unverifiable and p_succ_invalidated and not p_unverifiable:
        # Both successes are contradicted by well-formed evidence: a restored older database. A damaged
        # claim is no such proof, and keeps the shared attempt anchor.
        reconciled["last_attempt_at"] = None
        reconciled["last_attempt_scope"] = None

    if judged is not None:
        # What the document alone says (its damage and its unreadable success metadata), for the caller that
        # holds two readings of the same bytes to one judgement (``_one_judgement``).
        judged.append((tuple(sorted(damage.items())), tuple(sorted(meta_bad.items()))))
    _apply_damage(conn, reconciled, damage, now)
    return reconciled


def _apply_damage(
    conn: sqlite3.Connection, reconciled: Dict[str, Any], damage: Dict[str, bool], now: int
) -> None:
    """Merges the ledger's rebuild into a state in which any safeguard was present but invalid.

    A file with one detected defect cannot be trusted to be right everywhere (the same corruption may
    have flipped a boolean to another valid-looking one), so both sources are merged field by field,
    conservatively, and never to less than either side says:

    * latch: a readable latch of the file keeps its own fault; else the ledger's latch gives its
      reason; else a source that holds the damage itself (or both, when a shared field does) is
      latched ``state_damaged``. A source that does not hold the damage and has no fault of either
      kind stays unlatched;
    * attempt anchor: the later of the readable state instant and the readable ledger instant;
    * maintenance: owed, since the state can no longer show that it ran.

    Only damage triggers this: a state with nothing invalid is authoritative, and the ledger never
    re-latches what an operator cleared.
    """
    if not (damage["shared"] or damage["crimes"] or damage["cpd"]):
        return
    reconciled["maintenance_pending"] = True
    shared_anchors = [_parse_utc_timestamp(reconciled.get("last_attempt_at"))]
    for source_id, key in ((CRIME_SOURCE_ID, "crimes"), (CPD_SOURCE_ID, "cpd")):
        info = _ledger_source(conn, source_id, now)
        scope = reconciled[key]
        known = [stamp for stamp in (_parse_utc_timestamp(scope.get("last_attempt_at")), info["anchor"]) if stamp is not None]
        anchor = max(known) if known else None
        if anchor is not None:
            scope["last_attempt_at"] = _format_instant(anchor)
            shared_anchors.append(anchor)
        own_damage = damage["shared"] or damage[key]
        has_fault = scope.get("latched_fault") is not None and _valid_fault(scope["latched_fault"])
        if info["fault"] is not None or own_damage:
            scope["operator_review_required"] = True
            if not has_fault:
                if info["fault"] is not None:
                    scope["latched_fault"] = {"reason": info["fault"][0], "at": info["fault"][1]}
                else:
                    scope["latched_fault"] = {
                        "reason": _STATE_DAMAGED,
                        "at": _format_instant(anchor) if anchor is not None else None,
                    }
    if damage["shared"]:
        top = [stamp for stamp in shared_anchors if stamp is not None]
        if top:
            reconciled["last_attempt_at"] = _format_instant(max(top))


def _conservative_state(
    conn: Any, raw: Any, now: int, salvaged: Optional[int] = None, latest: Optional[Dict[str, int]] = None
) -> Dict[str, Any]:
    """The most conservative state that can be built when the state or the ledger cannot be read.

    Every source is latched ``state_damaged`` (dated by its latest readable instant, or None),
    maintenance is owed, no success is recorded, and each attempt anchor is the latest readable
    instant of the state or the ledger, so nothing is made due earlier than a readable instant says
    (``salvaged`` is the latest instant read from a file that could not be parsed, which cannot be
    assigned to a source and so anchors both). The ledger's side is the latest refresh activity of
    the source (``_ledger_source``) and, when the ledger gate has already read it, ``latest``: the
    latest readable activity of any unretired run of the source, a historical traversal included,
    which a state that vouches for nothing can no longer say was not an attempt. Nothing is skipped on
    a failure: a part that raises (validation never does for any value, the ledger read raises only on an
    internal failure) propagates, out of the gate that called this last resort, before anything is
    written, rather than leaving an anchor out.
    """
    state = _empty_state()
    state["maintenance_pending"] = True
    clean: Optional[Dict[str, Any]] = None
    if raw is not None:
        clean = _validate_state(raw)[0]
    overall: List[int] = [salvaged] if salvaged is not None else []
    if clean is not None:
        for name in _INSTANT_FIELDS:
            stamp = _parse_utc_timestamp(clean.get(name))
            if stamp is not None:
                overall.append(stamp)
    for source_id, key in ((CRIME_SOURCE_ID, "crimes"), (CPD_SOURCE_ID, "cpd")):
        stamps: List[int] = [salvaged] if salvaged is not None else []
        if clean is not None:
            for name in _INSTANT_FIELDS:
                stamp = _parse_utc_timestamp(clean[key].get(name))
                if stamp is not None:
                    stamps.append(stamp)
        anchor_in_ledger = _ledger_source(conn, source_id, now)["anchor"]
        if anchor_in_ledger is not None:
            stamps.append(anchor_in_ledger)
        if latest and latest.get(key) is not None:
            stamps.append(latest[key])
        anchor = max(stamps) if stamps else None
        if anchor is not None:
            state[key]["last_attempt_at"] = _format_instant(anchor)
            overall.append(anchor)
        state[key]["operator_review_required"] = True
        state[key]["latched_fault"] = {
            "reason": _STATE_DAMAGED,
            "at": _format_instant(anchor) if anchor is not None else None,
        }
    if overall:
        state["last_attempt_at"] = _format_instant(max(overall))
    return state


def _contained_failure_state(
    conn: Any, raw: Any, now: int, salvaged: Optional[int] = None
) -> Dict[str, Any]:
    """What a contained loader returns when reading the ledger for it raised: the gate's verdict.

    The conservative state (``_conservative_state``) latched ``ledger_damaged`` on both sources over every
    readable instant of ``raw``, the same verdict Gate B gives a reconciliation that raises, so that a
    loader below the gate never offers a ``state_damaged`` latch that ``--force`` would clear for a
    ledger that could not be read.
    """
    state = _conservative_state(conn, raw, now, salvaged=salvaged)
    _latch_ledger_damage(state, _SOURCE_KEYS, before=raw if isinstance(raw, dict) else None)
    return state


def _read_counter(value: Any) -> Optional[int]:
    """A ledger run counter as a count, or None when it is not one that can be trusted.

    Strict: only a finite, non-negative whole number is a count. ``int()`` reads 0.5 as 0 and takes
    True for 1, keeps -1 as a count below zero, and raises on text, a blob, NULL, NaN and infinity.
    Every one of those is a counter that cannot show what the run did, which is not the same as
    showing it did nothing, so a caller reads None as uncertainty and never as zero. Lost-state
    recovery and the abnormal-exit readback both read through this, so the two cannot disagree
    about what a counter says.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and math.isfinite(value) and value >= 0 and value == math.floor(value):
        return int(value)
    return None


def _counter_rise(value: Any, start: int) -> Optional[int]:
    """How far a run counter rose above where this invocation found it, None when it cannot be told.

    A counter that cannot be read, or that fell below its starting value (which a counter only
    ever rises from), is damaged: it neither shows a commit nor rules one out.
    """
    count = _read_counter(value)
    return None if count is None or count < start else count - start


def _landed(page_rise: Optional[int], write_rise: Optional[int]) -> Optional[bool]:
    """Whether pages or rows provably landed (True), provably did not (False), or cannot be told (None).

    A readable rise proves a commit whatever the other counter says. The lack of one is only proven
    when both counters can be read.
    """
    if (page_rise or 0) > 0 or (write_rise or 0) > 0:
        return True
    return None if page_rise is None or write_rise is None else False


# How a run that ended on a source fault is recorded in the ledger, and the latch run_refresh gives
# the same outcome in the private state. A transient fault (``source_fault``, ``request_failed``) is
# retried by design and latches nothing.
_LEDGER_LATCHES = {
    ("failed", "schema_changed"): "schema_changed",
    ("unavailable", "access_denied"): "access_denied",
    ("failed", cpd_incremental.REASON_BASELINE): "baseline_invalid",
}
# The only other pairs a writer ends a ``failed`` or ``unavailable`` run with. Any pair that is
# neither a latching fault nor one of these (NULL, another case, a blob, a reason beside the wrong
# status) is a damaged record of a fault, not a benign outcome.
_BENIGN_FAULTS = frozenset({("failed", "request_failed"), ("failed", "source_fault")})
# Reasons only a run that ended on a fault is given; on any other status the status was lost.
_FAULT_ONLY_REASONS = frozenset(
    {"schema_changed", "access_denied", cpd_incremental.REASON_BASELINE, "request_failed", "source_fault"}
)

# The shape of a historical Find My Car traversal's signature: every field the collector writes,
# and none of the markers only a refresh run carries.
_TRAVERSAL_KEYS = frozenset(traversal_signature("", "ASC"))
_TRAVERSAL_SORT = traversal_signature("", "ASC")["sort"]
# The fields only a refresh run writes: the incremental head refresh's mode, algorithm, ordering and
# page limits, and with them the ``mode`` a date recheck writes (whatever value it now holds).
_REFRESH_ONLY_KEYS = frozenset(cpd_incremental.incremental_signature()) - _TRAVERSAL_KEYS


def _is_traversal_signature(signature: Dict[str, Any]) -> bool:
    """Whether a readable signature positively is a historical traversal's.

    A signature that has lost its fields is not shown to be one, whatever else it lacks.
    """
    return (
        _TRAVERSAL_KEYS <= set(signature)
        and signature.get("source") == CPD_SOURCE_ID
        and signature.get("sort") == _TRAVERSAL_SORT
    )


def _has_recheck_evidence(row: sqlite3.Row) -> bool:
    """Whether a run's cursor is the checkpoint only a date recheck writes (per-date results and totals).

    The recheck counterpart of the collector's incremental evidence: a recheck run whose mode marker
    was lost carries the signature of a blank traversal, and this is what still tells them apart.
    """
    cursor = _json_object(row["cursor"])
    return cursor is not None and isinstance(cursor.get("dates"), dict) and isinstance(cursor.get("totals"), dict)


def _nested_deeper_than(text: Any, limit: int) -> bool:
    """Whether a stored JSON text opens more than ``limit`` brackets at once, outside its strings.

    A loop over the text (the scan ``_bounded_json`` makes), so no depth can exhaust the stack: it says
    whether ``json`` can have recursed out of the text, which is a property of the text alone.
    """
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")  # brackets and quotes are ASCII, whatever surrounds them
    if not isinstance(text, str):
        return False
    depth = 0
    position = 0
    while True:
        match = _JSON_TOKEN.search(text, position)
        if match is None:
            return False
        position = match.end()
        head = match.group()[0]
        if head == '"':
            body = _JSON_STRING_BODY.match(text, position)
            if body is None:
                return False  # a string that never ends: nothing past it is read
            position = body.end()
        elif head in "[{":
            depth += 1
            if depth > limit:
                return True
        elif head in "]}":
            depth -= 1


def _has_incremental_evidence(row: sqlite3.Row, signature: Dict[str, Any]) -> bool:
    """``cpd_incremental._has_incremental_evidence``, reading a cursor nested too deep to parse as evidence,
    and holding the collector's "no evidence" to a reading of the cursor of its own.

    The collector reads a cursor that is not a JSON text (no text at all, or what its decoder refuses) as no
    evidence itself, and lets anything else it raises out. The one thing text can still make it raise is
    RecursionError, for a cursor nested past what ``json`` parses (Gate B refuses any deeper than 32, so the
    ledger is already latched): nothing then shows the run was a traversal, so it counts as a refresh run,
    which only adds anchors. That reading belongs to the text and is decided by it: a RecursionError over a
    cursor that does not nest past the gate's bound (``_nested_deeper_than``) is no property of the cursor, so
    it is never guessed into an answer either way (one would promote a run, which can erase an older latch;
    the other would drop one) and propagates to the gate like any other exception.

    "No evidence" is the answer that drops a latch (the run is taken for a traversal), and the decoder's own
    verdict on invalid text cannot be told from a failure that raises the same: so it stands only when this
    module's reader of the same cursor finds no walk key either. Two readings that disagree are a failure, not
    an answer: it reaches the gate as ledger damage (``RefreshError``), never a latch dropped on one reading.
    """
    try:
        found = cpd_incremental._has_incremental_evidence(row, signature)
    except RecursionError:
        # Narrowed: only text too deep for json is unreadable evidence; any other recursion is internal.
        if not _nested_deeper_than(row["cursor"], _LEDGER_JSON_MAX_DEPTH):
            raise
        return True  # unreadable, so not shown to be a traversal
    if found:
        return True
    cursor = _load_json(row["cursor"]) if row["cursor"] else None
    if isinstance(cursor, dict) and any(key in cursor for key in cpd_incremental._CURSOR_KEYS):
        raise RefreshError(
            "the collector found no incremental evidence in a run cursor that holds some; "
            "the ledger cannot be read consistently",
            reason=_LEDGER_DAMAGED,
            exit_code=2,
        )
    return False


def _is_refresh_run(source_id: str, row: sqlite3.Row) -> bool:
    """Whether a ledger run is one a refresh may have made, and so one the private state would record.

    Every crime run is. A Find My Car run is only if it is an incremental head refresh or a date
    recheck: a historical traversal is not a refresh attempt and neither anchors a cooldown nor
    latches a refresh. The mode marker that tells them apart is what a damaged record loses first,
    so a run is not taken for a traversal on its absence. It is a refresh run when its signature
    carries any field only a refresh run writes (a mode of any value, the algorithm, the page
    limits), any incremental fingerprint (the collector's own evidence: sentinels, algorithm, cursor
    keys), or the recheck cursor; and when its signature cannot be read, or has lost the fields of a
    traversal's, nothing shows it was a traversal, so it counts. Only a signature that positively
    is a traversal's is left out.
    """
    if source_id == CRIME_SOURCE_ID:
        return True
    try:
        signature = _stored_signature(row)
    except ResumeMismatch:
        return True
    if _REFRESH_ONLY_KEYS & set(signature):
        return True
    if _has_incremental_evidence(row, signature) or _has_recheck_evidence(row):
        return True
    return not _is_traversal_signature(signature)


_LEDGER_ACTIVITY_COLUMNS = ("started_at", "heartbeat_at", "finished_at")


def _ledger_activity(row: sqlite3.Row, ceiling: Optional[int] = None) -> Optional[int]:
    """When a ledger run last did anything: the latest valid instant of its start, heartbeat or finish.

    ``started_at`` is when the run was created and resuming never moves it, so it alone does not
    say which run was attempted last. None when none of the three is a valid ISO UTC instant.
    This is the latest *readable* instant, which anchors the cooldown; whether the run may have
    done something later than it is ``_ledger_activity_unreadable``'s question. With a ``ceiling``
    (the present) only instants that have already happened count: that is the reading that orders
    runs, since an instant in the future is no proof of anything.
    """
    known = [
        stamp
        for stamp in (_parse_utc_timestamp(row[column]) for column in _LEDGER_ACTIVITY_COLUMNS)
        if stamp is not None and (ceiling is None or stamp <= ceiling)
    ]
    return max(known) if known else None


def _ledger_activity_unreadable(row: sqlite3.Row) -> bool:
    """Whether a run recorded an activity instant that cannot be read, so its last one is unknown.

    A NULL records nothing (a run that has not finished has no ``finished_at``). Anything else that
    is not a valid ISO UTC instant did record something, which may be later than every instant
    that can be read, so the readable maximum is then only a lower bound of the run's activity.
    """
    return any(
        row[column] is not None and _parse_utc_timestamp(row[column]) is None
        for column in _LEDGER_ACTIVITY_COLUMNS
    )


def _ledger_activity_in_future(row: sqlite3.Row, now: int) -> bool:
    """Whether a run recorded an instant that has not happened yet, which no real run can have.

    It cannot be ordered against the real ones, so it is as unorderable as an unreadable instant.
    It still anchors the cooldown: a readable anchor is never read as earlier than it says.
    """
    return any(
        stamp is not None and stamp > now
        for stamp in (_parse_utc_timestamp(row[column]) for column in _LEDGER_ACTIVITY_COLUMNS)
    )


def _ledger_instant(row: sqlite3.Row) -> Optional[str]:
    """The recorded instant a latch is dated by: the run's finish, else its start, else its heartbeat.

    Only a readable one. The latch is saved into the state file, so it never carries a stored value
    that is not an instant (or one that cannot be serialised at all); it carries None instead.
    """
    for column in ("finished_at", "started_at", "heartbeat_at"):
        if _parse_utc_timestamp(row[column]) is not None:
            return row[column]
    return None


def _ledger_fault(source_id: str, row: sqlite3.Row) -> Optional[str]:
    """The latch run_refresh gives the way this ledger run ended, or None when it gives none.

    A ``failed`` or ``unavailable`` run is a benign transient fault only for the pairs a writer
    produces for one. Every other pair is a damaged record of a fault and cannot be shown to be a
    benign one: it latches, as ``unreadable_outcome``, and so does a baseline fault of a source that
    has no baseline. So does a fault reason beside a status that is not a fault (the status was
    lost) and a status outside the vocabulary.
    """
    status, reason = row["status"], row["reason"]
    if status in ("failed", "unavailable"):
        fault = _LEDGER_LATCHES.get((status, reason))
        if fault == cpd_incremental.REASON_BASELINE and source_id != CPD_SOURCE_ID:
            return _UNREADABLE_OUTCOME  # a baseline only exists for the incremental head refresh
        if fault is not None:
            return fault
        return None if (status, reason) in _BENIGN_FAULTS else _UNREADABLE_OUTCOME
    if status not in _RUN_STATUSES or reason in _FAULT_ONLY_REASONS:
        return _UNREADABLE_OUTCOME
    return None


def _ledger_committed(row: sqlite3.Row) -> bool:
    """Whether a ledger run committed anything; a counter that cannot be read cannot rule it out."""
    for column in ("pages_committed", "rows_written"):
        count = _read_counter(row[column])
        if count is None or count > 0:
            return True
    return False


_ROWID_TEXT = re.compile(r"(?:0|[1-9][0-9]{0,17})")


def _retired_boundary(conn: sqlite3.Connection, source_id: str) -> Optional[int]:
    """The last run rowid an operator reset retired for this source, or None when there was no reset.

    The marker is the rowid of a run that existed when the reset was made, written as plain decimal
    text, and no code deletes a run, so one beyond every rowid the ledger holds can only be damage.
    Like a marker that is not a plain count (``int`` would also read ``" 7 "`` and ``"1_0"``) it
    raises ``ResumeMismatch``: a caller can then say nothing was shown to be retired, which is the
    safe reading wherever retirement would clear something.
    """
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = ?", (RESET_KEY_PREFIX + source_id,)
    ).fetchone()
    if row is None:
        return None
    value = row["value"]
    if not isinstance(value, str) or not _ROWID_TEXT.fullmatch(value):
        raise ResumeMismatch(
            "this source's reset marker cannot be read, so no run can be shown to postdate "
            "the reset; rerun with --refresh to start a new run"
        )
    retired = int(value)
    top = conn.execute("SELECT MAX(rowid) FROM import_runs").fetchone()[0]
    if retired > (top or 0):
        raise ResumeMismatch(
            "this source's reset marker is beyond every run in the ledger, so it cannot be trusted; "
            "rerun with --refresh to start a new run"
        )
    return retired


def _ledger_source(conn: sqlite3.Connection, source_id: str, now: int) -> Dict[str, Any]:
    """What the unretired run ledger still proves about one source's refresh safeguards.

    Returns ``anchor`` (epoch of the latest readable activity of any refresh run, or None), ``fault``
    (``(reason, instant)`` of the latch the latest attempt earns, or None), ``committed`` (whether any
    refresh run may have committed pages, so maintenance is owed) and ``runs`` (how many refresh runs
    there are). Shared by the lost-file rebuild, the merge into a damaged state and the last-resort
    fallback, so the three cannot read the ledger differently.
    """
    info: Dict[str, Any] = {"anchor": None, "fault": None, "committed": False, "runs": 0}
    try:
        retired = _retired_boundary(conn, source_id)
    except ResumeMismatch:
        retired = None  # cannot tell what was retired, so nothing is discounted
    rows = conn.execute(
        "SELECT rowid AS run_rowid, status, reason, started_at, heartbeat_at, finished_at, "
        "pages_committed, rows_written, query_signature, cursor "
        "FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC",
        (source_id,),
    ).fetchall()
    runs = [
        row
        for row in rows
        if (retired is None or int(row["run_rowid"]) > retired) and _is_refresh_run(source_id, row)
    ]
    info["runs"] = len(runs)
    if not runs:
        return info
    info["committed"] = any(_ledger_committed(row) for row in runs)
    activity = [
        (
            _ledger_activity(row),
            _ledger_activity(row, ceiling=now),
            _ledger_activity_unreadable(row) or _ledger_activity_in_future(row, now),
            row,
        )
        for row in runs
    ]
    known = [stamp for stamp, _, _, _ in activity if stamp is not None]
    if known:
        info["anchor"] = max(known)
    # The latest attempt is the run with the latest activity that has already happened. A run
    # that cannot be dated, that has any recorded instant it cannot read, or that has one that
    # has not happened yet, may be later than any ordered instant says, so it is a candidate
    # too: a latch is never erased on a guess.
    ordered = [stamp for _, stamp, _, _ in activity if stamp is not None]
    latest = max(ordered) if ordered else None
    for _, stamp, unorderable, row in activity:
        candidate = stamp is None or unorderable or stamp == latest
        fault = _ledger_fault(source_id, row) if candidate else None
        if fault is not None:
            info["fault"] = (fault, _ledger_instant(row))
            break
    return info


# --- Gate B: the run ledger must be what the writers in this package produce ---------------------

_SOURCE_KEY = {CRIME_SOURCE_ID: "crimes", CPD_SOURCE_ID: "cpd"}
_SOURCE_KEYS = ("crimes", "cpd")
# The (status, reason) pairs the writers in this package end a run with, from every ``finish_run``
# (crimes, the Find My Car traversal, the date recheck, the incremental head refresh), the start of a
# run (``running``, no reason) and ``db.recover_abandoned_runs`` (``partial/interrupted``). A pair
# outside this set was written by nothing here, so it is damage, never evidence of anything.
_WRITER_OUTCOMES = frozenset(
    {
        ("running", None),
        ("partial", "budget_reached"),
        ("partial", "interrupted"),
        ("partial", cpd_incremental.REASON_ORDERING),
        ("partial", cpd_incremental.REASON_RESUME),
        ("partial", cpd_recheck.REASON_UNVERIFIED),
        ("complete", "traversal_complete"),
        ("complete", "no_results"),
        ("complete", cpd_incremental.REASON_OVERLAP),
        ("failed", "schema_changed"),
        ("failed", "request_failed"),
        ("failed", "source_fault"),
        ("failed", cpd_incremental.REASON_BASELINE),
        ("unavailable", "access_denied"),
    }
)
# Bounds on what a row may hold, each well above any real ledger (signatures reach 375 characters at
# depth 1, cursors 24,673 at depth 3). A larger value is not read at all.
_LEDGER_SCALAR_MAX_CHARS = 4096
_LEDGER_SIGNATURE_MAX_CHARS = 64 * 1024
_LEDGER_CURSOR_MAX_CHARS = 4 * 1024 * 1024
_LEDGER_JSON_MAX_DEPTH = 32
# A start further ahead of the clock than this is not clock skew.
_LEDGER_FUTURE_SLACK = 86400
_LEDGER_TEXT_COLUMNS = (
    "id", "source_id", "status", "reason", "started_at", "heartbeat_at", "finished_at",
    "requested_from", "requested_to", "schema_version",
)
_LEDGER_NUMBER_COLUMNS = ("page_budget", "pages_committed", "rows_seen", "rows_written")
_SIGNATURE_TEXT_FIELDS = (
    "endpoint", "record_type", "sort", "sortdir", "mode", "algorithm", "ordering", "select", "order",
    "primary_type",
)


def _bounded_column(name: str, limit: int) -> str:
    """The SQL that reads a column only when it is short, with its storage class beside it."""
    return "CASE WHEN length(CAST({0} AS BLOB)) <= {1} THEN {0} END AS {0}, typeof({0}) AS {0}__type".format(name, limit)


_LEDGER_SQL = "SELECT rowid AS run_rowid, {} FROM import_runs ORDER BY rowid".format(
    ", ".join(
        [_bounded_column(name, _LEDGER_SCALAR_MAX_CHARS) for name in _LEDGER_TEXT_COLUMNS]
        + ["{0}, typeof({0}) AS {0}__type".format(name) for name in _LEDGER_NUMBER_COLUMNS]
        + [
            _bounded_column("query_signature", _LEDGER_SIGNATURE_MAX_CHARS),
            _bounded_column("cursor", _LEDGER_CURSOR_MAX_CHARS),
        ]
    )
)


def _signature_valid(signature: Dict[str, Any], source_id: str) -> bool:
    """Whether a stored query signature is shaped as every writer shapes one: flat, of this source.

    No signature holds a container (their nesting depth is 1), the fields a writer sets have the
    types it sets them with, and the dates and the page size are real ones.
    """
    if signature.get("source") != source_id:
        return False
    if any(isinstance(value, (dict, list)) for value in signature.values()):
        return False
    if any(name in signature and not isinstance(signature[name], str) for name in _SIGNATURE_TEXT_FIELDS):
        return False
    page_size = signature.get("page_size", 1)
    if type(page_size) is not int or page_size < 1:
        return False
    since, until = signature.get("since"), signature.get("until")
    if any(day is not None and not _is_iso_date(day) for day in (since, until)):
        return False
    return not (since is not None and until is not None and since > until)


def _ledger_row_defects(row: Dict[str, Any], horizon: int) -> List[str]:
    """What is wrong with one run row, as names of columns (never their values)."""
    defects: List[str] = []
    for name in _LEDGER_TEXT_COLUMNS + ("query_signature", "cursor"):
        if row[name] is None and row[name + "__type"] != "null":
            defects.append(name)  # present, but too large to be read
    run_id = row["id"]
    if not (isinstance(run_id, str) and _RUN_ID_V4.fullmatch(run_id)):
        defects.append("id")
    source_id = row["source_id"]
    if not (isinstance(source_id, str) and source_id in _SOURCE_KEY):
        defects.append("source_id")
    status = row["status"]
    if not (isinstance(status, str) and status in _RUN_STATUSES):
        defects.append("status")
    elif (status, row["reason"]) not in _WRITER_OUTCOMES:
        defects.append("outcome")
    started = _parse_utc_timestamp(row["started_at"])
    if started is None or started > horizon:
        defects.append("started_at")
    for name in ("heartbeat_at", "finished_at"):
        if row[name] is not None and _parse_utc_timestamp(row[name]) is None:
            defects.append(name)
    for name in ("pages_committed", "rows_seen", "rows_written"):
        if type(row[name]) is not int or row[name] < 0:
            defects.append(name)
    if row["page_budget"] is not None and (type(row["page_budget"]) is not int or row["page_budget"] < 1):
        defects.append("page_budget")
    start, end = row["requested_from"], row["requested_to"]
    for name, day in (("requested_from", start), ("requested_to", end)):
        if day is not None and not _is_iso_date(day):
            defects.append(name)
    if _is_iso_date(start) and _is_iso_date(end) and start > end:
        defects.append("requested_range")
    version = row["schema_version"]
    if not (isinstance(version, str) and version):
        defects.append("schema_version")
    signature = _bounded_json(row["query_signature"], _LEDGER_SIGNATURE_MAX_CHARS, _LEDGER_JSON_MAX_DEPTH)
    if not isinstance(signature, dict) or (
        isinstance(source_id, str) and source_id in _SOURCE_KEY and not _signature_valid(signature, source_id)
    ):
        defects.append("query_signature")
    if row["cursor__type"] != "null" and not isinstance(
        _bounded_json(row["cursor"], _LEDGER_CURSOR_MAX_CHARS, _LEDGER_JSON_MAX_DEPTH), dict
    ):
        defects.append("cursor")
    return defects


def _names_other_source(row: Dict[str, Any]) -> bool:
    """Whether a row's signature names a registered source other than the row's own.

    The source column and the signature then disagree about whose run it is and nothing in the row
    settles it, so the row is evidence about both sources and proof about neither.
    """
    signature = _bounded_json(row["query_signature"], _LEDGER_SIGNATURE_MAX_CHARS, _LEDGER_JSON_MAX_DEPTH)
    owner = signature.get("source") if isinstance(signature, dict) else None
    return isinstance(owner, str) and owner in _SOURCE_KEY and owner != row["source_id"]


def _names_run(value: Any, run_ids: Set[str]) -> bool:
    """Whether any text in a parsed JSON value is one of the run ids (a loop, so no depth can exhaust the stack)."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if item in run_ids:
                return True
        elif isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def check_ledger_integrity(conn: sqlite3.Connection, now_epoch: Optional[float] = None) -> Dict[str, Any]:
    """Gate B: whether every run the ledger holds is what a writer in this package produces.

    Every ``import_runs`` row that a strictly valid reset marker has not retired is validated (see
    ``_ledger_row_defects``); a reset marker that does not parse, lies beyond every run or names no
    registered source retires nothing and is itself damage. Returns ``ok``; ``sources`` (the keys,
    ``crimes`` and ``cpd``, of the sources the damage can affect: a row's own, both for a row whose
    source is not registered or whose signature names the other registered source, which cannot both
    be right); ``defects`` (column names with the number of rows, never values); ``latest`` (per key,
    the latest readable activity instant of an unretired row, valid or not, of every source the row can
    belong to); and ``invalid_ids`` (a sorted list of the ids of the invalid rows that are run ids,
    which a state that names one must not take as proof that the run is gone).
    Reads one row at a time, never raises: whatever it cannot read is damage to both sources.
    """
    with _lenient_text(conn):
        try:
            return _check_ledger(conn, _now_seconds(now_epoch))
        except Exception:
            # Gate B boundary: a ledger that cannot be read through is damage to both sources.
            return {"ok": False, "sources": set(_SOURCE_KEYS), "defects": {"ledger": 1}, "latest": {}, "invalid_ids": []}


def _check_ledger(conn: sqlite3.Connection, now: int) -> Dict[str, Any]:
    horizon = max(now, int(time.time())) + _LEDGER_FUTURE_SLACK
    defects: Dict[str, int] = {}
    damaged: Set[str] = set()
    latest: Dict[str, int] = {}
    invalid_ids: Set[str] = set()

    def note(names: Sequence[str], keys: Set[str]) -> None:
        damaged.update(keys)
        for name in names:
            defects[name] = defects.get(name, 0) + 1

    top = conn.execute("SELECT MAX(rowid) FROM import_runs").fetchone()[0] or 0
    retired: Dict[str, int] = {}
    prefix = RESET_KEY_PREFIX
    for marker_key, marker in conn.execute(
        "SELECT key, value FROM schema_meta WHERE substr(key, 1, ?) = ?", (len(prefix), prefix)
    ).fetchall():
        source_id = marker_key[len(prefix):] if isinstance(marker_key, str) else None
        usable = isinstance(marker, str) and _ROWID_TEXT.fullmatch(marker) is not None and int(marker) <= top
        if usable and source_id in _SOURCE_KEY:
            retired[source_id] = int(marker)
        else:
            note(["reset_marker"], {_SOURCE_KEY[source_id]} if source_id in _SOURCE_KEY else set(_SOURCE_KEYS))

    cursor = conn.execute(_LEDGER_SQL)
    try:
        names = [column[0] for column in cursor.description]
        for values in cursor:
            row = dict(zip(names, values))
            source_id = row["source_id"]
            known = isinstance(source_id, str) and source_id in _SOURCE_KEY
            if known and source_id in retired and int(row["run_rowid"]) <= retired[source_id]:
                continue  # retired by a valid reset: no longer part of the ledger
            row_defects = _ledger_row_defects(row, horizon)
            keys = {_SOURCE_KEY[source_id]} if known else set(_SOURCE_KEYS)
            if known and "query_signature" in row_defects and _names_other_source(row):
                keys = set(_SOURCE_KEYS)  # its source and its signature name different owners: either could be it
            for name in _LEDGER_ACTIVITY_COLUMNS:
                stamp = _parse_utc_timestamp(row[name])
                if stamp is not None:
                    for key in keys:
                        latest[key] = max(latest.get(key, stamp), stamp)
            if row_defects:
                note(row_defects, keys)
                if isinstance(row["id"], str) and _RUN_ID_V4.fullmatch(row["id"]):
                    invalid_ids.add(row["id"])
    finally:
        cursor.close()  # a statement left open would keep the table locked for whoever writes next
    return {"ok": not defects, "sources": damaged, "defects": defects, "latest": latest, "invalid_ids": sorted(invalid_ids)}


def _latch_ledger_damage(
    state: Dict[str, Any],
    keys: Sequence[str],
    latest: Optional[Dict[str, int]] = None,
    before: Optional[Dict[str, Any]] = None,
) -> None:
    """Latches ``ledger_damaged`` on the named sources of a state, losing no readable instant.

    The operator-review latch is set, maintenance is owed, and no success stands (a success the
    ledger can no longer corroborate is dropped, its instant kept as an attempt anchor). Each attempt
    anchor becomes the latest readable instant among the state's, the ledger's and those of the state
    document as it was before reconciliation (``before``, which reconciling against a ledger that
    cannot be believed may have cleared) for that source, and the shared one the latest of
    everything, so the cooldown is never shorter than a readable instant says.
    """
    latest = latest or {}
    # Validation never raises for any value; an internal failure propagates rather than lose ``before``.
    earlier = _validate_state(before)[0] if before is not None else None
    state["maintenance_pending"] = True
    overall = [_parse_utc_timestamp(state.get(name)) for name in _INSTANT_FIELDS]
    if earlier is not None:
        overall += [_parse_utc_timestamp(earlier.get(name)) for name in _INSTANT_FIELDS]
    for key in keys:
        scope = state[key]
        known = [_parse_utc_timestamp(scope.get(name)) for name in _INSTANT_FIELDS] + [latest.get(key)]
        if earlier is not None:
            known += [_parse_utc_timestamp(earlier[key].get(name)) for name in _INSTANT_FIELDS]
        anchors = [stamp for stamp in known if stamp is not None]
        anchor = max(anchors) if anchors else None
        scope["last_success_at"] = None
        scope["last_success_run_id"] = None
        if key == "crimes":
            scope["last_success_scope"] = None
        else:
            scope["last_success_dates"] = []
        if anchor is not None:
            scope["last_attempt_at"] = _format_instant(anchor)
            overall.append(anchor)
        scope["operator_review_required"] = True
        scope["latched_fault"] = {
            "reason": _LEDGER_DAMAGED,
            "at": _format_instant(anchor) if anchor is not None else None,
        }
    state["last_success_at"] = None
    state["last_success_scope"] = None
    top = [stamp for stamp in overall if stamp is not None]
    if top:
        state["last_attempt_at"] = _format_instant(max(top))


def recover_state_from_ledger(conn: sqlite3.Connection, now_epoch: Optional[float] = None) -> Dict[str, Any]:
    """Reconciled state for a database whose private state file is gone, so no safeguard is lost.

    Without the file nothing says a source was just attempted, that it faulted, or that the
    maintenance after its writes passed, and a bare empty state would call it due at once, let it
    retry a latched fault unreviewed and trust unverified data. The unretired run ledger still
    holds the evidence, so it is rebuilt, conservatively:

    * ``last_attempt_at``: the latest recorded activity (start, heartbeat or finish) of any
      unretired refresh run of the source, so a lost file cannot make a just-attempted source due;
    * ``operator_review_required`` and ``latched_fault``: from the source's refresh run with the
      latest activity when it ended ``failed/schema_changed``, ``unavailable/access_denied`` or
      ``failed/baseline_invalid`` (the outcomes run_refresh latches), or ``failed``/``unavailable``
      with any other pair than the benign transient ones, a fault reason beside another status, or a
      status outside the vocabulary (``unreadable_outcome``). Runs are ordered by activity,
      never by creation: resuming a run does not move its ``started_at``, so an older run can be
      the latest attempt. A later run of any outcome supersedes a fault, and ``--force`` stays the
      explicit override. Runs that tie for latest, that have any recorded timestamp that cannot be
      read (the readable ones then only bound their activity from below), or that carry an instant
      that has not happened yet, cannot be ordered, and then the latch is kept when any of them
      carries one. Readable timestamps still anchor the cooldown; only a valid ISO UTC instant is
      readable, never a normalized one;
    * ``maintenance_pending`` (top level): when any unretired refresh run of either source
      committed pages (``pages_committed`` or ``rows_written`` above zero, or a counter that is not
      a whole non-negative number), because the ledger cannot show that geocode and the quality
      pass ran after them. The next live refresh then runs that idempotent maintenance, even when
      no source is due, before any success can be recorded; a dry run only reports it. A run that
      committed nothing owes none.

    A refresh run is recognised by the evidence the collector itself reads, not by a mode marker a
    damaged record may have lost (``_is_refresh_run``), and a retirement marker that cannot be
    trusted retires nothing (``_retired_boundary``). A success timestamp is never inferred from
    the ledger: a complete run proves the scope was read, not that its maintenance passed, so no
    ``last_success_*`` is reconstructed. A genuinely fresh source, with no refresh run, stays due.

    Whatever raises while the ledger is read for it is the ledger latch on both sources
    (``_contained_failure_state``), never a crash; only a failure of that last-resort builder itself
    propagates.
    """
    now = _now_seconds(now_epoch)
    with _lenient_text(conn):
        try:
            return _recover_from_ledger(conn, now)
        except Exception:
            # Gated boundary (contained loader): the ``ledger_damaged`` verdict for both sources.
            return _contained_failure_state(conn, None, now)


def _recover_from_ledger(conn: sqlite3.Connection, now: int) -> Dict[str, Any]:
    state = _empty_state()
    for source_id, key in ((CRIME_SOURCE_ID, "crimes"), (CPD_SOURCE_ID, "cpd")):
        info = _ledger_source(conn, source_id, now)
        if info["committed"]:
            state["maintenance_pending"] = True
        if info["anchor"] is not None:
            state[key]["last_attempt_at"] = _format_instant(info["anchor"])
        if info["fault"] is not None:
            state[key]["operator_review_required"] = True
            state[key]["latched_fault"] = {"reason": info["fault"][0], "at": info["fault"][1]}
    return state


def _state_from(
    conn: sqlite3.Connection,
    read: _StateRead,
    now: int,
    contained: bool,
    latest: Optional[Dict[str, int]] = None,
    judged: Optional[List[Any]] = None,
) -> Dict[str, Any]:
    """The state a classified file stands for, reconciled with the ledger where the file is trusted.

    A damaged file takes the one conservative path and none of it is read; ``latest`` is the ledger
    gate's per-source latest readable activity, which anchors that path (an absent file is rebuilt
    from refresh activity only). Without ``contained`` an exception from the ledger reconciliation
    propagates, so that Gate B can name it ledger damage, and ``judged`` receives what the validation
    of a trusted document found (see ``_reconcile``).
    """
    if read.kind == _STATE_BROKEN:
        return _conservative_state(conn, None, now, salvaged=read.salvaged, latest=latest)
    if read.kind == _STATE_ABSENT:
        return _recover_from_ledger(conn, now)
    if contained:
        return reconcile_state_with_db(conn, read.document, now_epoch=now)
    return _reconcile(conn, read.document, now, judged)


def _load_state(conn: sqlite3.Connection, db_path: str, now_epoch: Optional[float] = None) -> Dict[str, Any]:
    """Gate A and the ledger reconciliation, contained: whatever raises is the ledger latch on both sources.

    This is the layer below Gate B (the ledger is taken as it is, valid or not); ``load_reconciled_state``
    is the entry point that checks the ledger first. A failure keeps every readable instant of a trusted
    file (``_contained_failure_state``).
    """
    now = _now_seconds(now_epoch)
    read = classify_state_file(db_path)
    trusted = read.document if read.kind in (_STATE_INTACT, _STATE_LEGACY) else None
    with _lenient_text(conn):
        try:
            return _state_from(conn, read, now, contained=True)
        except Exception:
            # Gated boundary (contained loader): the ``ledger_damaged`` verdict for both sources.
            return _contained_failure_state(conn, trusted, now, salvaged=read.salvaged)


def _load_gated_state(
    conn: sqlite3.Connection,
    db_path: str,
    now_epoch: Optional[float] = None,
    reads: Optional[List[Tuple[_StateRead, Any]]] = None,
) -> Tuple[Dict[str, Any], Set[str]]:
    """The planning state under both gates, with the keys of the sources the ledger blocks.

    Gate B first: the ledger's damage names the sources it blocks, and so does a trusted state that
    names a run only an invalid row holds. Gate A classifies the state file and the state is built from
    it (ledger-only recovery for a file that is absent, reconciliation for one that is trusted, the
    conservative path for one that is damaged). Whatever raises while the ledger is read for that is
    ledger damage to both sources. The blocked sources are then latched ``ledger_damaged`` over
    whatever that state said, losing no readable instant. No ledger or file content makes it raise; an
    internal failure of Gate A propagates, since it is no verdict on the file (see ``classify_state_file``).
    A text cell of the ledger that is not UTF-8 is read as unreadable (``_lenient_text``) throughout, so it
    is damage to its own row and costs the reads beside it nothing. ``reads``, when given, receives the
    classification with what the validation of a trusted document found (None when nothing was validated),
    so that a caller that reads the state twice can hold the two readings to one judgement.
    """
    now = _now_seconds(now_epoch)
    with _lenient_text(conn):
        ledger = check_ledger_integrity(conn, now)
        read = classify_state_file(db_path)
        trusted = read.document if read.kind in (_STATE_INTACT, _STATE_LEGACY) else None
        blocked = set(ledger["sources"])
        judged: List[Any] = []
        invalid_ids = set(ledger.get("invalid_ids") or ())
        if trusted is not None and invalid_ids:
            # A source whose state names a run that only an invalid row holds is latched whatever that
            # row says it belongs to: a row damaged in its owner too names nobody, and cannot show
            # that the run is gone.
            blocked.update(key for key in _SOURCE_KEYS if _names_run(trusted.get(key), invalid_ids))
        try:
            state = _state_from(conn, read, now, contained=False, latest=ledger.get("latest"), judged=judged)
        except Exception:
            # Gate B boundary: whatever reading the ledger for the state raised is ``ledger_damaged`` on
            # both sources (latched below, saved by a live run, not cleared by --force).
            blocked = set(_SOURCE_KEYS)
            state = _conservative_state(conn, trusted, now, salvaged=read.salvaged, latest=ledger.get("latest"))
    if blocked:
        _latch_ledger_damage(
            state, [key for key in _SOURCE_KEYS if key in blocked], ledger.get("latest"), before=trusted
        )
    if reads is not None:
        reads.append((read, judged[-1] if judged else None))
    return state, blocked


def load_reconciled_state(
    conn: sqlite3.Connection, db_path: str, now_epoch: Optional[float] = None
) -> Dict[str, Any]:
    """The private state as a refresh plans from it, under the state gate and the ledger gate.

    The one gated entry point: no ledger or file content makes it raise (an internal failure of Gate A
    propagates, as no verdict on the file), and it reads bounded material only. The state file is
    classified (``classify_state_file``) and the ledger is checked (``check_ledger_integrity``) before
    anything is believed; a damaged file or an invalid ledger yields the conservative latches above,
    never a guess. ``run_refresh`` reads the blocked sources itself through ``_load_gated_state``.
    """
    return _load_gated_state(conn, db_path, now_epoch)[0]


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


def _maintenance_owed(state: Dict[str, Any], interval_days: int, now_epoch: float) -> bool:
    """Whether pending maintenance may run on its own, with no source due.

    It is local (no request), but it backs the database up and writes, so a pass that keeps
    failing is not repeated every tick: after an attempt it waits out the cadence interval like any
    other. A state with no recorded attempt, as one rebuilt from the ledger, owes it at once.
    """
    if not state.get("maintenance_pending"):
        return False
    attempted = _parse_utc_timestamp(state.get("last_attempt_at"))
    return attempted is None or int(now_epoch) - attempted >= interval_days * 86400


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
        stored = _stored_signature(unfinished)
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

    # Each bound is judged by its text and only then converted (``_overlap_bound``): a conversion that fails
    # on a valid bound reaches ``_contained_plan`` rather than quietly narrowing the scope.
    bounds: List[Any] = []
    last_succ_scope = state.get("crimes", {}).get("last_success_scope")
    if isinstance(last_succ_scope, dict):
        bounds.append(last_succ_scope.get("until"))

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
                prev_until_str = _stored_signature(latest_comp).get("until")
            except ResumeMismatch:
                # Narrowed: an unreadable signature records no bound. Any other failure reaches
                # ``_contained_plan``, which latches the source ``ledger_damaged``.
                pass
        bounds.append(prev_until_str)

    max_loaded_row = conn.execute(
        "SELECT MAX(occurred_date) AS max_date FROM events WHERE source_id = ?",
        (CRIME_SOURCE_ID,),
    ).fetchone()
    if max_loaded_row and max_loaded_row["max_date"]:
        bounds.append(max_loaded_row["max_date"])
    for value in bounds:
        bound = _overlap_bound(value)
        if bound is not None:
            candidates.append(bound)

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
    # Decided by the text (``is_iso_date``), never by a conversion inside a handler: a frontier that is a date
    # is converted further down with nothing caught, so a failure there reaches the planning boundary.
    valid_frontier = frontier if cpd_recheck.is_iso_date(frontier) else None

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
        att = _read_counter(meta.get("attempts")) or 0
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
            att = _read_counter(meta.get("attempts")) or 0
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
        last_attempted_set = {
            d for d in (state.get("cpd", {}).get("last_attempt_dates") or []) if isinstance(d, str)
        }
        fresh_candidates = [
            d
            for d in recent_candidates
            if (_read_counter((history.get(d) if isinstance(history.get(d), dict) else {}).get("attempts")) or 0) == 0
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


def plan_cpd_incremental(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Read-only plan of an incremental head refresh; no network, no writes."""
    return cpd_incremental.plan_incremental(conn)


# The clock values ``_wall_utc_iso`` formats: from the epoch to the last second of the year 9999.
_WALL_CLOCK_LIMIT = 253402300800


def _wall_utc_iso(wall_now_fn: Optional[Callable[[], float]] = None) -> str:
    """The injected wall clock as a canonical instant; a value that is no usable clock reading reads the system clock.

    The value is validated first (a real number, finite, in the range ``datetime`` formats) and then converted
    with nothing caught: a clock that raises, or a conversion of a value that passed, is no property of the
    reading and propagates, never a different instant chosen in its place.
    """
    if wall_now_fn is None or wall_now_fn is time.time:
        return utcnow()
    val = wall_now_fn()
    if (
        isinstance(val, bool)
        or not isinstance(val, numbers.Real)
        or not math.isfinite(val)
        or not 0 <= val < _WALL_CLOCK_LIMIT
    ):
        return utcnow()
    return datetime.fromtimestamp(float(val), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def _counters_advanced(
    conn: sqlite3.Connection, run_id: str, pages: int, written: int, unread: Optional[List[str]] = None
) -> Optional[bool]:
    """Whether this invocation committed anything to the run: its counters rose above the start.

    A resumed run's row already holds earlier invocations' pages, so only a rise above the
    counters it started from is this invocation's. None means the counters could not be read, or
    cannot be trusted (not whole non-negative numbers, below where this invocation started, a row
    that is no longer there), so the caller cannot tell and must not skip maintenance on a guess.

    This runs in a ``finally`` that has to let the original exception go on propagating, so it
    never raises: whatever the readback or the conversion does, the answer is "cannot tell". Every
    readback that is no reading of the run is also named in ``unread``: one that raised (the exception's
    type), found no row (``missing_row``) or found counters it cannot trust (``untrusted_counters``).
    With no fault of its own to report, the caller then cannot read the ledger back and latches the
    source (``ledger_damaged``) rather than record a success over it.
    """
    try:
        row = conn.execute(
            "SELECT pages_committed, rows_written FROM import_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            if unread is not None:
                unread.append("missing_row")
            return None
        rises = (_counter_rise(row["pages_committed"], pages), _counter_rise(row["rows_written"], written))
    except Exception as exc:
        # Gated boundary over the readback: "cannot tell" marks the writes unverified, and ``unread`` makes a
        # caller with no fault in flight latch the source; beside a fault in flight that fault is what is reported.
        if unread is not None:
            unread.append(type(exc).__name__)
        return None
    if unread is not None and None in rises:
        unread.append("untrusted_counters")
    return _landed(*rises)


def _run_deltas(
    conn: sqlite3.Connection,
    run_id: str,
    pages: int,
    seen: int,
    written: int,
    unread: Optional[List[str]] = None,
) -> Tuple[int, int, int, Optional[bool]]:
    """What this invocation added to a run, for its result: ``(pages, seen, written, landed)``.

    Read as strictly as ``_counters_advanced`` and, like it, never raising from a handler that has a
    fault of its own to report. A counter that cannot be read reports as 0 and makes ``landed``
    None (True or False when pages or rows provably did or did not land), so the caller runs
    maintenance rather than skipping it on a guess. A readback that is no reading of the run (it raised,
    found no row or found a counter it cannot trust) is named in ``unread``, as for ``_counters_advanced``:
    it is also called on the success path, where nothing else is reported.
    """
    try:
        row = conn.execute(
            "SELECT pages_committed, rows_seen, rows_written FROM import_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            if unread is not None:
                unread.append("missing_row")
            return 0, 0, 0, None
        rises = (
            _counter_rise(row["pages_committed"], pages),
            _counter_rise(row["rows_seen"], seen),
            _counter_rise(row["rows_written"], written),
        )
    except Exception as exc:
        # Gated boundary over the readback: landed None marks the writes unverified, and ``unread`` makes a
        # caller with no fault in flight latch the source; beside a fault in flight that fault is what is reported.
        if unread is not None:
            unread.append(type(exc).__name__)
        return 0, 0, 0, None
    if unread is not None and None in rises:
        unread.append("untrusted_counters")
    return rises[0] or 0, rises[1] or 0, rises[2] or 0, _landed(rises[0], rises[2])


def _contained_plan(
    state: Dict[str, Any], key: str, blocked: Set[str], plan: Callable[[], Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """The plan a source's planner makes, or None and a ``ledger_damaged`` latch when it raises.

    Planning reads the ledger, so anything unexpected it raises (a value no gate foresaw) is ledger
    damage to that source and never a crash. A ``ResumeMismatch`` is the visible refusal planners
    have always raised for a run that cannot be resumed as recorded, and still propagates.
    """
    try:
        return plan()
    except ResumeMismatch:
        raise
    except Exception:
        # Planning boundary: what a planner raises is ``ledger_damaged`` on its own source (saved by a
        # live run, not cleared by --force), never a different plan.
        blocked.add(key)
        _latch_ledger_damage(state, (key,))
        return None


def _plan_sources(
    conn: sqlite3.Connection,
    state: Dict[str, Any],
    blocked: Set[str],
    sources: str,
    incremental: bool,
    max_dates: int,
    today: date,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The crime and CPD plans of the requested sources that the ledger has not blocked."""
    crime_plan = None
    cpd_plan = None
    if sources in ("crimes", "both") and "crimes" not in blocked:
        crime_plan = _contained_plan(state, "crimes", blocked, lambda: plan_crime_scope(conn, state, today=today))
    if sources in ("cpd", "both") and "cpd" not in blocked:
        cpd_plan = _contained_plan(
            state,
            "cpd",
            blocked,
            lambda: plan_cpd_incremental(conn)
            if incremental
            else plan_cpd_queue(conn, state, max_dates=max_dates, today=today),
        )
    return crime_plan, cpd_plan


def _requested_keys(sources: str) -> List[str]:
    return [key for key in _SOURCE_KEYS if sources in (key, "both")]


def _blocked_fields(blocked_sources: List[str]) -> Dict[str, Any]:
    """What a report that stopped at the ledger gate says: the reason, and the sources it blocks."""
    return {
        "reason": _LEDGER_DAMAGED,
        "blocked": True,
        "blocked_reason": _LEDGER_DAMAGED,
        "blocked_sources": list(blocked_sources),
    }


def _blocked_plan(plan: Optional[Dict[str, Any]], key: str, blocked: Set[str]) -> Optional[Dict[str, Any]]:
    """A blocked source's plan: what the ledger gate says in place of a plan that was never made."""
    if key not in blocked:
        return plan
    return {
        "available": False,
        "reason": _LEDGER_DAMAGED,
        "blocked": True,
        "blocked_reason": _LEDGER_DAMAGED,
        "would_request": False,
    }


def _clear_latches(state: Dict[str, Any], ledger_blocked: Set[str]) -> None:
    """``--force``: clears the operator-review latch of every source the ledger gate has not blocked.

    A source the ledger blocks keeps its ``ledger_damaged`` latch whichever source this run requested:
    a run of the other source must not erase what only a repaired ledger and an operator's own run of
    that source may clear.
    """
    for key in _SOURCE_KEYS:
        if key not in ledger_blocked:
            state[key]["operator_review_required"] = False
            state[key]["latched_fault"] = None


def _carry_blocks(
    state: Dict[str, Any], blocked: Set[str], earlier_blocked: Set[str], earlier_state: Dict[str, Any]
) -> None:
    """Keeps the sources an earlier read of this invocation blocked blocked in a later one.

    The state is read again under the workflow lock, and what that read finds (a planner that now
    succeeds, a ledger that now reads) must not release what the preflight latched: this invocation
    goes on as the preflight judged it. The latch is applied over the state just read, losing no
    instant the preflight's state held.
    """
    carried = [key for key in _SOURCE_KEYS if key in earlier_blocked]
    blocked.update(earlier_blocked)
    if carried:
        _latch_ledger_damage(state, carried, before=earlier_state)


class _CommitGuard(object):
    """The post-commit invariant of ``run_refresh``, enforced once, at its outermost level under the workflow lock.

    Once a collector has been entered (a request may have been made and a page committed), an exception that
    leaves ``run_refresh`` for any reason other than the collector's own exit leaves a saved state that owes
    maintenance (``maintenance_pending``), records no success, and latches the affected source
    ``ledger_damaged``: the source whose stage was running, or every source whose collector was entered when
    the exception came from the shared maintenance, the final save or the outcome. The original exception
    goes on propagating unchanged. That covers whatever no handler foresaw in the bookkeeping after the
    requests (a readback, a conversion, the re-plan, the queue and history, the maintenance, a save): none
    of it can then end as an unlatched state that owes nothing.

    The collector's own exit is the exception the collector itself raised (``collector``): a source fault
    refresh classifies and re-raises once the state is saved, or an abnormal exit (a second interrupt, a
    database error) its readback in the stage's ``finally`` has already accounted for, the documented
    abnormal-exit contract: maintenance runs over the counters read back and stays owed only if it cannot
    finish. (Owing it after it passed, and latching for a second interrupt, would change that tested
    contract; see ``tests/test_cpd_incremental_refresh.py``.)

    Geocode and quality still run on this path when a collector was entered (``run_refresh``'s outer
    ``finally``): committed rows, a crime reimport's reset block centroids especially, are left stale
    otherwise, the passes are local, idempotent and contained, and they make no request. Their passing does
    not clear what is owed, because what the run committed could not be accounted for; the next run that
    an operator lets through (the latch needs ``--force``) runs them again.
    """

    def __init__(self, db_path: str, log: Callable[[str], None]) -> None:
        self.db_path = db_path
        self.log = log
        self.state: Optional[Dict[str, Any]] = None
        self.entered: List[str] = []  # the sources whose collector was entered, in order
        self.active: Optional[str] = None  # the source whose stage is running
        self.collector_error: Optional[BaseException] = None  # what the last collector raised itself
        self._entering: Optional[str] = None

    def stage(self, key: Optional[str]) -> None:
        """The source whose stage runs now (None: between stages, the maintenance, the outcome)."""
        self.active = key

    def collector(self, state: Dict[str, Any], key: str) -> "_CommitGuard":
        """``with guard.collector(state, key): <collector call>``: arms the guard and records the collector's own exit."""
        self.state = state
        if key not in self.entered:
            self.entered.append(key)
        self._entering = key
        return self

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, exc: Optional[BaseException], tb: Any) -> bool:
        if self._entering is not None:
            # The end of a collector call: what it raised is its own exit, recorded and never caught here.
            self._entering = None
            if exc is not None:
                self.collector_error = exc
            return False
        # The end of the workflow lock's extent: an exception that is not the collector's own exit, after a
        # collector was entered, leaves the invariant saved. Nothing is caught: it goes on propagating.
        if self.escaping(exc):
            self.hold()
            _save_while_reporting(self.db_path, self.state, self.log)  # never replaces the exception
        return False

    def escaping(self, exc: Optional[BaseException]) -> bool:
        """Whether ``exc`` leaving the run is one the invariant covers."""
        return exc is not None and self.state is not None and bool(self.entered) and exc is not self.collector_error

    def hold(self) -> None:
        """The verdict the invariant leaves: maintenance owed, no success, the affected sources latched."""
        state = self.state
        if state is None:
            return
        keys = (self.active,) if self.active is not None else tuple(self.entered)
        state["maintenance_pending"] = True
        try:
            _latch_ledger_damage(state, keys)
        except Exception:
            # Fault-preserving: an exception is already leaving the run and stays the one reported. The latch
            # that keeps every anchor could not be built, so the plain one is set: review required, no success.
            state["maintenance_pending"] = True
            state["last_success_at"] = None
            state["last_success_scope"] = None
            for key in keys:
                state[key]["operator_review_required"] = True
                state[key]["latched_fault"] = {"reason": _LEDGER_DAMAGED, "at": None}
                state[key]["last_success_at"] = None
                state[key]["last_success_run_id"] = None


def run_refresh(
    db_path: str = DEFAULT_DB_PATH,
    interval_days: int = DEFAULT_INTERVAL_DAYS,
    dry_run: bool = False,
    force: bool = False,
    sources: str = "both",
    max_dates: int = DEFAULT_MAX_DATES,
    cpd_mode: str = DEFAULT_CPD_MODE,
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
    """Executes or plans a bounded, lock-serialized refresh run.

    Both integrity gates run before any planning (see the module docstring). When the ledger gate
    blocks a source this run requests, nothing is requested, backed up, started or recorded as a
    success, whatever ``force`` says: a dry run reports ``status`` ``blocked`` (``blocked``,
    ``blocked_reason`` and ``blocked_sources`` name why, and the plan of a blocked source says so), and
    a live run saves the ``ledger_damaged`` latch and reports ``status`` ``failed`` with the same reason.
    A run that does not request a blocked source goes on, and leaves it as it found it, after saving
    what the gate latched for it (even when the run itself finds nothing due): ``--force`` clears only
    the latches of sources the ledger has not blocked, and the maintenance the gate owes stays pending
    whatever the run's own maintenance does.
    """
    if interval_days not in VALID_INTERVAL_DAYS:
        raise ValueError("interval_days must be 1 or 3")
    if sources not in VALID_SOURCES:
        raise ValueError("sources must be crimes, cpd, or both")
    if max_dates < 1 or max_dates > MAX_MAX_DATES:
        raise ValueError("max_dates must be between 1 and {}".format(MAX_MAX_DATES))
    if cpd_mode not in VALID_CPD_MODES:
        raise ValueError("cpd_mode must be recheck or incremental")
    incremental = cpd_mode == "incremental"

    combined_requests, combined_seconds = validate_budget_overrides(max_requests, max_seconds)
    effective_delay = max(MIN_DELAY, float(delay))
    stop_cb = should_stop or (lambda: False)
    today = chicago_today()

    # Preflight database via guarded read-only snapshot first. Both gates run before any planning:
    # the sources the ledger blocks are not planned at all, and a planner that raises blocks its own.
    ro_conn = _open_readonly_snapshot(db_path)
    try:
        preflight_epoch = wall_now_fn()
        preflight_reads: List[Tuple[_StateRead, Any]] = []
        state, ledger_blocked = _load_gated_state(ro_conn, db_path, now_epoch=preflight_epoch, reads=preflight_reads)
        crime_plan, cpd_plan = _plan_sources(
            ro_conn, state, ledger_blocked, sources, incremental, max_dates, today
        )
        cadence = check_cadence(
            state, interval_days=interval_days, sources=sources, force=force, now_epoch=preflight_epoch
        )
        maintenance_owed = _maintenance_owed(state, interval_days, preflight_epoch)
    finally:
        ro_conn.close()
    blocked_sources = [key for key in _requested_keys(sources) if key in ledger_blocked]
    # What this read blocked, and the state it latched that over, outlive the re-read under the lock.
    preflight_blocked, preflight_state = ledger_blocked, state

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
        report: Dict[str, Any] = {
            "mode": "dry_run",
            "status": "planned",
            "reason": "dry_run" if cadence["due"] else "not_due",
            "sources_requested": sources,
            "cpd_mode": cpd_mode,
            "cadence": cadence,
            "maintenance_pending": bool(state.get("maintenance_pending")),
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
        if blocked_sources:
            report.update(_blocked_fields(blocked_sources), status="blocked")
            report["crimes_plan"] = _blocked_plan(crime_plan, "crimes", ledger_blocked) if "crimes" in _requested_keys(sources) else None
            report["cpd_plan"] = _blocked_plan(cpd_plan, "cpd", ledger_blocked) if "cpd" in _requested_keys(sources) else None
        return report

    # A source the ledger blocks, requested or not, goes on to the locked path, which latches it in the
    # state file before any return.
    if not ledger_blocked and not cadence["due"] and not maintenance_owed:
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

    # The post-commit invariant (``_CommitGuard``), applied while the workflow lock is still held.
    guard = _CommitGuard(db_path, log)
    with workflow_lock(db_path), guard:
        # Re-check under the workflow lock
        ro_conn = _open_readonly_snapshot(db_path)
        try:
            locked_epoch = wall_now_fn()
            locked_reads: List[Tuple[_StateRead, Any]] = []
            state, ledger_blocked = _load_gated_state(ro_conn, db_path, now_epoch=locked_epoch, reads=locked_reads)
            # Gate A is derived again from the file, never carried: the reading under the lock decides for a
            # file another writer changed, and the same bytes judged two ways fail visibly here, unwritten.
            _one_judgement(preflight_reads, locked_reads)
            _carry_blocks(state, ledger_blocked, preflight_blocked, preflight_state)
            cadence = check_cadence(
                state, interval_days=interval_days, sources=sources, force=force, now_epoch=locked_epoch
            )
            # No source is due but maintenance is owed (a lost state file cannot show it ran): only
            # that runs below, with no request, and nothing it does is a refresh to record.
            maintenance_only = not cadence["due"] and _maintenance_owed(state, interval_days, locked_epoch)
            blocked_sources = [key for key in _requested_keys(sources) if key in ledger_blocked]
            if not blocked_sources and not cadence["due"] and not maintenance_only:
                if ledger_blocked:
                    # A source this run does not request, latched by the gate: saved, so that the
                    # latch outlives a repair of the ledger it was raised over.
                    save_state_atomic(db_path, state)
                return {
                    "mode": "live",
                    "status": "skipped",
                    "reason": "not_due",
                    "sources_requested": sources,
                    "cadence": cadence,
                    "writes_performed": False,
                }
            crime_plan, cpd_plan = _plan_sources(
                ro_conn, state, ledger_blocked, sources, incremental, max_dates, today
            )
            blocked_sources = [key for key in _requested_keys(sources) if key in ledger_blocked]
            if blocked_sources:
                cadence = check_cadence(
                    state, interval_days=interval_days, sources=sources, force=force, now_epoch=locked_epoch
                )
        finally:
            ro_conn.close()

        if ledger_blocked:
            # Gate B: what it latched, for any source, is saved before anything that can return or
            # fail (the backup, the maintenance) and --force does not clear it while the ledger is
            # still damaged.
            save_state_atomic(db_path, state)
        if blocked_sources:
            # No request, no backup, no new run and no success for a source the gate has blocked.
            return dict(
                _blocked_fields(blocked_sources),
                mode="live",
                status="failed",
                sources_requested=sources,
                cadence=cadence,
                crimes_plan=_blocked_plan(crime_plan, "crimes", ledger_blocked) if "crimes" in _requested_keys(sources) else None,
                cpd_plan=_blocked_plan(cpd_plan, "cpd", ledger_blocked) if "cpd" in _requested_keys(sources) else None,
                writes_performed=False,
            )

        sources_to_run = cadence["sources_due"] if not force else (
            ["crimes", "cpd"] if sources == "both" else [sources]
        )

        crimes_due = "crimes" in sources_to_run and crime_plan is not None
        cpd_due = "cpd" in sources_to_run and cpd_plan is not None
        cpd_has_work = bool(
            cpd_due
            and not incremental
            and cpd_plan.get("available")
            and cpd_plan.get("selected_dates")
        )
        cpd_inc_work = bool(cpd_due and incremental and cpd_plan.get("available"))

        crimes_result: Optional[Dict[str, Any]] = None
        cpd_result: Optional[Dict[str, Any]] = None
        geocode_result: Optional[Dict[str, Any]] = None
        quality_result: Optional[Dict[str, Any]] = None
        committed_writes = False
        # Set only when an attempt ended abnormally and its run counters could not be read back.
        writes_unverified = False
        # Set when the ledger could not be read back after the run (see the readback planning below).
        ledger_failed = False
        fatal_error: Optional[BaseException] = None

        def _readback_unread(key: str, unread: List[str], reporting: bool) -> None:
            """What a counter readback that is no reading (named in ``unread``: it raised, found no row or
            found counters it cannot trust) leaves: the writes are unverified.

            With no fault of its own to report (``reporting`` false) the run cannot read the ledger back,
            so the source is latched ``ledger_damaged`` and the run fails (``ledger_failed``), saved below
            and never recorded as a success; beside a fault being reported that fault is the outcome.
            """
            nonlocal writes_unverified, ledger_failed
            if not unread:
                return
            writes_unverified = True
            if not reporting:
                _latch_ledger_damage(state, (key,))
                ledger_failed = True

        crime_completed_info: Optional[Tuple[str, str, str]] = None
        cpd_completed_info: Optional[Tuple[str, List[str]]] = None
        now_ts = _wall_utc_iso(wall_now_fn)

        if cpd_due and not cpd_has_work and not cpd_inc_work:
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
        needs_writes = crimes_due or cpd_has_work or cpd_inc_work or had_prior_maintenance_pending

        if not needs_writes:
            if force:
                _clear_latches(state, ledger_blocked)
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

        # Operator override via force clears latched faults, but not the ledger gate's
        if force:
            _clear_latches(state, ledger_blocked)

        attempt_ts = _wall_utc_iso(wall_now_fn)
        state["last_attempt_at"] = attempt_ts
        state["last_attempt_scope"] = {"sources": sources, "interval_days": interval_days}
        state["maintenance_pending"] = True
        save_state_atomic(db_path, state)

        conn = connect(db_path)
        body_done = False
        try:
            # --- Source 1: chicago-crimes ---
            if crimes_due and crime_plan is not None:
                guard.stage("crimes")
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

                    c_done = False
                    try:
                        with guard.collector(state, "crimes"):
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
                        c_unread: List[str] = []
                        delta_pages, delta_seen, delta_written, landed = _run_deltas(
                            conn, c_summary["run_id"], init_c_pages, init_c_seen, init_c_written, unread=c_unread
                        )
                        if landed:
                            committed_writes = True
                        elif landed is None:
                            writes_unverified = True
                        _readback_unread("crimes", c_unread, reporting=False)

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
                        if c_unread:
                            crimes_result["writes_unverified"] = True  # the counts above could not be read back
                        if c_summary["status"] == "complete":
                            crime_completed_info = (
                                c_summary["run_id"],
                                c_summary["requested_from"],
                                c_summary["requested_to"],
                            )
                        save_state_atomic(db_path, state)
                        c_done = True
                    except BudgetExceeded as exc:
                        delta_pages = 0
                        delta_seen = 0
                        delta_written = 0
                        c_unread = []
                        if reg_c_id:
                            delta_pages, delta_seen, delta_written, landed = _run_deltas(
                                conn, reg_c_id, init_c_pages, init_c_seen, init_c_written, unread=c_unread
                            )
                            if landed:
                                committed_writes = True
                            elif landed is None:
                                writes_unverified = True
                            # An exhausted budget is the run's outcome (partial), not a fault being reported.
                            _readback_unread("crimes", c_unread, reporting=False)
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
                        if c_unread:
                            crimes_result["writes_unverified"] = True
                        c_done = True
                    except (ParseError, AccessDenied, RequestFailed) as exc:
                        fatal_error = exc
                        delta_pages = 0
                        delta_seen = 0
                        delta_written = 0
                        c_unread = []
                        if reg_c_id:
                            delta_pages, delta_seen, delta_written, landed = _run_deltas(
                                conn, reg_c_id, init_c_pages, init_c_seen, init_c_written, unread=c_unread
                            )
                            if landed:
                                committed_writes = True
                            elif landed is None:
                                writes_unverified = True
                            _readback_unread("crimes", c_unread, reporting=True)  # the source fault is the outcome

                        reason_val = getattr(exc, "reason", "schema_changed")
                        if isinstance(exc, AccessDenied):
                            state["crimes"]["operator_review_required"] = True
                            state["crimes"]["latched_fault"] = {"reason": "access_denied", "at": utcnow()}
                        elif isinstance(exc, ParseError) and not isinstance(exc, TransientSourceFault):
                            state["crimes"]["operator_review_required"] = True
                            state["crimes"]["latched_fault"] = {"reason": "schema_changed", "at": utcnow()}
                        _save_while_reporting(db_path, state, log)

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
                        if c_unread:
                            crimes_result["writes_unverified"] = True
                        c_done = True
                    finally:
                        # As for the incremental branch below: every way out of the import lands
                        # here, including the ones nothing above catches (a second interrupt
                        # signal, an unexpected database error). A page committed before it is a
                        # real write, and a crime reimport can reset derived block centroids, so
                        # it must reach geocode and quality like a caught fault's do instead of
                        # the outer finally finding committed_writes still False and clearing
                        # maintenance_pending. Nothing is caught: the exception keeps going. A readback
                        # that raises with nothing in flight (the success path too) latches the source.
                        if reg_c_id:
                            c_in_flight = not c_done and sys.exc_info()[0] is not None  # c_done: see body_done
                            c_unread_after: List[str] = []
                            advanced = _counters_advanced(
                                conn, reg_c_id, init_c_pages, init_c_written, unread=c_unread_after
                            )
                            if advanced is None:
                                writes_unverified = True
                            elif advanced:
                                committed_writes = True
                            _readback_unread("crimes", c_unread_after, reporting=fatal_error is not None or c_in_flight)
                            if c_unread_after and crimes_result is not None:
                                crimes_result["writes_unverified"] = True
                guard.stage(None)

            # --- Source 2 (incremental mode): head refresh to overlap ---
            if (
                fatal_error is None
                and not ledger_failed
                and not stop_cb()
                and not shared_budget.is_exhausted
                and cpd_inc_work
            ):
                guard.stage("cpd")
                with source_lock(db_path, CPD_SOURCE_ID):
                    recover_abandoned_runs(conn, CPD_SOURCE_ID)
                    i_budget = BudgetTracker(
                        max_attempts=DEFAULT_CPD_MAX_ATTEMPTS,
                        max_seconds=DEFAULT_CPD_MAX_SECONDS,
                        delay=effective_delay,
                        now_fn=now_fn,
                        sleep_fn=sleep_fn,
                        parent=shared_budget,
                    )
                    # The attempt anchors the cadence before any request, so a failed or
                    # partial attempt keeps its full interval. Queue, history and recheck
                    # success markers are deliberately left as the recheck mode left them.
                    state["cpd"]["last_attempt_at"] = attempt_ts
                    state["cpd"]["last_attempt_run_id"] = None
                    state["cpd"]["last_attempt_dates"] = []
                    state["cpd"]["last_attempt_mode"] = "incremental"
                    save_state_atomic(db_path, state)
                    i_client = BudgetedHttpClient(
                        budget=i_budget,
                        base_timeout=timeout,
                        should_stop=stop_cb,
                        opener=opener,
                    )

                    i_started: Dict[str, Any] = {}

                    def _on_incremental_start(run_obj: Run) -> None:
                        i_started["id"] = run_obj.id
                        # The counters this invocation started from: a resumed run's row already
                        # holds earlier invocations' pages, and only the difference is new here.
                        i_started["pages"] = int(run_obj.pages_committed)
                        i_started["written"] = int(run_obj.rows_written)
                        state["cpd"]["last_attempt_run_id"] = run_obj.id
                        save_state_atomic(db_path, state)

                    i_done = False
                    try:
                        with guard.collector(state, "cpd"):
                            i_summary = cpd_incremental.import_newest(
                                conn,
                                i_client,
                                should_stop=stop_cb,
                                log=log,
                                on_run_start=_on_incremental_start,
                            )
                        if i_summary["pages_committed"] > 0 or i_summary["rows_written"] > 0:
                            committed_writes = True
                        if i_summary["status"] == "complete":
                            cpd_completed_info = (i_summary["run_id"], [])
                        cpd_result = {
                            "mode": "incremental",
                            "status": i_summary["status"],
                            "reason": i_summary["reason"],
                            "run_id": i_summary["run_id"],
                            "pages_committed": i_summary["pages_committed"],
                            "rows_seen": i_summary["rows_seen"],
                            "rows_written": i_summary["rows_written"],
                            "rows_in_baseline": i_summary["rows_in_baseline"],
                            "rows_beyond_baseline": i_summary["rows_beyond_baseline"],
                            "resumed": i_summary["resumed"],
                            "budget": i_budget.summary(),
                        }
                        i_done = True
                    except (
                        TransientSourceFault,
                        ParseError,
                        AccessDenied,
                        RequestFailed,
                        cpd_incremental.IncrementalStateError,
                    ) as exc:
                        fatal_error = exc
                        row_id = None
                        if i_started.get("id"):
                            try:
                                row = conn.execute(
                                    "SELECT id, pages_committed FROM import_runs WHERE id = ?",
                                    (i_started["id"],),
                                ).fetchone()
                                if row is not None:
                                    row_id = row["id"]
                                    # Pages committed before the fault are real rows: maintenance
                                    # must run. The run's cumulative count may include earlier
                                    # invocations, which only costs one redundant (idempotent)
                                    # maintenance pass. A count that cannot be read is no count.
                                    pages = _read_counter(row["pages_committed"])
                                    if pages is None:
                                        writes_unverified = True
                                    elif pages > 0:
                                        committed_writes = True
                            except Exception:
                                # The fault above is what this handler reports, and nothing here
                                # may replace it or skip the latch below; the finally reads the
                                # counters again and treats a failed readback as unverified.
                                writes_unverified = True
                        if isinstance(exc, AccessDenied):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "access_denied", "at": attempt_ts}
                        elif isinstance(exc, cpd_incremental.IncrementalStateError):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "baseline_invalid", "at": attempt_ts}
                        elif isinstance(exc, ParseError) and not isinstance(exc, TransientSourceFault):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "schema_changed", "at": attempt_ts}
                        # The latch is saved before anything else can go wrong, not only after.
                        _save_while_reporting(db_path, state, log)
                        cpd_result = {
                            "mode": "incremental",
                            "status": "unavailable" if isinstance(exc, AccessDenied) else "failed",
                            "reason": getattr(exc, "reason", "source_fault"),
                            "run_id": row_id,
                            "budget": i_budget.summary(),
                        }
                        i_done = True
                    finally:
                        # Every way out of the attempt lands here, including the ones nothing
                        # above catches: a second interrupt signal, or an unexpected database
                        # error after some pages were already committed. Those pages are real
                        # rows, so they must reach maintenance exactly as a caught fault's do;
                        # the outer finally would otherwise find committed_writes still False
                        # and clear maintenance_pending over them. Nothing is caught or
                        # swallowed here: the exception goes on propagating. Only the run's
                        # own counters decide, so an attempt that failed before its first
                        # commit claims no writes.
                        if i_started.get("id"):
                            i_in_flight = not i_done and sys.exc_info()[0] is not None  # i_done: see body_done
                            i_unread: List[str] = []
                            advanced = _counters_advanced(
                                conn, i_started["id"], i_started["pages"], i_started["written"], unread=i_unread
                            )
                            if advanced is None:
                                # Cannot tell whether pages landed, so maintenance_pending must
                                # not be cleared on a guess; the outer finally runs maintenance
                                # and leaves it pending if that cannot finish either.
                                writes_unverified = True
                            elif advanced:
                                committed_writes = True
                            # A readback that raised with nothing in flight (the success path) latches.
                            _readback_unread("cpd", i_unread, reporting=fatal_error is not None or i_in_flight)
                    save_state_atomic(db_path, state)
                guard.stage(None)

            # --- Source 2: cpd-find-my-car ---
            if (
                fatal_error is None
                and not ledger_failed
                and not stop_cb()
                and not shared_budget.is_exhausted
                and cpd_has_work
                and cpd_plan is not None
            ):
                guard.stage("cpd")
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
                    state["cpd"]["last_attempt_mode"] = "recheck"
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
                    p_done = False
                    try:
                        with guard.collector(state, "cpd"):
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
                        p_done = True
                    except (TransientSourceFault, ParseError, AccessDenied, RequestFailed) as exc:
                        fatal_error = exc
                        if isinstance(exc, AccessDenied):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "access_denied", "at": attempt_ts}
                        elif isinstance(exc, ParseError) and not isinstance(exc, TransientSourceFault):
                            state["cpd"]["operator_review_required"] = True
                            state["cpd"]["latched_fault"] = {"reason": "schema_changed", "at": attempt_ts}
                        # The latch is saved before the readback below, which reads the ledger the
                        # fault may have left damaged.
                        _save_while_reporting(db_path, state, log)
                        p_done = True
                    finally:
                        # An exception already on its way out (the recheck died on something
                        # nothing above catches) must be the one that surfaces.
                        in_flight = not p_done and sys.exc_info()[0] is not None  # p_done: see body_done
                        delta_p_pages = 0
                        delta_p_seen = 0
                        delta_p_written = 0
                        verified_in_run: List[str] = []
                        completed_in_run: Set[str] = set()
                        dates_in_cursor: Dict[str, Dict[str, Any]] = {}

                        if reg_p_id:
                            # Nothing here may raise over an exception already on its way out, and
                            # a run that started but cannot be read back, or whose counters are not
                            # counts, committed an unknown number of pages: maintenance is not
                            # skipped on that guess.
                            try:
                                r_row = conn.execute(
                                    "SELECT source_id, query_signature, cursor, pages_committed, rows_seen, rows_written "
                                    "FROM import_runs WHERE id = ?",
                                    (reg_p_id,),
                                ).fetchone()
                            except Exception:
                                # Fault-preserving: a fault on its way out stays the one reported, and the
                                # missing row leaves ``landed`` None (writes unverified). With nothing in
                                # flight the ledger cannot be read back: the source is latched and the run
                                # fails (``ledger_failed``), as when the planner below cannot read it.
                                r_row = None
                                if fatal_error is None and not in_flight:
                                    _latch_ledger_damage(state, ("cpd",))
                                    ledger_failed = True
                            rises: Tuple[Optional[int], Optional[int], Optional[int]] = (None, None, None)
                            if r_row is not None:
                                try:
                                    # ``_counter_rise`` reads any stored value as a count or None, so what it
                                    # raises is no property of the row: an internal failure.
                                    rises = (
                                        _counter_rise(r_row["pages_committed"], init_p_pages),
                                        _counter_rise(r_row["rows_seen"], init_p_seen),
                                        _counter_rise(r_row["rows_written"], init_p_written),
                                    )
                                except Exception:
                                    # Fault-preserving: beside a fault in flight that fault is reported, with the
                                    # writes unverified (maintenance runs). With nothing in flight the failure
                                    # propagates as itself, and the post-commit invariant (``_CommitGuard``) saves
                                    # the source latched with maintenance owed and no success.
                                    writes_unverified = True
                                    if fatal_error is None and not in_flight:
                                        raise
                            landed = _landed(rises[0], rises[2])
                            if landed:
                                committed_writes = True
                            elif landed is None:
                                writes_unverified = True
                            if r_row is None and fatal_error is None and not in_flight and not ledger_failed:
                                # The readback found no row: as for one that raised, the run cannot be read back.
                                _latch_ledger_damage(state, ("cpd",))
                                ledger_failed = True
                            try:
                                # The run's own row, a recheck's, with counters it can trust: anything less is no
                                # reading of what the run did. Beside a fault in flight that fault is reported with
                                # the writes unverified; with nothing in flight it is the ledger latch, never a
                                # success recorded over it.
                                # Decoded strictly (``cpd_recheck.is_recheck_run`` and ``_json_object``): only what
                                # the text makes the decoder reject reads as unreadable, so an internal failure while
                                # the run's own row is decoded is never a row without verdicts.
                                own_row = (
                                    r_row is not None
                                    and r_row["source_id"] == CPD_SOURCE_ID
                                    and cpd_recheck.is_recheck_run(r_row)
                                )
                                if r_row is not None and not (own_row and None not in rises):
                                    writes_unverified = True
                                    if fatal_error is None and not in_flight:
                                        _latch_ledger_damage(state, ("cpd",))
                                        ledger_failed = True
                                if own_row:
                                    delta_p_pages, delta_p_seen, delta_p_written = (rise or 0 for rise in rises)
                                    r_cur = cpd_recheck._json_object(r_row["cursor"])
                                    if r_cur is None and r_row["cursor"] is not None:
                                        # The run's own cursor, present but not a JSON object the decoder reads:
                                        # no reading of the verdicts it recorded, so never an empty set of them
                                        # under a success. Beside a fault in flight that fault is reported.
                                        writes_unverified = True
                                        if fatal_error is None and not in_flight:
                                            _latch_ledger_damage(state, ("cpd",))
                                            ledger_failed = True
                                    r_cur = r_cur or {}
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
                                                "attempts": (_read_counter(prev.get("attempts")) or 0) + 1,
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
                            except Exception:
                                # What could not be applied from the readback says nothing about what
                                # was committed, and must not replace the fault already on its way out.
                                writes_unverified = True
                                if fatal_error is None and not in_flight:
                                    raise

                        if p_summary is not None:
                            if p_summary.get("pages_committed", 0) > 0 or p_summary.get("rows_written", 0) > 0:
                                committed_writes = True
                        if delta_p_pages > 0 or delta_p_written > 0:
                            committed_writes = True

                        updated_cpd_plan: Optional[Dict[str, Any]]
                        try:
                            updated_cpd_plan = plan_cpd_queue(conn, state, max_dates=max_dates, today=today)
                        except Exception:
                            # Planning reads the ledger back, which a fault may have left damaged.
                            # A source fault, or any exception already on its way out, is the one
                            # to report, and replacing it would hide what happened; the queue is
                            # simply not trimmed. With nothing in flight the ledger can no longer be
                            # read: the source is latched ``ledger_damaged`` and the run is a failure,
                            # saved below and never recorded as a success.
                            if fatal_error is None and not in_flight:
                                _latch_ledger_damage(state, ("cpd",))
                                ledger_failed = True
                            updated_cpd_plan = None
                        if updated_cpd_plan is not None and not updated_cpd_plan.get("available"):
                            # The coverage run this run was planned from cannot leave the ledger while a recheck
                            # runs, so a re-plan that finds none is no reading of the ledger: the queue and its
                            # history are not emptied on it, and with nothing in flight the source is latched.
                            if fatal_error is None and not in_flight:
                                _latch_ledger_damage(state, ("cpd",))
                                ledger_failed = True
                            updated_cpd_plan = None
                        if updated_cpd_plan is not None:
                            eligible_after = set(updated_cpd_plan.get("eligible_dates") or [])
                            state["cpd"]["date_queue"] = [
                                d for d in (state["cpd"].get("date_queue") or []) if d in eligible_after
                            ]
                            history_ref = state["cpd"].get("date_queue_history") or {}
                            state["cpd"]["date_queue_history"] = {
                                k: v for k, v in history_ref.items() if k in eligible_after
                            }
                        _save_while_reporting(db_path, state, log, reporting=fatal_error is not None or in_flight)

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
                                "backlog": updated_cpd_plan["backlog"] if updated_cpd_plan else {},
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
                                "backlog": updated_cpd_plan["backlog"] if updated_cpd_plan else {},
                                "budget": p_budget.summary(),
                            }
                guard.stage(None)
            body_done = True
        finally:
            # The maintenance and the final save must neither replace an exception already on its way
            # out (a source fault is reported once, by the code that caught it, or it propagates as
            # it is) nor keep the state, with its latch and the maintenance it still owes, from being
            # saved first.
            # ``body_done`` (and each stage's ``*_done``) is set where its block or handler ends, so a caller that
            # is itself handling an exception (``sys.exc_info()`` then names that one) is no fault in flight here.
            reporting = fatal_error is not None or (not body_done and sys.exc_info()[0] is not None)
            # The post-commit invariant (``_CommitGuard``): an exception leaving the run after a collector was
            # entered, other than the collector's own exit, runs the maintenance and leaves it owed.
            held = guard.escaping(None if body_done else sys.exc_info()[1])
            try:
                needs_maintenance = committed_writes or had_prior_maintenance_pending or writes_unverified or held
                maintenance_passed = True
                # What the ledger gate latched (a source this run did not request, or the ledger that
                # could not be read back during this run) stays owed whatever this run's maintenance does.
                gate_owes = bool(ledger_blocked) or ledger_failed
                if needs_maintenance:
                    geocode_err = None
                    try:
                        with source_lock(db_path, "geocode"):
                            geocode_result = geocode(conn)
                    except Exception as exc:
                        # Fault-preserving: a geocode that raises is maintenance that did not pass; it stays
                        # owed and the run is not a success.
                        geocode_err = exc
                        geocode_result = {"status": "failed", "error": "geocode_failed"}

                    try:
                        q_rep = local_quality.run_quality(db_path=db_path)
                    except Exception:
                        # A quality pass that raises (a ledger value it cannot read, a database
                        # error) is a quality pass that did not pass, not a crash.
                        q_rep = {"status": local_quality.STATUS_INCOMPLETE, "reason": "quality_error"}
                    q_status = q_rep.get("status")
                    q_passed = (q_status == local_quality.STATUS_PASS)
                    quality_result = {
                        "status": q_status,
                        "reason": q_rep.get("reason"),
                        "passed": q_passed,
                    }
                    if geocode_err is None and q_passed:
                        state["maintenance_pending"] = gate_owes
                        maintenance_passed = True
                    else:
                        state["maintenance_pending"] = True
                        maintenance_passed = False
                else:
                    state["maintenance_pending"] = gate_owes
                    maintenance_passed = True
                if held:
                    guard.hold()  # owes the maintenance whatever it did, latches the source, drops any success
            finally:
                try:
                    _save_while_reporting(db_path, state, log, reporting=reporting)
                finally:
                    conn.close()

        # A source fault is the failed outcome: it surfaces now, after maintenance and the state
        # saves above, and no success marker advances for it.
        if fatal_error is not None:
            raise fatal_error

        # Evaluate overall refresh completion. The effective outcome is decided BEFORE any success
        # marker is saved, so a marker can never claim a refresh the report then calls something
        # else. Only a refresh that is reported complete advances one, at either level: a partial,
        # interrupted or failed one is never a completed refresh, and its attempt anchor alone
        # keeps the cooldown.
        all_requested_complete = True
        if crimes_due:
            if not crimes_result or crimes_result.get("status") != "complete":
                all_requested_complete = False
        if cpd_due:
            if not cpd_result or cpd_result.get("status") != "complete":
                all_requested_complete = False

        # Priority, highest first: a ledger that could not be read back, failed maintenance, an
        # operator stop, completed scopes, an exhausted budget. A stop outranks everything but a
        # failure and is deliberately not
        # reinterpreted as completion. Completion outranks an exhausted budget: the budget is a
        # ceiling on requests and time, not a verdict, so a refresh whose requested scopes all
        # finished (the last allowed request may be the one that reached the overlap, or the
        # clock may run out only during maintenance) and whose maintenance passed is complete.
        # Only a scope that did not finish is partial because the budget ran out.
        if ledger_failed:
            overall_status = "failed"
            overall_reason = _LEDGER_DAMAGED
        elif not maintenance_passed:
            overall_status = "failed"
            overall_reason = (quality_result.get("reason") if quality_result else None) or "maintenance_failed"
        elif stop_cb():
            overall_status = "partial"
            overall_reason = "interrupted"
        elif maintenance_only:
            # Only owed maintenance ran and passed. No scope was attempted, so nothing is complete
            # and no success marker may advance; the scheduler reads exit 0 + skipped as a tick
            # that refreshed nothing.
            overall_status = "skipped"
            overall_reason = "not_due"
        elif all_requested_complete:
            overall_status = "complete"
            overall_reason = "refresh_complete"
        elif (crimes_result and crimes_result.get("status") == "complete") and (cpd_result and cpd_result.get("status") == "skipped"):
            overall_status = "complete"
            overall_reason = "refresh_complete"
        elif shared_budget.is_exhausted:
            overall_status = "partial"
            overall_reason = "budget_reached"
        else:
            overall_status = "partial"
            if crimes_result and crimes_result.get("status") != "complete":
                overall_reason = crimes_result.get("reason") or "partial"
            elif cpd_result and cpd_result.get("status") != "complete":
                overall_reason = cpd_result.get("reason") or "partial"
            else:
                overall_reason = "partial"

        if overall_status == "complete":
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
                state["cpd"]["last_success_mode"] = cpd_mode
                state["cpd"]["last_check_at"] = None
                state["cpd"]["last_check_scope"] = None

            if all_requested_complete:
                state["last_success_at"] = now_success_iso
                state["last_success_scope"] = {"sources": sources, "interval_days": interval_days}
                state["last_check_at"] = None
                state["last_check_scope"] = None
            save_state_atomic(db_path, state)

        return {
            "mode": "live",
            "status": overall_status,
            "reason": overall_reason,
            "sources_requested": sources,
            "cpd_mode": cpd_mode,
            "cadence": cadence,
            "backup": backup_info,
            "crimes": crimes_result,
            "cpd": cpd_result,
            "geocode": geocode_result,
            "quality": quality_result,
            "writes_performed": committed_writes,
            "maintenance_only": maintenance_only,
            "budget": shared_budget.summary(),
        }
