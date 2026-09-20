"""Find My Car parser tests.

The fixture reproduces the verified page structure (column order, class names, Total Count
badge, pagination) with entirely fabricated vehicle data. No real VIN, plate, case number or
address from the live source appears here.
"""

import unittest

from ingestion import CPD_SOURCE_ID
from ingestion.cpd import EXPECTED_HEADERS, build_url, parse_results, to_record
from ingestion.normalize import ParseError

HEADER_CELLS = "".join(
    '<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS
)

ROW_TEMPLATE = """
<tr class="{row_class}">
  <td class="recordType">{record_type}</td>
  <td class="rdnumber">{rd}</td>
  <td class="inventorynumber">{inventory}</td>
  <td class="vin">{vin}</td>
  <td>{plate}</td>
  <td class="licenseplatestate">{state}</td>
  <td class="vehicleyear">{year}</td>
  <td class="vehiclemake">{make}</td>
  <td>{top}</td>
  <td>{bottom}</td>
  <td class="towdate">{tow_date}</td>
  <td class="towoccurence">{occurrence}</td>
  <td>{pound}</td>
</tr>
"""

SYNTHETIC_ROWS = [
    dict(
        row_class="",
        record_type="TOW",
        rd="",
        inventory="9000001",
        vin="SYNTHVIN00000000001",
        plate="TEST001",
        state="IL",
        year="2019",
        make="TSTM",
        top="GRAY",
        bottom="",
        tow_date="Sep 20, 2026",
        occurrence="2205 N EXAMPLE AVE",
        pound="00701 N FICTIONAL POUND",
    ),
    dict(
        row_class="alternate-row",
        record_type="STLVEH",
        rd="ZZ1234567",
        inventory="",
        vin="SYNTHVIN00000000002",
        plate="TEST002",
        state="IL",
        year="2011",
        make="TSTM",
        top="GRAY",
        bottom="",
        tow_date="",
        occurrence="3319 W 38TH ST",
        pound="",
    ),
    dict(
        row_class="",
        record_type="PVTTOW",
        rd="",
        inventory="",
        vin="",
        plate="TEST003",
        state="IL",
        year="2013",
        make="TSTM",
        top="BLUE",
        bottom="",
        tow_date="Sep 19, 2026",
        occurrence="1224 S SAMPLE AVE",
        pound="",
    ),
    dict(
        row_class="alternate-row",
        record_type="NEWCODE",  # an undocumented future code must be preserved
        rd="",
        inventory="9000002",
        vin="SYNTHVIN00000000003",
        plate="TEST004",
        state="WI",
        year="",
        make="",
        top="",
        bottom="",
        tow_date="",
        occurrence="UNPARSEABLE LOCATION",
        pound="",
    ),
]


def page(rows, total="4", with_next=True):
    body = "".join(ROW_TEMPLATE.format(**row) for row in rows)
    pagination = (
        '<ul class="pagination"><li class="active"><a href="?page=1">1</a></li>'
        '<li class="next"><a href="?page=2">Next</a></li></ul>'
        if with_next
        else '<ul class="pagination"><li class="active"><a href="?page=1">1</a></li></ul>'
    )
    badge = '<p>Total Count <span class="badge">{}</span></p>'.format(total) if total else ""
    return """<!DOCTYPE html><html><body>{badge}
      <div id="grid" class="search-results">
      <table class="table"><thead><tr class="column-header">{headers}</tr></thead>
      <tbody>{body}</tbody></table>{pagination}</div></body></html>""".format(
        badge=badge, headers=HEADER_CELLS, body=body, pagination=pagination
    )


class ParseResultsTests(unittest.TestCase):
    def test_parses_total_count_rows_and_next_link(self):
        parsed = parse_results(page(SYNTHETIC_ROWS))
        self.assertEqual(parsed.total_count, 4)
        self.assertEqual(len(parsed.rows), 4)
        self.assertTrue(parsed.has_next)
        self.assertEqual(parsed.rows[0]["record_type"], "TOW")
        self.assertEqual(parsed.rows[1]["tow_date"], "")
        self.assertEqual(parsed.rows[0]["pound_location"], "00701 N FICTIONAL POUND")

    def test_last_page_has_no_next_link(self):
        parsed = parse_results(page(SYNTHETIC_ROWS, with_next=False))
        self.assertFalse(parsed.has_next)

    def test_empty_result_table_is_the_end_of_traversal(self):
        parsed = parse_results(page([], total="0", with_next=False))
        self.assertEqual(parsed.rows, [])
        self.assertEqual(parsed.total_count, 0)

    def test_missing_table_fails_loudly(self):
        with self.assertRaises(ParseError):
            parse_results("<html><body><p>Site maintenance</p></body></html>")

    def test_changed_columns_fail_loudly(self):
        changed = page(SYNTHETIC_ROWS).replace("Tow Block Occurence", "Tow Block Occurrence")
        with self.assertRaises(ParseError):
            parse_results(changed)

    def test_changed_cell_classes_fail_loudly(self):
        changed = page(SYNTHETIC_ROWS).replace('class="towoccurence"', 'class="towlocation"')
        with self.assertRaises(ParseError):
            parse_results(changed)

    def test_truncated_row_fails_loudly(self):
        broken = page(SYNTHETIC_ROWS).replace(
            '<td class="towoccurence">2205 N EXAMPLE AVE</td>', ""
        )
        with self.assertRaises(ParseError):
            parse_results(broken)


class ToRecordTests(unittest.TestCase):
    def setUp(self):
        self.rows = parse_results(page(SYNTHETIC_ROWS)).rows

    def test_occurrence_address_becomes_a_hundred_block(self):
        record = to_record(self.rows[0])
        self.assertEqual(record.block, "022XX N EXAMPLE AVE")
        self.assertEqual(record.block_key, "022XX N EXAMPLE AVE")

    def test_pound_location_is_never_stored(self):
        record = to_record(self.rows[0])
        stored = " ".join(
            str(value)
            for value in (record.block, record.block_key, record.description, record.vehicle_make)
            if value
        )
        self.assertNotIn("POUND", stored.upper())

    def test_vehicle_identifiers_never_become_public_fields(self):
        record = to_record(self.rows[0])
        public_values = " ".join(
            str(value)
            for value in (
                record.block,
                record.description,
                record.vehicle_make,
                record.vehicle_year,
                record.occurred_at,
            )
            if value is not None
        )
        self.assertNotIn("SYNTHVIN", public_values)
        self.assertNotIn("TEST001", public_values)
        # The identity hash is private and does not contain the raw values either.
        self.assertNotIn("SYNTHVIN", record.source_row_key)

    def test_tow_records_keep_their_date_and_theft_rows_stay_undated(self):
        tow = to_record(self.rows[0])
        theft = to_record(self.rows[1])
        self.assertEqual(tow.occurred_at, "2026-09-20")
        self.assertEqual(tow.occurred_date, "2026-09-20")
        self.assertIsNone(theft.occurred_at)
        self.assertIsNone(theft.occurred_date)

    def test_case_key_is_private_and_only_present_when_the_source_has_one(self):
        self.assertEqual(to_record(self.rows[1]).case_key, "ZZ1234567")
        self.assertIsNone(to_record(self.rows[0]).case_key)

    def test_unknown_record_types_are_preserved(self):
        record = to_record(self.rows[3])
        self.assertEqual(record.record_type, "NEWCODE")

    def test_unparseable_location_stays_unmapped_without_dropping_the_record(self):
        record = to_record(self.rows[3])
        self.assertIsNone(record.block)
        self.assertIsNone(record.block_key)
        self.assertEqual(record.location_method, "unmapped")
        self.assertEqual(record.source_id, CPD_SOURCE_ID)

    def test_identical_rows_share_a_stable_identity(self):
        self.assertEqual(to_record(self.rows[0]).source_row_key, to_record(self.rows[0]).source_row_key)
        self.assertNotEqual(
            to_record(self.rows[0]).source_row_key, to_record(self.rows[1]).source_row_key
        )

    def test_rows_without_any_source_identifier_use_descriptive_fields(self):
        first = dict(SYNTHETIC_ROWS[2], plate="")
        second = dict(SYNTHETIC_ROWS[2], plate="", occurrence="1225 S OTHER AVE")
        rows = parse_results(page([first, second])).rows
        self.assertNotEqual(to_record(rows[0]).source_row_key, to_record(rows[1]).source_row_key)

    def test_missing_record_type_fails_loudly(self):
        row = dict(self.rows[0])
        row["record_type"] = ""
        with self.assertRaises(ParseError):
            to_record(row)

    def test_bad_tow_date_fails_loudly(self):
        row = dict(self.rows[0])
        row["tow_date"] = "Sep 31, 2026"
        with self.assertRaises(ParseError):
            to_record(row)


class BuildUrlTests(unittest.TestCase):
    def test_every_filter_and_sort_is_repeated_on_each_request(self):
        url = build_url(2, "STLVEH")
        self.assertIn("page=2", url)
        self.assertIn("RECORD_TYPE=STLVEH", url)
        self.assertIn("sort=TOW_DATE", url)
        self.assertIn("submit=Results", url)
        self.assertTrue(url.startswith("https://publicsearch2.chicagopolice.org/"))

    def test_blank_search_keeps_all_parameters(self):
        url = build_url(1)
        for name in ("VIN=", "LCS_PLT=", "YEAR=", "MAKE=", "RD_NUM=", "RECORD_TYPE="):
            self.assertIn(name, url)


if __name__ == "__main__":
    unittest.main()
