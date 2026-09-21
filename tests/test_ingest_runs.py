"""Ingestion, checkpoint, replay and failure tests.

No network is used: a stub client replays fabricated payloads, including simulated HTTP
failures. All identifiers, case numbers and addresses are invented.
"""

import json
import os
import shutil
import tempfile
import unittest

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.crimes import build_url, import_crimes, parse_page, to_record
from ingestion.db import (
    EventRecord,
    ResumeMismatch,
    connect,
    delete_source_rows,
    ensure_salt,
    find_resumable_run,
    recover_abandoned_runs,
    upsert_event,
)
from ingestion.http_client import AccessDenied, RequestFailed, Response
from ingestion.normalize import ParseError, public_id


def crime_rows(start_id, count, date="2026-01-05T12:00:00.000", case_prefix="ZZ"):
    return [
        {
            "id": str(start_id + index),
            "case_number": "{}{:07d}".format(case_prefix, start_id + index),
            "date": date,
            "block": "022XX N EXAMPLE AVE",
            "description": "AUTOMOBILE",
            "latitude": "41.9200",
            "longitude": "-87.8000",
            "updated_on": "2026-01-06T00:00:00.000",
        }
        for index in range(count)
    ]


class StubClient:
    """Returns queued payloads; an Exception instance in the queue is raised instead."""

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        if not self.payloads:
            return Response(200, json.dumps([]), url)
        item = self.payloads.pop(0)
        if isinstance(item, BaseException):
            raise item
        return Response(200, item if isinstance(item, str) else json.dumps(item), url)


class IngestTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.path = os.path.join(self.directory, "vehicles.sqlite")
        self.conn = connect(self.path)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def count_events(self, source_id=CRIME_SOURCE_ID):
        return self.conn.execute(
            "SELECT COUNT(*) AS c FROM events WHERE source_id = ?", (source_id,)
        ).fetchone()["c"]

    def latest_run(self, source_id=CRIME_SOURCE_ID):
        return self.conn.execute(
            "SELECT * FROM import_runs WHERE source_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (source_id,),
        ).fetchone()


class SchemaTests(IngestTestCase):
    def test_schema_creates_no_demo_rows(self):
        self.assertEqual(self.count_events(), 0)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"], 0
        )
        sources = [row["id"] for row in self.conn.execute("SELECT id FROM sources ORDER BY id")]
        self.assertEqual(sources, [CRIME_SOURCE_ID, CPD_SOURCE_ID])

    def test_salt_is_created_once_and_reused(self):
        first = ensure_salt(self.conn)
        self.assertEqual(first, ensure_salt(self.conn))
        self.assertTrue(len(first) >= 32)


class UpsertTests(IngestTestCase):
    def record(self, key="ROWKEY-1", case_key="ZZ0000001", block="022XX N EXAMPLE AVE"):
        return EventRecord(
            source_id=CPD_SOURCE_ID,
            source_row_key=key,
            record_type="STLVEH",
            block=block,
            block_key=block,
            case_key=case_key,
        )

    def test_repeated_upsert_is_idempotent(self):
        salt = ensure_salt(self.conn)
        record = self.record()
        for _ in range(3):
            upsert_event(self.conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        self.assertEqual(self.count_events(CPD_SOURCE_ID), 1)

    def test_correction_removing_a_case_number_unlinks_the_private_key(self):
        salt = ensure_salt(self.conn)
        record = self.record()
        upsert_event(self.conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS c FROM event_case_keys").fetchone()["c"], 1)

        corrected = self.record(case_key=None)
        upsert_event(self.conn, corrected, public_id(salt, corrected.source_id, corrected.source_row_key), False)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS c FROM event_case_keys").fetchone()["c"], 0)

    def test_locally_assigned_centroid_survives_a_reimport_of_the_same_block(self):
        salt = ensure_salt(self.conn)
        record = self.record()
        upsert_event(self.conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        self.conn.execute(
            "UPDATE events SET latitude = 41.92, longitude = -87.80, location_method = 'block-centroid'"
        )
        upsert_event(self.conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        row = self.conn.execute("SELECT latitude, location_method FROM events").fetchone()
        self.assertEqual(row["location_method"], "block-centroid")
        self.assertAlmostEqual(row["latitude"], 41.92)

    def test_a_changed_block_clears_a_derived_position(self):
        salt = ensure_salt(self.conn)
        record = self.record()
        upsert_event(self.conn, record, public_id(salt, record.source_id, record.source_row_key), False)
        self.conn.execute(
            "UPDATE events SET latitude = 41.92, longitude = -87.80, location_method = 'block-centroid'"
        )
        moved = self.record(block="033XX S OTHER ST")
        upsert_event(self.conn, moved, public_id(salt, moved.source_id, moved.source_row_key), False)
        row = self.conn.execute("SELECT latitude, location_method FROM events").fetchone()
        self.assertIsNone(row["latitude"])
        self.assertEqual(row["location_method"], "unmapped")


class CrimeImportTests(IngestTestCase):
    def test_bounded_import_commits_pages_and_completes(self):
        client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
        summary = import_crimes(
            self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda message: None
        )
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["reason"], "traversal_complete")
        self.assertEqual(self.count_events(), 3)
        self.assertEqual(summary["pages_committed"], 2)

    def test_keyset_cursor_advances_and_is_url_encoded(self):
        client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
        import_crimes(self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None)
        self.assertIn("%24where=", client.urls[0])
        self.assertIn("id+%3E+0", client.urls[0])
        self.assertIn("id+%3E+2", client.urls[1])

    def test_repeating_the_same_import_is_idempotent(self):
        for _ in range(2):
            client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
            import_crimes(
                self.conn,
                client,
                since="2026-01-01",
                page_size=2,
                max_pages=5,
                refresh=True,
                log=lambda m: None,
            )
        self.assertEqual(self.count_events(), 3)

    def test_budget_stop_is_partial_and_resume_replays_the_boundary_page(self):
        client = StubClient([crime_rows(1, 2)])
        first = import_crimes(
            self.conn, client, since="2026-01-01", page_size=2, max_pages=1, log=lambda m: None
        )
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["reason"], "budget_reached")
        self.assertEqual(self.count_events(), 2)

        # Resuming re-fetches the committed boundary page, then finishes.
        resume_client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
        second = import_crimes(
            self.conn, resume_client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
        )
        self.assertEqual(second["status"], "complete")
        self.assertIn("id+%3E+0", resume_client.urls[0])
        self.assertEqual(self.count_events(), 3)  # replay did not double count
        self.assertEqual(self.latest_run()["id"], first["run_id"])  # same run resumed

    def test_crash_before_a_page_commit_loses_nothing_and_resumes(self):
        client = StubClient([crime_rows(1, 2), RequestFailed("simulated network failure")])
        with self.assertRaises(RequestFailed):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
            )
        self.assertEqual(self.count_events(), 2)
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "request_failed")
        self.assertEqual(run["pages_committed"], 1)
        failed_run_id = run["id"]

        recover_abandoned_runs(self.conn, CRIME_SOURCE_ID)
        resume_client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
        # A network failure must not discard the durable cursor: the same run continues from
        # its last committed page instead of re-walking the whole scope.
        summary = import_crimes(
            self.conn, resume_client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
        )
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["run_id"], failed_run_id)
        self.assertEqual(self.latest_run()["id"], failed_run_id)
        self.assertEqual(self.count_events(), 3)

    def test_a_failed_run_resumes_from_its_committed_page_not_from_scratch(self):
        rows = crime_rows(1, 2)
        client = StubClient([rows, RequestFailed("simulated network failure")])
        with self.assertRaises(RequestFailed):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
            )
        cursor = json.loads(self.latest_run()["cursor"])
        self.assertEqual(cursor["last_id"], 2)

        resume_client = StubClient([crime_rows(1, 2), crime_rows(3, 1)])
        import_crimes(
            self.conn, resume_client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
        )
        # Replays the boundary page (prev_id = 0), then continues past it: two requests, not
        # a full restart plus a duplicate traversal.
        self.assertEqual(len(resume_client.urls), 2)
        self.assertIn("id+%3E+0", resume_client.urls[0])
        self.assertIn("id+%3E+2", resume_client.urls[1])

    def test_an_older_partial_never_resurfaces_behind_a_newer_complete_run(self):
        # An abandoned bounded run...
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2)]),
            since="2026-01-01",
            page_size=2,
            max_pages=1,
            log=lambda m: None,
        )
        old_partial = self.latest_run()
        self.assertEqual(old_partial["status"], "partial")

        # ...then a deliberate refresh that finishes the whole scope.
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            refresh=True,
            log=lambda m: None,
        )
        completed = self.latest_run()
        self.assertEqual(completed["status"], "complete")
        self.assertNotEqual(completed["id"], old_partial["id"])

        # The next invocation must start fresh, not reopen the superseded partial run.
        self.assertIsNone(find_resumable_run(self.conn, CRIME_SOURCE_ID))
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            log=lambda m: None,
        )
        newest = self.latest_run()
        self.assertNotIn(newest["id"], (old_partial["id"], completed["id"]))
        self.assertEqual(newest["status"], "complete")

    def test_a_run_recorded_under_another_schema_version_is_not_resumed(self):
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2)]),
            since="2026-01-01",
            page_size=2,
            max_pages=1,
            log=lambda m: None,
        )
        stale = self.latest_run()["id"]
        self.conn.execute(
            "UPDATE import_runs SET schema_version = '0' WHERE id = ?", (stale,)
        )
        self.assertIsNone(find_resumable_run(self.conn, CRIME_SOURCE_ID))
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            log=lambda m: None,
        )
        self.assertNotEqual(self.latest_run()["id"], stale)

    def test_a_repeated_page_fails_without_advancing_the_checkpoint(self):
        # The source hands back the same ids again: advancing would loop forever under
        # --all-pages, so the run halts instead.
        client = StubClient([crime_rows(1, 2), crime_rows(1, 2)])
        with self.assertRaises(ParseError):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=50, log=lambda m: None
            )
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")
        self.assertEqual(run["pages_committed"], 1)
        self.assertEqual(json.loads(run["cursor"])["last_id"], 2)

    def test_non_increasing_ids_within_a_page_halt_the_run(self):
        rows = crime_rows(1, 2)
        rows[0]["id"], rows[1]["id"] = "9", "5"
        client = StubClient([rows])
        with self.assertRaises(ParseError):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
            )
        self.assertEqual(self.count_events(), 0)
        self.assertEqual(self.latest_run()["pages_committed"], 0)

    def test_malformed_row_ids_halt_the_run_with_a_sanitized_message(self):
        for bad in ("abc", "", "12.5", "-3", None):
            rows = crime_rows(1, 1)
            rows[0]["id"] = bad
            client = StubClient([rows])
            with self.assertRaises(ParseError) as caught:
                import_crimes(
                    self.conn,
                    client,
                    since="2026-01-01",
                    page_size=2,
                    max_pages=5,
                    refresh=True,
                    log=lambda m: None,
                )
            if bad:
                self.assertNotIn(str(bad), str(caught.exception))
            self.assertEqual(self.count_events(), 0)

    def test_changed_schema_halts_without_advancing_the_checkpoint(self):
        broken = [{"case_number": "ZZ0000001", "date": "2026-01-05T12:00:00.000"}]
        client = StubClient([crime_rows(1, 2), broken])
        with self.assertRaises(ParseError):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
            )
        run = self.latest_run()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["reason"], "schema_changed")
        self.assertEqual(run["pages_committed"], 1)
        self.assertEqual(json.loads(run["cursor"])["last_id"], 2)

    def test_access_denied_halts_the_run(self):
        client = StubClient([AccessDenied("simulated 403")])
        with self.assertRaises(AccessDenied):
            import_crimes(
                self.conn, client, since="2026-01-01", page_size=2, max_pages=5, log=lambda m: None
            )
        run = self.latest_run()
        self.assertEqual(run["status"], "unavailable")
        self.assertEqual(run["reason"], "access_denied")

    def test_an_error_object_is_not_treated_as_an_empty_result(self):
        with self.assertRaises(ParseError):
            parse_page(json.dumps({"error": True, "message": "query failed"}))
        with self.assertRaises(ParseError):
            parse_page("<html>not json</html>")

    def test_resuming_with_different_settings_is_rejected(self):
        client = StubClient([crime_rows(1, 2)])
        import_crimes(
            self.conn, client, since="2026-01-01", page_size=2, max_pages=1, log=lambda m: None
        )
        with self.assertRaises(ResumeMismatch):
            import_crimes(
                self.conn,
                StubClient([crime_rows(1, 2)]),
                since="2020-01-01",
                page_size=2,
                max_pages=1,
                log=lambda m: None,
            )

    def test_refresh_starts_a_new_run_from_the_beginning(self):
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2)]),
            since="2026-01-01",
            page_size=2,
            max_pages=1,
            log=lambda m: None,
        )
        first_run = self.latest_run()["id"]
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            refresh=True,
            log=lambda m: None,
        )
        self.assertNotEqual(self.latest_run()["id"], first_run)
        self.assertEqual(self.count_events(), 3)

    def test_graceful_interruption_records_a_partial_run(self):
        state = {"stop": False}

        def should_stop():
            stop = state["stop"]
            state["stop"] = True  # stop before the second page
            return stop

        client = StubClient([crime_rows(1, 2), crime_rows(3, 2)])
        summary = import_crimes(
            self.conn,
            client,
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            should_stop=should_stop,
            log=lambda m: None,
        )
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["reason"], "interrupted")
        self.assertEqual(self.count_events(), 2)

    def test_reset_clears_previously_imported_rows(self):
        import_crimes(
            self.conn,
            StubClient([crime_rows(1, 2), crime_rows(3, 1)]),
            since="2026-01-01",
            page_size=2,
            max_pages=5,
            log=lambda m: None,
        )
        removed = delete_source_rows(self.conn, CRIME_SOURCE_ID)
        self.assertEqual(removed, 3)
        self.assertEqual(self.count_events(), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) AS c FROM event_case_keys").fetchone()["c"], 0)


class CrimeRecordTests(unittest.TestCase):
    def test_mapping_keeps_provenance_and_block_geography(self):
        record = to_record(crime_rows(7, 1)[0])
        self.assertEqual(record.source_id, CRIME_SOURCE_ID)
        self.assertEqual(record.record_type, "STLVEH")
        self.assertEqual(record.block, "022XX N EXAMPLE AVE")
        self.assertEqual(record.location_method, "source")
        self.assertEqual(record.occurred_at, "2026-01-05T12:00:00")
        self.assertEqual(record.description, "AUTOMOBILE")
        self.assertEqual(record.case_key, "ZZ0000007")

    def test_attempt_descriptions_are_preserved(self):
        row = dict(crime_rows(1, 1)[0], description="ATTEMPT - AUTOMOBILE")
        self.assertEqual(to_record(row).description, "ATTEMPT - AUTOMOBILE")

    def test_missing_coordinates_leave_the_record_unmapped_but_kept(self):
        row = dict(crime_rows(1, 1)[0], latitude=None, longitude=None)
        record = to_record(row)
        self.assertIsNone(record.latitude)
        self.assertIsNone(record.longitude)
        self.assertEqual(record.location_method, "unmapped")
        self.assertEqual(record.block, "022XX N EXAMPLE AVE")

    def test_out_of_area_coordinates_are_rejected(self):
        row = dict(crime_rows(1, 1)[0], latitude="0", longitude="0")
        record = to_record(row)
        self.assertIsNone(record.latitude)
        self.assertEqual(record.location_method, "unmapped")

    def test_until_bound_is_inclusive_and_encoded(self):
        url = build_url("2021-09-20", "2026-09-11", 0, 5000)
        self.assertIn("date+%3C+%272026-09-12T00%3A00%3A00%27", url)
        self.assertIn("MOTOR+VEHICLE+THEFT", url)


if __name__ == "__main__":
    unittest.main()
