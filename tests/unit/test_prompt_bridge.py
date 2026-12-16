"""The decision bridge's files and the hook's wait (lib/prompt_bridge.py)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import prompt_bridge
from agent_files import Decision


WINDOW = "acme-api"
KEY = "toolu_0001"
SESSION = "session-1"


class Files(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_hook_waits_while_its_request_is_fresh(self) -> None:
        self.assertFalse(prompt_bridge.waiting(self.state, WINDOW, KEY, SESSION))
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        self.assertTrue(prompt_bridge.waiting(self.state, WINDOW, KEY, SESSION))
        self.assertFalse(prompt_bridge.waiting(self.state, WINDOW, KEY, "another-session"))
        self.assertFalse(prompt_bridge.waiting(self.state, WINDOW, "toolu_other", SESSION))
        stale = os.stat(prompt_bridge.path(self.state, WINDOW, KEY, "json")).st_mtime + 16
        self.assertFalse(prompt_bridge.waiting(self.state, WINDOW, KEY, SESSION, clock=lambda: stale))

    def test_the_hook_takes_the_answer_once(self) -> None:
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "AskUserQuestion")
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("option", 2))
        self.assertFalse(prompt_bridge.taken(self.state, WINDOW, KEY, SESSION))
        self.assertEqual(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION), Decision("option", 2))
        self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))
        self.assertTrue(prompt_bridge.taken(self.state, WINDOW, KEY, SESSION))

    def test_the_receipt_outlives_the_hook(self) -> None:
        # The hook prints its decision and clears its files at once; bosun phone answer, polling, may look
        # only after that: the answer still reads as taken, never as withdrawn (the live run's exit 3 on a
        # Yes that ran).
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        prompt_bridge.claim(self.state, WINDOW, KEY, SESSION)
        prompt_bridge.clear(self.state, WINDOW, KEY)
        self.assertFalse(prompt_bridge.withdraw(self.state, WINDOW, KEY, SESSION))
        self.assertEqual(list(prompt_bridge.window_dir(self.state, WINDOW).iterdir()), [])  # the receipt read

    def test_taken_reads_the_receipt_once(self) -> None:
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        prompt_bridge.claim(self.state, WINDOW, KEY, SESSION)
        prompt_bridge.clear(self.state, WINDOW, KEY)
        self.assertTrue(prompt_bridge.taken(self.state, WINDOW, KEY, SESSION))
        self.assertEqual(list(prompt_bridge.window_dir(self.state, WINDOW).iterdir()), [])

    def test_a_new_request_prunes_old_receipts(self) -> None:
        prompt_bridge.hand(self.state, WINDOW, "toolu_old", SESSION, Decision("yes"))
        prompt_bridge.claim(self.state, WINDOW, "toolu_old", SESSION)
        old = prompt_bridge.path(self.state, WINDOW, "toolu_old", "taken")
        stamp = old.stat().st_mtime - prompt_bridge.RECEIPT_SECONDS - 1
        os.utime(old, (stamp, stamp))
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        self.assertFalse(old.exists())

    def test_a_new_request_prunes_a_killed_hooks_request(self) -> None:
        # agy ends a waiting hook at Esc and at its timeout, before its finally: its request is left behind.
        prompt_bridge.request(self.state, WINDOW, "call_old", SESSION, "run_command")
        old = prompt_bridge.path(self.state, WINDOW, "call_old", "json")
        stamp = old.stat().st_mtime - prompt_bridge.RECEIPT_SECONDS - 1
        os.utime(old, (stamp, stamp))
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        self.assertFalse(old.exists())
        self.assertTrue(prompt_bridge.path(self.state, WINDOW, KEY, "json").exists())

    def test_a_withdrawn_answer_is_never_taken(self) -> None:
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        self.assertTrue(prompt_bridge.withdraw(self.state, WINDOW, KEY, SESSION))
        self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))
        self.assertEqual(list(prompt_bridge.window_dir(self.state, WINDOW).glob("*.withdrawn")), [])

    def test_never_over_an_answer_already_there(self) -> None:
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        with self.assertRaises(FileExistsError):
            prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("no"))
        self.assertEqual(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION), Decision("yes"))

    def test_an_answer_for_another_session_decides_nothing(self) -> None:
        prompt_bridge.hand(self.state, WINDOW, KEY, "another-session", Decision("yes"))
        self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))

    def test_malformed_answers_decide_nothing(self) -> None:
        for data in ({"choice": "maybe"}, {"choice": "option"}, {"choice": "option", "position": 0}):
            with self.subTest(data=data):
                prompt_bridge.write_new(
                    prompt_bridge.path(self.state, WINDOW, KEY, "answer"),
                    {"key": KEY, "session": SESSION, **data},
                    replace=True,
                )
                self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))

    def test_a_new_request_drops_an_answer_left_from_before(self) -> None:
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))

    def test_clear_leaves_nothing(self) -> None:
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "Bash")
        prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, Decision("yes"))
        prompt_bridge.clear(self.state, WINDOW, KEY)
        self.assertEqual(list(prompt_bridge.window_dir(self.state, WINDOW).iterdir()), [])

    def test_a_key_is_never_a_path(self) -> None:
        for key in ("../x", "a/b", "", "x" * 129):
            with self.subTest(key=key), self.assertRaises(ValueError):
                prompt_bridge.path(self.state, WINDOW, key, "json")
        self.assertFalse(prompt_bridge.waiting(self.state, WINDOW, "../x", SESSION))
        self.assertEqual(prompt_bridge.window_dir(self.state, "a/../b").name, "a_.._b")


@dataclass
class Hook:
    """prompt_bridge.HookPorts on a fake clock: an answer from <answer_at>, the call ending at <ends_at>."""

    answer_at: float | None = None
    ends_at: float | None = None
    clock: float = 0.0
    touched: list[float] = field(default_factory=list)

    def now(self) -> float:
        return self.clock

    def sleep(self, seconds: float) -> None:
        self.clock += seconds

    def ended(self) -> bool:
        return self.ends_at is not None and self.clock >= self.ends_at

    def claim(self) -> Decision | None:
        return Decision("yes") if self.answer_at is not None and self.clock >= self.answer_at else None

    def touch(self) -> None:
        self.touched.append(self.clock)


class Wait(unittest.TestCase):
    def test_the_answer_when_it_comes(self) -> None:
        hook = Hook(answer_at=712.0)
        self.assertEqual(prompt_bridge.wait(hook, 3540), Decision("yes"))
        self.assertEqual(hook.clock, 712.0)

    def test_nothing_once_the_call_ended(self) -> None:
        hook = Hook(answer_at=30.0, ends_at=10.0)  # answered at the Mac first: a terminal answer wins
        self.assertIsNone(prompt_bridge.wait(hook, 3540))
        self.assertEqual(hook.clock, 10.0)

    def test_nothing_at_the_deadline(self) -> None:
        hook = Hook()
        self.assertIsNone(prompt_bridge.wait(hook, 60))
        self.assertEqual(hook.clock, 60.0)

    def test_heartbeat(self) -> None:
        hook = Hook(answer_at=21.0)
        prompt_bridge.wait(hook, 3540)
        self.assertEqual(hook.touched, [5.0, 10.0, 15.0, 20.0])
        self.assertLess(prompt_bridge.HEARTBEAT_SECONDS * 2, prompt_bridge.FRESH_SECONDS)


if __name__ == "__main__":
    unittest.main()
