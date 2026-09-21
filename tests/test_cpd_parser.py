"""Find My Car parser and page-validation tests.

The fixture reproduces the verified page structure (column order, class names, Total Count
badge, `ul.pagination` with an active item and a next item) with entirely fabricated vehicle
data. No real VIN, plate, case number or address from the live source appears here.

Pages here hold two rows rather than twenty, so the fixtures stay readable. Validation
compares row counts against the real page size, so these scenarios patch `PAGE_SIZE` to match
the fixture instead of feeding the validator a page that could not exist upstream.
"""

import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID
from ingestion.cpd import (
    EXPECTED_HEADERS,
    build_url,
    href_page,
    normalize_sortdir,
    parse_results,
    parse_total_count,
    query_signature,
    safe_record_type,
    TransientSourceFault,
    to_record,
    validate_page,
)
from ingestion.normalize import ParseError

FIXTURE_PAGE_SIZE = 2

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


def pagination(page_number, with_next, next_href=None, next_classes="next"):
    """Matches the saved structure: ul.pagination, li.active for this page, li.next beyond it."""
    items = ['<li class="active"><a href="?page={}">{}</a></li>'.format(page_number, page_number)]
    if with_next:
        href = next_href if next_href is not None else "?page={}".format(page_number + 1)
        anchor = '<a href="{}">Next</a>'.format(href) if href else "<a>Next</a>"
        items.append('<li class="{}">{}</li>'.format(next_classes, anchor))
    return '<ul class="pagination pull-right">{}</ul>'.format("".join(items))


def page(rows, total="4", with_next=True, page_number=1, badge_label="Total Count", **kwargs):
    body = "".join(ROW_TEMPLATE.format(**row) for row in rows)
    badge = (
        "<p>{} <span class=\"badge\">{}</span></p>".format(badge_label, total)
        if total is not None
        else ""
    )
    return """<!DOCTYPE html><html><body>{badge}
      <div id="grid" class="search-results">
      <table class="table"><thead><tr class="column-header">{headers}</tr></thead>
      <tbody>{body}</tbody></table>{pagination}</div></body></html>""".format(
        badge=badge,
        headers=HEADER_CELLS,
        body=body,
        pagination=pagination(page_number, with_next, **kwargs),
    )


class ParseResultsTests(unittest.TestCase):
    def test_parses_total_count_rows_and_next_link(self):
        parsed = parse_results(page(SYNTHETIC_ROWS))
        self.assertEqual(parsed.total_count, 4)
        self.assertEqual(len(parsed.rows), 4)
        self.assertTrue(parsed.has_next)
        self.assertEqual(parsed.next_page, 2)
        self.assertEqual(parsed.active_page, 1)
        self.assertEqual(parsed.rows[0]["record_type"], "TOW")
        self.assertEqual(parsed.rows[1]["tow_date"], "")
        self.assertEqual(parsed.rows[0]["pound_location"], "00701 N FICTIONAL POUND")

    def test_last_page_has_no_next_link(self):
        parsed = parse_results(page(SYNTHETIC_ROWS, with_next=False))
        self.assertFalse(parsed.has_next)
        self.assertIsNone(parsed.next_page)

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


class TotalCountBadgeTests(unittest.TestCase):
    """The advertised count comes from the Total Count badge, or not at all."""

    def test_an_unrelated_badge_before_the_count_is_not_mistaken_for_it(self):
        html = page(SYNTHETIC_ROWS, total="40").replace(
            "<body>", '<body><p>Alerts <span class="badge">7</span></p>'
        )
        self.assertEqual(parse_results(html).total_count, 40)

    def test_an_adjacent_unlabelled_badge_is_neither_read_nor_confused_with_the_label(self):
        # No text at all between the two badges: the label still belongs to the second one.
        html = '<span class="badge">99</span>' + page(SYNTHETIC_ROWS, total="40")
        self.assertEqual(parse_results(html).total_count, 40)

    def test_only_the_verified_label_before_badge_layout_is_read(self):
        # A label placed after the badge is an unverified layout: no count is read, which
        # surfaces as a missing total rather than as a guess bound to the wrong badge.
        html = page(SYNTHETIC_ROWS, total="40").replace(
            '<p>Total Count <span class="badge">40</span></p>',
            '<p><span class="badge">40</span> Total Count</p>',
        )
        self.assertIsNone(parse_results(html).total_count)

    def test_thousands_separators_and_a_colon_are_read(self):
        html = page(SYNTHETIC_ROWS, total="557,352", badge_label="Total Count:")
        self.assertEqual(parse_results(html).total_count, 557352)

    def test_a_missing_total_is_not_zero(self):
        parsed = parse_results(page(SYNTHETIC_ROWS, total=None))
        self.assertIsNone(parsed.total_count)

    def test_a_badge_with_no_number_is_never_salvaged_with_digit_stripping(self):
        for value in ("-5", "", "about 40", "4.5", "4 of 40", "40 records"):
            with self.assertRaises(ParseError):
                parse_results(page(SYNTHETIC_ROWS, total=value))

    def test_two_different_total_counts_are_ambiguous(self):
        html = page(SYNTHETIC_ROWS, total="40").replace(
            "<body>", '<body><p>Total Count <span class="badge">41</span></p>'
        )
        with self.assertRaises(ParseError):
            parse_results(html)

    def test_parse_total_count_rejects_negative_and_decorated_values(self):
        self.assertEqual(parse_total_count(" 1,234 "), 1234)
        self.assertEqual(parse_total_count("0"), 0)
        for value in ("-1", "1,23", "12,3456", None, "n/a"):
            with self.assertRaises(ParseError):
                parse_total_count(value)


class TableClosureTests(unittest.TestCase):
    """A truncated response is a failure, never an empty page of results."""

    def test_a_missing_table_body_fails_loudly(self):
        html = page([], total="0", with_next=False).replace("<tbody></tbody>", "")
        with self.assertRaises(ParseError):
            parse_results(html)

    def test_an_unclosed_table_body_fails_loudly(self):
        html = page(SYNTHETIC_ROWS).replace("</tbody></table>", "")
        with self.assertRaises(ParseError):
            parse_results(html)

    def test_a_response_cut_off_mid_row_fails_loudly(self):
        full = page(SYNTHETIC_ROWS)
        truncated = full[: full.index('<td class="towdate">Sep 20, 2026</td>')]
        with self.assertRaises(ParseError):
            parse_results(truncated)

    def test_an_unclosed_table_fails_loudly(self):
        html = page(SYNTHETIC_ROWS).replace("</table>", "")
        with self.assertRaises(ParseError):
            parse_results(html)


class RecordTypeCellTests(unittest.TestCase):
    """Unknown codes are preserved; text that is not a code at all is refused."""

    def test_an_unsafe_record_type_cell_fails_loudly(self):
        for value in ("", "STOLEN VEHICLE REPORT", "TOW STLVEH", "tow;drop", "A" * 17):
            rows = [dict(SYNTHETIC_ROWS[0], record_type=value)]
            with self.assertRaises(ParseError):
                parse_results(page(rows, total="1", with_next=False))

    def test_lowercase_and_unknown_codes_stay_valid(self):
        self.assertEqual(safe_record_type(" stlveh "), "STLVEH")
        self.assertEqual(safe_record_type("FRGNREC"), "FRGNREC")
        self.assertEqual(safe_record_type("NEWCODE"), "NEWCODE")


class PaginationEvidenceTests(unittest.TestCase):
    def test_next_link_target_is_read_but_never_followed(self):
        self.assertEqual(href_page("?page=2"), 2)
        self.assertEqual(href_page("/FindMyCar/Vehicle/Results?RECORD_TYPE=TOW&page=17"), 17)
        for href in ("", "#", "?page=0", "?page=two", "?page=1&page=2", "/Results"):
            self.assertIsNone(href_page(href))

    def test_a_disabled_next_item_is_not_a_next_page(self):
        parsed = parse_results(
            page(SYNTHETIC_ROWS, with_next=True, next_href="#", next_classes="next disabled")
        )
        self.assertFalse(parsed.has_next)

    def test_a_next_item_without_a_target_fails_loudly(self):
        with self.assertRaises(ParseError):
            parse_results(page(SYNTHETIC_ROWS, with_next=True, next_href=""))

    def test_a_next_item_that_is_not_a_page_number_fails_loudly(self):
        with self.assertRaises(ParseError):
            parse_results(page(SYNTHETIC_ROWS, with_next=True, next_href="?page=next"))


class ValidatePageTests(unittest.TestCase):
    """Context checks: the page asked for, the type asked for, and honest end-of-results."""

    def setUp(self):
        patcher = mock.patch("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.two_rows = SYNTHETIC_ROWS[:2]

    def test_a_full_first_page_with_a_next_link_is_valid(self):
        parsed = parse_results(page(self.two_rows, total="4", with_next=True, page_number=1))
        validate_page(parsed, 1)

    def test_a_final_page_without_a_next_link_is_valid(self):
        parsed = parse_results(page(self.two_rows, total="4", with_next=False, page_number=2))
        validate_page(parsed, 2)

    def test_a_short_final_page_is_valid(self):
        parsed = parse_results(page(self.two_rows[:1], total="3", with_next=False, page_number=2))
        validate_page(parsed, 2)

    def test_a_zero_result_page_is_valid(self):
        parsed = parse_results(page([], total="0", with_next=False, page_number=1))
        validate_page(parsed, 1)

    def test_a_missing_total_is_rejected_when_required(self):
        parsed = parse_results(page(self.two_rows, total=None, with_next=True))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)
        validate_page(parsed, 1, require_total=False)

    def test_no_rows_while_the_count_still_covers_the_offset_cannot_complete(self):
        first = parse_results(page([], total="4", with_next=False, page_number=1))
        with self.assertRaises(ParseError):
            validate_page(first, 1)
        # Same contradiction several pages in: the count still reaches past this offset.
        later = parse_results(page([], total="9", with_next=False, page_number=4))
        with self.assertRaises(ParseError):
            validate_page(later, 4)

    def test_no_rows_once_the_count_no_longer_reaches_the_offset_is_the_end(self):
        parsed = parse_results(page([], total="4", with_next=False, page_number=3))
        validate_page(parsed, 3)

    def test_rows_beyond_the_advertised_count_contradict_the_same_response(self):
        # A row arriving under a zero count is a contradiction, not a record to keep.
        parsed = parse_results(page(self.two_rows[:1], total="0", with_next=False))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)
        # Same contradiction later in the traversal: page 3 starts past the advertised count.
        later = parse_results(page(self.two_rows, total="5", with_next=False, page_number=3))
        with self.assertRaises(ParseError):
            validate_page(later, 3)

    def test_a_next_link_offered_where_the_count_ends_contradicts_the_same_response(self):
        parsed = parse_results(page(self.two_rows, total="2", with_next=True, page_number=1))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)

    def test_a_missing_next_link_with_more_advertised_rows_is_a_schema_failure(self):
        parsed = parse_results(page(self.two_rows, total="40", with_next=False, page_number=1))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)

    def test_a_next_link_must_lead_to_the_following_page(self):
        parsed = parse_results(page(self.two_rows, total="40", with_next=True, next_href="?page=5"))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)

    def test_a_short_page_that_still_offers_a_next_page_is_a_schema_failure(self):
        parsed = parse_results(page(self.two_rows[:1], total="40", with_next=True))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)

    def test_an_empty_page_that_still_offers_a_next_page_is_a_schema_failure(self):
        parsed = parse_results(page([], total="0", with_next=True))
        with self.assertRaises(ParseError):
            validate_page(parsed, 1)

    def test_the_returned_page_number_must_match_the_requested_one(self):
        parsed = parse_results(page(self.two_rows, total="40", with_next=True, page_number=1))
        with self.assertRaises(ParseError):
            validate_page(parsed, 3)

    def test_a_filtered_response_must_carry_only_the_requested_type(self):
        mixed = parse_results(page(self.two_rows, total="4", with_next=True))
        with self.assertRaises(ParseError):
            validate_page(mixed, 1, "STLVEH")
        filtered = parse_results(
            page([dict(row, record_type="STLVEH") for row in self.two_rows], total="4")
        )
        validate_page(filtered, 1, "STLVEH")

    def test_a_shifting_advertised_count_is_not_required_to_stay_constant(self):
        # The source is live; each response is judged against its own advertised count.
        first = parse_results(page(self.two_rows, total="40", with_next=True, page_number=1))
        validate_page(first, 1)
        second = parse_results(page(self.two_rows, total="4", with_next=False, page_number=2))
        validate_page(second, 2)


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


class SourceErrorPageTests(unittest.TestCase):
    """The source's own error page is a fault to wait out, not a changed contract.

    Synthetic reproduction of the shape observed on 2026-09-21: HTTP 200, the usual Results
    chrome, no table at all, and the source's "Error: No Results Found" text where the
    results should be. The same offsets returned their rows minutes later.
    """

    ERROR_PAGE = (
        "<html><head><title>Results - Find My Car</title></head><body>"
        "<h2>Results</h2><div>Error: No Results Found</div>"
        "</body></html>"
    )

    def test_source_error_page_is_reported_as_transient(self):
        with self.assertRaises(TransientSourceFault):
            parse_results(self.ERROR_PAGE)

    def test_transient_fault_still_fails_closed_for_older_callers(self):
        # Subclassing ParseError means anything that does not know about the distinction
        # keeps halting rather than treating an unreadable page as zero results.
        self.assertTrue(issubclass(TransientSourceFault, ParseError))
        with self.assertRaises(ParseError):
            parse_results(self.ERROR_PAGE)

    def test_a_genuinely_broken_page_is_not_excused_as_transient(self):
        # No marker, so this stays a plain ParseError and a supervisor stops instead of
        # retrying a real contract change forever.
        with self.assertRaises(ParseError) as caught:
            parse_results("<html><body><p>Site maintenance</p></body></html>")
        self.assertNotIsInstance(caught.exception, TransientSourceFault)


class SortDirectionTests(unittest.TestCase):
    """Traversal order is an explicit, validated part of the request and the run identity."""

    def test_defaults_to_newest_first(self):
        # Unset and blank both mean "not specified" and take the default rather than
        # reaching the source as an empty sort parameter.
        self.assertEqual(normalize_sortdir(None), "DESC")
        self.assertEqual(normalize_sortdir(""), "DESC")
        self.assertIn("sortdir=DESC", build_url(1))

    def test_ascending_is_requested_verbatim(self):
        self.assertIn("sortdir=ASC", build_url(7, "TOW", "ASC"))

    def test_direction_is_case_insensitive_but_not_free_text(self):
        self.assertEqual(normalize_sortdir("asc"), "ASC")
        for bad in ("UP", "ascending", "ASC; DROP", "1"):
            with self.assertRaises(ValueError):
                normalize_sortdir(bad)

    def test_direction_is_part_of_the_run_identity(self):
        # Page N ascending and page N descending are different parts of the archive, so
        # resuming one as the other must be a rejected mismatch, not a silent hole.
        self.assertNotEqual(query_signature("", "ASC"), query_signature("", "DESC"))
        self.assertEqual(query_signature("TOW", "ASC")["sortdir"], "ASC")
        self.assertEqual(query_signature("TOW")["sortdir"], "DESC")


if __name__ == "__main__":
    unittest.main()
