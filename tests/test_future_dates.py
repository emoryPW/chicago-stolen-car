"""Future-dated Find My Car tow dates: conversion policy and the repair command.

The real source returns tow dates decades ahead (2032, 2091, 2093). Those dates are used here
as date values only; every other field in these fixtures is invented, and no VIN, plate, case
number or real address appears. No network and no live database are touched.
"""

import os
import shutil
import tempfile
import unittest
from datetime import date

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.cpd import future_date_note, repair_future_dates, to_record
from ingestion.db import EventRecord, connect, ensure_salt, upsert_event
from ingestion.normalize import public_id

TODAY = date(2026, 9, 20)

# The five future-dated reported tow dates observed in real CPD samples, in source display form.
OBSERVED_FUTURE = {
    "TOW": ["Sep 7, 2093", "Jan 1, 2093", "Aug 7, 2032"],
    "PVTTOW": ["Dec 31, 2091", "Dec 31, 2032"],
}


def cpd_row(tow_date, record_type="TOW", **overrides):
    row = {
        "record_type": record_type,
        "rd_number": "",
        "inventory_number": "9000001",
        "vin": "SYNTHVIN00000000001",
        "license_plate": "TEST001",
        "license_plate_state": "IL",
        "vehicle_year": "2019",
        "vehicle_make": "TSTM",
        "top_color": "GRAY",
        "bottom_color": "",
        "tow_date": tow_date,
        "tow_occurrence": "2205 N EXAMPLE AVE",
        "pound_location": "00701 N FICTIONAL POUND",
    }
    row.update(overrides)
    return row


class ConversionTests(unittest.TestCase):
    def test_past_and_blank_dates_are_unchanged_and_undescribed(self):
        dated = to_record(cpd_row("Sep 19, 2026"), TODAY)
        self.assertEqual(dated.occurred_at, "2026-09-19")
        self.assertEqual(dated.occurred_date, "2026-09-19")
        self.assertIsNone(dated.description)

        blank = to_record(cpd_row("", record_type="STLVEH"), TODAY)
        self.assertIsNone(blank.occurred_at)
        self.assertIsNone(blank.occurred_date)
        self.assertIsNone(blank.description)

    def test_todays_chicago_date_is_accepted_as_a_real_event_date(self):
        record = to_record(cpd_row("Sep 20, 2026"), TODAY)
        self.assertEqual(record.occurred_date, "2026-09-20")
        self.assertIsNone(record.description)

    def test_each_observed_future_date_becomes_unverified_and_labelled(self):
        for record_type, dates in OBSERVED_FUTURE.items():
            for display in dates:
                with self.subTest(record_type=record_type, tow_date=display):
                    record = to_record(cpd_row(display, record_type=record_type), TODAY)
                    self.assertIsNone(record.occurred_at)
                    self.assertIsNone(record.occurred_date)
                    # The record is kept, with its type and geography intact.
                    self.assertEqual(record.record_type, record_type)
                    self.assertEqual(record.block, "022XX N EXAMPLE AVE")
                    self.assertIsNotNone(record.description)

    def test_description_states_the_original_iso_date_and_the_exclusion(self):
        record = to_record(cpd_row("Sep 7, 2093"), TODAY)
        self.assertIn("2093-09-07", record.description)
        lowered = record.description.lower()
        self.assertIn("future-dated", lowered)
        self.assertIn("unverified", lowered)
        self.assertIn("date filters", lowered)
        self.assertIn("trends", lowered)
        # No corrected or guessed date is offered anywhere in the text.
        self.assertNotIn("2026", record.description)

    def test_identity_still_hashes_the_original_tow_date(self):
        row = cpd_row("Aug 7, 2032")
        # 2032-08-07 is future on TODAY and past in 2033: the identity must not notice.
        future = to_record(row, TODAY)
        historical = to_record(row, date(2033, 1, 1))
        self.assertEqual(future.source_row_key, historical.source_row_key)
        self.assertEqual(historical.occurred_date, "2032-08-07")
        self.assertIsNone(future.occurred_date)
        # A different tow date is still a different row.
        self.assertNotEqual(
            future.source_row_key, to_record(cpd_row("Dec 31, 2032"), TODAY).source_row_key
        )

    def test_note_is_appended_once_so_reapplying_is_stable(self):
        first = future_date_note("2093-09-07")
        self.assertEqual(future_date_note("2093-09-07", first), first)
        kept = future_date_note("2093-09-07", "PRIOR NOTE")
        self.assertTrue(kept.startswith("PRIOR NOTE"))
        self.assertIn("2093-09-07", kept)
        self.assertEqual(future_date_note("2093-09-07", kept), kept)


class RepairFutureDatesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.path = os.path.join(self.directory, "vehicles.sqlite")
        self.conn = connect(self.path)
        self.salt = ensure_salt(self.conn)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def add(self, source_id, key, occurred_date, **overrides):
        values = {
            "source_id": source_id,
            "source_row_key": key,
            "record_type": "TOW",
            "occurred_at": occurred_date,
            "occurred_date": occurred_date,
            "block": "022XX N EXAMPLE AVE",
            "block_key": "022XX N EXAMPLE AVE",
            "latitude": 41.92,
            "longitude": -87.80,
            "location_method": "block-centroid",
        }
        values.update(overrides)
        record = EventRecord(**values)
        return upsert_event(
            self.conn,
            record,
            public_id(self.salt, record.source_id, record.source_row_key),
            False,
            seen_at="2026-09-20T12:00:00Z",
        )

    def row(self, event_id):
        return self.conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()

    def test_only_future_cpd_rows_are_rewritten_and_everything_else_is_kept(self):
        future_id = self.add(CPD_SOURCE_ID, "future-1", "2093-09-07")
        boundary_id = self.add(CPD_SOURCE_ID, "boundary-1", "2026-09-20")
        past_id = self.add(CPD_SOURCE_ID, "past-1", "2024-01-02")
        blank_id = self.add(CPD_SOURCE_ID, "blank-1", None, record_type="STLVEH")
        crime_id = self.add(CRIME_SOURCE_ID, "9001", "2091-12-31", record_type="STLVEH")
        before = self.row(future_id)

        self.assertEqual(repair_future_dates(self.conn, TODAY), 1)

        after = self.row(future_id)
        self.assertIsNone(after["occurred_at"])
        self.assertIsNone(after["occurred_date"])
        self.assertIn("2093-09-07", after["description"])
        # Identity, provenance, observation times and geography are preserved.
        for column in (
            "id",
            "public_id",
            "source_id",
            "source_row_key",
            "record_type",
            "block",
            "block_key",
            "latitude",
            "longitude",
            "location_method",
            "first_seen_at",
            "last_seen_at",
        ):
            self.assertEqual(after[column], before[column], column)

        self.assertEqual(self.row(boundary_id)["occurred_date"], "2026-09-20")
        self.assertEqual(self.row(past_id)["occurred_date"], "2024-01-02")
        self.assertIsNone(self.row(blank_id)["occurred_date"])
        for event_id in (boundary_id, past_id, blank_id):
            self.assertIsNone(self.row(event_id)["description"])
        # The historical crime importer is out of scope, even for a future-dated row.
        self.assertEqual(self.row(crime_id)["occurred_date"], "2091-12-31")
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"], 5
        )

    def test_all_five_observed_dates_are_repaired_in_one_pass(self):
        for index, iso in enumerate(
            ("2093-09-07", "2093-01-01", "2032-08-07", "2091-12-31", "2032-12-31")
        ):
            self.add(CPD_SOURCE_ID, "future-{}".format(index), iso)
        self.assertEqual(repair_future_dates(self.conn, TODAY), 5)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) AS n FROM events WHERE occurred_date IS NOT NULL"
            ).fetchone()["n"],
            0,
        )

    def test_repair_is_idempotent_and_keeps_a_prior_description(self):
        event_id = self.add(
            CPD_SOURCE_ID, "future-1", "2032-12-31", description="PRIOR NOTE"
        )
        self.assertEqual(repair_future_dates(self.conn, TODAY), 1)
        first = self.row(event_id)["description"]
        self.assertTrue(first.startswith("PRIOR NOTE"))
        self.assertIn("2032-12-31", first)

        # Nothing is left to select, so a second run changes nothing and reports zero.
        self.assertEqual(repair_future_dates(self.conn, TODAY), 0)
        self.assertEqual(self.row(event_id)["description"], first)

    def test_nothing_to_repair_reports_zero(self):
        self.add(CPD_SOURCE_ID, "past-1", "2024-01-02")
        self.assertEqual(repair_future_dates(self.conn, TODAY), 0)


if __name__ == "__main__":
    unittest.main()
