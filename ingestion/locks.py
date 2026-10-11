"""Per-database, per-source advisory lock for collector processes.

Two collectors working the same source in the same database would each recover the other's
live run as "crashed" and then advance one shared cursor, silently skipping pages. A single
exclusive lock per (database, source) makes that impossible without ever touching another
process: a second collector is refused and exits, nothing is killed or signalled.

Lock files live beside the database (the ignored ``data/`` directory), so they are never
committed and hold no source data.
"""

from __future__ import annotations

import errno
import os
import re
from typing import Optional

try:  # pragma: no cover - platform dependent
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl
    fcntl = None  # type: ignore[assignment]

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class LockUnavailable(RuntimeError):
    """Another collector holds this lock, or the platform cannot provide one safely."""

    reason = "lock_unavailable"


def lock_path(db_path: str, name: str) -> str:
    """Lock file for one (database, source) pair, beside the database file."""
    absolute = os.path.abspath(db_path)
    directory = os.path.dirname(absolute)
    return os.path.join(
        directory,
        ".{}.{}.lock".format(os.path.basename(absolute), _SAFE_NAME.sub("-", name)),
    )


class SourceLock:
    """Exclusive non-blocking advisory lock, released on exit.

    Used as a context manager. ``LockUnavailable`` is raised rather than waiting, so an
    operator sees immediately that a collector is already running instead of two jobs
    interleaving writes.
    """

    def __init__(self, db_path: str, name: str):
        self.path = lock_path(db_path, name)
        self.name = name
        self._handle = None  # type: Optional[object]

    def acquire(self) -> "SourceLock":
        if fcntl is None:
            # Explicitly unsupported beats silently unsafe: the target platforms are macOS
            # and Linux, and running unlocked would risk two writers on one cursor.
            raise LockUnavailable(
                "advisory locking is unavailable on this platform; refusing to run a "
                "collector that could overlap another writer"
            )
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        handle = open(self.path, "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            handle.close()
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                raise LockUnavailable(
                    "another collector is already running for source '{}' on this database; "
                    "wait for it to finish rather than starting a second writer".format(self.name)
                )
            raise
        self._handle = handle
        return self

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            # The file itself stays: unlinking it would let a third process create a fresh
            # inode and take a second "exclusive" lock on the same source.
            handle.close()

    def __enter__(self) -> "SourceLock":
        return self.acquire()

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.release()
        return False


WORKFLOW_LOCK_NAME = "workflow"


def source_lock(db_path: str, name: str) -> SourceLock:
    return SourceLock(db_path, name)


def workflow_lock(db_path: str) -> SourceLock:
    """Global workflow gate lock beside the database."""
    return SourceLock(db_path, WORKFLOW_LOCK_NAME)
