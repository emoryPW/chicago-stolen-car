"""Synthetic unit tests for bounded original-source comparator (ingestion.compare)."""

from __future__ import annotations

from datetime import date
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID, compare, cpd, crimes, db
from ingestion.normalize import public_id


def _make_cpd_html(record_type: str, total_count: int, rows_data):
    trs = []
    for r in rows_data:
        trs.append(
            """
            <tr>
              <td class="recordType">{rtype}</td>
              <td class="rdnumber">{rd}</td>
              <td class="inventorynumber">{inv}</td>
              <td class="vin">{vin}</td>
              <td>{plate}</td>
              <td class="licenseplatestate">{state}</td>
              <td class="vehicleyear">{year}</td>
              <td class="vehiclemake">{make}</td>
              <td>BLACK</td>
              <td>BLACK</td>
              <td class="towdate">{tow_date}</td>
              <td class="towoccurence">{block}</td>
              <td>10000 S DOTY</td>
            </tr>
            """.format(
                rtype=r.get("record_type", record_type),
                rd=r.get("rd", "JJ999999"),
                inv=r.get("inv", "123456"),
                vin=r.get("vin", "1HGCM82633A004352"),
                plate=r.get("plate", "SECRETPLATE99"),
                state=r.get("state", "IL"),
                year=r.get("year", "2020"),
                make=r.get("make", "HONDA"),
                tow_date=r.get("tow_date", "Oct 01, 2026"),
                block=r.get("block", "123 N STATE ST"),
            )
        )
    next_li = '<li class="next"><a href="/FindMyCar/Vehicle/Results?page=2">Next</a></li>' if total_count > 20 else ""
    return """
    <html><body>
      <div>Total Count: <span class="badge">{total}</span></div>
      <table>
        <thead>
          <tr>
            <th>Record Type</th><th>RD Number</th><th>Inventory Number</th><th>VIN</th>
            <th>License Plate</th><th>License Plate State</th><th>Vehicle Year</th>
            <th>Vehicle Make</th><th>Top Color</th><th>Bottom Color</th>
            <th>Tow Date</th><th>Tow Block Occurence</th><th>Pound Location</th>
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
      <ul class="pagination">
        <li class="active"><a>1</a></li>
        {next_li}
      </ul>
    </body></html>
    """.format(total=total_count, rows="".join(trs), next_li=next_li)


class FakeHandle:
    def __init__(self, body: str, status: int = 200, length: Optional[int] = None):
        self._body = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        self._stream = io.BytesIO(self._body)
        self.status = status
        self.length = len(self._body) if length is None else length
        self.headers = {"content-length": str(len(self._body))}

    def read1(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            res = self._stream.read()
        else:
            res = self._stream.read(n)
        if self.length is not None:
            self.length = max(0, self.length - len(res))
        return res

    def read(self, n: int = -1) -> bytes:
        return self.read1(n)

    def isclosed(self) -> bool:
        return self._stream.tell() >= len(self._body)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class FakeOpener:
    _is_synthetic_fixture = True

    def __init__(self, responder):
        self.responder = responder
        self.urls = []

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        return self.responder(request.full_url, timeout, len(self.urls))


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="cva-compare-test-")
        self.db_path = os.path.join(self.temp_dir, "vehicles.sqlite")
        self._seed_database()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _seed_database(self):
        conn = db.connect(self.db_path)
        try:
            salt = db.ensure_salt(conn)
            sig = crimes.query_signature("2001-01-01", "2026-10-11", 5000)
            run = db.start_run(conn, CRIME_SOURCE_ID, sig, requested_from="2001-01-01", requested_to="2026-10-11")
            records = []
            # Seed 75 historical crime rows across years, including 1 with block-centroid
            for i in range(75):
                yr = 2001 + (i % 25)
                occ_date = "{:04d}-05-10".format(yr)
                occ_at = "{}T12:00:00".format(occ_date)
                is_centroid = i == 10
                records.append(
                    db.EventRecord(
                        source_id=CRIME_SOURCE_ID,
                        source_row_key=str(100000 + i),
                        record_type="STLVEH",
                        occurred_at=occ_at,
                        occurred_date=occ_date,
                        block="001XX N STATE ST",
                        block_key="001XX N STATE ST",
                        latitude=41.8819,
                        longitude=-87.6278,
                        location_method="block-centroid" if is_centroid else "source",
                        description="AUTOMOBILE",
                        case_key="SECRETCASE{}".format(1000 + i),
                    )
                )
            db.commit_page(conn, run, records, salt, True, {"prev_id": 0, "last_id": 100074}, public_id)
            db.finish_run(conn, run, "complete", "traversal_complete")

            # Seed 1 CPD TOW row that matches row 0 of our synthetic TOW page
            cpd_sig = cpd.query_signature("TOW", "DESC")
            cpd_run = db.start_run(conn, CPD_SOURCE_ID, cpd_sig, page_budget=1)
            cpd_rec = cpd.to_record(
                {
                    "record_type": "TOW",
                    "rd_number": "JJ111111",
                    "inventory_number": "999111",
                    "vin": "1HGCM82633A004352",
                    "license_plate": "PRIVATEPLATE1",
                    "license_plate_state": "IL",
                    "vehicle_year": "2020",
                    "vehicle_make": "HONDA",
                    "tow_date": "Oct 01, 2026",
                    "tow_occurrence": "123 N STATE ST",
                },
                date(2026, 10, 11),
            )
            db.commit_page(conn, cpd_run, [cpd_rec], salt, False, {"committed_page": 1}, public_id)
            db.finish_run(conn, cpd_run, "complete", "traversal_complete")
        finally:
            conn.close()

        rconn = db.sqlite3.connect(self.db_path)
        rconn.execute("PRAGMA journal_mode = DELETE")
        rconn.close()
        for ext in ("-wal", "-shm", "-journal"):
            sidecar = self.db_path + ext
            if os.path.exists(sidecar):
                os.unlink(sidecar)


    def _file_sha256(self, path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            h.update(f.read())
        return h.hexdigest()

    def test_compare_executes_at_most_8_logical_requests_detects_reclassifications_and_preserves_privacy(self):
        before_hash = self._file_sha256(self.db_path)

        conn_ro = compare._open_readonly_snapshot(self.db_path)
        try:
            sampled = compare.select_stratified_crime_sample(conn_ro, "2001-01-01", "2026-10-11", 60)
        finally:
            conn_ro.close()
        self.assertEqual(len(sampled), 60)

        reclassified_id = sampled[0]["numeric_id"]
        mismatched_id = sampled[1]["numeric_id"]
        centroid_id = "100010"  # i == 10 has location_method == 'block-centroid'

        def responder(url, timeout, call_num):
            if "api/views" in url:
                return FakeHandle(
                    json.dumps({"columns": [{"fieldName": c} for c in crimes.CRIME_REQUIRED_COLUMNS]})
                )
            if "date_extract_y" in url:
                # Yearly aggregate
                return FakeHandle(
                    json.dumps([{"year": str(2001 + y), "report_count": "3"} for y in range(25)])
                )
            if "count%281%29" in url or "count(1)" in url:
                # Recent month aggregate
                return FakeHandle(
                    json.dumps([{"report_count": "5", "earliest": "2026-09-15T12:00:00.000", "latest": "2026-10-02T12:00:00.000"}])
                )

            if "id+in+" in url or "id%20in%20" in url:
                # Must NOT filter by primary_type='MOTOR VEHICLE THEFT'
                self.assertNotIn("MOTOR+VEHICLE+THEFT", url)
                self.assertNotIn("MOTOR%20VEHICLE%20THEFT", url)
                out_rows = []
                for item in sampled:
                    nid = item["numeric_id"]
                    if ("'" + nid + "'") in url or ("%27" + nid + "%27") in url:
                        idx = int(nid) - 100000
                        p_type = "THEFT" if nid == reclassified_id else "MOTOR VEHICLE THEFT"
                        desc = "CHANGED DESC" if nid == mismatched_id else "AUTOMOBILE"
                        # Give centroid_id different upstream coords to verify derived centroids are excluded
                        lat = "41.9999" if nid == centroid_id else "41.8819"
                        lon = "-87.7999" if nid == centroid_id else "-87.6278"
                        out_rows.append(
                            {
                                "id": nid,
                                "case_number": "SECRETCASE{}".format(1000 + idx),
                                "date": item["occurred_at"] + ".000",
                                "block": "001XX N STATE ST",
                                "description": desc,
                                "latitude": lat,
                                "longitude": lon,
                                "updated_on": "2026-10-05T00:00:00.000",
                                "primary_type": p_type,
                            }
                        )
                return FakeHandle(json.dumps(out_rows))
            if "RECORD_TYPE=TOW" in url:
                rows = [
                    {
                        "record_type": "TOW",
                        "rd": "JJ111111",
                        "inv": "999111",
                        "vin": "1HGCM82633A004352",
                        "plate": "PRIVATEPLATE1",
                        "state": "IL",
                        "year": "2020",
                        "make": "HONDA",
                        "tow_date": "Oct 01, 2026",
                        "block": "123 N STATE ST",
                    }
                ] + [
                    {
                        "record_type": "TOW",
                        "rd": "JJ2222{:02d}".format(k),
                        "inv": "888{:02d}".format(k),
                        "vin": "2HGCM82633A0043{:02d}".format(k),
                        "plate": "NEWPLATE{:02d}".format(k),
                        "state": "IL",
                        "year": "2021",
                        "make": "FORD",
                        "tow_date": "Oct 02, 2026",
                        "block": "200 N CLARK ST",
                    }
                    for k in range(19)
                ]
                return FakeHandle(_make_cpd_html("TOW", 100, rows))
            if "RECORD_TYPE=PVTTOW" in url:
                rows = [
                    {
                        "record_type": "PVTTOW",
                        "rd": "JJ3333{:02d}".format(k),
                        "inv": "777{:02d}".format(k),
                        "vin": "3HGCM82633A0043{:02d}".format(k),
                        "plate": "PVTPLATE{:02d}".format(k),
                        "state": "IL",
                        "year": "2019",
                        "make": "TOYOTA",
                        "tow_date": "Oct 02, 2026",
                        "block": "300 W MADISON ST",
                    }
                    for k in range(20)
                ]
                return FakeHandle(_make_cpd_html("PVTTOW", 200, rows))
            raise AssertionError("Unexpected URL: {}".format(url))

        opener = FakeOpener(responder)
        clock_time = [1000.0]

        def now_fn():
            return clock_time[0]

        def sleep_fn(s):
            clock_time[0] += s

        with mock.patch("ingestion.compare.chicago_today", return_value=date(2026, 10, 11)):
            report = compare.run_compare(
                db_path=self.db_path,
                since="2001-01-01",
                until="2026-10-11",
                sample_size=60,
                max_requests=16,
                max_seconds=360.0,
                now_fn=now_fn,
                sleep_fn=sleep_fn,
                opener=opener,
            )

        # Verify database immutability and no sidecars/locks created
        self.assertEqual(self._file_sha256(self.db_path), before_hash)
        self.assertFalse(os.path.exists(self.db_path + "-wal"))
        self.assertFalse(os.path.exists(self.db_path + "-shm"))

        # Exactly 8 logical requests, with 7 shared pacing delays (7 * 2.0s = 14.0s)
        self.assertEqual(len(opener.urls), 8)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["budget"]["logical_requests_made"], 8)
        self.assertEqual(report["budget"]["attempts_used"], 8)
        self.assertGreaterEqual(report["budget"]["elapsed_seconds"], 14.0)

        # Verify reclassification & mismatch & derived centroid exclusion
        cs = report["source_agreement"]["crimes_sample"]
        self.assertEqual(cs["sampled"], 60)
        self.assertEqual(cs["reclassified"], 1)
        self.assertEqual(cs["mismatched"], 1)
        self.assertEqual(cs["matched"], 58)
        self.assertGreaterEqual(cs["derived_centroids_excluded_from_coord_check"], 1)

        # Verify CPD comparison
        cpd_shared = report["source_agreement"]["cpd_shared_records"]
        self.assertEqual(cpd_shared["sampled"], 40)
        self.assertEqual(cpd_shared["matched"], 1)
        self.assertEqual(cpd_shared["mismatched"], 0)
        self.assertEqual(
            report["incompleteness_and_currency"]["cpd_recent_first_pages"]["uncollected_new_upstream_rows"],
            39,
        )

        # Privacy check: no private case numbers, VINs, plates, or row IDs in serialized report
        serialized = json.dumps(report)
        for forbidden in (
            "SECRETCASE",
            "PRIVATEPLATE1",
            "1HGCM82633A004352",
            "JJ111111",
            "100000",
            reclassified_id,
        ):
            self.assertNotIn(forbidden, serialized)

    def test_compare_dry_run_makes_zero_requests(self):
        def responder(*args, **kwargs):
            raise AssertionError("dry-run must not make network requests")

        with mock.patch("ingestion.compare.chicago_today", return_value=date(2026, 10, 11)):
            report = compare.run_compare(
                db_path=self.db_path,
                dry_run=True,
                opener=FakeOpener(responder),
            )
        self.assertEqual(report["mode"], "dry_run")
        self.assertEqual(report["status"], "planned")
        self.assertEqual(report["budget"]["planned_logical_requests"], 8)


if __name__ == "__main__":
    unittest.main()
