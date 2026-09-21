"""Local block geocoder.

Block centroids are derived only from coordinates already published by the official crime
dataset. Nothing is sent to an external geocoding service, and unmatched blocks stay
unmapped rather than being approximated.

Derived positions are treated as a cache of the current centroid table, never as data in
their own right: if the crime rows that supported a block are removed or corrected, the map
points that leaned on them are dropped in the same transaction that rebuilds the centroids.
Coordinates published by the source itself are never touched.
"""

from __future__ import annotations

from typing import Any, Dict

from . import CRIME_SOURCE_ID
from .db import utcnow

_INSERT_CENTROIDS = """
INSERT INTO block_centroids (block_key, block, latitude, longitude, sample_count, updated_at)
SELECT block_key,
       MIN(block),
       AVG(latitude),
       AVG(longitude),
       COUNT(*),
       ?
  FROM events
 WHERE source_id = ?
   AND block_key IS NOT NULL
   AND latitude IS NOT NULL
   AND longitude IS NOT NULL
   AND location_method = 'source'
 GROUP BY block_key
"""

# Only 'block-centroid' rows are cleared: 'source' rows hold the source's own authoritative
# coordinates, and 'unmapped' rows have no coordinates to lose.
_CLEAR_UNSUPPORTED = """
UPDATE events
   SET latitude = NULL, longitude = NULL, location_method = 'unmapped'
 WHERE location_method = 'block-centroid'
   AND (block_key IS NULL
        OR NOT EXISTS (SELECT 1 FROM block_centroids c WHERE c.block_key = events.block_key))
"""

_ASSIGN = """
UPDATE events
   SET latitude = (SELECT c.latitude FROM block_centroids c WHERE c.block_key = events.block_key),
       longitude = (SELECT c.longitude FROM block_centroids c WHERE c.block_key = events.block_key),
       location_method = 'block-centroid'
 WHERE location_method <> 'source'
   AND block_key IS NOT NULL
   AND EXISTS (SELECT 1 FROM block_centroids c WHERE c.block_key = events.block_key)
"""


def _rebuild_centroids(conn) -> int:
    conn.execute("DELETE FROM block_centroids")
    conn.execute(_INSERT_CENTROIDS, (utcnow(), CRIME_SOURCE_ID))
    return int(conn.execute("SELECT COUNT(*) AS c FROM block_centroids").fetchone()["c"])


def _clear_unsupported(conn) -> int:
    return conn.execute(_CLEAR_UNSUPPORTED).rowcount or 0


def _assign(conn) -> int:
    return conn.execute(_ASSIGN).rowcount or 0


def build_centroids(conn) -> int:
    """Rebuilds block centroids from official crime coordinates. Returns the block count."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        count = _rebuild_centroids(conn)
        conn.execute("COMMIT")
        return count
    except Exception:
        conn.execute("ROLLBACK")
        raise


def invalidate_unsupported_locations(conn) -> int:
    """Drops derived positions whose block no longer has a centroid. Returns rows cleared."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        cleared = _clear_unsupported(conn)
        conn.execute("COMMIT")
        return cleared
    except Exception:
        conn.execute("ROLLBACK")
        raise


def assign_block_centroids(conn) -> int:
    """Maps records without their own coordinates to an exact-match block centroid.

    Only the occurrence block is used. Matching is exact on the canonical block key: no fuzzy
    or speculative geocoding, so counts stay correct and unmatched rows remain unmapped.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        assigned = _assign(conn)
        conn.execute("COMMIT")
        return assigned
    except Exception:
        conn.execute("ROLLBACK")
        raise


def geocode(conn) -> Dict[str, Any]:
    """Rebuild, invalidate and reassign in one transaction, then report coverage.

    Doing all three atomically means a reader never sees centroids from one generation next
    to assignments from another, and a failure part-way leaves the previous consistent state.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        centroids = _rebuild_centroids(conn)
        cleared = _clear_unsupported(conn)
        assigned = _assign(conn)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    unmapped = conn.execute(
        "SELECT COUNT(*) AS c FROM events WHERE latitude IS NULL OR longitude IS NULL"
    ).fetchone()["c"]
    unmatched_blocks = conn.execute(
        """
        SELECT COUNT(DISTINCT block_key) AS c
          FROM events
         WHERE block_key IS NOT NULL
           AND (latitude IS NULL OR longitude IS NULL)
        """
    ).fetchone()["c"]
    return {
        "block_centroids": centroids,
        "records_assigned": assigned,
        "records_invalidated": cleared,
        "records_unmapped": int(unmapped),
        "unmatched_blocks": int(unmatched_blocks),
    }
