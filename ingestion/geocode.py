"""Local block geocoder.

Block centroids are derived only from coordinates already published by the official crime
dataset. Nothing is sent to an external geocoding service, and unmatched blocks stay
unmapped rather than being approximated.
"""

from __future__ import annotations

from typing import Any, Dict

from . import CRIME_SOURCE_ID
from .db import utcnow


def build_centroids(conn) -> int:
    """Rebuilds block centroids from official crime coordinates. Returns the block count."""
    now = utcnow()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM block_centroids")
        conn.execute(
            """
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
            """,
            (now, CRIME_SOURCE_ID),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    row = conn.execute("SELECT COUNT(*) AS c FROM block_centroids").fetchone()
    return int(row["c"])


def assign_block_centroids(conn) -> int:
    """Maps records without their own coordinates to an exact-match block centroid.

    Only the occurrence block is used. Matching is exact on the canonical block key: no fuzzy
    or speculative geocoding, so counts stay correct and unmatched rows remain unmapped.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.execute(
            """
            UPDATE events
               SET latitude = (SELECT c.latitude FROM block_centroids c WHERE c.block_key = events.block_key),
                   longitude = (SELECT c.longitude FROM block_centroids c WHERE c.block_key = events.block_key),
                   location_method = 'block-centroid'
             WHERE location_method <> 'source'
               AND block_key IS NOT NULL
               AND EXISTS (SELECT 1 FROM block_centroids c WHERE c.block_key = events.block_key)
            """
        )
        conn.execute("COMMIT")
        return cursor.rowcount or 0
    except Exception:
        conn.execute("ROLLBACK")
        raise


def geocode(conn) -> Dict[str, Any]:
    """Runs both stages and reports coverage, including what stayed unmapped."""
    centroids = build_centroids(conn)
    assigned = assign_block_centroids(conn)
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
        "records_unmapped": int(unmapped),
        "unmatched_blocks": int(unmatched_blocks),
    }
