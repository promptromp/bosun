"""agy's prompts on the phone (lib/agy_asks.py): how long the hook waits, which commands get a card, the
hook's answer for each of the phone's (never an approval it was not given), and the card the phone reads."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import agy_asks
import agy_hold
import agy_safe
import prompt_bridge
from agent_files import Decision


WINDOW = "repo"
SESSION = "00000001-0000-4000-8000-000000000001"
KEY = "call_10971969990992817912"
COMMAND = "curl -sS -o page.html https://example.com/"


def env(wait: str | None = "300", timeout: str | None = "3600") -> dict[str, str]:
    found = {agy_asks.WAIT_ENV: wait, agy_asks.TIMEOUT_ENV: timeout}
    return {name: value for name, value in found.items() if value is not None}


class WaitSecondsTest(unittest.TestCase):
    def test_the_wait_is_cut_to_the_hook_timeout_less_the_margin(self) -> None:
        self.assertEqual(agy_asks.wait_seconds(env("300", "3600")), 300.0)
        self.assertEqual(agy_asks.wait_seconds(env("9000", "3600")), 3600.0 - agy_asks.MARGIN_SECONDS)

    def test_no_wait_without_the_relay_or_the_new_plugin(self) -> None:
        for given in (env("0"), env(None), env(timeout=None), env(timeout="30"), env("abc"), env(timeout="")):
            with self.subTest(env=given):
                self.assertEqual(agy_asks.wait_seconds(given), 0.0)


class CardedTest(unittest.TestCase):
    def test_a_plain_command_gets_a_card(self) -> None:
        self.assertTrue(agy_asks.carded(COMMAND))
        self.assertTrue(agy_asks.carded("echo " + "x" * (agent_files.WHOLE_COMMAND_CHARS - 5)))

    def test_hard_limited_programs_stay_at_the_mac(self) -> None:
        for command in (
            "git push --force origin main",
            "/usr/bin/git merge feature",
            "cd sub && gh pr merge 7",
            "env bosun ledger report x",
            "sh -c 'git push origin HEAD:main'",
        ):
            with self.subTest(command=command):
                self.assertFalse(agy_asks.carded(command))

    def test_a_name_that_only_contains_them_is_carded(self) -> None:
        for command in ("curl https://github.com/acme/x", "ls .github", "cat digit.txt", "echo ghost"):
            with self.subTest(command=command):
                self.assertTrue(agy_asks.carded(command))

    def test_what_the_phone_cannot_show_whole_stays_at_the_mac(self) -> None:
        for command in (
            "",
            "   ",
            "echo " + "x" * agent_files.WHOLE_COMMAND_CHARS,
            "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123' https://example.com/",
            "mail someone@example.com < notes.txt",
        ):
            with self.subTest(command=command[:40]):
                self.assertFalse(agy_asks.carded(command))


class AnswerOfTest(unittest.TestCase):
    def test_only_yes_approves(self) -> None:
        self.assertEqual(agy_asks.answer_of(Decision("yes")), agy_safe.KEEP_SANDBOX)
        refusal = json.loads(agy_asks.answer_of(Decision("no")))
        self.assertEqual(refusal, {"decision": "deny", "reason": "Declined from the phone."})
        for decision in (None, Decision("option", 1), Decision("maybe")):
            with self.subTest(decision=decision):
                self.assertEqual(agy_asks.answer_of(decision), "")


@dataclass
class FakeWaiting(agy_asks.Waiting):
    """The hook's ports on a fake clock: <answer> handed after <after> seconds (None: never), <ends_after>
    the call stops waiting."""

    answer: Decision | None = None
    after: float = 0.0
    ends_after: float | None = None
    clock: float = 0.0
    seen: list[bool] = field(default_factory=list)  # whether the request was there at each poll

    def now(self) -> float:
        return self.clock

    def sleep(self, seconds: float) -> None:
        self.clock += seconds
        self.seen.append(prompt_bridge.waiting(self.state, WINDOW, KEY, SESSION))
        handed = prompt_bridge.path(self.state, WINDOW, KEY, "answer").exists()
        if self.answer is not None and self.clock >= self.after and not handed:
            prompt_bridge.hand(self.state, WINDOW, KEY, SESSION, self.answer)


class AskedTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name)
        self.call = agy_asks.Call(WINDOW, KEY, SESSION, COMMAND, "/work/r1")

    def ports(self, **fields: object) -> FakeWaiting:
        ended_after = fields.pop("ends_after", None)
        ports = FakeWaiting(self.state, self.call, lambda: True, **fields)  # type: ignore[arg-type]
        if isinstance(ended_after, (int, float)):
            ports.still_asked = lambda: ports.clock < ended_after
        return ports

    def assert_cleared(self) -> None:
        self.assertEqual(
            sorted(p.name for p in prompt_bridge.window_dir(self.state, WINDOW).glob("*.json")), []
        )

    def test_the_phone_says_yes(self) -> None:
        ports = self.ports(answer=Decision("yes"), after=10)
        self.assertEqual(agy_asks.asked(ports, 300, 1234), agy_safe.KEEP_SANDBOX)
        self.assertTrue(all(ports.seen))  # the request was live while the hook waited
        self.assert_cleared()

    def test_the_phone_says_no(self) -> None:
        answer = agy_asks.asked(self.ports(answer=Decision("no"), after=3), 300, 1234)
        self.assertEqual(json.loads(answer)["decision"], "deny")
        self.assert_cleared()

    def test_no_answer_in_time_is_agys_dialog_never_an_approval(self) -> None:
        ports = self.ports(answer=Decision("yes"), after=301)
        self.assertEqual(agy_asks.asked(ports, 300, 1234), "")
        self.assertLess(ports.clock, 301 + prompt_bridge.POLL_SECONDS)
        self.assert_cleared()

    def test_the_call_ending_first_answers_nothing(self) -> None:
        ports = self.ports(answer=Decision("yes"), after=60, ends_after=30)
        self.assertEqual(agy_asks.asked(ports, 300, 1234), "")
        self.assert_cleared()

    def test_a_release_at_the_mac_is_agys_dialog_even_with_a_yes_handed_after(self) -> None:
        ports = self.ports(answer=Decision("yes"), after=40)

        def release_at_20(seconds: float) -> None:
            FakeWaiting.sleep(ports, seconds)
            if ports.clock >= 20:
                agy_hold.release(self.state, WINDOW, KEY)

        ports.sleep = release_at_20  # type: ignore[method-assign]
        self.assertEqual(agy_asks.asked(ports, 300, 1234), "")
        self.assertLess(ports.clock, 21 + prompt_bridge.POLL_SECONDS)
        self.assertFalse(agy_hold.released(self.state, WINDOW, KEY))  # the marker went with the request
        self.assert_cleared()

    def test_an_answer_for_another_session_decides_nothing(self) -> None:
        ports = self.ports()
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, agy_asks.TOOL)

        def other_session(seconds: float) -> None:
            ports.clock += seconds
            if not prompt_bridge.path(self.state, WINDOW, KEY, "taken").exists():
                with prompt_bridge.path(self.state, WINDOW, KEY, "answer").open("w") as file:
                    json.dump({"key": KEY, "session": "someone-else", "choice": "yes"}, file)

        ports.sleep = other_session  # type: ignore[method-assign]
        self.assertEqual(agy_asks.asked(ports, 20, 1234), "")

    def test_a_fault_while_waiting_clears_the_request_and_answers_nothing(self) -> None:
        ports = self.ports()

        def broken(_seconds: float) -> None:
            raise OSError("disk gone")

        ports.sleep = broken  # type: ignore[method-assign,assignment]
        with self.assertRaises(OSError):
            agy_asks.asked(ports, 300, 1234)
        self.assert_cleared()

    def test_the_request_says_what_the_phone_shows(self) -> None:
        ports = self.ports(answer=Decision("no"), after=2)
        requests: list[dict[str, object]] = []

        def look(seconds: float) -> None:
            requests.extend(agy_asks.live_requests(self.state, WINDOW, SESSION))
            FakeWaiting.sleep(ports, seconds)

        ports.sleep = look  # type: ignore[method-assign]
        agy_asks.asked(ports, 300, 1234)
        self.assertEqual(
            requests[0],
            {
                "command": COMMAND,
                "cwd": "/work/r1",
                "started": 1234,
                "key": KEY,
                "session": SESSION,
                "tool": "run_command",
            },
        )


class ReadAskTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name)
        self.agent = {"status": "waiting", "sessionId": SESSION, "statusUpdatedAt": 1_700_000_000_000}

    def request(self, key: str = KEY, command: str = COMMAND, started: int = 1_700_000_005_000) -> None:
        detail = {"command": command, "cwd": "/work/r1", "started": started}
        prompt_bridge.request(self.state, WINDOW, key, SESSION, agy_asks.TOOL, detail)

    def test_the_command_a_hook_waits_at(self) -> None:
        self.request()
        ask = agy_asks.read_ask(self.agent, self.state, WINDOW)
        assert ask is not None
        self.assertEqual(
            (ask.key, ask.kind, ask.tool, ask.body, ask.command),
            (KEY, "permission", "run_command", COMMAND, ""),
        )
        self.assertEqual((ask.yes, ask.no, ask.takes_text, ask.options), ("Allow", "Deny", False, ()))
        self.assertEqual(ask.title, "repo asks to run a command")
        self.assertEqual(ask.started, datetime.fromtimestamp(1_700_000_005, UTC))
        self.assertTrue(agy_asks.READER.answerable(ask, lambda: True))
        self.assertFalse(agy_asks.READER.answerable(ask, lambda: False))
        self.assertEqual(agy_asks.why_at_mac(ask), agy_asks.GONE_BY)

    def test_a_long_command_is_shown_whole_beside_its_cut_body(self) -> None:
        command = "echo " + "x" * 900
        self.request(command=command)
        ask = agy_asks.read_ask(self.agent, self.state, WINDOW)
        assert ask is not None
        self.assertEqual((len(ask.body), ask.body[-1], ask.command), (agy_asks.BODY_CHARS, "…", command))

    def test_two_calls_waiting_show_the_oldest(self) -> None:
        self.request("call_2", "echo later", started=1_700_000_009_000)
        self.request("call_1", "echo first", started=1_700_000_008_000)
        ask = agy_asks.read_ask(self.agent, self.state, WINDOW)
        self.assertEqual(ask.key if ask else None, "call_1")

    def test_agys_own_dialog_otherwise(self) -> None:
        stale, other = "call_stale", "call_other"
        self.request(stale)
        old = time.time() - prompt_bridge.FRESH_SECONDS - 5
        os.utime(prompt_bridge.path(self.state, WINDOW, stale, "json"), (old, old))
        prompt_bridge.request(self.state, WINDOW, other, "another-session", agy_asks.TOOL, {"command": "ls"})
        ask = agy_asks.read_ask(self.agent, self.state, WINDOW)
        assert ask is not None
        self.assertEqual(
            (ask.key, ask.kind, ask.yes, ask.effect),
            ("wait-1700000000000", "dialog", None, agy_asks.AT_THE_MAC),
        )
        self.assertFalse(agy_asks.READER.answerable(ask, lambda: True))

    def test_a_window_that_does_not_wait_asks_nothing(self) -> None:
        self.request()
        self.assertIsNone(agy_asks.read_ask({**self.agent, "status": "busy"}, self.state, WINDOW))

    def test_hook_waits_reads_the_status_files_note(self) -> None:
        self.request()
        note = {"window": WINDOW}
        self.assertTrue(agy_asks.hook_waits(self.state, note, SESSION))
        older = {"window": WINDOW, "key": "call_none"}  # an older hook's note, its key read no more
        self.assertTrue(agy_asks.hook_waits(self.state, older, SESSION))
        for deciding, session in (
            (note, "another"),
            (None, SESSION),
            ({"window": ""}, SESSION),
            ({"window": "other-window"}, SESSION),
        ):
            with self.subTest(deciding=deciding, session=session):
                self.assertFalse(agy_asks.hook_waits(self.state, deciding, session))

    def test_a_hook_that_ended_does_not_hide_one_that_still_waits(self) -> None:
        # two hooks of one window: the first answered and gone, the second still waits
        self.request("call_1", "kpsewhich article.cls", started=1_700_000_008_000)
        self.request("call_2", "fc-list : family", started=1_700_000_009_000)
        prompt_bridge.clear(self.state, WINDOW, "call_1")
        self.assertTrue(agy_asks.hook_waits(self.state, {"window": WINDOW}, SESSION))
        ask = agy_asks.read_ask(self.agent, self.state, WINDOW)
        self.assertEqual((ask.key, ask.body) if ask else None, ("call_2", "fc-list : family"))
        prompt_bridge.clear(self.state, WINDOW, "call_2")
        self.assertFalse(agy_asks.hook_waits(self.state, {"window": WINDOW}, SESSION))


if __name__ == "__main__":
    unittest.main()
