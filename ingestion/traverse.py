"""Resilient driver for the full Find My Car historical traversal.

Runs `ingestion cpd` in bounded chunks until the run reports traversal_complete. Every page is
checkpointed by the collector itself, so a killed chunk loses at most the page in flight and
the next chunk replays it idempotently.

Ascending order is deliberate: new tows join the end of the dated rows instead of shifting
every page already collected, which is the only way a multi-day offset traversal of the dated
range stays coherent. Past them it no longer helps. The source lists its undated rows after
every dated one, so in the undated tail each new dated tow lands ahead of the traversal and
moves the tail on (docs/SOURCES.md).

Stops for good on a schema change, an access denial or a refused resume rather than retrying
into a wall, and gives up after MAX_CONSECUTIVE_FAILURES transient failures *that made no
progress*, with linear backoff. Prints only aggregate progress - never a VIN, plate, RD number
or address.

The policy is a pure function (``decide``) over the previous page number, the run state read
back from the database, the chunk's exit code and the strike counters. ``traverse`` is a thin
loop around it with an injectable runner, state reader, sleeper and clock, so every branch is
testable without a network, a subprocess or a wall-clock wait.

This module was the standalone data/research/crawl_driver.py that supervised the live 2026-09
traversal; it keeps that driver's behaviour and the incident notes that shaped it.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional

from . import CPD_SOURCE_ID
from .cpd import skip_allowance
from .db import DEFAULT_DB_PATH, signature_scope

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_CHUNK_PAGES = 500
DEFAULT_DELAY = 2.0
# The collector's own defaults are tuned for short samples. A multi-day traversal wants a
# patient timeout and few retries per page: the driver, not the request loop, is what waits.
DEFAULT_TIMEOUT = 90.0
DEFAULT_RETRIES = 3

# A 46-hour run has to survive a closed lid, a wifi drop and a VPN reconnect. While the
# machine sleeps this process is suspended, so no attempts are burned; the cost is one failed
# in-flight request on wake. Tolerate a long outage rather than abandoning the run: twelve
# attempts with backoff capped at ten minutes is about ninety minutes of unreachable network.
MAX_CONSECUTIVE_FAILURES = 12
MAX_BACKOFF = 600

# Retrying any of these would be pointless, so they stop the driver at once. All three are
# raised by ingestion/cli.py and mean a decision is needed, not more time:
#   2  the collector refused to resume - a stored run of this scope used different settings,
#      or the database schema is not the one it understands. Every later chunk would be
#      refused identically; the fix is --refresh or a migration, never another attempt.
#   4  the source refused access. Hammering a source that said no would be rude and would
#      not change the answer.
#   6  another collector holds this source's lock. A second writer on one cursor is exactly
#      what the lock exists to prevent, so this driver stands down instead of waiting.
FATAL_EXITS = {2, 4, 6}
FATAL_REASONS = {2: "resume refused", 4: "access denied", 6: "another collector holds the lock"}

# The source's own "Error: No Results Found" page arrives as exit 5 and is handled by the
# transient path below, so exit 3 should be rare. It still means "this page did not look like
# a results page" for any other reason, and observed on 2026-09-21 at page 85 the very same
# page parsed correctly minutes later - so a single exit 3 remains an upstream hiccup rather
# than proof of a schema change. Retry it a few times with a long pause; if the page still
# will not parse after SCHEMA_FAULT_LIMIT attempts, treat it as a real contract change and
# stop. The checkpoint never advances past an unparsed page, so no page is skipped.
SCHEMA_FAULT_EXIT = 3
SCHEMA_FAULT_LIMIT = 4
SCHEMA_FAULT_BACKOFF = 300

ACTION_CONTINUE = "continue"
ACTION_COMPLETE = "complete"
ACTION_PAUSE = "pause"
ACTION_FATAL = "fatal"
ACTION_ABANDON = "abandon"
ACTION_SCHEMA_CHANGED = "schema_changed"


@dataclass
class Options:
    """Everything the driver needs that an operator can choose."""

    db: str = DEFAULT_DB_PATH
    # "" is the blank search: every record type, which is the historical traversal. A code
    # here runs a filtered pass instead, in its own run with its own cursor.
    record_type: str = ""
    sortdir: str = "ASC"
    chunk_pages: int = DEFAULT_CHUNK_PAGES
    delay: float = DEFAULT_DELAY
    timeout: float = DEFAULT_TIMEOUT
    retries: int = DEFAULT_RETRIES
    max_chunks: Optional[int] = None
    # The traversal pauses where the source stops dating its rows unless this says otherwise.
    continue_undated: bool = False
    # Start a new pass rather than continuing this scope's unfinished run. Applied to the
    # first chunk only - the chunks after it must resume what that one began. Without it a
    # typed pass silently continues an old one-page sample and never requests page 1, whose
    # rows it would then advertise as collected in full.
    refresh: bool = False


@dataclass
class Strikes:
    """Consecutive failures that made no progress, by kind. Progress clears them."""

    failures: int = 0
    schema_faults: int = 0


@dataclass
class Decision:
    action: str
    strikes: Strikes
    message: Optional[str] = None
    exit_code: int = 0
    sleep_seconds: float = 0.0
    geocode: bool = False
    advanced: bool = False
    # How many trailing characters of the chunk's own output to log with the message. The
    # collector's messages are already sanitized; nothing else from the chunk is printed.
    output_tail: int = 0


def env_int(name: str, fallback: int) -> int:
    """Environment override for a numeric default; unset or blank keeps the default."""
    text = (os.environ.get(name) or "").strip()
    if not text:
        return fallback
    try:
        return int(text)
    except ValueError:
        raise SystemExit("{} must be a whole number".format(name))


def env_float(name: str, fallback: float) -> float:
    text = (os.environ.get(name) or "").strip()
    if not text:
        return fallback
    try:
        return float(text)
    except ValueError:
        raise SystemExit("{} must be a number".format(name))


def env_chunk_pages() -> int:
    return env_int("CRAWL_CHUNK_PAGES", DEFAULT_CHUNK_PAGES)


def env_delay() -> float:
    return env_float("CRAWL_DELAY", DEFAULT_DELAY)


def env_max_chunks() -> int:
    """0 (the default) means no chunk limit; the flag and the variable agree on that."""
    return env_int("CRAWL_MAX_CHUNKS", 0)


def log(message: str) -> None:
    print("[driver {}] {}".format(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message), flush=True)


def _signature(text: Optional[str]) -> Optional[Dict[str, Any]]:
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def skipped_page_count(value: Any) -> int:
    """How many pages this run recorded as unreadable - the count only, never the pages.

    The collector skips a results page the source answers HTTP 500 for on every attempt, twice
    over, while its neighbour reads (see ingestion/cpd.py). A skip advances the checkpoint, so
    it already counts as progress here and needs no policy of its own; it does need saying out
    loud in the progress line, because it is rows this traversal will not have.
    """
    return len(value) if isinstance(value, list) else 0


def run_state(
    db_path: str, record_type: str = "", sortdir: str = "ASC"
) -> Optional[Dict[str, Any]]:
    """This traversal's run and the source's loaded totals, read without disturbing anything.

    Opened read-only (mode=ro): the collector owns every write, and a supervisor that could
    write is a supervisor that could corrupt a checkpoint.

    Scoped to the run this driver is actually supervising - the latest run whose stored
    signature carries the same record type *and* sort direction. Reading "the latest run of
    this source" instead, as the standalone driver did, meant a short typed sample finishing
    beside the traversal was read as the traversal: its 'complete' would have been announced
    as TRAVERSAL COMPLETE while the real traversal was a fifth of the way through.

    A run whose signature this driver cannot read cannot be shown to be its own, so it is
    passed over here; the collector refuses to resume it and exits 2, which is fatal above.
    """
    if not os.path.exists(db_path):
        # Nothing has been collected here yet. The first chunk creates the database; opening a
        # missing file read-only would only raise.
        return None
    conn = sqlite3.connect("file:{}?mode=ro".format(db_path), uri=True)
    conn.row_factory = sqlite3.Row
    try:
        runs = conn.execute(
            "SELECT id, status, reason, pages_committed, rows_seen, cursor, query_signature "
            "  FROM import_runs WHERE source_id = ? "
            " ORDER BY started_at DESC, rowid DESC",
            (CPD_SOURCE_ID,),
        ).fetchall()
        events = conn.execute(
            "SELECT COUNT(*) AS rows_held, MIN(occurred_date) AS oldest, MAX(occurred_date) AS newest "
            "  FROM events WHERE source_id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()
    finally:
        conn.close()

    for row in runs:
        signature = _signature(row["query_signature"])
        if signature is None:
            continue
        if signature_scope(signature) != record_type or signature.get("sortdir") != sortdir:
            continue
        cursor = _signature(row["cursor"]) or {}
        return {
            "run_id": row["id"], "status": row["status"], "reason": row["reason"],
            "pages_committed": row["pages_committed"], "rows_seen": row["rows_seen"],
            "committed_page": cursor.get("committed_page"),
            "frontier_date": cursor.get("frontier_date"),
            "last_page_rows": cursor.get("last_page_rows"),
            "last_page_dated_rows": cursor.get("last_page_dated_rows"),
            "repeats": cursor.get("repeats"),
            "already_held": cursor.get("already_held"),
            "skipped_pages": skipped_page_count(cursor.get("skipped_pages")),
            "replay_unreadable": cursor.get("replay_unreadable"),
            "cpd_rows": events["rows_held"], "oldest": events["oldest"], "newest": events["newest"],
        }
    return None


def chunk_argv(options: Options, refresh: bool = False) -> List[str]:
    """One bounded collection chunk, as a subprocess of the collector.

    -B writes no bytecode and -s skips the per-user site directory. The collectors are
    standard library only, so nothing there is wanted, and on 2026-09-22 processing it blocked
    interpreter startup for 1h00m26s at 0% CPU - pure I/O wait - which stalled a chunk for the
    whole of that hour. Whatever state that directory gets into is not this traversal's
    problem.

    The database path is passed through resolved, so the child opens the same file this driver
    reads whatever directory either of them runs in.
    """
    argv = [
        sys.executable, "-B", "-s", "-m", "ingestion", "cpd",
        "--db", options.db,
        "--sortdir", options.sortdir,
        "--max-pages", str(options.chunk_pages),
        "--delay", str(options.delay),
        "--timeout", str(options.timeout),
        "--retries", str(options.retries),
    ]
    if options.record_type:
        argv += ["--type", options.record_type]
    if refresh:
        # Only ever the first chunk of a pass the operator asked to restart; every later
        # chunk resumes the run that one started.
        argv += ["--refresh"]
    return argv


def geocode_argv(options: Options) -> List[str]:
    return [sys.executable, "-B", "-s", "-m", "ingestion", "geocode", "--db", options.db]


def run_command(argv: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)


def output_tail(completed: Any, limit: int) -> str:
    return ((getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or ""))[-limit:]


# The collector's halt lines are one sentence each; a longer line is not one of them, so the
# reason is capped rather than allowed to fill the log.
REASON_LIMIT = 300
REASON_PREFIX = "[ingest]"

# An unhandled exception in the collector ends its stderr with "Type: message" instead. Every
# message this project raises is a fixed sentence, but a message from the standard library is
# not ours to vouch for and could quote whatever value tripped it, so a traceback contributes
# its exception type and never its text.
TRACEBACK_MARKER = "Traceback (most recent call last):"
# The exception's own line, and only that line: a dotted type, then a colon or the end of it.
# Anchored so a line of message text - which a wrapped message leaves last on stderr - cannot
# pass as a type.
_EXCEPTION_TYPE = re.compile(r"^((?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Za-z_][A-Za-z0-9_]*)(?::|$)")


def failure_reason(completed: Any, limit: int = REASON_LIMIT) -> str:
    """The failed chunk's own one-line reason, or "" when it gave none.

    The collector prints one "[ingest] ..." line on each failure path, so that line is the
    reason; anything else on stderr is a last resort. Its own signal handler prints "[ingest]
    stop requested: ..." too, and that is picked up the same way, though it rarely gets the
    chance: a graceful stop exits 0, for which no reason is computed at all, and a second
    signal ends the chunk on "[ingest] interrupted", so the stop line becomes the reason only
    when the chunk is killed after printing it. Only a halt line printed *after* the last
    traceback counts, because one printed before a crash announced something the collector
    then failed to finish. Only stderr is read for the reason: the chunk's stdout - its
    "[cpd]" page lines and its JSON count summary - never becomes one, though ``output_tail``
    does fall back to it when stderr is empty.

    Without this a stall was recorded as an exit code and nothing else: three exit-5 chunks at
    one page on 2026-09-25 left no record of which fault they hit, and docs/SOURCES.md carries
    several stalls whose cause is simply not known. What this line does and does not settle is
    written up in docs/SOURCES.md: it names the fault, and where that fault is an exhausted
    retry budget it names the attempt count and the last error's class, not the statuses
    behind them.
    """
    text = getattr(completed, "stderr", "") or ""
    if not isinstance(text, str):
        # run_command captures text; a caller that did not is not worth faulting the driver for.
        return ""
    raw = text.splitlines()
    crash = -1
    for index, line in enumerate(raw):
        if TRACEBACK_MARKER in line:
            crash = index
    for line in reversed(raw[crash + 1:]):
        # Whitespace within the line is collapsed, so a tab or a run of spaces changes neither
        # how the reason reads nor what it matches on. Physical lines stay separate.
        collapsed = " ".join(line.split())
        if collapsed.startswith(REASON_PREFIX):
            return _capped(collapsed, limit)
    if crash >= 0:
        return _crash_reason(raw[crash + 1:])
    lines = [" ".join(line.split()) for line in raw]
    lines = [line for line in lines if line]
    return _capped(lines[-1], limit) if lines else ""


def _crash_reason(after_marker: List[str]) -> str:
    """An unhandled exception's type, and never a word of its message.

    Frame lines are indented, so the first unindented line after the marker is where the
    exception starts - the line to read even when its message runs on over several more, or
    when something unrelated follows it. Read from the raw lines for that reason: collapsing
    them first loses the indentation this depends on. Anything that does not look like a type
    goes unreported rather than guessed at.
    """
    for line in after_marker:
        if not line or line[0].isspace():
            continue
        match = _EXCEPTION_TYPE.match(line)
        if match is not None:
            return "collector crashed: unhandled {}".format(match.group(1))
        break
    return "collector crashed with an unhandled exception"


def _capped(line: str, limit: int) -> str:
    limit = max(limit, len("...") + 1)
    return line if len(line) <= limit else line[: limit - 3] + "..."


def made_progress(last_page: Optional[int], state: Optional[Dict[str, Any]]) -> bool:
    """Whether the chunk actually collected pages.

    This, and not the exit code, is what separates "the source or the network hiccuped" from
    "this run cannot move".
    """
    return bool(
        state
        and state["committed_page"] is not None
        and (last_page is None or state["committed_page"] > last_page)
    )


def dated_boundary_reached(state: Optional[Dict[str, Any]], options: Options) -> bool:
    """True when the last committed page held rows and not one of them carried a tow date.

    Ascending only: that is the direction in which the dated records come first and the
    source's undated tail comes last. A cursor written before these keys existed cannot answer
    the question, so it never pauses.
    """
    if options.sortdir != "ASC" or options.continue_undated or not state:
        return False
    rows = state.get("last_page_rows")
    dated = state.get("last_page_dated_rows")
    if not isinstance(rows, int) or not isinstance(dated, int):
        return False
    return rows > 0 and dated == 0


def decide(
    last_page: Optional[int],
    state: Optional[Dict[str, Any]],
    returncode: int,
    strikes: Strikes,
    options: Options,
    reason: str = "",
) -> Decision:
    """The whole stop/retry/continue policy, as one pure function.

    ``reason`` is the failed chunk's one-line explanation, as ``failure_reason`` read it. It
    only ever reaches the transient-failure message, which is the one failure line that
    carried no cause; the other failure paths already log a tail of the chunk's output.
    """
    advanced = made_progress(last_page, state)

    # The chunk's own outcome is read before the run's status. A completed run of this scope
    # and direction stays in the database, so a later chunk that collected nothing - the lock
    # held by the live traversal (6), a refused resume or a schema problem (2) - would
    # otherwise be announced as TRAVERSAL COMPLETE and exit 0, hiding the decision that has to
    # be made. A traversal that genuinely finishes does so in a chunk that exits 0.
    if returncode in FATAL_EXITS:
        return Decision(
            ACTION_FATAL,
            strikes,
            message="FATAL exit {} ({}) - stopping. Tail of collector output:".format(
                returncode, FATAL_REASONS.get(returncode, "unrecoverable")
            ),
            exit_code=returncode,
            output_tail=600,
            advanced=advanced,
        )

    if returncode == SCHEMA_FAULT_EXIT:
        faults = 1 if advanced else strikes.schema_faults + 1
        strikes = replace(strikes, schema_faults=faults)
        if faults >= SCHEMA_FAULT_LIMIT:
            return Decision(
                ACTION_SCHEMA_CHANGED,
                strikes,
                message="page still unparseable after {} attempts - treating as a real schema "
                "change and stopping".format(faults),
                exit_code=SCHEMA_FAULT_EXIT,
                output_tail=300,
                advanced=advanced,
            )
        return Decision(
            ACTION_CONTINUE,
            strikes,
            message="unparseable page {}/{}, retrying in {}s".format(
                faults, SCHEMA_FAULT_LIMIT, SCHEMA_FAULT_BACKOFF
            ),
            sleep_seconds=SCHEMA_FAULT_BACKOFF,
            output_tail=300,
            advanced=advanced,
        )

    if state and state["status"] == "complete":
        return Decision(
            ACTION_COMPLETE,
            strikes,
            message="TRAVERSAL COMPLETE: {} rows, {}..{}".format(
                state["cpd_rows"], state["oldest"], state["newest"]
            ),
            advanced=advanced,
        )

    strikes = replace(strikes, schema_faults=0)

    # Newly collected rows carry no coordinates until block centroids are assigned, so without
    # this the map stays empty for 40 hours while the counts climb. The pass is local SQL over
    # an existing centroid table - about a second, no network - and it is idempotent, so
    # running it every chunk just keeps the map current.
    # Keyed on progress, not on a clean exit. Gating it on returncode == 0 meant a chunk that
    # collected 200 pages and then hit a transient fault geocoded none of them, and a clean
    # 500-page chunk needs about 47 minutes of uninterrupted awake time to happen at all.
    # Observed 2026-09-22: 13,581 tow rows collected, only 2,147 of them on the map, because
    # no chunk had exited 0 since the run was relaunched.
    geocode = advanced

    if dated_boundary_reached(state, options):
        # Checked between chunks, so the collector may already have collected up to one
        # chunk's worth of undated pages before the pause: an overshoot of at most
        # chunk_pages, which the next run's replay makes harmless.
        # A stop condition, not a completeness check: one undated page says the dated listing
        # lies behind this run, not that every dated row was served. Pages it skipped and
        # dates it read across a rebuild still lack rows (ingestion recheck), and every dated
        # row the source lists from now on sorts before this page, where --continue-undated
        # never reads. The page number is the last committed page, which may sit up to a
        # chunk past the first undated one.
        return Decision(
            ACTION_PAUSE,
            strikes,
            message="DATED BOUNDARY REACHED at page {}: it held rows and none of them dated, "
            "so the dated listing lies behind this pass. That is a stop condition, not a check "
            "that every dated record was served, and dated records the source lists from now on "
            "sort before this page. The page is the last one committed, and the first undated "
            "page can lie up to a chunk earlier. The remaining pages are undated. Stopping so "
            "the operator can decide; rerun with --continue-undated to collect the undated "
            "tail.".format(
                state["committed_page"]
            ),
            geocode=geocode,
            advanced=advanced,
        )

    if returncode != 0:
        # Count strikes only while the run is not advancing. The guard exists to stop a run
        # that *cannot* progress, and a chunk that collected pages before faulting plainly
        # can. Resetting on exit 0 alone was not enough: a clean 500-page chunk needs about
        # 47 minutes of uninterrupted awake time, so a machine that sleeps and wakes racks up
        # strikes it never clears and eventually abandons a healthy run. Observed overnight
        # 2026-09-21 - three strikes at one page, ten hours of wall clock against half an hour
        # of awake time, with the source answering normally the whole time.
        failures = 1 if advanced else strikes.failures + 1
        strikes = replace(strikes, failures=failures)
        if failures >= MAX_CONSECUTIVE_FAILURES:
            return Decision(
                ACTION_ABANDON,
                strikes,
                message="stopping after {} consecutive failures with no progress".format(failures),
                exit_code=1,
                geocode=geocode,
                output_tail=600,
                advanced=advanced,
            )
        backoff = min(60 * failures, MAX_BACKOFF)
        message = "transient failure {} (exit {}), sleeping {}s".format(
            failures, returncode, backoff
        )
        if reason:
            # On the same line as the count and the exit code, and after them: operators and
            # monitors match this line by its opening text, and one match should now show how
            # many strikes, which exit and why.
            message = "{} - {}".format(message, reason)
        return Decision(
            ACTION_CONTINUE,
            strikes,
            message=message,
            sleep_seconds=backoff,
            geocode=geocode,
            advanced=advanced,
        )

    return Decision(ACTION_CONTINUE, replace(strikes, failures=0), geocode=geocode, advanced=advanced)


def progress_line(
    chunk: int, returncode: int, state: Dict[str, Any], awake: float, wall: float
) -> str:
    """One aggregate line per chunk. Counts, dates and page numbers only, never a record."""
    parts = [
        "chunk {} exit={} page={} rows={} span={}..{}".format(
            chunk, returncode, state["committed_page"], state["cpd_rows"],
            state["oldest"], state["newest"],
        )
    ]
    if state.get("frontier_date"):
        parts.append("frontier={}".format(state["frontier_date"]))
    if state.get("repeats") is not None:
        parts.append(
            "repeats={} already_held={}".format(state["repeats"], state.get("already_held"))
        )
    # Only when there is something to report: an untroubled traversal's line stays as it was,
    # and a line that grows is a line an operator reads.
    if state.get("skipped_pages"):
        # Against the whole-run allowance the collector would apply at the next page it
        # fetches, so the count reads as headroom rather than as a bare moving target. That
        # allowance only: the 10-in-200 window can end a run whose count here looks far from
        # its allowance, and the fault message is where that bound shows up.
        committed = state.get("committed_page")
        if isinstance(committed, int):
            parts.append(
                "skipped_pages={}/{}".format(
                    state["skipped_pages"], skip_allowance(committed + 1)
                )
            )
        else:
            parts.append("skipped_pages={}".format(state["skipped_pages"]))
    if state.get("replay_unreadable"):
        parts.append("replay_unreadable={}".format(state["replay_unreadable"]))
    parts.append("elapsed={:.1f}h awake / {:.1f}h wall".format(awake, wall))
    return " ".join(parts)


STOP_EXIT = 130
STOP_MESSAGE = "stop requested, not starting another chunk"


def traverse(
    options: Options,
    runner: Callable[[List[str]], Any] = run_command,
    read_state: Optional[Callable[[Options], Optional[Dict[str, Any]]]] = None,
    sleeper: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    logger: Callable[[str], None] = log,
    should_stop: Optional[Callable[[], bool]] = None,
) -> int:
    """Chunk loop. Every effect - subprocess, sleep, clock, state read - is injectable.

    ``should_stop`` is the interrupt flag the CLI's signal handler sets. Without it a Ctrl-C
    or a SIGTERM reached only the chunk, which finished its page and exited 0 as an honest
    partial run - and the driver read that as a clean chunk and started the next one, so
    stopping took a second signal that killed a collector mid-page. It is checked before
    every chunk and before every backoff, which is where this loop spends its time.
    """
    if read_state is None:
        read_state = lambda opts: run_state(opts.db, opts.record_type, opts.sortdir)  # noqa: E731

    strikes = Strikes()
    chunk = 0
    started = monotonic()
    # monotonic() stops while the machine sleeps, so on its own it measures only awake time -
    # which reported "elapsed=0.6h" after ten hours with the lid shut. Track both and log both:
    # the gap between them is exactly how long the traversal spent suspended.
    started_wall = wall_clock()
    resumed = read_state(options)
    last_page = resumed["committed_page"] if resumed else None

    while True:
        if should_stop is not None and should_stop():
            logger(STOP_MESSAGE)
            return STOP_EXIT
        if options.max_chunks is not None and chunk >= options.max_chunks:
            logger("stopping after {} chunks (chunk limit reached)".format(chunk))
            return 0
        chunk += 1
        completed = runner(chunk_argv(options, refresh=options.refresh and chunk == 1))
        returncode = completed.returncode

        state = read_state(options)
        if state:
            awake = (monotonic() - started) / 3600
            elapsed_wall = (wall_clock() - started_wall) / 3600
            logger(progress_line(chunk, returncode, state, awake, elapsed_wall))

        reason = failure_reason(completed) if returncode != 0 else ""
        decision = decide(last_page, state, returncode, strikes, options, reason=reason)
        strikes = decision.strikes
        if state:
            last_page = state["committed_page"]

        if decision.geocode:
            geo_started = monotonic()
            geo = runner(geocode_argv(options))
            geo_seconds = monotonic() - geo_started
            if geo.returncode != 0:
                logger("geocode pass failed (exit {}) after {:.0f}s, continuing collection".format(
                    geo.returncode, geo_seconds))
            elif geo_seconds > 60:
                # The traversal is blocked for the whole of this pass, so a slow one is a
                # throughput problem and not a curiosity. Silent while it stays under a minute.
                logger("geocode pass took {:.0f}s - collection was stalled for that long".format(
                    geo_seconds))

        if decision.message:
            logger(decision.message)
        if decision.output_tail:
            logger(output_tail(completed, decision.output_tail))

        if decision.action != ACTION_CONTINUE:
            return decision.exit_code
        if decision.sleep_seconds:
            # A backoff can be ten minutes long, so the flag is read before it rather than
            # after: an operator who asked to stop should not wait out a sleep.
            if should_stop is not None and should_stop():
                logger(STOP_MESSAGE)
                return STOP_EXIT
            sleeper(decision.sleep_seconds)
