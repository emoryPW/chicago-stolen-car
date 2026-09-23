"""Block geocoder tests: local centroids only, unmatched blocks stay unmapped."""

import os
import shutil
import tempfile
import unittest

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.db import EventRecord, connect, ensure_salt, upsert_event
from ingestion.geocode import assign_block_centroids, build_centroids, geocode
from ingestion.normalize import public_id


class GeocodeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.conn = connect(os.path.join(self.directory, "vehicles.sqlite"))
        self.salt = ensure_salt(self.conn)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def add(self, record):
        upsert_event(
            self.conn,
            record,
            public_id(self.salt, record.source_id, record.source_row_key),
            record.source_id == CRIME_SOURCE_ID,
        )

    def crime(self, key, block, latitude, longitude):
        return EventRecord(
            source_id=CRIME_SOURCE_ID,
            source_row_key=key,
            record_type="STLVEH",
            occurred_at="2026-01-01T00:00:00",
            occurred_date="2026-01-01",
            block=block,
            block_key=block,
            latitude=latitude,
            longitude=longitude,
            location_method="source" if latitude is not None else "unmapped",
        )

    def cpd(self, key, block):
        return EventRecord(
            source_id=CPD_SOURCE_ID,
            source_row_key=key,
            record_type="TOW",
            block=block,
            block_key=block,
        )

    def test_centroids_average_official_coordinates_only(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.crime("C2", "022XX N EXAMPLE AVE", 41.92, -87.82))
        self.add(self.crime("C3", "033XX S OTHER ST", None, None))
        self.assertEqual(build_centroids(self.conn), 1)
        row = self.conn.execute("SELECT * FROM block_centroids").fetchone()
        self.assertEqual(row["block_key"], "022XX N EXAMPLE AVE")
        self.assertAlmostEqual(row["latitude"], 41.91)
        self.assertAlmostEqual(row["longitude"], -87.81)
        self.assertEqual(row["sample_count"], 2)

    def test_matching_blocks_are_labelled_as_block_centroids(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        build_centroids(self.conn)
        self.assertEqual(assign_block_centroids(self.conn), 1)
        row = self.conn.execute(
            "SELECT latitude, longitude, location_method FROM events WHERE source_id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()
        self.assertAlmostEqual(row["latitude"], 41.90)
        self.assertEqual(row["location_method"], "block-centroid")

    def test_unmatched_blocks_stay_unmapped(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "099XX W NOWHERE BLVD"))
        summary = geocode(self.conn)
        row = self.conn.execute(
            "SELECT latitude, location_method FROM events WHERE source_id = ?", (CPD_SOURCE_ID,)
        ).fetchone()
        self.assertIsNone(row["latitude"])
        self.assertEqual(row["location_method"], "unmapped")
        self.assertEqual(summary["records_assigned"], 0)
        self.assertEqual(summary["records_unmapped"], 1)
        self.assertEqual(summary["unmatched_blocks"], 1)

    def test_official_coordinates_are_never_overwritten(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.crime("C2", "022XX N EXAMPLE AVE", 41.92, -87.82))
        geocode(self.conn)
        rows = self.conn.execute(
            "SELECT latitude, location_method FROM events WHERE source_id = ? ORDER BY source_row_key",
            (CRIME_SOURCE_ID,),
        ).fetchall()
        self.assertEqual([row["location_method"] for row in rows], ["source", "source"])
        self.assertAlmostEqual(rows[0]["latitude"], 41.90)

    def test_records_without_a_block_are_never_placed(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", None))
        geocode(self.conn)
        row = self.conn.execute(
            "SELECT latitude FROM events WHERE source_id = ?", (CPD_SOURCE_ID,)
        ).fetchone()
        self.assertIsNone(row["latitude"])

    def test_removing_the_supporting_crime_unmaps_the_derived_point(self):
        # A derived position is a cache of the centroid table. When the only official row
        # that supported a block goes away, the map point must go with it rather than
        # lingering as an unsupported dot.
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        self.assertEqual(geocode(self.conn)["records_assigned"], 1)

        self.conn.execute("DELETE FROM events WHERE source_row_key = 'C1'")
        summary = geocode(self.conn)
        self.assertEqual(summary["block_centroids"], 0)
        self.assertEqual(summary["records_invalidated"], 1)
        row = self.conn.execute(
            "SELECT latitude, longitude, location_method FROM events WHERE source_id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()
        self.assertIsNone(row["latitude"])
        self.assertIsNone(row["longitude"])
        self.assertEqual(row["location_method"], "unmapped")

    def test_correcting_the_supporting_crime_moves_support_to_the_new_block(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        geocode(self.conn)

        # The official row is corrected onto a different block.
        self.add(self.crime("C1", "033XX S OTHER ST", 41.83, -87.62))
        summary = geocode(self.conn)
        self.assertEqual(summary["records_invalidated"], 1)
        row = self.conn.execute(
            "SELECT latitude, location_method FROM events WHERE source_id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()
        self.assertIsNone(row["latitude"])
        self.assertEqual(row["location_method"], "unmapped")

    def test_invalidation_never_clears_authoritative_source_coordinates(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.conn.execute("DELETE FROM block_centroids")
        geocode(self.conn)
        row = self.conn.execute(
            "SELECT latitude, location_method FROM events WHERE source_row_key = 'C1'"
        ).fetchone()
        self.assertAlmostEqual(row["latitude"], 41.90)
        self.assertEqual(row["location_method"], "source")

    def test_geocoding_is_repeatable(self):
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        first = geocode(self.conn)
        second = geocode(self.conn)
        self.assertEqual(first["block_centroids"], second["block_centroids"])
        self.assertEqual(second["records_unmapped"], 0)

    def test_a_repeat_pass_rewrites_nothing(self):
        """Already-correct rows are skipped, so a pass costs work only for what changed.

        The collection driver runs a pass per advancing chunk against the whole table, so a
        repeat pass that rewrote every mapped row stalled the traversal behind it.
        """
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        self.assertEqual(geocode(self.conn)["records_assigned"], 1)
        self.assertEqual(geocode(self.conn)["records_assigned"], 0)

        # A newly collected row is still picked up by the very next pass.
        self.add(self.cpd("T2", "022XX N EXAMPLE AVE"))
        self.assertEqual(geocode(self.conn)["records_assigned"], 1)

    def test_a_moved_centroid_still_repositions_an_existing_row(self):
        """The skip guard must not freeze a row onto a stale position."""
        self.add(self.crime("C1", "022XX N EXAMPLE AVE", 41.90, -87.80))
        self.add(self.cpd("T1", "022XX N EXAMPLE AVE"))
        geocode(self.conn)

        # A second official row on the same block shifts that block's centroid.
        self.add(self.crime("C2", "022XX N EXAMPLE AVE", 41.92, -87.82))
        self.assertEqual(geocode(self.conn)["records_assigned"], 1)
        row = self.conn.execute(
            "SELECT latitude, longitude FROM events WHERE source_id = ?",
            (CPD_SOURCE_ID,),
        ).fetchone()
        self.assertAlmostEqual(row["latitude"], 41.91)
        self.assertAlmostEqual(row["longitude"], -87.81)


if __name__ == "__main__":
    unittest.main()
