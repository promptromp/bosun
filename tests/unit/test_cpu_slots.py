"""tools/cpu_slots.py: the machine-wide cap on test workers. Every slot here is in a scratch folder; a flock
held by a second open of the same file stands for another run's."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cpu_slots  # noqa: E402


class Clock:
    """A clock that moves only when the wait sleeps; each `on_sleep` call runs then (a run letting go)."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = 0
        self.on_sleep: list[Callable[[], object]] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.sleeps += 1
        for call in self.on_sleep:
            call()

    def waiting(self, seconds: float = 10.0) -> cpu_slots.Waiting:
        return cpu_slots.Waiting(seconds=seconds, poll=1.0, clock=self.time, sleep=self.sleep)


class SlotsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="cpu-slots-"))
        self.said: list[str] = []
        self.held: list[cpu_slots.Held] = []

    def tearDown(self) -> None:
        for held in self.held:
            held.release()

    def acquire(self, slots: int, want: int, clock: Clock | None = None) -> cpu_slots.Held:
        held = cpu_slots.acquire(self.folder, slots, want, self.said.append, (clock or Clock()).waiting())
        self.held.append(held)
        return held


class AcquireTest(SlotsTestCase):
    def test_a_run_alone_takes_what_it_wants_up_to_every_slot(self) -> None:
        self.assertEqual(self.acquire(4, 3).count, 3)
        self.assertEqual(self.said, [])
        self.assertEqual(self.acquire(4, 8).count, 1)  # the one left, and it says why it has fewer
        self.assertIn("1 of the 8 workers wanted", self.said[-1])

    def test_a_run_capped_by_the_total_alone_says_nothing(self) -> None:
        self.assertEqual(self.acquire(4, 12).count, 4)
        self.assertEqual(self.said, [])

    def test_with_none_free_it_waits_says_so_once_and_takes_the_first_let_go(self) -> None:
        first = self.acquire(2, 2)
        clock = Clock()
        clock.on_sleep.append(lambda: first.release() if clock.sleeps == 3 else None)
        second = self.acquire(2, 2, clock)
        self.assertEqual(second.count, 2)
        self.assertEqual(clock.sleeps, 3)
        self.assertEqual(len([line for line in self.said if line.startswith("waiting")]), 1)

    def test_past_the_wait_it_goes_on_with_one_worker_and_no_slot(self) -> None:
        self.acquire(2, 2)
        clock = Clock()
        late = cpu_slots.acquire(self.folder, 2, 4, self.said.append, clock.waiting(seconds=5))
        self.assertEqual((late.fds, late.count), ([], 1))
        self.assertIn("no slot came free", self.said[-1])
        self.assertEqual(clock.sleeps, 5)

    def test_a_released_slot_is_free_again(self) -> None:
        held = self.acquire(3, 3)
        held.release()
        self.assertEqual(self.acquire(3, 3).count, 3)


class WorkersTest(SlotsTestCase):
    def env(self, **more: str) -> dict[str, str]:
        return {cpu_slots.FOLDER_ENV: str(self.folder), cpu_slots.TOTAL_ENV: "4", **more}

    def test_ci_and_the_cap_off_take_none(self) -> None:
        for env in (self.env(CI="true"), self.env(**{cpu_slots.TOTAL_ENV: "0"})):
            with self.subTest(env=env):
                self.assertEqual(cpu_slots.workers(env, 12, Path.home()), (None, 12))

    def test_a_run_inside_a_holder_takes_none_and_no_more_than_it_holds(self) -> None:
        self.acquire(4, 4)  # every slot taken: a run that tried would wait
        env = self.env(**{cpu_slots.HELD_ENV: "3"})
        self.assertEqual(cpu_slots.workers(env, 12, Path.home()), (None, 3))
        self.assertEqual(cpu_slots.workers(env, 2, Path.home()), (None, 2))

    def test_a_run_takes_slots_from_the_folder_and_total_it_is_given(self) -> None:
        held, count = cpu_slots.workers(self.env(), 12, Path.home(), self.said.append, Clock().waiting())
        assert held is not None
        self.held.append(held)
        self.assertEqual(count, 4)
        self.assertEqual(sorted(os.listdir(self.folder)), [f"slot-{n}" for n in range(4)])

    def test_a_folder_it_cannot_use_means_no_cap_said_once(self) -> None:
        blocker = self.folder / "file"
        blocker.write_text("")
        env = {cpu_slots.FOLDER_ENV: str(blocker / "slots"), cpu_slots.TOTAL_ENV: "4"}
        got = cpu_slots.workers(env, 6, Path.home(), self.said.append, Clock().waiting())
        self.assertEqual(got, (None, 6))
        self.assertEqual(len(self.said), 1)
        self.assertIn("no cap for this run", self.said[0])


class SettingsTest(unittest.TestCase):
    def test_the_total_is_the_cores_less_two_unless_set(self) -> None:
        self.assertEqual(cpu_slots.total({}, 12), 10)
        self.assertEqual(cpu_slots.total({}, 2), 1)
        self.assertEqual(cpu_slots.total({}, None), 1)
        self.assertEqual(cpu_slots.total({cpu_slots.TOTAL_ENV: "6"}, 12), 6)
        self.assertEqual(cpu_slots.total({cpu_slots.TOTAL_ENV: "lots"}, 12), 10)

    def test_the_folder_is_one_per_user_outside_the_checkout(self) -> None:
        home = Path("/Users/me")
        self.assertEqual(cpu_slots.folder({}, home), home / ".cache/bosun-tests/cpu-slots")
        self.assertEqual(cpu_slots.folder({"XDG_CACHE_HOME": "/c"}, home), Path("/c/bosun-tests/cpu-slots"))
        self.assertEqual(cpu_slots.folder({cpu_slots.FOLDER_ENV: "/s"}, home), Path("/s"))


class RunTest(SlotsTestCase):
    """`cpu_slots.py run`, as tests/smoke.sh --jobs runs it."""

    def run_cli(self, *command: str, want: int = 2) -> subprocess.CompletedProcess[str]:
        env = {
            **{k: v for k, v in os.environ.items() if k not in (cpu_slots.HELD_ENV, "CI")},
            cpu_slots.FOLDER_ENV: str(self.folder),
            cpu_slots.TOTAL_ENV: "3",
        }
        return subprocess.run(
            [sys.executable, str(ROOT / "tools/cpu_slots.py"), "run", "--want", str(want), "--", *command],
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )

    def test_the_command_learns_how_many_and_its_exit_status_is_the_run_s(self) -> None:
        done = self.run_cli("sh", "-c", f'echo "${cpu_slots.HELD_ENV}"; exit 7')
        self.assertEqual((done.returncode, done.stdout.strip()), (7, "2"))

    def test_while_the_command_runs_its_slots_are_held_and_after_it_none_are(self) -> None:
        probe = (
            "import fcntl, os, sys\n"
            "free = 0\n"
            "for n in range(3):\n"
            "    fd = os.open(os.path.join(sys.argv[1], f'slot-{n}'), os.O_RDWR | os.O_CREAT)\n"
            "    try:\n"
            "        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); free += 1\n"
            "    except BlockingIOError:\n"
            "        pass\n"
            "print(free)\n"
        )
        done = self.run_cli(sys.executable, "-c", probe, str(self.folder))
        self.assertEqual(done.stdout.strip(), "1")  # 2 of 3 held by the run
        self.assertEqual(self.acquire(3, 3).count, 3)

    def test_what_the_command_leaves_running_keeps_no_slot(self) -> None:
        done = self.run_cli("sh", "-c", "sleep 60 >/dev/null 2>&1 & echo $!")
        left = int(done.stdout.strip())
        try:
            self.assertEqual(self.acquire(3, 3).count, 3)  # the slots went with the run, not with its child
        finally:
            os.kill(left, signal.SIGKILL)

    def test_it_refuses_a_run_without_a_command(self) -> None:
        self.assertEqual(self.run_cli(want=2).returncode, 2)
