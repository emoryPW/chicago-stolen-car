"""The two integrity gates of the recurring refresh: the private state file and the run ledger.

Gate A (``refresh.classify_state_file``): a state file is absent, intact (version 2 whose sha256
digest matches), a valid legacy version 1, or damaged, and a damaged one takes one conservative path.
Gate B (``refresh.check_ledger_integrity``): before any planning, every run row that a valid reset has
not retired must be exactly what a writer in this package produces, or the sources it can affect are
latched ``ledger_damaged`` with no request, no new run and no success.

Every fixture is synthetic. The regressions for the eight review findings are written against the
public behaviour that existed before the gates (``run_refresh``, ``load_reconciled_state``,
``save_state_atomic`` and raw edits of the file and the ledger), so each fails on the code without
them. The seeded fuzz at the end damages intact state files byte by byte and ledger rows column by
column, and holds the result against an oracle written independently of the implementation.
"""

from __future__ import annotations

import ast
import calendar
import collections
import contextlib
import functools
import hashlib
import importlib
import inspect
import json
import os
import random
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import uuid
from datetime import date, datetime, timedelta
from unittest import mock

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID, budget, cpd, cpd_incremental, crimes, db, locks, refresh
from ingestion.http_client import RequestFailed
from tests import test_cpd_incremental_refresh as incremental_tests
from tests import test_recheck as recheck_tests
from tests import test_refresh as orchestration_tests

NOW_TEXT = "2026-10-06T12:00:00Z"
NOW = refresh._parse_utc_timestamp(NOW_TEXT)
DEEP = "[" * 20000 + "0" + "]" * 20000
REAL_PAIRS = (  # the pairs the live ledger holds, and nothing else
    (CRIME_SOURCE_ID, "broad", "complete", "traversal_complete"),
    (CPD_SOURCE_ID, "historical", "complete", "traversal_complete"),
    (CPD_SOURCE_ID, "historical", "failed", "request_failed"),
    (CPD_SOURCE_ID, "historical", "failed", "source_fault"),
    (CPD_SOURCE_ID, "historical", "partial", "budget_reached"),
    (CPD_SOURCE_ID, "recheck", "partial", "dates_unverified"),
)


class _Fixtures(orchestration_tests.RefreshOrchestrationTests):
    """The orchestration fixtures (ledger rows, claimed successes, snapshots) without their tests."""


for _name in dir(_Fixtures):
    if _name.startswith("test"):
        setattr(_Fixtures, _name, None)  # not callable, so the loader collects nothing from this base


class SilentOpener(orchestration_tests.FakeOpener):
    """An opener that fails the test the moment anything asks it for a response."""

    def __init__(self):
        super().__init__(lambda *args: self.fail_request())

    @staticmethod
    def fail_request():
        raise AssertionError("no request may be made")


class GateCase(_Fixtures):
    """Helpers shared by the gate tests."""

    def load(self, now=NOW):
        """The state a refresh would plan from (``load_reconciled_state``: both gates)."""
        self._to_rollback_mode()
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh.load_reconciled_state(conn, self.db_path, now_epoch=now)
        finally:
            conn.close()

    def gate(self, now=NOW):
        self._to_rollback_mode()
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh.check_ledger_integrity(conn, now_epoch=now)
        finally:
            conn.close()

    def options(self, **extra):
        clock = orchestration_tests.FakeClock()
        options = dict(
            db_path=self.db_path, sources="both", now_fn=clock.now, sleep_fn=clock.sleep,
            wall_now_fn=lambda: NOW, backup_runner=lambda *args: None, opener=SilentOpener(),
        )
        options.update(extra)
        return options

    def dry(self, **extra):
        self._to_rollback_mode()
        return refresh.run_refresh(dry_run=True, **self.options(**extra))

    def live(self, **extra):
        self._to_rollback_mode()
        return refresh.run_refresh(**self.options(**extra))

    def damage(self, run_id, **columns):
        """Overwrites ledger columns as a damaged database holds them (checks off, found by id)."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA ignore_check_constraints = ON")
            rowid = conn.execute("SELECT rowid FROM import_runs WHERE id = ?", (run_id,)).fetchone()[0]
            for column, value in columns.items():
                conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(column), (value, rowid))
            conn.commit()
        finally:
            conn.close()
        self._to_rollback_mode()

    def state_text(self):
        with open(refresh.state_path(self.db_path), "r", encoding="utf-8") as handle:
            return handle.read()

    def write_state(self, data):
        mode = "wb" if isinstance(data, bytes) else "w"
        with open(refresh.state_path(self.db_path), mode) as handle:
            handle.write(data)

    def edit_state_text(self, old, new):
        """A byte-level edit of the saved file that leaves its digest as it was (what disk damage does)."""
        text = self.state_text()
        self.assertIn(old, text)
        self.write_state(text.replace(old, new, 1))

    def rows(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM import_runs").fetchone()[0]
        finally:
            conn.close()

    def mutate_state(self, change):
        state = refresh.load_raw_state(self.db_path)
        change(state)
        refresh.save_state_atomic(self.db_path, state)

    def assert_gate_latch(self, state, key, reason, at=None):
        self.assertTrue(state[key]["operator_review_required"], (key, state[key]))
        self.assertEqual(state[key]["latched_fault"]["reason"], reason)
        if at is not False:
            self.assertEqual(state[key]["latched_fault"]["at"], at)
        self.assertIsNone(state[key]["last_success_at"])
        self.assertIsNone(state[key]["last_success_run_id"])
        self.assertTrue(state["maintenance_pending"])

    def rich_state(self):
        """An intact version 2 file that holds something to lose in every part of it."""
        key, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05", "2026-10-04"))

        def fill(state):
            state["maintenance_pending"] = True
            state["last_attempt_at"] = "2026-10-02T02:00:00Z"
            state["last_attempt_scope"] = {"sources": "both", "interval_days": 1}
            state["crimes"].update(
                last_attempt_at="2026-10-03T02:00:00Z", operator_review_required=True,
                latched_fault={"reason": "access_denied", "at": "2026-10-03T02:00:00Z"},
                last_success_scope={"since": "2026-09-01", "until": "2026-10-01"})
            state["cpd"].update(
                date_queue_run_id=success, date_queue=["2026-10-04"], last_attempt_dates=["2026-10-05"],
                last_attempt_mode="recheck", last_check_at="2026-10-04T00:00:00Z",
                last_check_scope={"reason": "no_results", "coverage_run_id": success},
                date_queue_history={"2026-10-05": {
                    "attempts": 1, "last_attempt_at": "2026-10-01T01:00:00Z", "last_status": "verified",
                    "last_run_id": success}})

        self.mutate_state(fill)
        return success


def canonical_digest(document):
    """The digest the specification defines, written out again here rather than imported."""
    body = {key: value for key, value in document.items() if key != "integrity"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class StateDigestTests(GateCase):
    def test_a_saved_state_is_version_2_and_signed_over_its_canonical_json(self):
        state = refresh._empty_state()
        state["note"] = "héllo ✓ \"quoted\" \\ back"
        state["crimes"]["last_attempt_at"] = "2026-10-05T01:00:00Z"
        refresh.save_state_atomic(self.db_path, state)
        document = json.loads(self.state_text())
        self.assertEqual(document["version"], "refresh-state/2")
        self.assertEqual(set(document["integrity"]), {"alg", "digest"})
        self.assertEqual(document["integrity"]["alg"], "sha256")
        self.assertRegex(document["integrity"]["digest"], r"^[0-9a-f]{64}$")
        self.assertEqual(document["integrity"]["digest"], canonical_digest(document))
        self.assertEqual(refresh.state_digest(document), canonical_digest(document))
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_the_digest_does_not_depend_on_layout_or_key_order(self):
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        document = json.loads(self.state_text())

        def reordered(value):
            if isinstance(value, dict):
                return {key: reordered(value[key]) for key in sorted(value, reverse=True)}
            return [reordered(item) for item in value] if isinstance(value, list) else value

        for text in (
            json.dumps(document), json.dumps(document, indent=4), json.dumps(reordered(document)),
            json.dumps(document, ensure_ascii=False) + "\n\n", "  " + json.dumps(document, sort_keys=True),
        ):
            self.write_state(text)
            self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact", text[:60])

    def test_the_file_is_private_atomic_and_leaves_nothing_behind(self):
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        path = refresh.state_path(self.db_path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual([name for name in os.listdir(self.temp_dir) if name.startswith(".tmp-")], [])
        # A state that cannot be written as canonical JSON fails before anything is created or replaced.
        before = self.state_text()
        for bad in (float("nan"), float("inf")):
            state = refresh._empty_state()
            state["cpd"]["date_queue_history"] = {"2026-10-05": {"attempts": bad}}
            with self.assertRaises(ValueError):
                refresh.save_state_atomic(self.db_path, state)
        self.assertEqual(self.state_text(), before)
        self.assertEqual([name for name in os.listdir(self.temp_dir) if name.startswith(".tmp-")], [])

    def test_a_state_round_trips_and_a_resave_signs_what_was_read(self):
        self.rich_state()
        first = refresh.load_raw_state(self.db_path)
        refresh.save_state_atomic(self.db_path, first)
        self.assertEqual(refresh.load_raw_state(self.db_path), first)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        # An old integrity field in what is saved is replaced, never carried.
        stale = dict(first, integrity={"alg": "sha256", "digest": "0" * 64})
        refresh.save_state_atomic(self.db_path, stale)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")


def legacy_state():
    """A version 1 file shaped like the one the live deployment holds: no integrity, every key."""
    return {
        "version": "refresh-state/1",
        "note": "Private operational refresh state.",
        "maintenance_pending": False,
        "last_attempt_at": "2026-10-16T15:12:11Z",
        "last_attempt_scope": {"interval_days": 1, "sources": "cpd"},
        "last_check_at": None,
        "last_check_scope": None,
        "last_success_at": None,
        "last_success_scope": None,
        "crimes": {
            "last_attempt_at": "2026-10-14T01:00:00Z", "last_attempt_run_id": None,
            "last_attempt_scope": {"since": "2026-09-09", "until": "2026-10-14"},
            "last_check_at": None, "last_check_scope": None,
            "last_success_at": None, "last_success_run_id": None, "last_success_scope": None,
            "latched_fault": None, "operator_review_required": False,
        },
        "cpd": {
            "date_queue": [], "date_queue_history": {}, "date_queue_run_id": None,
            "last_attempt_at": "2026-10-16T15:12:11Z", "last_attempt_dates": [], "last_attempt_mode": "incremental",
            "last_attempt_run_id": None, "last_check_at": None, "last_check_scope": None,
            "last_success_at": None, "last_success_dates": [], "last_success_mode": None,
            "last_success_run_id": None, "latched_fault": None, "operator_review_required": False,
        },
    }


class StateGateTests(GateCase):
    # --- the four kinds -------------------------------------------------------------------------

    def test_an_absent_file_is_rebuilt_from_the_ledger_and_nothing_else(self):
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "schema_changed",
                         "2026-10-05T01:00:00Z", "2026-10-05T01:05:00Z", pages=1)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "absent")
        state = self.load()
        self.assertEqual(state["crimes"]["latched_fault"], {"reason": "schema_changed", "at": "2026-10-05T01:05:00Z"})
        self.assertEqual(state["crimes"]["last_attempt_at"], "2026-10-05T01:05:00Z")
        self.assertTrue(state["maintenance_pending"])  # a refresh run committed pages
        self.assertFalse(state["cpd"]["operator_review_required"])
        self.assertIsNone(state["last_success_at"])
        self.assertFalse(os.path.exists(refresh.state_path(self.db_path)))  # reading never creates it

    def test_an_intact_file_is_trusted_as_written_and_then_reconciled(self):
        key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        state = self.load()
        self.assertEqual(state[key]["last_success_run_id"], success)
        self.assertEqual(state[key]["last_success_at"], "2026-10-01T02:00:00Z")
        self.assertTrue(state[key]["operator_review_required"])
        self.assertEqual(state[key]["latched_fault"]["reason"], "schema_changed")
        # Reconciled with the ledger as before: a success the ledger never held is a restored database's.
        self._to_rollback_mode()
        conn = db.connect(self.db_path)
        try:
            db.delete_source_rows(conn, CRIME_SOURCE_ID)
        finally:
            conn.close()
        self.assertIsNone(self.load()[key]["last_success_at"])

    def test_a_legacy_file_that_passes_validation_is_accepted_and_resaved_as_version_2(self):
        self.write_state(json.dumps(legacy_state()))
        read = refresh.classify_state_file(self.db_path)
        self.assertEqual((read.kind, read.why), ("legacy", "legacy"))
        # What a refresh plans from a legacy file is what it plans from the same content signed as version 2.
        legacy_plan = self.dry(sources="cpd")
        legacy_loaded = self.load()
        refresh.save_state_atomic(self.db_path, refresh.load_raw_state(self.db_path))
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        self.assertEqual(self.dry(sources="cpd"), legacy_plan)
        self.assertEqual(self.load(), legacy_loaded)
        for source in ("crimes", "cpd"):
            self.assertFalse(legacy_loaded[source]["operator_review_required"])
        self.assertEqual(legacy_loaded["cpd"]["last_attempt_at"], "2026-10-16T15:12:11Z")

    def test_a_live_run_over_a_legacy_file_leaves_a_signed_version_2_file(self):
        self.write_state(json.dumps(legacy_state()))
        report = self.live(sources="cpd", wall_now_fn=lambda: refresh._parse_utc_timestamp("2026-10-16T16:00:00Z"))
        self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))  # inside its cooldown
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")  # nothing was saved, so nothing changed
        # A run that saves state (the maintenance a legacy file leaves owed) re-signs it as version 2.
        self.write_state(json.dumps(dict(legacy_state(), maintenance_pending=True, last_attempt_at="2026-10-01T00:00:00Z")))
        self.live(sources="cpd", wall_now_fn=lambda: refresh._parse_utc_timestamp("2026-10-16T16:00:00Z"))
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        self.assertEqual(json.loads(self.state_text())["version"], "refresh-state/2")

    # --- every damaged kind -----------------------------------------------------------------------

    def damaged_files(self):
        """Label -> bytes of a state file that is damaged, each in a different way."""
        refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=False))
        good = json.loads(self.state_text())
        text = json.dumps(good, indent=2, sort_keys=True)

        def with_(**changes):
            document = dict(good)
            document.update(changes)
            return json.dumps(document, sort_keys=True)

        files = {
            "empty": b"",
            "open brace": b"{",
            "array": b"[]",
            "null": b"null",
            "number": b"7",
            "binary garbage": b"\xff\xfe\x00\x01garbage",
            "invalid utf-8 in a value": text.replace('"Private', '"Pri\udcff').encode("utf-8", "surrogateescape"),
            "truncated": text[:-1].encode(),
            "truncated mid-value": text[: len(text) // 2].encode(),
            "nan token": text.replace('"maintenance_pending": false', '"maintenance_pending": NaN').encode(),
            "infinity token": text.replace('"maintenance_pending": false', '"maintenance_pending": Infinity').encode(),
            "float overflow": text.replace('"maintenance_pending": false', '"maintenance_pending": 1e999').encode(),
            "deep nesting": text.replace('"last_check_scope": null', '"last_check_scope": ' + DEEP, 1).encode(),
            "deep nesting at the top": ('{"crimes": ' + DEEP + "}").encode(),
            "huge number": text.replace('"maintenance_pending": false', '"maintenance_pending": ' + "9" * 5000).encode(),
            "unknown version": with_(version="refresh-state/99").encode(),
            "no version": json.dumps({key: value for key, value in good.items() if key != "version"}).encode(),
            "version 2 without integrity": json.dumps({k: v for k, v in good.items() if k != "integrity"}).encode(),
            "integrity not an object": with_(integrity="sha256:" + "0" * 64).encode(),
            "integrity without digest": with_(integrity={"alg": "sha256"}).encode(),
            "integrity wrong algorithm": with_(integrity={"alg": "md5", "digest": good["integrity"]["digest"]}).encode(),
            "integrity extra field": with_(integrity=dict(good["integrity"], note="x")).encode(),
            "digest uppercase": with_(integrity={"alg": "sha256", "digest": good["integrity"]["digest"].upper()}).encode(),
            "digest too short": with_(integrity={"alg": "sha256", "digest": good["integrity"]["digest"][:-1]}).encode(),
            "digest not hex": with_(integrity={"alg": "sha256", "digest": "z" * 64}).encode(),
            "digest of another document": with_(integrity={"alg": "sha256", "digest": "0" * 64}).encode(),
            "content edited, digest kept": with_(last_attempt_at="2099-01-01T00:00:00Z").encode(),
            "key added, digest kept": with_(extra=1).encode(),
            "legacy with a bad field": json.dumps(dict(legacy_state(), maintenance_pending="yes")).encode(),
            "legacy with a bad latch": json.dumps(dict(legacy_state(), crimes=dict(
                legacy_state()["crimes"], operator_review_required="yes"))).encode(),
            "legacy carrying integrity": json.dumps(dict(legacy_state(), integrity=good["integrity"])).encode(),
            "legacy that is not an object": b'"refresh-state/1"',
            "oversized": ('{"version": "refresh-state/1", "note": "' + "x" * (refresh._STATE_MAX_BYTES + 1) + '"}').encode(),
        }
        return files

    def test_every_damaged_kind_takes_the_one_conservative_path(self):
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial", "budget_reached",
                         "2026-10-04T01:00:00Z", "2026-10-04T01:05:00Z")
        for label, data in self.damaged_files().items():
            with self.subTest(file=label):
                self.write_state(data)
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual(read.kind, "damaged", label)
                self.assertIsNone(read.document)
                self.assertIsNone(refresh._read_state_file(self.db_path))  # nothing of it is handed on
                self.assertEqual(refresh.load_raw_state(self.db_path), refresh._empty_state())
                state = self.load()
                # A readable instant in the damaged text anchors both sources, or the ledger's does.
                salvaged = oracle_salvage(data)  # found by the test's own scan, not the module's
                self.assertEqual(read.salvaged, salvaged, label)
                latest = max([stamp for stamp in (salvaged, oracle_instant("2026-10-04T01:05:00Z")) if stamp is not None])
                for key in ("crimes", "cpd"):
                    anchor = state[key]["last_attempt_at"]
                    expected = latest if key == "cpd" else salvaged
                    self.assertEqual(refresh._parse_utc_timestamp(anchor), expected, (label, key))
                    self.assert_gate_latch(state, key, "state_damaged", False)
                    self.assertEqual(state[key]["latched_fault"]["at"], anchor)
                self.assertIsNone(state["last_success_at"])
                self.assertIsNone(state["last_success_scope"])
                plan = self.dry()
                for key in ("crimes", "cpd"):
                    cadence = plan["cadence"][key + "_cadence"]
                    self.assertFalse(cadence["due"], label)
                    self.assertEqual(cadence["reason"], "operator_review_required")
                    self.assertEqual(cadence["latched_fault"]["reason"], "state_damaged")
                self.assertTrue(plan["maintenance_pending"])

    def test_a_damaged_file_is_never_trusted_for_any_field(self):
        # The damaged file claims a success, no latch and no maintenance: none of it is believed.
        key, _ = self._claimed_success(CRIME_SOURCE_ID, "broad")
        document = json.loads(self.state_text())
        document["crimes"].update(operator_review_required=False, latched_fault=None)
        document["maintenance_pending"] = False
        self.write_state(json.dumps(document))  # edited, digest stale
        state = self.load()
        self.assert_gate_latch(state, "crimes", "state_damaged", False)
        self.assertIsNone(state["crimes"]["last_success_scope"])
        self.assertEqual(state["crimes"]["last_attempt_at"], "2026-10-02T02:00:00Z")  # the latest instant in the text

    def test_a_live_run_over_a_damaged_file_makes_no_request_and_leaves_a_signed_latched_file(self):
        self.write_state(b'{"version": "refresh-state/2", "crimes": {')
        report = self.live()
        self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        saved = refresh.load_raw_state(self.db_path)
        for key in ("crimes", "cpd"):
            self.assertTrue(saved[key]["operator_review_required"])
            self.assertEqual(saved[key]["latched_fault"]["reason"], "state_damaged")
        self.assertIsNone(saved["last_success_at"])

    def test_the_operator_override_clears_a_state_damaged_latch(self):
        self.write_state(b"{")
        calls = []

        def responder(url, timeout, number):
            calls.append(url)
            return orchestration_tests.FakeHandle(
                orchestration_tests._make_crime_schema_json() if "api/views" in url else "[]")

        self.live(sources="crimes")  # control: latched, so nothing is requested
        self.assertEqual(calls, [])
        forced = self.live(sources="crimes", force=True, opener=orchestration_tests.FakeOpener(responder))
        self.assertEqual(forced["status"], "complete")
        self.assertGreater(len(calls), 0)
        saved = refresh.load_raw_state(self.db_path)
        self.assertFalse(saved["crimes"]["operator_review_required"])
        self.assertIsNone(saved["crimes"]["latched_fault"])
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_directory_or_an_unreadable_file_in_place_of_the_state_is_damaged_not_a_crash(self):
        path = refresh.state_path(self.db_path)
        os.mkdir(path)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "damaged")
        self.assert_gate_latch(self.load(), "cpd", "state_damaged", None)
        os.rmdir(path)
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        os.chmod(path, 0)
        try:
            if os.access(path, os.R_OK):
                self.skipTest("this account can read a mode 000 file")
            self.assertEqual(refresh.classify_state_file(self.db_path).kind, "damaged")
        finally:
            os.chmod(path, 0o600)

    def test_an_oversized_file_is_refused_unread_but_its_ends_still_anchor_the_cooldown(self):
        document = refresh._empty_state()
        document["last_attempt_at"] = "2026-10-06T11:59:00Z"
        document["crimes"]["last_attempt_at"] = "2026-10-06T11:58:00Z"
        text = json.dumps(dict(document, note="x" * (refresh._STATE_MAX_BYTES + 1)))
        self.write_state(text)
        read = refresh.classify_state_file(self.db_path)
        self.assertEqual((read.kind, read.why), ("damaged", "oversized"))
        self.assertEqual(read.salvaged, refresh._parse_utc_timestamp("2026-10-06T11:59:00Z"))
        # The bytes between the two scanned ends are never read, so an instant there is not found.
        middle = "2026-10-06T23:59:59Z"
        padding = "y" * (refresh._STATE_MAX_BYTES + 4 * refresh._STATE_SCAN_BYTES)
        self.write_state('{"a": "2026-10-01T00:00:00Z", "pad": "' + padding[: len(padding) // 2] + middle
                         + padding[len(padding) // 2:] + '", "z": "2026-10-02T00:00:00Z"}')
        self.assertEqual(refresh.classify_state_file(self.db_path).salvaged, refresh._parse_utc_timestamp("2026-10-02T00:00:00Z"))

    def test_no_byte_flip_anywhere_in_an_intact_file_leaves_it_intact(self):
        self.rich_state()
        with open(refresh.state_path(self.db_path), "rb") as handle:
            original = handle.read()
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        flipped = 0
        for index in range(len(original)):
            for mask in (0x01, 0x20, 0x80):
                data = bytearray(original)
                data[index] ^= mask
                self.write_state(bytes(data))
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual(read.kind, "damaged", (index, mask, original[index:index + 1]))
                flipped += 1
        self.assertGreater(flipped, 3 * 1000)
        # And the same flips through the whole planning state, for a sample of positions.
        rng = random.Random(0xF11B)
        for index in rng.sample(range(len(original)), 25):
            data = bytearray(original)
            data[index] ^= 0x01
            self.write_state(bytes(data))
            state = self.load()
            for key in ("crimes", "cpd"):
                self.assert_gate_latch(state, key, "state_damaged", False)

    def test_classification_is_a_verdict_on_the_bytes_and_reads_a_bounded_amount(self):
        # What a path can make the readers raise (``OSError``) is the damaged verdict. Anything else raised
        # while the file is judged is no verdict on the file: it propagates as itself, never a guess that
        # would differ from the next reading of the same bytes. (Every kind of content the file can hold is
        # judged without raising by the tests above and the fuzz below.)
        self.write_state(b"{}")
        for error in (RecursionError("deep"), MemoryError(), OSError("io"), ValueError("v"), TypeError("t")):
            with mock.patch.object(refresh, "_bounded_json", side_effect=error):
                with self.assertRaises(type(error)) as caught:
                    refresh.classify_state_file(self.db_path)
                self.assertIs(caught.exception, error)
            with mock.patch.object(refresh.os, "stat", side_effect=error):
                if isinstance(error, OSError):
                    self.assertEqual(refresh.classify_state_file(self.db_path)[:4],
                                     ("damaged", None, None, "unreadable"))
                else:
                    with self.assertRaises(type(error)) as caught:
                        refresh.classify_state_file(self.db_path)
                    self.assertIs(caught.exception, error)
        # Each reading names the bytes it was derived from, and the same bytes always read the same way.
        first, second = refresh.classify_state_file(self.db_path), refresh.classify_state_file(self.db_path)
        self.assertEqual(first, second)
        self.assertEqual(first.fingerprint, hashlib.sha256(b"{}").hexdigest())
        # An oversized file is read at its two ends only.
        self.write_state(b"x" * (refresh._STATE_MAX_BYTES + 10))
        reads = []
        real_open = open

        class Spy:
            def __init__(self, handle):
                self._handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._handle.close()
                return False

            def read(self, size=-1):
                data = self._handle.read(size)
                reads.append(len(data))
                return data

            def seek(self, *args):
                return self._handle.seek(*args)

        def spy(path, mode="r", *args, **kwargs):
            handle = real_open(path, mode, *args, **kwargs)
            return Spy(handle) if "refresh-state" in str(path) and "b" in mode else handle

        with mock.patch("builtins.open", spy):
            self.assertEqual(refresh.classify_state_file(self.db_path).why, "oversized")
        self.assertLessEqual(sum(reads), 2 * refresh._STATE_SCAN_BYTES)


class FindingRegressionTests(GateCase):
    """The eight unresolved review findings, each reproduced as damage a refresh must refuse to believe.

    Written against behaviour that exists without the gates, so each fails on the code before them:
    a latch that must stay, an anchor that must not move earlier, a success that must not stand, a
    dry run that must not crash. The damage is done where it happens in practice: to the bytes of the
    state file and to the cells of the ledger (a state edited and re-saved through the writer is a
    well-formed file, and is covered by the defense-in-depth cases where it matters).
    """

    CASES = (
        (CRIME_SOURCE_ID, "broad", "crimes"),
        (CPD_SOURCE_ID, "incremental", "cpd"),
        (CPD_SOURCE_ID, "recheck", "cpd"),
    )

    def fresh(self):
        self.tearDown()
        self.setUp()

    def claimed(self, source, kind):
        return self._claimed_success(source, kind, ("2026-10-05",) if kind == "recheck" else ())

    def assert_safeguards_kept(self, before, after, key):
        self.assertTrue(after[key]["operator_review_required"], after[key])
        self.assertTrue(after["maintenance_pending"])
        self.assertEqual(after[key]["last_attempt_at"], before[key]["last_attempt_at"])

    def test_1_a_malformed_status_reason_pair_on_a_success_row_proves_no_rollback(self):
        pairs = (("failed", "access_denied"), ("unavailable", "schema_changed"), ("failed", None),
                 ("partial", "garbage"), ("running", "schema_changed"), ("complete", "budget_reached"),
                 ("complete", None), ("partial", "traversal_complete"), ("COMPLETE", "traversal_complete"))
        for source, kind, key in self.CASES:
            for status, reason in pairs:
                with self.subTest(kind=kind, status=status, reason=reason):
                    self.fresh()
                    key, run_id = self.claimed(source, kind)
                    before = self.load()
                    self.assertTrue(before[key]["operator_review_required"])  # the later latch stands
                    self.damage(run_id, status=status, reason=reason)
                    after = self.load()
                    self.assert_safeguards_kept(before, after, key)
                    self.assert_gate_latch(after, key, "ledger_damaged", before[key]["last_attempt_at"])
                    plan = self.dry(sources=key)
                    self.assertEqual((plan["status"], plan["reason"], plan["blocked_sources"]), ("blocked", "ledger_damaged", [key]))

    def test_2_a_malformed_ledger_id_is_not_an_absent_run(self):
        for source, kind, key in self.CASES[:2]:
            for value in (7, 1.5, b"x", "garbage", None, "", "0" * 8 + "-0000-0000-0000-" + "0" * 12):
                with self.subTest(kind=kind, value=repr(value)):
                    self.fresh()
                    key, run_id = self.claimed(source, kind)
                    before = self.load()
                    self.damage(run_id, id=value)
                    after = self.load()
                    self.assert_safeguards_kept(before, after, key)
                    self.assertEqual(after[key]["latched_fault"]["reason"], "ledger_damaged")

    def test_3_a_truncated_state_file_keeps_what_only_the_file_could_show(self):
        state = refresh._empty_state()
        state["maintenance_pending"] = True
        state["last_attempt_at"] = "2026-10-06T11:59:00Z"
        state["crimes"].update(
            last_attempt_at="2026-10-06T11:59:00Z", operator_review_required=True,
            latched_fault={"reason": "schema_changed", "at": "2026-10-06T11:59:00Z"})
        refresh.save_state_atomic(self.db_path, state)
        before = self.load()
        self.assertTrue(before["crimes"]["operator_review_required"])
        self.assertTrue(before["maintenance_pending"])
        text = self.state_text().rstrip("\n")  # the writer's trailing newline is not part of the document
        for cut in (1, 2, 40, len(text) // 2, len(text) - 2):
            prefix = text[:-cut]
            self.write_state(prefix)
            got = self.load()
            self.assertTrue(got["crimes"]["operator_review_required"], cut)
            self.assertTrue(got["maintenance_pending"], cut)
            instants = re.findall(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", prefix)
            self.assertEqual(got["crimes"]["last_attempt_at"], max(instants) if instants else None, cut)
            self.assertEqual(got["crimes"]["latched_fault"]["reason"], "state_damaged", cut)
            self.assertEqual(refresh.classify_state_file(self.db_path).kind, "damaged", cut)
        self.write_state(text[:-1])
        got = self.load()
        self.assertEqual(got["crimes"]["last_attempt_at"], before["crimes"]["last_attempt_at"])
        self.assertEqual(self.dry(sources="crimes")["cadence"]["crimes_cadence"]["reason"], "operator_review_required")

    def test_4_a_row_of_an_unknown_source_does_not_vanish_from_recovery(self):
        for source, kind, key in self.CASES[:2]:
            with self.subTest(source=source):
                self.fresh()
                run_id = self._ledger_run(source, self._signature(source, kind), "failed", "schema_changed",
                                          "2026-10-06T11:00:00Z", "2026-10-06T11:59:00Z", pages=1)
                before = self.load()
                self.assertTrue(before[key]["operator_review_required"])
                self.assertTrue(before["maintenance_pending"])
                for value in ("damaged-source", "", "Chicago-Crimes", b"x", 5):
                    self.damage(run_id, source_id=value)
                    got = self.load()
                    self.assertTrue(got["maintenance_pending"], repr(value))
                    for name in ("crimes", "cpd"):  # an owner nobody can name could be either source
                        self.assert_gate_latch(got, name, "ledger_damaged", "2026-10-06T11:59:00Z")
                    plan = self.dry()
                    self.assertEqual(plan["blocked_sources"], ["crimes", "cpd"])

    def test_5_a_damaged_no_work_scope_keeps_the_cooldown_it_anchored(self):
        state = refresh._empty_state()
        state["cpd"]["last_check_at"] = "2026-10-06T11:59:00Z"
        state["cpd"]["last_check_scope"] = {"reason": "no_coverage_run", "coverage_run_id": None}
        refresh.save_state_atomic(self.db_path, state)
        cadence = lambda loaded: refresh.check_source_cadence(loaded["cpd"], 1, now_epoch=NOW)  # noqa: E731
        self.assertFalse(cadence(self.load())["due"])  # the control: supported, so inside its cooldown
        # (a) bytes of the file damaged: its digest no longer matches.
        for replacement in ('"garbage"', "7", "null", '["x"]', "false"):
            self.edit_state_text('"reason": "no_coverage_run"', '"reason": ' + replacement)
            loaded = self.load()
            self.assertFalse(cadence(loaded)["due"], replacement)
            self.assertFalse(refresh.check_cadence(loaded, 1, "cpd", now_epoch=NOW)["due"], replacement)
            refresh.save_state_atomic(self.db_path, state)
        # (b) a well-formed file whose scope is nothing this module writes: the cooldown is kept anyway.
        for scope in ({"reason": "garbage"}, {"reason": 7}, {"reason": None}, {"reason": "no_eligible_dates", "coverage_run_id": []},
                      {"coverage_run_id": "x"}, [], "no_results"):
            self.mutate_state(lambda current: current["cpd"].update(last_check_scope=scope))
            self.assertFalse(cadence(self.load())["due"], repr(scope))

    def test_6_invalid_success_metadata_cannot_corroborate_a_success(self):
        crimes_signature = lambda **changes: json.dumps(dict(crimes.query_signature("2026-09-01", "2026-10-01", 5000), **changes))  # noqa: E731
        for label, change in (
            ("signature since is a number", {"query_signature": crimes_signature(since=7)}),
            ("signature source is a number", {"query_signature": crimes_signature(source=7)}),
            ("signature of another source", {"query_signature": crimes_signature(source=CPD_SOURCE_ID)}),
            ("signature empty", {"query_signature": "{}"}),
            ("signature source only", {"query_signature": '{"source": 5}'}),
            ("signature record type", {"query_signature": crimes_signature(record_type=0)}),
            ("signature page size", {"query_signature": crimes_signature(page_size=-1)}),
            ("signature until before since", {"query_signature": crimes_signature(until="2026-08-01")}),
            ("signature carries a container", {"query_signature": crimes_signature(extra={"a": 1})}),
            ("request interval reversed", {"requested_from": "2026-10-01", "requested_to": "2026-09-01"}),
            ("request date not a date", {"requested_from": "2026-02-30"}),
        ):
            with self.subTest(case=label):
                self.fresh()
                key, run_id = self.claimed(CRIME_SOURCE_ID, "broad")
                before = self.load()
                self.assertIsNotNone(before[key]["last_success_at"])
                self.damage(run_id, **change)
                got = self.load()
                self.assertIsNone(got[key]["last_success_at"])
                self.assertIsNone(got[key]["last_success_run_id"])
                self.assert_safeguards_kept(before, got, key)
        # A reversed success scope in a well-formed state file: no run read an interval backwards.
        self.fresh()
        key, run_id = self.claimed(CRIME_SOURCE_ID, "broad")
        before = self.load()
        self.mutate_state(lambda current: current[key].update(last_success_scope={"since": "2026-10-01", "until": "2026-09-01"}))
        got = self.load()
        self.assertIsNone(got[key]["last_success_at"])
        self.assert_safeguards_kept(before, got, key)

    def test_7_a_20000_deep_cursor_cannot_crash_a_dry_run_or_a_live_one(self):
        self._seed_cpd_coverage_run_at_boundary()
        conn = sqlite3.connect(self.db_path)
        run_id = conn.execute("SELECT id FROM import_runs").fetchone()[0]
        conn.close()
        for column in ("cursor", "query_signature"):
            self.damage(run_id, **{column: DEEP})
            plan = self.dry(sources="cpd")  # plan_cpd_queue -> coverage_run -> load_run -> json.loads
            self.assertIsInstance(plan, dict)
            self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", ["cpd"]))
            self.assertEqual(plan["cadence"]["cpd_cadence"]["latched_fault"]["reason"], "ledger_damaged")
            before = self.rows()
            live = self.live(sources="cpd")
            self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
            self.assertEqual(self.rows(), before)  # no new run
            saved = refresh.load_raw_state(self.db_path)
            self.assertTrue(saved["cpd"]["operator_review_required"])
            os.unlink(refresh.state_path(self.db_path))

    def test_8_an_oversized_state_file_keeps_its_readable_anchors(self):
        state = refresh._empty_state()
        state["crimes"]["last_attempt_at"] = "2026-10-06T11:59:00Z"
        state["last_attempt_at"] = "2026-10-06T11:59:00Z"
        refresh.save_state_atomic(self.db_path, state)
        before = self.load()
        self.write_state(json.dumps(dict(state, note="x" * (refresh._STATE_MAX_BYTES + 1))))
        got = self.load()
        self.assertEqual(got["crimes"]["last_attempt_at"], before["crimes"]["last_attempt_at"])
        self.assertEqual(got["last_attempt_at"], before["last_attempt_at"])
        self.assertTrue(got["crimes"]["operator_review_required"])
        self.assertTrue(got["maintenance_pending"])



class CheckRegressionTests(GateCase):
    """Defects an independent check reproduced against the gates, each written as the check ran it.

    Gate A: a state path that is present but unreadable (a dangling symlink) is damaged, not absent;
    a valid instant is salvaged from a damaged file however many invalid timestamp-shaped strings
    outrank it; a damaged file's anchors include historical ledger activity. Gate B: a run of one
    source never erases the ledger safeguards of the other, and one cell that is not UTF-8 costs
    only that cell, never the readable instants beside it.
    """

    ANCHOR = "2026-10-06T11:59:00Z"

    def fresh(self):
        self.tearDown()
        self.setUp()

    def crime_responder(self, calls):
        def responder(url, timeout, number):
            calls.append(url)
            return orchestration_tests.FakeHandle(
                orchestration_tests._make_crime_schema_json() if "api/views" in url else "[]")

        return responder

    # --- Gate A: a present but unreadable state path ---

    def test_a_present_but_unreadable_state_path_is_damaged_not_absent_and_nothing_is_requested(self):
        for label in ("dangling", "loop", "directory"):
            with self.subTest(link=label):
                self.fresh()
                path = refresh.state_path(self.db_path)
                target = {"dangling": os.path.join(self.temp_dir, "missing-state-target"), "loop": path,
                          "directory": self.temp_dir}[label]
                os.symlink(target, path)
                self.assertTrue(os.path.lexists(path))
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual((read.kind, read.why), ("damaged", "unreadable"))
                loaded = self.load()
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(loaded, key, "state_damaged", None)
                plan = self.dry(sources="crimes")
                self.assertEqual(plan["cadence"]["crimes_cadence"]["latched_fault"]["reason"], "state_damaged")
                self.assertFalse(plan["cadence"]["crimes_cadence"]["due"])
                calls = []
                report = self.live(sources="crimes", opener=orchestration_tests.FakeOpener(self.crime_responder(calls)))
                self.assertEqual(calls, [])
                self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
                saved = refresh.load_raw_state(self.db_path)
                for key in ("crimes", "cpd"):
                    self.assertTrue(saved[key]["operator_review_required"])
                    self.assertEqual(saved[key]["latched_fault"]["reason"], "state_damaged")
                self.assertFalse(os.path.islink(path))  # the atomic save replaced the link, not what it pointed at
        # The operator override still clears it, as it clears any latch.
        self.fresh()
        path = refresh.state_path(self.db_path)
        os.symlink(os.path.join(self.temp_dir, "missing-state-target"), path)
        calls = []
        forced = self.live(sources="crimes", force=True, opener=orchestration_tests.FakeOpener(self.crime_responder(calls)))
        self.assertEqual(forced["status"], "complete")
        self.assertGreater(len(calls), 0)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_missing_state_path_and_a_missing_directory_are_still_absent(self):
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "absent")
        missing = os.path.join(self.temp_dir, "no-such-directory", "vehicles.sqlite")
        self.assertEqual(refresh.classify_state_file(missing).kind, "absent")
        blocker = os.path.join(self.temp_dir, "a-file")
        with open(blocker, "w") as handle:
            handle.write("x")
        self.assertEqual(refresh.classify_state_file(os.path.join(blocker, "vehicles.sqlite")).kind, "absent")

    # --- Gate A: the salvage scan judges every candidate in its buffer ---

    def test_a_valid_instant_behind_any_number_of_invalid_timestamp_shaped_strings_is_salvaged(self):
        for count in (64, 65, 5000):
            with self.subTest(invalid=count):
                self.fresh()
                state = refresh._empty_state()
                state["crimes"]["last_attempt_at"] = self.ANCHOR
                # Every one sorts after the real instant, and none of them is an instant.
                state["note"] = " ".join(
                    "2026-{:02d}-{:02d}T23:59:59Z".format(13 + number // 99, 1 + number % 99) for number in range(count))
                refresh.save_state_atomic(self.db_path, state)
                self.edit_state_text('"maintenance_pending": false', '"maintenance_pending": False')
                with open(refresh.state_path(self.db_path), "rb") as handle:
                    data = handle.read()
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual((read.kind, read.why), ("damaged", "unparseable"))
                self.assertEqual(read.salvaged, oracle_salvage(data))
                self.assertEqual(read.salvaged, refresh._parse_utc_timestamp(self.ANCHOR))
                loaded = self.load()
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(loaded, key, "state_damaged", self.ANCHOR)
                    self.assertEqual(loaded[key]["last_attempt_at"], self.ANCHOR)
                self.assertEqual(loaded["last_attempt_at"], self.ANCHOR)

    def test_the_salvage_scan_judges_every_candidate_of_the_largest_readable_file(self):
        # About 200,000 distinct timestamp-shaped strings fill the largest file Gate A reads, none of them an
        # instant, every one later than the real one at its end: each is judged, none is believed, one is found.
        def candidates():
            for number in range(refresh._STATE_MAX_BYTES // 21 - 8):
                yield "2026-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
                    13 + number % 80, 1 + (number // 80) % 99, (number // 7920) % 24, (number // 190080) % 60, number % 60)

        noise = " ".join(candidates())
        self.write_state(noise.encode())
        read = refresh.classify_state_file(self.db_path)
        self.assertEqual((read.kind, read.why, read.salvaged), ("damaged", "unparseable", None))
        data = (noise + " " + self.ANCHOR).encode()
        self.assertLessEqual(len(data), refresh._STATE_MAX_BYTES)
        self.write_state(data)
        read = refresh.classify_state_file(self.db_path)
        self.assertEqual((read.kind, read.why), ("damaged", "unparseable"))
        self.assertEqual(read.salvaged, refresh._parse_utc_timestamp(self.ANCHOR))
        self.assertEqual(read.salvaged, oracle_salvage(data))

    # --- Gate A: a damaged file is anchored by every readable activity in the ledger ---

    def test_a_damaged_state_is_anchored_by_the_ledgers_historical_activity_but_an_absent_one_is_not(self):
        rows = (
            ("complete", "traversal_complete"), ("failed", "request_failed"), ("failed", "source_fault"),
            ("partial", "budget_reached"),
        )
        damages = (b"{", b"", b"\xff\xff", b'{"version": "refresh-state/9"}', "flip")
        for status, reason in rows:
            for damage in damages:
                with self.subTest(outcome="{}/{}".format(status, reason), damage=repr(damage)):
                    self.fresh()
                    self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), status, reason,
                                     "2026-10-06T10:00:00Z", self.ANCHOR, pages=1)
                    self.assertTrue(self.gate()["ok"])
                    if damage == "flip":
                        refresh.save_state_atomic(self.db_path, refresh._empty_state())
                        self.edit_state_text('"maintenance_pending": false', '"maintenance_pending": False')
                    else:
                        self.write_state(damage)
                    self.assertEqual(refresh.classify_state_file(self.db_path).kind, "damaged")
                    loaded = self.load()
                    self.assert_gate_latch(loaded, "cpd", "state_damaged", self.ANCHOR)
                    self.assertEqual(loaded["cpd"]["last_attempt_at"], self.ANCHOR)
                    self.assertIsNone(loaded["crimes"]["last_attempt_at"])  # that source has no activity of its own
                    self.assertEqual(loaded["last_attempt_at"], self.ANCHOR)
                    plan = self.dry(sources="cpd")
                    self.assertEqual(plan["cadence"]["cpd_cadence"]["latched_fault"], {"reason": "state_damaged", "at": self.ANCHOR})
                    self.assertFalse(plan["cadence"]["cpd_cadence"]["due"])
                    # Maintenance is owed but the source was attempted a minute ago: it waits out the interval,
                    # no request is made, and what the next refresh plans from is still anchored.
                    report = self.live(sources="cpd")
                    self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
                    again = self.load()
                    self.assertEqual(again["cpd"]["last_attempt_at"], self.ANCHOR)
                    self.assertEqual(again["cpd"]["latched_fault"], {"reason": "state_damaged", "at": self.ANCHOR})
        # An absent file is rebuilt from refresh activity only: a historical traversal is not an attempt.
        self.fresh()
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "complete", "traversal_complete",
                         "2026-10-06T10:00:00Z", self.ANCHOR, pages=1)
        loaded = self.load()
        self.assertIsNone(loaded["cpd"]["last_attempt_at"])
        self.assertFalse(loaded["cpd"]["operator_review_required"])
        self.assertFalse(loaded["maintenance_pending"])

    def test_a_damaged_state_over_a_damaged_ledger_keeps_the_later_of_the_two_anchors(self):
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "complete", "traversal_complete",
                         "2026-10-06T10:00:00Z", "2026-10-06T11:00:00Z", pages=1)
        bad = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "request_failed",
                               "2026-10-06T10:00:00Z", "2026-10-06T11:30:00Z", pages=1)
        self.damage(bad, status="UNKNOWN")
        self.write_state(b'{"at": "2026-10-06T11:45:00Z"')
        loaded = self.load()
        self.assert_gate_latch(loaded, "crimes", "ledger_damaged", "2026-10-06T11:45:00Z")
        self.assert_gate_latch(loaded, "cpd", "state_damaged", "2026-10-06T11:45:00Z")

    # --- Gate B: a live run of one source leaves the other's ledger safeguards alone ---

    def test_a_run_of_the_other_source_cannot_erase_what_the_ledger_gate_latched(self):
        modes = (
            ("force", dict(force=True)),
            ("no force", dict()),
        )
        for label, extra in modes:
            for blocked_source, run in (
                (CRIME_SOURCE_ID, dict(sources="cpd", cpd_mode="recheck")),
                (CPD_SOURCE_ID, dict(sources="crimes")),
            ):
                with self.subTest(mode=label, damaged=blocked_source):
                    self.fresh()
                    key, run_id = self._claimed_success(blocked_source, "broad" if blocked_source == CRIME_SOURCE_ID else "incremental")
                    self.damage(run_id, id="garbage")
                    calls = []
                    opener = orchestration_tests.FakeOpener(self.crime_responder(calls))
                    first = self.live(sources=key)
                    self.assertEqual((first["status"], first["reason"]), ("failed", "ledger_damaged"))
                    before = refresh.load_raw_state(self.db_path)
                    self.assertEqual(before[key]["latched_fault"]["reason"], "ledger_damaged")
                    self.assertTrue(before["maintenance_pending"])
                    other = self.live(opener=opener, **dict(run, **extra))
                    self.assertNotEqual(other.get("reason"), "ledger_damaged")  # the other source was not what was blocked
                    self.assertFalse(self.gate()["ok"])  # and the ledger is still damaged
                    after = refresh.load_raw_state(self.db_path)
                    self.assertTrue(after[key]["operator_review_required"], after[key])
                    self.assertEqual(after[key]["latched_fault"]["reason"], "ledger_damaged")
                    self.assertEqual(after[key]["latched_fault"]["at"], before[key]["latched_fault"]["at"])
                    self.assertTrue(after["maintenance_pending"])
                    self.assertIsNone(after[key]["last_success_at"])
        # The latch outlives the repair of the ledger it was raised over.
        self.fresh()
        key, run_id = self._claimed_success(CRIME_SOURCE_ID, "broad")
        self.damage(run_id, id="garbage")
        self.live(sources="crimes")
        self.live(sources="cpd", cpd_mode="recheck", force=True)
        self.damage("garbage", id=run_id)
        self.assertTrue(self.gate()["ok"])
        quiet = self.live(sources="crimes")
        self.assertEqual((quiet["status"], quiet["reason"]), ("skipped", "not_due"))
        self.assertEqual(quiet["cadence"]["crimes_cadence"]["reason"], "operator_review_required")

    # --- Gate B: a cell that is not UTF-8 costs that cell and nothing beside it ---

    def damage_text(self, run_id, **columns):
        """Stores bytes that are not UTF-8 in TEXT columns: one flipped byte leaves the storage class as it was."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA ignore_check_constraints = ON")
            rowid = conn.execute("SELECT rowid FROM import_runs WHERE id = ?", (run_id,)).fetchone()[0]
            for column, raw in columns.items():
                conn.execute("UPDATE import_runs SET {} = CAST(? AS TEXT) WHERE rowid = ?".format(column), (raw, rowid))
                self.assertEqual(conn.execute("SELECT typeof({}) FROM import_runs WHERE rowid = ?".format(column), (rowid,)).fetchone()[0], "text")
            conn.commit()
        finally:
            conn.close()
        self._to_rollback_mode()

    UNDECODABLE = ("id", "source_id", "status", "reason", "started_at", "heartbeat_at", "finished_at", "requested_from",
                   "schema_version", "query_signature", "cursor")

    def test_a_cell_that_is_not_utf8_keeps_the_readable_activity_beside_it(self):
        raw = b'{"a":"\x80"}'
        for column in self.UNDECODABLE:
            for state in ("absent", "truncated", "intact"):
                with self.subTest(column=column, state=state):
                    self.fresh()
                    run_id = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed",
                                              "request_failed", "2026-10-06T11:00:00Z", self.ANCHOR, pages=1)
                    self._set_run(run_id, cursor='{"a":"x"}')
                    if state == "intact":
                        document = refresh._empty_state()
                        document["crimes"]["last_attempt_at"] = "2026-10-06T10:00:00Z"
                        refresh.save_state_atomic(self.db_path, document)
                    elif state == "truncated":
                        self.write_state("{")
                    self.damage_text(run_id, **{column: raw})
                    verdict = self.gate()
                    both = column == "source_id"
                    self.assertFalse(verdict["ok"])
                    self.assertEqual(verdict["sources"], {"crimes", "cpd"} if both else {"crimes"})
                    # The other two activity columns still say 11:59 when one of the three is the damaged cell.
                    self.assertEqual(verdict["latest"].get("crimes"), refresh._parse_utc_timestamp(self.ANCHOR))
                    loaded = self.load()
                    for key in (("crimes", "cpd") if both else ("crimes",)):
                        self.assert_gate_latch(loaded, key, "ledger_damaged", self.ANCHOR)
                        self.assertEqual(loaded[key]["last_attempt_at"], self.ANCHOR)
                    if not both and state != "truncated":
                        self.assertFalse(loaded["cpd"]["operator_review_required"])  # the other source is not affected
                    if state == "truncated" and not both:
                        self.assert_gate_latch(loaded, "cpd", "state_damaged", False)
                    report = self.live(sources="crimes")
                    self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                    saved = refresh.load_raw_state(self.db_path)
                    self.assertEqual(saved["crimes"]["last_attempt_at"], self.ANCHOR)
                    self.assertEqual(saved["crimes"]["latched_fault"], {"reason": "ledger_damaged", "at": self.ANCHOR})
                    self.assertTrue(saved["maintenance_pending"])

    def test_a_marker_that_is_not_utf8_is_one_damaged_marker_and_the_runs_beside_it_still_anchor(self):
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete", "traversal_complete",
                         "2026-10-06T11:00:00Z", self.ANCHOR, pages=1)
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, CAST(? AS TEXT))",
                     (db.RESET_KEY_PREFIX + CRIME_SOURCE_ID, b"\x80"))
        conn.commit()
        conn.close()
        self._to_rollback_mode()
        verdict = self.gate()
        self.assertEqual((verdict["ok"], verdict["sources"]), (False, {"crimes"}))
        self.assertEqual(verdict["latest"]["crimes"], refresh._parse_utc_timestamp(self.ANCHOR))
        self.assert_gate_latch(self.load(), "crimes", "ledger_damaged", self.ANCHOR)


class LifecycleRegressionTests(GateCase):
    """Defects an independent check reproduced in how the gates are carried through a live refresh.

    Ownership: a row whose source disagrees with its own signature does not say whose it is, so it can
    prove nothing about either source, and a source whose state names a run that only an invalid row
    holds is latched however that row is attributed. Lifecycle: what a gate latched for a source this
    invocation does not request is saved under the workflow lock before any return that is not a
    block, and before any step (the backup) that can fail; what a preflight latched is not forgotten
    when the state is read again under the lock. Each is written as the check ran it.
    """

    fresh = CheckRegressionTests.fresh
    crime_responder = CheckRegressionTests.crime_responder
    FLIPS = ((CRIME_SOURCE_ID, "broad", ()), (CPD_SOURCE_ID, "incremental", ()), (CPD_SOURCE_ID, "recheck", ("2026-10-05",)))

    @staticmethod
    def other(source_id):
        return CPD_SOURCE_ID if source_id == CRIME_SOURCE_ID else CRIME_SOURCE_ID

    def fault_run(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT id FROM import_runs WHERE reason = 'schema_changed'").fetchone()[0]
        finally:
            conn.close()

    def refused(self, *args):
        raise AssertionError("a blocked refresh must not back up")

    # --- ownership ---

    def test_a_row_whose_source_disagrees_with_its_signature_blocks_both_sources_and_erases_nothing(self):
        for source_id, kind, dates in self.FLIPS:
            for which in ("success", "fault"):
                with self.subTest(source=source_id, kind=kind, row=which):
                    self.fresh()
                    key, success = self._claimed_success(source_id, kind, dates)
                    before = self.load()
                    self.assertTrue(before[key]["operator_review_required"])
                    self.damage(success if which == "success" else self.fault_run(), source_id=self.other(source_id))
                    gate = self.gate()
                    self.assertEqual((gate["ok"], gate["sources"]), (False, {"crimes", "cpd"}))
                    self.assertIn("query_signature", gate["defects"])
                    self.assertEqual(gate["invalid_ids"], sorted(gate["invalid_ids"]))
                    json.dumps(dict(gate, sources=sorted(gate["sources"])))  # a verdict is data: it serializes
                    after = self.load()
                    for name in ("crimes", "cpd"):
                        self.assert_gate_latch(after, name, "ledger_damaged", False)
                    self.assertEqual(after[key]["last_attempt_at"], before[key]["last_attempt_at"])
                    for requested in ("both", key):
                        plan = self.dry(sources=requested, cpd_mode="incremental")
                        self.assertEqual((plan["status"], plan["reason"]), ("blocked", "ledger_damaged"))
                        self.assertIn(key, plan["blocked_sources"])
                        cadence = plan["cadence"][key + "_cadence"]
                        self.assertEqual((cadence["due"], cadence["reason"]), (False, "operator_review_required"))

    def test_a_row_whose_source_disagrees_with_its_signature_lets_no_live_run_request_anything(self):
        for source_id, kind, dates in self.FLIPS:
            with self.subTest(source=source_id, kind=kind):
                self.fresh()
                key, success = self._claimed_success(source_id, kind, dates)
                before = self.load()
                self.damage(success, source_id=self.other(source_id))
                calls = []
                report = self.live(sources=key, opener=orchestration_tests.FakeOpener(self.crime_responder(calls)),
                                   backup_runner=self.refused, cpd_mode="incremental")
                self.assertEqual((report["status"], report["reason"], report["blocked"]), ("failed", "ledger_damaged", True))
                self.assertEqual(calls, [])
                saved = refresh.load_raw_state(self.db_path)
                for name in ("crimes", "cpd"):
                    self.assert_gate_latch(saved, name, "ledger_damaged", False)
                self.assertEqual(saved[key]["last_attempt_at"], before[key]["last_attempt_at"])
                self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_run_a_state_names_is_not_disproven_by_an_invalid_row_whatever_that_row_says_it_belongs_to(self):
        # The owner and the signature are both damaged, so nothing in the row disagrees with itself:
        # the source whose state names the run is the claimant, and is latched with it.
        for source_id, kind, dates in self.FLIPS:
            for signature in ("not json", "[]", "{}", '{"source": "nothing"}'):
                with self.subTest(source=source_id, kind=kind, signature=signature):
                    self.fresh()
                    key, success = self._claimed_success(source_id, kind, dates)
                    before = self.load()
                    self.damage(success, source_id=self.other(source_id), query_signature=signature)
                    self.assertEqual(self.gate()["sources"], {"crimes" if self.other(source_id) == CRIME_SOURCE_ID else "cpd"})
                    after = self.load()
                    self.assert_gate_latch(after, key, "ledger_damaged", False)
                    self.assertEqual(after[key]["last_attempt_at"], before[key]["last_attempt_at"])
                    self.assertEqual(self.dry(sources=key)["status"], "blocked")

    def test_an_invalid_row_of_the_other_source_that_the_state_does_not_name_blocks_only_its_own(self):
        key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
        cpd_run = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "failed", "request_failed",
                                   "2026-10-03T01:00:00Z", "2026-10-03T02:00:00Z", pages=1)
        self.damage(cpd_run, status="UNKNOWN")
        self.assertEqual(self.gate()["sources"], {"cpd"})
        after = self.load()
        self.assertEqual(after["crimes"]["latched_fault"]["reason"], "schema_changed")  # untouched: not named by the damage
        self.assertEqual(after["cpd"]["latched_fault"]["reason"], "ledger_damaged")

    def test_a_flipped_row_with_no_state_file_anchors_and_latches_both_sources(self):
        run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "schema_changed",
                               "2026-10-04T01:00:00Z", "2026-10-05T01:00:00Z", pages=1)
        self.damage(run, source_id=CPD_SOURCE_ID)
        self.assertFalse(os.path.exists(refresh.state_path(self.db_path)))
        gate = self.gate()
        self.assertEqual(gate["sources"], {"crimes", "cpd"})
        stamp = refresh._parse_utc_timestamp("2026-10-05T01:00:00Z")
        self.assertEqual((gate["latest"]["crimes"], gate["latest"]["cpd"]), (stamp, stamp))  # whose it was is not known
        state = self.load()
        for name in ("crimes", "cpd"):
            self.assert_gate_latch(state, name, "ledger_damaged", "2026-10-05T01:00:00Z")
            self.assertEqual(state[name]["last_attempt_at"], "2026-10-05T01:00:00Z")

    # --- what the gate latched for a source this invocation does not request ---

    def not_due_state(self, **crimes):
        state = refresh._empty_state()
        state["last_attempt_at"] = self.ANCHOR
        state["cpd"]["last_attempt_at"] = self.ANCHOR
        state["crimes"].update(crimes)
        refresh.save_state_atomic(self.db_path, state)

    ANCHOR = "2026-10-06T11:59:00Z"

    def test_a_not_due_tick_of_the_other_source_saves_the_latch_it_observed(self):
        run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "request_failed",
                               "2026-10-06T11:00:00Z", self.ANCHOR, pages=1)
        self.not_due_state()
        self.damage(run, status="CORRUPT")
        report = self.live(sources="cpd", backup_runner=self.refused)
        self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
        self.assertFalse(report["writes_performed"])
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "crimes", "ledger_damaged", self.ANCHOR)
        self.assertEqual(saved["crimes"]["last_attempt_at"], self.ANCHOR)
        self.assertFalse(saved["cpd"]["operator_review_required"])  # the requested source was healthy and not due
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        # The ledger being repaired afterwards does not release it: only an operator's run does.
        self.damage(run, status="failed")
        self.assertTrue(self.gate()["ok"])
        self.assertTrue(self.load()["crimes"]["operator_review_required"])
        # A second tick saves the same state, so a damaged ledger costs a quiet tick nothing it would keep rewriting.
        first = self.state_text()
        self.damage(run, status="CORRUPT")
        self.assertEqual(self.live(sources="cpd", backup_runner=self.refused)["reason"], "not_due")
        self.assertEqual(self.state_text(), first)

    def test_a_dry_run_reports_a_latch_of_the_other_source_and_saves_nothing(self):
        run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "request_failed",
                               "2026-10-06T11:00:00Z", self.ANCHOR, pages=1)
        self.not_due_state()
        self.damage(run, status="CORRUPT")
        before = self.state_text()
        plan = self.dry(sources="cpd")
        self.assertEqual((plan["status"], plan["reason"]), ("planned", "not_due"))
        self.assertEqual(self.state_text(), before)

    def test_unrequested_damage_is_saved_when_the_requested_source_is_not_due_and_maintenance_is_not_owed(self):
        crime = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "partial", "budget_reached",
                                 "2026-10-06T11:00:00Z", self.ANCHOR)
        cpd_run = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "failed", "request_failed",
                                   "2026-10-05T00:00:00Z", "2026-10-05T01:00:00Z")
        state = refresh._empty_state()
        state.update(last_attempt_at=self.ANCHOR, last_attempt_scope={"sources": "crimes", "interval_days": 1})
        state["crimes"].update(last_attempt_at=self.ANCHOR, last_attempt_run_id=crime,
                               last_attempt_scope={"since": "2026-09-01", "until": "2026-10-01"})
        refresh.save_state_atomic(self.db_path, state)
        self.assertFalse(refresh._maintenance_owed(self.load(), 1, NOW))
        self.damage(cpd_run, status="damaged")
        self.assertEqual(self.gate()["sources"], {"cpd"})
        report = self.live(sources="crimes", backup_runner=self.refused)
        self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
        saved = refresh.load_raw_state(self.db_path)
        self.assertTrue(saved["cpd"]["operator_review_required"])
        self.assertEqual(saved["cpd"]["latched_fault"]["reason"], "ledger_damaged")
        self.assertTrue(saved["maintenance_pending"])
        self.damage(cpd_run, status="failed")
        self.assertTrue(self.load()["cpd"]["operator_review_required"])

    def test_unrequested_damage_is_saved_before_the_backup_of_the_other_source_can_fail(self):
        run = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "failed", "request_failed",
                               "2026-10-05T00:00:00Z", "2026-10-05T01:00:00Z")
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        self.damage(run, status="damaged")

        def failed_backup(*args):
            raise refresh.RefreshError("synthetic unavailable backup destination", reason="backup_failed")

        with self.assertRaises(refresh.RefreshError) as raised:
            self.live(sources="crimes", backup_runner=failed_backup)
        self.assertEqual(raised.exception.reason, "backup_failed")
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "cpd", "ledger_damaged", "2026-10-05T01:00:00Z")
        self.assertEqual(saved["cpd"]["last_attempt_at"], "2026-10-05T01:00:00Z")
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_maintenance_only_tick_saves_what_the_gate_latched_for_the_other_source_before_it_backs_up(self):
        run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "request_failed",
                               "2026-10-03T01:00:00Z", "2026-10-04T00:00:00Z", pages=1)
        state = refresh._empty_state()
        state.update(maintenance_pending=True, last_attempt_at="2026-10-04T00:00:00Z")
        state["cpd"]["last_attempt_at"] = self.ANCHOR  # cpd is not due; the maintenance pending since the 4th is
        refresh.save_state_atomic(self.db_path, state)
        self.damage(run, status="CORRUPT")

        def failed_backup(*args):
            raise refresh.RefreshError("synthetic unavailable backup destination", reason="backup_failed")

        with self.assertRaises(refresh.RefreshError):
            self.live(sources="cpd", backup_runner=failed_backup)
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "crimes", "ledger_damaged", "2026-10-04T00:00:00Z")

    # --- what a preflight latched ---

    def test_a_planner_failure_in_the_preflight_is_not_forgotten_when_the_state_is_read_under_the_lock(self):
        cases = (("plan_crime_scope", "crimes", {}), ("plan_cpd_queue", "cpd", {"cpd_mode": "recheck"}),
                 ("plan_cpd_incremental", "cpd", {"cpd_mode": "incremental"}))
        for planner, key, extra in cases:
            with self.subTest(planner=planner):
                self.fresh()
                real, calls, requests = getattr(refresh, planner), [], []

                def once(*args, **kwargs):
                    calls.append(1)
                    if len(calls) == 1:
                        raise ValueError("synthetic transient ledger parser failure")
                    return real(*args, **kwargs)

                with mock.patch.object(refresh, planner, side_effect=once):
                    report = self.live(sources=key, opener=orchestration_tests.FakeOpener(self.crime_responder(requests)),
                                       backup_runner=self.refused, **extra)
                self.assertEqual((report["status"], report["reason"], report["blocked_sources"]), ("failed", "ledger_damaged", [key]))
                self.assertEqual(requests, [])
                self.assertEqual(len(calls), 1)  # a source that is blocked is not planned again
                saved = refresh.load_raw_state(self.db_path)
                self.assert_gate_latch(saved, key, "ledger_damaged", False)
                self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_preflight_latch_keeps_the_anchor_the_preflight_found_when_the_state_changes_before_the_lock(self):
        key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
        real, loads, calls = refresh._load_gated_state, [], []

        def moved(conn, db_path, now_epoch=None, **kwargs):
            loads.append(1)
            if len(loads) == 2:  # between the preflight and the lock another writer saved a state with no anchor
                refresh.save_state_atomic(db_path, refresh._empty_state())
            return real(conn, db_path, now_epoch, **kwargs)

        def broken(*args, **kwargs):
            calls.append(1)
            raise ValueError("synthetic transient ledger parser failure")

        with mock.patch.object(refresh, "_load_gated_state", side_effect=moved), \
                mock.patch.object(refresh, "plan_crime_scope", side_effect=broken):
            report = self.live(sources="crimes", force=True, backup_runner=self.refused)
        self.assertEqual((len(loads), len(calls)), (2, 1))
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "crimes", "ledger_damaged", False)
        self.assertEqual(saved["crimes"]["last_attempt_at"], "2026-10-02T02:00:00Z")  # what the preflight read, kept


class BoundedJsonTests(unittest.TestCase):
    """The pre-scan every stored JSON text passes before ``json`` sees it: iterative, bounded, finite."""

    UNREADABLE = refresh._UNREADABLE

    def read(self, text, chars=10 ** 6, depth=32):
        return refresh._bounded_json(text, chars, depth)

    def test_it_reads_what_json_reads_within_its_bounds(self):
        text = '{"a": [1, 2.5, -3e2, true, null, "x[[[{"], "b": {"c": "\\"[", "d": "NaN"}}'
        self.assertEqual(self.read(text), json.loads(text))
        self.assertEqual(self.read('{"a":' * 32 + "0" + "}" * 32), json.loads('{"a":' * 32 + "0" + "}" * 32))
        self.assertEqual(self.read("1" * 64), int("1" * 64))

    def test_depth_size_and_finiteness_are_refused_before_json_runs(self):
        for label, text in (
            ("33 levels", '{"a":' * 33 + "0" + "}" * 33), ("a 20,000 deep bomb", DEEP), ("NaN", "NaN"),
            ("-Infinity", '{"a": -Infinity}'), ("Infinity", "[Infinity]"), ("overflow", "[1e999]"),
            ("a number of 65 digits", "[" + "1" * 65 + "]"), ("unterminated string", '{"a": "x'),
            ("a trailing comma", "[1,]"), ("an empty text", ""), ("a lone quote", '"'),
        ):
            with self.subTest(case=label):
                self.assertIs(self.read(text), self.UNREADABLE)
        self.assertIs(self.read("[" + "0," * 100 + "0]", chars=50), self.UNREADABLE)  # too long
        for value in (None, 5, b"{}", ["x"], object()):
            self.assertIs(self.read(value), self.UNREADABLE)

    def test_an_object_that_names_a_member_twice_is_unreadable_at_every_depth(self):
        for label, text in (
            ("at the top", '{"a": 1, "a": 1}'), ("with another value", '{"a": 1, "a": 2}'),
            ("one level down", '{"a": {"b": 1, "b": 2}}'), ("in a list", '[{"a": 1, "a": 2}]'),
            ("three levels down", '{"a": [{"b": [{"c": 1, "c": 1}]}]}'),
            ("at the depth limit", '{"a":' * 31 + '{"b": 1, "b": 1}' + "}" * 31),
            ("one name unescaped", '{"a": 1, "\\u0061": 2}'), ("both names escaped", '{"\\u0061": 1, "\\u0061": 2}'),
            ("an escaped and a raw letter", '{"\\u00e9": 1, "\u00e9": 2}'),
            ("a surrogate pair and the character", '{"\\ud83d\\ude00": 1, "\U0001f600": 2}'),
            ("an escaped slash", '{"a\\/b": 1, "a/b": 2}'), ("an empty name twice", '{"": 1, "": 2}'),
        ):
            with self.subTest(case=label):
                self.assertIs(self.read(text), self.UNREADABLE)
        for label, text in (
            ("the same name in sibling objects", '{"a": {"x": 1}, "b": {"x": 2}}'),
            ("the same name in a list of objects", '[{"a": 1}, {"a": 2}]'),
            ("names that differ in case", '{"a": 1, "A": 2}'), ("names that differ by a character", '{"a": 1, "a ": 2}'),
            ("a name and a value that are equal", '{"a": "a", "b": {"a": "a"}}'),
            ("the depth limit without a repeat", '{"a":' * 31 + '{"b": 1, "c": 1}' + "}" * 31),
        ):
            with self.subTest(case=label):
                self.assertEqual(self.read(text), json.loads(text))

    def test_the_scan_is_iterative_and_each_character_is_read_once(self):
        # Under a recursion limit that a recursive reader of 10,000 levels would exceed at once.
        limit = sys.getrecursionlimit()
        depth = len(inspect.stack(0))
        sys.setrecursionlimit(depth + 40)
        try:
            self.assertIs(self.read("[" * 10000 + "]" * 10000), self.UNREADABLE)
            self.assertIs(self.read('{"a":' * 10000), self.UNREADABLE)
        finally:
            sys.setrecursionlimit(limit)
        # Texts built to make a backtracking scan quadratic (strings that never end, full of escaped quotes
        # or backslashes, and quote after quote) are refused in a single pass.
        started = time.monotonic()
        for text in ('"' + '\\"' * 300000, '"' + "\\" * 600001, '["' * 300000, '"a' * 300000 + '"', '"' * 600001):
            self.assertIs(self.read(text, chars=10 ** 7, depth=10 ** 7), self.UNREADABLE)
        self.assertLess(time.monotonic() - started, 5)


# --- Gate B ---------------------------------------------------------------------------------------

WRITER_SCAN = re.compile(
    r"""(?:finish_run\(\s*\w+,\s*\w+,\s*|status,\s*reason\s*=\s*|_End\(|return\s*\(?)"""
    r"""\s*"(running|partial|complete|failed|unavailable)"\s*,\s*("\w+"|REASON_\w+)"""
)


def reason_text(module, token):
    return token.strip('"') if token.startswith('"') else getattr(module, token)


class LedgerRowTableTests(GateCase):
    """Gate B, one column class at a time, on rows shaped the way every writer shapes them."""

    def build(self):
        recheck_cursor = json.dumps({"dates": {"2026-10-05": {"status": "verified"}}, "totals": {}})
        rows = {
            "crimes": self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                                       "traversal_complete", "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1),
            "incremental": self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "failed",
                                            "request_failed", "2026-10-02T01:00:00Z", "2026-10-02T02:00:00Z", pages=2),
            "recheck": self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "complete",
                                        "no_results", "2026-10-03T01:00:00Z", "2026-10-03T02:00:00Z"),
        }
        self._set_run(rows["recheck"], cursor=recheck_cursor)
        return rows

    SOURCE = {"crimes": {"crimes"}, "incremental": {"cpd"}, "recheck": {"cpd"}}
    BAD_INSTANTS = (
        ("not an instant", "garbage"), ("space instead of T", "2026-10-01 01:00:00"),
        ("seconds 61", "2026-10-01T01:00:61Z"), ("month 13", "2026-13-01T01:00:00Z"),
        ("day 30 of February", "2026-02-30T01:00:00Z"), ("unpadded", "2026-10-1T01:00:00Z"),
        ("lowercase z", "2026-10-01T01:00:00z"), ("offset instead of Z", "2026-10-01T01:00:00+00:00"),
        ("blob", b"2026-10-01T01:00:00Z"), ("number", 5), ("empty", ""), ("fraction of a second", "2026-10-01T01:00:00.5Z"),
    )
    BAD_COUNTS = (("negative", -1), ("fraction", 0.5), ("text", "x"), ("blob", b"x"), ("infinity", float("inf")),
                  ("negative infinity", float("-inf")))
    BAD_DATES = (("not a date", "garbage"), ("February 30", "2026-02-30"), ("a datetime", "2026-10-01T00:00:00"),
                 ("blob", b"x"), ("number", 5), ("empty", ""), ("month 0", "2026-00-10"))
    BAD_SIGNATURES = (
        ("empty text", ""), ("not json", "not json"), ("an array", "[]"), ("json null", "null"), ("a number", "7"),
        ("a string", '"x"'), ("an empty object", "{}"), ("source of nothing", '{"source": "nothing"}'),
        ("source a number", '{"source": 5}'), ("depth bomb", DEEP), ("NaN", "NaN"),
        ("page size NaN", '{"source": "@", "page_size": NaN}'), ("page size overflow", '{"source": "@", "page_size": 1e999}'),
        ("page size zero", '{"source": "@", "page_size": 0}'), ("page size true", '{"source": "@", "page_size": true}'),
        ("a nested object", '{"source": "@", "x": {"y": 1}}'), ("a list value", '{"source": "@", "x": [1]}'),
        ("since a number", '{"source": "@", "since": 7}'), ("until not a date", '{"source": "@", "until": "x"}'),
        ("reversed dates", '{"source": "@", "since": "2026-10-02", "until": "2026-10-01"}'),
        ("record type a number", '{"source": "@", "record_type": 0}'),
        ("a number bomb", '{"source": "@", "page_size": 1' + "0" * 100 + "}"),
        ("too large", '{"source": "@", "pad": "' + "x" * (refresh._LEDGER_SIGNATURE_MAX_CHARS + 1) + '"}'),
        ("a blob", b'{"source": "@"}'),
        ("a repeated member", '{"source": "@", "source": "@"}'),
        ("a repeated member after unescaping", '{"source": "@", "\\u0073ource": "@"}'),
        ("a repeated scalar member", '{"source": "@", "page_size": 5000, "page_size": 5000}'),
    )
    BAD_CURSORS = (
        ("not json", "not json"), ("an array", "[]"), ("json null", "null"), ("a number", "7"), ("a string", '"x"'),
        ("depth bomb", DEEP), ("NaN", "NaN"), ("NaN value", '{"a": NaN}'), ("Infinity value", '{"a": Infinity}'),
        ("-Infinity value", '{"a": -Infinity}'), ("overflowing float", '{"a": 1e999}'), ("a number bomb", '{"a": 1' + "0" * 100 + "}"),
        ("33 levels", '{"a":' * 33 + "0" + "}" * 33), ("a blob", b"{}"), ("empty text", ""),
        ("too large", '{"a": "' + "x" * (refresh._LEDGER_CURSOR_MAX_CHARS + 1) + '"}'),
        ("unterminated string", '{"a": "x'),
        ("a repeated member", '{"a": 1, "a": 1}'),
        ("a repeated member after unescaping", '{"a": 1, "\\u0061": 1}'),
        ("a repeated member at depth", '{"a": {"b": 1, "b": 1}}'),
        ("a repeated member in a list", '{"a": [{"b": 1, "b": 1}]}'),
    )

    def invalid_cases(self):
        """(column(s), label, values) the gate must refuse, on any row."""
        cases = []
        add = lambda column, label, **values: cases.append((column, label, values))  # noqa: E731
        for label, value in (("not a uuid", "garbage"), ("uuid1 shape", "6fa459ea-ee8a-11ec-8ea0-0242ac120002"),
                             ("uppercase", "6FA459EA-EE8A-4CA3-9B2D-0242AC120002"), ("a number", 7), ("a blob", b"x"),
                             ("NULL", None), ("empty", ""), ("braced", "{6fa459ea-ee8a-4ca3-9b2d-0242ac120002}"),
                             ("variant 0", "6fa459ea-ee8a-4ca3-0b2d-0242ac120002"), ("too long", "a" * 5000)):
            add("id", "id " + label, id=value)
        for label, value in (("status unknown", "UNKNOWN"), ("status case", "Complete"), ("status blob", b"x"),
                             ("status empty", ""), ("status number", 5)):
            add("status", label, status=value)
        for label, value in (("reason a number", 7), ("reason a blob", b"x"), ("reason nobody writes", "a_reason_nobody_writes"),
                             ("reason case", "TRAVERSAL_COMPLETE"), ("reason empty", "")):
            add("outcome", label, reason=value)  # a reason is only read beside its status
        add("reason", "reason too long", reason="r" * 5000)
        for status, reason in (("failed", "access_denied"), ("unavailable", "schema_changed"), ("failed", None),
                               ("partial", "garbage"), ("running", "schema_changed"), ("running", "interrupted"),
                               ("complete", "budget_reached"), ("complete", None), ("partial", "traversal_complete"),
                               ("failed", "traversal_complete"), ("unavailable", "request_failed"), ("partial", None)):
            add("outcome", "pair {}/{}".format(status, reason), status=status, reason=reason)
        for column in ("started_at", "heartbeat_at", "finished_at"):
            for label, value in self.BAD_INSTANTS:
                add(column, "{} {}".format(column, label), **{column: value})
        add("started_at", "start in 2099", started_at="2099-01-01T00:00:00Z")
        add("started_at", "start two days ahead", started_at=refresh._format_instant(int(time.time()) + 2 * 86400))
        for column in ("pages_committed", "rows_seen", "rows_written"):
            for label, value in self.BAD_COUNTS:
                add(column, "{} {}".format(column, label), **{column: value})
        for label, value in (("zero", 0), ("negative", -1), ("fraction", 0.5), ("text", "x"), ("blob", b"x")):
            add("page_budget", "page budget " + label, page_budget=value)
        for column in ("requested_from", "requested_to"):
            for label, value in self.BAD_DATES:
                add(column, "{} {}".format(column, label), **{column: value})
        add("requested_range", "interval reversed", requested_from="2026-10-02", requested_to="2026-10-01")
        for label, value in (("empty", ""), ("a blob", b"1"), ("too long", "v" * 5000)):
            add("schema_version", "schema version " + label, schema_version=value)
        for label, value in self.BAD_CURSORS:
            add("cursor", "cursor " + label, cursor=value)
        return cases

    def signature_cases(self, source_id):
        return [(label, value.replace("@", source_id) if isinstance(value, str) else value)
                for label, value in self.BAD_SIGNATURES]

    def test_every_column_class_is_validated_and_attributed_to_the_source_it_can_affect(self):
        rows = self.build()
        checked = 0
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA ignore_check_constraints = ON")
        try:
            self.assertTrue(refresh.check_ledger_integrity(conn, NOW)["ok"])
            for name, run_id in rows.items():
                source_id = CRIME_SOURCE_ID if name == "crimes" else CPD_SOURCE_ID
                rowid = conn.execute("SELECT rowid FROM import_runs WHERE id = ?", (run_id,)).fetchone()[0]
                original = dict(conn.execute("SELECT * FROM import_runs WHERE rowid = ?", (rowid,)).fetchone())
                cases = self.invalid_cases() + [("query_signature", "signature " + label, {"query_signature": value})
                                                for label, value in self.signature_cases(source_id)]
                for column, label, values in cases:
                    with self.subTest(row=name, case=label):
                        for field, value in values.items():
                            conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(field), (value, rowid))
                        verdict = refresh.check_ledger_integrity(conn, NOW)
                        self.assertFalse(verdict["ok"], label)
                        self.assertIn(column, verdict["defects"], (label, verdict["defects"]))
                        self.assertEqual(verdict["sources"], self.SOURCE[name], label)
                        for field in values:
                            conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(field),
                                         (original[field], rowid))
                        checked += 1
                # An unregistered source is damage to both, whatever else the row holds.
                for label, value in (("unknown", "damaged-source"), ("case", "Chicago-Crimes"), ("blob", b"x"),
                                     ("empty", ""), ("number", 5), ("too long", "s" * 5000)):
                    with self.subTest(row=name, case="source " + label):
                        conn.execute("UPDATE import_runs SET source_id = ? WHERE rowid = ?", (value, rowid))
                        verdict = refresh.check_ledger_integrity(conn, NOW)
                        self.assertFalse(verdict["ok"])
                        self.assertIn("source_id", verdict["defects"])
                        self.assertEqual(verdict["sources"], {"crimes", "cpd"})
                        conn.execute("UPDATE import_runs SET source_id = ? WHERE rowid = ?", (original["source_id"], rowid))
                        checked += 1
                self.assertTrue(refresh.check_ledger_integrity(conn, NOW)["ok"], name)
        finally:
            conn.close()
        self.assertGreater(checked, 400)

    def test_what_a_writer_produces_is_accepted(self):
        rows = self.build()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            valid = (
                ("page budget none", {"page_budget": None}), ("page budget one", {"page_budget": 1}),
                ("page budget large", {"page_budget": 10 ** 12}), ("requests none", {"requested_from": None, "requested_to": None}),
                ("requests ordered", {"requested_from": "2026-09-01", "requested_to": "2026-10-01"}),
                ("one day", {"requested_from": "2026-09-01", "requested_to": "2026-09-01"}),
                ("open ended", {"requested_from": "2026-09-01", "requested_to": None}),
                ("cursor none", {"cursor": None}), ("cursor empty object", {"cursor": "{}"}),
                ("cursor nested like a recheck", {"cursor": json.dumps({"dates": {"d": {"status": "verified", "x": [1, 2]}}, "totals": {}})}),
                ("cursor at the depth limit", {"cursor": '{"a":' * 32 + "0" + "}" * 32}),
                ("cursor with floats and exponents", {"cursor": '{"a": 1.5, "b": -2e-3, "c": 1E+5, "d": "NaN", "e": "[[[["}'}),
                ("a long real cursor", {"cursor": json.dumps({"pages": ["x" * 50] * 480})}),
                ("finish none", {"finished_at": None}),
                ("counters zero", {"pages_committed": 0, "rows_seen": 0, "rows_written": 0}),
                ("counters large", {"pages_committed": 10 ** 15, "rows_seen": 10 ** 15, "rows_written": 10 ** 15}),
                ("another schema version", {"schema_version": "2"}),
                ("a start an hour ahead", {"started_at": refresh._format_instant(int(time.time()) + 3600)}),
                ("a minimal signature", {"query_signature": json.dumps({"source": CRIME_SOURCE_ID})}),
                ("a signature with more scalars", {"query_signature": json.dumps({"source": CRIME_SOURCE_ID, "mode": "x", "extra": 1, "flag": True, "none": None})}),
            )
            for name, run_id in rows.items():
                rowid = conn.execute("SELECT rowid FROM import_runs WHERE id = ?", (run_id,)).fetchone()[0]
                original = dict(conn.execute("SELECT * FROM import_runs WHERE rowid = ?", (rowid,)).fetchone())
                for label, values in valid:
                    if "signature" in label and name != "crimes":
                        continue
                    with self.subTest(row=name, case=label):
                        for field, value in values.items():
                            conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(field), (value, rowid))
                        verdict = refresh.check_ledger_integrity(conn, NOW)
                        self.assertTrue(verdict["ok"], (label, verdict["defects"]))
                        self.assertEqual(verdict["sources"], set())
                        for field in values:
                            conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(field), (original[field], rowid))
        finally:
            conn.close()

    def test_the_whole_writer_vocabulary_passes_and_nothing_else_does(self):
        """Every (status, reason) a writer ends a run with is accepted, whichever source's run it is."""
        shapes = (
            (CRIME_SOURCE_ID, "broad"), (CPD_SOURCE_ID, "historical"), (CPD_SOURCE_ID, "recheck"),
            (CPD_SOURCE_ID, "incremental"),
        )
        for source_id, kind in shapes:
            for status, reason in sorted(refresh._WRITER_OUTCOMES, key=repr):
                with self.subTest(source=source_id, kind=kind, outcome="{}/{}".format(status, reason)):
                    self.tearDown()
                    self.setUp()
                    run_id = self._ledger_run(source_id, self._signature(source_id, kind), "partial", "interrupted",
                                              "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z")
                    self.damage(run_id, status=status, reason=reason)
                    self.assertTrue(self.gate()["ok"])
        # What the live ledger holds, written the way its writers write it, passes untouched.
        for source_id, kind, status, reason in REAL_PAIRS:
            with self.subTest(live=True, source=source_id, outcome="{}/{}".format(status, reason)):
                self.tearDown()
                self.setUp()
                self._ledger_run(source_id, self._signature(source_id, kind), status, reason,
                                 "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=3, written=40)
                self.assertTrue(self.gate()["ok"])

    def test_the_vocabulary_is_what_the_writers_in_the_package_write(self):
        """Derived from the code: every literal pair a writer ends a run with, and nothing it does not write."""
        package = os.path.dirname(refresh.__file__)
        found = set()
        for name in sorted(os.listdir(package)):
            if not name.endswith(".py"):
                continue
            module = importlib.import_module("ingestion." + name[:-3])
            with open(os.path.join(package, name), encoding="utf-8") as handle:
                for status, token in WRITER_SCAN.findall(handle.read()):
                    found.add((status, reason_text(module, token)))
        found.add(("running", None))  # start_run writes it, with no reason
        self.assertEqual(found, set(refresh._WRITER_OUTCOMES))
        # And no pair outside the set is ever accepted.
        for status in ("running", "partial", "complete", "failed", "unavailable"):
            for reason in (None, "budget_reached", "interrupted", "traversal_complete", "no_results", "overlap_reached",
                           "schema_changed", "access_denied", "request_failed", "source_fault", "baseline_invalid",
                           "ordering_unverified", "resume_unverified", "dates_unverified", "refresh_complete", "x"):
                self.assertEqual((status, reason) in refresh._WRITER_OUTCOMES, (status, reason) in found, (status, reason))

    def test_a_valid_reset_retires_what_it_covers_and_an_invalid_one_retires_nothing(self):
        rows = self.build()
        # Damage the oldest crimes row and the oldest cpd row, then retire them with a real reset.
        self.damage(rows["crimes"], status="UNKNOWN")
        self.damage(rows["incremental"], started_at="garbage")
        self.assertEqual(self.gate()["sources"], {"crimes", "cpd"})
        conn = db.connect(self.db_path)
        try:
            db.delete_source_rows(conn, CRIME_SOURCE_ID)
        finally:
            conn.close()
        self._to_rollback_mode()
        verdict = self.gate()
        self.assertEqual(verdict["sources"], {"cpd"})  # the crimes reset retired the crimes row only
        conn = db.connect(self.db_path)
        try:
            db.delete_source_rows(conn, CPD_SOURCE_ID)
        finally:
            conn.close()
        self._to_rollback_mode()
        self.assertTrue(self.gate()["ok"])
        # A run that starts after the reset is validated again.
        late = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "partial", "budget_reached",
                                "2026-10-05T01:00:00Z", "2026-10-05T02:00:00Z")
        self.assertTrue(self.gate()["ok"])
        self.damage(late, cursor="not json")
        self.assertEqual(self.gate()["sources"], {"crimes"})

    def test_an_invalid_reset_marker_is_damage_and_retires_nothing(self):
        for marker in ("abc", "999999", "1.5", "-1", " 1 ", "1_0", "", "+1", "01", "١", "0x1", "1" * 40, b"1"):
            for source_id, key in ((CRIME_SOURCE_ID, "crimes"), (CPD_SOURCE_ID, "cpd")):
                with self.subTest(marker=repr(marker), source=key):
                    self.tearDown()
                    self.setUp()
                    rows = self.build()
                    self.damage(rows["crimes" if key == "crimes" else "incremental"], status="UNKNOWN")
                    conn = sqlite3.connect(self.db_path)
                    conn.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
                                 (db.RESET_KEY_PREFIX + source_id, marker))
                    conn.commit()
                    conn.close()
                    self._to_rollback_mode()
                    verdict = self.gate()
                    self.assertIn("reset_marker", verdict["defects"])
                    self.assertEqual(verdict["sources"], {key})  # damaged, and it did not retire the damaged row
                    self.assertIn("status", verdict["defects"])
        # A marker for a source nobody registered cannot be attributed: both are damaged.
        self.tearDown()
        self.setUp()
        self.build()
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, ?)", (db.RESET_KEY_PREFIX + "other-source", "1"))
        conn.commit()
        conn.close()
        self._to_rollback_mode()
        self.assertEqual(self.gate()["sources"], {"crimes", "cpd"})

    def test_a_ledger_that_cannot_be_read_at_all_is_damage_to_both_sources_and_never_an_exception(self):
        self.build()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            for error in (RecursionError("deep"), MemoryError(), sqlite3.DatabaseError("malformed"), ValueError("v"),
                          KeyError("k"), TypeError("t")):
                with mock.patch.object(refresh, "_ledger_row_defects", side_effect=error):
                    verdict = refresh.check_ledger_integrity(conn, NOW)
                self.assertEqual((verdict["ok"], verdict["sources"]), (False, {"crimes", "cpd"}), repr(error))
            conn.execute("DROP TABLE import_runs")
            verdict = refresh.check_ledger_integrity(conn, NOW)
            self.assertEqual((verdict["ok"], verdict["sources"]), (False, {"crimes", "cpd"}))
        finally:
            conn.close()

    def test_a_value_is_never_read_into_memory_past_its_bound(self):
        rows = self.build()
        self.damage(rows["crimes"], cursor='{"a": "' + "x" * (refresh._LEDGER_CURSOR_MAX_CHARS + 5) + '"}')
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        seen = []
        real = refresh._bounded_json
        try:
            with mock.patch.object(refresh, "_bounded_json", side_effect=lambda text, *a: seen.append(text) or real(text, *a)):
                verdict = refresh.check_ledger_integrity(conn, NOW)
        finally:
            conn.close()
        self.assertEqual(verdict["sources"], {"crimes"})
        self.assertIn("cursor", verdict["defects"])
        self.assertTrue(all(text is None or len(text) <= refresh._LEDGER_CURSOR_MAX_CHARS for text in seen))


class LedgerBlockTests(GateCase):
    """What a damaged ledger does to a refresh: no request, no new run, no success, a saved latch."""

    def damaged_crimes(self):
        key, run_id = self._claimed_success(CRIME_SOURCE_ID, "broad")
        self.damage(run_id, status="UNKNOWN")
        return key, run_id

    def refused_backup(self, *args):
        raise AssertionError("a blocked refresh must not back up or write")

    def test_a_dry_run_reports_the_block_and_its_reason_and_writes_nothing(self):
        self.damaged_crimes()
        self._to_rollback_mode()
        before = os.listdir(self.temp_dir)
        plan = self.dry()
        self.assertEqual((plan["mode"], plan["status"], plan["reason"]), ("dry_run", "blocked", "ledger_damaged"))
        self.assertEqual((plan["blocked"], plan["blocked_reason"], plan["blocked_sources"]), (True, "ledger_damaged", ["crimes"]))
        self.assertFalse(plan["writes_performed"])
        self.assertTrue(plan["maintenance_pending"])
        cadence = plan["cadence"]["crimes_cadence"]
        self.assertEqual((cadence["due"], cadence["reason"]), (False, "operator_review_required"))
        self.assertEqual(cadence["latched_fault"]["reason"], "ledger_damaged")
        self.assertEqual(plan["crimes_plan"]["blocked_reason"], "ledger_damaged")
        self.assertFalse(plan["crimes_plan"]["would_request"])
        self.assertIsNotNone(plan["cpd_plan"])  # the other source is planned as usual
        self.assertNotIn("blocked", plan["cpd_plan"])
        self.assertEqual(sorted(os.listdir(self.temp_dir)), sorted(before))  # not even the lock files
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_the_block_is_per_source_and_a_run_that_does_not_request_the_damaged_source_goes_on(self):
        self.damaged_crimes()
        plan = self.dry(sources="cpd")
        self.assertEqual(plan["status"], "planned")
        self.assertNotIn("blocked", plan)  # a report that was not stopped carries nothing about it
        self.assertIsNone(plan["crimes_plan"])
        plan = self.dry(sources="crimes")
        self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", ["crimes"]))
        self.assertIsNone(plan["cpd_plan"])
        # The cpd ledger being the damaged one blocks cpd and leaves crimes alone.
        self.tearDown()
        self.setUp()
        _, run_id = self._claimed_success(CPD_SOURCE_ID, "incremental")
        self.damage(run_id, started_at="garbage")
        self.assertEqual(self.dry()["blocked_sources"], ["cpd"])
        self.assertEqual(self.dry(sources="crimes")["status"], "planned")

    def test_a_live_run_makes_no_request_no_backup_no_run_and_no_success_and_saves_the_latch(self):
        key, run_id = self.damaged_crimes()
        runs = self.rows()
        report = self.live(backup_runner=self.refused_backup)
        self.assertEqual((report["mode"], report["status"], report["reason"]), ("live", "failed", "ledger_damaged"))
        self.assertEqual((report["blocked"], report["blocked_reason"], report["blocked_sources"]), (True, "ledger_damaged", ["crimes"]))
        self.assertFalse(report["writes_performed"])
        self.assertEqual(self.rows(), runs)
        read = refresh.classify_state_file(self.db_path)
        self.assertEqual(read.kind, "intact")  # saved atomically, signed
        saved = refresh.load_raw_state(self.db_path)
        self.assertTrue(saved["crimes"]["operator_review_required"])
        self.assertEqual(saved["crimes"]["latched_fault"]["reason"], "ledger_damaged")
        self.assertEqual(saved["crimes"]["latched_fault"]["at"], "2026-10-02T02:00:00Z")
        self.assertEqual(saved["crimes"]["last_attempt_at"], "2026-10-02T02:00:00Z")
        self.assertIsNone(saved["crimes"]["last_success_at"])
        self.assertIsNone(saved["last_success_at"])
        self.assertTrue(saved["maintenance_pending"])  # owed, and not run over a ledger that cannot be believed
        self.assertFalse(saved["cpd"]["operator_review_required"])

    def test_force_does_not_clear_the_block_while_the_ledger_stays_damaged_and_clears_the_latch_after_a_repair(self):
        key, run_id = self.damaged_crimes()
        calls = []

        def responder(url, timeout, number):
            calls.append(url)
            return orchestration_tests.FakeHandle(
                orchestration_tests._make_crime_schema_json() if "api/views" in url else "[]")

        forced = self.live(sources="crimes", force=True, backup_runner=self.refused_backup,
                           opener=orchestration_tests.FakeOpener(responder))
        self.assertEqual((forced["status"], forced["reason"], forced["blocked"]), ("failed", "ledger_damaged", True))
        self.assertEqual(calls, [])
        plan = self.dry(sources="crimes", force=True)
        self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", ["crimes"]))
        self.assertTrue(refresh.load_raw_state(self.db_path)["crimes"]["operator_review_required"])
        # The operator repairs the ledger. The latch stays until the operator clears it.
        self.damage(run_id, status="complete")
        self.assertTrue(self.gate()["ok"])
        quiet = self.live(sources="crimes", opener=orchestration_tests.FakeOpener(responder))
        self.assertEqual((quiet["status"], quiet["reason"]), ("skipped", "not_due"))
        self.assertEqual(quiet["cadence"]["crimes_cadence"]["reason"], "operator_review_required")
        self.assertEqual(calls, [])
        cleared = self.live(sources="crimes", force=True, opener=orchestration_tests.FakeOpener(responder))
        self.assertEqual(cleared["status"], "complete")
        self.assertGreater(len(calls), 0)
        saved = refresh.load_raw_state(self.db_path)
        self.assertFalse(saved["crimes"]["operator_review_required"])
        self.assertIsNone(saved["crimes"]["latched_fault"])
        self.assertFalse(saved["maintenance_pending"])
        self.assertIsNotNone(saved["crimes"]["last_success_at"])

    def test_a_row_of_an_unknown_source_blocks_both_sources_whatever_is_requested(self):
        run_id = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete", "traversal_complete",
                                  "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        self.damage(run_id, source_id="damaged-source")
        for sources, blocked in (("both", ["crimes", "cpd"]), ("crimes", ["crimes"]), ("cpd", ["cpd"])):
            plan = self.dry(sources=sources)
            self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", blocked), sources)
            live = self.live(sources=sources, backup_runner=self.refused_backup)
            self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"), sources)
            os.unlink(refresh.state_path(self.db_path))

    def test_the_gate_runs_before_any_planner_reads_the_ledger(self):
        rows = LedgerRowTableTests.build(self)
        self.damage(rows["crimes"], cursor="not json")
        self.damage(rows["incremental"], cursor=DEEP)
        for planner in ("plan_crime_scope", "plan_cpd_queue", "plan_cpd_incremental"):
            def refuse(*args, _name=planner, **kwargs):
                raise AssertionError(_name + " must not run over a damaged ledger")

            patcher = mock.patch.object(refresh, planner, side_effect=refuse)
            patcher.start()
            self.addCleanup(patcher.stop)
        for mode in ("recheck", "incremental"):
            plan = self.dry(cpd_mode=mode)
            self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", ["crimes", "cpd"]), mode)
            live = self.live(cpd_mode=mode, backup_runner=self.refused_backup)
            self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"), mode)
            os.unlink(refresh.state_path(self.db_path))

    def test_a_healthy_ledger_is_not_blocked_and_plans_as_it_always_did(self):
        LedgerRowTableTests.build(self)
        plan = self.dry()
        self.assertEqual(plan["status"], "planned")
        self.assertIn(plan["reason"], ("dry_run", "not_due"))
        self.assertEqual(set(plan), {"mode", "status", "reason", "sources_requested", "cpd_mode", "cadence",
                                     "maintenance_pending", "budgets", "crimes_plan", "cpd_plan", "writes_performed"})
        self.assertNotIn("blocked", plan["crimes_plan"])
        self.assertNotIn("blocked", plan["cpd_plan"])

    def test_a_reset_marker_in_the_ledger_that_cannot_be_read_blocks_the_source(self):
        rows = LedgerRowTableTests.build(self)
        self._retire_through(CPD_SOURCE_ID, "abc")
        plan = self.dry()
        self.assertEqual((plan["status"], plan["blocked_sources"]), ("blocked", ["cpd"]))
        self.assertEqual(plan["cadence"]["cpd_cadence"]["latched_fault"]["reason"], "ledger_damaged")
        self.assertFalse(plan["cadence"]["crimes_cadence"].get("latched_fault"))

    def test_the_ledger_latch_survives_a_state_file_that_was_itself_damaged(self):
        rows = LedgerRowTableTests.build(self)
        self.damage(rows["crimes"], status="UNKNOWN")
        for data in (b"{", b"", b"\xff\xff"):
            self.write_state(data)
            state = self.load()
            self.assert_gate_latch(state, "crimes", "ledger_damaged", False)
            self.assert_gate_latch(state, "cpd", "state_damaged", False)  # the file's damage still holds for the other source


class ContainmentTests(GateCase):
    """Whatever planning or reconciliation raises from the ledger is the ledger latch, never a crash."""

    ERRORS = (RecursionError("deep"), MemoryError(), sqlite3.DatabaseError("malformed"), ValueError("bad"),
              TypeError("unhashable"), KeyError("k"), AttributeError("a"), OverflowError("o"))

    def seed(self):
        LedgerRowTableTests.build(self)
        self.mutate_state(lambda state: state.update(maintenance_pending=False))

    def test_a_planner_that_raises_blocks_its_own_source_and_nothing_else(self):
        cases = (("plan_crime_scope", "crimes", {}), ("plan_cpd_queue", "cpd", {"cpd_mode": "recheck"}),
                 ("plan_cpd_incremental", "cpd", {"cpd_mode": "incremental"}))
        for planner, key, extra in cases:
            for error in self.ERRORS:
                with self.subTest(planner=planner, error=type(error).__name__):
                    self.tearDown()
                    self.setUp()
                    self.seed()
                    with mock.patch.object(refresh, planner, side_effect=error):
                        plan = self.dry(**extra)
                        self.assertEqual((plan["status"], plan["reason"], plan["blocked_sources"]), ("blocked", "ledger_damaged", [key]))
                        self.assertEqual(plan["cadence"][key + "_cadence"]["latched_fault"]["reason"], "ledger_damaged")
                        live = self.live(backup_runner=lambda *a: self.fail("no backup for a blocked run"), **extra)
                    self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
                    saved = refresh.load_raw_state(self.db_path)
                    self.assertEqual(saved[key]["latched_fault"]["reason"], "ledger_damaged")
                    self.assertTrue(saved["maintenance_pending"])
                    self.assertIsNone(saved["last_success_at"])
                    self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_a_refusal_to_resume_still_propagates_as_the_visible_refusal_it_always_was(self):
        self.seed()
        for planner, extra in (("plan_crime_scope", {}), ("plan_cpd_queue", {"cpd_mode": "recheck"})):
            with mock.patch.object(refresh, planner, side_effect=refresh.ResumeMismatch("cannot resume")):
                with self.assertRaises(refresh.ResumeMismatch):
                    self.dry(**extra)
                with self.assertRaises(refresh.ResumeMismatch):
                    self.live(**extra)

    def test_a_reconciliation_or_a_recovery_that_raises_is_ledger_damage_to_both_sources(self):
        for error in self.ERRORS:
            with self.subTest(error=type(error).__name__, stage="reconciliation"):
                self.tearDown()
                self.setUp()
                self.seed()
                with mock.patch.object(refresh, "_reconcile", side_effect=error):
                    state = self.load()
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(state, key, "ledger_damaged", False)
            with self.subTest(error=type(error).__name__, stage="recovery"):
                self.tearDown()
                self.setUp()
                self.seed()
                os.unlink(refresh.state_path(self.db_path))
                with mock.patch.object(refresh, "_recover_from_ledger", side_effect=error):
                    state = self.load()
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(state, key, "ledger_damaged", False)
        # The readable instants of the trusted file are not lost with the reconciliation that failed.
        self.tearDown()
        self.setUp()
        self.seed()
        self.mutate_state(lambda state: state["cpd"].update(last_attempt_at="2026-10-05T05:00:00Z"))
        with mock.patch.object(refresh, "_reconcile", side_effect=ValueError("bad")):
            state = self.load()
        self.assertEqual(state["cpd"]["last_attempt_at"], "2026-10-05T05:00:00Z")
        self.assertEqual(state["cpd"]["latched_fault"]["at"], "2026-10-05T05:00:00Z")

    def test_the_inner_loader_below_the_gate_gives_the_gates_verdict(self):
        # It used to give ``state_damaged``, which --force clears for a ledger that could not be read.
        self.seed()
        with mock.patch.object(refresh, "_reconcile", side_effect=ValueError("bad")):
            conn = refresh._open_readonly_snapshot(self.db_path)
            try:
                state = refresh._load_state(conn, self.db_path, now_epoch=NOW)
            finally:
                conn.close()
        for key in ("crimes", "cpd"):
            self.assertEqual(state[key]["latched_fault"]["reason"], "ledger_damaged")


class ReconciliationFailureTests(GateCase):
    """What raises INSIDE reconciliation is the ledger latch. It is not swallowed into a verdict.

    Reconciliation used to catch every exception of a claim check, of the verdict reads of the queue
    history and of the planner it asks about a no-work marker, and read it as "unverifiable" or "the
    marker is stale". Gate B never saw it: the source stayed due (or became due, when the marker's cooldown
    was cleared), no latch was saved and the run requested. The first failing call is made here inside
    reconciliation, never in ``_plan_sources`` (the blocked sources are not planned at all).
    """

    ERRORS = ContainmentTests.ERRORS
    ANCHOR = "2026-10-06T11:59:00Z"
    # (label, fixture that makes reconciliation make the call, module that holds it, name of the call)
    STEPS = (
        ("the crimes success claim", "names_a_crimes_success", refresh, "_crime_success_claim"),
        ("the recheck success claim", "names_a_recheck_success", refresh, "_cpd_success_claim"),
        ("the incremental success claim", "names_an_incremental_success", refresh, "_cpd_success_claim"),
        ("the planner asked about a no-work marker", "holds_a_no_work_marker", refresh, "plan_cpd_queue"),
        ("the verdict reads of the queue history", "holds_a_queue_history", refresh.cpd_recheck, "parse_date_results"),
    )

    def names_a_crimes_success(self):
        self._claimed_success(CRIME_SOURCE_ID, "broad")

    def names_a_recheck_success(self):
        self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))

    def names_an_incremental_success(self):
        self._claimed_success(CPD_SOURCE_ID, "incremental")

    def holds_a_no_work_marker(self):
        state = refresh._empty_state()
        state["cpd"].update(last_check_at=self.ANCHOR, last_check_scope={"reason": "no_coverage_run"})
        refresh.save_state_atomic(self.db_path, state)

    def holds_a_queue_history(self):
        self.rich_state()

    @contextlib.contextmanager
    def failing(self, module, name, error, once=False):
        """``module.name`` raises ``error`` (on its first call only when ``once``); yields the calls made."""
        original = getattr(module, name)
        calls = []

        def call(*args, **kwargs):
            calls.append(name)
            if not once or len(calls) == 1:
                raise error
            return original(*args, **kwargs)

        with mock.patch.object(module, name, side_effect=call):
            yield calls

    def test_what_any_inner_step_of_reconciliation_raises_is_the_ledger_latch_for_both_sources(self):
        for label, build, module, name in self.STEPS:
            for error in self.ERRORS:
                with self.subTest(step=label, error=type(error).__name__):
                    self.tearDown()
                    self.setUp()
                    getattr(self, build)()
                    control = self.dry()
                    self.assertEqual((control["status"], control.get("blocked")), ("planned", None))
                    # The first call is the one reconciliation makes; a later one (a planner, a re-read
                    # under the lock) is the real one, so only the first failure is the test's.
                    with self.failing(module, name, error, once=True) as calls:
                        plan = self.dry()
                    self.assertEqual(calls, [name], "the failing call was not made once, inside reconciliation")
                    self.assertEqual((plan["status"], plan["reason"], plan["blocked_sources"]),
                                     ("blocked", "ledger_damaged", ["crimes", "cpd"]))
                    for key in ("crimes", "cpd"):
                        cadence = plan["cadence"][key + "_cadence"]
                        self.assertEqual((cadence["due"], cadence["latched_fault"]["reason"]), (False, "ledger_damaged"))
                    self.assertFalse(plan["writes_performed"])
                    with self.failing(module, name, error, once=True):
                        live = self.live(backup_runner=lambda *args: self.fail("no backup for a blocked run"))
                    self.assertEqual((live["status"], live["reason"], live["blocked_sources"]),
                                     ("failed", "ledger_damaged", ["crimes", "cpd"]))
                    saved = refresh.load_raw_state(self.db_path)
                    for key in ("crimes", "cpd"):
                        self.assert_gate_latch(saved, key, "ledger_damaged", False)
                    self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
                    # The latch is saved, so it outlives the failure: the same ledger, read without it, is
                    # still latched and nothing is due.
                    after = self.dry()
                    for key in ("crimes", "cpd"):
                        cadence = after["cadence"][key + "_cadence"]
                        self.assertEqual((cadence["due"], cadence["latched_fault"]["reason"]), (False, "ledger_damaged"))

    def test_a_marker_whose_planner_fails_keeps_the_cooldown_it_anchored(self):
        self.holds_a_no_work_marker()
        control = self.dry(sources="cpd")
        self.assertFalse(control["cadence"]["cpd_cadence"]["due"])  # supported: inside its cooldown
        with self.failing(refresh, "plan_cpd_queue", ValueError("synthetic ledger parser failure"), once=True):
            plan = self.dry(sources="cpd")
        self.assertEqual((plan["status"], plan["blocked_reason"]), ("blocked", "ledger_damaged"))  # not "due at once"
        with self.failing(refresh, "plan_cpd_queue", ValueError("synthetic ledger parser failure"), once=True):
            live = self.live(sources="cpd")  # a tick that finds nothing due must still save what the failure latched
        self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "cpd", "ledger_damaged", self.ANCHOR)
        self.assertEqual(saved["cpd"]["last_attempt_at"], self.ANCHOR)

    def holds_an_unreadable_cursor(self):
        """An intact state that names a completed recheck whose cursor Gate B accepts and reconciliation cannot read."""
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        _, run_id = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))
        self.mutate_state(lambda state: state["cpd"].update(operator_review_required=False, latched_fault=None))
        # Bounded, finite JSON objects of the right shape: every column of the row is one a writer could have left.
        self.damage(run_id, cursor=json.dumps({"dates": {"2026-10-05": {"status": []}}, "totals": {}}))
        return run_id

    def test_a_cursor_no_gate_rejects_but_reconciliation_cannot_read_is_ledger_damage_in_both_modes(self):
        for mode in ("recheck", "incremental"):
            with self.subTest(cpd_mode=mode), mock.patch.object(refresh, "chicago_today", return_value=date(2026, 10, 6)):
                self.tearDown()
                self.setUp()
                run_id = self.holds_an_unreadable_cursor()
                self.assertTrue(self.gate()["ok"])
                conn = refresh._open_readonly_snapshot(self.db_path)
                try:
                    row = conn.execute("SELECT rowid AS run_rowid, * FROM import_runs WHERE id = ?", (run_id,)).fetchone()
                    with self.assertRaises(TypeError):  # the call that fails is reconciliation's own
                        refresh._cpd_success_claim(conn, row, refresh.load_raw_state(self.db_path)["cpd"], NOW)
                finally:
                    conn.close()
                plan = self.dry(sources="cpd", cpd_mode=mode)
                self.assertEqual((plan["status"], plan["blocked_reason"]), ("blocked", "ledger_damaged"))
                self.assertEqual(plan["cpd_plan"]["blocked_reason"], "ledger_damaged")
                self.assertFalse(plan["cpd_plan"]["would_request"])
                live = self.live(sources="cpd", cpd_mode=mode, max_requests=100)  # the opener fails on any request
                self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
                saved = refresh.load_raw_state(self.db_path)
                self.assert_gate_latch(saved, "cpd", "ledger_damaged", False)
                self.assertTrue(saved["maintenance_pending"])
                self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")

    def test_the_inner_loaders_contain_what_reconciliation_no_longer_swallows(self):
        for label, build, module, name in self.STEPS:
            with self.subTest(step=label):
                self.tearDown()
                self.setUp()
                getattr(self, build)()
                with self.failing(module, name, TypeError("unhashable")):
                    conn = refresh._open_readonly_snapshot(self.db_path)
                    try:
                        loaded = refresh._load_state(conn, self.db_path, now_epoch=NOW)
                        direct = refresh.reconcile_state_with_db(conn, refresh.load_raw_state(self.db_path), now_epoch=NOW)
                    finally:
                        conn.close()
                for got in (loaded, direct):
                    self.assertTrue(got["maintenance_pending"])
                    for key in ("crimes", "cpd"):
                        self.assertEqual(got[key]["latched_fault"]["reason"], "ledger_damaged")


class ReconciliationVerdictTests(GateCase):
    """What stays an ordinary outcome of reconciliation: a verdict about the evidence, never the ledger latch."""

    def gated(self):
        self._to_rollback_mode()
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh._load_gated_state(conn, self.db_path, NOW)
        finally:
            conn.close()

    def test_well_formed_proof_of_a_rollback_clears_the_claim_and_is_not_damage(self):
        for source_id, kind, key in ((CRIME_SOURCE_ID, "broad", "crimes"), (CPD_SOURCE_ID, "recheck", "cpd"),
                                     (CPD_SOURCE_ID, "incremental", "cpd")):
            with self.subTest(kind=kind):
                self.tearDown()
                self.setUp()
                _, run_id = self._claimed_success(source_id, kind, ("2026-10-05",) if kind == "recheck" else ())
                conn = db.connect(self.db_path)
                try:
                    db.delete_source_rows(conn, source_id)  # the restored database never held the run
                finally:
                    conn.close()
                state, blocked = self.gated()
                self.assertEqual(blocked, set())
                self.assertIsNone(state[key]["last_success_run_id"])
                self.assertIsNone(state[key]["last_success_at"])
                self.assertFalse(state[key]["operator_review_required"])  # a restore clears what it anchored
                self.assertIsNone(state[key]["latched_fault"])
                self.assertFalse(state["maintenance_pending"])
                plan = self.dry()
                self.assertEqual((plan["status"], plan.get("blocked")), ("planned", None))

    def test_malformed_evidence_is_a_verdict_that_erases_no_latch_and_blocks_nothing(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        _, run_id = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))
        before = self.load()
        for record in ({"status": "banana"}, {"status": 7}, {"status": None}, {"status": "verified", "interrupted": "x"}, 5):
            with self.subTest(record=record):
                self.damage(run_id, cursor=json.dumps({"dates": {"2026-10-05": record}, "totals": {}}))
                state, blocked = self.gated()
                self.assertEqual(blocked, set())
                self.assertIsNone(state["cpd"]["last_success_at"])  # no success is inferred from it
                self.assertTrue(state["cpd"]["operator_review_required"])  # and the later latch stands
                self.assertEqual(state["cpd"]["latched_fault"], before["cpd"]["latched_fault"])
                self.assertEqual(state["cpd"]["last_attempt_at"], before["cpd"]["last_attempt_at"])

    def test_a_marker_the_database_no_longer_supports_is_cleared_quietly_and_a_supported_one_stays(self):
        state = refresh._empty_state()
        state["cpd"].update(last_check_at="2026-10-06T11:59:00Z", last_check_scope={"reason": "no_coverage_run"})
        refresh.save_state_atomic(self.db_path, state)
        kept, blocked = self.gated()  # no coverage run exists: the planner answers "unavailable", it does not fail
        self.assertEqual((blocked, kept["cpd"]["last_check_at"]), (set(), "2026-10-06T11:59:00Z"))
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")  # a coverage run now exists: the marker is stale
        cleared, blocked = self.gated()
        self.assertEqual(blocked, set())
        self.assertIsNone(cleared["cpd"]["last_check_at"])
        self.assertFalse(cleared["cpd"]["operator_review_required"])
        self.assertIsNone(cleared["cpd"]["latched_fault"])


class StateNameTests(GateCase):
    """An object that names a member twice replaces a safeguard before any validation can see it."""

    ANCHOR = "2026-10-06T11:59:00Z"
    LATEST = "2026-10-16T15:12:11Z"  # the latest instant the file holds (the live cpd attempt)

    def live_shaped(self):
        """A version 1 file shaped like the live one, holding a latch, an anchor and owed maintenance."""
        document = legacy_state()
        document["maintenance_pending"] = True
        document["last_attempt_at"] = self.ANCHOR
        document["crimes"].update(last_attempt_at=self.ANCHOR, operator_review_required=True,
                                  latched_fault={"reason": "schema_changed", "at": self.ANCHOR})
        return document

    def repeats(self):
        """(label, a version 1 text in which a member is named twice, the second one undoing a safeguard)."""
        text = json.dumps(self.live_shaped())
        yield "a source replaced by an empty object", text[:-1] + ', "crimes": {}}'
        yield "owed maintenance cleared", text[:-1] + ', "maintenance_pending": false}'
        yield "the shared anchor erased", text[:-1] + ', "last_attempt_at": null}'
        yield "a name spelled with an escape", text[:-1] + ', "maintenance_\\u0070ending": false}'
        yield "a latch cleared inside a source", text.replace(
            '"operator_review_required": true', '"operator_review_required": true, "operator_review_required": false', 1)
        yield "a fault reason replaced two levels down", text.replace(
            '"reason": "schema_changed"', '"reason": "schema_changed", "reason": "access_denied"', 1)
        yield "a source's anchor erased", text.replace(
            '"last_attempt_at": "2026-10-16T15:12:11Z"', '"last_attempt_at": "2026-10-16T15:12:11Z", "last_attempt_at": null', 1)

    def test_the_control_is_a_valid_legacy_file_that_keeps_every_safeguard(self):
        self.write_state(json.dumps(self.live_shaped()))
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")  # equal names in siblings are no repeat
        state = self.load()
        self.assertTrue(state["crimes"]["operator_review_required"])
        self.assertEqual(state["crimes"]["latched_fault"]["reason"], "schema_changed")
        self.assertEqual(state["crimes"]["last_attempt_at"], self.ANCHOR)
        self.assertTrue(state["maintenance_pending"])

    def test_a_member_named_twice_makes_the_file_damaged_and_every_safeguard_stays(self):
        for label, text in self.repeats():
            with self.subTest(case=label):
                self.write_state(text)
                self.assertEqual(json.loads(text)["version"], "refresh-state/1")  # json itself reads it, silently
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual((read.kind, read.why), ("damaged", "unparseable"))
                self.assertEqual(read.salvaged, refresh._parse_utc_timestamp(self.LATEST))  # the anchors are salvaged
                state = self.load()
                self.assertTrue(state["maintenance_pending"])
                for key in ("crimes", "cpd"):
                    self.assertTrue(state[key]["operator_review_required"], key)
                    self.assertEqual(state[key]["latched_fault"]["reason"], "state_damaged", key)
                    self.assertEqual(state[key]["last_attempt_at"], self.LATEST, key)
                    self.assertIsNone(state[key]["last_success_at"], key)
                report = self.live(sources="crimes")  # the opener fails on any request
                self.assertEqual((report["status"], report["reason"]), ("skipped", "not_due"))
                self.assertEqual(self.state_text(), text)  # nothing was rewritten over the damaged file

    def test_a_signed_file_with_a_repeated_member_is_damaged_even_when_its_digest_still_matches(self):
        self._claimed_success(CRIME_SOURCE_ID, "broad")
        text = self.state_text()
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
        for old in ('"maintenance_pending": false', '"last_attempt_scope": null', '"operator_review_required": true'):
            with self.subTest(member=old):
                self.assertIn(old, text)
                repeated = text.replace(old, old + ",\n  " + old, 1)
                document = json.loads(repeated)  # the last value wins and is the same value
                self.assertEqual(canonical_digest(document), document["integrity"]["digest"])
                self.write_state(repeated)
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual((read.kind, read.why), ("damaged", "unparseable"))
                loaded = self.load()
                for key in ("crimes", "cpd"):
                    self.assertEqual(loaded[key]["latched_fault"]["reason"], "state_damaged")
                self.write_state(text)
                self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")


class RunIdentifierTests(GateCase):
    """Every run identifier in the state is a uuid4. Another value is damage, never proof that a run is absent."""

    # Every identifier a state file persists: each ``*_run_id``, the queue's run, a history entry's last run
    # and the coverage run a no-work check was recorded against (``HandlerFindingTests`` holds the writer to
    # this list).
    FIELDS = ("crimes.last_success_run_id", "crimes.last_attempt_run_id", "cpd.last_success_run_id",
              "cpd.last_attempt_run_id", "cpd.date_queue_run_id", "cpd.date_queue_history.last_run_id",
              "cpd.last_check_scope.coverage_run_id")

    @staticmethod
    def not_uuid4(run_id):
        """(label, value) pairs a state could hold that are shaped like a run id and are not one."""
        return (
            ("version 1", run_id[:14] + "1" + run_id[15:]),
            ("version 3", run_id[:14] + "3" + run_id[15:]),
            ("version 5", run_id[:14] + "5" + run_id[15:]),
            ("version 7", run_id[:14] + "7" + run_id[15:]),
            ("variant 7", run_id[:19] + "7" + run_id[20:]),
            ("variant c", run_id[:19] + "c" + run_id[20:]),
            ("nil uuid", "00000000-0000-0000-0000-000000000000"),
            ("upper case", run_id.upper()),
            ("braced", "{" + run_id + "}"),
            ("urn", "urn:uuid:" + run_id),
            ("no hyphens", run_id.replace("-", "")),
            ("an integer", 7),
            ("empty", ""),
            ("a list", [run_id]),
        )

    @staticmethod
    def is_uuid4(text):
        """The specification of a run id, from the ``uuid`` module rather than from the pattern under test."""
        try:
            parsed = uuid.UUID(text)
        except ValueError:
            return False
        return str(parsed) == text and parsed.version == 4 and parsed.variant == uuid.RFC_4122

    def full_state(self):
        """An intact state that names a real run in every identifier field, with a latch and an anchor per source."""
        recheck_success = self.rich_state()
        crimes_success = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                                          "traversal_complete", "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        cpd_attempt = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "partial",
                                       "dates_unverified", "2026-10-04T01:00:00Z", "2026-10-04T02:00:00Z")

        def fill(state):
            state["maintenance_pending"] = False  # nothing owed: only damage can owe it
            state["crimes"].update(
                last_success_at="2026-10-01T02:00:00Z", last_success_run_id=crimes_success,
                last_attempt_run_id=crimes_success)
            state["cpd"].update(last_attempt_run_id=cpd_attempt)

        self.mutate_state(fill)
        return {"crimes.last_success_run_id": crimes_success, "crimes.last_attempt_run_id": crimes_success,
                "cpd.last_success_run_id": recheck_success, "cpd.last_attempt_run_id": cpd_attempt,
                "cpd.date_queue_run_id": recheck_success, "cpd.date_queue_history.last_run_id": recheck_success,
                "cpd.last_check_scope.coverage_run_id": recheck_success}

    @staticmethod
    def assign(document, field, value):
        source, name = field.split(".", 1)
        if name == "date_queue_history.last_run_id":
            document[source]["date_queue_history"]["2026-10-05"]["last_run_id"] = value
        elif name == "last_check_scope.coverage_run_id":
            document[source]["last_check_scope"]["coverage_run_id"] = value
        else:
            document[source][name] = value

    @staticmethod
    def as_legacy(text, field=None, value=None):
        """A version 1 text (no integrity) of a saved version 2 document, with one identifier replaced."""
        document = json.loads(text)
        document["version"] = "refresh-state/1"
        document.pop("integrity")
        if field is not None:
            RunIdentifierTests.assign(document, field, value)
        return json.dumps(document)

    def test_the_predicate_is_exactly_uuid4(self):
        rng = random.Random(0x0D1CE)
        for _ in range(300):
            run_id = str(uuid.uuid4())
            self.assertTrue(refresh._is_run_id(run_id), run_id)
            changed = list(run_id)
            changed[rng.randrange(len(changed))] = rng.choice("0123456789abcdefABCDEF-g")
            changed = "".join(changed)
            self.assertEqual(refresh._is_run_id(changed), self.is_uuid4(changed), changed)
        for other in (uuid.uuid1(), uuid.uuid3(uuid.NAMESPACE_DNS, "x"), uuid.uuid5(uuid.NAMESPACE_DNS, "x")):
            self.assertFalse(refresh._is_run_id(str(other)), str(other))
        self.assertTrue(refresh._is_run_id(None))  # no run named is not a run id that is wrong
        for label, value in self.not_uuid4(str(uuid.uuid4())):
            self.assertFalse(refresh._is_run_id(value), label)

    def test_the_live_v1_key_shape_still_classifies_as_legacy_valid(self):
        self.write_state(json.dumps(legacy_state()))  # the synthetic replica of the live file: every key, no run named
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")
        ids = self.full_state()
        self.write_state(self.as_legacy(self.state_text()))  # the same, naming a real (uuid4) run in every field
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")
        state = self.load()
        self.assertEqual(state["crimes"]["last_success_run_id"], ids["crimes.last_success_run_id"])
        self.assertEqual(state["cpd"]["last_success_run_id"], ids["cpd.last_success_run_id"])
        self.assertEqual(state["cpd"]["date_queue_run_id"], ids["cpd.date_queue_run_id"])
        self.assertEqual(state["cpd"]["date_queue_history"]["2026-10-05"]["last_run_id"],
                         ids["cpd.date_queue_history.last_run_id"])
        self.assertFalse(state["maintenance_pending"])

    def test_a_legacy_file_naming_a_run_that_is_not_uuid4_is_damaged_and_keeps_every_safeguard(self):
        ids = self.full_state()
        base = self.state_text()
        for field in self.FIELDS:
            for label, value in self.not_uuid4(ids[field]):
                with self.subTest(field=field, value=label):
                    text = self.as_legacy(base, field, value)
                    self.write_state(text)
                    read = refresh.classify_state_file(self.db_path)
                    self.assertEqual((read.kind, read.why), ("damaged", "legacy_invalid"))
                    state = self.load()
                    for key in ("crimes", "cpd"):
                        self.assert_gate_latch(state, key, "state_damaged", False)
                        # The cooldown is never earlier than the latest instant the file still shows.
                        self.assertGreaterEqual(refresh._parse_utc_timestamp(state[key]["last_attempt_at"]),
                                                oracle_salvage(text.encode()))
                    plan = self.dry()  # the opener fails on any request
                    for key in ("crimes", "cpd"):
                        cadence = plan["cadence"][key + "_cadence"]
                        self.assertEqual((cadence["due"], cadence["latched_fault"]["reason"]), (False, "state_damaged"))
            with self.subTest(field=field, live=True):
                self.write_state(self.as_legacy(base, field, ids[field][:14] + "5" + ids[field][15:]))
                report = self.live(sources="both")  # the opener fails on any request
                self.assertNotEqual(report["status"], "complete")
                saved = refresh.load_raw_state(self.db_path)
                for key in ("crimes", "cpd"):
                    self.assertTrue(saved[key]["operator_review_required"])

    def test_a_signed_file_naming_a_run_that_is_not_uuid4_is_damage_not_an_absent_run(self):
        for field in self.FIELDS:
            for label in ("version 5", "variant c", "an integer", "empty"):
                with self.subTest(field=field, value=label):
                    self.tearDown()
                    self.setUp()
                    ids = self.full_state()
                    control = self.load()
                    value = dict(self.not_uuid4(ids[field]))[label]
                    self.mutate_state(lambda state: self.assign(state, field, value))
                    self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
                    state = self.load()
                    # A run id no run can have proves no rollback: the latches and the anchors the file
                    # held stay, and the maintenance the file can no longer vouch for is owed.
                    self.assertTrue(state["maintenance_pending"])
                    for key, reason in (("crimes", "access_denied"), ("cpd", "schema_changed")):
                        self.assertTrue(state[key]["operator_review_required"], key)
                        self.assertEqual(state[key]["latched_fault"]["reason"], reason, key)
                        self.assertGreaterEqual(state[key]["last_attempt_at"], control[key]["last_attempt_at"], key)

    def test_the_uuid_version_flip_cannot_clear_a_later_latch_or_drop_the_anchor(self):
        key, success = self._claimed_success(CRIME_SOURCE_ID, "broad")
        signed = self.state_text()
        self.write_state(self.as_legacy(signed))
        before = self.load()
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")
        self.assertEqual(success[14], "4")
        self.assertTrue(before[key]["operator_review_required"])
        self.write_state(self.as_legacy(signed, key + ".last_success_run_id", success[:14] + "5" + success[15:]))
        after = self.load()
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "damaged")
        self.assertTrue(after[key]["operator_review_required"])  # not read as an absent run, which clears the latch
        self.assertEqual(after[key]["last_attempt_at"], before[key]["last_attempt_at"])  # and drops the anchor
        report = self.live(sources="crimes")  # the opener fails on any request
        self.assertEqual(report["status"], "skipped")


NAME_FUZZ_SEED = 0x4E414D45
RUN_ID_FUZZ_SEED = 0x52554E49


def object_paths(value, path=()):
    """Every non-empty object in a parsed document, as the list of names and indexes that reaches it."""
    if isinstance(value, dict):
        if value:
            yield list(path)
        for name, item in value.items():
            yield from object_paths(item, path + (name,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from object_paths(item, path + (index,))


def object_at(value, path):
    for step in path:
        value = value[step]
    return value


def render_with_member(value, target, member, position, path=()):
    """JSON text of ``value`` in which the object at ``target`` also holds ``member`` (name text, value text)."""
    if isinstance(value, dict):
        members = [(json.dumps(name), render_with_member(item, target, member, position, path + (name,)))
                   for name, item in value.items()]
        if member is not None and list(path) == target:
            members.insert(position % (len(members) + 1), member)
        return "{" + ", ".join(name + ": " + text for name, text in members) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(render_with_member(item, target, member, position, path + (index,))
                               for index, item in enumerate(value)) + "]"
    return json.dumps(value)


def spell(name, rng):
    """A JSON spelling of a name: as it is, or with some or all of its characters written as escapes."""
    style = rng.choice(("raw", "all escaped", "some escaped"))
    if style == "raw":
        return json.dumps(name)
    return '"' + "".join("\\u%04x" % ord(c) if style == "all escaped" or rng.random() < 0.5 else c for c in name) + '"'


class RoundThreeFuzzTests(GateCase):
    """Seeded damage of the two kinds of state a trailing member or a mutated identifier can corrupt."""

    NAME_CASES = 300
    RUN_ID_CASES = 400

    def test_a_member_named_twice_anywhere_in_a_state_file_is_damage_never_a_weaker_state(self):
        rng = random.Random(NAME_FUZZ_SEED)
        RunIdentifierTests.full_state(self)
        signed = self.state_text()
        cases = 0
        for label, text, valid in (("signed", signed, "intact"),
                                   ("legacy", RunIdentifierTests.as_legacy(signed), "legacy")):
            document = json.loads(text)
            paths = list(object_paths(document))
            self.write_state(render_with_member(document, None, None, 0))
            self.assertEqual(refresh.classify_state_file(self.db_path).kind, valid, label)  # the control renders as valid
            for number in range(self.NAME_CASES):
                target = rng.choice(paths)
                holder = object_at(document, target)
                name = rng.choice(sorted(holder))
                value_text = rng.choice(("null", "false", "true", "{}", "[]", "0", '"x"', json.dumps(holder[name])))
                repeated = render_with_member(document, target, (spell(name, rng), value_text), rng.randrange(50))
                self.write_state(repeated)
                cases += 1
                tag = "{} #{} {} {!r}".format(label, number, target, name)
                read = refresh.classify_state_file(self.db_path)
                self.assertEqual(read.kind, "damaged", tag)
                state = self.load()
                self.assertTrue(state["maintenance_pending"], tag)
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(state, key, "state_damaged", False)
                    self.assertGreaterEqual(refresh._parse_utc_timestamp(state[key]["last_attempt_at"]),
                                            oracle_salvage(repeated.encode()), tag)
                if number % 25 == 0:
                    plan = self.dry()  # the opener fails on any request
                    for key in ("crimes", "cpd"):
                        cadence = plan["cadence"][key + "_cadence"]
                        self.assertEqual((cadence["due"], cadence["latched_fault"]["reason"]), (False, "state_damaged"), tag)
                if number % 100 == 7:
                    report = self.live(sources="both")
                    self.assertNotEqual(report["status"], "complete", tag)
                    self.write_state(repeated)  # (a maintenance-only run saves a signed file over it)
            self.write_state(text)
        if os.environ.get("CVA_FUZZ_REPORT"):
            print("name fuzz: seed={:#x} cases={} (every one damaged, none read weaker than the conservative state)".format(
                NAME_FUZZ_SEED, cases))
        self.assertGreaterEqual(cases, 2 * self.NAME_CASES)

    @staticmethod
    def bad_id(rng, run_id):
        """A value shaped like, or standing in for, a run id that is not a uuid4 (the specification is the ``uuid`` module)."""
        while True:
            style = rng.randrange(8)
            if style == 0:
                value = str(rng.choice((uuid.uuid1(), uuid.uuid3(uuid.NAMESPACE_URL, str(rng.random())),
                                        uuid.uuid5(uuid.NAMESPACE_URL, str(rng.random())))))
            elif style == 1:
                value = run_id[:14] + rng.choice("0123567") + run_id[15:]
            elif style == 2:
                value = run_id[:19] + rng.choice("01234567cdef") + run_id[20:]
            elif style == 3:
                position = rng.randrange(len(run_id))
                value = run_id[:position] + rng.choice("0123456789abcdefABCDEFg-_ ") + run_id[position + 1:]
            elif style == 4:
                value = rng.choice((run_id.upper(), "{" + run_id + "}", "urn:uuid:" + run_id, run_id.replace("-", ""),
                                    run_id + " ", " " + run_id, run_id[:-1], run_id + "0", ""))
            elif style == 5:
                value = rng.choice((0, 1, -1, 1.5, True, False, [], [run_id], {}, {"id": run_id}))
            elif style == 6:
                value = "".join(rng.choice("0123456789abcdef-") for _ in range(rng.randint(1, 40)))
            else:
                value = "".join(chr(rng.randrange(32, 0x2FFF)) for _ in range(rng.randint(1, 36)))
            if not (isinstance(value, str) and RunIdentifierTests.is_uuid4(value)):
                return value

    def test_a_run_identifier_that_is_not_a_uuid4_is_never_read_as_an_absent_run(self):
        rng = random.Random(RUN_ID_FUZZ_SEED)
        ids = RunIdentifierTests.full_state(self)
        signed = self.state_text()
        control = self.load()
        for number in range(self.RUN_ID_CASES):
            field = rng.choice(RunIdentifierTests.FIELDS)
            value = self.bad_id(rng, ids[field])
            tag = "#{} {} {!r}".format(number, field, value)
            self.assertFalse(refresh._is_run_id(value), tag)
            # A live-shaped version 1 file: damaged, so the conservative path and no request.
            self.write_state(RunIdentifierTests.as_legacy(signed, field, value))
            read = refresh.classify_state_file(self.db_path)
            self.assertEqual((read.kind, read.why), ("damaged", "legacy_invalid"), tag)
            state = self.load()
            for key in ("crimes", "cpd"):
                self.assert_gate_latch(state, key, "state_damaged", False)
            # A signed file: reconciled, and the identifier is damage, never an absent run.
            self.write_state(signed)
            self.mutate_state(lambda current: RunIdentifierTests.assign(current, field, value))
            state = self.load()
            self.assertTrue(state["maintenance_pending"], tag)
            for key in ("crimes", "cpd"):
                self.assertTrue(state[key]["operator_review_required"], tag)
                self.assertEqual(state[key]["latched_fault"]["reason"], control[key]["latched_fault"]["reason"], tag)
                self.assertGreaterEqual(state[key]["last_attempt_at"], control[key]["last_attempt_at"], tag)
            if number % 100 == 3:
                report = self.live(sources="both")  # the opener fails on any request
                self.assertNotEqual(report["status"], "complete", tag)
            self.write_state(signed)
        if os.environ.get("CVA_FUZZ_REPORT"):
            print("run-id fuzz: seed={:#x} cases={} (each as a version 1 file and as a signed one)".format(
                RUN_ID_FUZZ_SEED, self.RUN_ID_CASES))


class RealCrimeWriterTests(GateCase):
    """A ledger the real crimes collector wrote, in every way a run can end, passes the gate untouched."""

    def run_crimes(self, outcome):
        clock = orchestration_tests.FakeClock()

        def response(url, timeout, number):
            if "api/views" in url:
                return orchestration_tests.FakeHandle(orchestration_tests._make_crime_schema_json())
            if outcome == "schema fault":
                return orchestration_tests.FakeHandle('{"unexpected": "error"}')
            if outcome == "request failed":
                raise urllib.error.URLError("synthetic")
            if outcome == "access denied":
                raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
            rows = [] if outcome == "complete" else [{
                "id": str(100 + number), "case_number": "SYNTHETIC", "date": "2026-10-01T10:00:00.000",
                "block": "001XX N EXAMPLE ST", "description": "AUTOMOBILE", "latitude": None, "longitude": None,
                "updated_on": "2026-10-02T10:00:00.000"}]
            return orchestration_tests.FakeHandle(json.dumps(rows))

        self._to_rollback_mode()
        with mock.patch.object(refresh, "chicago_today", return_value=date(2026, 10, 11)), mock.patch.object(
            refresh, "DEFAULT_PAGE_SIZE", 1
        ):
            try:
                return refresh.run_refresh(
                    db_path=self.db_path, sources="crimes", opener=orchestration_tests.FakeOpener(response),
                    now_fn=clock.now, sleep_fn=clock.sleep, wall_now_fn=lambda: NOW,
                    max_requests=3 if outcome == "partial" else 12, backup_runner=lambda *args: None)
            except Exception as error:  # the source faults surface as they always did
                return error

    def test_every_outcome_of_the_real_collector_is_a_ledger_the_gate_accepts(self):
        for outcome, status, reason in (
            ("complete", "complete", "traversal_complete"), ("partial", "partial", "budget_reached"),
            ("schema fault", "failed", "schema_changed"), ("request failed", "failed", "request_failed"),
            ("access denied", "unavailable", "access_denied"),
        ):
            with self.subTest(outcome=outcome):
                self.tearDown()
                self.setUp()
                self.run_crimes(outcome)
                conn = sqlite3.connect(self.db_path)
                rows = conn.execute("SELECT status, reason FROM import_runs").fetchall()
                conn.close()
                if outcome != "schema fault":  # the preflight refuses a changed schema before any run starts
                    self.assertEqual(rows, [(status, reason)])
                verdict = self.gate()
                self.assertTrue(verdict["ok"], verdict["defects"])
                # And the very next refresh is not blocked: it plans as it always did.
                plan = self.dry(sources="crimes")
                self.assertEqual(plan["status"], "planned", outcome)


class RealIncrementalWriterTests(incremental_tests.IncrementalRefreshCase):
    """The same for the incremental collector, including the run that failed in the live ledger."""

    def gate(self):
        self.to_rollback_mode()
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            return refresh.check_ledger_integrity(conn)
        finally:
            conn.close()

    def test_every_outcome_of_the_real_incremental_collector_is_a_ledger_the_gate_accepts(self):
        rows = incremental_tests.rows_from
        for outcome in ("complete", "partial", "request failed", "schema fault"):
            with self.subTest(outcome=outcome):
                self.tearDown()
                self.setUp()
                listing = incremental_tests.Listing(rows(1, 4 * 30), broken_page=3 if outcome == "schema fault" else None)
                options = {}
                if outcome == "complete":
                    old = rows(1000, 4 * 8)
                    self.hold(old)
                    listing = incremental_tests.Listing(rows(1, 4 * 12) + old)
                if outcome == "partial":
                    options["max_requests"] = 3
                handler = listing
                if outcome == "request failed":
                    def handler(url, timeout, number, _listing=listing):
                        if len(_listing.pages) >= 3:
                            raise urllib.error.URLError("synthetic")
                        return _listing(url, timeout, number)
                try:
                    self.go(handler, **options)
                except Exception:
                    pass
                self.assertTrue(self.runs())
                verdict = self.gate()
                self.assertTrue(verdict["ok"], (outcome, verdict["defects"]))

    def test_a_failed_version_2_incremental_run_with_a_101_page_cursor_passes_and_resumes(self):
        # The shape of live run e0d815ba: 101 pages committed in one burst, then one request that
        # failed after its bounded attempts. Its cursor is the largest the live ledger holds.
        listing = incremental_tests.Listing(incremental_tests.rows_from(1, 4 * 130))

        def fail_at_102(url, timeout, number):
            if len(listing.pages) >= 101:
                raise urllib.error.URLError("synthetic failure")
            return listing(url, timeout, number)

        with self.assertRaises(RequestFailed):
            self.go(fail_at_102)
        (run,) = self.runs()
        self.assertEqual((run["status"], run["reason"], run["pages_committed"]), ("failed", "request_failed", 101))
        cursor = json.loads(run["cursor"])
        self.assertEqual(cursor["algorithm"], cpd_incremental.ALGORITHM)
        self.assertGreater(len(run["cursor"]), 300)
        verdict = self.gate()
        self.assertTrue(verdict["ok"], verdict["defects"])
        self.assertEqual(verdict["sources"], set())
        plan = self.go(lambda *args: self.fail("a dry run makes no request"), dry_run=True,
                       wall_now_fn=lambda: 1_790_000_000 + 3 * 86400 + self.clock.now())
        self.assertEqual(plan["status"], "planned")
        self.assertNotIn("blocked", plan)
        self.assertTrue(plan["cpd_plan"]["resumes_incomplete_run"])
        self.assertFalse(plan["cpd_plan"]["blocked"])
        # The same run with one damaged cell is not accepted, and the run that resumes it is not started.
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE import_runs SET cursor = ? WHERE id = ?", (run["cursor"][:-1], run["id"]))
        conn.commit()
        conn.close()
        blocked = self.go(lambda *args: self.fail("no request"), dry_run=True,
                          wall_now_fn=lambda: 1_790_000_000 + 3 * 86400 + self.clock.now())
        self.assertEqual((blocked["status"], blocked["blocked_sources"]), ("blocked", ["cpd"]))


# --- seeded fuzz ------------------------------------------------------------------------------------
#
# Parameters (fixed so a failure reproduces): STATE_FUZZ_SEED / LEDGER_FUZZ_SEED, the number of cases per
# baseline below, and the mutation operators and value pools named in this section. The oracles are
# written here, apart from the implementation: a digest is recomputed from the specification, an instant
# is read with ``datetime``, a salvaged instant is found with a regular expression of its own, and a value
# counts as invalid because it was drawn from a pool of values that no writer produces.
#
# State fuzz: 7 baselines (one holds 80 timestamp-shaped strings that are not instants, one a historical
# traversal that only the ledger remembers) x 400 cases, plus 800 legacy cases. Ledger fuzz: 5 baselines x 300
# cases over every column, the pools including text cells that are not UTF-8 (``Raw``).

STATE_FUZZ_SEED = 0x57A7E5
LEDGER_FUZZ_SEED = 0x1ED6E5
STATE_CASES_PER_BASELINE = 400
LEDGER_CASES_PER_BASELINE = 300
INSTANT_BYTES = re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def oracle_instant(text):
    """Epoch seconds of a canonical instant, or None: judged by ``datetime``, not by the module under test."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", text or ""):
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return int((parsed - datetime(1970, 1, 1)).total_seconds())


def oracle_salvage(data):
    """The latest readable instant anywhere in a damaged file's bytes."""
    stamps = [oracle_instant(found.decode("ascii")) for found in set(INSTANT_BYTES.findall(data))]
    stamps = [stamp for stamp in stamps if stamp is not None]
    return max(stamps) if stamps else None


def oracle_refuse_repeated_names(pairs):
    """An object that names a member twice is not a document this module wrote (``json`` would keep the last)."""
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError("a repeated name")
    return dict(pairs)


def oracle_intact(data):
    """Whether bytes are a version 2 file that matches its own digest, judged from the specification."""
    try:
        document = json.loads(
            data.decode("utf-8"), parse_constant=lambda name: (_ for _ in ()).throw(ValueError(name)),
            object_pairs_hook=oracle_refuse_repeated_names)
    except (ValueError, RecursionError):
        return False
    if not isinstance(document, dict) or document.get("version") != "refresh-state/2":
        return False
    integrity = document.get("integrity")
    if not isinstance(integrity, dict) or set(integrity) != {"alg", "digest"} or integrity["alg"] != "sha256":
        return False
    digest = integrity["digest"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return False
    try:
        return canonical_digest(document) == digest
    except (ValueError, TypeError, RecursionError):
        return False


def mutate_bytes(rng, data):
    """One random damage to a file's bytes (several operators, all seeded)."""
    data = bytearray(data)
    size = len(data)
    operator = rng.choice(("flip", "flip", "delete", "insert", "truncate", "swap", "overwrite", "duplicate", "zero",
                           "append", "prepend", "punctuation", "digit", "word", "span-delete", "case"))
    at = rng.randrange(size)
    if operator == "flip":
        data[at] ^= rng.choice((0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0xFF))
    elif operator == "delete":
        del data[at]
    elif operator == "insert":
        data.insert(at, rng.choice(b'\x00"\\{}[],:\n 0x\xff'))
    elif operator == "truncate":
        del data[at:]
    elif operator == "swap":
        other = rng.randrange(size)
        data[at], data[other] = data[other], data[at]
    elif operator == "overwrite":
        for offset in range(min(rng.randint(1, 8), size - at)):
            data[at + offset] = rng.randrange(256)
    elif operator == "duplicate":
        span = bytes(data[at : at + rng.randint(1, 40)])
        data[at:at] = span
    elif operator == "zero":
        for offset in range(min(rng.randint(1, 16), size - at)):
            data[at + offset] = 0
    elif operator == "append":
        data += bytes(rng.randrange(256) for _ in range(rng.randint(1, 12)))
    elif operator == "prepend":
        data[0:0] = rng.choice((b"\xef\xbb\xbf", b"  ", b"x", b"\n", b"[", b"\x00"))
    elif operator == "punctuation":
        data[at] = rng.choice(b'{}[]:,"\\')
    elif operator == "digit":
        positions = [i for i, byte in enumerate(data) if 48 <= byte <= 57]
        if positions:
            data[rng.choice(positions)] = rng.choice(b"0123456789")
    elif operator == "word":
        for old, new in ((b"true", b"false"), (b"false", b"true"), (b"null", b"nul"), (b"crimes", b"crimez"),
                         (b"Z", b"z"), (b"T", b" "), (b"2026", b"2027")):
            if old in data:
                data = bytearray(bytes(data).replace(old, new, 1))
                break
    elif operator == "span-delete":
        del data[at : at + rng.randint(2, 60)]
    else:  # case
        data[at] = data[at] ^ 0x20
    return bytes(data) if data else b""


class FuzzCase(GateCase):
    def setUp(self):
        super().setUp()
        if getattr(self, "_run_ids", None) is None:
            # Run ids are the only random bytes in a baseline: seeded, so the same seed damages the same file.
            self._run_ids = random.Random(0xC0FFEE)
            patcher = mock.patch.object(db.uuid, "uuid4", lambda: uuid.UUID(int=self._run_ids.getrandbits(128), version=4))
            patcher.start()
            self.addCleanup(patcher.stop)

    def reader(self):
        self._to_rollback_mode()
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn

    def ledger_anchor(self, conn, source_id):
        """The latest readable instant of any run of the source: text cells only, read as bytes and decoded strictly here."""
        stamps = []
        query = "SELECT {} FROM import_runs WHERE source_id = ?".format(", ".join(
            "CASE WHEN typeof({0}) = 'text' THEN CAST({0} AS BLOB) END".format(name) for name in ("started_at", "heartbeat_at", "finished_at")))
        for row in conn.execute(query, (source_id,)):
            for value in row:
                try:
                    stamps.append(oracle_instant(value.decode("utf-8")) if value is not None else None)
                except UnicodeDecodeError:
                    pass
        stamps = [stamp for stamp in stamps if stamp is not None]
        return max(stamps) if stamps else None


class StateFuzzTests(FuzzCase):
    def live_on_copy(self, data):
        """A live refresh over a copy of the ledger with ``data`` as its state file: (report, state planned from after)."""
        directory = tempfile.mkdtemp(prefix="cva-fuzz-live-")
        self.addCleanup(shutil.rmtree, directory, True)
        copy = os.path.join(directory, "vehicles.sqlite")
        shutil.copyfile(self.db_path, copy)
        with open(refresh.state_path(copy), "wb") as handle:
            handle.write(data)
        clock = orchestration_tests.FakeClock()
        report = refresh.run_refresh(
            db_path=copy, sources="both", now_fn=clock.now, sleep_fn=clock.sleep, wall_now_fn=lambda: NOW,
            backup_runner=lambda *args: None, opener=SilentOpener())
        # What the next refresh plans from: the saved file when the run saved one, else the damaged one still there.
        self._to_rollback_mode_at(copy)
        conn = sqlite3.connect(copy)
        conn.row_factory = sqlite3.Row
        try:
            return report, refresh._load_gated_state(conn, copy, NOW)[0]
        finally:
            conn.close()

    @staticmethod
    def _to_rollback_mode_at(path):
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            conn.execute("PRAGMA journal_mode = DELETE").fetchall()
        finally:
            conn.close()

    def baselines(self):
        """(label, builder) of intact version 2 files that hold something worth losing, each in its own ledger."""
        def crimes_success():
            self._claimed_success(CRIME_SOURCE_ID, "broad")
            self.mutate_state(lambda state: state.update(maintenance_pending=True, last_attempt_at="2026-10-02T02:00:00Z"))

        def incremental_success():
            self._claimed_success(CPD_SOURCE_ID, "incremental")
            self.mutate_state(lambda state: state.update(maintenance_pending=True))

        def latches_only_the_state_holds():
            crimes_run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "partial",
                                          "budget_reached", "2026-10-05T20:00:00Z", "2026-10-05T23:00:00Z", pages=1)
            state = refresh._empty_state()
            state.update(maintenance_pending=True, last_attempt_at="2026-10-05T23:30:00Z")
            state["crimes"].update(last_attempt_at="2026-10-05T23:00:00Z", last_attempt_run_id=crimes_run,
                                   operator_review_required=True,
                                   latched_fault={"reason": "access_denied", "at": "2026-10-05T23:00:00Z"})
            state["cpd"].update(last_attempt_at="2026-10-05T23:30:00Z", operator_review_required=True,
                                latched_fault={"reason": "schema_changed", "at": "2026-10-05T23:30:00Z"})
            refresh.save_state_atomic(self.db_path, state)

        def maintenance_debt():
            refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=True,
                                                         last_attempt_at="2026-10-05T00:00:00Z"))

        def invalid_instants_outrank_the_real_ones():
            # 80 timestamp-shaped strings that are not instants, every one later than the real anchors.
            note = " ".join("2026-{:02d}-{:02d}T23:59:59Z".format(13 + number // 40, 1 + number % 40) for number in range(80))
            refresh.save_state_atomic(self.db_path, dict(
                refresh._empty_state(), note=note, maintenance_pending=True, last_attempt_at="2026-10-05T00:00:00Z",
                crimes=dict(refresh._empty_state()["crimes"], last_attempt_at="2026-10-05T01:00:00Z")))

        def historical_traversal_activity():
            # A historical traversal is no refresh attempt for a healthy state, but once the state vouches for
            # nothing it is the latest activity of the source and anchors it.
            self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "historical"), "complete", "traversal_complete",
                             "2026-10-05T20:00:00Z", "2026-10-05T23:59:00Z", pages=1)
            refresh.save_state_atomic(self.db_path, dict(refresh._empty_state(), maintenance_pending=True,
                                                         last_attempt_at="2026-10-02T00:00:00Z"))

        return (("rich recheck state", self.rich_state), ("crimes success then fault", crimes_success),
                ("incremental success then fault", incremental_success),
                ("latches only the state holds", latches_only_the_state_holds), ("maintenance debt", maintenance_debt),
                ("invalid instants outrank the real ones", invalid_instants_outrank_the_real_ones),
                ("historical traversal activity", historical_traversal_activity))

    def test_random_byte_damage_to_an_intact_state_is_identical_or_the_gate_latch(self):
        rng = random.Random(STATE_FUZZ_SEED)
        cases = intact = damaged = 0
        problems = []
        for label, build in self.baselines():
            self.tearDown()
            self.setUp()
            build()
            path = refresh.state_path(self.db_path)
            with open(path, "rb") as handle:
                original = handle.read()
            self.assertTrue(oracle_intact(original), label)
            conn = self.reader()
            baseline, _ = refresh._load_gated_state(conn, self.db_path, NOW)
            anchors = {key: self.ledger_anchor(conn, source_id)
                       for key, source_id in (("crimes", CRIME_SOURCE_ID), ("cpd", CPD_SOURCE_ID))}
            for number in range(STATE_CASES_PER_BASELINE):
                data = original
                for _ in range(rng.choice((1, 1, 1, 2, 3))):
                    data = mutate_bytes(rng, data) if data else data
                self.write_state(data)
                cases += 1
                tag = "{} #{} {!r}".format(label, number, data[:50])
                try:
                    state, blocked = refresh._load_gated_state(conn, self.db_path, NOW)
                    kind = refresh.classify_state_file(self.db_path).kind
                except BaseException as error:  # noqa: BLE001
                    problems.append("{}: raised {}".format(tag, type(error).__name__))
                    continue
                if blocked:
                    problems.append(tag + ": the ledger gate fired on a healthy ledger")
                if oracle_intact(data):
                    intact += 1
                    if kind != "intact" or state != baseline:
                        problems.append(tag + ": an intact file was not read exactly as the baseline")
                    continue
                damaged += 1
                if kind != "damaged":
                    problems.append("{}: classified {} but is damaged".format(tag, kind))
                salvaged = oracle_salvage(data)
                for key, source_id in (("crimes", CRIME_SOURCE_ID), ("cpd", CPD_SOURCE_ID)):
                    scope = state[key]
                    latest = [stamp for stamp in (salvaged, anchors[key]) if stamp is not None]
                    expected = max(latest) if latest else None
                    if not (scope["operator_review_required"] and scope["latched_fault"]
                            and scope["latched_fault"]["reason"] == "state_damaged"):
                        problems.append("{} {}: latch dropped".format(tag, key))
                    if scope["last_success_at"] is not None or scope["last_success_run_id"] is not None:
                        problems.append("{} {}: success inferred".format(tag, key))
                    if refresh._parse_utc_timestamp(scope["last_attempt_at"]) != expected:
                        problems.append("{} {}: anchor {} is not the latest readable instant".format(tag, key, scope["last_attempt_at"]))
                if not state["maintenance_pending"] or state["last_success_at"] is not None:
                    problems.append(tag + ": maintenance dropped or a shared success inferred")
                if number % 20 == 0:  # the whole dry run, a sample of the cases
                    try:
                        plan = self.dry()
                    except BaseException as error:  # noqa: BLE001
                        problems.append("{}: dry run raised {}".format(tag, type(error).__name__))
                        continue
                    for key in ("crimes", "cpd"):
                        cadence = plan["cadence"][key + "_cadence"]
                        if cadence["due"] or cadence["latched_fault"]["reason"] != "state_damaged":
                            problems.append("{} {}: the dry run did not report the latch".format(tag, key))
                if number % 100 == 7:  # a live run on a copy, a smaller sample: any request fails the test
                    try:
                        live, saved = self.live_on_copy(data)
                    except BaseException as error:  # noqa: BLE001
                        problems.append("{}: live run raised {}".format(tag, type(error).__name__))
                    else:
                        if live["status"] == "complete" or not all(saved[key]["operator_review_required"] for key in ("crimes", "cpd")):
                            problems.append("{}: after the live run the sources are not both latched".format(tag))
            self.write_state(original)
        if os.environ.get("CVA_FUZZ_REPORT"):
            print("state fuzz: seed={:#x} baselines=7 cases={} intact-identical={} damaged-latched={}".format(
                STATE_FUZZ_SEED, cases, intact, damaged))
        self.assertGreater(cases, 2700)
        self.assertGreater(damaged, 2200)
        self.assertEqual(problems, [], "\n".join(problems[:15]) + "\n{} problems in {} cases".format(len(problems), cases))

    def test_random_byte_damage_to_a_legacy_file_is_never_a_crash_and_never_weaker_than_the_gate(self):
        rng = random.Random(STATE_FUZZ_SEED ^ 0x1E6AC)
        original = json.dumps(legacy_state(), indent=2, sort_keys=True).encode()
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial", "budget_reached",
                         "2026-10-15T01:00:00Z", "2026-10-16T15:12:11Z", pages=1)
        conn = self.reader()
        self.write_state(original)
        baseline, _ = refresh._load_gated_state(conn, self.db_path, NOW)
        self.assertEqual(refresh.classify_state_file(self.db_path).kind, "legacy")
        problems = []
        kinds = {"legacy": 0, "damaged": 0}
        for number in range(STATE_CASES_PER_BASELINE * 2):
            data = original
            for _ in range(rng.choice((1, 1, 2))):
                data = mutate_bytes(rng, data) if data else data
            self.write_state(data)
            tag = "legacy #{} {!r}".format(number, data[:50])
            try:
                state, _ = refresh._load_gated_state(conn, self.db_path, NOW)
                read = refresh.classify_state_file(self.db_path)
            except BaseException as error:  # noqa: BLE001
                problems.append("{}: raised {}".format(tag, type(error).__name__))
                continue
            kinds[read.kind] += 1
            if read.kind == "damaged":
                for key in ("crimes", "cpd"):
                    if not (state[key]["operator_review_required"] and state[key]["latched_fault"]["reason"] == "state_damaged"):
                        problems.append("{} {}: latch dropped".format(tag, key))
                if not state["maintenance_pending"]:
                    problems.append(tag + ": maintenance dropped")
            elif read.kind == "legacy":
                try:
                    same = json.loads(data.decode("utf-8")) == json.loads(original.decode("utf-8"))
                except ValueError:
                    same = False
                if same and state != baseline:
                    problems.append(tag + ": an unchanged legacy document was read differently")
            else:
                problems.append("{}: a legacy file read as {}".format(tag, read.kind))
        if os.environ.get("CVA_FUZZ_REPORT"):
            print("legacy fuzz: seed={:#x} cases={} {}".format(STATE_FUZZ_SEED ^ 0x1E6AC, sum(kinds.values()), kinds))
        self.assertGreater(kinds["damaged"], 400)
        self.assertEqual(problems, [], "\n".join(problems[:15]))


class OtherSource:
    """Stands for the other registered source: a value that is valid by itself and wrong for the row it lands on."""


class Raw(bytes):
    """Bytes stored with TEXT storage class (``CAST(? AS TEXT)``), as one flipped byte leaves a text cell: it may not be UTF-8."""


def store(conn, rowid, column, value):
    """One column write: a ``Raw`` value keeps the TEXT storage class, anything else binds as it is."""
    marker = "CAST(? AS TEXT)" if isinstance(value, Raw) else "?"
    conn.execute("UPDATE import_runs SET {} = {} WHERE rowid = ?".format(column, marker), (bytes(value) if isinstance(value, Raw) else value, rowid))


class LedgerFuzzTests(FuzzCase):
    """Random single and multi-column damage to ledger rows, against pools of values no writer produces.

    The pools include text that is not UTF-8 (``Raw``): one such cell must be damage to its own row and
    nothing else, with every readable instant beside it still anchoring the cooldown.
    """

    INVALID = {
        "id": ("garbage", "6FA459EA-EE8A-4CA3-9B2D-0242AC120002", "6fa459ea-ee8a-11ec-8ea0-0242ac120002", 7, b"x", "",
               None, "a" * 4097, Raw(b"\x80"), Raw(b"6fa459ea-ee8a-41ec-8ea0-0242ac12000\xff")),
        # The other registered source is listed twice, so that it is drawn as often as the values that are not sources.
        "source_id": ("damaged-source", "Chicago-Crimes", "", 5, b"x", "s" * 4097, Raw(b"\xc3\x28"), OtherSource, OtherSource),
        "status": ("UNKNOWN", "Complete", "", 5, b"x", Raw(b"\xff")),
        "reason": ("a_reason_nobody_writes", "TRAVERSAL_COMPLETE", "", 7, b"x", Raw(b"traversal_complete\x80")),
        "started_at": ("garbage", "2026-10-01 01:00:00", "2026-10-01T01:00:61Z", "2026-13-01T01:00:00Z", "2099-01-01T00:00:00Z",
                       "", 5, b"x", "2026-10-1T01:00:00Z", Raw(b"2026-10-01T01:00:00\x80")),
        "heartbeat_at": ("garbage", "2026-10-01T01:00:61Z", "", 5, b"x", "2026-10-01T01:00:00+00:00", Raw(b"\x80")),
        "finished_at": ("garbage", "2026-10-01T01:00:61Z", "", 5, b"x", "2026-02-30T01:00:00Z", Raw(b"\xff\xfe")),
        "pages_committed": (-1, 0.5, "x", b"x", float("inf")),
        "rows_seen": (-1, 0.5, "x", b"x", float("-inf")),
        "rows_written": (-1, 0.5, "x", b"x", float("inf")),
        "page_budget": (0, -1, 0.5, "x", b"x"),
        "requested_from": ("garbage", "2026-02-30", "2026-10-01T00:00:00", 5, b"x", "", Raw(b"2026-10-\x80")),
        "requested_to": ("garbage", "2026-02-30", "2026-10-01T00:00:00", 5, b"x", "", Raw(b"\x80")),
        "schema_version": ("", b"1", "v" * 4097, Raw(b"\x80")),
        "query_signature": ("", "not json", "[]", "null", "7", "{}", '{"source": 5}', DEEP, "NaN", b"{}",
                            '{"source": "x"}', '{"page_size": -1}', Raw(b'{"source": "\x80"}')),
        "cursor": ("not json", "[]", "null", "7", DEEP, "NaN", '{"a": NaN}', '{"a": 1e999}', b"{}", "",
                   '{"a":' * 40 + "0" + "}" * 40, Raw(b'{"a":"\x80"}'), Raw(b"\x80")),
    }
    BENIGN = {"page_budget": (None, 5, 10 ** 6)}
    COLUMNS = tuple(INVALID)

    def baselines(self):
        def claimed(source_id, kind):
            return lambda: self._claimed_success(source_id, kind, ("2026-10-05",) if kind == "recheck" else ())

        def three_rows():
            LedgerRowTableTests.build(self)
            state = refresh._empty_state()
            state.update(maintenance_pending=True, last_attempt_at="2026-10-03T03:00:00Z")
            state["crimes"].update(last_attempt_at="2026-10-02T03:00:00Z", operator_review_required=True,
                                   latched_fault={"reason": "access_denied", "at": "2026-10-02T03:00:00Z"})
            refresh.save_state_atomic(self.db_path, state)

        def lost_state():
            self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "failed", "schema_changed",
                             "2026-10-04T01:00:00Z", "2026-10-05T01:00:00Z", pages=1)
            self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "partial", "budget_reached",
                             "2026-10-04T01:00:00Z", "2026-10-05T02:00:00Z", pages=1)

        return (("crimes success then fault", claimed(CRIME_SOURCE_ID, "broad")),
                ("incremental success then fault", claimed(CPD_SOURCE_ID, "incremental")),
                ("recheck success then fault", claimed(CPD_SOURCE_ID, "recheck")),
                ("three rows, a state of its own", three_rows), ("lost state, faults in the ledger", lost_state))

    def test_random_column_damage_is_identical_to_the_healthy_baseline_or_the_gate_latch_with_zero_requests(self):
        def failed_backup(*args):
            raise refresh.RefreshError("synthetic unavailable backup destination", reason="backup_failed")

        rng = random.Random(LEDGER_FUZZ_SEED)
        cases = latched = identical = flipped = other_live = 0
        problems = []
        for label, build in self.baselines():
            self.tearDown()
            self.setUp()
            build()
            conn = self.reader()
            conn.execute("PRAGMA ignore_check_constraints = ON")
            rows = [dict(row) for row in conn.execute("SELECT rowid AS rid, * FROM import_runs ORDER BY rowid")]
            state_path = refresh.state_path(self.db_path)
            original_state = None
            if os.path.exists(state_path):
                with open(state_path, "rb") as handle:
                    original_state = handle.read()
            file_floor = {}
            if original_state is not None:
                document = json.loads(original_state.decode("utf-8"))
                for key in ("crimes", "cpd"):
                    stamps = [oracle_instant(document[key].get(name)) for name in refresh._INSTANT_FIELDS]
                    file_floor[key] = max((stamp for stamp in stamps if stamp is not None), default=None)
                stamps = [oracle_instant(document.get(name)) for name in refresh._INSTANT_FIELDS]
                file_floor["shared"] = max((stamp for stamp in stamps if stamp is not None), default=None)
            baseline, _ = refresh._load_gated_state(conn, self.db_path, NOW)
            self.assertTrue(refresh.check_ledger_integrity(conn, NOW)["ok"], label)
            baseline_plan = self.dry()
            owner = {row["rid"]: ("crimes" if row["source_id"] == CRIME_SOURCE_ID else "cpd") for row in rows}
            for number in range(LEDGER_CASES_PER_BASELINE):
                row = rng.choice(rows)
                columns = rng.sample(self.COLUMNS, rng.choice((1, 1, 1, 2, 3)))
                changes, invalid = {}, False
                for column in columns:
                    if column in self.BENIGN and rng.random() < 0.5:
                        changes[column] = rng.choice(self.BENIGN[column])
                    else:
                        changes[column] = rng.choice(self.INVALID[column])
                        invalid = True
                if changes.get("source_id") is OtherSource:
                    # The row says it is the other source's while its signature says it is its own, so it
                    # could be either's. (A signature damaged beside it leaves the row nothing to disagree
                    # with: that combination is decided by the sources whose state names the run, and has
                    # its own regression.)
                    changes["source_id"] = CPD_SOURCE_ID if row["source_id"] == CRIME_SOURCE_ID else CRIME_SOURCE_ID
                    changes.pop("query_signature", None)
                    flipped += 1
                if not invalid:
                    expected = set()
                elif "source_id" in changes:  # an owner nobody can name could be either source
                    expected = {"crimes", "cpd"}
                else:
                    expected = {owner[row["rid"]]}
                for column, value in changes.items():
                    store(conn, row["rid"], column, value)
                cases += 1
                tag = "{} #{} {}".format(label, number, {k: (v if not isinstance(v, (str, bytes)) or len(v) < 30 else v[:12]) for k, v in changes.items()})
                try:
                    verdict = refresh.check_ledger_integrity(conn, NOW)
                    state, blocked = refresh._load_gated_state(conn, self.db_path, NOW)
                except BaseException as error:  # noqa: BLE001
                    problems.append("{}: raised {}".format(tag, type(error).__name__))
                    for column in changes:
                        conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(column), (row[column], row["rid"]))
                    continue
                if verdict["sources"] != expected or blocked != expected:
                    problems.append("{}: the gate blocked {} / {}, expected {}".format(tag, verdict["sources"], blocked, expected))
                if invalid:
                    latched += 1
                    for key in ("crimes", "cpd"):
                        if key in expected:
                            scope = state[key]
                            if not (scope["operator_review_required"] and scope["latched_fault"]["reason"] == "ledger_damaged"):
                                problems.append("{} {}: latch dropped".format(tag, key))
                            if scope["last_success_at"] is not None or scope["last_success_run_id"] is not None:
                                problems.append("{} {}: success inferred".format(tag, key))
                            # Never earlier than a readable instant the file held or the damaged ledger still shows
                            # (an instant the damage itself made unreadable is gone, and cannot be one: a row whose
                            # three activity cells are all damaged leaves nothing to anchor on).
                            floors = [stamp for stamp in (file_floor.get(key), self.ledger_anchor(
                                conn, CRIME_SOURCE_ID if key == "crimes" else CPD_SOURCE_ID)) if stamp is not None]
                            have = refresh._parse_utc_timestamp(scope["last_attempt_at"])
                            if floors and (have is None or have < max(floors)):
                                problems.append("{} {}: anchor {} earlier than a readable instant".format(tag, key, scope["last_attempt_at"]))
                        elif state[key] != baseline[key]:
                            problems.append("{} {}: the other source changed".format(tag, key))
                    if not state["maintenance_pending"] or state["last_success_at"] is not None:
                        problems.append(tag + ": maintenance dropped or a shared success inferred")
                    shared = refresh._parse_utc_timestamp(state["last_attempt_at"])
                    if file_floor.get("shared") is not None and (shared is None or shared < file_floor["shared"]):
                        problems.append(tag + ": the shared anchor moved earlier")
                else:
                    identical += 1
                    if state != baseline:
                        problems.append(tag + ": a harmless change altered the state")
                if number % 12 == 0:  # the dry run, a sample of the cases
                    plan = self.dry()
                    if invalid:
                        if (plan["status"], plan["reason"]) != ("blocked", "ledger_damaged") or set(plan["blocked_sources"]) != expected:
                            problems.append("{}: dry run reports {} {}".format(tag, plan["status"], plan["blocked_sources"]))
                    elif plan != baseline_plan:
                        problems.append(tag + ": a harmless change altered the dry run")
                if invalid and number % 35 == 0:  # the live run: zero requests, no new run, a saved latch
                    runs = self.rows()
                    report = self.live(backup_runner=lambda *a: self.fail("no backup for a blocked run"))
                    if (report["status"], report["reason"]) != ("failed", "ledger_damaged") or self.rows() != runs:
                        problems.append("{}: live run {} {} rows {}->{}".format(tag, report["status"], report["reason"], runs, self.rows()))
                    saved_state = refresh.load_raw_state(self.db_path)
                    for key in expected:
                        if not saved_state[key]["operator_review_required"]:
                            problems.append("{} {}: the live run did not save the latch".format(tag, key))
                    # The live run saved its latch over the state file: the baseline's goes back for the next case.
                    if original_state is None:
                        os.unlink(refresh.state_path(self.db_path))
                    else:
                        self.write_state(original_state)
                if invalid and len(expected) == 1 and number % 25 == 0:
                    # A live run of the other source (it stops at its backup, or has nothing due): what the gate
                    # latched for the source it does not request is saved all the same.
                    (other,) = {"crimes", "cpd"} - expected
                    other_live += 1
                    try:
                        self.live(sources=other, backup_runner=failed_backup)
                    except refresh.RefreshError:
                        pass
                    saved_state = refresh.load_raw_state(self.db_path)
                    for key in expected:
                        if not (saved_state[key]["operator_review_required"] and saved_state["maintenance_pending"]):
                            problems.append("{} {}: a live run of the other source did not save the latch".format(tag, key))
                    if original_state is None:
                        if os.path.exists(refresh.state_path(self.db_path)):
                            os.unlink(refresh.state_path(self.db_path))
                    else:
                        self.write_state(original_state)
                for column in changes:
                    conn.execute("UPDATE import_runs SET {} = ? WHERE rowid = ?".format(column), (row[column], row["rid"]))
        if os.environ.get("CVA_FUZZ_REPORT"):
            print("ledger fuzz: seed={:#x} baselines=5 cases={} gate-latched={} identical={} other-source-flips={} "
                  "live-runs-of-the-other-source={}".format(LEDGER_FUZZ_SEED, cases, latched, identical, flipped, other_live))
        self.assertGreater(cases, 1400)
        self.assertGreater(flipped, 20)
        self.assertGreater(other_live, 10)
        self.assertGreater(latched, 1000)
        self.assertEqual(problems, [], "\n".join(problems[:15]) + "\n{} problems in {} cases".format(len(problems), cases))


class HandlerFindingTests(GateCase):
    """Regressions for the broad handlers that swallowed an internal failure (the round-six findings).

    Each fails on the code before the handlers were narrowed: the failure was read as an ordinary verdict
    ("no evidence", "no recorded bound", "the state cannot be read") that changed a plan or a cadence, so
    the run requested, or saved a weaker state, with no ledger latch. Now the failure either reaches a
    gated boundary (``ledger_damaged``, no request, saved in a live run) or leaves ``run_refresh`` as it
    is before anything was written or requested.
    """

    failing = ReconciliationFailureTests.failing

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(refresh, "chicago_today", lambda: date(2026, 10, 6))
        patcher.start()
        self.addCleanup(patcher.stop)

    def state_bytes(self):
        path = refresh.state_path(self.db_path)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    def assert_blocked(self, plan, live, opener, keys, requested=None):
        """Dry and live both stop at the ledger latch on ``keys``; ``requested`` are those the run asked for."""
        requested = keys if requested is None else requested
        self.assertEqual((plan["status"], plan["blocked_reason"]), ("blocked", "ledger_damaged"))
        self.assertEqual(sorted(plan["blocked_sources"]), sorted(requested))
        self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
        self.assertEqual(opener.calls, [], "a blocked run made a request")
        saved = refresh.load_raw_state(self.db_path)
        for key in keys:
            self.assert_gate_latch(saved, key, "ledger_damaged", False)

    # Finding 1: ``_has_incremental_evidence`` read any exception as "no evidence".
    def evidence_only_in_the_cursor(self):
        """No state file; a Find My Car run whose one incremental fingerprint is its cursor, an hour ago."""
        run_id = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                                  "2026-10-06T10:00:00Z", "2026-10-06T11:00:00Z", pages=1, written=1)
        self.damage(run_id, cursor=json.dumps({"baseline_max_id": 0}))
        control = self.dry(sources="cpd", cpd_mode="incremental")
        self.assertFalse(control["cadence"]["cpd_cadence"]["due"])  # recovery counts it as a refresh attempt

    def test_1_an_evidence_check_that_fails_is_the_ledger_latch_not_no_evidence(self):
        self.evidence_only_in_the_cursor()
        with self.failing(cpd_incremental, "_has_incremental_evidence", TypeError("synthetic"), once=True):
            plan = self.dry(sources="cpd", cpd_mode="incremental")
        self.assertFalse(plan["cadence"]["cpd_cadence"]["due"])
        opener = RefusingOpener()
        with self.failing(cpd_incremental, "_has_incremental_evidence", TypeError("synthetic"), once=True):
            live = self.live(sources="cpd", cpd_mode="incremental", opener=opener)
        self.assert_blocked(plan, live, opener, ["crimes", "cpd"], requested=["cpd"])

    def test_1_an_evidence_check_that_always_fails_leaves_the_run_before_anything_is_written(self):
        self.evidence_only_in_the_cursor()
        opener = RefusingOpener()
        with self.failing(cpd_incremental, "_has_incremental_evidence", TypeError("synthetic")):
            with self.assertRaises(TypeError):
                self.dry(sources="cpd", cpd_mode="incremental")
            with self.assertRaises(TypeError):
                self.live(sources="cpd", cpd_mode="incremental", opener=opener)
        self.assertEqual(opener.calls, [])
        self.assertIsNone(self.state_bytes())

    # Finding 2: the crime planner read a failure of the signature fallback as "no recorded bound".
    def test_2_a_signature_fallback_that_fails_is_the_ledger_latch_not_a_narrower_scope(self):
        self._ledger_run(CRIME_SOURCE_ID, crimes.query_signature("2026-01-01", "2026-02-01", 5000), "complete",
                         "traversal_complete", "2026-02-01T01:00:00Z", "2026-02-01T02:00:00Z", pages=1)
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        control = self.dry(sources="crimes")
        self.assertEqual(control["crimes_plan"]["since"], "2026-01-25")  # catch-up from the recorded bound
        with self.failing(refresh, "_stored_signature", TypeError("synthetic"), once=True):
            plan = self.dry(sources="crimes")
        opener = RefusingOpener()
        with self.failing(refresh, "_stored_signature", TypeError("synthetic"), once=True):
            live = self.live(sources="crimes", opener=opener)
        self.assert_blocked(plan, live, opener, ["crimes"])
        # What the stored signature itself can say (it is unreadable) stays the planner's ordinary verdict.
        self.tearDown()
        self.setUp()
        run_id = self._ledger_run(CRIME_SOURCE_ID, crimes.query_signature("2026-01-01", "2026-02-01", 5000),
                                  "complete", "traversal_complete", "2026-02-01T01:00:00Z", "2026-02-01T02:00:00Z")
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            row = conn.execute("SELECT query_signature FROM import_runs WHERE id = ?", (run_id,)).fetchone()
            with mock.patch.object(refresh, "_stored_signature", side_effect=refresh.ResumeMismatch("unreadable")):
                self.assertEqual(refresh.plan_crime_scope(conn, refresh._empty_state())["since"], "2026-09-01")
        finally:
            conn.close()
        self.assertIsNotNone(row)

    # Finding 3: the last-resort builder and the contained loaders swallowed what they could not read.
    def test_3_a_ledger_read_that_fails_under_a_damaged_state_is_the_latch_force_cannot_clear(self):
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                         "traversal_complete", "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        self.write_state('{"last_attempt_at":"2026-10-06T11:59:00Z"')
        with self.failing(refresh, "_ledger_source", sqlite3.DatabaseError("synthetic"), once=True):
            plan = self.dry(force=True)
        opener = RefusingOpener()
        with self.failing(refresh, "_ledger_source", sqlite3.DatabaseError("synthetic"), once=True):
            live = self.live(force=True, opener=opener)
        self.assert_blocked(plan, live, opener, ["crimes", "cpd"])
        saved = refresh.load_raw_state(self.db_path)
        for key in ("crimes", "cpd"):
            self.assertGreaterEqual(saved[key]["last_attempt_at"], "2026-10-06T11:59:00Z")

    def test_3_a_state_validation_that_always_fails_saves_nothing_weaker(self):
        state = refresh._empty_state()
        state["last_attempt_at"] = "2026-10-06T11:00:00Z"
        for key in ("crimes", "cpd"):
            state[key]["last_attempt_at"] = "2026-10-06T11:00:00Z"
        refresh.save_state_atomic(self.db_path, state)
        before = self.state_bytes()
        opener = RefusingOpener()
        with self.failing(refresh, "_validate_state", TypeError("synthetic")):
            with self.assertRaises(TypeError):
                self.dry()
            with self.assertRaises(TypeError):
                self.live(opener=opener, backup_runner=lambda *args: self.fail("nothing may be backed up"))
        self.assertEqual(opener.calls, [])
        self.assertEqual(self.state_bytes(), before)

    def test_3_the_contained_loaders_latch_the_ledger_and_keep_the_files_instants(self):
        state = refresh._empty_state()
        state["cpd"]["last_attempt_at"] = "2026-10-05T05:00:00Z"
        refresh.save_state_atomic(self.db_path, state)
        cases = (
            ("_load_state", "_reconcile", lambda conn: refresh._load_state(conn, self.db_path, now_epoch=NOW)),
            ("reconcile_state_with_db", "_reconcile",
             lambda conn: refresh.reconcile_state_with_db(conn, refresh.load_raw_state(self.db_path), now_epoch=NOW)),
            ("recover_state_from_ledger", "_recover_from_ledger",
             lambda conn: refresh.recover_state_from_ledger(conn, now_epoch=NOW)),
        )
        for loader, inner, load in cases:
            with self.subTest(loader=loader):
                conn = refresh._open_readonly_snapshot(self.db_path)
                try:
                    with self.failing(refresh, inner, TypeError("synthetic")):
                        got = load(conn)
                finally:
                    conn.close()
                for key in ("crimes", "cpd"):
                    self.assert_gate_latch(got, key, "ledger_damaged", False)
                if loader != "recover_state_from_ledger":
                    self.assertEqual(got["cpd"]["last_attempt_at"], "2026-10-05T05:00:00Z")

    # Finding 4: the coverage run of a no-work check was the one persisted identifier never validated.
    def no_work_marker(self):
        coverage = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "partial", "budget_reached",
                                    "2026-09-01T00:00:00Z", "2026-09-01T01:00:00Z")
        report = self.live(sources="cpd", cpd_mode="recheck", wall_now_fn=lambda: NOW - 600)
        self.assertEqual((report["status"], report["reason"]), ("skipped", "no_results"))
        scope = refresh.load_raw_state(self.db_path)["cpd"]["last_check_scope"]
        self.assertEqual(scope, {"reason": "no_results", "coverage_run_id": coverage})
        return coverage

    def test_4_a_coverage_run_id_that_is_not_a_uuid4_keeps_the_no_work_cooldown(self):
        coverage = self.no_work_marker()
        control = self.dry(sources="cpd", cpd_mode="incremental")
        self.assertFalse(control["cadence"]["cpd_cadence"]["due"])  # the marker's cooldown covers either mode
        signed = self.state_bytes()
        for label, value in RunIdentifierTests.not_uuid4(coverage):
            with self.subTest(value=label):
                self.write_state(signed)
                self.mutate_state(lambda state: state["cpd"]["last_check_scope"].update(coverage_run_id=value))
                self.assertEqual(refresh.classify_state_file(self.db_path).kind, "intact")
                plan = self.dry(sources="cpd", cpd_mode="incremental")
                cadence = plan["cadence"]["cpd_cadence"]
                self.assertEqual((cadence["due"], (cadence["latched_fault"] or {}).get("reason")), (False, "state_damaged"))
                self.assertTrue(plan["maintenance_pending"])
                if label == "version 5":
                    opener = RefusingOpener()
                    live = self.live(sources="cpd", cpd_mode="incremental", opener=opener)
                    self.assertEqual(opener.calls, [], "a request followed the cleared cooldown")
                    self.assertNotEqual(live["status"], "complete")
        # A valid uuid4 of no run in the ledger is an outdated marker, cleared as it always was.
        self.write_state(signed)
        absent = str(uuid.UUID(int=uuid.uuid4().int))
        self.mutate_state(lambda state: state["cpd"]["last_check_scope"].update(coverage_run_id=absent))
        loaded = self.load()
        self.assertIsNone(loaded["cpd"]["last_check_scope"])
        self.assertFalse(loaded["cpd"]["operator_review_required"])

    def test_4_every_identifier_a_live_run_persists_is_one_the_validation_covers(self):
        """The writer side of the audit: walk what real runs save and hold every identifier to ``FIELDS``."""
        found = set()

        def walk(value, path):
            if isinstance(value, dict):
                for name, item in value.items():
                    step = "*" if path and path[-1] == "date_queue_history" else name
                    if isinstance(name, str) and name.endswith("run_id") and item is not None:
                        found.add(".".join(path + (name,)).replace(".*", ""))
                        self.assertTrue(RunIdentifierTests.is_uuid4(item), (path, name, item))
                    walk(item, path + (step,))

        self.no_work_marker()
        walk(refresh.load_raw_state(self.db_path), ())
        self.tearDown()
        self.setUp()
        self.rich_state()
        RunIdentifierTests.full_state(self)
        walk(refresh.load_raw_state(self.db_path), ())
        self.assertEqual(found, set(RunIdentifierTests.FIELDS))
        names = {path.rsplit(".", 1)[-1] for path in RunIdentifierTests.FIELDS}
        source = inspect.getsource(refresh)
        written = set(re.findall(r'"([a-z_]*run_id)"', source))
        self.assertLessEqual(written - {"resume_run_id", "run_id"}, names)

    # After the requests: the recheck readback that cannot be read with nothing in flight (it was swallowed,
    # and the run recorded a success over a ledger it could not read back).
    def test_a_recheck_readback_that_fails_with_nothing_in_flight_is_the_ledger_latch_not_a_success(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")

        def fake_recheck(conn, client_factory, dates=None, **kwargs):
            run = db.start_run(conn, CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature())
            kwargs["on_run_start"](run)
            verdicts = {day: {"status": refresh.cpd_recheck.STATUS_VERIFIED, "attempts": 1, "pages": 1, "new": 0}
                        for day in dates}
            conn.execute("UPDATE import_runs SET cursor = ?, pages_committed = 1 WHERE id = ?",
                         (json.dumps({"dates": verdicts, "totals": {"dates": len(verdicts)}}), run.id))
            db.finish_run(conn, run, "complete", "traversal_complete")
            return {"run_id": run.id, "source": CPD_SOURCE_ID, "mode": "recheck", "status": "complete",
                    "reason": "traversal_complete", "dates_requested": len(dates), "dates": verdicts,
                    "pages_committed": 1, "rows_seen": 1, "rows_written": 0}

        real_connect = refresh.connect
        readback = "SELECT source_id, query_signature, cursor, pages_committed"
        with mock.patch.object(refresh.cpd_recheck, "recheck", side_effect=fake_recheck), mock.patch.object(
            refresh, "connect", lambda *args, **kwargs: orchestration_tests.ReadbackReturns(
                real_connect(*args, **kwargs), sqlite3.DatabaseError("synthetic"), statement=readback)):
            report = self.live(sources="cpd", cpd_mode="recheck", force=True,
                               wall_now_fn=lambda: NOW + 10 * 86400)
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "cpd", "ledger_damaged", False)
        self.assertIsNone(saved["last_success_at"])

    # Finding 5 is the healthy parity golden: its outdated marker names a valid uuid4 absent from the ledger.


class VerdictLifecycleFindingTests(GateCase):
    """Regressions for the second handler review: verdicts derived but not kept, and failures read as data.

    Each fails on the code of the first handler round. F1: an internal failure while Gate A judged the
    file became a ``state_damaged`` verdict that the read under the lock then discarded (a request, nothing
    latched) or that a skipped tick never kept; a Gate A verdict is now a function of the file's bytes
    alone, and anything else propagates before anything is written or requested. F2: the recheck planner
    read an internal failure while converting a valid start as a malformed one, and planned a settled date
    again. F3: the counter readback swallowed a failure on the success path and recorded a success. F4: a
    failure of the incremental evidence check promoted a historical traversal to the latest refresh run and
    erased an older latch.
    """

    failing = ReconciliationFailureTests.failing
    state_bytes = HandlerFindingTests.state_bytes

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(refresh, "chicago_today", lambda: date(2026, 10, 6))
        patcher.start()
        self.addCleanup(patcher.stop)

    def untouched(self, before, rows):
        self.assertEqual(self.state_bytes(), before, "the private state was written")
        self.assertEqual(self.rows(), rows, "a run was started")

    # F1: Gate A is a function of the file's bytes.
    def crimes_due(self):
        self._ledger_run(CRIME_SOURCE_ID, crimes.query_signature("2026-01-01", "2026-02-01", 5000), "complete",
                         "traversal_complete", "2026-02-01T01:00:00Z", "2026-02-01T02:00:00Z", pages=1)
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        return {"sources": "crimes"}

    def not_due(self, owed=False):
        state = InjectionCase._recent_successes(self)
        if owed:
            state.update(maintenance_pending=True, last_attempt_at="2026-10-04T08:31:00Z", last_success_at=None,
                         last_success_scope=None)
        refresh.save_state_atomic(self.db_path, state)
        return {"sources": "both", "cpd_mode": "incremental"}

    def baselines(self):
        return (("due", self.crimes_due), ("not due", self.not_due), ("maintenance owed", lambda: self.not_due(True)))

    def test_f1_an_internal_failure_while_the_file_is_judged_propagates_before_anything(self):
        for label, build in self.baselines():
            for call in (1, 2):  # the preflight's reading, and the one under the workflow lock
                with self.subTest(baseline=label, call=call):
                    self.tearDown()
                    self.setUp()
                    options = build()
                    before, rows = self.state_bytes(), self.rows()
                    real, calls, error = refresh._classify_state_file, [], TypeError("synthetic Gate A failure")

                    def judge(*args, **kwargs):
                        calls.append(1)
                        if len(calls) == call:
                            raise error
                        return real(*args, **kwargs)

                    opener = RefusingOpener()
                    with mock.patch.object(refresh, "_classify_state_file", judge):
                        if call == 1:
                            with self.assertRaises(TypeError) as caught:
                                self.dry(**options)
                            self.assertIs(caught.exception, error)
                            del calls[:]
                        try:
                            report = self.live(opener=opener, **options)
                        except TypeError as exc:
                            self.assertIs(exc, error)
                        else:
                            # A tick that stops before the lock never reads the file a second time.
                            self.assertEqual((call, report["status"]), (2, "skipped"))
                            self.assertEqual(len(calls), 1)
                    self.assertEqual(opener.calls, [], "a request followed a failure of Gate A")
                    self.untouched(before, rows)
        # The gate itself: the failure is no verdict on the file.
        self.write_state(b"{}")
        with mock.patch.object(refresh, "_classify_state_file", side_effect=TypeError("synthetic")):
            with self.assertRaises(TypeError):
                refresh.classify_state_file(self.db_path)

    def test_f1_two_readings_of_the_same_bytes_that_disagree_fail_visibly(self):
        for label, build in self.baselines():
            for first in (True, False):  # which of the two readings is the one that came out differently
                with self.subTest(baseline=label, preflight_differs=first):
                    self.tearDown()
                    self.setUp()
                    options = build()
                    before, rows = self.state_bytes(), self.rows()
                    real, calls = refresh._classify_state_file, []

                    def judge(*args, **kwargs):
                        calls.append(1)
                        read = real(*args, **kwargs)
                        if (len(calls) == 1) == first:
                            return read._replace(kind="damaged", document=None, salvaged=None, why="unreadable")
                        return read

                    opener = RefusingOpener()
                    with mock.patch.object(refresh, "_classify_state_file", judge):
                        try:
                            report = self.live(opener=opener, **options)
                        except refresh.RefreshError as exc:
                            self.assertEqual((exc.reason, len(calls)), ("state_unstable", 2))
                        else:
                            # A tick the preflight finds nothing to do for reads the file once: nothing to
                            # compare, and nothing kept or requested on that one reading.
                            self.assertEqual((len(calls), report["status"]), (1, "skipped"))
                            self.assertNotEqual(label, "due")
                    self.assertEqual(opener.calls, [])
                    self.untouched(before, rows)

    def test_f1_a_validation_verdict_the_same_bytes_do_not_give_again_fails_visibly(self):
        # The validation of a trusted document is part of the verdict on the file (its damage is
        # ``state_damaged``): a reading that found damage the next reading of the same bytes does not find is
        # refused as visibly as a classification that changed, never dropped by the read under the lock.
        options = self.crimes_due()
        before, rows = self.state_bytes(), self.rows()
        real, calls = refresh._validate_state, []

        def validate(*args, **kwargs):
            calls.append(1)
            reconciled, damage, meta_bad = real(*args, **kwargs)
            if len(calls) == 1:
                damage = dict(damage, crimes=True)
            return reconciled, damage, meta_bad

        opener = RefusingOpener()
        with mock.patch.object(refresh, "_validate_state", validate):
            with self.assertRaises(refresh.RefreshError) as caught:
                self.live(opener=opener, **options)
        self.assertEqual(caught.exception.reason, "state_unstable")
        self.assertEqual(opener.calls, [])
        self.untouched(before, rows)

    def test_f1_when_another_writer_changed_the_file_the_reading_under_the_lock_decides(self):
        real_lock = refresh.workflow_lock
        damaged = b'{"last_attempt_at":'  # no instant left to anchor on, so its maintenance is owed at once
        for label, preflight, locked, requested in (("damaged after the preflight", None, damaged, False),
                                                    ("repaired after the preflight", damaged, None, True)):
            with self.subTest(case=label):
                self.tearDown()
                self.setUp()
                options = self.crimes_due()
                due = self.state_bytes()
                if preflight is not None:
                    self.write_state(preflight)

                @contextlib.contextmanager
                def writer_then_lock(*args, _bytes=locked or due, **kwargs):
                    self.write_state(_bytes)  # another writer, between the preflight and the lock
                    with real_lock(*args, **kwargs):
                        yield

                opener = RefusingOpener()
                with mock.patch.object(refresh, "workflow_lock", writer_then_lock):
                    try:
                        self.live(opener=opener, **options)
                    except RequestFailed:
                        pass  # the refusing opener: the due source was requested
                self.assertEqual(bool(opener.calls), requested, label)
                reloaded = self.load()  # what the next tick plans from: kept, or derived again from the file
                if requested:
                    self.assertIsNone(reloaded["crimes"]["latched_fault"])
                else:  # the maintenance a damaged file owes ran in this tick; the latch stays
                    self.assertTrue(reloaded["crimes"]["operator_review_required"])
                    self.assertEqual(reloaded["crimes"]["latched_fault"]["reason"], "state_damaged")
                    self.assertIsNone(reloaded["crimes"]["last_success_at"])

    # F2: a valid stored start that cannot be converted is no malformed start.
    def settled_date(self):
        self._seed_cpd_coverage_run_at_boundary("2026-09-20")
        run_id = self._ledger_run(CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature(), "complete", "no_results",
                                  "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        self.damage(run_id, cursor=json.dumps({"dates": {"2026-09-20": {"status": "verified"}}, "totals": {}}))
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        control = self.dry(sources="cpd", max_dates=1)
        self.assertEqual(control["cpd_plan"]["selected_dates"], ["2026-09-21"])  # 2026-09-20 is settled
        return {"sources": "cpd", "max_dates": 1}

    def test_f2_a_conversion_that_fails_on_a_valid_start_is_the_ledger_latch_not_an_unread_date(self):
        for error in (TypeError("synthetic"), ValueError("synthetic")):
            for name in ("chicago_day", "epoch_seconds"):
                with self.subTest(helper=name, error=type(error).__name__):
                    self.tearDown()
                    self.setUp()
                    options = self.settled_date()
                    with self.failing(refresh.cpd_recheck, name, error):
                        plan = self.dry(**options)
                    opener = RefusingOpener()
                    with self.failing(refresh.cpd_recheck, name, error):
                        live = self.live(opener=opener, **options)
                    HandlerFindingTests.assert_blocked(self, plan, live, opener, ["cpd"])

    def test_f2_one_failed_conversion_under_the_lock_is_the_ledger_latch(self):
        options = self.settled_date()
        real = refresh.cpd_recheck.chicago_day
        counted = []

        def count(*args, **kwargs):
            counted.append(1)
            return real(*args, **kwargs)

        with mock.patch.object(refresh.cpd_recheck, "chicago_day", count):
            self.dry(**options)
        per_plan = len(counted)
        self.assertGreater(per_plan, 0)
        calls = []

        def once_under_the_lock(*args, **kwargs):
            calls.append(1)
            if len(calls) == per_plan + 1:  # the first conversion of the plan made under the workflow lock
                raise ValueError("synthetic")
            return real(*args, **kwargs)

        opener = RefusingOpener()
        with mock.patch.object(refresh.cpd_recheck, "chicago_day", once_under_the_lock):
            live = self.live(opener=opener, **options)
        self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
        self.assertEqual(opener.calls, [])
        self.assert_gate_latch(refresh.load_raw_state(self.db_path), "cpd", "ledger_damaged", False)

    # F3: a readback that fails with nothing in flight is no success.
    crime_rows = staticmethod(lambda url, timeout, number: synthetic_crime_rows(url, timeout, number))

    def test_f3_a_counter_readback_that_fails_after_a_complete_crime_run_is_the_ledger_latch_not_a_success(self):
        real_connect = refresh.connect
        for statement in ("SELECT pages_committed, rows_seen, rows_written FROM import_runs",  # the result's deltas
                          "SELECT pages_committed, rows_written FROM import_runs"):  # the finally's check
            with self.subTest(readback=statement):
                self.tearDown()
                self.setUp()
                control = self.live(sources="crimes", opener=orchestration_tests.FakeOpener(self.crime_rows))
                self.assertEqual((control["status"], control["reason"]), ("complete", "refresh_complete"))
                self.tearDown()
                self.setUp()
                opener = orchestration_tests.FakeOpener(self.crime_rows)
                with mock.patch.object(refresh, "connect", lambda *args, _s=statement, **kwargs: orchestration_tests.ReadbackReturns(
                        real_connect(*args, **kwargs), sqlite3.DatabaseError("synthetic"), statement=_s)):
                    report = self.live(sources="crimes", opener=opener)
                self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                self.assertTrue(report["crimes"]["writes_unverified"])
                saved = refresh.load_raw_state(self.db_path)
                self.assert_gate_latch(saved, "crimes", "ledger_damaged", False)
                self.assertIsNone(saved["last_success_at"])
                self.assertGreaterEqual(saved["crimes"]["last_attempt_at"], NOW_TEXT)

    # F4: the evidence check failing is no evidence either way.
    def fault_then_traversal(self):
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "failed", "schema_changed",
                         "2026-10-01T00:00:00Z", "2026-10-01T01:00:00Z")
        self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                         "2026-10-03T00:00:00Z", "2026-10-03T01:00:00Z")
        self.assertTrue(self.gate()["ok"])
        self.assertEqual(self.load()["cpd"]["latched_fault"]["reason"], "schema_changed")

    def test_f4_an_evidence_check_that_always_fails_erases_no_latch_and_leaves_before_anything(self):
        self.fault_then_traversal()
        opener = RefusingOpener()
        with self.failing(cpd_incremental, "_has_incremental_evidence", RecursionError("synthetic")):
            with self.assertRaises(RecursionError):
                self.dry(sources="cpd", cpd_mode="recheck")
            with self.assertRaises(RecursionError):
                self.live(sources="cpd", cpd_mode="recheck", opener=opener)
        self.assertEqual(opener.calls, [])
        self.assertIsNone(self.state_bytes())
        self.assertEqual(self.load()["cpd"]["latched_fault"]["reason"], "schema_changed")

    def test_f4_an_evidence_check_that_fails_once_is_the_ledger_latch_and_it_is_kept(self):
        self.fault_then_traversal()
        with self.failing(cpd_incremental, "_has_incremental_evidence", RecursionError("synthetic"), once=True):
            plan = self.dry(sources="cpd", cpd_mode="recheck")
        opener = RefusingOpener()
        with self.failing(cpd_incremental, "_has_incremental_evidence", RecursionError("synthetic"), once=True):
            live = self.live(sources="cpd", cpd_mode="recheck", opener=opener)
        HandlerFindingTests.assert_blocked(self, plan, live, opener, ["crimes", "cpd"], requested=["cpd"])
        reloaded = self.load()  # healthy again: the saved latch outlives the failure
        self.assertTrue(reloaded["cpd"]["operator_review_required"])
        self.assertEqual(reloaded["cpd"]["latched_fault"]["reason"], "ledger_damaged")

    def test_f4_only_a_cursor_too_deep_to_parse_is_read_as_unreadable_evidence(self):
        run_id = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                                  "2026-10-03T00:00:00Z", "2026-10-03T01:00:00Z")
        for cursor, readable in ((None, True), ('{"pages": 3}', True), ("[" * 32 + "]" * 32, True),
                                 ("[" * 33 + "]" * 33, False), (DEEP, False)):
            with self.subTest(depth=(cursor or "").count("[")):
                self.damage(run_id, cursor=cursor)
                conn = refresh._open_readonly_snapshot(self.db_path)
                try:
                    row = conn.execute("SELECT * FROM import_runs WHERE id = ?", (run_id,)).fetchone()
                finally:
                    conn.close()
                signature = refresh._stored_signature(row)
                with self.failing(cpd_incremental, "_has_incremental_evidence", RecursionError("synthetic")):
                    if readable:
                        with self.assertRaises(RecursionError):
                            refresh._has_incremental_evidence(row, signature)
                    else:
                        self.assertTrue(refresh._has_incremental_evidence(row, signature))
                if cursor == DEEP:
                    self.assertTrue(refresh._has_incremental_evidence(row, signature))  # what json itself raises


def _round_one_recheck_records(conn):
    """``recheck._recheck_records`` as the first handler round left it: a failed conversion read as malformed."""
    recheck = refresh.cpd_recheck
    runs = []
    for row in conn.execute(
        "SELECT started_at, cursor, query_signature FROM import_runs WHERE source_id = ? ORDER BY started_at, rowid",
        (CPD_SOURCE_ID,),
    ):
        if not recheck.is_recheck_signature(recheck._json_object(row["query_signature"])):
            continue
        try:
            read_on = recheck.day_number(recheck.chicago_day(row["started_at"]))
        except (TypeError, ValueError):
            read_on = None
        cursor = recheck._json_object(row["cursor"]) or {}
        runs.append((read_on, recheck.parse_date_results(cursor.get("dates"))))
    return runs


class HarnessSensitivityTests(unittest.TestCase):
    """The injection harness reports each finding of the second handler review on the code that had it.

    Each mutant puts back the behaviour of the first handler round for one finding (written out here, so the
    check does not depend on any copy of the old module), and the harness, restricted to the helpers that
    finding concerns, must report problems; on the code as it is, the same restricted sweep reports none.
    """

    def sweep(self, baseline, labels, patches=()):
        case = InjectionCase("test_every_helper_failure_in_" + baseline)
        case.setUp()
        try:
            with contextlib.ExitStack() as stack:
                for owner, name, value in patches:
                    stack.enter_context(mock.patch.object(owner, name, value))
                runs, problems = case.run_baseline(baseline, labels=frozenset(labels))
        finally:
            case.doCleanups()
            case.tearDown()
        self.assertGreater(runs, 0, (baseline, labels))
        return problems

    def assert_sensitive(self, baseline, labels, patches, expect):
        self.assertEqual(self.sweep(baseline, labels), [], "the code as it is")
        problems = self.sweep(baseline, labels, patches)
        self.assertTrue(any(expect in text for text in problems), "\n".join(problems[:10]) or "no problem reported")

    def test_f1_a_gate_a_boundary_that_turns_a_failure_into_a_verdict(self):
        def round_one(db_path):
            try:
                return refresh._classify_state_file(db_path)
            except Exception:
                return refresh._StateRead("damaged", None, None, "unreadable")

        for baseline in ("crimes_due", "not_due"):
            with self.subTest(baseline=baseline):
                self.assert_sensitive(baseline, {"refresh._classify_state_file"},
                                      [(refresh, "classify_state_file", round_one)], "derived state_damaged")

    def test_f1_a_validation_verdict_the_reading_under_the_lock_drops(self):
        real = refresh._one_judgement

        def classification_only(earlier, later):
            return real([(read, None) for read, _ in earlier], [(read, None) for read, _ in later])

        self.assert_sensitive("crimes_due", {"json.loads", "json.dumps"},
                              [(refresh, "_one_judgement", classification_only)], "derived state_damaged")

    def test_f2_a_failed_conversion_read_as_a_malformed_start(self):
        self.assert_sensitive("settled_date", {"cpd_recheck.chicago_day", "cpd_recheck.epoch_seconds"},
                              [(refresh.cpd_recheck, "_recheck_records", _round_one_recheck_records)], "without a verdict")

    def test_f3_a_counter_readback_that_swallows_a_failure_on_the_success_path(self):
        counters, deltas = refresh._counters_advanced, refresh._run_deltas
        patches = [(refresh, "_counters_advanced", lambda *args, unread=None, **kwargs: counters(*args, **kwargs)),
                   (refresh, "_run_deltas", lambda *args, unread=None, **kwargs: deltas(*args, **kwargs))]
        for baseline in ("crimes_success", "incremental_success"):
            with self.subTest(baseline=baseline):
                self.assert_sensitive(baseline, {"refresh._counter_rise"}, patches, "after the requests without a verdict")

    def test_f4_an_evidence_check_that_guesses_on_a_failure(self):
        def round_one(row, signature):
            try:
                return cpd_incremental._has_incremental_evidence(row, signature)
            except RecursionError:
                return True

        self.assert_sensitive("historical_after_fault", {"cpd_incremental._has_incremental_evidence"},
                              [(refresh, "_has_incremental_evidence", round_one)], "without a verdict")

    # The third handler review: each mutant puts back the behaviour of the second handler round.
    def test_r1_a_conversion_of_a_valid_bound_read_as_a_malformed_one(self):
        def round_two(value):
            if not isinstance(value, str):
                return None
            try:
                return (refresh.date.fromisoformat(value) - timedelta(days=7)).isoformat()
            except (ValueError, OverflowError):
                return None

        self.assert_sensitive("crimes_due", {"date.fromisoformat"}, [(refresh, "_overlap_bound", round_two)],
                              "without a verdict")

    def test_r2_a_readback_that_finds_no_reading_without_raising(self):
        class RaisedOnly(list):
            """What the second round's readbacks named: only an exception's type."""

            def append(self, item):
                if item not in ("missing_row", "untrusted_counters"):
                    list.append(self, item)

        def round_two(helper):
            def call(*args, unread=None, **kwargs):
                raised = RaisedOnly()
                result = helper(*args, unread=raised, **kwargs)
                if unread is not None:
                    unread.extend(raised)
                return result

            return call

        patches = [(refresh, "_counters_advanced", round_two(refresh._counters_advanced)),
                   (refresh, "_run_deltas", round_two(refresh._run_deltas))]
        for baseline in ("crimes_success", "incremental_success"):
            with self.subTest(baseline=baseline):
                self.assert_sensitive(baseline, {"refresh._counter_rise"}, patches, "after the requests without a verdict")

    @staticmethod
    def round_two_decoder(text, **hooks):
        """``cpd_incremental``'s cursor decoding as the second round left it: any TypeError or ValueError is invalid text."""
        if not text:
            return None
        try:
            return cpd_incremental.json.loads(text)
        except (TypeError, ValueError):
            return cpd_incremental._NOT_JSON

    def test_r3_a_decoder_failure_read_as_a_cursor_without_evidence(self):
        def round_two(row, signature):
            try:
                return cpd_incremental._has_incremental_evidence(row, signature)
            except RecursionError:
                if not refresh._nested_deeper_than(row["cursor"], refresh._LEDGER_JSON_MAX_DEPTH):
                    raise
                return True

        self.assert_sensitive("cursor_only_latch", {"cpd_incremental.json.loads"},
                              [(cpd_incremental, "_decoded", self.round_two_decoder),
                               (refresh, "_has_incremental_evidence", round_two)], "without a verdict")

    def test_r3_a_decoder_failure_read_as_an_unreadable_cursor_when_resuming(self):
        self.assert_sensitive("cpd_incremental_resume", {"cpd_incremental.json.loads"},
                              [(cpd_incremental, "_decoded", self.round_two_decoder)], "without a verdict")

    # The fourth handler review: each mutant puts back the behaviour of the third round for one finding, on the
    # successful-recheck baseline, injected only after the collector returned.
    @staticmethod
    def round_three_json_object(text):
        """``recheck._json_object`` as the third round left it: any ValueError is unreadable text."""
        try:
            parsed = refresh.cpd_recheck.json.loads(text) if text else None
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def round_three_completed_verdict(date_str, record):
        """``recheck._is_completed_verdict`` as the third round left it: a failed conversion is no date."""
        recheck = refresh.cpd_recheck
        if not isinstance(date_str, str) or not isinstance(record, dict) or record.get("interrupted"):
            return False
        try:
            recheck.day_number(date_str)
        except ValueError:
            return False
        return record.get("status") == recheck.STATUS_VERIFIED or record.get("status") in recheck.DATE_VERDICT_STATUSES

    def test_p1_a_recheck_decoder_failure_read_as_unreadable_text(self):
        self.assert_sensitive("recheck_success", {"cpd_recheck.json.loads"},
                              [(refresh.cpd_recheck, "_json_object", self.round_three_json_object)],
                              "after the requests without a verdict")

    def test_p2_a_failed_conversion_of_a_valid_date_read_as_no_date(self):
        self.assert_sensitive("recheck_success", {"cpd_recheck.day_number"},
                              [(refresh.cpd_recheck, "_is_completed_verdict", self.round_three_completed_verdict)],
                              "after the requests without a verdict")

    def test_p3_an_exception_after_the_commits_that_leaves_no_maintenance_owed(self):
        # Without the post-commit invariant the counter conversion's own failure leaves as itself with the
        # maintenance cleared over committed pages and no latch.
        self.assert_sensitive("recheck_success", {"refresh._counter_rise"},
                              [(refresh._CommitGuard, "escaping", lambda self, exc: False)],
                              "propagated after commits without maintenance owed")


class IncrementalReadbackFindingTests(incremental_tests.IncrementalRefreshCase):
    """F3 for the incremental head refresh: its counters are read back in a ``finally`` on the success path."""

    def test_f3_a_counter_readback_that_fails_after_a_complete_head_refresh_is_the_ledger_latch_not_a_success(self):
        old = incremental_tests.rows_from(1000, 4 * 8)
        self.hold(old)
        listing = incremental_tests.Listing(incremental_tests.rows_from(1, 4 * 12) + old)
        real_connect = refresh.connect
        with mock.patch.object(refresh, "connect", lambda *args, **kwargs: orchestration_tests.ReadbackReturns(
                real_connect(*args, **kwargs), sqlite3.DatabaseError("synthetic"))):
            report = self.go(listing)
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        state = refresh.load_raw_state(self.db_path)
        self.assertTrue(state["cpd"]["operator_review_required"])
        self.assertEqual(state["cpd"]["latched_fault"]["reason"], "ledger_damaged")
        self.assertIsNone(state["cpd"]["last_success_at"])
        self.assertIsNone(state["last_success_at"])
        self.assertTrue(state["maintenance_pending"])


class ThirdReviewFindingTests(GateCase):
    """Regressions for the third handler review: a failure on material already shown valid, read as the material's.

    Each fails on the code of the second handler round. R1: the crime planner converted a bound the gates had
    already accepted inside a handler for what malformed text raises, so a failed conversion dropped the bound
    and the run read a narrower scope and recorded it as a success; a bound is now judged by its text before it
    is converted, and a conversion that fails reaches the planning boundary (``ledger_damaged``). R2: a counter
    readback that found no row, or counters it could not trust, with no fault in flight, let a success be
    recorded over writes it could not read back; it is now the ledger latch, like a readback that raised. R3:
    the collector's evidence decoder read a failure on a valid cursor as a cursor without evidence, so the
    read under the lock dropped a latch the ledger proves and saved the weaker state; only what the text makes
    the decoder raise is read so, and recovery holds the collector's "no evidence" to its own reading.
    """

    failing = ReconciliationFailureTests.failing
    state_bytes = HandlerFindingTests.state_bytes
    crimes_due = VerdictLifecycleFindingTests.crimes_due
    crime_rows = staticmethod(lambda url, timeout, number: synthetic_crime_rows(url, timeout, number))

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(refresh, "chicago_today", lambda: date(2026, 10, 6))
        patcher.start()
        self.addCleanup(patcher.stop)

    # R1: a valid bound is converted, never guessed.
    @contextlib.contextmanager
    def converting(self, failing_at=(), error=None):
        """``refresh.date.fromisoformat`` raising ``error`` on the numbered calls; yields the texts converted."""
        calls = []

        class Dates(object):
            @staticmethod
            def fromisoformat(value):
                calls.append(value)
                if len(calls) in failing_at:
                    raise error
                return date.fromisoformat(value)

        with mock.patch.object(refresh, "date", Dates):
            yield calls

    def test_r1_a_conversion_that_fails_on_a_valid_bound_is_the_ledger_latch_not_a_narrower_scope(self):
        for error in (ValueError("synthetic"), OverflowError("synthetic")):
            for number, where in ((1, "the preflight plan"), (2, "the plan under the lock")):
                with self.subTest(error=type(error).__name__, call=where):
                    self.tearDown()
                    self.setUp()
                    options = self.crimes_due()
                    with self.converting() as healthy:
                        control = self.dry(**options)
                    self.assertEqual(control["crimes_plan"]["since"], "2026-01-25")  # widened by the ledger's bound
                    self.assertEqual(healthy, ["2026-02-01"])
                    plan = None
                    if number == 1:  # a dry run plans once
                        with self.converting((1,), error):
                            plan = self.dry(**options)
                    opener = RefusingOpener()
                    with self.converting((number,), error) as calls:
                        live = self.live(opener=opener, **options)
                    self.assertGreaterEqual(len(calls), number)
                    if number == 1:
                        HandlerFindingTests.assert_blocked(self, plan, live, opener, ["crimes"])
                    else:
                        self.assertEqual((live["status"], live["reason"]), ("failed", "ledger_damaged"))
                        self.assertEqual(opener.calls, [], "a request over a plan the lock read differently")
                        self.assert_gate_latch(refresh.load_raw_state(self.db_path), "crimes", "ledger_damaged", False)
                    saved = refresh.load_raw_state(self.db_path)
                    self.assertTrue(saved["maintenance_pending"])
                    self.assertIsNone(saved["crimes"]["last_success_at"])
                    self.assertIsNone(saved["crimes"]["last_success_scope"])

    def bounds(self, success_until="2026-03-01", ledger_until="2026-02-01", loaded="2026-01-20"):
        """A connection and a state holding each bound the planner widens by: (conn, state); closed by cleanup."""
        run_id = self._ledger_run(CRIME_SOURCE_ID, crimes.query_signature("2026-01-01", "2026-02-01", 5000),
                                  "complete", "traversal_complete", "2026-02-01T01:00:00Z", "2026-02-01T02:00:00Z")
        self.damage(run_id, requested_to=ledger_until)
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        reading = orchestration_tests.ReadbackReturns(conn, {"max_date": loaded}, statement="SELECT MAX(occurred_date)")
        state = refresh._empty_state()
        state["crimes"]["last_success_scope"] = {"since": "2026-01-01", "until": success_until}
        return reading, state

    def test_r1_every_bound_the_planner_widens_by_reaches_the_boundary_when_its_conversion_fails(self):
        conn, state = self.bounds()
        with self.converting() as healthy:
            plan = refresh.plan_crime_scope(conn, state, today=date(2026, 10, 6))
        self.assertEqual(sorted(healthy), ["2026-01-20", "2026-02-01", "2026-03-01"])
        self.assertEqual(plan["since"], "2026-01-13")  # the oldest bound less the week of overlap
        for error in (ValueError("synthetic"), OverflowError("synthetic"), TypeError("synthetic")):
            for number in (1, 2, 3):
                with self.subTest(error=type(error).__name__, call=number):
                    with self.converting((number,), error):
                        with self.assertRaises(type(error)) as caught:
                            refresh.plan_crime_scope(conn, state, today=date(2026, 10, 6))
                    self.assertIs(caught.exception, error)

    def test_r1_a_malformed_bound_is_passed_over_by_its_text_without_being_converted(self):
        for value in ("2026-2-01", "2026-02-30", "2026-13-01", "2026-00-10", "0000-01-01", "2026-02-01T00:00:00Z",
                      " 2026-02-01", "20260201", "２０２６-02-01", "2026-02-01\n", "0001-01-07", 20260201,
                      b"2026-02-01"):
            with self.subTest(value=value):
                self.tearDown()
                self.setUp()
                conn, state = self.bounds(value if isinstance(value, str) else "2026-2-1", value, value)
                with self.converting((1, 2, 3), AssertionError("a malformed bound was converted")) as calls:
                    plan = refresh.plan_crime_scope(conn, state, today=date(2026, 10, 6))
                self.assertEqual(calls, [])
                self.assertEqual(plan["since"], "2026-09-01")  # the overlap alone: no bound was read
        self.tearDown()
        self.setUp()
        conn, state = self.bounds("0001-01-08", "9999-12-31", "2026-01-20")  # the extremes still convert
        plan = refresh.plan_crime_scope(conn, state, today=date(2026, 10, 6))
        self.assertEqual(plan["since"], "0001-01-01")

    def test_r1_the_text_test_of_a_date_is_the_calendar(self):
        # Every zero-padded field combination of years that cover each leap rule, held to ``date`` itself.
        for year in (1, 4, 100, 400, 1600, 1900, 2000, 2024, 2025, 2026, 2100, 9999):
            for month in range(0, 14):
                for day_of_month in range(0, 33):
                    text = "{:04d}-{:02d}-{:02d}".format(year, month, day_of_month)
                    try:
                        date(year, month, day_of_month)
                        valid = True
                    except ValueError:
                        valid = False
                    self.assertIs(refresh._is_calendar_date(text), valid, text)
        for text in ("0000-01-01", "2026-1-01", "2026-01-1", "20260101", "2026-01-01 ", "\uff12026-01-01", None, 20260101):
            self.assertIs(refresh._is_calendar_date(text), False, repr(text))

    def test_r1_the_text_test_of_an_instant_is_the_calendar(self):
        def by_strptime(text):  # the reading of the second round, which caught what ``strptime`` raised
            if not text or not isinstance(text, str) or not refresh._UTC_INSTANT.fullmatch(text):
                return None
            try:
                return calendar.timegm(datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").timetuple())
            except ValueError:
                return None

        for year in (0, 1, 1900, 1970, 2000, 2024, 2026, 2100, 9999):
            for month in range(0, 14):
                for day in (0, 1, 28, 29, 30, 31, 32):
                    for hour, minute, second in ((0, 0, 0), (12, 30, 1), (23, 59, 59), (24, 0, 0), (0, 60, 0), (0, 0, 60)):
                        text = "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(year, month, day, hour, minute, second)
                        self.assertEqual(refresh._parse_utc_timestamp(text), by_strptime(text), text)
        for value in (None, "", 5, b"2026-10-06T12:00:00Z", "2026-10-06T12:00:00Z\n", "\uff12026-10-06T12:00:00Z"):
            self.assertIsNone(refresh._parse_utc_timestamp(value), repr(value))

    def test_r1_an_instant_is_judged_by_its_text_and_a_failed_conversion_propagates(self):
        real = refresh.datetime

        class Refusing(object):
            def __getattr__(self, name):
                return getattr(real, name)

            def __call__(self, *args, **kwargs):
                return real(*args, **kwargs)

            @staticmethod
            def strptime(*args):
                raise ValueError("synthetic")

        with mock.patch.object(refresh, "datetime", Refusing()):
            self.assertEqual(refresh._parse_utc_timestamp(NOW_TEXT), NOW)  # nothing that can fail judges the text
        error = ValueError("synthetic")

        class Clock(object):
            monthrange = staticmethod(calendar.monthrange)

            @staticmethod
            def timegm(fields):
                raise error

        with mock.patch.object(refresh, "calendar", Clock()):
            with self.assertRaises(ValueError) as caught:
                refresh._parse_utc_timestamp(NOW_TEXT)
        self.assertIs(caught.exception, error)

    # R2: a readback that cannot be trusted is no reading.
    UNTRUSTED_READBACKS = (
        ("no row", lambda columns: None),
        ("unreadable counter", lambda columns: dict.fromkeys(columns, "unreadable")),
        ("counter below the start", lambda columns: dict.fromkeys(columns, -1)),
    )

    def test_r2_a_crime_readback_that_finds_no_row_or_untrusted_counters_is_the_ledger_latch_not_a_success(self):
        real_connect = refresh.connect
        for statement, columns in (
                ("SELECT pages_committed, rows_seen, rows_written FROM import_runs",
                 ("pages_committed", "rows_seen", "rows_written")),  # the result's deltas
                ("SELECT pages_committed, rows_written FROM import_runs", ("pages_committed", "rows_written"))):
            for label, make in self.UNTRUSTED_READBACKS:
                with self.subTest(readback=statement, row=label):
                    self.tearDown()
                    self.setUp()
                    refresh.save_state_atomic(self.db_path, refresh._empty_state())
                    opener = orchestration_tests.FakeOpener(self.crime_rows)
                    with mock.patch.object(refresh, "connect", lambda *args, _s=statement, _r=make(columns), **kwargs: (
                            orchestration_tests.ReadbackReturns(real_connect(*args, **kwargs), _r, statement=_s))):
                        report = self.live(sources="crimes", opener=opener)
                    self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                    self.assertTrue(report["crimes"]["writes_unverified"])
                    saved = refresh.load_raw_state(self.db_path)
                    self.assert_gate_latch(saved, "crimes", "ledger_damaged", False)
                    self.assertTrue(saved["maintenance_pending"])
                    self.assertIsNone(saved["last_success_at"])
                    self.assertIsNone(saved["crimes"]["last_success_at"])
                    self.assertGreaterEqual(saved["crimes"]["last_attempt_at"], NOW_TEXT)

    def test_r2_a_crime_run_whose_row_is_gone_when_it_is_read_back_records_no_success(self):
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        real = refresh.import_crimes

        def lose_the_row(*args, **kwargs):
            result = real(*args, **kwargs)
            args[0].execute("DELETE FROM import_runs WHERE id = ?", (result["run_id"],))
            return result

        opener = orchestration_tests.FakeOpener(self.crime_rows)
        with mock.patch.object(refresh, "import_crimes", lose_the_row):
            report = self.live(sources="crimes", opener=opener)
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        self.assertTrue(report["crimes"]["writes_unverified"])
        saved = refresh.load_raw_state(self.db_path)
        self.assert_gate_latch(saved, "crimes", "ledger_damaged", False)
        self.assertTrue(saved["maintenance_pending"])
        self.assertIsNone(saved["crimes"]["last_success_at"])
        reloaded = self.load()  # healthy again: the latch, the maintenance and the run's anchor outlive the readback
        self.assert_gate_latch(reloaded, "crimes", "ledger_damaged", False)
        self.assertGreaterEqual(reloaded["last_attempt_at"], NOW_TEXT)
        # The source's own anchor named the run the ledger no longer holds, which reconciliation clears as it
        # clears any claim a restored ledger lacks; the latch it keeps holds the source until the operator's
        # --force, which no cooldown would hold back either.
        plan = self.dry(sources="crimes")
        self.assertEqual((plan["cadence"]["crimes_cadence"]["due"], plan["cadence"]["crimes_cadence"]["reason"]),
                         (False, "operator_review_required"))
        self.assertTrue(plan["maintenance_pending"])

    def recheck_with_readback(self, row):
        """A complete recheck whose ledger readback returns ``row`` (callable on the real one), nothing in flight."""
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")

        def fake_recheck(conn, client_factory, dates=None, **kwargs):
            run = db.start_run(conn, CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature())
            kwargs["on_run_start"](run)
            verdicts = {day: {"status": refresh.cpd_recheck.STATUS_VERIFIED, "attempts": 1, "pages": 1, "new": 0}
                        for day in dates}
            conn.execute("UPDATE import_runs SET cursor = ?, pages_committed = 1 WHERE id = ?",
                         (json.dumps({"dates": verdicts, "totals": {"dates": len(verdicts)}}), run.id))
            db.finish_run(conn, run, "complete", "traversal_complete")
            return {"run_id": run.id, "source": CPD_SOURCE_ID, "mode": "recheck", "status": "complete",
                    "reason": "traversal_complete", "dates_requested": len(dates), "dates": verdicts,
                    "pages_committed": 1, "rows_seen": 1, "rows_written": 0}

        real_connect = refresh.connect
        readback = "SELECT source_id, query_signature, cursor, pages_committed"
        with mock.patch.object(refresh.cpd_recheck, "recheck", side_effect=fake_recheck), mock.patch.object(
                refresh, "connect", lambda *args, **kwargs: orchestration_tests.ReadbackReturns(
                    real_connect(*args, **kwargs), row, statement=readback)):
            return self.live(sources="cpd", cpd_mode="recheck", force=True, wall_now_fn=lambda: NOW + 10 * 86400)

    def test_r2_a_recheck_readback_that_finds_no_row_or_untrusted_counters_is_the_ledger_latch_not_a_success(self):
        control = self.recheck_with_readback(lambda real: real)
        self.assertEqual((control["status"], control["reason"]), ("complete", "refresh_complete"))
        cases = (
            ("no row", lambda real: None),
            ("unreadable counter", lambda real: dict(real, pages_committed="unreadable")),
            ("counter below the start", lambda real: dict(real, rows_written=-1)),
            ("another source's row", lambda real: dict(real, source_id=CRIME_SOURCE_ID)),
            ("not a recheck's row", lambda real: dict(real, query_signature=json.dumps(cpd.query_signature("", "ASC")))),
        )
        for label, row in cases:
            with self.subTest(row=label):
                self.tearDown()
                self.setUp()
                report = self.recheck_with_readback(lambda real, _row=row: _row(dict(real)))
                self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                saved = refresh.load_raw_state(self.db_path)
                self.assert_gate_latch(saved, "cpd", "ledger_damaged", False)
                self.assertTrue(saved["maintenance_pending"])
                self.assertIsNone(saved["last_success_at"])
                self.assertIsNone(saved["cpd"]["last_success_at"])

    # R3: the evidence decoder reads only what the text makes it raise as no evidence.
    class Decoder(object):
        """``json`` as ``cpd_incremental`` sees it, raising ``error`` on the numbered decodes of ``cursor``."""

        def __init__(self, cursor, error, failing_at=None):
            self.cursor, self.error, self.failing_at = cursor, error, failing_at
            self.calls = 0

        def loads(self, text, *args, **kwargs):
            value = json.loads(text, *args, **kwargs)
            if text == self.cursor:
                self.calls += 1
                if self.failing_at is None or self.calls in self.failing_at:
                    raise self.error
            return value

        def __getattr__(self, name):
            return getattr(json, name)

    CURSOR = json.dumps({"baseline_max_id": 0})

    def latch_only_the_cursor_proves(self):
        """No state file; a recheck latched ``schema_changed`` under a historical signature whose one incremental
        fingerprint is its (valid) cursor, then a historical traversal ran. Gate B passes."""
        run_id = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "failed", "schema_changed",
                                  "2026-10-01T00:00:00Z", "2026-10-01T01:00:00Z", pages=1)
        self.damage(run_id, cursor=self.CURSOR)
        self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                         "2026-10-03T00:00:00Z", "2026-10-03T01:00:00Z")
        self.assertIsNone(self.state_bytes())
        self.assertTrue(self.gate()["ok"])
        healthy = self.load()
        self.assert_gate_latch(healthy, "cpd", "schema_changed", False)
        self.assertTrue(healthy["maintenance_pending"])
        self.assertEqual(healthy["cpd"]["last_attempt_at"], "2026-10-01T01:00:00Z")

    def assert_nothing_weaker(self, reading, control):
        """``reading`` (a state) holds a latch on cpd and anchors it no earlier than ``control`` (the healthy run's
        state) does; a ledger verdict owes maintenance, and any other owes it wherever the healthy run does."""
        self.assertTrue(reading["cpd"]["operator_review_required"])
        reason = reading["cpd"]["latched_fault"]["reason"]
        self.assertIn(reason, ("schema_changed", "ledger_damaged"))
        if reason == "ledger_damaged" or control["maintenance_pending"]:
            self.assertTrue(reading["maintenance_pending"])
        self.assertGreaterEqual(reading["cpd"]["last_attempt_at"] or "", control["cpd"]["last_attempt_at"])

    def test_r3_a_decoder_failure_on_a_valid_cursor_drops_no_latch_the_ledger_proves(self):
        self.latch_only_the_cursor_proves()
        self.live(sources="cpd", cpd_mode="recheck", opener=RefusingOpener())
        control = refresh.load_raw_state(self.db_path)  # the healthy run: the latch is kept, maintenance ran
        self.assertTrue(control["cpd"]["operator_review_required"])
        self.assertEqual(control["cpd"]["latched_fault"]["reason"], "schema_changed")
        self.assertEqual(control["cpd"]["last_attempt_at"], "2026-10-01T01:00:00Z")
        errors = (TypeError("synthetic"), ValueError("synthetic"), RecursionError("synthetic"),
                  json.JSONDecodeError("synthetic", self.CURSOR, 0))  # the last is what invalid text raises
        for error in errors:
            for mode, failing_at in (("every decode", None), ("under the lock", (2,)), ("preflight", (1,))):
                with self.subTest(error=type(error).__name__, decodes=mode):
                    self.tearDown()
                    self.setUp()
                    self.latch_only_the_cursor_proves()
                    opener = RefusingOpener()
                    decoder = self.Decoder(self.CURSOR, error, failing_at)
                    escaped = None
                    with mock.patch.object(cpd_incremental, "json", decoder):
                        try:
                            self.live(sources="cpd", cpd_mode="recheck", opener=opener)
                        except Exception as exc:  # noqa: BLE001  (visible propagation is one acceptable outcome)
                            escaped = exc
                    self.assertGreater(decoder.calls, 0)
                    self.assertEqual(opener.calls, [])
                    if escaped is not None:
                        # The planted failure itself, or the two readings of the cursor disagreeing on every read
                        # (the last-resort state reads the ledger too), left before anything was written.
                        if escaped is not error:
                            self.assertIsInstance(escaped, refresh.RefreshError)
                            self.assertEqual(escaped.reason, "ledger_damaged")
                        self.assertIsNone(self.state_bytes(), "a state was saved before the failure left")
                    else:
                        self.assert_nothing_weaker(refresh.load_raw_state(self.db_path), control)
                    self.assert_nothing_weaker(self.load(), control)  # what the next healthy tick plans from

    def test_r3_only_what_the_text_makes_the_decoder_raise_is_no_evidence(self):
        signature = cpd.query_signature("", "ASC")
        for cursor, evidence in ((None, False), ("", False), ('{"pages": 3}', False), ("[1, 2]", False),
                                 ("{not json", False), ('{"baseline_max_id": 0', False), (5, False),
                                 (b"\xff\xfe\x00", False), (object(), False), (b'{"baseline_max_id": 0}', True),
                                 (self.CURSOR, True), ('{"baseline_max_id": ' + "9" * 5000 + "}", True),
                                 ('{"head_anchor": NaN}', True), ('{"deep_anchor": 1e999}', True)):
            with self.subTest(cursor=repr(cursor)[:40]):
                self.assertIs(cpd_incremental._has_incremental_evidence({"cursor": cursor}, signature), evidence)
        for error in (TypeError("synthetic"), ValueError("synthetic"), KeyError("synthetic")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(cpd_incremental, "json", self.Decoder(self.CURSOR, error)):
                    with self.assertRaises(type(error)) as caught:
                        cpd_incremental._has_incremental_evidence({"cursor": self.CURSOR}, signature)
                self.assertIs(caught.exception, error)

    def test_r3_a_resume_check_reads_only_invalid_text_as_an_unreadable_cursor(self):
        def row(cursor):
            return {"schema_version": cpd_incremental.SCHEMA_VERSION, "cursor": cursor, "pages_committed": 0,
                    "rows_seen": 0, "rows_written": 0,
                    "query_signature": json.dumps(cpd_incremental.incremental_signature(), sort_keys=True)}

        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        for cursor in ("{not json", "[1, 2]", 5, b"\xff\xfe\x00", object()):
            with self.subTest(cursor=repr(cursor)[:40]):
                self.assertEqual(cpd_incremental._incompatibility(conn, row(cursor)), "cursor_unreadable")
        self.assertIsNone(cpd_incremental._incompatibility(conn, row(None)))  # a run that has written nothing yet
        # Digits beyond what ``int`` converts (3.11 and later refuse them with ValueError) are refused as a walk
        # field, on every interpreter alike, instead of raising.
        huge = json.dumps({"algorithm": cpd_incremental.ALGORITHM})[:-1] + ', "baseline_max_id": ' + "9" * 5000 + "}"
        self.assertEqual(cpd_incremental._incompatibility(conn, row(huge)), "baseline_invalid")
        for error in (TypeError("synthetic"), ValueError("synthetic")):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(cpd_incremental, "json", self.Decoder(self.CURSOR, error)):
                    with self.assertRaises(type(error)) as caught:
                        cpd_incremental._incompatibility(conn, row(self.CURSOR))
                self.assertIs(caught.exception, error)

    def test_r3_recovery_holds_the_collectors_no_evidence_to_its_own_reading(self):
        self.latch_only_the_cursor_proves()
        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            row = conn.execute("SELECT * FROM import_runs WHERE cursor = ?", (self.CURSOR,)).fetchone()
        finally:
            conn.close()
        signature = refresh._stored_signature(row)
        self.assertTrue(refresh._has_incremental_evidence(row, signature))
        with mock.patch.object(cpd_incremental, "_has_incremental_evidence", lambda row, signature: False):
            with self.assertRaises(refresh.RefreshError) as caught:
                refresh._has_incremental_evidence(row, signature)
        self.assertEqual(caught.exception.reason, "ledger_damaged")
        for cursor in (None, '{"pages": 3}', "{not json", DEEP):  # where the two readings agree
            with mock.patch.object(cpd_incremental, "_has_incremental_evidence", lambda row, signature: False):
                self.assertFalse(refresh._has_incremental_evidence({"cursor": cursor}, signature))


class IncrementalUntrustedReadbackTests(incremental_tests.IncrementalRefreshCase):
    """R2 for the incremental head refresh: a readback after a complete run that finds no row or untrusted counters."""

    def test_r2_a_head_refresh_readback_that_finds_no_row_or_untrusted_counters_is_the_ledger_latch(self):
        for label, row in (("no row", None), ("unreadable counter", {"pages_committed": "x", "rows_written": 0}),
                           ("counter below the start", {"pages_committed": 0, "rows_written": -1})):
            with self.subTest(row=label):
                self.tearDown()
                self.setUp()
                old = incremental_tests.rows_from(1000, 4 * 8)
                self.hold(old)
                listing = incremental_tests.Listing(incremental_tests.rows_from(1, 4 * 12) + old)
                real_connect = refresh.connect
                with mock.patch.object(refresh, "connect", lambda *args, _row=row, **kwargs: (
                        orchestration_tests.ReadbackReturns(real_connect(*args, **kwargs), _row))):
                    report = self.go(listing)
                self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                state = refresh.load_raw_state(self.db_path)
                self.assertTrue(state["cpd"]["operator_review_required"])
                self.assertEqual(state["cpd"]["latched_fault"]["reason"], "ledger_damaged")
                self.assertIsNone(state["cpd"]["last_success_at"])
                self.assertIsNone(state["last_success_at"])
                self.assertTrue(state["maintenance_pending"])


# --- The handler audit ------------------------------------------------------------------------------------
#
# Three systematic checks, written against the behaviour the owner asked for rather than against any one
# handler: (1) fault injection into every helper the refresh calls before its first request, (2) every
# identifier the state persists is a uuid4, (3) the table of broad handlers in the module is the table of
# broad handlers in the code.

HARNESS_SEED = 0x5EED0A
INJECTED = (
    ("ValueError", lambda: ValueError("injected value error")),
    ("TypeError", lambda: TypeError("injected type error")),
    ("KeyError", lambda: KeyError("injected key error")),
    ("RecursionError", lambda: RecursionError("injected recursion error")),
    ("DatabaseError", lambda: sqlite3.DatabaseError("injected database error")),
)
FIXED_TODAY = date(2026, 10, 6)
LEDGER_NOW_TEXT = "2026-10-06T11:00:00Z"  # what the ledger's own clock reads in every harness run

# Calls the refresh makes across a module boundary that the scan of ``refresh.py`` cannot see because the
# planners it calls make them, and the ledger readers they use.
EXTRA_TARGETS = (
    ("cpd_incremental", "inspect_predecessor"), ("cpd_incremental", "_has_incremental_evidence"),
    ("cpd_incremental", "_incompatibility"), ("cpd_incremental", "stored_signature"),
    ("cpd_incremental", "plan_incremental"), ("db", "find_resumable_run"), ("db", "signature_scope"),
    ("db", "stored_signature"), ("cpd_recheck", "coverage_run"), ("cpd_recheck", "plan"),
)

# Functions that are the boundary itself, or that make the requests. An injection at the entry of a
# boundary bypasses the very handler under test (a failure INSIDE it is a failure of one of the helpers it
# calls, which are all injected), and the collectors are where the pre-request domain ends.
# The collaborator modules whose every function is a target too, so that a failure deep in a planner (the
# recheck's date arithmetic, the clock it converts with) is injected where it happens, not only where the
# refresh calls across the module boundary.
TRANSITIVE_MODULES = (
    ("budget", budget), ("locks", locks), ("crimes", crimes), ("db", db), ("cpd", cpd),
    ("cpd_incremental", cpd_incremental), ("cpd_recheck", refresh.cpd_recheck), ("local_quality", refresh.local_quality),
)

NOT_INJECTED = {
    "refresh.run_refresh": "the entry point",
    "refresh.check_ledger_integrity": "Gate B boundary: its body is the handler under test",
    "refresh._load_gated_state": "the gated loader boundary",
    "refresh.load_reconciled_state": "public wrapper of the gated loader boundary",
    "refresh._load_state": "contained public loader boundary",
    "refresh.reconcile_state_with_db": "contained public loader boundary",
    "refresh.recover_state_from_ledger": "contained public loader boundary",
    "refresh._contained_plan": "planning containment boundary",
    "refresh._plan_sources": "planning containment boundary",
    "refresh._conservative_state": "last-resort state builder, reached only from a boundary",
    "refresh._latch_ledger_damage": "the verdict itself, reached only from a boundary",
    "refresh.import_crimes": "makes the source requests: the pre-request domain ends here",
    "cpd_recheck.recheck": "makes the source requests: the pre-request domain ends here",
    "cpd_incremental.import_newest": "makes the source requests: the pre-request domain ends here",
}

# Functions whose whole dynamic extent may propagate a failure: a failure of anything they call is the failure
# of what they do (opening the database, taking a lock, writing the verdict, backing up), before any request.
PHASES = frozenset({
    "refresh._open_readonly_snapshot", "refresh.workflow_lock", "refresh.source_lock", "refresh.save_state_atomic",
    "refresh.run_backup_before_write", "refresh.connect", "refresh.recover_abandoned_runs",
})
# The maintenance after the writes: what is called from here on is the documented maintenance outcome. It
# starts at the geocode lock (``source_lock(db_path, "geocode")``), which is taken before ``geocode`` is called.
MAINTENANCE = frozenset({"refresh.geocode", "local_quality.run_quality"})
# The last maintenance pass: once it returns, the post-request window opens again for the refresh's own
# bookkeeping after the maintenance (its verdict, the final save, the outcome and the success markers).
MAINTENANCE_END = "local_quality.run_quality"
# The collectors: entering one ends the pre-request domain (what they call before their first request runs
# after the attempt anchor was saved, inside the request boundary, and is their own handling, not refresh's).
COLLECTORS = frozenset({"refresh.import_crimes", "cpd_recheck.recheck", "cpd_incremental.import_newest"})

# Helpers whose failure may leave ``run_refresh`` as the original exception, each with why that is not a
# hole: either nothing has been read yet or nothing can be persisted any more, and in every case no request
# has been made and nothing was weakened. A helper outside this table that lets an exception out is a defect
# unless the escape is fail-visible by observation (``InjectionCase.propagated``): the planted exception
# itself, no request, and the private state and the database byte for byte as the baseline held them.
PROPAGATES = {
    "refresh.chicago_today": "the clock, read before anything",
    "refresh.validate_budget_overrides": "argument validation, before anything",
    "refresh._requested_keys": "argument handling, before anything is read",
    "refresh._wall_utc_iso": "clock formatting of the attempt anchor, before it is saved",
    "refresh._clear_latches": "the operator override edits the in-memory state before it is saved",
    "refresh._blocked_fields": "report assembly after the verdict was saved",
    "refresh._blocked_plan": "report assembly after the verdict was saved",
    "refresh.utcnow": "the ledger clock of a new run",
}

# (helper, exception type) pairs the module documents as ORDINARY outcomes of that helper, with what may
# legitimately leave run_refresh in their place: the helper's own verdict ("this text is not a date",
# "this JSON is unreadable") may change a plan or a cadence, which is not a swallowed failure.
ORDINARY = {
    # (``cpd_recheck.day_number`` is no longer here: no reader converts a date inside a handler any more, so a
    # failure of that conversion is never an ordinary "not a date" verdict; it reaches a boundary or propagates.)
    ("json.loads", ValueError): (refresh.ResumeMismatch,),
    ("json.loads", RecursionError): (refresh.ResumeMismatch,),
}

# Gate A's verdict is a function of the file's bytes: no failure of a helper is ``state_damaged`` except the
# (helper, type) pairs below, and everywhere else a failure is ledger damage or propagates. (This replaces the
# label-only list of the first handler round, under which any failure of a state-file helper could be read as
# the damaged verdict.)
# What the readers of the state document catch from these helpers as what the document's own content makes
# them raise: ``_bounded_json`` and ``_load_json`` around ``json.loads`` and its three hooks (ValueError,
# RecursionError, MemoryError), ``_copy_json`` around ``json.loads(json.dumps(...))`` (TypeError, ValueError,
# RecursionError). (``_is_iso_date`` no longer converts with ``day_number``: it is decided by the text.) Injected, such a failure cannot be
# told from the content, so it is a ``state_damaged`` verdict on that one reading: a second reading of the same
# bytes then refuses visibly (``state_unstable``), and a tick that read the file once, found nothing to do and
# wrote and requested nothing leaves it to be derived again from the file, the re-derive-on-every-read design.
GATE_A_CONTENT = {
    "json.loads": (ValueError, RecursionError, MemoryError, TypeError),
    "json.dumps": (TypeError, ValueError, RecursionError),
    "refresh._unique_names": (ValueError, RecursionError, MemoryError),
    "refresh._finite_float": (ValueError, RecursionError, MemoryError),
    "refresh._reject_constant": (ValueError, RecursionError, MemoryError),
}


class _JsonShim(object):
    """``json`` as ``refresh`` sees it, with the calls it makes routed through the injection controller.

    ``prefix`` names whose ``json`` it is: ``refresh``'s calls are labelled ``json.*`` (the labels the allowances
    above are keyed on), a collaborator's are labelled by its module (``cpd_incremental.json.loads``), so that no
    allowance written for ``refresh``'s readers excuses a decoder they never call.
    """

    def __init__(self, controller, prefix=""):
        self._controller = controller
        self._prefix = prefix

    def __getattr__(self, name):
        return getattr(json, name)

    def loads(self, *args, **kwargs):
        return self._controller.wrap(self._prefix + "json.loads", json.loads)(*args, **kwargs)

    def dumps(self, *args, **kwargs):
        return self._controller.wrap(self._prefix + "json.dumps", json.dumps)(*args, **kwargs)

    def dump(self, *args, **kwargs):
        return self._controller.wrap(self._prefix + "json.dump", json.dump)(*args, **kwargs)


class _DateShim(object):
    """``date`` as ``refresh`` sees it, with the conversion of a recorded date routed through the controller.

    A method of a built-in type is no function the syntax-tree scan finds, so the conversion the crime planner
    makes of a bound the gates already accepted would otherwise never fail in the harness (R1 of the third
    handler review).
    """

    def __init__(self, controller):
        self._controller = controller

    def __getattr__(self, name):
        return getattr(date, name)

    def __call__(self, *args, **kwargs):
        return date(*args, **kwargs)

    def fromisoformat(self, *args, **kwargs):
        return self._controller.wrap("date.fromisoformat", date.fromisoformat)(*args, **kwargs)


# In the window after the collector returned, a readback helper may also give its documented "cannot tell"
# answer instead of raising (``_counter_rise``: None for a counter it cannot trust): with no fault in flight that
# answer is no reading of the run either, so the run must not record a success over it (R2 of the third review).
POST_ANSWERS = {"refresh._counter_rise": None}


class _Answer(object):
    """A planted return value: the numbered call answers ``value`` instead of running."""

    def __init__(self, value):
        self.value = value


def discover_targets():
    """``label -> (owner, attribute)`` for every function ``refresh.py`` defines and every call it makes.

    Read from the syntax tree, so a helper added to the module is a target without anyone listing it:
    the functions the module defines, the functions it imports and calls, and every attribute call it
    makes on the collaborator modules, plus the planners' own calls (``EXTRA_TARGETS``).
    """
    tree = ast.parse(inspect.getsource(refresh))
    defined = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    names, attributes = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                attributes.add((node.func.value.id, node.func.attr))
    owners = {"cpd_recheck": refresh.cpd_recheck, "cpd_incremental": cpd_incremental, "db": db,
              "local_quality": refresh.local_quality}
    found = collections.OrderedDict()
    for name in sorted(defined):
        found["refresh." + name] = (refresh, name)
    for name in sorted(set(names) - set(defined)):
        if inspect.isfunction(getattr(refresh, name, None)):
            found["refresh." + name] = (refresh, name)
    for module_name, attribute in sorted(attributes | set(EXTRA_TARGETS)):
        owner = owners.get(module_name)
        if owner is not None and inspect.isfunction(getattr(owner, attribute, None)):
            found[module_name + "." + attribute] = (owner, attribute)
    for module_name, module in TRANSITIVE_MODULES:
        for attribute, value in inspect.getmembers(module, inspect.isfunction):
            found.setdefault(module_name + "." + attribute, (module, attribute))
    for name in ("loads", "dumps", "dump"):
        found["json." + name] = (None, name)
        found["cpd_incremental.json." + name] = (None, name)
        found["cpd_recheck.json." + name] = (None, name)  # the recheck's own decoding of the ledger
    found["date.fromisoformat"] = (None, "fromisoformat")
    return found


# The verdict a gate derives, observed while an invocation runs (never injected: these are the boundaries).
# A verdict derived during the invocation must be kept: saved, or derived again from what is on disk, by the
# next reading (live), shown by the report (dry), or the invocation must leave as a visible failure. Matching
# the control is not enough: a verdict the read under the lock threw away leaves the run looking healthy.
GATE_VERDICTS = ("ledger_damaged", "state_damaged")
OBSERVED = ("refresh._load_gated_state", "refresh._latch_ledger_damage")


class Controller(object):
    """Counts every call to every target and raises the planted exception on the numbered one."""

    def __init__(self):
        self.armed = False
        self.reset({}, lambda: 0)

    def reset(self, plan, requests, window="pre"):
        self.plan = plan
        self.requests = requests
        self.counts = collections.Counter()
        self.sequence = []
        self.fired = []
        self.depth = 0
        self.maintenance = False
        self.passes = False
        self.collecting = False  # a collector was entered: the pre-request domain is over
        self.inside = 0  # how deep inside a collector the run is now
        # Where a planted exception may fire: ``pre`` before any collector, ``post`` in the refresh's own
        # bookkeeping after a collector returned, outside the maintenance passes (the readbacks, the re-plan, the
        # queue and history, and after the maintenance its verdict, the final save and the success markers).
        self.window = window
        self.verdicts = []

    def mark(self, original):
        """A collector, never injected: entering it ends the pre-request domain for the rest of the run."""
        controller = self

        @functools.wraps(original)
        def call(*args, **kwargs):
            if not controller.armed:
                return original(*args, **kwargs)
            controller.collecting = True
            controller.inside += 1
            try:
                return original(*args, **kwargs)
            finally:
                controller.inside -= 1

        return call

    def observe(self, label, original):
        """A gate boundary, never injected: records each verdict it derives (``GATE_VERDICTS``) per source."""
        controller = self

        @functools.wraps(original)
        def call(*args, **kwargs):
            result = original(*args, **kwargs)
            if controller.armed:
                if label == "refresh._latch_ledger_damage":
                    keys = args[1] if len(args) > 1 else kwargs.get("keys", ())
                    controller.verdicts.extend((key, "ledger_damaged") for key in keys)
                else:
                    for key in ("crimes", "cpd"):
                        reason = ((result[0].get(key) or {}).get("latched_fault") or {}).get("reason")
                        if reason in GATE_VERDICTS:
                            controller.verdicts.append((key, reason))
            return result

        return call

    def wrap(self, label, original):
        controller = self

        @functools.wraps(original)
        def call(*args, **kwargs):
            if not controller.armed:
                return original(*args, **kwargs)
            if label in MAINTENANCE or (label == "refresh.source_lock" and args[1:2] == ("geocode",)):
                controller.maintenance = True  # stays set: the pre-request domain never reopens
                controller.passes = True  # inside the maintenance passes, until the last one returns
            controller.counts[label] += 1
            number = controller.counts[label]
            past = controller.maintenance or controller.collecting
            after = controller.collecting and not controller.inside and not controller.passes
            controller.sequence.append((label, number, controller.requests(), controller.depth > 0, past, after))
            planted = controller.plan.get((label, number))
            if planted is not None and (after if controller.window == "post" else not past):
                controller.fired.append((label, number, controller.depth > 0))
                if isinstance(planted, _Answer):
                    return planted.value
                raise planted
            if label in PHASES:
                controller.depth += 1
                try:
                    return original(*args, **kwargs)
                finally:
                    controller.depth -= 1
            if label == MAINTENANCE_END:
                try:
                    return original(*args, **kwargs)
                finally:
                    # The maintenance passes are over: what follows (the maintenance verdict, the final save, the
                    # outcome and the success markers) is the refresh's own bookkeeping again, inside the window.
                    controller.passes = False
            return original(*args, **kwargs)

        return call


def synthetic_crime_rows(url, timeout, number):
    """A crime source that answers: the schema, then one synthetic row (a page shorter than a full one)."""
    if "api/views" in url:
        return orchestration_tests.FakeHandle(orchestration_tests._make_crime_schema_json())
    return orchestration_tests.FakeHandle(orchestration_tests._make_crime_rows_json([{
        "id": "50001", "case_number": "SYNTHETICCASE0", "date": "2026-10-01T10:00:00.000",
        "block": "001XX N EXAMPLE ST", "description": "AUTOMOBILE", "latitude": None, "longitude": None,
        "updated_on": "2026-10-02T10:00:00.000"}]))


class RefusingOpener(orchestration_tests.FakeOpener):
    """Counts the requests a run makes and refuses each of them (a synthetic source fault, no network)."""

    def __init__(self):
        super().__init__(self.refuse)

    @staticmethod
    def refuse(url, timeout, number):
        raise RequestFailed("synthetic no-network refusal")


class Outcome(object):
    def __init__(self, report, error, requests, controller, state_bytes, state_kind, database):
        self.report = report
        self.error = error
        self.requests = requests
        self.sequence = list(controller.sequence)
        self.counts = dict(controller.counts)
        self.fired = list(controller.fired)
        self.state_bytes = state_bytes
        self.state_kind = state_kind
        self.database = database  # the main file's bytes, or None when a journal beside it holds content
        self.verdicts = list(controller.verdicts)  # (source, reason) of every gate verdict derived during it


_UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def normalised(value):
    """A report or a state without what differs between two runs of the same thing (run ids, the signature)."""
    if isinstance(value, dict):
        return {key: normalised(item) for key, item in value.items() if key not in ("integrity", "version")}
    if isinstance(value, (list, tuple)):
        return [normalised(item) for item in value]
    if isinstance(value, str) and _UUID_TEXT.fullmatch(value):
        return "<run>"
    return value


def instants_of(document):
    """Latest readable instant (epoch) per source and shared in a state document, or None."""
    def latest(scope):
        found = [refresh._parse_utc_timestamp(scope.get(name)) for name in refresh._INSTANT_FIELDS]
        found = [stamp for stamp in found if stamp is not None]
        return max(found) if found else None

    return {"crimes": latest(document.get("crimes") or {}), "cpd": latest(document.get("cpd") or {}),
            "shared": latest(document)}


class InjectionCase(GateCase):
    """Fault injection: every helper, every healthy baseline, dry and live, five kinds of failure.

    A baseline is healthy: both gates pass and a refresh reads it as it always did. For each helper the
    refresh calls before its first request, a call number and an exception, the invocation must either be
    exactly what it is without the failure (the failure had no observable effect), or a verdict: the
    sources it affects are latched ``ledger_damaged`` (``state_damaged`` when only the state file's own
    handling failed), no request is made, maintenance is owed, no anchor moves earlier, no success is
    inferred and, for a live run, the verdict is saved. The one exception that may leave ``run_refresh`` is
    the planted one itself, with no request made: from a helper in ``PROPAGATES``, from a phase in
    ``PHASES``, or before anything was written (the private state and the database byte for byte as the
    baseline held them), which is fail-visible and swallows nothing; so may the visible refusal of Gate A to
    choose between two readings of the same bytes. The healthy reading of the baseline (both gates, nothing
    injected) is the floor every anchor, latch and success is held to.

    The check is also lifecycle-sensitive (``check_verdicts``): every gate verdict derived during the
    invocation that the control does not derive must be kept, whatever else the run looks like. And for the
    baselines whose source answers (``POST_REQUEST``), the refresh's own bookkeeping after the collector
    returned is injected too: a failure there with no fault in flight must never leave a success, nor a run
    that merely looks like the control's (``check_post``).
    """

    def setUp(self):
        super().setUp()
        self._stack = contextlib.ExitStack()
        self.addCleanup(self._stack.close)
        self._stack.enter_context(mock.patch.object(refresh, "chicago_today", lambda: FIXED_TODAY))
        self._stack.enter_context(mock.patch.object(cpd_incremental, "chicago_today", lambda: FIXED_TODAY))
        self._stack.enter_context(mock.patch.object(db, "utcnow", lambda: LEDGER_NOW_TEXT))
        self._stack.enter_context(mock.patch.object(refresh, "utcnow", lambda: LEDGER_NOW_TEXT))
        self._stack.enter_context(mock.patch.object(cpd, "PAGE_SIZE", incremental_tests.FIXTURE_PAGE_SIZE))

    # --- the baselines (each returns the options of the invocation) -----------------------------------

    def baseline_crimes_due(self):
        # A completed crime run whose bounds are only in its signature, so planning falls back to it.
        signature = crimes.query_signature("2026-01-01", "2026-02-01", 5000)
        self._ledger_run(CRIME_SOURCE_ID, signature, "complete", "traversal_complete",
                         "2026-02-01T01:00:00Z", "2026-02-01T02:00:00Z", pages=1)
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        return {"sources": "crimes"}

    def baseline_cpd_recheck_due(self):
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        _, success = self._claimed_success(CPD_SOURCE_ID, "recheck", ("2026-10-05",))

        def fill(state):
            state["maintenance_pending"] = False
            state["cpd"].update(
                operator_review_required=False, latched_fault=None, last_success_at="2026-10-01T02:00:00Z",
                last_attempt_at="2026-10-02T02:00:00Z", date_queue_run_id=success, date_queue=["2026-10-04"],
                last_attempt_dates=["2026-10-05"], last_attempt_mode="recheck",
                date_queue_history={"2026-10-05": {"attempts": 1, "last_attempt_at": "2026-10-01T01:00:00Z",
                                                   "last_status": "verified", "last_run_id": success}})

        self.mutate_state(fill)
        return {"sources": "cpd", "cpd_mode": "recheck"}

    def baseline_cpd_incremental_resume(self):
        listing = incremental_tests.Listing(incremental_tests.rows_from(1, 4 * 30))
        clock = orchestration_tests.FakeClock()
        with mock.patch.object(cpd, "PAGE_SIZE", incremental_tests.FIXTURE_PAGE_SIZE):
            refresh.run_refresh(
                db_path=self.db_path, sources="cpd", cpd_mode="incremental", max_requests=3, now_fn=clock.now,
                sleep_fn=clock.sleep, wall_now_fn=lambda: NOW - 3 * 86400,
                opener=orchestration_tests.FakeOpener(listing), backup_runner=lambda *args: None)
        self._to_rollback_mode()
        return {"sources": "cpd", "cpd_mode": "incremental"}

    def _recent_successes(self):
        crimes_run = self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                                      "traversal_complete", "2026-10-06T08:00:00Z", "2026-10-06T08:00:30Z", pages=1)
        cpd_run = self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "incremental"), "complete",
                                   "overlap_reached", "2026-10-06T08:30:00Z", "2026-10-06T08:31:00Z", pages=1)
        state = refresh._empty_state()
        state["last_attempt_at"] = "2026-10-06T08:31:00Z"
        state["last_attempt_scope"] = {"sources": "both", "interval_days": 1}
        state["last_success_at"] = "2026-10-06T08:31:00Z"
        state["last_success_scope"] = {"sources": "both", "interval_days": 1}
        state["crimes"].update(
            last_attempt_at="2026-10-06T08:00:30Z", last_attempt_run_id=crimes_run, last_success_at="2026-10-06T08:00:30Z",
            last_success_run_id=crimes_run, last_success_scope={"since": "2026-09-01", "until": "2026-10-01"})
        state["cpd"].update(
            last_attempt_at="2026-10-06T08:31:00Z", last_attempt_run_id=cpd_run, last_attempt_mode="incremental",
            last_success_at="2026-10-06T08:31:00Z", last_success_run_id=cpd_run, last_success_mode="incremental")
        return state

    def baseline_not_due(self):
        refresh.save_state_atomic(self.db_path, self._recent_successes())
        return {"sources": "both", "cpd_mode": "incremental"}

    def baseline_maintenance_owed(self):
        state = self._recent_successes()
        state["maintenance_pending"] = True
        state["last_attempt_at"] = "2026-10-04T08:31:00Z"
        state["last_success_at"] = None
        state["last_success_scope"] = None
        refresh.save_state_atomic(self.db_path, state)
        return {"sources": "both", "cpd_mode": "incremental"}

    def baseline_absent_state(self):
        # The probe of the recovery path: a historical traversal that carries the incremental fingerprint.
        rid = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                               "2026-10-05T00:00:00Z", "2026-10-06T01:00:00Z", pages=2, written=1)
        self.damage(rid, cursor=json.dumps({"baseline_max_id": 0}))
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                         "traversal_complete", "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        return {"sources": "both", "cpd_mode": "incremental"}

    def baseline_damaged_state(self, force=False):
        self._ledger_run(CRIME_SOURCE_ID, self._signature(CRIME_SOURCE_ID, "broad"), "complete",
                         "traversal_complete", "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "partial", "budget_reached",
                         "2026-10-03T01:00:00Z", "2026-10-03T02:00:00Z")
        self.write_state('{"last_attempt_at":"2026-10-06T11:59:00Z"')
        return {"sources": "both", "force": force}

    def baseline_damaged_state_forced(self):
        return self.baseline_damaged_state(force=True)

    def baseline_legacy_state(self):
        ids = RunIdentifierTests.full_state(self)
        self.write_state(RunIdentifierTests.as_legacy(self.state_text()))
        self.mutate_state_text_due()
        return {"sources": "both", "cpd_mode": "recheck"}

    def mutate_state_text_due(self):
        """Makes the legacy baseline due: the file is rewritten as version 1 with old anchors."""
        document = json.loads(self.state_text())
        document["last_attempt_at"] = "2026-10-01T02:00:00Z"
        for key in ("crimes", "cpd"):
            document[key].update(last_attempt_at="2026-10-01T02:00:00Z", last_success_at=None,
                                 operator_review_required=False, latched_fault=None)
            if key == "crimes":
                document[key].update(last_success_run_id=None, last_success_scope=None)
            else:
                document[key].update(last_success_run_id=None, last_success_dates=[], last_success_mode=None)
        document["maintenance_pending"] = False
        self.write_state(json.dumps(document))

    def baseline_no_work_marker(self):
        state = refresh._empty_state()
        state["cpd"].update(last_check_at="2026-10-06T11:59:00Z",
                            last_check_scope={"reason": "no_coverage_run", "coverage_run_id": None})
        refresh.save_state_atomic(self.db_path, state)
        return {"sources": "cpd", "cpd_mode": "recheck"}

    def baseline_settled_date(self):
        # A recheck verified 2026-09-20 eleven days later: the date is settled, which only the conversion of
        # the run's start to a Chicago day can show (F2 of the second handler review).
        self._seed_cpd_coverage_run_at_boundary("2026-09-20")
        run_id = self._ledger_run(CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature(), "complete", "no_results",
                                  "2026-10-01T01:00:00Z", "2026-10-01T02:00:00Z", pages=1)
        self.damage(run_id, cursor=json.dumps({"dates": {"2026-09-20": {"status": "verified"}}, "totals": {}}))
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        return {"sources": "cpd", "max_dates": 1}

    def baseline_historical_after_fault(self):
        # No state file: a recheck latched ``schema_changed``, then a historical traversal ran, which is no
        # refresh attempt and must not hide the latch (F4 of the second handler review).
        self._ledger_run(CPD_SOURCE_ID, self._signature(CPD_SOURCE_ID, "recheck"), "failed", "schema_changed",
                         "2026-10-01T00:00:00Z", "2026-10-01T01:00:00Z")
        self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                         "2026-10-03T00:00:00Z", "2026-10-03T01:00:00Z")
        return {"sources": "cpd", "cpd_mode": "recheck"}

    def baseline_cursor_only_latch(self):
        # No state file: a recheck latched ``schema_changed`` under a signature that lost its marker, so its one
        # incremental fingerprint is its (valid) cursor; a historical traversal ran after it (R3 of the third
        # handler review: the collector's decoder failing on that cursor must not drop the latch).
        run_id = self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "failed", "schema_changed",
                                  "2026-10-01T00:00:00Z", "2026-10-01T01:00:00Z", pages=1)
        self.damage(run_id, cursor=json.dumps({"baseline_max_id": 0}))
        self._ledger_run(CPD_SOURCE_ID, cpd.query_signature("", "ASC"), "complete", "traversal_complete",
                         "2026-10-03T00:00:00Z", "2026-10-03T01:00:00Z")
        return {"sources": "cpd", "cpd_mode": "recheck"}

    def baseline_crimes_success(self):
        # The source answers: the crime refresh completes and records its success (F3).
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        return {"sources": "crimes", "opener": lambda: orchestration_tests.FakeOpener(synthetic_crime_rows)}

    def baseline_incremental_success(self):
        # The source answers: the head refresh reaches the rows already held and completes (F3).
        old = incremental_tests.rows_from(1000, 4 * 8, iso="2026-10-05")
        conn = db.connect(self.db_path)
        try:
            salt = incremental_tests.ensure_salt(conn)
            for fields in old:
                record = cpd.to_record(fields, FIXED_TODAY)
                incremental_tests.upsert_event(
                    conn, record, incremental_tests.public_id(salt, record.source_id, record.source_row_key), False)
        finally:
            conn.close()
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        listing = incremental_tests.rows_from(1, 4 * 3, iso="2026-10-05") + old
        return {"sources": "cpd", "cpd_mode": "incremental",
                "opener": lambda: orchestration_tests.FakeOpener(incremental_tests.Listing(listing))}

    def baseline_recheck_success(self):
        # The source answers: a recheck of one recent date reads it whole and verifies it, the queue and its
        # history are re-planned from the ledger the run left and the success is recorded (P1-P3 of the fourth
        # review: the recheck's own JSON decoding and date conversions, and the counter readback, after it).
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        # An earlier recheck left 2026-10-03 unverified: a queue history entry the ledger corroborates and the
        # re-plan keeps, so emptying the history (P1) is a visible change of the saved state.
        earlier = self._ledger_run(CPD_SOURCE_ID, refresh.cpd_recheck.recheck_signature(), "partial", "dates_unverified",
                                   "2026-10-04T01:00:00Z", "2026-10-04T02:00:00Z", pages=1)
        self.damage(earlier, cursor=json.dumps({"dates": {"2026-10-03": {"status": "unverified", "attempts": 1}},
                                                "totals": {}}))
        state = refresh._empty_state()
        state["cpd"].update(last_attempt_at="2026-10-04T02:00:00Z", last_attempt_run_id=earlier,
                            last_attempt_mode="recheck", last_attempt_dates=["2026-10-03"], date_queue_history={
                                "2026-10-03": {"attempts": 1, "last_attempt_at": "2026-10-04T02:00:00Z",
                                               "last_status": "unverified", "last_run_id": earlier}})
        state["last_attempt_at"] = "2026-10-04T02:00:00Z"
        refresh.save_state_atomic(self.db_path, state)
        rows = [recheck_tests.source_row(50001 + index, "2026-10-02") for index in range(3)]

        def respond(url, timeout, number):
            page = int(urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("page", ["1"])[0])
            size = incremental_tests.FIXTURE_PAGE_SIZE
            chunk = rows[(page - 1) * size:page * size]
            return orchestration_tests.FakeHandle(recheck_tests.render(chunk, page, len(rows), page * size < len(rows)))

        return {"sources": "cpd", "cpd_mode": "recheck", "max_dates": 1,
                "opener": lambda: orchestration_tests.FakeOpener(respond)}

    BASELINES = ("crimes_due", "cpd_recheck_due", "cpd_incremental_resume", "not_due", "maintenance_owed",
                 "absent_state", "damaged_state", "damaged_state_forced", "legacy_state", "no_work_marker",
                 "settled_date", "historical_after_fault", "cursor_only_latch", "crimes_success", "incremental_success",
                 "recheck_success")
    # The baselines whose requests are answered: injected after the collector, live only (``check_post``).
    POST_REQUEST = ("crimes_success", "incremental_success", "recheck_success")

    # --- the engine --------------------------------------------------------------------------------------

    def snapshot(self):
        self._to_rollback_mode()
        with open(self.db_path, "rb") as handle:
            database = handle.read()
        path = refresh.state_path(self.db_path)
        state = None
        if os.path.exists(path):
            with open(path, "rb") as handle:
                state = handle.read()
        return database, state

    def restore(self, snapshot):
        database, state = snapshot
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(self.db_path + suffix):
                os.unlink(self.db_path + suffix)
        with open(self.db_path, "wb") as handle:
            handle.write(database)
        path = refresh.state_path(self.db_path)
        if state is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            with open(path, "wb") as handle:
                handle.write(state)

    def invoke(self, controller, mode, options, plan, window="pre"):
        options = dict(options)
        opener = options.pop("opener", RefusingOpener)()
        controller.reset(plan, lambda: len(opener.calls), window)
        clock = orchestration_tests.FakeClock()
        merged = self.options(**dict(
            options, opener=opener, max_requests=252, now_fn=clock.now, sleep_fn=clock.sleep,
            wall_now_fn=lambda: NOW + (clock.now() - 1000.0)))  # the wall clock moves when the run waits
        controller.armed = True
        report = error = None
        try:
            report = refresh.run_refresh(dry_run=(mode == "dry"), **merged)
        except Exception as exc:  # noqa: BLE001  (the harness classifies whatever comes out)
            error = exc
        finally:
            controller.armed = False
        path = refresh.state_path(self.db_path)
        state_bytes = None
        if os.path.exists(path):
            with open(path, "rb") as handle:
                state_bytes = handle.read()
        kind = refresh.classify_state_file(self.db_path).kind
        database = None
        wal = self.db_path + "-wal"
        if not (os.path.exists(wal) and os.path.getsize(wal) > 0):
            with open(self.db_path, "rb") as handle:
                database = handle.read()
        return Outcome(report, error, len(opener.calls), controller, state_bytes, kind, database)

    @staticmethod
    def requested(options):
        sources = options.get("sources", "both")
        return [key for key in ("crimes", "cpd") if sources in (key, "both")]

    @staticmethod
    def allowed_reasons(label, baseline=None, key=None, planted=None):
        """The latches a verdict may carry. A content verdict on the state file (``GATE_A_CONTENT``) is state
        damage, which ``_apply_damage`` merges with the ledger: a source the ledger rebuild latches keeps that
        latch's own reason."""
        if not isinstance(planted, GATE_A_CONTENT.get(label, ())):
            return {"ledger_damaged"}
        allowed = {"ledger_damaged", "state_damaged"}
        if baseline is not None and baseline["ledger_latch"].get(key):
            allowed.add(baseline["ledger_latch"][key])
        return allowed

    @staticmethod
    def conservative_only(cadence, was, report, control, key):
        """Whether a cadence changed only by gaining or keeping later anchors, nothing else (due and plan the same).

        The merge of a damaged state into the ledger (``_apply_damage``) anchors a source that holds no damage
        itself on the ledger too; that is part of the verdict on the other source, never a weakening.
        """
        if report.get(key + "_plan") != control.get(key + "_plan"):
            return False
        for name in set(cadence) | set(was):
            now_value, then = cadence.get(name), was.get(name)
            if name in ("seconds_since_last_attempt", "seconds_since_last_success"):
                if now_value is None and then is not None or (None not in (now_value, then) and now_value > then):
                    return False
            elif name == "seconds_until_due":
                if None not in (now_value, then) and now_value < then:
                    return False
            elif now_value != then:
                return False
        return report.get("maintenance_pending") is True

    def persisted(self, outcome):
        if outcome.state_bytes is None or outcome.state_kind not in ("intact", "legacy"):
            return None
        return json.loads(outcome.state_bytes.decode("utf-8"))

    @staticmethod
    def untouched(baseline, outcome):
        """Whether the private state file and the database are byte for byte what the baseline held."""
        return outcome.state_bytes == baseline["snapshot"][1] and outcome.database == baseline["snapshot"][0]

    def propagated(self, baseline, outcome, label, planted):
        """Whether the failure left ``run_refresh`` the way a documented propagation does: as the planted exception.

        Three ways, each with no request made (checked by the callers): the helper is in ``PROPAGATES``; the
        failure is a phase's own (the entry of a ``PHASES`` function, or anything inside one); or it is
        fail-visible by observation: the planted exception itself left ``run_refresh`` with the private state
        and the database byte for byte as they were, so nothing was written before it and nothing swallowed it.
        """
        in_phase = bool(outcome.fired and (outcome.fired[0][2] or outcome.fired[0][0] in PHASES))
        if outcome.error is planted and (label in PROPAGATES or in_phase):
            return True
        if outcome.error is planted and not outcome.requests and self.untouched(baseline, outcome):
            return True
        if (isinstance(outcome.error, refresh.RefreshError) and outcome.error.reason == "state_unstable"
                and not outcome.requests and self.untouched(baseline, outcome)):
            # Gate A read the same bytes two ways (a reader's ordinary verdict on one reading only) and chose
            # neither: the visible refusal, before anything was written or requested.
            return True
        return in_phase and isinstance(outcome.error, refresh.RefreshError)  # an open that failed is reported sanitized

    def reload(self):
        """The state the next tick would plan from after an invocation (both gates, nothing injected)."""
        return self.load(now=NOW)

    def check_verdicts(self, baseline, control, outcome, mode, label=None, planted=None):
        """Every gate verdict derived during the invocation, and not by the control, is kept.

        Kept means: a live run left it where the next reading finds it (saved, or derived again from the file
        that is still there), ``state_damaged`` possibly made ``ledger_damaged``; a dry run's report shows it;
        a ledger verdict owes maintenance. Only the visible propagation of the planted failure (``propagated``,
        or an ordinary outcome of the helper) excuses a verdict that was not kept: an exception the control
        raises too (the refused request of a due source) is the run going on as if nothing was derived. The one
        state verdict that need not be found again is a content verdict of one reading (``GATE_A_CONTENT``) on
        a tick that wrote and requested nothing.
        """
        new = sorted(set(outcome.verdicts) - set(control.verdicts))
        if not new:
            return []
        if outcome.error is not None:
            ordinary = ORDINARY.get((label, type(planted)))
            if self.propagated(baseline, outcome, label, planted) or (
                    ordinary is not None and isinstance(outcome.error, ordinary)):
                return []
            if mode == "dry" or not (control.error is not None and type(outcome.error) is type(control.error)):
                return []  # an escape, which the callers report as one
        if (mode == "live" and isinstance(planted, GATE_A_CONTENT.get(label, ())) and not outcome.requests
                and self.untouched(baseline, outcome)):
            new = [(key, reason) for key, reason in new if reason != "state_damaged"]
        problems = []
        if mode == "dry":
            report = outcome.report
            for key, reason in new:
                if key not in baseline["requested"]:
                    continue
                cadence = report["cadence"].get(key + "_cadence") or {}
                shown = ((cadence.get("latched_fault") or {}).get("reason") in (reason, "ledger_damaged")
                         or key in (report.get("blocked_sources") or ()))
                if not shown:
                    problems.append("{}: derived {} but the report does not show it".format(key, reason))
            if not report.get("maintenance_pending"):
                problems.append("derived {} but the report owes no maintenance".format(new))
            return problems
        reloaded = self.reload()
        for key, reason in new:
            latch = reloaded[key]["latched_fault"] or {}
            if not reloaded[key]["operator_review_required"] or latch.get("reason") not in (reason, "ledger_damaged"):
                problems.append("{}: derived {} during the run, but the next reading holds {}".format(
                    key, reason, latch.get("reason")))
        if any(reason == "ledger_damaged" for _, reason in new) and not reloaded["maintenance_pending"]:
            problems.append("derived a ledger verdict, but the next reading owes no maintenance")
        return problems

    def check_dry(self, baseline, control, label, planted, outcome):
        problems = self.check_verdicts(baseline, control, outcome, "dry", label, planted)
        ordinary = ORDINARY.get((label, type(planted)))
        if outcome.requests:
            problems.append("a dry run made {} request(s)".format(outcome.requests))
        if outcome.error is not None:
            if not (self.propagated(baseline, outcome, label, planted) or (ordinary is not None and isinstance(outcome.error, ordinary))):
                problems.append("escaped as {!r}".format(outcome.error))
            return problems
        report = outcome.report
        if report.get("writes_performed") is not False or outcome.state_bytes != baseline["snapshot"][1]:
            problems.append("a dry run wrote")
        if ordinary is not None or report == control.report:
            return problems
        newly_blocked = set(report.get("blocked_sources") or ()) - set(control.report.get("blocked_sources") or ())
        for key in baseline["requested"]:
            cadence, was = report["cadence"][key + "_cadence"], control.report["cadence"][key + "_cadence"]
            plan_key = key + "_plan"
            if cadence == was and report.get(plan_key) == control.report.get(plan_key):
                continue
            if key in newly_blocked and report["status"] == "blocked":
                continue  # the ledger verdict, which a forced cadence does not show as a latch
            if isinstance(planted, GATE_A_CONTENT.get(label, ())) and self.conservative_only(cadence, was, report, control.report, key):
                continue
            latch = cadence.get("latched_fault") or {}
            if cadence.get("reason") != "operator_review_required" or latch.get("reason") not in self.allowed_reasons(label, baseline, key, planted):
                problems.append("{}: changed without a verdict (cadence {} plan {})".format(
                    key, {k: cadence.get(k) for k in ("due", "reason")}, (report.get(plan_key) or {}).get("since")))
        blocked = [key for key in baseline["requested"]
                   if ((report["cadence"][key + "_cadence"].get("latched_fault") or {}).get("reason") == "ledger_damaged"
                       and (control.report["cadence"][key + "_cadence"].get("latched_fault") or {}).get("reason") != "ledger_damaged")]
        if blocked and (report["status"], report.get("blocked_reason")) != ("blocked", "ledger_damaged"):
            problems.append("blocked sources {} but the report says {} {}".format(blocked, report["status"], report.get("blocked_reason")))
        if report != control.report and not report.get("maintenance_pending"):
            problems.append("a verdict that does not owe maintenance")
        return problems

    def check_live(self, baseline, control, label, planted, outcome):
        problems = self.check_verdicts(baseline, control, outcome, "live", label, planted)
        ordinary = ORDINARY.get((label, type(planted)))
        before = baseline["anchors"]
        document = self.persisted(outcome)
        if outcome.error is not None:
            if self.propagated(baseline, outcome, label, planted):
                if outcome.requests:
                    problems.append("requests before the propagated failure")
                if outcome.state_kind not in ("intact", "legacy", "absent") and not baseline["damaged"]:
                    problems.append("the state file is {} afterwards".format(outcome.state_kind))
                self.check_not_weaker(problems, baseline, outcome, document, before)
                return problems
            if ordinary is not None and isinstance(outcome.error, ordinary):
                return problems
            if not (control.error is not None and type(outcome.error) is type(control.error)):
                problems.append("escaped as {!r}".format(outcome.error))
                return problems
        if (outcome.state_kind not in ("intact", "legacy") and not baseline["damaged"]
                and outcome.state_bytes != baseline["snapshot"][1]):
            problems.append("the state file is {} afterwards".format(outcome.state_kind))  # an absent one may stay so
        if ordinary is not None:
            self.check_not_weaker(problems, baseline, outcome, document, before)
            return problems
        same = (type(outcome.error) is type(control.error) and outcome.requests == control.requests
                and normalised(outcome.report) == normalised(control.report)
                and normalised(document) == normalised(control.document))
        if same:
            return problems
        verdicts = []
        for key in baseline["requested"]:
            now = ((document or {}).get(key) or {}).get("latched_fault") or {}
            # What the healthy reading already latched (a damaged file's own ``state_damaged``, which a
            # control that saves nothing leaves only in the file it derives from) is no new verdict.
            was = {(((control.document or {}).get(key) or {}).get("latched_fault") or {}).get("reason"),
                   ((baseline["reconciled"][key] or {}).get("latched_fault") or {}).get("reason")}
            allowed = self.allowed_reasons(label, baseline, key, planted)
            if now.get("reason") in allowed and now.get("reason") not in was:
                verdicts.append(key)
                if not document[key].get("operator_review_required"):
                    problems.append("{}: a latch that does not require review".format(key))
                if document[key].get("last_success_at") is not None or document[key].get("last_success_run_id"):
                    problems.append("{}: a success survives the verdict".format(key))
        if not verdicts:
            # Gate A derives its verdict from the file on every read, so a tick that finds nothing due saves
            # nothing over it: the file is as it was and the next read gives the same answer.
            virtual = (isinstance(planted, GATE_A_CONTENT.get(label, ())) and outcome.state_bytes == baseline["snapshot"][1] and not outcome.requests
                       and outcome.error is None and outcome.report.get("status") == "skipped")
            if not virtual:
                problems.append("diverged from the control without a verdict (requests {} vs {}, report {} {} vs {} {})".format(
                    outcome.requests, control.requests,
                    (outcome.report or {}).get("status"), (outcome.report or {}).get("reason"),
                    (control.report or {}).get("status"), (control.report or {}).get("reason")))
            return problems
        if outcome.requests:
            problems.append("a verdict that still made {} request(s)".format(outcome.requests))
        if any(document[key]["latched_fault"]["reason"] == "ledger_damaged" for key in verdicts) and not document.get("maintenance_pending"):
            problems.append("a ledger verdict that does not owe maintenance")
        self.check_not_weaker(problems, baseline, outcome, document, before)
        if outcome.report is not None and outcome.report.get("status") == "complete":
            problems.append("a success was reported")
        return problems

    def check_not_weaker(self, problems, baseline, outcome, document, before):
        """No anchor earlier, and no success, than the healthy reading of the baseline holds.

        ``before`` is that reading (``load_reconciled_state`` of the baseline, both gates): reconciliation may
        clear what the file says (a marker the ledger no longer supports, a run a restored ledger lacks), and
        that is healthy behaviour, not a verdict weakening anything. A file left as it was is the baseline.
        """
        if document is None or outcome.state_bytes == baseline["snapshot"][1]:
            return
        after = instants_of(document)
        for name in ("crimes", "cpd"):
            if before.get(name) is not None and (after[name] is None or after[name] < before[name]):
                problems.append("{}: the anchor moved earlier".format(name))
        if before.get("shared") is not None and (after["shared"] is None or after["shared"] < before["shared"]):
            problems.append("the shared anchor moved earlier")
        for key in baseline["requested"]:
            held = (baseline["reconciled"].get(key) or {}).get("last_success_at")
            scope = document.get(key) or {}
            if scope.get("last_success_at") is not None and scope.get("last_success_at") != held:
                problems.append("{}: a success the baseline did not hold".format(key))
        if not baseline["options"].get("force"):
            # Only the operator's override clears a latch (and a source fault only adds one).
            for key in ("crimes", "cpd"):
                latch = (baseline["reconciled"].get(key) or {}).get("latched_fault")
                if latch and not ((document.get(key) or {}).get("operator_review_required")
                                  and (document.get(key) or {}).get("latched_fault")):
                    problems.append("{}: the {} latch the baseline holds was dropped".format(key, latch["reason"]))

    def check_post(self, baseline, control, label, planted, outcome):
        """A failure in the bookkeeping after the collector returned, with no source fault in flight.

        The run must not record a success over it, nor end as the control did as if nothing happened (that
        is a swallowed failure, whatever it changed): it propagates as itself, or the source is latched
        ``ledger_damaged`` with the writes unverified and maintenance owed. Either way pages were committed
        before it (every post-request baseline commits), so the saved state must also hold the post-commit
        invariant (``refresh._CommitGuard``): maintenance owed, no success at either level, and the requested
        source latched for review, with no anchor earlier than the healthy reading held.

        Nothing is an ordinary outcome here (``ORDINARY`` is the pre-request readers' allowance): after the
        requests every value read back is the run's own or already passed a gate, so a helper failure read as
        "unreadable" or "not a date" is exactly the absorbed error this check exists to find.
        """
        problems = self.check_verdicts(baseline, control, outcome, "live", label, planted)
        document = self.persisted(outcome)
        if outcome.requests > control.requests:
            problems.append("{} request(s), more than the control's {}".format(outcome.requests, control.requests))
        if outcome.error is not None:
            if outcome.error is not planted:
                problems.append("escaped as {!r}".format(outcome.error))
            if document is None:
                problems.append("propagated after commits with no readable saved state ({})".format(outcome.state_kind))
                return problems
            for key in baseline["requested"]:
                scope = document.get(key) or {}
                if scope.get("last_success_at") is not None or scope.get("last_success_run_id"):
                    problems.append("{}: a success was saved before the failure left".format(key))
                if not (scope.get("operator_review_required")
                        and (scope.get("latched_fault") or {}).get("reason") == "ledger_damaged"):
                    problems.append("{}: propagated after commits without a blocking verdict (latch {})".format(
                        key, (scope.get("latched_fault") or {}).get("reason")))
            if document.get("last_success_at") is not None:
                problems.append("a run-level success was saved before the failure left")
            if not document.get("maintenance_pending"):
                problems.append("propagated after commits without maintenance owed")
            self.check_not_weaker(problems, baseline, outcome, document, baseline["anchors"])
            return problems
        latched = [key for key in baseline["requested"]
                   if ((((document or {}).get(key) or {}).get("latched_fault") or {}).get("reason") == "ledger_damaged"
                       and (((control.document or {}).get(key) or {}).get("latched_fault") or {}).get("reason") != "ledger_damaged")]
        if not latched:
            same = (normalised(outcome.report) == normalised(control.report)
                    and normalised(document) == normalised(control.document))
            problems.append("{} after the requests without a verdict (report {} {})".format(
                "swallowed" if same else "diverged", (outcome.report or {}).get("status"), (outcome.report or {}).get("reason")))
            return problems
        if (outcome.report or {}).get("status") == "complete":
            problems.append("a success was reported over the latch")
        if not document.get("maintenance_pending"):
            problems.append("a ledger verdict that does not owe maintenance")
        for key in latched:
            if document[key].get("last_success_at") is not None or document[key].get("last_success_run_id"):
                problems.append("{}: a success survives the verdict".format(key))
        if document.get("last_success_at") is not None and document.get("last_success_at") != (baseline["reconciled"] or {}).get("last_success_at"):
            problems.append("a run-level success survives the verdict")
        self.check_not_weaker(problems, baseline, outcome, document, baseline["anchors"])
        return problems

    def run_baseline(self, name, modes=("dry", "live"), labels=None):
        """Every injection into one baseline (or into ``labels`` only). Returns ``(runs, problems)``."""
        if name in self.POST_REQUEST:
            modes = ("live",)
        options = getattr(self, "baseline_" + name)()
        self._to_rollback_mode()
        snapshot = self.snapshot()
        damaged = refresh.classify_state_file(self.db_path).kind == "damaged"
        document = json.loads(snapshot[1].decode("utf-8")) if snapshot[1] is not None and not damaged else None
        with mock.patch.object(refresh, "chicago_today", lambda: FIXED_TODAY):
            reconciled = self.load()  # the healthy reading of the baseline, both gates, nothing injected
            conn = refresh._open_readonly_snapshot(self.db_path)
            try:
                rebuilt = refresh.recover_state_from_ledger(conn, now_epoch=NOW)  # what the ledger alone latches
            finally:
                conn.close()
        self.restore(snapshot)
        ledger_latch = {key: (rebuilt[key]["latched_fault"] or {}).get("reason") for key in ("crimes", "cpd")}
        anchors = instants_of(reconciled)
        if damaged:
            # A damaged file's floor is also every instant the file still shows.
            floor = refresh._latest_instant_in_bytes(snapshot[1])
            anchors = {name: max(stamp for stamp in (anchors[name], floor) if stamp is not None)
                       if (anchors[name], floor) != (None, None) else None for name in anchors}
        baseline = {"options": options, "snapshot": snapshot, "requested": self.requested(options), "anchors": anchors,
                    "document": document, "damaged": damaged, "reconciled": reconciled, "ledger_latch": ledger_latch}
        targets = discover_targets()
        controller = Controller()
        stack = contextlib.ExitStack()
        with stack:
            for label, (owner, attribute) in targets.items():
                if label in COLLECTORS and owner is not None:
                    stack.enter_context(mock.patch.object(owner, attribute, controller.mark(getattr(owner, attribute))))
                if label in OBSERVED:
                    stack.enter_context(mock.patch.object(owner, attribute, controller.observe(label, getattr(owner, attribute))))
                if label in NOT_INJECTED or owner is None:
                    continue
                stack.enter_context(mock.patch.object(owner, attribute, controller.wrap(label, getattr(owner, attribute))))
            stack.enter_context(mock.patch.object(refresh, "json", _JsonShim(controller)))
            stack.enter_context(mock.patch.object(cpd_incremental, "json", _JsonShim(controller, "cpd_incremental.")))
            stack.enter_context(mock.patch.object(refresh.cpd_recheck, "json", _JsonShim(controller, "cpd_recheck.")))
            stack.enter_context(mock.patch.object(refresh, "date", _DateShim(controller)))
            if labels is None:
                return self.sweep(name, baseline, controller, modes)  # the signature a subclass may override
            return self.sweep(name, baseline, controller, modes, labels)

    def control_of(self, controller, mode, baseline):
        self.restore(baseline["snapshot"])
        outcome = self.invoke(controller, mode, baseline["options"], {})
        outcome.document = self.persisted(outcome)
        return outcome

    def sweep(self, name, baseline, controller, modes, labels=None):
        runs, problems = 0, []
        window = "post" if name in self.POST_REQUEST else "pre"
        for mode in modes:
            first = self.control_of(controller, mode, baseline)
            again = self.control_of(controller, mode, baseline)
            self.assertEqual(normalised(first.report), normalised(again.report), name + ": the control is not deterministic")
            self.assertEqual((first.requests, first.sequence), (again.requests, again.sequence), name + ": two controls differ")
            control = first
            if name in ("crimes_due", "cpd_recheck_due", "cpd_incremental_resume", "absent_state", "legacy_state",
                        "damaged_state_forced", "settled_date") + self.POST_REQUEST and mode == "live":
                self.assertGreater(control.requests, 0, name + ": the control of a due baseline must make a request")
            if name in self.POST_REQUEST:
                self.assertEqual((control.report["status"], control.report["reason"]), ("complete", "refresh_complete"),
                                 name + ": the control must record its success")
            domain = collections.OrderedDict()
            for label, number, requests, _, past, after in control.sequence:
                if window == "post":
                    if not after:
                        continue  # only the refresh's own bookkeeping between the collector and the maintenance
                elif past or (mode == "live" and requests):
                    continue  # past the first request, or into the maintenance: not the pre-request domain
                domain.setdefault(label, []).append(number)
            for label in sorted(domain):
                if labels is not None and label not in labels:
                    continue
                numbers = domain[label]
                chosen = sorted({numbers[0], numbers[min(1, len(numbers) - 1)], numbers[min(2, len(numbers) - 1)], numbers[-1]})
                kinds = list(INJECTED)
                if window == "post" and label in POST_ANSWERS:
                    kinds.append(("Answer", lambda: _Answer(POST_ANSWERS[label])))  # every slot: no rotation
                for slot, number in enumerate(chosen):
                    full = number in (numbers[0], numbers[-1])
                    for index, (error_name, make) in enumerate(kinds):
                        if not full and index < len(INJECTED) and index != (slot + sum(map(ord, label))) % len(INJECTED):
                            continue
                        planted = make()
                        if mode == "live":
                            self.restore(baseline["snapshot"])
                        outcome = self.invoke(controller, mode, baseline["options"], {(label, number): planted}, window)
                        runs += 1
                        if not outcome.fired:
                            continue  # the numbered call was not reached: an earlier change moved the run on
                        if window == "post":
                            found = self.check_post(baseline, control, label, planted, outcome)
                        elif mode == "dry":
                            found = self.check_dry(baseline, control, label, planted, outcome)
                        else:
                            found = self.check_live(baseline, control, label, planted, outcome)
                        for text in found:
                            problems.append("{} {} {}#{} {}: {}".format(name, mode, label, number, error_name, text))
            self.restore(baseline["snapshot"])
        return runs, problems


# Every broad handler (``except``, ``except Exception``, ``except BaseException``) ``refresh.py`` keeps, in
# source order, with its kind: ``gated_boundary`` turns any failure into a blocking verdict (a latch, no
# request, maintenance owed, saved by a live run), and one that also runs beside a fault already in flight
# leaves that fault to be reported with the writes unverified; ``fault_preserving_cleanup`` runs while another
# fault is reported, or in a ``finally``, and must not replace it (it leaves the writes unverified, the
# maintenance owed or the source latched, and re-raises when nothing else is). Every other reader catches only
# what its untrusted input raises. Gate A has no broad handler: its verdict is a function of the file's bytes.
HANDLER_TABLE = (
    ("save_state_atomic", "fault_preserving_cleanup"),  # removes the temporary file and re-raises
    ("_save_while_reporting", "fault_preserving_cleanup"),
    ("reconcile_state_with_db", "gated_boundary"),      # contained loader: ledger_damaged on both
    ("check_ledger_integrity", "gated_boundary"),       # Gate B
    ("recover_state_from_ledger", "gated_boundary"),    # contained loader: ledger_damaged on both
    ("_load_state", "gated_boundary"),                  # contained loader: ledger_damaged on both
    ("_load_gated_state", "gated_boundary"),            # Gate B over the state read
    ("_counters_advanced", "gated_boundary"),           # readback: ledger_damaged when no fault is in flight
    ("_run_deltas", "gated_boundary"),                  # readback, also on the success path: the same
    ("_contained_plan", "gated_boundary"),              # planner containment: ledger_damaged on its source
    ("_CommitGuard", "fault_preserving_cleanup"),       # the post-commit verdict: the plain latch if the full one fails
    ("run_refresh", "fault_preserving_cleanup"),        # incremental fault readback
    ("run_refresh", "gated_boundary"),                  # recheck readback: ledger_damaged when nothing is in flight
    ("run_refresh", "fault_preserving_cleanup"),        # recheck counter conversions (re-raise when nothing is in flight)
    ("run_refresh", "fault_preserving_cleanup"),        # recheck bookkeeping (re-raises when nothing is in flight)
    ("run_refresh", "gated_boundary"),                  # recheck re-plan: ledger_damaged when nothing is in flight
    ("run_refresh", "fault_preserving_cleanup"),        # geocode: maintenance did not pass, stays owed
    ("run_refresh", "fault_preserving_cleanup"),        # quality: maintenance did not pass, stays owed
)


def broad_handlers(module):
    """``(enclosing top-level function, line, handler node, source lines)`` for every broad handler in a module."""
    source = inspect.getsource(module)
    lines = source.splitlines()
    found = []

    def broad(kind):
        names = kind.elts if isinstance(kind, ast.Tuple) else [kind]
        return kind is None or any(isinstance(name, ast.Name) and name.id in ("Exception", "BaseException")
                                   for name in names)

    for top in ast.parse(source).body:
        for node in ast.walk(top):
            if isinstance(node, ast.ExceptHandler) and broad(node.type):
                found.append((getattr(top, "name", "<module>"), node.lineno, node, lines))
    return sorted(found, key=lambda item: item[1])


class HandlerTableTests(unittest.TestCase):
    """The table of broad handlers above is the table of broad handlers in the code, each one commented."""

    def test_the_broad_handlers_are_exactly_the_documented_ones(self):
        found = broad_handlers(refresh)
        self.assertEqual([name for name, _, _, _ in found], [name for name, _ in HANDLER_TABLE],
                         "a broad handler was added or removed: classify it in HANDLER_TABLE")
        self.assertEqual(len(found), 18)
        for kind in {kind for _, kind in HANDLER_TABLE}:
            self.assertIn(kind, ("gated_boundary", "fault_preserving_cleanup"))

    def test_every_broad_handler_says_why_it_is_safe(self):
        for name, line, node, lines in broad_handlers(refresh):
            head = lines[line - 1:node.body[0].lineno]
            self.assertTrue(any("#" in text for text in head), "{} line {} has no comment".format(name, line))

    def test_the_readers_of_untrusted_material_catch_only_what_it_raises(self):
        # The handlers that used to catch everything, narrowed: each one's types, as written.
        source = inspect.getsource(refresh)
        tree = ast.parse(source)
        expected = {
            "_load_json": {("ValueError", "RecursionError", "MemoryError")},
            "_bounded_json": {("ValueError", "RecursionError", "MemoryError")},
            "_lenient_text": {("AttributeError", "TypeError")},
            "_copy_json": {("TypeError", "ValueError", "RecursionError")},
            "_has_incremental_evidence": {("RecursionError",)},
        }
        for top in tree.body:
            if isinstance(top, ast.FunctionDef) and top.name in expected:
                kinds = set()
                for node in ast.walk(top):
                    if isinstance(node, ast.ExceptHandler):
                        names = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
                        kinds.add(tuple(name.id for name in names))
                self.assertEqual(kinds, expected[top.name], top.name)
        # The fourth review: ``_is_iso_date`` (a recorded date) and ``_wall_utc_iso`` (the clock) are decided by
        # validating the value first, and the reconciliation of the queue and its history by the date's text, so
        # none of them converts inside a handler any more; the planner keeps only the no-coverage-run verdict.
        for name in ("_latest_instant_in_bytes", "_conservative_state", "_latch_ledger_damage", "classify_state_file",
                     "_nested_deeper_than", "_one_judgement", "_is_calendar_date", "_overlap_bound",
                     "_parse_utc_timestamp", "_is_iso_date", "_wall_utc_iso", "_reconcile"):
            node = next(top for top in tree.body if isinstance(top, ast.FunctionDef) and top.name == name)
            self.assertFalse([item for item in ast.walk(node) if isinstance(item, ast.ExceptHandler)], name)
        planner = next(top for top in tree.body if isinstance(top, ast.FunctionDef) and top.name == "plan_cpd_queue")
        self.assertEqual([ast.dump(node.type) for node in ast.walk(planner) if isinstance(node, ast.ExceptHandler)],
                         [ast.dump(ast.parse("cpd_recheck.NoCoverageRun", mode="eval").body)])

    def test_the_collectors_cursor_decoding_catches_only_what_text_raises(self):
        # The third handler review: the evidence check and the resume check read a cursor through ``_decoded``,
        # whose handlers are the decoder's verdict on invalid text and nothing else; neither catches anything itself.
        tree = ast.parse(inspect.getsource(cpd_incremental))
        functions = {top.name: top for top in tree.body if isinstance(top, ast.FunctionDef)}
        caught = [ast.unparse(node.type) if hasattr(ast, "unparse") else ast.dump(node.type)
                  for node in ast.walk(functions["_decoded"]) if isinstance(node, ast.ExceptHandler)]
        if hasattr(ast, "unparse"):
            self.assertEqual(caught, ["json.JSONDecodeError", "UnicodeDecodeError"])
        else:
            self.assertEqual(len(caught), 2)
        self.assertFalse([node for node in ast.walk(functions["_has_incremental_evidence"])
                          if isinstance(node, ast.ExceptHandler)])
        handlers = [node for node in ast.walk(functions["_incompatibility"]) if isinstance(node, ast.ExceptHandler)]
        self.assertEqual([node.type.id for node in handlers], ["IncrementalStateError"])
        for name in ("_is_stored_instant", "_recheck_records"):
            node = next(top for top in ast.parse(inspect.getsource(refresh.cpd_recheck)).body
                        if isinstance(top, ast.FunctionDef) and top.name == name)
            self.assertFalse([item for item in ast.walk(node) if isinstance(item, ast.ExceptHandler)], name)


class _CountingJson(object):
    """``json`` as ``recheck`` sees it: counts the decodes made once ``armed``, raising ``error`` on the numbered ones."""

    def __init__(self, error=None, failing_at=()):
        self.error, self.failing_at = error, set(failing_at)
        self.armed = False
        self.calls = 0

    def __getattr__(self, name):
        return getattr(json, name)

    def loads(self, text, *args, **kwargs):
        if self.armed:
            self.calls += 1
            if self.calls in self.failing_at:
                raise self.error
        return json.loads(text, *args, **kwargs)


class FourthReviewFindingTests(GateCase):
    """Regressions for the fourth handler review: an internal error absorbed after the requests, and its class.

    P1: the recheck's JSON reader caught every ValueError, so an internal failure while it decoded VALID ledger
    JSON during the success path's re-plan hid the coverage run: the saved queue and its history were emptied
    and a success saved with no latch and no maintenance owed. P2: ``_is_completed_verdict`` converted a valid
    date inside ``except ValueError``, so a failed conversion dropped a verified date (and its history) under a
    success. P3: the recheck's counter conversions ran outside the protected readback and before the commits
    were registered, so an exception there left with geocode and quality skipped and ``maintenance_pending``
    false saved over committed pages. Each test fails on the code of the third handler round.

    The class: a reader decides malformed text by its shape before converting anything, and the post-commit
    invariant (``refresh._CommitGuard``) holds whatever no handler foresaw after the requests: an exception that
    is not the collector's own exit leaves maintenance owed, no success and the source latched, and propagates.
    """

    baseline_recheck_success = InjectionCase.baseline_recheck_success

    def setUp(self):
        super().setUp()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(refresh, "chicago_today", lambda: FIXED_TODAY))
        stack.enter_context(mock.patch.object(cpd_incremental, "chicago_today", lambda: FIXED_TODAY))
        stack.enter_context(mock.patch.object(db, "utcnow", lambda: LEDGER_NOW_TEXT))
        stack.enter_context(mock.patch.object(refresh, "utcnow", lambda: LEDGER_NOW_TEXT))
        stack.enter_context(mock.patch.object(cpd, "PAGE_SIZE", incremental_tests.FIXTURE_PAGE_SIZE))

    def recheck_run(self, after=None, patches=()):
        """A live recheck of one answered date (``baseline_recheck_success``). ``after(state)`` runs once the
        collector has returned; returns ``(report, error, opener, spies)``."""
        options = dict(self.baseline_recheck_success())
        opener = options.pop("opener")()
        real = refresh.cpd_recheck.recheck

        def collect(*args, **kwargs):
            result = real(*args, **kwargs)
            if after is not None:
                after()
            return result

        clock = orchestration_tests.FakeClock()
        report = error = None
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(refresh.cpd_recheck, "recheck", collect))
            for owner, name, value in patches:
                stack.enter_context(mock.patch.object(owner, name, value))
            geocode = stack.enter_context(mock.patch.object(refresh, "geocode", wraps=refresh.geocode))
            quality = stack.enter_context(
                mock.patch.object(refresh.local_quality, "run_quality", wraps=refresh.local_quality.run_quality))
            try:
                report = self.live(opener=opener, now_fn=clock.now, sleep_fn=clock.sleep,
                                   wall_now_fn=lambda: NOW + (clock.now() - 1000.0), **options)
            except Exception as exc:  # noqa: BLE001  (each test asserts what came out)
                error = exc
        return report, error, opener, {"geocode": geocode.call_count, "quality": quality.call_count}

    def assert_held(self, report, saved, keys=("cpd",)):
        """The post-commit invariant: maintenance owed, no success at either level, the sources latched."""
        if report is not None:
            self.assertNotEqual(report["status"], "complete")
        self.assertTrue(saved["maintenance_pending"])
        self.assertIsNone(saved["last_success_at"])
        for key in keys:
            self.assert_gate_latch(saved, key, "ledger_damaged", False)
            self.assertIsNone(saved[key]["last_success_run_id"])

    # P1: the recheck's JSON reader.
    def test_p1_the_recheck_reader_reads_only_what_the_text_makes_the_decoder_reject_as_unreadable(self):
        recheck = refresh.cpd_recheck
        self.assertEqual(recheck._json_object('{"a": 1}'), {"a": 1})
        for text in (None, "", "{not json", "[1]", '"text"', b"\xff\xfe\x00", "﻿{}"):
            with self.subTest(text=text):
                self.assertIsNone(recheck._json_object(text))
        # An integer too long to convert is a property of the text, on the interpreters that refuse one.
        long_int = '{"n": ' + "1" * 5000 + "}"
        if getattr(sys, "get_int_max_str_digits", lambda: 0)():
            self.assertIsNone(recheck._json_object(long_int))
        else:
            self.assertEqual(recheck._json_object(long_int), {"n": int("1" * 5000)})
        with self.assertRaises(RecursionError):  # as before: absurd nesting is never read as absent
            recheck._json_object(DEEP)
        with self.assertRaises(TypeError):  # as before: a value that is not text
            recheck._json_object(5)
        for error in (ValueError("internal"), TypeError("internal"), KeyError("internal")):
            with self.subTest(error=type(error).__name__):
                shim = _CountingJson(error, failing_at={1})
                shim.armed = True
                with mock.patch.object(recheck, "json", shim):
                    with self.assertRaises(type(error)) as caught:
                        recheck._json_object('{"a": 1}')
                self.assertIs(caught.exception, error)

    def test_p1_a_decoder_failure_after_the_recheck_never_empties_the_queue_or_saves_a_success(self):
        counter = _CountingJson()
        control, error, _, _ = self.recheck_run(after=lambda: setattr(counter, "armed", True),
                                               patches=[(refresh.cpd_recheck, "json", counter)])
        self.assertIsNone(error)
        self.assertEqual((control["status"], control["reason"]), ("complete", "refresh_complete"))
        held = refresh.load_raw_state(self.db_path)
        self.assertIn("2026-10-03", held["cpd"]["date_queue_history"])
        decodes = counter.calls
        self.assertGreater(decodes, 1)
        for number in range(1, decodes + 1):
            with self.subTest(decode=number):
                self.tearDown()
                self.setUp()
                planted = ValueError("synthetic internal decoder failure")
                shim = _CountingJson(planted, failing_at={number})
                report, error, opener, spies = self.recheck_run(after=lambda: setattr(shim, "armed", True),
                                                                patches=[(refresh.cpd_recheck, "json", shim)])
                self.assertEqual(len(opener.calls), 4)
                self.assertIn(error, (None, planted))  # the planted failure itself, or the gate's verdict
                saved = refresh.load_raw_state(self.db_path)
                self.assert_held(report, saved)
                self.assertEqual(saved["cpd"]["date_queue"], held["cpd"]["date_queue"])  # never emptied
                self.assertIn("2026-10-03", saved["cpd"]["date_queue_history"])  # nor its history

    # P2: a valid date is converted outside any handler.
    def test_p2_a_completed_verdict_and_a_recorded_date_are_decided_by_the_text(self):
        recheck = refresh.cpd_recheck

        def failing(value):
            raise ValueError("synthetic internal conversion failure")

        with mock.patch.object(recheck, "day_number", failing):
            self.assertTrue(recheck._is_completed_verdict("2026-09-29", {"status": recheck.STATUS_VERIFIED}))
            self.assertTrue(refresh._is_iso_date("2026-09-29"))
        for text in ("2026-02-30", "0000-01-01", "2026-13-01", "2026-1-05", " 2026-01-05", 20260105, None):
            with self.subTest(text=text):
                self.assertFalse(recheck.is_iso_date(text))
                self.assertFalse(recheck._is_completed_verdict(text, {"status": recheck.STATUS_VERIFIED}))
                self.assertFalse(refresh._is_iso_date(text))
        self.assertTrue(recheck.is_iso_date("2024-02-29"))
        self.assertFalse(recheck.is_iso_date("2026-02-29"))

    def test_p2_a_frontier_that_is_a_date_is_converted_with_nothing_caught(self):
        # The planner and ``resolve_recent`` used to read a failed conversion of a valid frontier as no frontier,
        # and planned no date past it; now the failure reaches the caller (the planning boundary).
        self._seed_cpd_coverage_run_at_boundary("2026-10-01")
        recheck = refresh.cpd_recheck
        real = recheck.day_number

        def failing_on_the_frontier(value):
            if value == "2026-10-01":
                raise ValueError("synthetic internal conversion failure")
            return real(value)

        conn = refresh._open_readonly_snapshot(self.db_path)
        try:
            self.assertTrue(refresh.plan_cpd_queue(conn, refresh._empty_state(), today=FIXED_TODAY)["selected_recent_dates"])
            with mock.patch.object(recheck, "day_number", failing_on_the_frontier):
                with self.assertRaises(ValueError):
                    refresh.plan_cpd_queue(conn, refresh._empty_state(), today=FIXED_TODAY)
                with self.assertRaises(ValueError):
                    recheck.resolve_recent(conn, today="2026-10-06")
        finally:
            conn.close()

    def test_p2_a_conversion_failure_after_the_recheck_never_drops_a_verified_date_under_a_success(self):
        recheck = refresh.cpd_recheck
        real = recheck.day_number
        state = {"armed": False, "calls": 0}

        def counting(value):
            if state["armed"]:
                state["calls"] += 1
                if state["calls"] == state.get("failing_at"):
                    raise state["error"]
            return real(value)

        control, error, _, _ = self.recheck_run(after=lambda: state.update(armed=True),
                                               patches=[(recheck, "day_number", counting)])
        self.assertIsNone(error)
        self.assertEqual(control["status"], "complete")
        verified = refresh.load_raw_state(self.db_path)["cpd"]["last_success_dates"]
        self.assertEqual(len(verified), 1)  # the one date read, verified
        conversions = state["calls"]
        self.assertGreater(conversions, 0)
        for number in sorted({1, 2, conversions}):
            with self.subTest(conversion=number):
                self.tearDown()
                self.setUp()
                planted = ValueError("synthetic internal conversion failure")
                state.update(armed=False, calls=0, failing_at=number, error=planted)
                report, error, _, _ = self.recheck_run(after=lambda: state.update(armed=True),
                                                       patches=[(recheck, "day_number", counting)])
                self.assertIn(error, (None, planted))
                saved = refresh.load_raw_state(self.db_path)
                self.assert_held(report, saved)
                self.assertEqual(saved["cpd"]["last_success_dates"], [])

    # P3: the counter conversions after the recheck.
    def test_p3_a_counter_conversion_that_fails_after_the_recheck_owes_maintenance_and_runs_it(self):
        real = refresh._counter_rise
        for error_type in (sqlite3.DatabaseError, ValueError, TypeError, KeyError, RecursionError):
            for number in (1, 2, 3):
                with self.subTest(error=error_type.__name__, call=number):
                    self.tearDown()
                    self.setUp()
                    planted = error_type("synthetic internal counter failure")
                    state = {"armed": False, "calls": 0}

                    def rise(value, start, _number=number, _planted=planted, _state=state):
                        if _state["armed"]:
                            _state["calls"] += 1
                            if _state["calls"] == _number:
                                raise _planted
                        return real(value, start)

                    report, error, opener, spies = self.recheck_run(
                        after=lambda _state=state: _state.update(armed=True), patches=[(refresh, "_counter_rise", rise)])
                    self.assertIs(error, planted)  # the original exception, unchanged
                    self.assertIsNone(report)
                    self.assertEqual(len(opener.calls), 4)
                    saved = refresh.load_raw_state(self.db_path)
                    self.assert_held(None, saved)
                    # Decided: the local maintenance still runs over the committed pages (its passing clears nothing).
                    self.assertEqual((spies["geocode"], spies["quality"]), (1, 1))
                    conn = sqlite3.connect(self.db_path)
                    try:
                        pages = conn.execute("SELECT pages_committed FROM import_runs WHERE query_signature LIKE "
                                             "'%recheck%' ORDER BY rowid").fetchall()
                    finally:
                        conn.close()
                    self.assertEqual([row[0] for row in pages], [1, 4])  # the earlier recheck's, then this run's four

    # S2: the invariant holds for what no handler foresaw, after the maintenance too.
    def test_s2_an_exception_from_the_outcome_after_the_maintenance_owes_it_and_latches(self):
        real = refresh._wall_utc_iso
        calls = []
        planted = OSError("synthetic clock failure at the success instant")

        def clock(fn=None):
            calls.append(fn)
            if len(calls) == 3:  # the last check, the attempt, then the success instant
                raise planted
            return real(fn)

        report, error, _, spies = self.recheck_run(patches=[(refresh, "_wall_utc_iso", clock)])
        self.assertIs(error, planted)
        self.assertEqual((spies["geocode"], spies["quality"]), (1, 1))
        self.assert_held(None, refresh.load_raw_state(self.db_path))

    def test_s2_an_interrupt_during_the_maintenance_owes_it_and_latches(self):
        planted = KeyboardInterrupt()

        def geocode(conn):
            raise planted

        options = dict(self.baseline_recheck_success())
        opener = options.pop("opener")()
        clock = orchestration_tests.FakeClock()
        with mock.patch.object(refresh, "geocode", geocode):
            with self.assertRaises(KeyboardInterrupt) as caught:
                self.live(opener=opener, now_fn=clock.now, sleep_fn=clock.sleep,
                          wall_now_fn=lambda: NOW + (clock.now() - 1000.0), **options)
        self.assertIs(caught.exception, planted)
        self.assert_held(None, refresh.load_raw_state(self.db_path))

    def test_s2_a_crime_bookkeeping_failure_after_the_collector_returned_owes_maintenance_and_latches(self):
        refresh.save_state_atomic(self.db_path, refresh._empty_state())
        real_import, real_save = refresh.import_crimes, refresh.save_state_atomic
        returned = {"value": False}
        planted = OSError("synthetic state write failure")

        def collect(*args, **kwargs):
            result = real_import(*args, **kwargs)
            returned["value"] = True
            return result

        def save(path, state):
            if returned["value"] and not returned.get("fired"):
                returned["fired"] = True
                raise planted
            return real_save(path, state)

        clock = orchestration_tests.FakeClock()
        with mock.patch.object(refresh, "import_crimes", collect), mock.patch.object(refresh, "save_state_atomic", save), \
                mock.patch.object(refresh, "geocode", wraps=refresh.geocode) as geocode:
            with self.assertRaises(OSError) as caught:
                self.live(sources="crimes", opener=orchestration_tests.FakeOpener(synthetic_crime_rows),
                          now_fn=clock.now, sleep_fn=clock.sleep, wall_now_fn=lambda: NOW + (clock.now() - 1000.0))
        self.assertIs(caught.exception, planted)
        self.assertEqual(geocode.call_count, 1)  # the committed page's centroids are restored all the same
        self.assert_held(None, refresh.load_raw_state(self.db_path), keys=("crimes",))

    def test_s2_a_caller_handling_an_exception_is_no_fault_in_flight(self):
        # ``sys.exc_info()`` names the caller's exception while it handles one; the refresh used to take that
        # for a fault of its own in flight and swallow a readback failure, recording a success over it.
        def inside_a_handler(run):
            try:
                raise LookupError("the caller's own, already handled")
            except LookupError:
                return run()

        report, error, _, _ = inside_a_handler(lambda: self.recheck_run())
        self.assertIsNone(error)
        self.assertEqual((report["status"], report["reason"]), ("complete", "refresh_complete"))  # healthy, as ever
        saved = refresh.load_raw_state(self.db_path)
        self.assertFalse(saved["maintenance_pending"])
        self.assertIsNone(saved["cpd"]["latched_fault"])
        self.tearDown()
        self.setUp()
        real_connect = refresh.connect
        readback = "SELECT source_id, query_signature, cursor, pages_committed"
        report, error, _, _ = inside_a_handler(lambda: self.recheck_run(patches=[(
            refresh, "connect", lambda *args, **kwargs: orchestration_tests.ReadbackReturns(
                real_connect(*args, **kwargs), sqlite3.DatabaseError("synthetic"), statement=readback))]))
        self.assertIsNone(error)
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        self.assert_held(report, refresh.load_raw_state(self.db_path))

    def test_s2_a_cursor_of_the_runs_own_row_that_is_not_json_is_no_reading_of_its_verdicts(self):
        real_connect = refresh.connect
        readback = "SELECT source_id, query_signature, cursor, pages_committed"
        for cursor in ("not json", "[]", '{"dates": '):
            with self.subTest(cursor=cursor):
                self.tearDown()
                self.setUp()
                report, error, _, _ = self.recheck_run(patches=[(
                    refresh, "connect", lambda *args, _cursor=cursor, **kwargs: orchestration_tests.ReadbackReturns(
                        real_connect(*args, **kwargs), lambda real: dict(real, cursor=_cursor), statement=readback))])
                self.assertIsNone(error)
                self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
                self.assert_held(report, refresh.load_raw_state(self.db_path))

    def test_s2_a_re_plan_that_finds_no_coverage_run_never_empties_the_queue(self):
        recheck = refresh.cpd_recheck
        real = recheck.coverage_run
        state = {"armed": False}

        def coverage(conn, run_id=None):
            if state["armed"]:
                raise recheck.NoCoverageRun("synthetic: the coverage run is gone from the re-plan")
            return real(conn, run_id)

        report, error, _, _ = self.recheck_run(after=lambda: state.update(armed=True),
                                               patches=[(recheck, "coverage_run", coverage)])
        self.assertIsNone(error)
        self.assertEqual((report["status"], report["reason"]), ("failed", "ledger_damaged"))
        saved = refresh.load_raw_state(self.db_path)
        self.assert_held(report, saved)
        self.assertTrue(saved["cpd"]["date_queue"])
        self.assertIn("2026-10-03", saved["cpd"]["date_queue_history"])


# Every except clause in ``recheck.py``, broad and narrow, in source order: (enclosing function, what it catches).
# The bookkeeping readers decide malformed text by its shape first; every other handler is the collector's
# handling of the source's own outcomes (a request that failed, a page that will not render, the budget, a
# stop), or records the outcome in the ledger and re-raises.
RECHECK_HANDLERS = (
    ("_json_object", "UnicodeDecodeError"),                  # bytes that are not text
    ("_json_object", "(json.JSONDecodeError, _OversizedInteger)"),  # the decoder's verdict on the text
    ("read_page", "(RequestFailed, cpd.TransientSourceFault)"),  # a page the source will not serve
    ("locate", "UnreadablePage"),                            # an unreadable probe page, absorbed or re-raised
    ("read_date", "BudgetExceeded"),
    ("read_date", "UnreadablePage"),
    ("read_date", "RequestFailed"),
    ("read_date", "BudgetExceeded"),
    ("_read_date", "_StopRequested"),
    ("_read_date", "_StopRequested"),
    ("recheck", "cpd.TransientSourceFault"),                 # records the outcome and re-raises
    ("recheck", "ParseError"),
    ("recheck", "AccessDenied"),
    ("recheck", "KeyboardInterrupt"),
)


class RecheckHandlerInventoryTests(unittest.TestCase):
    """The inventory above is every handler ``recheck.py`` has, and the date and JSON readers keep to their rule."""

    def handlers(self):
        tree = ast.parse(inspect.getsource(refresh.cpd_recheck))
        found = []

        def visit(node, name):
            for child in ast.iter_child_nodes(node):
                inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else name
                if isinstance(child, ast.ExceptHandler):
                    found.append((child.lineno, name, child.type))
                visit(child, inner)

        visit(tree, "<module>")
        return sorted(found, key=lambda item: item[0])

    def test_every_except_clause_is_in_the_inventory(self):
        found = self.handlers()
        self.assertEqual([name for _, name, _ in found], [name for name, _ in RECHECK_HANDLERS])
        if hasattr(ast, "unparse"):
            self.assertEqual([ast.unparse(kind) for _, _, kind in found], [kind for _, kind in RECHECK_HANDLERS])
        self.assertFalse([line for line, _, kind in found if kind is None], "a bare except")

    def test_no_date_or_instant_reader_converts_inside_a_handler(self):
        tree = ast.parse(inspect.getsource(refresh.cpd_recheck))
        functions = {top.name: top for top in tree.body if isinstance(top, ast.FunctionDef)}
        for name in ("_is_completed_verdict", "is_iso_date", "resolve_recent", "_is_stored_instant", "_recheck_records",
                     "settled_dates", "unverified_attempts", "coverage_run", "load_run", "is_recheck_run"):
            self.assertFalse([node for node in ast.walk(functions[name]) if isinstance(node, ast.ExceptHandler)], name)


def _injection_test(name):
    def test(self):
        runs, problems = self.run_baseline(name)
        print("injection {}: runs={} problems={}".format(name, runs, len(problems)), file=sys.stderr)
        log = os.environ.get("CVA_INJECTION_LOG")
        if log:
            with open(log, "a") as handle:
                handle.write("== {} runs={} problems={}\n".format(name, runs, len(problems)))
                handle.writelines(text + "\n" for text in problems)
        self.assertGreater(runs, 40, name)
        self.assertEqual(problems, [], "\n".join(problems[:25]) + "\n{} problems in {} runs".format(len(problems), runs))

    return test


for _name in InjectionCase.BASELINES:
    setattr(InjectionCase, "test_every_helper_failure_in_" + _name, _injection_test(_name))


if __name__ == "__main__":
    unittest.main()
