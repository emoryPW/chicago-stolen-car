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
        self.assertEqual(hundred_block("001XX W EXAMPLE PL"), "001XX W EXAMPLE PL")

    def test_official_ten_block_masks_reduce_to_a_hundred_block(self):
        # The published dataset also uses a single-X ten-block mask. It is already redacted;
        # reducing it to the hundred block recovers no digit the source withheld.
        self.assertEqual(hundred_block("0000X W EXAMPLE PL"), "000XX W EXAMPLE PL")
        self.assertEqual(hundred_block("0123X W EXAMPLE PL"), "012XX W EXAMPLE PL")
        self.assertEqual(hundred_block("0100X S SAMPLE AVE"), "010XX S SAMPLE AVE")

    def test_masks_wider_than_a_hundred_block_are_ambiguous(self):
        self.assertIsNone(hundred_block("2XXXX N EXAMPLE ST"))
        self.assertIsNone(hundred_block("XXXXX N EXAMPLE ST"))

    def test_whitespace_and_case_are_normalized(self):
        self.assertEqual(hundred_block("  2205   n   natchez   ave "), "022XX N NATCHEZ AVE")

    def test_same_block_address_ranges_normalize(self):
        self.assertEqual(hundred_block("2205-09 N NATCHEZ AVE"), "022XX N NATCHEZ AVE")
        self.assertEqual(hundred_block("815-17 S EXAMPLE AVE"), "008XX S EXAMPLE AVE")

    def test_cross_hundred_ranges_are_rejected_as_ambiguous(self):
        # 2205-2399 spans two hundred blocks; attributing it to the first would invent a
        # location the source never stated.
        self.assertIsNone(hundred_block("2205-2399 N EXAMPLE ST"))
        self.assertIsNone(hundred_block("815-1200 S EXAMPLE AVE"))

    def test_unrecognized_addresses_stay_unpublished(self):
        # Without an identifiable house number, publishing the remaining text could expose a
        # precise location, so the record simply has no public block.
        self.assertIsNone(hundred_block("LOWER WACKER"))
        self.assertIsNone(hundred_block(""))
        self.assertIsNone(hundred_block(None))
        self.assertIsNone(hundred_block("2205"))

    def test_output_never_carries_the_exact_street_number(self):
        for address, exact in [
            ("2205 N NATCHEZ AVE", "2205"),
            ("2205-09 N NATCHEZ AVE", "2205"),
            ("0123X W EXAMPLE PL", "0123"),
        ]:
            block = hundred_block(address)
            self.assertIsNotNone(block)
            self.assertEqual(block[3:5], "XX")
            self.assertNotIn(exact, block)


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

    def test_block_keys_are_built_from_the_public_hundred_block(self):
        # A ten-block mask and its hundred block must land on one centroid, not two.
        self.assertEqual(
            block_key(hundred_block("0123X W EXAMPLE PL")),
            block_key(hundred_block("012XX W EXAMPLE PL")),
        )
        self.assertEqual(block_key(hundred_block("0000X W EXAMPLE PL")), "000XX W EXAMPLE PL")
        self.assertEqual(block_key("0123X W EXAMPLE PLACE"), "012XX W EXAMPLE PL")


class CaseKeyTests(unittest.TestCase):
    def test_only_case_and_surrounding_whitespace_are_normalized(self):
        self.assertEqual(normalize_case_key("  zz1234567 "), "ZZ1234567")
        # Punctuation is preserved: no speculative transformation.
        self.assertNotEqual(normalize_case_key("ZZ-1234567"), normalize_case_key("ZZ1234567"))
        self.assertEqual(normalize_case_key(None), "")

    def test_internal_whitespace_is_meaningful_and_preserved(self):
        # docs/API.md permits case folding and surrounding whitespace only. Collapsing runs of
        # internal whitespace would merge two case numbers the sources kept apart.
        self.assertEqual(normalize_case_key("  ZZ  1234567  "), "ZZ  1234567")
        self.assertNotEqual(normalize_case_key("ZZ 1234567"), normalize_case_key("ZZ1234567"))
        self.assertNotEqual(normalize_case_key("ZZ  1234567"), normalize_case_key("ZZ 1234567"))
        self.assertEqual(normalize_case_key("\tzz1234567\n"), "ZZ1234567")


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
