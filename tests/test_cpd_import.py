"""End-to-end Find My Car collection against fabricated HTML pages.

Also asserts the storage-level privacy rule: once a page has been collected, no VIN, plate,
inventory number or pound address exists anywhere in the events table.
"""

import os
import shutil
import tempfile
import unittest

from ingestion import CPD_SOURCE_ID
from ingestion.cpd import EXPECTED_HEADERS, import_cpd
from ingestion.db import connect
from ingestion.http_client import AccessDenied, Response
from ingestion.normalize import ParseError

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

ROW = """
<tr>
  <td class="recordType">{record_type}</td>
  <td class="rdnumber">{rd}</td>
  <td class="inventorynumber">{inventory}</td>
  <td class="vin">{vin}</td>
  <td>{plate}</td>
  <td class="licenseplatestate">IL</td>
  <td class="vehicleyear">2019</td>
  <td class="vehiclemake">TSTM</td>
  <td>GRAY</td>
  <td></td>
  <td class="towdate">{tow_date}</td>
  <td class="towoccurence">{occurrence}</td>
  <td>{pound}</td>
</tr>
"""

PRIVATE_STRINGS = ("SYNTHVIN", "TESTPLATE", "9000001", "FICTIONAL POUND")


def row(index, record_type="TOW", tow_date="Sep 20, 2026", occurrence=None):
    return ROW.format(
        record_type=record_type,
        rd="ZZ{:07d}".format(index) if record_type == "STLVEH" else "",
        inventory="900000{}".format(index) if record_type == "TOW" else "",
        vin="SYNTHVIN0000000000{}".format(index),
        plate="TESTPLATE{}".format(index),
        tow_date=tow_date,
        occurrence=occurrence or "{}05 N EXAMPLE AVE".format(2200 + index),
        pound="00701 N FICTIONAL POUND" if record_type == "TOW" else "",
    )


def page(rows_html, with_next, total=40):
    pagination = (
        '<ul class="pagination"><li class="next"><a href="?page=2">Next</a></li></ul>'
        if with_next
        else '<ul class="pagination"><li class="active"><a href="?page=9">9</a></li></ul>'
    )
    return (
        '<html><body><p>Total Count <span class="badge">{total}</span></p>'
        '<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>'
        "{pagination}</body></html>"
    ).format(total=total, headers=HEADERS, rows=rows_html, pagination=pagination)


class StubClient:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        item = self.payloads.pop(0)
        if isinstance(item, BaseException):
            raise item
        return Response(200, item, url)


PAGE_ONE = page(row(1) + row(2, record_type="STLVEH", tow_date=""), with_next=True)
PAGE_TWO = page(row(3) + row(4, record_type="PVTTOW"), with_next=False)


class CpdImportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.conn = connect(os.path.join(self.directory, "vehicles.sqlite"))

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def events(self):
        return self.conn.execute(
            "SELECT * FROM events WHERE source_id = ? ORDER BY source_row_key", (CPD_SOURCE_ID,)
        ).fetchall()

    def latest_run(self):
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (CPD_SOURCE_ID,),
        ).fetchone()

    def test_bounded_traversal_commits_each_page(self):
        client = StubClient([PAGE_ONE, PAGE_TWO])
        summary = import_cpd(self.conn, client, max_pages=5, log=lambda message: None)
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["pages_committed"], 2)
        self.assertEqual(summary["observed_total_count"], 40)
        self.assertEqual(len(self.events()), 4)
        self.assertIn("page=1", client.urls[0])
        self.assertIn("page=2", client.urls[1])

    def test_no_vehicle_identifier_or_pound_address_is_stored(self):
        import_cpd(self.conn, StubClient([PAGE_ONE, PAGE_TWO]), max_pages=5, log=lambda m: None)
        stored = []
        for record in self.events():
            for key in record.keys():
                if key == "source_row_key":
                    continue  # private opaque hash, asserted separately
                stored.append(str(record[key]))
        blob = " ".join(stored).upper()
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, blob)
        for record in self.events():
            self.assertNotIn("SYNTHVIN", record["source_row_key"])
            if record["block"] is not None:
                self.assertRegex(record["block"], r"^\d{3}XX ")

    def test_case_numbers_are_private_and_only_for_theft_rows_that_have_one(self):
        import_cpd(self.conn, StubClient([PAGE_ONE, PAGE_TWO]), max_pages=5, log=lambda m: None)
        keys = [row_["case_key"] for row_ in self.conn.execute("SELECT case_key FROM event_case_keys")]
        self.assertEqual(keys, ["ZZ0000002"])

    def test_repeating_a_page_does_not_duplicate_rows(self):
        import_cpd(self.conn, StubClient([PAGE_ONE, PAGE_TWO]), max_pages=5, log=lambda m: None)
        import_cpd(
            self.conn, StubClient([PAGE_ONE, PAGE_TWO]), max_pages=5, refresh=True, log=lambda m: None
        )
        self.assertEqual(len(self.events()), 4)

    def test_budget_stop_is_partial_and_resume_replays_the_last_page(self):
        first = import_cpd(self.conn, StubClient([PAGE_ONE]), max_pages=1, log=lambda m: None)
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["reason"], "budget_reached")
        self.assertEqual(len(self.events()), 2)

        resume_client = StubClient([PAGE_ONE, PAGE_TWO])
        second = import_cpd(self.conn, resume_client, max_pages=5, log=lambda m: None)
        # Offsets shift between requests, so the committed page is deliberately replayed.
        self.assertIn("page=1", resume_client.urls[0])
        self.assertEqual(second["status"], "complete")
        self.assertEqual(len(self.events()), 4)
        self.assertEqual(self.latest_run()["id"], first["run_id"])

    def test_undated_theft_rows_are_preserved(self):
        import_cpd(self.conn, StubClient([PAGE_ONE, PAGE_TWO]), max_pages=5, log=lambda m: None)
        undated = self.conn.execute(
            "SELECT COUNT(*) AS c FROM events WHERE source_id = ? AND occurred_date IS NULL",
            (CPD_SOURCE_ID,),
        ).fetchone()["c"]
        self.assertEqual(undated, 1)

    def test_changed_page_structure_fails_the_run_loudly(self):
        broken = PAGE_ONE.replace("Tow Block Occurence", "Tow Block Occurrence")
        with self.assertRaises(ParseError):
            import_cpd(self.conn, StubClient([broken]), max_pages=5, log=lambda m: None)
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")
        self.assertEqual(len(self.events()), 0)

    def test_a_total_count_with_no_rows_is_a_failure_not_an_empty_success(self):
        with self.assertRaises(ParseError):
            import_cpd(
                self.conn, StubClient([page("", with_next=False, total=40)]), max_pages=5, log=lambda m: None
            )
        self.assertEqual(self.latest_run()["status"], "failed")

    def test_an_empty_result_set_completes_without_rows(self):
        summary = import_cpd(
            self.conn, StubClient([page("", with_next=False, total=0)]), max_pages=5, log=lambda m: None
        )
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(len(self.events()), 0)

    def test_access_refusal_marks_the_source_unavailable(self):
        with self.assertRaises(AccessDenied):
            import_cpd(
                self.conn, StubClient([AccessDenied("simulated 403")]), max_pages=5, log=lambda m: None
            )
        run = self.latest_run()
        self.assertEqual(run["status"], "unavailable")
        self.assertEqual(run["reason"], "access_denied")

    def test_type_filter_is_carried_on_every_request(self):
        client = StubClient([PAGE_ONE, PAGE_TWO])
        import_cpd(self.conn, client, max_pages=5, record_type="STLVEH", log=lambda m: None)
        for url in client.urls:
            self.assertIn("RECORD_TYPE=STLVEH", url)
            self.assertIn("sort=TOW_DATE", url)

    def test_interruption_records_a_partial_run(self):
        state = {"calls": 0}

        def should_stop():
            state["calls"] += 1
            return state["calls"] > 1

        summary = import_cpd(
            self.conn,
            StubClient([PAGE_ONE, PAGE_TWO]),
            max_pages=5,
            should_stop=should_stop,
            log=lambda m: None,
        )
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], "interrupted")
        self.assertEqual(len(self.events()), 2)


if __name__ == "__main__":
    unittest.main()
