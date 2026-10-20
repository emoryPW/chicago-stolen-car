"""Synthetic tests for scripts/cpd_scheduler.py.

Everything is mocked or sandboxed: launchctl is a recording fake, the home directory and the
database live in temporary directories, the "ingestion" child is a tiny Python one-liner, and no
source, real LaunchAgents folder, real database or real scheduler is ever touched.
"""

from __future__ import annotations

import json
import os
import plistlib
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from typing import Any, List, Optional

import scripts.cpd_scheduler as sched
from scripts.cpd_scheduler import (
    CancelFlag,
    Config,
    PowerReading,
    SchedulerError,
)

AC_OPEN = PowerReading(ac=True, lid_open=True)
BATTERY = PowerReading(ac=False, lid_open=True)
CLOSED = PowerReading(ac=True, lid_open=False)
UNKNOWN = PowerReading(ac=None, lid_open=None)

FAST = {"power_poll_seconds": 0.05, "tick_seconds": 0.05, "grace_seconds": 1.0}


def _completed(code: int = 0, out: str = "", err: str = "") -> "subprocess.CompletedProcess[str]":
    return subprocess.CompletedProcess([], code, out, err)


class FakeLaunchctl:
    def __init__(self, bootstrap_code: int = 0, codes: Optional[dict] = None, on_call: Any = None) -> None:
        self.calls: List[List[str]] = []
        self.codes = dict(codes or {})
        if bootstrap_code:
            self.codes["bootstrap"] = bootstrap_code
        self.on_call = on_call

    def __call__(self, argv: List[str], **_kwargs: Any) -> "subprocess.CompletedProcess[str]":
        self.calls.append(list(argv))
        if self.on_call:
            self.on_call(argv)
        code = self.codes.get(argv[1], 0)
        return _completed(code, "", "boom" if code else "")


def _read(path: str, mode: str = "r") -> Any:
    with open(path, mode) as handle:
        return handle.read()


def _child_script(body: str) -> List[str]:
    return [sys.executable, "-c", body]


class TempEnv(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.data = os.path.join(self.root, "data")
        os.mkdir(self.data)
        self.db = os.path.join(self.data, "vehicles.sqlite")
        with open(self.db, "wb") as handle:
            handle.write(b"synthetic-not-a-real-database")
        self.home = os.path.join(self.root, "home")
        os.mkdir(self.home)
        self.config = Config(db=self.db)

    def db_snapshot(self) -> Any:
        return (sorted(os.listdir(self.data)), _read(self.db, "rb"), os.stat(self.db).st_mtime_ns)

    def state_dir(self) -> str:
        return sched.state_dir_for(self.db)

    def status(self) -> Optional[dict]:
        return sched.read_status(self.state_dir())

    def go(self, reading: PowerReading, body: Optional[str], **kwargs: Any) -> int:
        out: List[str] = []
        self.output = out
        return sched.run_once(
            self.config,
            measure=lambda: reading,
            command=_child_script(body) if body is not None else None,
            install_signal_handlers=False,
            caffeinate_path=None,
            supervise_kwargs=dict(FAST),
            out=out.append,
            **kwargs,
        )


class PowerGateTests(unittest.TestCase):
    def runner(self, batt: Any, lid: Any):
        def run(argv: List[str], **_k: Any) -> "subprocess.CompletedProcess[str]":
            value = batt if argv[0] == sched.PMSET else lid
            if isinstance(value, Exception):
                raise value
            if value is None:
                return _completed(1)
            return _completed(0, value)

        return run

    AC = "Now drawing from 'AC Power'\n -InternalBattery-0\t80%; charging\n"
    BAT = "Now drawing from 'Battery Power'\n -InternalBattery-0\t36%; discharging\n"
    OPEN = '    "AppleClamshellState" = No\n'
    SHUT = '    "AppleClamshellState" = Yes\n'

    def test_ac_and_open_lid_passes(self) -> None:
        reading = sched.measure_power(self.runner(self.AC, self.OPEN), platform="darwin")
        self.assertTrue(reading.ok)
        self.assertEqual(reading.describe(), {"power": "ac", "lid": "open"})

    def test_battery_closed_and_unknown_all_fail_closed(self) -> None:
        cases = [
            (self.BAT, self.OPEN, "battery"),
            (self.AC, self.SHUT, "lid_closed"),
            (None, self.OPEN, "unknown"),
            (self.AC, None, "unknown"),
            ("garbled output", self.OPEN, "unknown"),
            (self.AC, "no clamshell key on a desktop", "unknown"),
            (OSError("no pmset"), self.OPEN, "unknown"),
            (subprocess.TimeoutExpired("pmset", 1), self.OPEN, "unknown"),
            ("Now drawing from 'UPS Power'", self.OPEN, "battery"),
        ]
        for batt, lid, verdict in cases:
            reading = sched.measure_power(self.runner(batt, lid), platform="darwin")
            self.assertFalse(reading.ok, (batt, lid))
            self.assertEqual(reading.verdict, verdict, (batt, lid))

    def test_non_macos_is_unknown_without_running_anything(self) -> None:
        def boom(*_a: Any, **_k: Any) -> None:
            raise AssertionError("must not run tools off macOS")

        reading = sched.measure_power(boom, platform="linux")
        self.assertEqual((reading.ac, reading.lid_open), (None, None))
        self.assertFalse(reading.ok)


class CommandAndPlistTests(unittest.TestCase):
    def test_child_command_is_the_fixed_cpd_refresh_without_force(self) -> None:
        config = Config(db="/abs/data/vehicles.sqlite")
        argv = sched.build_child_command(config, python="/abs/python3")
        self.assertEqual(
            argv,
            [
                "/abs/python3", "-B", "-s", "-m", "ingestion", "refresh",
                "--db", "/abs/data/vehicles.sqlite",
                "--sources", "cpd",
                "--cpd-mode", "incremental",
                "--interval-days", "1",
                "--max-dates", "5",
                "--max-requests", "252",
                "--max-seconds", "3780",
            ],
        )
        for forbidden in ("--force", "--reset", "--refresh", "--all-pages", "--dry-run", "both", "crimes"):
            self.assertNotIn(forbidden, argv)

    def test_config_is_validated(self) -> None:
        ok = sched.validate_config("x.sqlite", 3, 60, 252, 3780)
        self.assertEqual(ok.interval_days, 3)
        self.assertTrue(os.path.isabs(ok.db))
        for args in [(2, 5, 252, 3780), (0, 5, 252, 3780), (1, 0, 252, 3780), (1, 61, 252, 3780),
                     (1, 5, 253, 3780), (1, 5, 0, 3780), (1, 5, 252, 3781), (1, 5, 252, 0)]:
            with self.assertRaises(SchedulerError, msg=str(args)):
                sched.validate_config("x.sqlite", *args)

    def test_active_deadline_stays_inside_the_4200_second_envelope(self) -> None:
        self.assertEqual(Config(db="/d").active_seconds, 4080.0)
        self.assertEqual(Config(db="/d", max_seconds=600).active_seconds, 900.0)
        self.assertEqual(sched.ENVELOPE_CEILING_SECONDS, 4200)
        self.assertLessEqual(Config(db="/d").active_seconds + sched.GRACE_SECONDS, 4200)

    def test_plist_is_shell_free_absolute_and_not_keep_alive(self) -> None:
        config = Config(db="/abs/data/vehicles.sqlite")
        plist = sched.build_plist(config, python="/abs/python3")
        self.assertEqual(plist["Label"], "local.chicago-vehicle-atlas.cpd-refresh")
        args = plist["ProgramArguments"]
        self.assertEqual(args[0], "/abs/python3")
        self.assertEqual(args[1:3], ["-B", "-s"])
        self.assertTrue(os.path.isabs(args[3]) and args[3].endswith("scripts/cpd_scheduler.py"))
        self.assertEqual(args[4:7], ["run", "--db", "/abs/data/vehicles.sqlite"])
        for arg in args:
            self.assertNotIn(arg, ("sh", "bash", "zsh", "-c", "/bin/sh", "/bin/bash"))
        self.assertTrue(os.path.isabs(plist["WorkingDirectory"]))
        self.assertTrue(os.path.isfile(os.path.join(plist["WorkingDirectory"], "ingestion", "__main__.py")))
        self.assertIs(plist["RunAtLoad"], True)
        self.assertEqual(plist["StartInterval"], 900)
        self.assertNotIn("KeepAlive", plist)
        self.assertNotIn("EnvironmentVariables", plist)
        # round-trips through the real plist serializer
        self.assertEqual(plistlib.loads(plistlib.dumps(plist))["StartInterval"], 900)


class InstallUninstallTests(TempEnv):
    def test_install_writes_owned_plist_and_bootstraps_exact_domain(self) -> None:
        launchctl = FakeLaunchctl()
        lines: List[str] = []
        sched.install(self.config, runner=launchctl, home=self.home, out=lines.append)
        path = sched.plist_path(self.home)
        self.assertTrue(path.startswith(os.path.join(self.home, "Library", "LaunchAgents")))
        with open(path, "rb") as handle:
            data = plistlib.load(handle)
        self.assertTrue(sched.plist_is_ours(data))
        self.assertEqual(launchctl.calls, [[sched.LAUNCHCTL, "bootstrap", "gui/{}".format(os.getuid()), path]])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o644)
        self.assertTrue(any("logged in" in line for line in lines))
        # the private state directory exists beside the database, mode 0700
        self.assertEqual(stat.S_IMODE(os.stat(self.state_dir()).st_mode), 0o700)

    def test_install_refuses_missing_database_and_creates_nothing(self) -> None:
        os.unlink(self.db)
        launchctl = FakeLaunchctl()
        with self.assertRaises(SchedulerError):
            sched.install(self.config, runner=launchctl, home=self.home, out=lambda _l: None)
        self.assertEqual(launchctl.calls, [])
        self.assertFalse(os.path.exists(sched.plist_path(self.home)))

    def test_install_never_overwrites_an_unrelated_job(self) -> None:
        path = sched.plist_path(self.home)
        os.makedirs(os.path.dirname(path))
        for other in (
            {"Label": "com.example.other", "ProgramArguments": ["/bin/true"]},
            {"Label": sched.LABEL, "ProgramArguments": ["/usr/bin/true"]},
            {"Label": sched.LABEL, "ProgramArguments": ["/p", "-B", "-s", "/elsewhere/cpd_scheduler.py", "run"]},
        ):
            with open(path, "wb") as handle:
                plistlib.dump(other, handle)
            before = _read(path, "rb")
            launchctl = FakeLaunchctl()
            with self.assertRaises(SchedulerError):
                sched.install(self.config, runner=launchctl, home=self.home, out=lambda _l: None)
            self.assertEqual(launchctl.calls, [])
            self.assertEqual(_read(path, "rb"), before)

    def test_install_refuses_a_symlinked_plist(self) -> None:
        path = sched.plist_path(self.home)
        os.makedirs(os.path.dirname(path))
        target = os.path.join(self.root, "elsewhere.plist")
        with open(target, "wb") as handle:
            plistlib.dump({"Label": "x"}, handle)
        os.symlink(target, path)
        with self.assertRaises(SchedulerError):
            sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        self.assertTrue(os.path.islink(path))

    def test_failed_bootstrap_removes_the_new_plist_and_reports(self) -> None:
        launchctl = FakeLaunchctl(bootstrap_code=5)
        with self.assertRaises(SchedulerError):
            sched.install(self.config, runner=launchctl, home=self.home, out=lambda _l: None)
        self.assertFalse(os.path.exists(sched.plist_path(self.home)))

    def test_reinstall_of_own_job_boots_out_exactly_its_own_label_first(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        launchctl = FakeLaunchctl()
        sched.install(self.config, runner=launchctl, home=self.home, out=lambda _l: None)
        target = "gui/{}/{}".format(os.getuid(), sched.LABEL)
        self.assertEqual(launchctl.calls[0], [sched.LAUNCHCTL, "bootout", target])
        self.assertEqual(launchctl.calls[1][1], "bootstrap")

    def test_uninstall_boots_out_the_exact_label_not_the_domain_and_removes_own_plist(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        launchctl = FakeLaunchctl()
        sched.uninstall(runner=launchctl, home=self.home, out=lambda _l: None)
        target = "gui/{}/{}".format(os.getuid(), sched.LABEL)
        self.assertEqual(launchctl.calls, [[sched.LAUNCHCTL, "bootout", target]])
        self.assertFalse(os.path.exists(sched.plist_path(self.home)))

    def test_uninstall_leaves_an_unrelated_plist_alone(self) -> None:
        path = sched.plist_path(self.home)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as handle:
            plistlib.dump({"Label": sched.LABEL, "ProgramArguments": ["/usr/bin/true"]}, handle)
        launchctl = FakeLaunchctl()
        with self.assertRaises(SchedulerError):
            sched.uninstall(runner=launchctl, home=self.home, out=lambda _l: None)
        self.assertEqual(launchctl.calls, [])
        self.assertTrue(os.path.exists(path))

    def test_status_reports_installed_state_without_touching_anything(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        launchctl = FakeLaunchctl()
        info = sched.collect_status(self.config, runner=launchctl, home=self.home)
        self.assertTrue(info["installed"] and info["owned"] and info["loaded"])
        self.assertFalse(info["keep_alive"])
        self.assertEqual(info["start_interval"], 900)
        self.assertEqual(launchctl.calls[0][1:2], ["print"])
        self.assertTrue(any("installed=True" in line for line in sched.format_status(info)))


class RunGateTests(TempEnv):
    def test_missing_database_is_never_initialized(self) -> None:
        os.unlink(self.db)
        spawned: List[Any] = []
        code = sched.run_once(
            self.config, measure=lambda: AC_OPEN, spawn=lambda *a, **k: spawned.append(a),
            install_signal_handlers=False, caffeinate_path=None, out=lambda _l: None,
        )
        self.assertEqual(code, 3)
        self.assertEqual(spawned, [])
        self.assertFalse(os.path.exists(self.db))
        self.assertEqual([n for n in os.listdir(self.data) if n.endswith(("-wal", "-shm", "-journal"))], [])
        self.assertEqual(self.status()["state"], "missing_database")

    def test_missing_database_directory_writes_nothing_at_all(self) -> None:
        config = Config(db=os.path.join(self.root, "no-such-dir", "v.sqlite"))
        code = sched.run_once(config, measure=lambda: AC_OPEN, install_signal_handlers=False,
                              caffeinate_path=None, out=lambda _l: None)
        self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(os.path.join(self.root, "no-such-dir")))

    def test_battery_closed_lid_and_unknown_wait_without_source_work(self) -> None:
        for reading, shown in ((BATTERY, "battery"), (CLOSED, "lid_closed"), (UNKNOWN, "unknown")):
            before = self.db_snapshot()
            spawned: List[Any] = []
            code = sched.run_once(
                self.config, measure=lambda r=reading: r, spawn=lambda *a, **k: spawned.append(a),
                install_signal_handlers=False, caffeinate_path=None, out=lambda _l: None,
            )
            self.assertEqual(code, 0)
            self.assertEqual(spawned, [], shown)
            status = self.status()
            self.assertEqual(status["state"], "waiting_for_power")
            self.assertNotIn("last_attempt_at", status)
            self.assertNotIn("last_complete_at", status)
            self.assertEqual(self.db_snapshot()[1:2], before[1:2])
            self.assertFalse(os.path.exists(os.path.join(self.state_dir(), sched.RUNNING_LOG + ".log")))

    def test_waiting_does_not_erase_a_previous_success_or_attempt(self) -> None:
        self.assertEqual(self.go(AC_OPEN, 'print(\'{"status": "complete", "reason": "refresh_complete"}\')'), 0)
        first = self.status()
        self.assertEqual(first["state"], "complete")
        self.assertTrue(first["last_complete_at"])
        self.go(BATTERY, None)
        second = self.status()
        self.assertEqual(second["state"], "waiting_for_power")
        self.assertEqual(second["last_complete_at"], first["last_complete_at"])
        self.assertEqual(second["last_attempt_at"], first["last_attempt_at"])


class RunOutcomeTests(TempEnv):
    def test_default_child_is_passed_to_spawn_as_the_fixed_argv_without_a_shell(self) -> None:
        captured: List[Any] = []

        class FakeProc:
            pid = 99999999
            returncode = 0

            def wait(self, timeout: Optional[float] = None) -> int:
                return 0

            def poll(self) -> int:
                return 0

        def spawn(argv: List[str], **kwargs: Any) -> FakeProc:
            captured.append((argv, kwargs))
            return FakeProc()

        sched.run_once(self.config, measure=lambda: AC_OPEN, spawn=spawn, install_signal_handlers=False,
                       caffeinate_path=None, out=lambda _l: None)
        argv, kwargs = captured[0]
        self.assertEqual(argv, sched.build_child_command(self.config))
        self.assertNotIn("--force", argv)
        self.assertIs(kwargs["shell"], False)
        self.assertEqual(kwargs["cwd"], sched.repo_root())

    def test_caffeinate_wraps_only_the_owned_child_pid(self) -> None:
        launched: List[List[str]] = []
        real = subprocess.Popen

        def spawn(argv: List[str], **kwargs: Any) -> Any:
            launched.append(list(argv))
            if argv[0] == "/usr/bin/caffeinate":
                return real([sys.executable, "-c", "pass"], **kwargs)
            return real(argv, **kwargs)

        sched.run_once(
            self.config, measure=lambda: AC_OPEN, spawn=spawn,
            command=_child_script("print('{}')"), install_signal_handlers=False,
            caffeinate_path=sys.executable, supervise_kwargs=dict(FAST), out=lambda _l: None,
        )
        self.assertEqual(launched[1][0], sys.executable)
        self.assertEqual(launched[1][1:3], ["-i", "-w"])
        self.assertTrue(launched[1][3].isdigit())

    def test_skipped_not_due_is_not_a_success_and_never_forced(self) -> None:
        body = 'import json; print(json.dumps({"status": "skipped", "reason": "not_due", "cadence": {"due": False}}, indent=2))'
        self.assertEqual(self.go(AC_OPEN, body), 0)
        status = self.status()
        self.assertEqual(status["state"], "not_due")
        self.assertNotIn("last_complete_at", status)
        # A not-due check is not a source attempt.
        self.assertNotIn("last_attempt_at", status)
        self.assertNotIn("last_outcome", status)

    def test_operator_review_latch_is_reported_distinctly(self) -> None:
        body = ('import json; print(json.dumps({"status": "skipped", "reason": "not_due", '
                '"cadence": {"due": False, "reason": "operator_review_required"}}, indent=2))')
        self.assertEqual(self.go(AC_OPEN, body), 0)
        self.assertEqual(self.status()["state"], "operator_review_required")

    def test_complete_advances_only_the_wrapper_success_marker(self) -> None:
        body = 'import json; print("noise"); print(json.dumps({"status": "complete", "reason": "refresh_complete"}, indent=2))'
        self.assertEqual(self.go(AC_OPEN, body), 0)
        status = self.status()
        self.assertEqual(status["state"], "complete")
        self.assertEqual(status["reason"], "refresh_complete")
        self.assertEqual(status["child_exit_code"], 0)
        self.assertTrue(status["last_complete_at"])

    def test_partial_and_failed_do_not_overwrite_a_previous_success(self) -> None:
        self.go(AC_OPEN, 'import json; print(json.dumps({"status": "complete"}, indent=2))')
        success = self.status()["last_complete_at"]
        partial = ('import json,sys; print(json.dumps({"status": "partial", "reason": "budget_reached"}, indent=2)); sys.exit(1)')
        self.assertEqual(self.go(AC_OPEN, partial), 1)
        status = self.status()
        self.assertEqual((status["state"], status["reason"]), ("partial", "budget_reached"))
        self.assertEqual(status["last_complete_at"], success)
        self.assertEqual(self.go(AC_OPEN, "import sys; sys.exit(2)"), 2)
        status = self.status()
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["child_exit_code"], 2)
        self.assertEqual(status["last_complete_at"], success)

    def test_core_lock_exit_reads_as_busy_and_interrupt_exit_as_interrupted(self) -> None:
        self.assertEqual(self.go(AC_OPEN, "import sys; sys.exit(6)"), 0)
        self.assertEqual(self.status()["state"], "busy")
        self.assertEqual(self.go(AC_OPEN, "import sys; sys.exit(130)"), 130)
        self.assertEqual(self.status()["state"], "interrupted")

    def test_unsafe_reason_text_is_never_published(self) -> None:
        body = 'import json,sys; print(json.dumps({"status": "partial", "reason": "/Users/x/secret path"}, indent=2)); sys.exit(1)'
        self.go(AC_OPEN, body)
        self.assertEqual(self.status()["reason"], "partial")

    def test_child_output_stays_in_a_private_log_not_in_status_or_stdout(self) -> None:
        body = 'print("VIN-LIKE-SECRET-123"); import sys; sys.exit(2)'
        self.go(AC_OPEN, body)
        self.assertNotIn("VIN-LIKE-SECRET-123", "\n".join(self.output))
        self.assertNotIn("VIN-LIKE-SECRET-123", json.dumps(self.status()))
        log = os.path.join(self.state_dir(), sched.ATTEMPT_LOG + ".log")
        self.assertIn("VIN-LIKE-SECRET-123", _read(log))
        self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)

    def test_previous_attempt_log_is_kept_for_one_attempt(self) -> None:
        self.go(AC_OPEN, 'print("first-run"); import sys; sys.exit(2)')
        self.go(AC_OPEN, 'print("second-run"); import sys; sys.exit(2)')
        self.assertIn("first-run", _read(os.path.join(self.state_dir(), sched.PREVIOUS_ATTEMPT_LOG + ".log")))
        self.assertIn("second-run", _read(os.path.join(self.state_dir(), sched.ATTEMPT_LOG + ".log")))


class PrivacyAndLockTests(TempEnv):
    def test_state_files_are_private_and_status_has_no_paths(self) -> None:
        self.go(AC_OPEN, 'print("{}")')
        state = self.state_dir()
        self.assertEqual(stat.S_IMODE(os.stat(state).st_mode), 0o700)
        for name in (sched.STATUS_FILE, sched.LOCK_FILE, sched.ATTEMPT_LOG + ".log", sched.ATTEMPT_LOG + ".err.log"):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(state, name)).st_mode), 0o600, name)
        text = _read(os.path.join(state, sched.STATUS_FILE))
        self.assertNotIn(self.root, text)
        self.assertEqual([n for n in os.listdir(state) if n.endswith(".tmp")], [])

    def test_loose_directory_permissions_are_tightened(self) -> None:
        os.mkdir(self.state_dir(), 0o755)
        os.chmod(self.state_dir(), 0o755)
        sched.ensure_private_dir(self.state_dir())
        self.assertEqual(stat.S_IMODE(os.stat(self.state_dir()).st_mode), 0o700)

    def test_symlinked_state_directory_is_refused(self) -> None:
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        os.symlink(elsewhere, self.state_dir())
        spawned: List[Any] = []
        with self.assertRaises(SchedulerError):
            sched.ensure_private_dir(self.state_dir())
        with self.assertRaises(SchedulerError):
            sched.run_once(self.config, measure=lambda: AC_OPEN, spawn=lambda *a, **k: spawned.append(a),
                           install_signal_handlers=False, caffeinate_path=None, out=lambda _l: None)
        self.assertEqual(spawned, [])
        self.assertEqual(os.listdir(elsewhere), [])

    def test_symlinked_status_log_and_lock_files_are_refused(self) -> None:
        state = sched.ensure_private_dir(self.state_dir())
        decoy = os.path.join(self.root, "decoy")
        with open(decoy, "w") as handle:
            handle.write("keep")
        for name in (sched.STATUS_FILE, sched.LOCK_FILE):
            os.symlink(decoy, os.path.join(state, name))
        self.assertEqual(sched.read_status(state)["state"], "unreadable")
        with self.assertRaises(SchedulerError):
            sched.atomic_write_json(os.path.join(state, sched.STATUS_FILE), {"a": 1})
        with self.assertRaises(OSError):
            sched.WrapperLock(state).acquire()
        self.assertEqual(_read(decoy), "keep")
        os.unlink(os.path.join(state, sched.LOCK_FILE))
        os.symlink(decoy, os.path.join(state, sched.ATTEMPT_LOG + ".log"))
        with open(os.path.join(state, sched.RUNNING_LOG + ".log"), "w") as handle:
            handle.write("x")
        with self.assertRaises(SchedulerError):
            sched._file_attempt_logs(state)
        self.assertEqual(_read(decoy), "keep")

    def test_second_wrapper_is_busy_and_writes_nothing(self) -> None:
        state = sched.ensure_private_dir(self.state_dir())
        held = sched.WrapperLock(state)
        self.assertTrue(held.acquire())
        self.addCleanup(held.release)
        sched.StatusStore(state).write("running", started_at="2026-10-14T00:00:00Z")
        spawned: List[Any] = []
        out: List[str] = []
        code = sched.run_once(self.config, measure=lambda: AC_OPEN, spawn=lambda *a, **k: spawned.append(a),
                              install_signal_handlers=False, caffeinate_path=None, out=out.append)
        self.assertEqual(code, 0)
        self.assertEqual(spawned, [])
        self.assertIn("busy", out[0])
        self.assertEqual(self.status()["state"], "running")
        info = sched.collect_status(self.config, runner=FakeLaunchctl(), home=self.home)
        self.assertTrue(info["wrapper_busy"])
        self.assertEqual(info["run"]["state"], "running")

    def test_dead_running_status_reads_as_interrupted(self) -> None:
        state = sched.ensure_private_dir(self.state_dir())
        sched.StatusStore(state).write("running", started_at="2026-10-14T00:00:00Z")
        info = sched.collect_status(self.config, runner=FakeLaunchctl(), home=self.home)
        self.assertEqual(info["run"]["state"], "interrupted")
        self.assertFalse(info["wrapper_busy"])

    def test_lock_is_released_after_a_run(self) -> None:
        self.go(AC_OPEN, 'print("{}")')
        lock = sched.WrapperLock(self.state_dir())
        self.assertTrue(lock.acquire())
        lock.release()


SLEEPER = "import time; time.sleep(60)"
STUBBORN = (
    "import signal, sys, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "open(sys.argv[1], 'w').close()\n"
    "time.sleep(60)\n"
)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class SuperviseTests(unittest.TestCase):
    def spawn(self, body: str = SLEEPER, *args: str) -> "subprocess.Popen[Any]":
        proc = subprocess.Popen([sys.executable, "-c", body, *args], stdin=subprocess.DEVNULL)
        self.addCleanup(self._reap, proc)
        return proc

    @staticmethod
    def _reap(proc: "subprocess.Popen[Any]") -> None:
        if proc.poll() is None:
            proc.kill()
        proc.wait()

    def readings(self, *seq: PowerReading):
        items = list(seq)

        def gate() -> PowerReading:
            return items.pop(0) if len(items) > 1 else items[0]

        return gate

    def test_child_that_finishes_returns_its_exit_code(self) -> None:
        proc = self.spawn("import sys; sys.exit(3)")
        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=30, **FAST)
        self.assertEqual((out.exit_code, out.stop_reason, out.killed), (3, None, False))

    def test_power_loss_terminates_only_the_owned_child(self) -> None:
        bystander = self.spawn()
        proc = self.spawn()
        started = time.monotonic()
        out = sched.supervise(proc, gate=self.readings(AC_OPEN, BATTERY), cancel=CancelFlag(),
                              active_seconds=30, **FAST)
        self.assertEqual(out.stop_reason, "power_loss")
        self.assertEqual(out.exit_code, -signal.SIGTERM)
        self.assertFalse(out.killed)
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(_alive(proc.pid))
        self.assertIsNone(bystander.poll())  # nothing else was signalled

    def test_closed_lid_stops_the_child(self) -> None:
        proc = self.spawn()
        out = sched.supervise(proc, gate=self.readings(CLOSED), cancel=CancelFlag(), active_seconds=30, **FAST)
        self.assertEqual(out.stop_reason, "lid_closed")
        self.assertFalse(_alive(proc.pid))

    def test_a_single_unknown_reading_does_not_stop_but_a_streak_does(self) -> None:
        proc = self.spawn("import time; time.sleep(0.6)")
        out = sched.supervise(proc, gate=self.readings(UNKNOWN, AC_OPEN), cancel=CancelFlag(),
                              active_seconds=30, **FAST)
        self.assertIsNone(out.stop_reason)
        proc = self.spawn()
        out = sched.supervise(proc, gate=self.readings(UNKNOWN), cancel=CancelFlag(), active_seconds=30, **FAST)
        self.assertEqual(out.stop_reason, "power_unknown")
        self.assertFalse(_alive(proc.pid))

    def test_user_cancellation_stops_the_child(self) -> None:
        proc = self.spawn()
        flag = CancelFlag()
        threading.Timer(0.2, lambda: flag.request(signal.SIGINT)).start()
        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=flag, active_seconds=30, **FAST)
        self.assertEqual(out.stop_reason, "cancelled")
        self.assertFalse(_alive(proc.pid))

    def test_active_deadline_stops_the_child_inside_the_envelope(self) -> None:
        proc = self.spawn()
        started = time.monotonic()
        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=0.3, **FAST)
        self.assertEqual(out.stop_reason, "deadline")
        self.assertLess(time.monotonic() - started, 0.3 + 1.0 + 2.0)
        self.assertFalse(_alive(proc.pid))

    def test_wall_clock_jump_from_suspend_ends_the_run_even_if_monotonic_did_not_advance(self) -> None:
        proc = self.spawn()
        base = time.time()
        calls = {"n": 0}

        def wall() -> float:
            calls["n"] += 1
            return base if calls["n"] <= 2 else base + 10_000

        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=100,
                              wall=wall, **FAST)
        self.assertEqual(out.stop_reason, "deadline")
        self.assertFalse(_alive(proc.pid))

    def test_monotonic_deadline_is_enforced_when_the_wall_clock_stands_still(self) -> None:
        proc = self.spawn()
        t0 = time.monotonic()
        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=100,
                              monotonic=lambda: t0 + (time.monotonic() - t0) * 1000, wall=lambda: 1.0, **FAST)
        self.assertEqual(out.stop_reason, "deadline")

    def test_sigterm_ignoring_child_is_killed_after_the_grace_period(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ready = os.path.join(tmp, "ready")
            proc = self.spawn(STUBBORN, ready)
            deadline = time.monotonic() + 10
            while not os.path.exists(ready) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(os.path.exists(ready))
            started = time.monotonic()
            out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=0.2,
                                  power_poll_seconds=0.05, tick_seconds=0.05, grace_seconds=0.5)
            self.assertTrue(out.killed)
            self.assertEqual(out.exit_code, -signal.SIGKILL)
            self.assertGreaterEqual(time.monotonic() - started, 0.5)
            self.assertLess(time.monotonic() - started, 0.2 + 0.5 + 3.0)
            self.assertFalse(_alive(proc.pid))


class WrapperSignalTests(TempEnv):
    def test_parent_term_stops_the_child_and_records_cancellation(self) -> None:
        pids: List[int] = []
        real = subprocess.Popen

        def spawn(argv: List[str], **kwargs: Any) -> Any:
            proc = real(argv, **kwargs)
            pids.append(proc.pid)
            return proc

        previous = signal.getsignal(signal.SIGTERM)
        threading.Timer(0.4, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        out: List[str] = []
        code = sched.run_once(
            self.config, measure=lambda: AC_OPEN, spawn=spawn, command=_child_script(SLEEPER),
            install_signal_handlers=True, caffeinate_path=None, supervise_kwargs=dict(FAST), out=out.append,
        )
        self.assertEqual(code, 130)
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
        self.assertFalse(_alive(pids[0]))
        status = self.status()
        self.assertEqual((status["state"], status["reason"]), ("interrupted", "cancelled"))
        self.assertNotIn("last_complete_at", status)

    def test_power_loss_mid_run_is_recorded_as_interrupted_not_success(self) -> None:
        readings = iter([AC_OPEN, BATTERY])
        state = {"last": BATTERY}

        def measure() -> PowerReading:
            state["last"] = next(readings, BATTERY)
            return state["last"]

        code = sched.run_once(
            self.config, measure=measure, command=_child_script(SLEEPER), install_signal_handlers=False,
            caffeinate_path=None, supervise_kwargs=dict(FAST), out=lambda _l: None,
        )
        self.assertEqual(code, 130)
        status = self.status()
        self.assertEqual((status["state"], status["reason"]), ("interrupted", "power_loss"))
        self.assertNotIn("last_complete_at", status)


class ClassifyTests(unittest.TestCase):
    def test_classification_table(self) -> None:
        c = sched.classify_child
        self.assertEqual(c(0, {"status": "complete", "reason": "refresh_complete"}, None), ("complete", "refresh_complete"))
        self.assertEqual(c(0, {"status": "skipped", "reason": "not_due"}, None), ("not_due", "not_due"))
        self.assertEqual(c(1, {"status": "partial", "reason": "budget_reached"}, None), ("partial", "budget_reached"))
        self.assertEqual(c(1, None, None), ("failed", "report_unverified"))
        self.assertEqual(c(3, None, None), ("failed", "exit_3"))
        self.assertEqual(c(0, None, "deadline"), ("interrupted", "deadline"))
        self.assertEqual(c(None, None, None)[0], "failed")

    def test_exit_zero_without_a_valid_complete_report_is_never_complete(self) -> None:
        c = sched.classify_child
        self.assertEqual(c(0, None, None), ("failed", "report_unverified"))
        for report in ({}, {"status": "partial"}, {"status": "planned"}, {"status": 7}, {"reason": "refresh_complete"}):
            self.assertEqual(c(0, report, None), ("failed", "report_mismatch"), report)
        self.assertEqual(c(1, {"status": "complete"}, None), ("failed", "report_mismatch"))

    def test_report_parser_takes_the_last_top_level_object(self) -> None:
        text = 'x\n{\n  "status": "ok-geocode"\n}\nlog line\n{\n  "status": "partial",\n  "nested": {\n    "a": 1\n  }\n}\n'
        self.assertEqual(sched.parse_child_report(text)["status"], "partial")
        self.assertEqual(sched.parse_child_report('noise\n{"status": "complete"}\n')["status"], "complete")
        self.assertEqual(sched.parse_child_report('{"status": "complete"}')["status"], "complete")

    def test_missing_malformed_and_trailing_noise_reports_are_unverified(self) -> None:
        for text in (
            "", "no json here", "{\n broken", '{"status": "complete"} trailing', "[1, 2]",
            '{\n  "status": "complete"\n}\nstray line after the report\n',
            '{"status": "complete"}\nstray line\n',
        ):
            self.assertIsNone(sched.parse_child_report(text), text)


class ReportFailClosedTests(TempEnv):
    def test_exit_zero_without_report_is_failed_unverified_and_not_a_success(self) -> None:
        self.assertEqual(self.go(AC_OPEN, 'print("all good")'), 2)
        status = self.status()
        self.assertEqual((status["state"], status["reason"]), ("failed", "report_unverified"))
        self.assertNotIn("last_complete_at", status)
        self.assertEqual(status["last_outcome"], "failed")
        self.assertTrue(status["last_attempt_at"])

    def test_malformed_and_trailing_noise_reports_fail_closed(self) -> None:
        for body in (
            'print("{"); print(" broken")',
            'import json; print(json.dumps({"status": "complete"}, indent=2)); print("noise after")',
        ):
            self.assertEqual(self.go(AC_OPEN, body), 2, body)
            self.assertEqual(self.status()["state"], "failed")
            self.assertNotIn("last_complete_at", self.status())

    def test_single_line_and_pretty_reports_are_both_understood(self) -> None:
        self.assertEqual(self.go(AC_OPEN, 'import json; print(json.dumps({"status": "complete", "reason": "refresh_complete"}))'), 0)
        self.assertEqual(self.status()["state"], "complete")
        self.assertEqual(self.go(AC_OPEN, 'import json; print(json.dumps({"status": "skipped", "reason": "not_due"}, indent=2))'), 0)
        self.assertEqual(self.status()["state"], "not_due")
        body = 'import json,sys; print(json.dumps({"status": "partial", "reason": "budget_reached"})); sys.exit(1)'
        self.assertEqual(self.go(AC_OPEN, body), 1)
        self.assertEqual(self.status()["state"], "partial")

    def test_stderr_noise_does_not_poison_a_valid_report(self) -> None:
        body = (
            'import json,sys; print(json.dumps({"status": "complete", "reason": "refresh_complete"}, indent=2)); '
            'sys.stderr.write("late warning")'
        )
        self.assertEqual(self.go(AC_OPEN, body), 0)
        self.assertEqual(self.status()["state"], "complete")
        self.assertIn("late warning", _read(os.path.join(self.state_dir(), sched.ATTEMPT_LOG + ".err.log")))


PARTIAL = (
    'import json,sys; print("ATTEMPT-LOG-MARK"); '
    'print(json.dumps({"status": "partial", "reason": "budget_reached"}, indent=2)); sys.exit(1)'
)
NOT_DUE = (
    'import json; print("CHECK-LOG-%d"); '
    'print(json.dumps({"status": "skipped", "reason": "not_due", "cadence": {"due": False}}, indent=2))'
)
OPERATOR = (
    'import json; print(json.dumps({"status": "skipped", "reason": "not_due", '
    '"cadence": {"reason": "operator_review_required"}}, indent=2))'
)
STATUS_KEYS = ("last_attempt_at", "last_attempt_finished_at", "last_outcome", "last_reason", "last_exit_code")


class DurableStatusTests(TempEnv):
    def attempt_log(self, base: str = sched.ATTEMPT_LOG) -> str:
        return os.path.join(self.state_dir(), base + ".log")

    def test_partial_then_many_not_due_ticks_keep_outcome_time_and_log(self) -> None:
        self.assertEqual(self.go(AC_OPEN, PARTIAL), 1)
        first = self.status()
        self.assertEqual((first["last_outcome"], first["last_reason"], first["last_exit_code"]), ("partial", "budget_reached", 1))
        for n in range(5):
            self.assertEqual(self.go(AC_OPEN, (NOT_DUE % n)), 0)
        status = self.status()
        self.assertEqual(status["state"], "not_due")  # the latest tick
        self.assertEqual(status["child_exit_code"], 0)
        for key in STATUS_KEYS:
            self.assertEqual(status[key], first[key], key)
        self.assertEqual(status["last_outcome"], "partial")
        self.assertNotIn("last_complete_at", status)
        self.assertIn("ATTEMPT-LOG-MARK", _read(self.attempt_log()))
        self.assertFalse(os.path.exists(self.attempt_log(sched.PREVIOUS_ATTEMPT_LOG)))
        self.assertIn("CHECK-LOG-4", _read(self.attempt_log(sched.CHECK_LOG)))

    def test_other_checks_never_replace_a_failed_attempt(self) -> None:
        self.assertEqual(self.go(AC_OPEN, "import sys; print('FAILED-MARK'); sys.exit(2)"), 2)
        first = self.status()
        ticks = [
            lambda: self.go(BATTERY, None),
            lambda: self.go(UNKNOWN, None),
            lambda: self.go(AC_OPEN, "import sys; sys.exit(6)"),
            lambda: self.go(AC_OPEN, OPERATOR),
            lambda: self.go(AC_OPEN, (NOT_DUE % 9)),
        ]
        for tick in ticks:
            self.assertEqual(tick(), 0)
            status = self.status()
            for key in STATUS_KEYS:
                self.assertEqual(status[key], first[key], key)
            self.assertIn("FAILED-MARK", _read(self.attempt_log()))
        self.assertEqual(first["last_outcome"], "failed")

    def test_a_previous_success_survives_later_partial_and_checks(self) -> None:
        self.go(AC_OPEN, 'import json; print(json.dumps({"status": "complete", "reason": "refresh_complete"}))')
        success = self.status()["last_complete_at"]
        self.go(AC_OPEN, PARTIAL)
        for n in range(3):
            self.go(AC_OPEN, (NOT_DUE % n))
        status = self.status()
        self.assertEqual(status["last_complete_at"], success)
        self.assertEqual(status["last_outcome"], "partial")

    def test_a_not_due_check_alone_is_not_an_attempt(self) -> None:
        self.go(AC_OPEN, (NOT_DUE % 0))
        status = self.status()
        for key in ("last_attempt_at", "last_outcome", "last_complete_at"):
            self.assertNotIn(key, status)
        self.assertFalse(os.path.exists(self.attempt_log()))
        self.assertTrue(os.path.exists(self.attempt_log(sched.CHECK_LOG)))

    def test_only_real_attempts_rotate_the_two_attempt_logs(self) -> None:
        self.go(AC_OPEN, "print('A1'); import sys; sys.exit(2)")
        for n in range(3):
            self.go(AC_OPEN, (NOT_DUE % n))
        self.go(AC_OPEN, "print('A2'); import sys; sys.exit(2)")
        for n in range(3):
            self.go(AC_OPEN, (NOT_DUE % n))
        self.assertIn("A2", _read(self.attempt_log()))
        self.assertIn("A1", _read(self.attempt_log(sched.PREVIOUS_ATTEMPT_LOG)))

    def test_a_wrapper_that_died_mid_run_is_recovered_as_an_interrupted_attempt(self) -> None:
        state = sched.ensure_private_dir(self.state_dir())
        sched.StatusStore(state).write("running", started_at="2026-10-14T01:00:00Z")
        with open(os.path.join(state, sched.RUNNING_LOG + ".log"), "w") as handle:
            handle.write("HALF-DONE")
        self.go(BATTERY, None)
        status = self.status()
        self.assertEqual(status["state"], "waiting_for_power")
        self.assertEqual(status["last_outcome"], "interrupted")
        self.assertEqual(status["last_reason"], "wrapper_exited_without_result")
        self.assertEqual(status["last_attempt_at"], "2026-10-14T01:00:00Z")
        self.assertNotIn("last_complete_at", status)
        self.assertIn("HALF-DONE", _read(self.attempt_log()))

    def test_status_text_shows_the_durable_last_attempt(self) -> None:
        self.go(AC_OPEN, PARTIAL)
        self.go(AC_OPEN, (NOT_DUE % 0))
        info = sched.collect_status(self.config, runner=FakeLaunchctl(), home=self.home)
        text = "\n".join(sched.format_status(info))
        self.assertIn("state=not_due", text)
        self.assertIn("last attempt: partial (budget_reached)", text)


class SuspendGraceTests(unittest.TestCase):
    HONOURS_TERM = (
        "import signal, sys, time\n"
        "def stop(*_a):\n"
        "    time.sleep(0.4)\n"
        "    open(sys.argv[1], 'w').write('cleaned')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "open(sys.argv[2], 'w').close()\n"
        "time.sleep(60)\n"
    )

    def test_wall_jump_past_the_envelope_still_gives_a_real_grace_from_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cleaned = os.path.join(tmp, "cleaned")
            ready = os.path.join(tmp, "ready")
            proc = subprocess.Popen([sys.executable, "-c", self.HONOURS_TERM, cleaned, ready],
                                    stdin=subprocess.DEVNULL)
            self.addCleanup(SuperviseTests._reap, proc)
            deadline = time.monotonic() + 10
            while not os.path.exists(ready) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(os.path.exists(ready))
            base = time.time()
            calls = {"n": 0}

            def wall() -> float:
                calls["n"] += 1
                return base if calls["n"] <= 2 else base + 4200 + 5000  # slept far past the envelope

            started = time.monotonic()
            out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=100,
                                  grace_seconds=3.0, wall=wall, power_poll_seconds=0.05, tick_seconds=0.05)
            self.assertEqual(out.stop_reason, "deadline")
            self.assertTrue(out.clock_jump)
            self.assertFalse(out.killed)  # not killed straight away
            self.assertEqual(out.exit_code, 0)  # it finished its own cleanup
            self.assertTrue(os.path.exists(cleaned))
            self.assertLess(time.monotonic() - started, 3.0 + 2.0)

    def test_awake_deadline_keeps_the_trimmed_envelope_and_no_clock_jump_flag(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", SLEEPER], stdin=subprocess.DEVNULL)
        self.addCleanup(SuperviseTests._reap, proc)
        out = sched.supervise(proc, gate=lambda: AC_OPEN, cancel=CancelFlag(), active_seconds=0.3, **FAST)
        self.assertEqual(out.stop_reason, "deadline")
        self.assertFalse(out.clock_jump)


class LaunchdSafetyTests(TempEnv):
    def test_plist_sets_an_exit_timeout_longer_than_the_cleanup_grace(self) -> None:
        plist = sched.build_plist(self.config)
        self.assertEqual(plist["ExitTimeOut"], 150)
        self.assertGreaterEqual(plist["ExitTimeOut"], sched.GRACE_SECONDS + 10)

    def test_reinstall_and_uninstall_are_refused_while_a_run_holds_the_lock(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        path = sched.plist_path(self.home)
        before = _read(path, "rb")
        held = sched.WrapperLock(self.state_dir())
        self.assertTrue(held.acquire())
        self.addCleanup(held.release)
        for action in (
            lambda r: sched.install(self.config, runner=r, home=self.home, out=lambda _l: None),
            lambda r: sched.uninstall(runner=r, home=self.home, out=lambda _l: None),
        ):
            launchctl = FakeLaunchctl()
            with self.assertRaises(SchedulerError) as caught:
                action(launchctl)
            self.assertIn("in progress", str(caught.exception))
            self.assertEqual(launchctl.calls, [])
            self.assertEqual(_read(path, "rb"), before)

    def test_the_lock_is_held_while_the_old_job_is_booted_out_then_released(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        seen: List[Any] = []

        def watch(argv: List[str]) -> None:
            seen.append((argv[1], sched.is_locked(self.state_dir())))

        sched.install(self.config, runner=FakeLaunchctl(on_call=watch), home=self.home, out=lambda _l: None)
        self.assertEqual(seen[0], ("bootout", True))
        self.assertEqual(seen[1], ("bootstrap", False))
        self.assertFalse(sched.is_locked(self.state_dir()))
        sched.uninstall(runner=FakeLaunchctl(on_call=watch), home=self.home, out=lambda _l: None)
        self.assertEqual(seen[2], ("bootout", True))
        self.assertFalse(sched.is_locked(self.state_dir()))

    def test_unexpected_bootout_failure_keeps_the_plist_and_is_not_a_false_uninstall(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        path = sched.plist_path(self.home)
        for codes in ({"bootout": 5, "print": 0}, {"bootout": 113, "print": 0}, {"bootout": 5, "print": 113}):
            lines: List[str] = []
            with self.assertRaises(SchedulerError, msg=str(codes)):
                sched.uninstall(runner=FakeLaunchctl(codes=codes), home=self.home, out=lines.append)
            self.assertTrue(os.path.exists(path), codes)
            self.assertEqual(lines, [])  # never printed "uninstalled"

    def test_only_a_verified_already_unloaded_service_allows_cleanup(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        launchctl = FakeLaunchctl(codes={"bootout": 113, "print": 113})
        sched.uninstall(runner=launchctl, home=self.home, out=lambda _l: None)
        self.assertFalse(os.path.exists(sched.plist_path(self.home)))
        target = "gui/{}/{}".format(os.getuid(), sched.LABEL)
        self.assertEqual(launchctl.calls, [[sched.LAUNCHCTL, "bootout", target], [sched.LAUNCHCTL, "print", target]])

    def test_reinstall_aborts_before_touching_the_plist_when_bootout_fails_unexpectedly(self) -> None:
        sched.install(self.config, runner=FakeLaunchctl(), home=self.home, out=lambda _l: None)
        path = sched.plist_path(self.home)
        before = _read(path, "rb")
        with self.assertRaises(SchedulerError):
            sched.install(self.config, runner=FakeLaunchctl(codes={"bootout": 5, "print": 0}),
                          home=self.home, out=lambda _l: None)
        self.assertEqual(_read(path, "rb"), before)


class ReviewOutcomeAndDeadlineTests(TempEnv):
    def test_core_quality_failure_keeps_its_reason_and_never_advances_success(self) -> None:
        body = 'import json,sys; print(json.dumps({"status":"failed","reason":"quality_failed"})); sys.exit(1)'
        self.assertEqual(self.go(AC_OPEN, body), 2)
        status = self.status()
        self.assertEqual((status["state"], status["reason"]), ("failed", "quality_failed"))
        self.assertEqual((status["last_outcome"], status["last_reason"], status["last_exit_code"]),
                         ("failed", "quality_failed", 1))
        self.assertNotIn("last_complete_at", status)

    def test_slow_power_gate_is_not_a_clock_jump_and_keeps_the_awake_envelope(self) -> None:
        clock = {"now": 0.0}

        class Child:
            returncode: Optional[int] = None

            def __init__(self) -> None:
                self.signals: List[int] = []

            def poll(self) -> Optional[int]:
                return self.returncode

            def send_signal(self, signum: int) -> None:
                self.signals.append(signum)

            def kill(self) -> None:
                self.returncode = -signal.SIGKILL

            def wait(self, timeout: float) -> int:
                if self.returncode is not None:
                    return self.returncode
                clock["now"] += timeout
                raise subprocess.TimeoutExpired("synthetic-child", timeout)

        def gate() -> PowerReading:
            clock["now"] += 6.0
            return AC_OPEN

        child = Child()
        outcome = sched.supervise(
            child, gate=gate, cancel=CancelFlag(), active_seconds=1.0,
            grace_seconds=10.0, power_poll_seconds=0.05, tick_seconds=0.05,
            monotonic=lambda: clock["now"], wall=lambda: clock["now"],
        )
        self.assertEqual(outcome.stop_reason, "deadline")
        self.assertFalse(outcome.clock_jump)
        self.assertEqual(child.signals, [signal.SIGTERM])
        self.assertTrue(outcome.killed)
        self.assertLessEqual(outcome.elapsed, 11.001)


if __name__ == "__main__":
    unittest.main()
