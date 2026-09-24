"""The traversal driver's stop/retry/continue policy, without a network or a subprocess.

The driver supervised a multi-day live run; the behaviours pinned here are the ones incidents
during that run produced - strikes that reset on progress, an unparseable page retried before
it is believed, a geocode pass keyed on progress rather than on a clean exit. Every effect is
injected: the chunk runner, the state reader, the sleeper and both clocks. Nothing here opens
a socket, and the fabricated run states carry counts and dates only.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ingestion import CPD_SOURCE_ID
from ingestion.db import connect, utcnow
from ingestion.traverse import (
    ACTION_ABANDON,
    ACTION_COMPLETE,
    ACTION_CONTINUE,
    ACTION_FATAL,
    ACTION_PAUSE,
    ACTION_SCHEMA_CHANGED,
    FATAL_EXITS,
    MAX_BACKOFF,
    MAX_CONSECUTIVE_FAILURES,
    SCHEMA_FAULT_BACKOFF,
    SCHEMA_FAULT_LIMIT,
    Options,
    Strikes,
    chunk_argv,
    decide,
    env_chunk_pages,
    env_delay,
    env_max_chunks,
    run_state,
    traverse,
)

# Strings a log line must never contain. They are invented, and they stand in for the source
# fields the driver deliberately never reads.
PRIVATE_STRINGS = ("SYNTHVIN00000000001", "TESTPLATE1", "EXAMPLE AVE")


def state(page, status="running", **overrides):
    """A fabricated run state in the shape `run_state` returns."""
    fields = {
        "run_id": "synthetic-run",
        "status": status,
        "reason": None,
        "pages_committed": page,
        "rows_seen": page * 20,
        "committed_page": page,
        "frontier_date": "2024-04-09",
        "last_page_rows": 20,
        "last_page_dated_rows": 20,
        "repeats": 12,
        "already_held": 3,
        "cpd_rows": page * 20,
        "oldest": "1991-08-29",
        "newest": "2026-09-20",
    }
    fields.update(overrides)
    return fields


class FakeProcess:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class FakeRunner:
    """Answers chunk invocations from a queue; geocode passes always succeed unless told not."""

    def __init__(self, chunks, geocode=None):
        self.chunks = list(chunks)
        self.geocode = geocode or FakeProcess(0)
        self.calls = []

    def __call__(self, argv):
        self.calls.append(argv)
        if "geocode" in argv:
            return self.geocode
        if not self.chunks:
            # A driver that should have stopped and did not must fail the test, not spin.
            raise AssertionError("the driver ran more chunks than this test prepared")
        return self.chunks.pop(0)

    @property
    def chunk_calls(self):
        return [argv for argv in self.calls if "geocode" not in argv]

    @property
    def geocode_calls(self):
        return [argv for argv in self.calls if "geocode" in argv]


class StopAfter:
    """The CLI's interrupt flag: false until the operator's signal lands, true from then on."""

    def __init__(self, checks_before_the_signal):
        self.remaining = checks_before_the_signal

    def __call__(self):
        if self.remaining <= 0:
            return True
        self.remaining -= 1
        return False


class DecisionTests(unittest.TestCase):
    """The policy on its own: previous page, new state, exit code, strikes, options."""

    def setUp(self):
        self.options = Options(db="ignored.sqlite")

    def test_a_clean_advancing_chunk_continues_and_clears_every_strike(self):
        decision = decide(500, state(1000), 0, Strikes(failures=5, schema_faults=2), self.options)
        self.assertEqual(decision.action, ACTION_CONTINUE)
        self.assertEqual(decision.strikes, Strikes(0, 0))
        self.assertTrue(decision.advanced)
        self.assertTrue(decision.geocode)

    def test_a_failure_that_still_collected_pages_counts_as_one_strike_only(self):
        # Overnight 2026-09-21: three strikes at one page across ten hours of wall clock, with
        # the source answering normally the whole time. Progress must clear the count.
        decision = decide(500, state(700), 5, Strikes(failures=7), self.options)
        self.assertEqual(decision.action, ACTION_CONTINUE)
        self.assertEqual(decision.strikes.failures, 1)
        self.assertEqual(decision.sleep_seconds, 60)

    def test_failures_without_progress_accumulate_until_the_run_is_abandoned(self):
        strikes = Strikes()
        decisions = []
        for _ in range(MAX_CONSECUTIVE_FAILURES):
            decision = decide(500, state(500), 5, strikes, self.options)
            strikes = decision.strikes
            decisions.append(decision)
        self.assertTrue(all(item.action == ACTION_CONTINUE for item in decisions[:-1]))
        self.assertEqual(decisions[-1].action, ACTION_ABANDON)
        self.assertEqual(decisions[-1].exit_code, 1)
        self.assertEqual(decisions[-1].strikes.failures, MAX_CONSECUTIVE_FAILURES)

    def test_the_transient_backoff_grows_linearly_and_is_capped(self):
        strikes = Strikes()
        waits = []
        for _ in range(MAX_CONSECUTIVE_FAILURES - 1):
            decision = decide(500, state(500), 5, strikes, self.options)
            strikes = decision.strikes
            waits.append(decision.sleep_seconds)
        self.assertEqual(waits[:3], [60, 120, 180])
        self.assertEqual(max(waits), MAX_BACKOFF)

    def test_the_permanent_exits_stop_at_once(self):
        self.assertEqual(FATAL_EXITS, {2, 4, 6})
        for code in sorted(FATAL_EXITS):
            decision = decide(500, state(500), code, Strikes(), self.options)
            self.assertEqual(decision.action, ACTION_FATAL)
            self.assertEqual(decision.exit_code, code)
            self.assertFalse(decision.geocode)
            self.assertIn("FATAL exit {}".format(code), decision.message)

    def test_an_unparseable_page_is_retried_before_it_is_believed(self):
        strikes = Strikes()
        actions = []
        for _ in range(SCHEMA_FAULT_LIMIT):
            decision = decide(500, state(500), 3, strikes, self.options)
            strikes = decision.strikes
            actions.append(decision.action)
        self.assertEqual(
            actions, [ACTION_CONTINUE] * (SCHEMA_FAULT_LIMIT - 1) + [ACTION_SCHEMA_CHANGED]
        )
        self.assertEqual(decision.exit_code, 3)

    def test_an_unparseable_page_waits_between_attempts_and_never_geocodes(self):
        decision = decide(500, state(500), 3, Strikes(), self.options)
        self.assertEqual(decision.sleep_seconds, SCHEMA_FAULT_BACKOFF)
        self.assertFalse(decision.geocode)

    def test_progress_resets_the_schema_fault_count(self):
        decision = decide(500, state(900), 3, Strikes(schema_faults=3), self.options)
        self.assertEqual(decision.action, ACTION_CONTINUE)
        self.assertEqual(decision.strikes.schema_faults, 1)

    def test_a_completed_run_stops_the_driver(self):
        decision = decide(500, state(600, status="complete"), 0, Strikes(), self.options)
        self.assertEqual(decision.action, ACTION_COMPLETE)
        self.assertEqual(decision.exit_code, 0)
        self.assertIn("TRAVERSAL COMPLETE", decision.message)

    def test_a_chunk_that_could_not_run_is_never_announced_as_a_finished_traversal(self):
        # A completed pass of this scope stays in the database. Re-running it while the live
        # traversal holds the lock collects nothing and exits 6, which is a decision for the
        # operator, not a traversal that just finished.
        finished = state(2884, status="complete", reason="traversal_complete")
        for code in sorted(FATAL_EXITS):
            decision = decide(2884, finished, code, Strikes(), self.options)
            self.assertEqual(decision.action, ACTION_FATAL)
            self.assertEqual(decision.exit_code, code)
        unparseable = decide(2884, finished, 3, Strikes(), self.options)
        self.assertEqual(unparseable.action, ACTION_CONTINUE)
        self.assertEqual(unparseable.strikes.schema_faults, 1)

    def test_a_chunk_that_collected_nothing_is_not_geocoded(self):
        self.assertFalse(decide(500, state(500), 0, Strikes(), self.options).geocode)
        self.assertFalse(decide(500, None, 5, Strikes(), self.options).geocode)

    def test_the_first_chunk_of_a_new_run_counts_as_progress(self):
        self.assertTrue(decide(None, state(1), 0, Strikes(), self.options).advanced)


class DatedBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.options = Options(db="ignored.sqlite")
        self.boundary = state(12126, last_page_rows=20, last_page_dated_rows=0)

    def test_the_traversal_pauses_where_the_source_stops_dating_its_rows(self):
        decision = decide(12125, self.boundary, 0, Strikes(), self.options)
        self.assertEqual(decision.action, ACTION_PAUSE)
        self.assertEqual(decision.exit_code, 0)
        self.assertIn("DATED BOUNDARY REACHED at page 12126", decision.message)
        self.assertIn("--continue-undated", decision.message)
        # The pages it did collect are still put on the map before it stops.
        self.assertTrue(decision.geocode)

    def test_the_operator_can_ask_for_the_undated_tail(self):
        options = Options(db="ignored.sqlite", continue_undated=True)
        self.assertEqual(
            decide(12125, self.boundary, 0, Strikes(), options).action, ACTION_CONTINUE
        )

    def test_a_descending_run_never_pauses_at_the_boundary(self):
        options = Options(db="ignored.sqlite", sortdir="DESC")
        self.assertEqual(
            decide(12125, self.boundary, 0, Strikes(), options).action, ACTION_CONTINUE
        )

    def test_a_page_with_some_dated_rows_is_not_the_boundary(self):
        mixed = state(12126, last_page_rows=20, last_page_dated_rows=1)
        self.assertEqual(decide(12125, mixed, 0, Strikes(), self.options).action, ACTION_CONTINUE)

    def test_a_cursor_written_before_these_keys_existed_never_pauses(self):
        legacy = state(3472, last_page_rows=None, last_page_dated_rows=None)
        self.assertEqual(decide(3471, legacy, 0, Strikes(), self.options).action, ACTION_CONTINUE)

    def test_an_empty_page_is_not_the_boundary(self):
        # No rows at all is the end of the traversal, which the run status reports instead.
        empty = state(12126, last_page_rows=0, last_page_dated_rows=0)
        self.assertEqual(decide(12125, empty, 0, Strikes(), self.options).action, ACTION_CONTINUE)


class LoopTests(unittest.TestCase):
    """The thin loop around the policy, with every effect injected."""

    def setUp(self):
        self.options = Options(db="/tmp/does-not-exist.sqlite")
        self.logged = []
        self.slept = []
        self.ticks = iter(range(0, 100000, 5))

    def drive(self, runner, states, **kwargs):
        queue = list(states)

        def read_state(options):
            if not queue:
                raise AssertionError("the driver read more states than this test prepared")
            return queue.pop(0)

        return traverse(
            kwargs.pop("options", self.options),
            runner=runner,
            read_state=read_state,
            sleeper=self.slept.append,
            monotonic=lambda: next(self.ticks),
            wall_clock=lambda: 1_700_000_000.0,
            logger=self.logged.append,
            **kwargs
        )

    def test_a_traversal_that_completes_stops_with_a_zero_exit(self):
        runner = FakeRunner([FakeProcess(0), FakeProcess(0)])
        code = self.drive(runner, [state(0), state(500), state(1000, status="complete")])
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.chunk_calls), 2)
        self.assertIn("TRAVERSAL COMPLETE", self.logged[-1])

    def test_the_geocode_pass_runs_after_a_chunk_that_advanced_and_not_otherwise(self):
        runner = FakeRunner([FakeProcess(5), FakeProcess(0), FakeProcess(0)])
        self.drive(
            runner,
            [state(500), state(500), state(900), state(1200, status="complete")],
        )
        # The first chunk stalled at the same page and the last one ended the traversal;
        # only the middle chunk, which collected pages, is geocoded.
        self.assertEqual(len(runner.geocode_calls), 1)
        self.assertEqual(self.slept, [60])

    def test_a_held_lock_stops_immediately_without_a_geocode_pass(self):
        runner = FakeRunner([FakeProcess(6, stderr="another collector is already running")])
        code = self.drive(runner, [state(500), state(500)])
        self.assertEqual(code, 6)
        self.assertEqual(runner.geocode_calls, [])
        self.assertEqual(self.slept, [])

    def test_the_chunk_limit_stops_the_driver(self):
        options = Options(db=self.options.db, max_chunks=2)
        runner = FakeRunner([FakeProcess(0), FakeProcess(0), FakeProcess(0)])
        code = self.drive(
            runner, [state(0), state(500), state(1000), state(1500)], options=options
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.chunk_calls), 2)

    def test_the_boundary_pause_ends_the_driver_cleanly(self):
        runner = FakeRunner([FakeProcess(0)])
        code = self.drive(
            runner,
            [state(12000), state(12126, last_page_rows=20, last_page_dated_rows=0)],
        )
        self.assertEqual(code, 0)
        self.assertIn("DATED BOUNDARY REACHED", self.logged[-1])

    def test_the_progress_line_reports_the_frontier_and_the_repeat_counters(self):
        runner = FakeRunner([FakeProcess(0)])
        self.drive(runner, [state(500), state(1000, status="complete")])
        progress = self.logged[0]
        self.assertIn("chunk 1 exit=0 page=1000 rows=20000", progress)
        self.assertIn("frontier=2024-04-09", progress)
        self.assertIn("repeats=12 already_held=3", progress)
        self.assertIn("awake", progress)
        self.assertIn("wall", progress)

    def test_no_log_line_can_carry_a_record_field(self):
        # A chunk's own output is only ever echoed on a fatal or abandoned stop, where it is
        # the collector's sanitized message. A normal chunk's output is never printed, even
        # when the process writes rows to stdout.
        noisy = "SYNTHVIN00000000001 TESTPLATE1 22005 N EXAMPLE AVE"
        runner = FakeRunner([FakeProcess(0, stdout=noisy), FakeProcess(0, stdout=noisy)])
        self.drive(runner, [state(500), state(1000), state(1500, status="complete")])
        blob = " ".join(self.logged)
        for private in PRIVATE_STRINGS:
            self.assertNotIn(private, blob)

    def test_a_stop_request_starts_no_further_chunk(self):
        # The signal reaches the collector chunk, which finishes its page and exits 0 as an
        # honest partial run. Without reading the flag the driver took that for a clean chunk
        # and launched the next one, so stopping needed a second signal that killed a
        # collector mid-page.
        runner = FakeRunner([FakeProcess(0)])
        code = self.drive(runner, [state(500), state(1000)], should_stop=StopAfter(1))
        self.assertEqual(code, 130)
        self.assertEqual(len(runner.chunk_calls), 1)
        self.assertEqual(self.logged[-1], "stop requested, not starting another chunk")

    def test_a_stop_request_is_not_left_waiting_out_a_backoff(self):
        runner = FakeRunner([FakeProcess(5)])
        code = self.drive(runner, [state(500), state(500)], should_stop=StopAfter(1))
        self.assertEqual(code, 130)
        self.assertEqual(self.slept, [])

    def test_a_refresh_is_asked_of_the_first_chunk_only(self):
        options = Options(db=self.options.db, record_type="TOW", sortdir="DESC", refresh=True)
        runner = FakeRunner([FakeProcess(0), FakeProcess(0)])
        self.drive(
            runner,
            [state(0), state(500), state(1000, status="complete")],
            options=options,
        )
        # The pass starts at page 1; the chunks after it resume the run that one began.
        self.assertIn("--refresh", runner.chunk_calls[0])
        self.assertNotIn("--refresh", runner.chunk_calls[1])

    def test_the_chunk_command_passes_the_resolved_settings_through(self):
        options = Options(
            db="/tmp/atlas.sqlite", record_type="TOW", sortdir="DESC", chunk_pages=250,
            delay=3.5, timeout=90.0, retries=3,
        )
        argv = chunk_argv(options)
        self.assertEqual(argv[1:6], ["-B", "-s", "-m", "ingestion", "cpd"])
        self.assertEqual(argv[argv.index("--db") + 1], "/tmp/atlas.sqlite")
        self.assertEqual(argv[argv.index("--type") + 1], "TOW")
        self.assertEqual(argv[argv.index("--sortdir") + 1], "DESC")
        self.assertEqual(argv[argv.index("--max-pages") + 1], "250")
        self.assertNotIn("--refresh", argv)  # never restarts a traversal unasked
        self.assertNotIn("--all-pages", argv)  # chunks stay bounded
        self.assertIn("--refresh", chunk_argv(options, refresh=True))

    def test_a_blank_traversal_asks_for_no_record_type(self):
        self.assertNotIn("--type", chunk_argv(Options(db="/tmp/atlas.sqlite")))


class EnvironmentOverrideTests(unittest.TestCase):
    """The variables the standalone driver honoured still work, alongside the new flags."""

    def test_the_crawl_variables_override_the_defaults(self):
        with mock.patch.dict(
            os.environ,
            {"CRAWL_CHUNK_PAGES": "50", "CRAWL_DELAY": "4.5", "CRAWL_MAX_CHUNKS": "3"},
        ):
            self.assertEqual(env_chunk_pages(), 50)
            self.assertEqual(env_delay(), 4.5)
            self.assertEqual(env_max_chunks(), 3)

    def test_unset_or_blank_variables_keep_the_defaults(self):
        with mock.patch.dict(os.environ, {"CRAWL_CHUNK_PAGES": "", "CRAWL_DELAY": "  "}):
            self.assertEqual(env_chunk_pages(), 500)
            self.assertEqual(env_delay(), 2.0)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(env_chunk_pages(), 500)
            self.assertEqual(env_max_chunks(), 0)

    def test_an_unreadable_variable_is_refused_rather_than_guessed(self):
        with mock.patch.dict(os.environ, {"CRAWL_CHUNK_PAGES": "lots"}):
            with self.assertRaises(SystemExit):
                env_chunk_pages()


class RunStateTests(unittest.TestCase):
    """Reading back the right run: this driver's scope and direction, nothing else."""

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.path = os.path.join(self.directory, "vehicles.sqlite")
        self.conn = connect(self.path)

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def add_run(self, run_id, started_at, status, record_type, sortdir, cursor=None, signature=None):
        if signature is None:
            signature = json.dumps(
                {
                    "source": CPD_SOURCE_ID,
                    "record_type": record_type,
                    "sort": "TOW_DATE",
                    "sortdir": sortdir,
                    "page_size": 20,
                }
            )
        self.conn.execute(
            "INSERT INTO import_runs (id, source_id, status, started_at, heartbeat_at, "
            "query_signature, cursor) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run_id, CPD_SOURCE_ID, status, started_at, utcnow(), signature,
             json.dumps(cursor) if cursor else None),
        )

    def test_a_finished_typed_pass_is_never_read_as_the_traversal_finishing(self):
        self.add_run("blank", "2026-09-21T16:46:43Z", "running", "", "ASC", {"committed_page": 3472})
        self.add_run("tow", "2026-09-24T09:00:00Z", "complete", "TOW", "DESC", {"committed_page": 2})
        broad = run_state(self.path, "", "ASC")
        self.assertEqual(broad["run_id"], "blank")
        self.assertEqual(broad["status"], "running")
        self.assertEqual(broad["committed_page"], 3472)
        typed = run_state(self.path, "TOW", "DESC")
        self.assertEqual(typed["status"], "complete")

    def test_the_other_sort_direction_is_a_different_traversal(self):
        self.add_run("desc", "2026-09-24T09:00:00Z", "complete", "", "DESC", {"committed_page": 9})
        self.assertIsNone(run_state(self.path, "", "ASC"))
        self.assertEqual(run_state(self.path, "", "DESC")["run_id"], "desc")

    def test_the_newest_run_of_this_scope_wins(self):
        self.add_run("older", "2026-09-20T00:00:00Z", "partial", "", "ASC", {"committed_page": 1})
        self.add_run("newer", "2026-09-22T00:00:00Z", "running", "", "ASC", {"committed_page": 40})
        self.assertEqual(run_state(self.path, "", "ASC")["run_id"], "newer")

    def test_the_new_cursor_fields_are_read_back_for_the_progress_line(self):
        self.add_run(
            "blank", "2026-09-21T16:46:43Z", "running", "", "ASC",
            {
                "committed_page": 3472, "frontier_date": "2024-04-09", "last_page_rows": 20,
                "last_page_dated_rows": 20, "repeats": 118, "already_held": 9,
                "counted_from_page": 1,
            },
        )
        read = run_state(self.path, "", "ASC")
        self.assertEqual(read["frontier_date"], "2024-04-09")
        self.assertEqual(read["repeats"], 118)
        self.assertEqual(read["already_held"], 9)
        self.assertEqual(read["last_page_dated_rows"], 20)

    def test_a_legacy_cursor_reads_back_with_the_new_fields_absent(self):
        self.add_run("blank", "2026-09-21T16:46:43Z", "running", "", "ASC", {"committed_page": 3472})
        read = run_state(self.path, "", "ASC")
        self.assertEqual(read["committed_page"], 3472)
        self.assertIsNone(read["frontier_date"])
        self.assertIsNone(read["last_page_rows"])

    def test_a_run_whose_signature_cannot_be_read_is_passed_over(self):
        self.add_run(
            "unreadable", "2026-09-24T09:00:00Z", "complete", "", "ASC",
            {"committed_page": 1}, signature="{not json",
        )
        self.add_run("blank", "2026-09-21T16:46:43Z", "running", "", "ASC", {"committed_page": 3472})
        # It is not claimed as this traversal's run; the collector fails visibly on it instead.
        self.assertEqual(run_state(self.path, "", "ASC")["run_id"], "blank")

    def test_no_matching_run_reads_as_no_state(self):
        self.assertIsNone(run_state(self.path, "", "ASC"))

    def test_a_database_that_does_not_exist_yet_reads_as_no_state(self):
        self.assertIsNone(run_state(os.path.join(self.directory, "absent.sqlite"), "", "ASC"))


if __name__ == "__main__":
    unittest.main()
