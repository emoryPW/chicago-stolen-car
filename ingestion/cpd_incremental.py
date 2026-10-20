"""Incremental head refresh of the Find My Car listing.

The blank traversal and the whole-date recheck read history. This module instead reads the
*head* of the source's own default-ordered listing and stops once it reaches rows the database
already held before the run began. It exists so a daily job can pick up newly listed records
without reading history again.

What is and is not claimed:

* The default listing is, empirically (2026-10-15), recent-first. That is an observation, not a
  guarantee, so nothing here treats it as a stable chronological insertion order and
  ``cpd.advance_frontier`` is never applied to it. Every request restates the complete blank
  filter set with ``sort``/``sortdir`` omitted (``cpd.build_default_order_url``).
* Pages are read in logical batches: the first eleven pages, then five at a time. A batch is
  decided only when it is complete, and ANY row in it whose identity the database held before
  this run began (``events.id`` at or below a baseline persisted before the first request) ends
  the run as an overlap, however many of its other rows are new. Mixed and stray old rows count.
  Rows this run wrote itself, repeated pages and the advertised total never stop it. This is a
  heuristic overlap with what the database already held, not a claim about dates or about the
  archive.
* Reaching an overlap, or the true end of the listing, completes a PRIVATE incremental run. It is
  never an archive-complete claim and the historical coverage ledger ignores it.
* The baseline is immutable. An interrupted run keeps it, and rows the incomplete run wrote are
  never promoted into it. A run whose saved baseline or walk state is missing, corrupt or from
  another algorithm or schema version is refused before any request and before any successor run
  exists; nothing here guesses a replacement from timestamps and neither the operator latch nor
  ``--force`` can substitute one.

Progress across invocations. A budget can end an invocation long before the overlap is reached,
and the listing keeps growing at its head, so each invocation (a) re-reads the head until it
connects to where the previous invocation's head was, (b) re-reads a bounded stretch just before
the saved deep position to prove it is still the same place, then (c) continues the saved logical
batch from there. The private cursor holds only two bounded anchors (a digest of the opaque
public ids of ``PAGE_SIZE`` consecutive rows, the window length and the source-row ordinal it
started at), the next deep page and the current batch's bookkeeping. If the saved deep anchor
cannot be found exactly once inside the fixed verification window, the invocation stops
``partial/resume_unverified`` without walking further and without touching the saved state. The
whole window is read before the anchor is trusted: a repeat of it on a later window page makes
it ambiguous. Replay pages cost requests and time and are not forward progress, except the
window pages past the verified anchor, which were fetched anyway and are then processed (not
requested again) as the first forward pages. A listing that ends inside the window, on a page
after the anchor or on the anchor's own page, ends the run from that validated position without
a request beyond it; a cancellation requested by then still wins. The run that resumes is the
unretired one the predecessor inspection validated, never a different one picked by start time.
Source row positions are a heuristic, not a stable snapshot of a live table.

Only counts are logged or stored for the operator: never an identifier, row key, anchor digest or
source HTML.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import CPD_SOURCE_ID, SCHEMA_VERSION
from . import cpd
from .budget import BudgetExceeded
from .crimes import chicago_today
from .db import (
    INCREMENTAL_MODE,
    RESUMABLE_STATUSES,
    ResumeMismatch,
    Run,
    ensure_salt,
    finish_run,
    resume_or_start_run,
    retired_through,
    stored_signature,
)
from .http_client import AccessDenied, HttpClient, RequestFailed
from .normalize import ParseError, public_id

ALGORITHM = "batch_any_baseline_v2"
ORDERING = "source_default"
# Neither ASC nor DESC: the sort parameters are not sent at all.
SOURCE_DEFAULT = "SOURCE_DEFAULT"
FIRST_PAGES = 11
EXTEND_PAGES = 5
# The replay starts this many pages before the rebased saved position and reads at most
# VERIFY_PAGES pages looking for the saved deep anchor.
REPLAY_BEFORE_PAGES = 2
VERIFY_PAGES = 5

REASON_OVERLAP = "overlap_reached"
REASON_SOURCE_END = "traversal_complete"
REASON_ORDERING = "ordering_unverified"
REASON_BASELINE = "baseline_invalid"
REASON_RESUME = "resume_unverified"
COMPLETE_REASONS = (REASON_OVERLAP, REASON_SOURCE_END)

VERDICT_FRESH = "fresh"
VERDICT_RESUME = "resume"
VERDICT_BLOCKED = "blocked"

# The saved walk state: all present and well formed, or all absent.
_STATE_KEYS = (
    "head_anchor",
    "deep_anchor",
    "deep_next_page",
    "deep_batch_size",
    "deep_batch_done",
    "deep_batch_has_old",
    "deep_dated",
)
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
# Cursor keys only an incremental run writes. They identify an unfinished incremental run even
# when its query signature has lost or changed its mode marker.
_CURSOR_KEYS = ("baseline_max_id", "algorithm") + _STATE_KEYS + ("walk_reset",)


class IncrementalStateError(RuntimeError):
    """The persisted baseline or walk state cannot be trusted; the run fails closed."""

    reason = REASON_BASELINE


def incremental_signature() -> Dict[str, Any]:
    """Private run signature. ``mode`` is what ``db.signature_scope`` isolates."""
    return {
        "source": CPD_SOURCE_ID,
        "endpoint": cpd.RESULTS_URL,
        "record_type": "",
        "sort": SOURCE_DEFAULT,
        "sortdir": SOURCE_DEFAULT,
        "page_size": cpd.PAGE_SIZE,
        "mode": INCREMENTAL_MODE,
        "algorithm": ALGORITHM,
        "ordering": ORDERING,
        "first_pages": FIRST_PAGES,
        "extend_pages": EXTEND_PAGES,
        "replay_before_pages": REPLAY_BEFORE_PAGES,
        "verify_pages": VERIFY_PAGES,
    }


def is_incremental_signature(signature: Any) -> bool:
    return isinstance(signature, dict) and signature.get("mode") == INCREMENTAL_MODE


def max_event_id(conn) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) AS top FROM events WHERE source_id = ?", (CPD_SOURCE_ID,)
    ).fetchone()
    return int(row["top"])


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_baseline(value: Any, top: int) -> bool:
    return _is_int(value) and 0 <= value <= top


def _int_or_zero(value: Any) -> int:
    return int(value) if _is_int(value) and value > 0 else 0


# --- anchors and saved state ----------------------------------------------------------------


def _digest(ids: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def make_anchor(ids: Sequence[str], ordinal: int) -> Dict[str, Any]:
    """Digest of consecutive rows' opaque public ids, how many, and the ordinal of the first."""
    return {"d": _digest(ids), "n": len(ids), "o": int(ordinal)}


def _parse_anchor(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"d", "n", "o"}:
        raise IncrementalStateError("incremental walk anchor is not well formed")
    digest, length, ordinal = value["d"], value["n"], value["o"]
    if not (isinstance(digest, str) and _DIGEST.match(digest)):
        raise IncrementalStateError("incremental walk anchor digest is not well formed")
    if not (_is_int(length) and 1 <= length <= cpd.PAGE_SIZE):
        raise IncrementalStateError("incremental walk anchor length is not well formed")
    if not (_is_int(ordinal) and ordinal >= 0):
        raise IncrementalStateError("incremental walk anchor position is not well formed")
    return {"d": digest, "n": length, "o": ordinal}


@dataclass
class _Batch:
    """One logical forward batch: the first eleven pages, then five at a time."""

    size: int = FIRST_PAGES
    done: int = 0
    old: bool = False
    dated: int = 0

    def copy(self) -> "_Batch":
        return _Batch(self.size, self.done, self.old, self.dated)

    def add(self, page: "_Page") -> None:
        self.done += 1
        self.old = self.old or any(page.known)
        self.dated += page.dated

    def guard(self) -> Optional[Tuple[str, str]]:
        """The head guard: a first batch holding no accepted date means the listing's order is
        not what this refresh assumes, whatever it overlaps or wherever the listing ends."""
        if self.size == FIRST_PAGES and self.dated == 0:
            return "partial", REASON_ORDERING
        return None

    def roll(self) -> None:
        """Starts the next five-page batch. Evidence of an overlap is carried into it."""
        self.size, self.done, self.dated = EXTEND_PAGES, 0, 0

    def close(self) -> Optional[Tuple[str, str]]:
        """Decides a complete batch and rolls over to the next one.

        The head guard comes first. Otherwise ANY row the database held before the run began
        ends the run. A decided overlap keeps its evidence in the rolled-over batch, so a crash
        between this page's commit and the run's final status resumes into an overlap rather
        than forgetting one.
        """
        guard = self.guard()
        if guard is not None:
            return guard
        overlap = self.old
        self.roll()
        return ("complete", REASON_OVERLAP) if overlap else None

    def end(self) -> Tuple[str, str]:
        """Decides a listing that ends here: on the page just added, or just past the position a
        replay validated.

        The head guard still comes first: a source that ends inside the first eleven pages with
        no accepted date is no more trustworthy than one that continues. A source end outranks
        an overlap. A terminal page that completes the batch rolls it over without deciding it,
        so the checkpoint stored with that page is one ``load_state`` accepts and the next
        invocation re-validates the end through its replay instead of requesting past it.
        """
        guard = self.guard()
        if guard is not None:
            return guard
        if self.done >= self.size:
            self.roll()
        return "complete", REASON_SOURCE_END


@dataclass
class _Saved:
    head: Dict[str, Any]
    deep: Dict[str, Any]
    next_page: int
    batch: _Batch


def _next_page_after(deep: Dict[str, Any]) -> int:
    return (deep["o"] + deep["n"]) // cpd.PAGE_SIZE + 1


def load_state(cursor: Dict[str, Any], wrote: bool) -> Optional[_Saved]:
    """The saved walk state, None when there is legitimately none, or IncrementalStateError.

    Absent state is legitimate for a run that has written nothing and for a run whose head guard
    deliberately reset it (``walk_reset``). A run that wrote pages and holds neither a state nor
    that marker has lost its place and cannot say which pages it read. Both are stored only by a
    page commit, so either one on a run that wrote nothing is corrupt, and the marker is valid
    only as the exact sentinel ``cleared`` stores, never beside a live state (rotation removes it).
    """
    present = [key for key in _STATE_KEYS if key in cursor]
    reset = "walk_reset" in cursor
    if reset and (cursor["walk_reset"] != REASON_ORDERING or present or not wrote):
        raise IncrementalStateError("incremental walk reset marker is not well formed")
    if not present:
        if wrote and not reset:
            raise IncrementalStateError("incremental walk state is missing after writes")
        return None
    if len(present) != len(_STATE_KEYS):
        raise IncrementalStateError("incremental walk state is incomplete")
    if not wrote:
        raise IncrementalStateError("incremental walk state exists although nothing was written")
    head = _parse_anchor(cursor["head_anchor"])
    deep = _parse_anchor(cursor["deep_anchor"])
    if head["o"] != 0:
        raise IncrementalStateError("incremental walk head anchor is not the top of the listing")
    next_page = cursor["deep_next_page"]
    size, done = cursor["deep_batch_size"], cursor["deep_batch_done"]
    old, dated = cursor["deep_batch_has_old"], cursor["deep_dated"]
    if not (_is_int(next_page) and next_page == _next_page_after(deep)):
        raise IncrementalStateError("incremental walk position is inconsistent")
    if size not in (FIRST_PAGES, EXTEND_PAGES) or not _is_int(size):
        raise IncrementalStateError("incremental walk batch size is not well formed")
    # Saved after a page was added, so the first batch has read at least one; a decided or
    # terminal batch is rolled over rather than stored complete.
    if not (_is_int(done) and (1 if size == FIRST_PAGES else 0) <= done < size):
        raise IncrementalStateError("incremental walk batch progress is not well formed")
    if not isinstance(old, bool) or not (_is_int(dated) and dated >= 0):
        raise IncrementalStateError("incremental walk batch evidence is not well formed")
    if dated > done * cpd.PAGE_SIZE:
        raise IncrementalStateError("incremental walk dated evidence exceeds the saved batch")
    return _Saved(head, deep, next_page, _Batch(size, done, old, dated))


# --- predecessor inspection -----------------------------------------------------------------


def _has_incremental_evidence(row, signature: Dict[str, Any]) -> bool:
    """Whether a run is, or was meant to be, an incremental one, judged without trusting its mode.

    The signature's mode marker is what scopes a run, and it is exactly what a corrupted record
    loses first. Any one of the incremental fingerprints is enough: the marker itself, the
    source-default sort sentinels or the algorithm in the signature, or a cursor key only this
    module writes. A historical or recheck run carries none of them.
    """
    if signature.get("mode") == INCREMENTAL_MODE:
        return True
    if SOURCE_DEFAULT in (signature.get("sort"), signature.get("sortdir")) or "algorithm" in signature:
        return True
    # Only the keys are read, so no number or constant is converted (a conversion is all that could raise
    # for text that is valid JSON): a cursor that is not a JSON text is decided by the text (``_decoded``).
    cursor = _decoded(row["cursor"], parse_int=_no_value, parse_float=_no_value, parse_constant=_no_value)
    return isinstance(cursor, dict) and any(key in cursor for key in _CURSOR_KEYS)


def _no_value(text: str) -> None:
    return None


# What ``_whole_number`` gives for an integer longer than the interpreter converts: no integer, so every
# check of a walk field refuses it, as it refuses any other value that is not one.
_TOO_LONG = object()


def _whole_number(text: str) -> Any:
    """A cursor integer, or ``_TOO_LONG`` when its digits exceed what ``int`` converts (decided by the text)."""
    limit = sys.get_int_max_str_digits() if hasattr(sys, "get_int_max_str_digits") else 0
    if limit and len(text) - text.startswith("-") > limit:
        return _TOO_LONG
    return int(text)


_NOT_JSON = object()


def _decoded(text: Any, **hooks: Any) -> Any:
    """A stored cursor's JSON value; None for no cursor, ``_NOT_JSON`` for one that is not a JSON text.

    Decided by the text, so that an internal failure while a valid cursor is decoded is never taken
    for the cursor's own verdict (which would let a run with walk evidence pass for a traversal, or
    resume past one): a value that is not text (a cell that could not be read) is decided before
    anything is decoded, and the decoder's own verdict on invalid text is the one exception read as
    a cursor that is not JSON. The hooks are chosen so that nothing else in valid text can raise.
    Anything else propagates, RecursionError for a cursor nested too deep included (the refresh
    reads that one).
    """
    if not text:
        return None
    if not isinstance(text, (str, bytes, bytearray)):
        return _NOT_JSON
    try:
        return json.loads(text, **hooks)
    except json.JSONDecodeError:
        # Narrowed: what text that is not JSON raises.
        return _NOT_JSON
    except UnicodeDecodeError:
        if isinstance(text, str):
            raise  # nothing decodes a ``str``: no property of its text
        # Narrowed: stored bytes that are no text in any encoding JSON allows.
        return _NOT_JSON


def _incompatibility(conn, row) -> Optional[str]:
    """Why an incomplete incremental run cannot be resumed, or None. Makes no write."""
    if (row["schema_version"] or "") != SCHEMA_VERSION:
        return "schema_version_mismatch"
    signature = stored_signature(row)
    if not is_incremental_signature(signature):
        # Incremental evidence under a missing or foreign mode: the signature does not identify
        # an intact incremental run, so nothing here can say what the run covered.
        return "signature_mode_invalid"
    if signature != incremental_signature():
        return "algorithm_mismatch"
    cursor = _decoded(row["cursor"], parse_int=_whole_number)
    if cursor is None:
        cursor = {}
    if not isinstance(cursor, dict):
        return "cursor_unreadable"  # not a JSON text (``_decoded``), or not an object
    wrote = any(int(row[name] or 0) > 0 for name in ("pages_committed", "rows_seen", "rows_written"))
    # Walk fields are checked wherever they are, a run that wrote nothing included.
    if wrote or any(key in cursor for key in _CURSOR_KEYS):
        if cursor.get("algorithm") != ALGORITHM:
            return "algorithm_mismatch"
        if not _valid_baseline(cursor.get("baseline_max_id"), max_event_id(conn)):
            return "baseline_invalid"
        try:
            load_state(cursor, wrote)
        except IncrementalStateError:
            return "walk_state_invalid"
    return None


def inspect_predecessor(conn) -> Tuple[str, Optional[Any], Optional[str]]:
    """What the next invocation would build on, read directly from the run ledger.

    ``find_resumable_run`` alone is not enough: it hides a run recorded under another schema
    version, and ``latest_run`` finds incremental runs only by the mode marker in their
    signature. Either would let a successor start over the rows an unfinished run had already
    written and promote them into its own baseline. So the retirement boundary is applied
    first (an explicit reset retires runs without their signatures ever being read), then the
    UNRETIRED runs of this source are walked newest first for the latest one with any
    incremental evidence. A finished one is simply history; an unfinished one must be fully
    compatible or the invocation is blocked, with no automatic recovery. A run without such
    evidence (a historical traversal, a recheck) is neither blocked on nor resumed here, but an
    unretired signature that cannot be read at all is still fatal (``ResumeMismatch``) since
    nothing can then be said about it. Read-only.
    """
    retired = retired_through(conn, CPD_SOURCE_ID)
    rows = conn.execute(
        "SELECT rowid AS run_rowid, * FROM import_runs WHERE source_id = ? AND rowid > ? "
        "ORDER BY started_at DESC, rowid DESC",
        (CPD_SOURCE_ID, -1 if retired is None else retired),
    ).fetchall()
    for row in rows:
        if not _has_incremental_evidence(row, stored_signature(row)):
            continue
        if row["status"] not in RESUMABLE_STATUSES:
            return VERDICT_FRESH, row, None
        why = _incompatibility(conn, row)
        if why is not None:
            return VERDICT_BLOCKED, row, why
        return VERDICT_RESUME, row, None
    return VERDICT_FRESH, None, None


def plan_incremental(conn) -> Dict[str, Any]:
    """Read-only description of what the next invocation would do. Makes no request, no write.

    A blocked ledger is reported explicitly (``blocked`` and ``blocked_reason``) while the plan
    stays available, so a live invocation, forced or not, fails visibly with an
    ``IncrementalStateError`` before any request instead of being skipped quietly.
    """
    try:
        verdict, _row, why = inspect_predecessor(conn)
    except ResumeMismatch:
        verdict, why = VERDICT_BLOCKED, "run_ledger_unreadable"
    blocked = verdict == VERDICT_BLOCKED
    return {
        "available": True,
        "mode": INCREMENTAL_MODE,
        "algorithm": ALGORITHM,
        "ordering": ORDERING,
        "first_pages": FIRST_PAGES,
        "extend_pages": EXTEND_PAGES,
        "replay_before_pages": REPLAY_BEFORE_PAGES,
        "verify_pages": VERIFY_PAGES,
        "resumes_incomplete_run": verdict == VERDICT_RESUME,
        "blocked": blocked,
        "blocked_reason": why if blocked else None,
        "automatic_recovery": False,
        "would_request": not blocked,
        "selected_dates": [],
        "selected_recent_dates": [],
        "eligible_dates": [],
        "backlog": {},
        "max_dates_applies": False,
    }


def _open_run(conn, max_pages: Optional[int]) -> Run:
    verdict, row, why = inspect_predecessor(conn)
    if verdict == VERDICT_BLOCKED:
        # Said in the ledger once; never a request, never a successor run, never a new baseline.
        if (row["status"], row["reason"]) != ("failed", REASON_BASELINE):
            predecessor = Run(id=row["id"], source_id=CPD_SOURCE_ID, query_signature={})
            finish_run(conn, predecessor, "failed", REASON_BASELINE)
        raise IncrementalStateError(
            "the unfinished incremental run cannot be resumed ({}); no automatic recovery".format(why)
        )
    # The run is the one just inspected, never the generic scope search's choice: that search
    # walks every stored signature again (a retired unreadable one included) and orders by
    # start time, so a retired run, or a finished one, with a later clock could replace the
    # validated run and its immutable baseline. A fresh verdict starts a run outright.
    return resume_or_start_run(
        conn,
        CPD_SOURCE_ID,
        incremental_signature(),
        page_budget=max_pages,
        refresh=verdict == VERDICT_FRESH,
        resume_row=row if verdict == VERDICT_RESUME else None,
    )


def _ensure_baseline(conn, run: Run) -> int:
    """The run's baseline, established and persisted before any request, or fail closed.

    Only a compatible run that has written nothing and has no baseline yet may establish one. A
    saved baseline is never replaced, whether it is valid or not.
    """
    top = max_event_id(conn)
    stored = run.cursor.get("baseline_max_id")
    if _valid_baseline(stored, top):
        if run.cursor.get("algorithm") != ALGORITHM:
            raise IncrementalStateError("incremental run was recorded by another algorithm")
        return int(stored)
    if (
        "baseline_max_id" in run.cursor
        or run.pages_committed > 0
        or run.rows_seen > 0
        or run.rows_written > 0
    ):
        raise IncrementalStateError("incremental baseline is missing or invalid after writes")
    run.cursor = dict(run.cursor, baseline_max_id=top, algorithm=ALGORITHM)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE import_runs SET cursor = ? WHERE id = ?",
            (json.dumps(run.cursor, sort_keys=True), run.id),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return top


# --- one invocation -------------------------------------------------------------------------


class _End(Exception):
    """Unwinds the walk with its outcome."""

    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


class _Page:
    __slots__ = ("number", "parsed", "records", "ids", "known", "dated", "phase")

    def __init__(self, number, parsed, records, ids, known):
        self.number = number
        self.parsed = parsed
        self.records = records
        self.ids = ids
        self.known = known
        self.dated = sum(1 for record in records if record.occurred_date)
        self.phase: Optional[str] = None  # the phase whose commit last wrote it


class _Seen:
    """Opaque row ids of the pages this invocation has read, by page number. Memory only."""

    def __init__(self) -> None:
        self.rows: Dict[int, List[str]] = {}

    def add(self, page: int, ids: List[str]) -> None:
        self.rows[page] = list(ids)

    def matches(self, digest: str, length: int, low: int, high: int) -> List[int]:
        """Ordinals of every ``length``-row window equal to ``digest`` inside pages low..high.

        A window must lie wholly inside a run of consecutive observed pages, so one that spans a
        page boundary is found, and one that would need an unread page is not.
        """
        found: List[int] = []
        page = low
        while page <= high:
            if page not in self.rows:
                page += 1
                continue
            first = page
            flat: List[str] = []
            while page <= high and page in self.rows:
                flat.extend(self.rows[page])
                page += 1
            base = (first - 1) * cpd.PAGE_SIZE
            for start in range(0, len(flat) - length + 1):
                if _digest(flat[start : start + length]) == digest:
                    found.append(base + start)
        return found


class _Invocation:
    def __init__(
        self,
        conn,
        client: HttpClient,
        run: Run,
        saved: Optional[_Saved],
        baseline: int,
        salt: str,
        as_of,
        max_pages: Optional[int],
        should_stop: Optional[Callable[[], bool]],
        log: Callable[[str], None],
    ):
        self.conn = conn
        self.client = client
        self.run = run
        self.saved = saved
        self.baseline = baseline
        self.salt = salt
        self.as_of = as_of
        self.max_pages = max_pages
        self.should_stop = should_stop
        self.log = log
        self.invocation = _int_or_zero(run.cursor.get("invocations")) + 1
        self.seen = _Seen()
        # The most recent pages read, so a window page past the verified anchor is processed as
        # forward progress instead of being requested again. Bounded by the window length.
        self.pages: Dict[int, _Page] = {}
        self.requests = 0
        self.old_rows = 0
        self.new_rows = 0
        self.total_count: Optional[int] = None
        self.phase_pages = {"head": 0, "replay": 0, "forward": 0}

    # -- plumbing

    def run_walk(self) -> Tuple[str, str]:
        try:
            if self.saved is None:
                return self._forward(1, _Batch(), None, None)
            displacement, fresh_head = self._head()
            found, end = self._replay(displacement)
            frontier = found + self.saved.deep["n"]
            return self._forward(
                frontier // cpd.PAGE_SIZE + 1, self.saved.batch.copy(), fresh_head, end
            )
        except _End as end:
            return end.status, end.reason

    def _is_old(self, row_key: str) -> bool:
        row = self.conn.execute(
            "SELECT id FROM events WHERE source_id = ? AND source_row_key = ?",
            (CPD_SOURCE_ID, row_key),
        ).fetchone()
        return row is not None and int(row["id"]) <= self.baseline

    def stopped(self) -> None:
        """Cancellation always wins, before any request and before any page is processed."""
        if self.should_stop is not None and self.should_stop():
            raise _End("partial", "interrupted")

    def read(self, page: int) -> _Page:
        """One request. The request/time budget and cancellation always win."""
        self.stopped()
        if self.max_pages is not None and self.requests >= self.max_pages:
            raise _End("partial", "budget_reached")
        response = self.client.get(cpd.build_default_order_url(page))
        self.requests += 1
        parsed = cpd.parse_results(response.body)  # a "No Results Found" page raises
        cpd.validate_page(parsed, page, None)
        if self.total_count is None:
            self.total_count = parsed.total_count
        records = [cpd.to_record(row, self.as_of) for row in parsed.rows]
        ids = [public_id(self.salt, CPD_SOURCE_ID, record.source_row_key) for record in records]
        known = [self._is_old(record.source_row_key) for record in records]
        self.old_rows += sum(known)
        self.new_rows += len(known) - sum(known)
        fetched = _Page(page, parsed, records, ids, known)
        self.pages.pop(page, None)
        self.pages[page] = fetched
        while len(self.pages) > VERIFY_PAGES:
            del self.pages[next(iter(self.pages))]
        return fetched

    def keep(self) -> Dict[str, Any]:
        """The checkpoint that leaves the saved walk state exactly as it is."""
        return dict(
            self.run.cursor,
            invocations=self.invocation,
            algorithm=ALGORITHM,
            baseline_max_id=self.baseline,
        )

    def rotated(self, page: _Page, head: Dict[str, Any], batch: _Batch) -> Dict[str, Any]:
        """Both anchors and their shared frame, replaced together by forward progress."""
        deep = make_anchor(page.ids, (page.number - 1) * cpd.PAGE_SIZE)
        checkpoint = self.keep()
        checkpoint.pop("walk_reset", None)
        checkpoint.update(
            head_anchor=head,
            deep_anchor=deep,
            deep_next_page=_next_page_after(deep),
            deep_batch_size=batch.size,
            deep_batch_done=batch.done,
            deep_batch_has_old=batch.old,
            deep_dated=batch.dated,
        )
        return checkpoint

    def cleared(self) -> Dict[str, Any]:
        """The head guard fired: nothing past the first eleven pages was ever walked."""
        checkpoint = self.keep()
        for key in _STATE_KEYS:
            checkpoint.pop(key, None)
        checkpoint["walk_reset"] = REASON_ORDERING
        return checkpoint

    def commit(self, page: _Page, checkpoint: Dict[str, Any], phase: str) -> None:
        # Rows, counters and this checkpoint reach the database in one transaction, so a crash
        # leaves the previous checkpoint intact. In-memory state moves only after it returns.
        cpd.commit_records(self.conn, self.run, page.records, self.salt, checkpoint)
        if page.phase is not None:
            # Fetched while proving a position and then committed again as progress: counted
            # once, in the phase it ended up in.
            self.phase_pages[page.phase] -= 1
        page.phase = phase
        self.phase_pages[phase] += 1
        self.log("[cpd-incremental] committed page {} ({} rows)".format(page.number, len(page.records)))

    # -- phases

    def _head(self) -> Tuple[int, Dict[str, Any]]:
        """Re-reads the head until it connects to where the saved head was.

        Reads from page 1, completing batches of eleven then five. A completed batch holding any
        pre-baseline row ends the run; otherwise reading goes on until the saved head anchor is
        found. Own pending rows never complete anything. State is not touched here. A listing
        that ends on the way is a contiguous source end, but it meets the same first-batch head
        guard as a fresh walk.
        """
        saved = self.saved
        assert saved is not None
        batch = _Batch()
        flat: List[str] = []
        matches: List[int] = []
        fresh: Optional[Dict[str, Any]] = None
        ambiguous = False
        page = 1
        while True:
            pg = self.read(page)
            if not pg.records:
                raise _End(*batch.end())  # contiguous from the top
            self.seen.add(page, pg.ids)
            before = len(flat)
            flat.extend(pg.ids)
            if page == 1:
                fresh = make_anchor(pg.ids[: cpd.PAGE_SIZE], 0)
            self.commit(pg, self.keep(), "head")
            batch.add(pg)
            if not pg.parsed.has_next:
                raise _End(*batch.end())
            if batch.done >= batch.size:
                outcome = batch.close()
                if outcome is not None:
                    raise _End(*outcome)
            if not ambiguous:
                length = saved.head["n"]
                for end in range(before, len(flat)):
                    start = end - length + 1
                    if start >= 0 and _digest(flat[start : end + 1]) == saved.head["d"]:
                        matches.append(start)
                if len(matches) > 1 or (matches and matches[0] < saved.head["o"]):
                    # A repeated or backwards match proves nothing: keep walking from the top.
                    ambiguous = True
                elif matches:
                    assert fresh is not None
                    return matches[0] - saved.head["o"], fresh
            page += 1

    def _replay(self, displacement: int) -> Tuple[int, Optional[int]]:
        """Proves the rebased saved deep position: where its anchor really is, and where the
        listing ended inside the window (its last page) or None.

        The saved deep position is moved down by the head's displacement, and the invocation
        starts two pages before it. The saved deep anchor must then be found exactly once inside
        a fixed five-page window, so the whole window is read (or the listing ends inside it)
        before any match is trusted; a second occurrence on any window page, however late, ends
        the invocation, as does any bound reached first. Replay pages are committed with the
        saved state untouched, so a budget stop, a fault or a crash here can never replace a
        valid saved position. The pages are kept for ``_forward``: those past the anchor are
        its first pages and are not requested a second time.
        """
        saved = self.saved
        assert saved is not None
        deep = saved.deep
        size = cpd.PAGE_SIZE
        frontier = deep["o"] + displacement + deep["n"]
        low = max(1, frontier // size + 1 - REPLAY_BEFORE_PAGES)
        high = low + VERIFY_PAGES - 1
        end: Optional[int] = None
        for page in range(low, high + 1):
            pg = self.pages.get(page)
            if page not in self.seen.rows:
                pg = self.read(page)
                if not pg.records:
                    raise _End("partial", REASON_RESUME)  # not accepted as a source end
                self.seen.add(page, pg.ids)
                self.commit(pg, self.keep(), "replay")
            if len(self.seen.matches(deep["d"], deep["n"], low, page)) > 1:
                raise _End("partial", REASON_RESUME)  # ambiguous, whatever is left of the window
            if pg is not None and not pg.parsed.has_next:
                end = page  # the listing ends here: the window is as long as it can be
                break
        found = self.seen.matches(deep["d"], deep["n"], low, high)
        if len(found) != 1:
            raise _End("partial", REASON_RESUME)  # missing from the window, or not unique in it
        return found[0], end

    def _forward(
        self,
        page: int,
        batch: _Batch,
        head: Optional[Dict[str, Any]],
        end: Optional[int],
    ) -> Tuple[str, str]:
        """Continues the logical batches from a proven position (or from page 1 on a fresh run).

        The boundary page may be only partly new; it is processed whole rather than skipping
        rows. Pages the replay window already holds are processed from memory, once. Source end
        is accepted only here, from a contiguous head or a validated position: ``end`` is the
        last page the replay saw, so a position that already is the listing's end completes
        without a request beyond it, after the cancellation check that request would have met.
        Either way it meets the first-batch head guard.
        """
        while True:
            if end is not None and page > end:
                # Decided without the request that cancellation would have preceded. Only
                # cancellation counts here: an exhausted budget has nothing left to refuse.
                self.stopped()
                return batch.end()
            pg = self.pages.get(page)
            if pg is None:
                pg = self.read(page)
            else:
                self.stopped()
            if not pg.records:
                return batch.end()
            if head is None:
                head = make_anchor(pg.ids[: cpd.PAGE_SIZE], 0)
            batch.add(pg)
            outcome: Optional[Tuple[str, str]] = None
            if not pg.parsed.has_next:
                outcome = batch.end()
            elif batch.done >= batch.size:
                outcome = batch.close()
            if outcome == ("partial", REASON_ORDERING):
                checkpoint = self.cleared()
            else:
                checkpoint = self.rotated(pg, head, batch)
            self.commit(pg, checkpoint, "forward")
            if outcome is not None:
                return outcome
            page += 1


def import_newest(
    conn,
    client: HttpClient,
    max_pages: Optional[int] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    log: Callable[[str], None] = print,
    on_run_start: Optional[Callable[[Run], None]] = None,
    today=None,
) -> Dict[str, Any]:
    """One invocation of the head refresh. Caller must hold the CPD source lock.

    ``max_pages`` bounds the requests of this invocation (head, replay and forward alike).
    """
    salt = ensure_salt(conn)
    as_of = today or chicago_today()
    run = _open_run(conn, max_pages)
    start_pages, start_seen, start_written = run.pages_committed, run.rows_seen, run.rows_written
    if on_run_start is not None:
        on_run_start(run)
    try:
        baseline = _ensure_baseline(conn, run)
        wrote = run.pages_committed > 0 or run.rows_seen > 0 or run.rows_written > 0
        saved = load_state(run.cursor, wrote)
    except IncrementalStateError:
        finish_run(conn, run, "failed", REASON_BASELINE)
        raise

    walk = _Invocation(conn, client, run, saved, baseline, salt, as_of, max_pages, should_stop, log)
    try:
        status, reason = walk.run_walk()
    except BudgetExceeded as exceeded:
        status, reason = "partial", exceeded.reason
    except cpd.TransientSourceFault:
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
        "mode": INCREMENTAL_MODE,
        "status": status,
        "reason": reason,
        # Per-invocation deltas; the run row carries the cumulative totals.
        "pages_committed": run.pages_committed - start_pages,
        "rows_seen": run.rows_seen - start_seen,
        "rows_written": run.rows_written - start_written,
        "rows_in_baseline": walk.old_rows,
        "rows_beyond_baseline": walk.new_rows,
        "requests": walk.requests,
        "head_pages": walk.phase_pages["head"],
        "replay_pages": walk.phase_pages["replay"],
        "forward_pages": walk.phase_pages["forward"],
        "invocation": walk.invocation,
        "observed_total_count": walk.total_count,
        "resumed": start_pages > 0 or start_seen > 0,
    }


refresh_incremental = import_newest
