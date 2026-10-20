#!/usr/bin/env python3
"""Chicago Vehicle Atlas - user-local macOS scheduler for bounded CPD (Find My Car) refreshes.

Usage:
    python3 -B -s scripts/cpd_scheduler.py install   --db data/vehicles.sqlite
    python3 -B -s scripts/cpd_scheduler.py status    --db data/vehicles.sqlite
    python3 -B -s scripts/cpd_scheduler.py uninstall --db data/vehicles.sqlite
    python3 -B -s scripts/cpd_scheduler.py run       --db data/vehicles.sqlite   (what launchd calls)

What it is:
- A per-user launchd job (``gui/<uid>``, plist in ``~/Library/LaunchAgents``) that wakes every
  15 minutes (RunAtLoad + StartInterval 900, no KeepAlive) and runs this wrapper.
- The wrapper only decides *whether it is safe to try*: the database must already exist and the
  Mac must measurably be on AC power with the lid open (anything unknown fails closed). It then
  runs one fixed child command, ``python -B -s -m ingestion refresh --sources cpd ...``, and
  supervises it. The ingestion core owns the real 24h/72h cadence (attempts included), locks,
  backup before writes, checkpoints, geocode and quality checks; the wrapper never passes
  ``--force`` and never initializes a database.
- It runs only while the user is logged in and the laptop is awake. It is not a 24/7 service
  and not a cloud job.

Private state (status JSON, wrapper lock, child logs) lives in ``<db dir>/cpd-scheduler`` with
mode 0700 directories and 0600 files, is written atomically, and refuses symlinks and paths
owned by someone else. Nothing here is served by the public API.

Standard library only (Python >= 3.9). macOS tools used: pmset, ioreg, launchctl, caffeinate.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import plistlib
import re
import secrets
import signal
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

try:  # pragma: no cover - platform dependent
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LABEL = "local.chicago-vehicle-atlas.cpd-refresh"
START_INTERVAL_SECONDS = 900
STATE_DIR_NAME = "cpd-scheduler"
STATUS_FILE = "status.json"
LOCK_FILE = "scheduler.lock"
# Child output is kept as a stdout/stderr pair of private files per base name. A tick writes to
# RUNNING_LOG; afterwards it is filed as an attempt (kept across later checks) or as a check.
RUNNING_LOG = "running"
CHECK_LOG = "last-check"
ATTEMPT_LOG = "last-attempt"
PREVIOUS_ATTEMPT_LOG = "previous-attempt"
# Outcomes of a real (possible) source attempt. not_due, operator review, busy, waiting and a
# missing database are checks, never attempts.
ATTEMPT_STATES = frozenset({"complete", "partial", "failed", "interrupted"})
STATUS_SCHEMA_VERSION = 1

DEFAULT_INTERVAL_DAYS = 1
DEFAULT_MAX_DATES = 5
DEFAULT_MAX_REQUESTS = 252
DEFAULT_MAX_SECONDS = 3780
VALID_INTERVAL_DAYS = (1, 3)
MAX_MAX_DATES = 60
MAX_MAX_REQUESTS = 252
MAX_MAX_SECONDS = 3780

# Parent envelope: child budget + maintenance headroom, then a short grace for cleanup.
ACTIVE_HEADROOM_SECONDS = 300
ACTIVE_CEILING_SECONDS = 4080
GRACE_SECONDS = 120
ENVELOPE_CEILING_SECONDS = ACTIVE_CEILING_SECONDS + GRACE_SECONDS  # 4200
# launchd's bootout/stop timeout must exceed the wrapper's own cleanup grace, or launchd would
# SIGKILL the wrapper (and orphan the child) before the graceful stop finishes.
EXIT_TIMEOUT_SECONDS = 150
POWER_POLL_SECONDS = 15.0
LOOP_TICK_SECONDS = 1.0
UNKNOWN_READINGS_BEFORE_STOP = 3
LOG_TAIL_BYTES = 256 * 1024

PMSET = "/usr/bin/pmset"
IOREG = "/usr/sbin/ioreg"
LAUNCHCTL = "/bin/launchctl"
CAFFEINATE = "/usr/bin/caffeinate"
TOOL_TIMEOUT_SECONDS = 20

SAFE_REASON = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

class SchedulerError(RuntimeError):
    """A condition the operator must see; never swallowed."""


# ---------------------------------------------------------------------------
# Configuration and commands
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    db: str
    interval_days: int = DEFAULT_INTERVAL_DAYS
    max_dates: int = DEFAULT_MAX_DATES
    max_requests: int = DEFAULT_MAX_REQUESTS
    max_seconds: int = DEFAULT_MAX_SECONDS

    @property
    def active_seconds(self) -> float:
        return float(min(self.max_seconds + ACTIVE_HEADROOM_SECONDS, ACTIVE_CEILING_SECONDS))


def repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def script_path() -> str:
    return os.path.abspath(__file__)


def validate_config(
    db: str, interval_days: int, max_dates: int, max_requests: int, max_seconds: int
) -> Config:
    if interval_days not in VALID_INTERVAL_DAYS:
        raise SchedulerError("--interval-days must be 1 (24h) or 3 (true 72h)")
    if not 1 <= max_dates <= MAX_MAX_DATES:
        raise SchedulerError("--max-dates must be between 1 and {}".format(MAX_MAX_DATES))
    if not 1 <= max_requests <= MAX_MAX_REQUESTS:
        raise SchedulerError("--max-requests must be between 1 and {}".format(MAX_MAX_REQUESTS))
    if not 1 <= max_seconds <= MAX_MAX_SECONDS:
        raise SchedulerError("--max-seconds must be between 1 and {}".format(MAX_MAX_SECONDS))
    if not db or "\x00" in db:
        raise SchedulerError("--db must be a path")
    return Config(
        db=os.path.abspath(os.path.expanduser(db)),
        interval_days=interval_days,
        max_dates=max_dates,
        max_requests=max_requests,
        max_seconds=max_seconds,
    )


def build_child_command(config: Config, python: Optional[str] = None) -> List[str]:
    """The one fixed child command: incremental head refresh. Never --force, full, undated or reset."""
    return [
        python or sys.executable,
        "-B",
        "-s",
        "-m",
        "ingestion",
        "refresh",
        "--db",
        config.db,
        "--sources",
        "cpd",
        "--cpd-mode",
        "incremental",
        "--interval-days",
        str(config.interval_days),
        "--max-dates",
        str(config.max_dates),
        "--max-requests",
        str(config.max_requests),
        "--max-seconds",
        str(config.max_seconds),
    ]


def run_arguments(config: Config, python: Optional[str] = None) -> List[str]:
    """launchd ProgramArguments: absolute interpreter, script and database; no shell."""
    return [
        python or sys.executable,
        "-B",
        "-s",
        script_path(),
        "run",
        "--db",
        config.db,
        "--interval-days",
        str(config.interval_days),
        "--max-dates",
        str(config.max_dates),
        "--max-requests",
        str(config.max_requests),
        "--max-seconds",
        str(config.max_seconds),
    ]


def build_plist(config: Config, python: Optional[str] = None) -> Dict[str, Any]:
    return {
        "Label": LABEL,
        "ProgramArguments": run_arguments(config, python),
        "WorkingDirectory": repo_root(),
        "RunAtLoad": True,
        "StartInterval": START_INTERVAL_SECONDS,
        "ExitTimeOut": EXIT_TIMEOUT_SECONDS,
        "StandardOutPath": os.devnull,
        "StandardErrorPath": os.devnull,
    }


def plist_path(home: Optional[str] = None) -> str:
    base = home if home is not None else os.path.expanduser("~")
    return os.path.join(base, "Library", "LaunchAgents", LABEL + ".plist")


def launchd_domain() -> str:
    return "gui/{}".format(os.getuid())


def launchd_target() -> str:
    return "{}/{}".format(launchd_domain(), LABEL)


# ---------------------------------------------------------------------------
# Power gate (macOS, measured; unknown fails closed)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PowerReading:
    ac: Optional[bool]  # True on AC power, False on battery/UPS, None when unknown
    lid_open: Optional[bool]  # True when open, False when closed, None when unknown

    @property
    def ok(self) -> bool:
        return self.ac is True and self.lid_open is True

    @property
    def verdict(self) -> str:
        if self.ok:
            return "ok"
        if self.ac is False:
            return "battery"
        if self.lid_open is False:
            return "lid_closed"
        return "unknown"

    def describe(self) -> Dict[str, str]:
        return {
            "power": {True: "ac", False: "battery", None: "unknown"}[self.ac],
            "lid": {True: "open", False: "closed", None: "unknown"}[self.lid_open],
        }


Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def parse_pmset_batt(text: str) -> Optional[bool]:
    match = re.search(r"Now drawing from '([^']+)'", text)
    if not match:
        return None
    return match.group(1).strip().lower() == "ac power"


def parse_clamshell(text: str) -> Optional[bool]:
    match = re.search(r'"AppleClamshellState"\s*=\s*(Yes|No)', text)
    if not match:
        return None
    return match.group(1) == "No"  # clamshell closed = Yes


def _tool_output(argv: Sequence[str], runner: Runner) -> Optional[str]:
    try:
        completed = runner(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=TOOL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout or ""


def measure_power(runner: Optional[Runner] = None, platform: Optional[str] = None) -> PowerReading:
    """Measure AC power and lid state. Any failure or unexpected text reads as unknown."""
    if (platform or sys.platform) != "darwin":
        return PowerReading(None, None)
    run = runner or subprocess.run
    batt = _tool_output([PMSET, "-g", "batt"], run)
    lid = _tool_output([IOREG, "-r", "-k", "AppleClamshellState", "-d", "1"], run)
    return PowerReading(
        parse_pmset_batt(batt) if batt is not None else None,
        parse_clamshell(lid) if lid is not None else None,
    )


# ---------------------------------------------------------------------------
# Private filesystem helpers
# ---------------------------------------------------------------------------


def utc_now_iso(wall: Optional[float] = None) -> str:
    return datetime.fromtimestamp(
        time.time() if wall is None else wall, tz=timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_private_dir(path: str) -> str:
    """Create or verify a 0700 directory owned by this user. Refuses symlinks and strangers."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        parent = os.path.dirname(path)
        if not os.path.isdir(parent):
            raise SchedulerError("state parent directory does not exist")
        os.mkdir(path, 0o700)
        info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise SchedulerError("state directory is not a plain directory (symlink refused)")
    if info.st_uid != os.getuid():
        raise SchedulerError("state directory is not owned by this user")
    if info.st_mode & 0o077:
        os.chmod(path, 0o700)
    return path


def _open_private_file(path: str, flags: int) -> int:
    fd = os.open(path, flags | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise SchedulerError("state file is not a plain file owned by this user")
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o600)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _check_target_is_not_symlink(path: str) -> None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode):
        raise SchedulerError("refusing to replace a symlink in the state directory")


def atomic_write_json(path: str, payload: Dict[str, Any]) -> None:
    _check_target_is_not_symlink(path)
    directory = os.path.dirname(path)
    tmp = os.path.join(directory, ".{}.{}.tmp".format(os.path.basename(path), secrets.token_hex(6)))
    fd = os.open(
        tmp,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
        0o600,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def read_status(state_dir: str) -> Optional[Dict[str, Any]]:
    path = os.path.join(state_dir, STATUS_FILE)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return None
    except OSError:
        return {"state": "unreadable", "detail": "status file could not be opened safely"}
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return {"state": "unreadable", "detail": "status file is not owned by this user"}
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            data = json.load(handle)
    except (ValueError, OSError):
        return {"state": "unreadable", "detail": "status file is not valid JSON"}
    finally:
        if fd >= 0:
            os.close(fd)
    if not isinstance(data, dict) or data.get("schema_version") != STATUS_SCHEMA_VERSION:
        return {"state": "unreadable", "detail": "status file has an unexpected schema"}
    return data


class WrapperLock:
    """Exclusive, non-blocking advisory lock so only one wrapper writes status or runs a child."""

    def __init__(self, state_dir: str):
        self.path = os.path.join(state_dir, LOCK_FILE)
        self._fd = -1

    def acquire(self) -> bool:
        if fcntl is None:
            raise SchedulerError("advisory locks are unavailable on this platform")
        fd = _open_private_file(self.path, os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            os.close(fd)
            if error.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                return False
            raise
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd >= 0:
            with contextlib.suppress(OSError):
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = -1

    def __enter__(self) -> "WrapperLock":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def is_locked(state_dir: str) -> bool:
    """True when another process holds the wrapper lock (read-only probe)."""
    lock = WrapperLock(state_dir)
    if not os.path.exists(lock.path):
        return False
    if lock.acquire():
        lock.release()
        return False
    return True


class StatusStore:
    """Writes the private status file; only the wrapper-lock holder may use it.

    ``state``/``reason``/``child_exit_code`` describe the latest tick only. The ``last_*`` keys are
    durable: they change only when a real attempt finishes (or an unfinished one is recovered), so
    a later not-due, busy, waiting or operator-review tick can never erase a partial or failed
    outcome, the true attempt time, or the last complete time.
    """

    DURABLE = (
        "last_attempt_at",
        "last_attempt_finished_at",
        "last_outcome",
        "last_reason",
        "last_exit_code",
        "last_complete_at",
    )

    def __init__(self, state_dir: str, wall: Callable[[], float] = time.time):
        self.state_dir = state_dir
        self.path = os.path.join(state_dir, STATUS_FILE)
        self._wall = wall

    def write(
        self, state: str, durable: Optional[Dict[str, Any]] = None, **fields: Any
    ) -> Dict[str, Any]:
        previous = read_status(self.state_dir) or {}
        payload: Dict[str, Any] = {
            "schema_version": STATUS_SCHEMA_VERSION,
            "state": state,
            "updated_at": utc_now_iso(self._wall()),
        }
        for key in self.DURABLE:
            if key in previous and previous[key] is not None:
                payload[key] = previous[key]
        for key, value in (durable or {}).items():
            if key in self.DURABLE and value is not None:
                payload[key] = value
        for key, value in fields.items():
            if value is not None:
                payload[key] = value
        atomic_write_json(self.path, payload)
        return payload


# ---------------------------------------------------------------------------
# Child supervision
# ---------------------------------------------------------------------------


@dataclass
class Outcome:
    exit_code: Optional[int]
    stop_reason: Optional[str]  # power_loss, lid_closed, power_unknown, deadline, cancelled
    killed: bool
    elapsed: float
    clock_jump: bool = False


class CancelFlag:
    """Set from signal handlers; polled by the supervision loop."""

    def __init__(self) -> None:
        self.signal: Optional[int] = None

    def request(self, signum: int, _frame: Any = None) -> None:
        self.signal = signum

    @property
    def requested(self) -> bool:
        return self.signal is not None


def _terminate(proc: "subprocess.Popen[Any]") -> None:
    with contextlib.suppress(ProcessLookupError, OSError):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)


def _kill(proc: "subprocess.Popen[Any]") -> None:
    with contextlib.suppress(ProcessLookupError, OSError):
        if proc.poll() is None:
            proc.kill()


def supervise(
    proc: "subprocess.Popen[Any]",
    *,
    gate: Callable[[], PowerReading],
    cancel: CancelFlag,
    active_seconds: float,
    grace_seconds: float = GRACE_SECONDS,
    power_poll_seconds: float = POWER_POLL_SECONDS,
    tick_seconds: float = LOOP_TICK_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
    wall: Callable[[], float] = time.time,
) -> Outcome:
    """Watch one owned child until it exits, power/lid is lost, the user cancels or time is up.

    Deadlines use both the monotonic clock (immune to wall-clock edits) and the wall clock (which
    keeps counting across sleep, where monotonic time may not), and whichever elapses first wins.
    While continuously awake, the envelope is capped at active + grace. A detected wall-clock
    jump still permits cleanup grace from detection. Only the owned child PID is signalled:
    SIGTERM first, SIGKILL after the grace period.
    """
    start_mono = monotonic()
    start_wall = wall()

    def elapsed() -> float:
        return max(monotonic() - start_mono, wall() - start_wall, 0.0)

    stop_reason: Optional[str] = None
    unknown_streak = 0
    next_power = start_mono + power_poll_seconds
    last_drift = 0.0

    while True:
        try:
            code = proc.wait(timeout=tick_seconds)
            return Outcome(code, stop_reason, False, elapsed())
        except subprocess.TimeoutExpired:
            pass

        if cancel.requested:
            stop_reason = "cancelled"
            break
        if elapsed() >= active_seconds:
            stop_reason = "deadline"
            break
        # A wall-clock jump against the monotonic clock (suspend/resume) is also a reason to
        # look at power right away, not only on the regular schedule.
        drift = (wall() - start_wall) - (monotonic() - start_mono)
        jumped = drift - last_drift > max(tick_seconds * 5, 5.0)
        last_drift = drift
        if monotonic() >= next_power or jumped:
            next_power = monotonic() + power_poll_seconds
            reading = gate()
            if reading.ok:
                unknown_streak = 0
            elif reading.ac is False:
                stop_reason = "power_loss"
                break
            elif reading.lid_open is False:
                stop_reason = "lid_closed"
                break
            else:
                unknown_streak += 1
                if unknown_streak >= UNKNOWN_READINGS_BEFORE_STOP:
                    stop_reason = "power_unknown"
                    break

    # Stop new work now: SIGTERM the owned child, give it a real grace measured from this moment,
    # then SIGKILL. While awake the grace is trimmed so active + grace never exceeds the envelope.
    # After a suspend or clock jump the historical wall clock may already be past the envelope;
    # no program can enforce that retroactively, so the cleanup still gets its full grace from
    # detection. A slow power probe advances both clocks and must not count as a clock jump.
    _terminate(proc)
    detected = elapsed()
    clock_drift = (wall() - start_wall) - (monotonic() - start_mono)
    clock_jump = clock_drift > max(tick_seconds * 5, 5.0)
    grace = grace_seconds if clock_jump else max(0.0, min(grace_seconds, active_seconds + grace_seconds - detected))
    grace_start_mono = monotonic()
    grace_start_wall = wall()
    killed = False
    while True:
        remaining = grace - max(monotonic() - grace_start_mono, wall() - grace_start_wall)
        if remaining <= 0:
            break
        try:
            code = proc.wait(timeout=min(tick_seconds, remaining))
            return Outcome(code, stop_reason, False, elapsed(), clock_jump)
        except subprocess.TimeoutExpired:
            continue
    _kill(proc)
    killed = True
    try:
        code = proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        code = None
    return Outcome(code, stop_reason, killed, elapsed(), clock_jump)


# ---------------------------------------------------------------------------
# Child report classification
# ---------------------------------------------------------------------------


def read_log_tail(path: str, limit: int = LOG_TAIL_BYTES) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return ""
    try:
        size = os.fstat(fd).st_size
        os.lseek(fd, max(0, size - limit), os.SEEK_SET)
        return os.read(fd, limit).decode("utf-8", "replace")
    finally:
        os.close(fd)


def parse_child_report(text: str) -> Optional[Dict[str, Any]]:
    """The child's final summary, or None when it is missing, malformed or followed by noise.

    The refresh command prints one JSON object last: indented (a top-level ``{`` line) or, if a
    future version compacts it, a single line. The object must run to the end of the output, so
    anything printed after it makes the report unverifiable rather than guessed at.
    """
    stripped = text.rstrip()
    if not stripped:
        return None
    candidates: List[str] = []
    last_line = stripped.rsplit("\n", 1)[-1]
    if last_line.startswith("{") and last_line.endswith("}"):
        candidates.append(last_line)
    start = stripped.rfind("\n{\n")
    if start >= 0:
        candidates.append(stripped[start + 1 :])
    elif stripped.startswith("{\n"):
        candidates.append(stripped)
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def safe_reason(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and SAFE_REASON.match(value) else None


def classify_child(
    exit_code: Optional[int], report: Optional[Dict[str, Any]], stop_reason: Optional[str]
) -> Tuple[str, Optional[str]]:
    """Map the child's outcome to a wrapper state and a safe reason code.

    Fails closed: ``complete`` needs exit 0 *and* a valid report saying ``complete``. A missing,
    malformed or contradictory report is a failure, never an inferred success.
    """
    if stop_reason is not None:
        return "interrupted", stop_reason
    if exit_code == 130:
        return "interrupted", "interrupted"
    if exit_code == 6:
        return "busy", "lock_unavailable"
    if report is None:
        if exit_code is None:
            return "failed", "no_exit_status"
        return "failed", "report_unverified" if exit_code in (0, 1) else "exit_{}".format(exit_code)
    status = report.get("status")
    reason = safe_reason(report.get("reason"))
    if exit_code == 0 and status == "complete":
        return "complete", reason
    if exit_code == 0 and status == "skipped":
        cadence_text = json.dumps(report.get("cadence", {}))
        if "operator_review_required" in cadence_text or reason == "operator_review_required":
            return "operator_review_required", "operator_review_required"
        return "not_due", reason or "not_due"
    if exit_code == 1 and status == "partial":
        return "partial", reason or "partial"
    if exit_code == 1 and status == "failed":
        return "failed", reason or "failed"
    if exit_code in (0, 1):
        return "failed", "report_mismatch"
    return "failed", reason or "exit_{}".format(exit_code if exit_code is not None else "unknown")


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


LOG_SUFFIXES = (".log", ".err.log")


def _log_path(state_dir: str, base: str, suffix: str = ".log") -> str:
    return os.path.join(state_dir, base + suffix)


def _move_logs(state_dir: str, src: str, dst: str) -> None:
    """Move a stdout/stderr log pair to another base name (replacing it), refusing symlinks."""
    for suffix in LOG_SUFFIXES:
        source = _log_path(state_dir, src, suffix)
        target = _log_path(state_dir, dst, suffix)
        _check_target_is_not_symlink(source)
        _check_target_is_not_symlink(target)
        if os.path.lexists(source):
            os.replace(source, target)


def _file_attempt_logs(state_dir: str) -> None:
    """Keep the newest two real attempts' logs: the older one steps aside, running becomes newest."""
    _move_logs(state_dir, ATTEMPT_LOG, PREVIOUS_ATTEMPT_LOG)
    _move_logs(state_dir, RUNNING_LOG, ATTEMPT_LOG)


def _recover_unfinished(state_dir: str, store: "StatusStore") -> None:
    """A wrapper that died mid-run left status 'running' and a running log: file it as an attempt."""
    previous = read_status(state_dir) or {}
    leftover = os.path.lexists(_log_path(state_dir, RUNNING_LOG))
    if previous.get("state") == "running":
        if leftover:
            _file_attempt_logs(state_dir)
        store.write(
            "interrupted",
            durable={
                "last_attempt_at": previous.get("started_at"),
                "last_attempt_finished_at": previous.get("updated_at"),
                "last_outcome": "interrupted",
                "last_reason": "wrapper_exited_without_result",
            },
            reason="wrapper_exited_without_result",
        )
    elif leftover:
        _move_logs(state_dir, RUNNING_LOG, CHECK_LOG)


def state_dir_for(db: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(db)), STATE_DIR_NAME)


def run_once(
    config: Config,
    *,
    measure: Callable[[], PowerReading] = measure_power,
    spawn: Callable[..., "subprocess.Popen[Any]"] = subprocess.Popen,
    command: Optional[List[str]] = None,
    cancel: Optional[CancelFlag] = None,
    install_signal_handlers: bool = True,
    caffeinate_path: Optional[str] = CAFFEINATE,
    supervise_kwargs: Optional[Dict[str, Any]] = None,
    out: Callable[[str], None] = print,
) -> int:
    """One wrapper tick. Returns the process exit code (0 for expected non-runs)."""
    # 1. The database must already exist; nothing below may open or create it.
    if not os.path.isfile(config.db):
        out("cpd-scheduler: database not found; not initializing one: run `ingestion init-db` first")
        directory = os.path.dirname(config.db)
        if os.path.isdir(directory):
            state_dir = ensure_private_dir(state_dir_for(config.db))
            with WrapperLock(state_dir) as lock:
                if lock.acquire():
                    StatusStore(state_dir).write("missing_database")
        return 3

    state_dir = ensure_private_dir(state_dir_for(config.db))
    lock = WrapperLock(state_dir)
    if not lock.acquire():
        out("cpd-scheduler: busy: another wrapper run holds the lock")
        return 0
    store = StatusStore(state_dir)
    flag = cancel or CancelFlag()
    old_handlers: Dict[int, Any] = {}
    child: Optional["subprocess.Popen[Any]"] = None
    helper: Optional["subprocess.Popen[Any]"] = None
    try:
        _recover_unfinished(state_dir, store)

        # 2. Measured power gate, before any source work and without touching source cadence.
        reading = measure()
        if not reading.ok:
            store.write("waiting_for_power", gate=reading.describe(), checked_at=utc_now_iso())
            out("cpd-scheduler: waiting_for_power ({})".format(reading.verdict))
            return 0

        if install_signal_handlers:
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                old_handlers[sig] = signal.signal(sig, flag.request)

        started = utc_now_iso()
        stdout_path = _log_path(state_dir, RUNNING_LOG)
        out_fd = _open_private_file(stdout_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            err_fd = _open_private_file(
                _log_path(state_dir, RUNNING_LOG, ".err.log"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC
            )
        except BaseException:
            os.close(out_fd)
            raise
        argv = command if command is not None else build_child_command(config)
        # Not an attempt yet: the child may turn out to be a not-due check.
        store.write(
            "running",
            started_at=started,
            gate=reading.describe(),
            interval_days=config.interval_days,
        )
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            child = spawn(
                argv,
                cwd=repo_root(),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_fd,
                stderr=err_fd,
                shell=False,
                close_fds=True,
            )
        finally:
            os.close(out_fd)
            os.close(err_fd)

        # Idle-sleep prevention only for the owned child; the measured gate is separate.
        if caffeinate_path and os.path.exists(caffeinate_path):
            with contextlib.suppress(OSError):
                helper = spawn(
                    [caffeinate_path, "-i", "-w", str(child.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    close_fds=True,
                )

        outcome = supervise(
            child,
            gate=measure,
            cancel=flag,
            active_seconds=config.active_seconds,
            **(supervise_kwargs or {}),
        )
        report = parse_child_report(read_log_tail(stdout_path))
        state, reason = classify_child(outcome.exit_code, report, outcome.stop_reason)
        finished = utc_now_iso()
        fields: Dict[str, Any] = {
            "started_at": started,
            "finished_at": finished,
            "child_exit_code": outcome.exit_code,
            "reason": reason,
            "elapsed_seconds": round(outcome.elapsed, 1),
            "child_killed": outcome.killed or None,
            "clock_jump": outcome.clock_jump or None,
            "interval_days": config.interval_days,
        }
        durable: Dict[str, Any] = {}
        if state in ATTEMPT_STATES:
            # A real attempt: keep its logs and outcome across any number of later checks.
            _file_attempt_logs(state_dir)
            durable = {
                "last_attempt_at": started,
                "last_attempt_finished_at": finished,
                "last_outcome": state,
                "last_reason": reason or state,
                "last_exit_code": outcome.exit_code,
            }
            # Only an exit-0, valid, non-skipped complete report advances the success marker.
            if state == "complete":
                durable["last_complete_at"] = finished
        else:
            _move_logs(state_dir, RUNNING_LOG, CHECK_LOG)
        store.write(state, durable=durable, **fields)
        out("cpd-scheduler: {}{}".format(state, " ({})".format(reason) if reason else ""))
        if state in ("complete", "not_due", "operator_review_required", "busy"):
            return 0
        if state == "partial":
            return 1
        if state == "interrupted":
            return 130
        return 2
    except SchedulerError as error:
        out("cpd-scheduler: error: {}".format(error))
        return 3
    finally:
        # Never leave an owned child (or its sleep helper) behind, whatever happened above.
        for proc in (child, helper):
            if proc is not None and proc.poll() is None:
                _terminate(proc)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    _kill(proc)
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
        lock.release()


# ---------------------------------------------------------------------------
# launchd management
# ---------------------------------------------------------------------------


def _launchctl(args: Sequence[str], runner: Runner) -> "subprocess.CompletedProcess[str]":
    return runner(
        [LAUNCHCTL] + list(args),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        timeout=30,
        check=False,
    )


def read_plist(path: str) -> Optional[Dict[str, Any]]:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SchedulerError("{} is not a plain file (symlink refused)".format(LABEL + ".plist"))
    try:
        with open(path, "rb") as handle:
            data = plistlib.load(handle)
    except Exception as error:  # plistlib raises several types
        raise SchedulerError("existing plist is unreadable; not overwriting: {}".format(error))
    return data if isinstance(data, dict) else {}


def plist_is_ours(data: Optional[Dict[str, Any]]) -> bool:
    """Our job: the exact label and ProgramArguments that run this very script."""
    if not data or data.get("Label") != LABEL:
        return False
    args = data.get("ProgramArguments")
    return isinstance(args, list) and len(args) >= 5 and args[3] == script_path() and args[4] == "run"


def write_plist(path: str, data: Dict[str, Any]) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    _check_target_is_not_symlink(path)
    tmp = os.path.join(directory, ".{}.{}.tmp".format(LABEL, secrets.token_hex(6)))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            plistlib.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def plist_db(data: Optional[Dict[str, Any]]) -> Optional[str]:
    """The database path an installed (owned) plist runs against, from its ProgramArguments."""
    args = data.get("ProgramArguments") if data else None
    if isinstance(args, list) and "--db" in args:
        index = args.index("--db")
        if index + 1 < len(args) and isinstance(args[index + 1], str):
            return args[index + 1]
    return None


@contextlib.contextmanager
def _transition_lock(dbs: Sequence[Optional[str]]) -> Iterator[None]:
    """Hold the wrapper lock(s) of the job's database(s) while the job is being changed.

    A scheduled run holds this lock for its whole life, so refusing here means a reinstall or
    uninstall can never bootout a launchd job in the middle of a collection (launchd would kill the
    wrapper and its child), and no new tick can start between unloading and replacing the job.
    """
    held: List[WrapperLock] = []
    try:
        for db in dict.fromkeys(d for d in dbs if d):
            directory = state_dir_for(db)
            if not os.path.isdir(directory):
                continue  # no private state yet: no wrapper has ever run here
            lock = WrapperLock(ensure_private_dir(directory))
            if not lock.acquire():
                raise SchedulerError(
                    "a scheduled run is in progress; not changing the job now. "
                    "Wait for it to finish (see `status`) and try again"
                )
            held.append(lock)
        yield
    finally:
        for lock in held:
            lock.release()


def _bootout(runner: Runner) -> str:
    """Unload exactly this label. Only a verified already-unloaded service is tolerated."""
    result = _launchctl(["bootout", launchd_target()], runner)
    if result.returncode == 0:
        return "unloaded"
    probe = _launchctl(["print", launchd_target()], runner)
    if result.returncode in (3, 113) and probe.returncode != 0:
        return "already_unloaded"
    raise SchedulerError(
        "launchctl bootout failed (exit {}) and the job still looks loaded: {}".format(
            result.returncode, (result.stderr or "").strip()[:200]
        )
    )


def install(
    config: Config,
    *,
    runner: Runner = subprocess.run,
    home: Optional[str] = None,
    out: Callable[[str], None] = print,
) -> int:
    if sys.platform != "darwin" and runner is subprocess.run:
        raise SchedulerError("the launchd scheduler is macOS only")
    if not os.path.isfile(config.db):
        raise SchedulerError("database not found; refusing to install a job that cannot run")
    path = plist_path(home)
    existing = read_plist(path)
    if existing is not None and not plist_is_ours(existing):
        raise SchedulerError(
            "a different job already uses {}; not overwriting it".format(LABEL + ".plist")
        )
    ensure_private_dir(state_dir_for(config.db))
    with _transition_lock([config.db, plist_db(existing)]):
        if existing is not None:
            # Our own earlier install: unload exactly that service before replacing it.
            _bootout(runner)
        write_plist(path, build_plist(config))
    result = _launchctl(["bootstrap", launchd_domain(), path], runner)
    if result.returncode != 0:
        if existing is None:
            with contextlib.suppress(OSError):
                os.unlink(path)
        raise SchedulerError(
            "launchctl bootstrap failed (exit {}): {}".format(
                result.returncode, (result.stderr or "").strip()[:200]
            )
        )
    out("installed {} (runs at load, then every {} s while you are logged in)".format(
        LABEL, START_INTERVAL_SECONDS
    ))
    out("it only runs on AC power with the lid open, and only while this Mac is awake and logged in")
    return 0


def uninstall(
    *,
    runner: Runner = subprocess.run,
    home: Optional[str] = None,
    out: Callable[[str], None] = print,
) -> int:
    path = plist_path(home)
    existing = read_plist(path)
    if existing is not None and not plist_is_ours(existing):
        raise SchedulerError(
            "{} belongs to a different job; not touching it".format(LABEL + ".plist")
        )
    with _transition_lock([plist_db(existing)]):
        _bootout(runner)  # raises (plist kept) unless unloaded or verified already unloaded
        if existing is not None:
            os.unlink(path)
    out("uninstalled {} (private status and logs were left in place)".format(LABEL))
    return 0


def collect_status(
    config: Optional[Config],
    *,
    runner: Runner = subprocess.run,
    home: Optional[str] = None,
) -> Dict[str, Any]:
    path = plist_path(home)
    info: Dict[str, Any] = {"label": LABEL, "installed": False, "loaded": None, "owned": None}
    try:
        data = read_plist(path)
    except SchedulerError as error:
        info["plist_error"] = str(error)
        data = None
    if data is not None:
        info["installed"] = True
        info["owned"] = plist_is_ours(data)
        info["start_interval"] = data.get("StartInterval")
        info["keep_alive"] = "KeepAlive" in data
    try:
        printed = _launchctl(["print", launchd_target()], runner)
        info["loaded"] = printed.returncode == 0
    except (OSError, subprocess.SubprocessError):
        info["loaded"] = None
    if config is not None and os.path.isdir(state_dir_for(config.db)):
        state_dir = state_dir_for(config.db)
        status = read_status(state_dir)
        locked = is_locked(state_dir) if os.path.exists(os.path.join(state_dir, LOCK_FILE)) else False
        if status is not None:
            if status.get("state") == "running" and not locked:
                status = dict(status, state="interrupted", reason="wrapper_exited_without_result")
            if locked:
                status = dict(status, busy=True)
        info["run"] = status
        info["wrapper_busy"] = locked
    return info


def format_status(info: Dict[str, Any]) -> List[str]:
    lines = [
        "job: {} installed={} loaded={}".format(info["label"], info["installed"], info["loaded"]),
    ]
    if info.get("installed") and info.get("owned") is False:
        lines.append("warning: the plist at that label is not this script's job")
    run = info.get("run")
    if run is None:
        lines.append("run: no wrapper run recorded yet")
    else:
        lines.append(
            "run: state={} reason={} updated={}".format(
                run.get("state"), run.get("reason") or "-", run.get("updated_at") or "-"
            )
        )
        if run.get("last_outcome"):
            lines.append(
                "  last attempt: {} ({}) exit={} started {} finished {}".format(
                    run["last_outcome"],
                    run.get("last_reason") or "-",
                    run.get("last_exit_code"),
                    run.get("last_attempt_at") or "-",
                    run.get("last_attempt_finished_at") or "-",
                )
            )
        if run.get("last_complete_at"):
            lines.append("  last complete: {}".format(run["last_complete_at"]))
        if run.get("gate"):
            lines.append("  gate: {}".format(run["gate"]))
    if info.get("wrapper_busy"):
        lines.append("busy: a wrapper run is in progress right now")
    lines.append("note: runs only while you are logged in, awake, on AC power with the lid open")
    return lines


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _default_db() -> str:
    return os.environ.get("DATABASE_PATH") or os.path.join(repo_root(), "data", "vehicles.sqlite")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="User-local macOS launchd scheduler for bounded CPD refreshes."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("install", "install and load the user launchd job"),
        ("status", "show job and last wrapper run (read-only)"),
        ("uninstall", "unload and remove this job only"),
        ("run", "one wrapper tick (what launchd runs)"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--db", default=_default_db(), help="SQLite path (must already exist)")
        if name in ("install", "run", "status", "uninstall"):
            p.add_argument("--interval-days", type=int, default=DEFAULT_INTERVAL_DAYS)
            p.add_argument("--max-dates", type=int, default=DEFAULT_MAX_DATES)
            p.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
            p.add_argument("--max-seconds", type=int, default=DEFAULT_MAX_SECONDS)
        if name == "status":
            p.add_argument("--json", action="store_true", help="print machine-readable status")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = validate_config(
            args.db, args.interval_days, args.max_dates, args.max_requests, args.max_seconds
        )
        if args.command == "install":
            return install(config)
        if args.command == "uninstall":
            return uninstall()
        if args.command == "status":
            info = collect_status(config)
            if args.json:
                print(json.dumps(info, indent=2, sort_keys=True))
            else:
                print("\n".join(format_status(info)))
            return 0
        return run_once(config)
    except SchedulerError as error:
        print("cpd-scheduler: error: {}".format(error), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
