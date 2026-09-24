"""Resume is per record-type scope, so two Find My Car traversals can coexist.

The blank traversal (every record type, oldest first) runs for days. A TOW-only pass has to be
able to run beside it and finish, without the blank run's cursor being resurrected, overwritten
or thrown away. Nothing here touches the network; the fabricated pages carry invented
identifiers only, and `PAGE_SIZE` is patched so a two-row fixture is a full page.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.cpd import EXPECTED_HEADERS, import_cpd
from ingestion.cpd import query_signature as cpd_signature
from ingestion.crimes import import_crimes
from ingestion.crimes import query_signature as crime_signature
from ingestion.db import (
    ResumeMismatch,
    connect,
    delete_source_rows,
    find_resumable_run,
    latest_run,
    signature_scope,
)
from ingestion.http_client import Response

FIXTURE_PAGE_SIZE = 2

HEADERS = "".join('<th scope="col">{}</th>'.format(header) for header in EXPECTED_HEADERS)

ROW = """
<tr>
  <td class="recordtype">{record_type}</td>
  <td class="rdnumber"></td>
  <td class="inventorynumber">400000{index}</td>
  <td class="vin">SYNTHVIN0000000000{index}</td>
  <td>TESTPLATE{index}</td>
  <td class="licenseplatestate">IL</td>
  <td class="vehicleyear">2019</td>
  <td class="vehiclemake">TSTM</td>
  <td>GRAY</td>
  <td></td>
  <td class="towdate">{tow_date}</td>
  <td class="towoccurence">{block}05 N EXAMPLE AVE</td>
  <td></td>
</tr>
"""


def row(index, record_type="TOW", tow_date="Jan 5, 2024"):
    return ROW.format(
        index=index, record_type=record_type, tow_date=tow_date, block=2200 + index
    )


def page(rows_html, with_next, total=4, page_number=1):
    items = ['<li class="active"><a href="?page={0}">{0}</a></li>'.format(page_number)]
    if with_next:
        items.append('<li class="next"><a href="?page={}">Next</a></li>'.format(page_number + 1))
    return (
        '<html><body><p>Total Count <span class="badge">{total}</span></p>'
        "<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
        '<ul class="pagination">{items}</ul></body></html>'
    ).format(total=total, headers=HEADERS, rows=rows_html, items="".join(items))


# A blank search returns every record type; a TOW-only search must return TOW rows only.
MIXED_ONE = page(row(1) + row(2, record_type="PVTTOW"), with_next=True, page_number=1)
MIXED_TWO = page(row(3, record_type="STLVEH") + row(4), with_next=False, page_number=2)
TOW_ONE = page(row(5) + row(6), with_next=False, total=2, page_number=1)
TOW_LONG_ONE = page(row(5) + row(6), with_next=True, total=4, page_number=1)
TOW_LONG_TWO = page(row(7) + row(8), with_next=False, total=4, page_number=2)
PVTTOW_ONE = page(
    row(9, record_type="PVTTOW") + row(10, record_type="PVTTOW"),
    with_next=False,
    total=2,
    page_number=1,
)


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


def crime_rows(start_id, count):
    return [
        {
            "id": str(start_id + index),
            "case_number": "ZZ{:07d}".format(start_id + index),
            "date": "2026-01-05T12:00:00.000",
            "block": "022XX N EXAMPLE AVE",
            "description": "AUTOMOBILE",
            "latitude": "41.9200",
            "longitude": "-87.8000",
            "updated_on": "2026-01-06T00:00:00.000",
        }
        for index in range(count)
    ]


class CrimeStubClient(StubClient):
    def get(self, url):
        self.urls.append(url)
        item = self.payloads.pop(0)
        if isinstance(item, BaseException):
            raise item
        return Response(200, json.dumps(item), url)


class ScopeResumeTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("ingestion.cpd.PAGE_SIZE", FIXTURE_PAGE_SIZE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.conn = connect(os.path.join(self.directory, "vehicles.sqlite"))

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def count_events(self):
        return self.conn.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]

    def run_row(self, run_id):
        return self.conn.execute("SELECT * FROM import_runs WHERE id = ?", (run_id,)).fetchone()

    def collect(self, payloads, **kwargs):
        options = {"max_pages": 5, "log": lambda message: None}
        options.update(kwargs)
        return import_cpd(self.conn, StubClient(payloads), **options)

    def start_blank_traversal(self):
        """An unfinished ascending blank traversal, stopped by its page budget."""
        summary = self.collect([MIXED_ONE], max_pages=1, sortdir="ASC")
        self.assertEqual(summary["reason"], "budget_reached")
        return summary["run_id"]


class ScopeSeparationTests(ScopeResumeTestCase):
    def test_a_typed_pass_starts_its_own_run_and_leaves_the_blank_one_alone(self):
        blank = self.start_blank_traversal()
        before = self.run_row(blank)

        typed = self.collect([TOW_ONE], record_type="TOW", sortdir="DESC")
        self.assertEqual(typed["status"], "complete")
        self.assertNotEqual(typed["run_id"], blank)

        after = self.run_row(blank)
        self.assertEqual(after["status"], "partial")
        self.assertEqual(after["reason"], "budget_reached")
        self.assertEqual(after["cursor"], before["cursor"])
        self.assertEqual(after["pages_committed"], before["pages_committed"])

    def test_the_blank_traversal_resumes_its_own_run_after_a_typed_pass_finished(self):
        blank = self.start_blank_traversal()
        self.collect([TOW_ONE], record_type="TOW", sortdir="DESC")

        resumed = self.collect([MIXED_ONE, MIXED_TWO], sortdir="ASC")
        self.assertEqual(resumed["run_id"], blank)
        self.assertEqual(resumed["status"], "complete")
        # Resumed from the stored cursor: the committed page is replayed, not page 1 of a
        # brand new traversal.
        self.assertEqual(
            json.loads(self.run_row(blank)["cursor"])["committed_page"], 2
        )

    def test_an_unfinished_typed_run_resumes_itself(self):
        first = self.collect([TOW_LONG_ONE], record_type="TOW", sortdir="DESC", max_pages=1)
        self.assertEqual(first["reason"], "budget_reached")
        second = self.collect(
            [TOW_LONG_ONE, TOW_LONG_TWO], record_type="TOW", sortdir="DESC"
        )
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertEqual(second["status"], "complete")

    def test_a_typed_run_is_not_resumed_by_a_run_of_another_type(self):
        first = self.collect([TOW_LONG_ONE], record_type="TOW", sortdir="DESC", max_pages=1)
        other = self.collect([PVTTOW_ONE], record_type="PVTTOW", sortdir="DESC", max_pages=1)
        self.assertNotEqual(other["run_id"], first["run_id"])
        self.assertEqual(self.run_row(first["run_id"])["status"], "partial")

    def test_the_other_direction_of_the_same_scope_is_still_a_mismatch(self):
        self.start_blank_traversal()
        with self.assertRaises(ResumeMismatch):
            self.collect([MIXED_ONE], sortdir="DESC")

    def test_a_completed_run_of_this_scope_starts_a_fresh_one(self):
        finished = self.collect([MIXED_ONE, MIXED_TWO], sortdir="ASC")
        self.assertEqual(finished["status"], "complete")
        again = self.collect([MIXED_ONE, MIXED_TWO], sortdir="ASC")
        self.assertNotEqual(again["run_id"], finished["run_id"])

    def test_an_older_partial_never_resurfaces_behind_this_scopes_completed_run(self):
        self.start_blank_traversal()
        self.collect([MIXED_ONE, MIXED_TWO], sortdir="ASC")  # resumes it and completes it
        self.assertIsNone(find_resumable_run(self.conn, CPD_SOURCE_ID, ""))

    def test_latest_run_of_a_scope_looks_past_newer_runs_of_other_scopes(self):
        blank = self.start_blank_traversal()
        typed = self.collect([TOW_ONE], record_type="TOW", sortdir="DESC")
        # The newest run of any scope is the typed one; the newest broad-scope run is still
        # the unfinished traversal behind it.
        self.assertEqual(latest_run(self.conn, CPD_SOURCE_ID)["id"], typed["run_id"])
        self.assertEqual(latest_run(self.conn, CPD_SOURCE_ID, "")["id"], blank)
        self.assertEqual(latest_run(self.conn, CPD_SOURCE_ID, "TOW")["id"], typed["run_id"])
        self.assertIsNone(latest_run(self.conn, CPD_SOURCE_ID, "SIRVEH"))


class ResetRetiresEveryScopeTests(ScopeResumeTestCase):
    """A reset deletes every row of the source, so no scope may resume over the hole.

    Before resume was per scope, a reset ended the other traversals by accident: its own new
    run became the source's latest one, so nothing else was ever resumed. Now that each scope
    keeps its own cursor, the runs have to be retired deliberately.
    """

    def test_a_typed_reset_leaves_no_blank_run_resuming_over_deleted_rows(self):
        blank = self.start_blank_traversal()
        self.assertEqual(self.count_events(), 2)

        removed = delete_source_rows(self.conn, CPD_SOURCE_ID)
        self.assertEqual(removed, 2)
        self.collect([TOW_ONE], record_type="TOW", sortdir="DESC", refresh=True)
        self.assertIsNone(find_resumable_run(self.conn, CPD_SOURCE_ID, ""))

        client = StubClient([MIXED_ONE, MIXED_TWO])
        again = import_cpd(self.conn, client, max_pages=5, sortdir="ASC", log=lambda m: None)
        self.assertNotEqual(again["run_id"], blank)
        # Page 1 is requested again, so the rows the reset removed come back rather than
        # staying uncollected behind a cursor that had already passed them.
        self.assertEqual([url.split("page=")[1].split("&")[0] for url in client.urls], ["1", "2"])
        self.assertEqual(self.count_events(), 6)

    def test_a_broad_reset_also_retires_an_unfinished_typed_pass(self):
        typed = self.collect([TOW_LONG_ONE], record_type="TOW", sortdir="DESC", max_pages=1)
        delete_source_rows(self.conn, CPD_SOURCE_ID)
        self.assertIsNone(find_resumable_run(self.conn, CPD_SOURCE_ID, "TOW"))
        resumed = self.collect([TOW_LONG_ONE, TOW_LONG_TWO], record_type="TOW", sortdir="DESC")
        self.assertNotEqual(resumed["run_id"], typed["run_id"])

    def test_a_run_started_after_the_reset_resumes_as_usual(self):
        delete_source_rows(self.conn, CPD_SOURCE_ID)
        started = self.collect([TOW_LONG_ONE], record_type="TOW", sortdir="DESC", max_pages=1)
        self.assertEqual(
            find_resumable_run(self.conn, CPD_SOURCE_ID, "TOW")["id"], started["run_id"]
        )
        resumed = self.collect([TOW_LONG_ONE, TOW_LONG_TWO], record_type="TOW", sortdir="DESC")
        self.assertEqual(resumed["run_id"], started["run_id"])

    def test_one_source_reset_does_not_retire_another_source_run(self):
        crimes = import_crimes(
            self.conn,
            CrimeStubClient([crime_rows(1, 2)]),
            since="2026-01-01",
            page_size=2,
            max_pages=1,
            log=lambda message: None,
        )
        delete_source_rows(self.conn, CPD_SOURCE_ID)
        self.assertEqual(
            find_resumable_run(self.conn, CRIME_SOURCE_ID, "")["id"], crimes["run_id"]
        )


class StoredSignatureTests(ScopeResumeTestCase):
    def test_an_unreadable_stored_signature_fails_visibly(self):
        blank = self.start_blank_traversal()
        self.conn.execute(
            "UPDATE import_runs SET query_signature = ? WHERE id = ?", ("{not json", blank)
        )
        with self.assertRaises(ResumeMismatch):
            find_resumable_run(self.conn, CPD_SOURCE_ID, "")
        with self.assertRaises(ResumeMismatch):
            self.collect([MIXED_ONE], sortdir="ASC")
        # Nothing was collected past the failure, and the run row is untouched.
        self.assertEqual(self.run_row(blank)["pages_committed"], 1)

    def test_a_signature_that_is_json_but_not_an_object_fails_visibly(self):
        blank = self.start_blank_traversal()
        self.conn.execute(
            "UPDATE import_runs SET query_signature = ? WHERE id = ?", ('["TOW"]', blank)
        )
        with self.assertRaises(ResumeMismatch):
            find_resumable_run(self.conn, CPD_SOURCE_ID, "")

    def test_scope_comes_from_the_record_type_and_defaults_to_broad(self):
        self.assertEqual(signature_scope(cpd_signature("TOW", "DESC")), "TOW")
        self.assertEqual(signature_scope(cpd_signature(None, "ASC")), "")
        self.assertEqual(signature_scope(cpd_signature("", "ASC")), "")
        # The crime signature carries no record_type at all, so it is broad scope.
        self.assertEqual(
            signature_scope(crime_signature("2026-01-01", "2026-02-01", 5000)), ""
        )


class CrimeResumeUnchangedTests(ScopeResumeTestCase):
    def test_a_crime_import_still_resumes_its_own_unfinished_run(self):
        first = import_crimes(
            self.conn,
            CrimeStubClient([crime_rows(1, 2)]),
            since="2026-01-01",
            page_size=2,
            max_pages=1,
            log=lambda message: None,
        )
        self.assertEqual(first["reason"], "budget_reached")
        second = import_crimes(
            self.conn,
            CrimeStubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            log=lambda message: None,
        )
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertEqual(second["status"], "complete")

    def test_a_find_my_car_run_never_becomes_a_crime_run_to_resume(self):
        self.start_blank_traversal()
        self.assertIsNone(find_resumable_run(self.conn, CRIME_SOURCE_ID, ""))


if __name__ == "__main__":
    unittest.main()
