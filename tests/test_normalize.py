"""Normalization tests. Every address, case number and identifier here is fabricated."""

import unittest

from ingestion.normalize import (
    ParseError,
    block_key,
    clean_coordinates,
    hundred_block,
    normalize_case_key,
    parse_cpd_date,
    parse_iso_datetime,
    parse_year,
    public_id,
    row_key,
)


class HundredBlockTests(unittest.TestCase):
    def test_precise_street_number_is_reduced_to_a_hundred_block(self):
        self.assertEqual(hundred_block("2205 N NATCHEZ AVE"), "022XX N NATCHEZ AVE")
        self.assertEqual(hundred_block("815 S EXAMPLE AVE"), "008XX S EXAMPLE AVE")
        self.assertEqual(hundred_block("45 W SAMPLE ST"), "000XX W SAMPLE ST")
        self.assertEqual(hundred_block("12345 S FARAWAY AVE"), "123XX S FARAWAY AVE")

    def test_already_masked_official_blocks_are_canonicalized(self):
        self.assertEqual(hundred_block("022XX N NATCHEZ AVE"), "022XX N NATCHEZ AVE")
        self.assertEqual(hundred_block("22XX n natchez ave"), "022XX N NATCHEZ AVE")

    def test_whitespace_and_case_are_normalized(self):
        self.assertEqual(hundred_block("  2205   n   natchez   ave "), "022XX N NATCHEZ AVE")

    def test_address_ranges_use_the_leading_number(self):
        self.assertEqual(hundred_block("2205-09 N NATCHEZ AVE"), "022XX N NATCHEZ AVE")

    def test_unrecognized_addresses_stay_unpublished(self):
        # Without an identifiable house number, publishing the remaining text could expose a
        # precise location, so the record simply has no public block.
        self.assertIsNone(hundred_block("LOWER WACKER"))
        self.assertIsNone(hundred_block(""))
        self.assertIsNone(hundred_block(None))
        self.assertIsNone(hundred_block("2205"))


class BlockKeyTests(unittest.TestCase):
    def test_cpd_and_crime_forms_of_one_block_share_a_key(self):
        self.assertEqual(
            block_key(hundred_block("2205 NORTH NATCHEZ AVENUE")),
            block_key(hundred_block("022XX N NATCHEZ AVE")),
        )

    def test_suffix_and_punctuation_variants_normalize(self):
        self.assertEqual(block_key("008XX S EXAMPLE STREET"), "008XX S EXAMPLE ST")
        self.assertEqual(block_key("008XX S. EXAMPLE ST."), "008XX S EXAMPLE ST")

    def test_different_streets_do_not_collide(self):
        self.assertNotEqual(block_key("008XX S EXAMPLE ST"), block_key("008XX N EXAMPLE ST"))
        self.assertNotEqual(block_key("008XX S EXAMPLE ST"), block_key("009XX S EXAMPLE ST"))

    def test_unusable_text_has_no_key(self):
        self.assertIsNone(block_key("EXAMPLE ST"))
        self.assertIsNone(block_key(None))


class CaseKeyTests(unittest.TestCase):
    def test_only_case_and_surrounding_whitespace_are_normalized(self):
        self.assertEqual(normalize_case_key("  zz1234567 "), "ZZ1234567")
        # Punctuation is preserved: no speculative transformation.
        self.assertNotEqual(normalize_case_key("ZZ-1234567"), normalize_case_key("ZZ1234567"))
        self.assertEqual(normalize_case_key(None), "")


class DateTests(unittest.TestCase):
    def test_socrata_timestamps(self):
        self.assertEqual(
            parse_iso_datetime("2026-09-11T23:34:00.000"),
            ("2026-09-11T23:34:00", "2026-09-11"),
        )
        self.assertEqual(parse_iso_datetime(""), (None, None))
        self.assertEqual(parse_iso_datetime(None), (None, None))

    def test_leap_days(self):
        self.assertEqual(parse_iso_datetime("2024-02-29T00:00:00")[1], "2024-02-29")
        with self.assertRaises(ParseError):
            parse_iso_datetime("2025-02-29T00:00:00")

    def test_unknown_timestamp_shape_fails_loudly(self):
        with self.assertRaises(ParseError):
            parse_iso_datetime("09/11/2026 11:34 PM")

    def test_cpd_tow_dates(self):
        self.assertEqual(parse_cpd_date("Sep 20, 2026"), ("2026-09-20", "2026-09-20"))
        self.assertEqual(parse_cpd_date("January 2, 2003"), ("2003-01-02", "2003-01-02"))

    def test_blank_tow_date_stays_undated(self):
        # Stolen-vehicle rows routinely have no tow date and must never inherit one.
        self.assertEqual(parse_cpd_date(""), (None, None))
        self.assertEqual(parse_cpd_date("   "), (None, None))

    def test_unparseable_tow_date_fails_loudly(self):
        with self.assertRaises(ParseError):
            parse_cpd_date("Smarch 40, 2026")
        with self.assertRaises(ParseError):
            parse_cpd_date("2026-09-20")


class CoordinateTests(unittest.TestCase):
    def test_valid_chicago_coordinates(self):
        self.assertEqual(clean_coordinates("41.88", "-87.63"), (41.88, -87.63))

    def test_invalid_or_out_of_area_coordinates_null_both_values(self):
        for latitude, longitude in [
            (None, None),
            ("", ""),
            ("41.88", None),
            ("abc", "-87.63"),
            (0.0, 0.0),
            (51.5, -0.12),
            (float("nan"), -87.63),
            (float("inf"), -87.63),
        ]:
            self.assertEqual(clean_coordinates(latitude, longitude), (None, None))


class IdentityTests(unittest.TestCase):
    def test_row_key_is_deterministic_and_case_insensitive(self):
        first = row_key(["STLVEH", "zz1234567", "", "SYNTHVIN00000000001", "", "IL", ""])
        second = row_key(["stlveh", "ZZ1234567", "", "synthvin00000000001", "", "il", ""])
        self.assertEqual(first, second)

    def test_row_key_separates_distinct_rows(self):
        first = row_key(["STLVEH", "ZZ1234567", "", "SYNTHVIN00000000001"])
        second = row_key(["STLVEH", "ZZ1234567", "", "SYNTHVIN00000000002"])
        self.assertNotEqual(first, second)

    def test_row_key_does_not_contain_the_source_values(self):
        key = row_key(["STLVEH", "ZZ1234567", "", "SYNTHVIN00000000001"])
        self.assertNotIn("SYNTHVIN", key)
        self.assertNotIn("ZZ1234567", key)

    def test_public_id_is_stable_per_database_and_salt_dependent(self):
        key = row_key(["STLVEH", "ZZ1234567"])
        self.assertEqual(public_id("salt-a", "cpd", key), public_id("salt-a", "cpd", key))
        self.assertNotEqual(public_id("salt-a", "cpd", key), public_id("salt-b", "cpd", key))
        self.assertNotIn(key, public_id("salt-a", "cpd", key))
        self.assertEqual(len(public_id("salt-a", "cpd", key)), 24)


class YearTests(unittest.TestCase):
    def test_vehicle_year_parsing(self):
        self.assertEqual(parse_year("2019"), 2019)
        self.assertIsNone(parse_year(""))
        self.assertIsNone(parse_year("19"))
        self.assertIsNone(parse_year("UNKN"))


if __name__ == "__main__":
    unittest.main()
