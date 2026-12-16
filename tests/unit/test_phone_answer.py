"""bosun phone answer (lib/phone_answer.py): over fake ports, with Claude Code's own keys and screen check,
and the screens it recorded (tests/fixtures/claude/prompts/2.1.332/screens/)."""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Mapping
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import activity
import claude_prompts
import claude_state
import events
import phone_answer
import phone_live
import prompt_bridge
from agent_files import AnswerKeys, Ask, AskReader, Decision, PendingCall


SCREENS = Path(__file__).resolve().parents[2] / "tests/fixtures/claude/prompts/2.1.332/screens"
T0 = datetime(2026, 12, 4, 18, 38, tzinfo=UTC)
WINDOW = "acme-api"
ID = "toolu_1:4242:session-1"


def claude_reader() -> AskReader:
    reader = claude_state.PROFILE.asks
    assert reader is not None and reader.keys is not None
    return reader


CLAUDE = claude_reader()
CLAUDE_KEYS: AnswerKeys = CLAUDE.keys or AnswerKeys((), (), (), (), lambda n: ())


def screen(name: str) -> str:
    return (SCREENS / f"{name}.txt").read_text()


def permission() -> Ask:
    call = PendingCall("toolu_1", "Bash", {"command": "touch probe-digit"}, T0)
    return claude_prompts.permission_ask(WINDOW, call, T0)


def question() -> Ask:
    options = [{"label": label, "description": ""} for label in ("Apple", "Banana (Recommended)", "Cherry")]
    tool_input = {"questions": [{"question": "Which fruit should the probe use?", "options": options}]}
    ask = claude_prompts.question_ask(WINDOW, PendingCall("toolu_1", "AskUserQuestion", tool_input, T0), T0)
    assert ask is not None
    return ask


@dataclass
class FakePorts:
    """A window waiting at <ask> on <screens> (one per key pressed, the last repeated); what was done, in
    order."""

    ask: Ask
    screens: list[str]
    reader_: AskReader | None = CLAUDE
    locked: bool = True
    # How the ask reads again: per read, the last repeated; None: gone.
    reads: list[tuple[str, Ask] | None] = field(default_factory=list)
    takes_input_after: int = 0  # looks before the window takes input again; -1: never
    paste_ok: bool = True
    clock: datetime = T0
    done: list[tuple[str, str]] = field(default_factory=list)
    looks: int = 0
    typed: list[str] = field(default_factory=list)  # the asks noted as answered from the phone

    def lock(self, timeout: float) -> bool:
        self.done.append(("lock", str(timeout)))
        return self.locked

    def asks(self) -> Mapping[str, tuple[str, Ask]]:
        return {ID: (WINDOW, self.ask)}

    def read_ask(self, window: str) -> tuple[str, Ask] | None:
        if not self.reads:
            return (ID, self.ask)
        return self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]

    def reader(self, window: str) -> AskReader | None:
        return self.reader_

    def screen(self, window: str) -> str:
        pressed = sum(1 for kind, _ in self.done if kind in ("press", "type"))
        return self.screens[min(pressed, len(self.screens) - 1)]

    def press(self, window: str, key: str) -> None:
        self.done.append(("press", key))

    def type_text(self, window: str, text: str) -> None:
        self.done.append(("type", text))

    def takes_input(self, window: str) -> bool:
        self.looks += 1
        return self.takes_input_after >= 0 and self.looks > self.takes_input_after

    def note(self, window: str, text: str) -> None:
        self.done.append(("note", text))

    def paste(self, window: str, text: str) -> bool:
        self.done.append(("paste", text))
        return self.paste_ok

    def now(self) -> datetime:
        return self.clock

    def answered(self, ask_id: str) -> None:
        self.typed.append(ask_id)

    def sleep(self, seconds: float) -> None:
        self.clock += timedelta(seconds=seconds)

    def pressed(self) -> list[str]:
        return [key for kind, key in self.done if kind == "press"]

    # The agent's hook: none waits unless a test says so (`hook`).
    hook: str | None = None  # None: no hook waits; "takes": it takes the answer; "ignores": it never does
    handed: list[Decision] = field(default_factory=list)

    def bridge_waiting(self, window: str, ask_id: str) -> bool:
        return self.hook is not None

    def bridge_hand(self, window: str, ask_id: str, decision: Decision) -> None:
        self.done.append(("hand", f"{decision.choice}:{decision.position}"))
        self.handed.append(decision)

    def bridge_taken(self, window: str, ask_id: str) -> bool:
        return self.hook == "takes" and bool(self.handed)

    def bridge_withdraw(self, window: str, ask_id: str) -> bool:
        self.done.append(("withdraw", ask_id))
        return self.hook != "takes"


def answer(ports: FakePorts, choice: str | None = None, text: str | None = None) -> phone_answer.Outcome:
    return phone_answer.answer(ID, choice, text, ports)


def gone_after_first_key(ask: Ask) -> list[tuple[str, Ask] | None]:
    return [(ID, ask), None]


class TestAnswer(unittest.TestCase):
    def test_choice_yes_presses_the_recorded_key(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown"), screen("perm-digit-after-1")])
        ports.reads = gone_after_first_key(ports.ask)
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["1"])
        self.assertEqual(ports.typed, [ID])  # noted, so the report says the phone allowed it

    def test_choice_no_presses_escape(self) -> None:
        ports = FakePorts(permission(), [screen("perm-esc-shown"), screen("perm-esc-after-escape")])
        ports.ask = replace(ports.ask, body="touch probe-esc")
        ports.reads = gone_after_first_key(ports.ask)
        self.assertEqual(answer(ports, choice="No").exit, 0)
        self.assertEqual(ports.pressed(), ["Escape"])

    def test_lowercase_yes_is_4(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")])
        outcome = answer(ports, choice="yes")
        self.assertEqual(outcome.exit, 4)
        self.assertEqual(ports.pressed(), [])
        self.assertEqual(ports.typed, [])  # nothing answered, nothing noted

    def test_question_choice_presses_its_digit(self) -> None:
        ports = FakePorts(question(), [screen("q-digit-shown"), screen("q-digit-after-2")])
        ports.reads = gone_after_first_key(ports.ask)
        self.assertEqual(answer(ports, choice="Banana").exit, 0)
        self.assertEqual(ports.pressed(), ["2"])

    def test_text_on_permission_picks_no_then_sends_the_text(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown"), screen("perm-text-after-pick")])
        ports.takes_input_after = 2
        outcome = answer(ports, text="Do not create that file.")
        self.assertEqual((outcome.exit, outcome.partial), (0, False))
        self.assertEqual(
            [kind for kind, _ in ports.done if kind != "lock"], ["note", "press", "paste"]
        )  # noted first, then 4, then the text as its own prompt
        self.assertEqual(ports.pressed(), ["4"])
        self.assertEqual(ports.done[-1], ("paste", "Do not create that file."))

    def test_text_when_the_window_never_takes_input_is_3_partial(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown"), screen("perm-text-after-pick")])
        ports.takes_input_after = -1
        outcome = answer(ports, text="no")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))
        self.assertNotIn("paste", [kind for kind, _ in ports.done])
        self.assertLessEqual(ports.clock - T0, phone_answer.SETTLE + timedelta(seconds=1))
        self.assertEqual(ports.typed, [ID])  # the phone's No answered the prompt, though its words never went

    def test_text_that_cannot_be_sent_is_3_partial(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], paste_ok=False)
        outcome = answer(ports, text="no")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))

    def test_text_is_noted_before_first_key(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")])
        answer(ports, text="skip it")
        kinds = [kind for kind, _ in ports.done]
        self.assertLess(kinds.index("note"), kinds.index("press"))
        self.assertIn(("note", "skip it"), ports.done)

    def test_text_typed_into_the_dialog_for_an_agent_with_submit_keys(self) -> None:
        keys = AnswerKeys(
            yes=("y",), no=("n",), text_pick=("t",), text_submit=("Enter",), question=lambda n: (str(n),)
        )
        reader = AskReader(read=CLAUDE.read, watch=CLAUDE.watch, keys=keys, shows=lambda ask, text: True)
        ports = FakePorts(permission(), ["any"], reader_=reader)
        self.assertEqual(answer(ports, text="later").exit, 0)
        self.assertEqual(
            [d for d in ports.done if d[0] in ("press", "type")],
            [("press", "t"), ("type", "later"), ("press", "Enter")],
        )

    def test_text_refused_for_an_agent_without_a_way_to_send_it(self) -> None:
        keys = replace(CLAUDE_KEYS, text_as_prompt=False, text_submit=())
        ports = FakePorts(permission(), [screen("perm-digit-shown")], reader_=replace(CLAUDE, keys=keys))
        self.assertEqual(answer(ports, text="later").exit, 4)
        self.assertEqual(ports.done, [("lock", "10.0")])

    def test_gone_is_3(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")])
        outcome = phone_answer.answer("toolu_2:4242:session-1", "Yes", None, ports)
        self.assertEqual((outcome.exit, outcome.partial), (3, False))
        self.assertEqual(ports.pressed(), [])

    def test_changed_options_is_3(self) -> None:
        ports = FakePorts(question(), [screen("q-digit-shown")])
        ports.reads = [(ID, replace(ports.ask, options=("Apple", "Banana", "Durian")))]
        outcome = answer(ports, choice="Apple")
        self.assertEqual((outcome.exit, outcome.partial), (3, False))
        self.assertEqual(ports.pressed(), [])

    def test_changed_key_or_kind_is_3(self) -> None:
        for again in (
            ("toolu_9:4242:session-1", permission()),
            (ID, replace(permission(), kind="dialog")),
            None,
        ):
            with self.subTest(again=again):
                ports = FakePorts(permission(), [screen("perm-digit-shown")], reads=[again])
                self.assertEqual(answer(ports, choice="Yes").exit, 3)
                self.assertEqual(ports.pressed(), [])

    def test_another_commands_screen_is_3(self) -> None:
        ports = FakePorts(permission(), [screen("perm-text-shown")])
        self.assertEqual((answer(ports, choice="Yes").exit, ports.pressed()), (3, []))

    def test_dialog_is_4(self) -> None:
        ports = FakePorts(replace(permission(), kind="dialog"), [screen("perm-digit-shown")])
        self.assertEqual(answer(ports, choice="Yes").exit, 4)
        self.assertEqual(ports.pressed(), [])

    def test_unknown_label_is_4(self) -> None:
        for ask, choice in (
            (question(), "Durian"),
            (question(), "Banana (Recommended)"),
            (permission(), "Maybe"),
        ):
            with self.subTest(choice=choice):
                ports = FakePorts(ask, [screen("q-digit-shown")])
                self.assertEqual(answer(ports, choice=choice).exit, 4)
                self.assertEqual(ports.pressed(), [])

    def test_text_not_taken_is_4(self) -> None:
        ports = FakePorts(question(), [screen("q-digit-shown")])
        self.assertEqual(answer(ports, text="Durian").exit, 4)
        self.assertEqual([kind for kind, _ in ports.done], ["lock"])  # not even noted

    def test_agent_without_keys_refuses(self) -> None:
        for reader in (None, replace(CLAUDE, keys=None, decide=None)):
            with self.subTest(reader=reader):
                ports = FakePorts(permission(), [screen("perm-digit-shown")], reader_=reader)
                self.assertEqual(answer(ports, choice="Yes").exit, 4)

    def test_agent_without_a_screen_check_never_presses(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], reader_=replace(CLAUDE, shows=None))
        self.assertEqual((answer(ports, choice="Yes").exit, ports.pressed()), (3, []))

    def test_question_keys_raising_is_4_not_a_traceback(self) -> None:
        def no_keys(position: int) -> tuple[str, ...]:
            raise ValueError(f"no option {position}")

        reader = replace(CLAUDE, keys=replace(CLAUDE_KEYS, question=no_keys))
        ports = FakePorts(question(), [screen("q-digit-shown")], reader_=reader)
        self.assertEqual(answer(ports, choice="Apple").exit, 4)

    def test_lock_busy_is_1(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], locked=False)
        outcome = answer(ports, choice="Yes")
        self.assertEqual(outcome.exit, 1)
        self.assertEqual(ports.done, [("lock", str(phone_answer.LOCK_SECONDS))])

    def test_changed_screen_after_first_key_is_gone_not_retry(self) -> None:
        keys = AnswerKeys(
            yes=("1",), no=("n",), text_pick=("t",), text_submit=("Enter",), question=lambda n: (str(n),)
        )
        shows = claude_prompts.screen_shows
        reader = AskReader(read=CLAUDE.read, watch=CLAUDE.watch, keys=keys, shows=shows)
        ports = FakePorts(
            permission(), [screen("perm-digit-shown"), screen("perm-digit-after-1")], reader_=reader
        )
        outcome = answer(ports, text="later")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))
        self.assertEqual(ports.pressed(), ["t"])  # never pressed again, never typed into what replaced it

    def test_unconfirmed_answer_is_still_0(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")])
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.confirmed), (0, False))
        self.assertLessEqual(ports.clock - T0, phone_answer.SETTLE + timedelta(seconds=1))

    def test_json_on_every_exit(self) -> None:
        cases = [
            (FakePorts(permission(), [screen("perm-digit-shown")], locked=False), "Yes", 1),
            (FakePorts(permission(), [screen("perm-text-shown")]), "Yes", 3),
            (FakePorts(question(), [screen("q-digit-shown")]), "Durian", 4),
            (FakePorts(permission(), [screen("perm-digit-shown")]), "Yes", 0),
        ]
        for ports, choice, code in cases:
            with self.subTest(code=code):
                shown = answer(ports, choice=choice).json(ID)
                self.assertEqual(shown["exit"], code)
                self.assertEqual(shown["answered"], code == 0)
                self.assertEqual(
                    set(shown),
                    {"id", "exit", "answered", "window", "partial", "confirmed", "error", "reason"},
                )
                self.assertEqual(shown["error"] is None, code == 0)


class TestReasons(unittest.TestCase):
    """`reason` on exits 3 and 4, one of a fixed list, never screen text; none on 0 and 1."""

    def reason(self, ports: FakePorts, choice: str | None = None, text: str | None = None) -> str | None:
        outcome = answer(ports, choice=choice, text=text)
        self.assertIn(outcome.reason, (None, *phone_answer.REASONS))
        self.assertEqual(outcome.reason is None, outcome.exit in (0, 1))
        return outcome.reason

    def test_refusals(self) -> None:
        dialog = replace(permission(), kind="dialog")
        cases = [
            (FakePorts(dialog, [screen("perm-digit-shown")]), "Yes", None, "kind-not-answered"),
            (
                FakePorts(permission(), [screen("perm-digit-shown")], reader_=None),
                "Yes",
                None,
                "kind-not-answered",
            ),
            (FakePorts(question(), [screen("q-digit-shown")]), None, "Durian", "kind-not-answered"),
            (FakePorts(question(), [screen("q-digit-shown")]), "Durian", None, "label-unknown"),
            (FakePorts(permission(), [screen("perm-digit-shown")]), "Maybe", None, "label-unknown"),
            (FakePorts(permission(), [screen("perm-digit-shown")]), None, "/model opus", "text-refused"),
        ]
        for ports, choice, text, reason in cases:
            with self.subTest(reason=reason, choice=choice, text=text):
                self.assertEqual(self.reason(ports, choice, text), reason)

    def test_failures(self) -> None:
        gone = FakePorts(permission(), [screen("perm-digit-shown")])
        self.assertEqual(phone_answer.answer("toolu_2:4242:session-1", "Yes", None, gone).reason, "gone")
        changed = FakePorts(permission(), [screen("perm-digit-shown")], reads=[None])
        self.assertEqual(self.reason(changed, "Yes"), "changed")
        unverifiable = FakePorts(permission(), [screen("perm-text-shown")])
        self.assertEqual(self.reason(unverifiable, "Yes"), "unverifiable")
        never_idle = FakePorts(permission(), [screen("perm-digit-shown"), screen("perm-text-after-pick")])
        never_idle.takes_input_after = -1
        self.assertEqual(self.reason(never_idle, text="no"), "text-not-sent")
        unsent = FakePorts(permission(), [screen("perm-digit-shown")], paste_ok=False)
        self.assertEqual(self.reason(unsent, text="no"), "text-not-sent")

        class Broken(FakePorts):
            def press(self, window: str, key: str) -> None:
                raise RuntimeError("tmux said something about the screen")

        with redirect_stderr(io.StringIO()):
            broken = answer(Broken(permission(), [screen("perm-digit-shown")]), choice="Yes")
        self.assertEqual(broken.reason, "error")
        self.assertNotIn("screen", broken.error or "")

    def test_changed_after_a_key(self) -> None:
        keys = AnswerKeys(
            yes=("1",), no=("n",), text_pick=("t",), text_submit=("Enter",), question=lambda n: (str(n),)
        )
        reader = AskReader(read=CLAUDE.read, watch=CLAUDE.watch, keys=keys, shows=claude_prompts.screen_shows)
        ports = FakePorts(
            permission(), [screen("perm-digit-shown"), screen("perm-digit-after-1")], reader_=reader
        )
        self.assertEqual(self.reason(ports, text="later"), "changed")


class TestBridge(unittest.TestCase):
    """With the agent's hook waiting at the prompt, the answer is handed to it: no key, no screen."""

    def test_permission_yes_and_no_are_handed(self) -> None:
        for choice, handed in (("Yes", "yes:None"), ("No", "no:None")):
            with self.subTest(choice=choice):
                ports = FakePorts(permission(), ["no screen at all"], hook="takes")
                outcome = answer(ports, choice=choice)
                self.assertEqual((outcome.exit, outcome.reason), (0, None))
                self.assertEqual(ports.pressed(), [])
                self.assertIn(("hand", handed), ports.done)

    def test_question_by_position_even_when_the_screen_cannot_tell_it(self) -> None:
        ports = FakePorts(question(), [screen("perm-digit-shown")], hook="takes")
        outcome = answer(ports, choice="Cherry")
        self.assertEqual(outcome.exit, 0)
        self.assertEqual(ports.handed, [Decision("option", 3)])
        self.assertEqual(ports.pressed(), [])

    def test_text_on_permission_is_no_then_the_prompt(self) -> None:
        ports = FakePorts(permission(), ["any"], hook="takes")
        outcome = answer(ports, text="Use another name.")
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(
            [kind for kind, _ in ports.done if kind != "lock"], ["note", "hand", "paste"]
        )  # noted first, then the hook's no, then the text as its own prompt
        self.assertEqual(ports.handed, [Decision("no")])

    def test_a_hook_that_never_takes_it_is_3_withdrawn_unanswered(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], hook="ignores")
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial, outcome.reason), (3, False, "gone"))
        self.assertIn(("withdraw", ID), ports.done)
        self.assertEqual(ports.pressed(), [])  # never falls back to keys once handed
        self.assertLessEqual(ports.clock - T0, phone_answer.HAND_OVER + timedelta(seconds=1))

    def test_a_slow_hook_gets_the_hand_over_time(self) -> None:
        # task:2026-12-16/mdv5kr: a hook at the window's lowered priority, on a loaded Mac, took over 5 s
        class Slow(FakePorts):
            def bridge_taken(self, window: str, ask_id: str) -> bool:
                return bool(self.handed) and self.clock - T0 >= timedelta(seconds=12)

        ports = Slow(permission(), ["any"], hook="ignores")
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, ports.handed), (0, [Decision("yes")]))
        self.assertNotIn(("withdraw", ID), ports.done)

    def test_the_budget_holds_the_lock_the_windows_and_the_hand_over(self) -> None:
        hand_over = phone_answer.HAND_OVER.total_seconds()
        within = phone_answer.LOCK_SECONDS + phone_live.SESSIONS_SECONDS + hand_over
        self.assertLessEqual(within, phone_answer.TOTAL_SECONDS)

    def test_taken_just_before_the_withdrawal_counts(self) -> None:
        class Late(FakePorts):
            def bridge_withdraw(self, window: str, ask_id: str) -> bool:
                self.done.append(("withdraw", ask_id))
                return False  # the hook had renamed it already

        ports = Late(permission(), ["any"], hook="ignores")
        self.assertEqual(answer(ports, choice="Yes").exit, 0)

    def test_without_a_waiting_hook_keys_as_before(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")])
        self.assertEqual(answer(ports, choice="Yes").exit, 0)
        self.assertEqual(ports.pressed(), ["1"])
        self.assertEqual(ports.handed, [])

    def test_a_changed_ask_is_never_handed(self) -> None:
        ports = FakePorts(permission(), ["any"], hook="takes", reads=[None])
        self.assertEqual(answer(ports, choice="Yes").reason, "changed")
        self.assertEqual(ports.handed, [])

    def test_refusals_hand_nothing(self) -> None:
        ports = FakePorts(question(), ["any"], hook="takes")
        self.assertEqual(answer(ports, choice="Durian").exit, 4)
        self.assertEqual(ports.handed, [])


class TestHookOnly(unittest.TestCase):
    """An agent whose prompts take no keys, only its hook's answer (agy: lib/agy_asks.py): a choice handed to
    the waiting hook, never a key, never text."""

    reader = replace(CLAUDE, keys=None, shows=None, verifiable=None)

    def test_handed_to_the_waiting_hook(self) -> None:
        for choice, handed in (("Yes", "yes:None"), ("No", "no:None")):
            with self.subTest(choice=choice):
                ports = FakePorts(permission(), ["no screen at all"], reader_=self.reader, hook="takes")
                self.assertEqual(answer(ports, choice=choice).exit, 0)
                self.assertEqual((ports.pressed(), ports.done[-1]), ([], ("hand", handed)))

    def test_no_waiting_hook_is_3_unverifiable_and_nothing_done(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], reader_=self.reader)
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial, outcome.reason), (3, False, "unverifiable"))
        self.assertEqual([kind for kind, _ in ports.done if kind != "lock"], [])

    def test_text_is_refused(self) -> None:
        ports = FakePorts(permission(), ["any"], reader_=self.reader, hook="takes")
        outcome = answer(ports, text="Use another name.")
        self.assertEqual((outcome.exit, outcome.reason), (4, "kind-not-answered"))
        self.assertEqual(ports.handed, [])

    def test_an_unknown_label_is_refused(self) -> None:
        ports = FakePorts(permission(), ["any"], reader_=self.reader, hook="takes")
        self.assertEqual(answer(ports, choice="Always").exit, 4)
        self.assertEqual(ports.handed, [])


def long_permission() -> Ask:
    call = PendingCall("toolu_1", "Bash", {"command": "echo " + "x" * 900}, T0)
    ask = claude_prompts.permission_ask(WINDOW, call, T0)
    assert ask.command
    return ask


class TestLongCommand(unittest.TestCase):
    """A command too long for its body is answered through the agent's hook only: never by keys, even when a
    screen check would pass."""

    def test_handed_to_the_waiting_hook(self) -> None:
        for choice, handed in (("Yes", "yes:None"), ("No", "no:None")):
            with self.subTest(choice=choice):
                ports = FakePorts(long_permission(), ["any"], hook="takes")
                self.assertEqual(answer(ports, choice=choice).exit, 0)
                self.assertEqual((ports.pressed(), ports.done[-1]), ([], ("hand", handed)))

    def test_no_waiting_hook_is_3_unverifiable_and_no_key(self) -> None:
        reader = replace(
            CLAUDE, shows=lambda _ask, _screen: True
        )  # a screen check that would let keys through
        for text in (None, "Use a shorter one."):
            with self.subTest(text=text):
                ports = FakePorts(long_permission(), ["any"], reader_=reader)
                outcome = answer(ports, choice=None if text else "Yes", text=text)
                self.assertEqual((outcome.exit, outcome.partial, outcome.reason), (3, False, "unverifiable"))
                self.assertEqual(
                    [kind for kind, _ in ports.done if kind != "lock"], []
                )  # no key, no note, no hand


class TestRefusedTextAndFailures(unittest.TestCase):
    def test_text_send_refuses_from_the_relay_is_4(self) -> None:
        for text in ("/model opus", "!rm -rf x", " #remember", "x" * 2001, "  "):
            with self.subTest(text=text[:12]):
                ports = FakePorts(permission(), [screen("perm-digit-shown")])
                self.assertEqual(answer(ports, text=text).exit, 4)
                self.assertEqual(ports.done, [("lock", "10.0")])  # not noted, nothing pressed

    def test_window_gone_mid_answer_is_3_partial_only_after_a_key(self) -> None:
        class Vanishing(FakePorts):
            def press(self, window: str, key: str) -> None:
                if self.pressed():
                    raise LookupError("no window")
                super().press(window, key)

        keys = AnswerKeys(
            yes=("1",), no=("n",), text_pick=("t",), text_submit=("Enter",), question=lambda n: (str(n),)
        )
        reader = AskReader(read=CLAUDE.read, watch=CLAUDE.watch, keys=keys, shows=lambda ask, text: True)
        ports = Vanishing(permission(), ["any"], reader_=reader)
        outcome = answer(ports, text="later")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))

        class GoneAtOnce(FakePorts):
            def press(self, window: str, key: str) -> None:
                raise subprocess.CalledProcessError(1, "tmux")

        at_once = GoneAtOnce(permission(), [screen("perm-digit-shown")])
        outcome = answer(at_once, choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial), (3, False))


class TestUnexpectedErrors(unittest.TestCase):
    def test_read_ask_raising_before_any_key_is_3_not_partial(self) -> None:
        class BadRecord(FakePorts):
            def read_ask(self, window: str) -> tuple[str, Ask] | None:
                raise OverflowError("timestamp out of range: secret screen text")

        outcome = answer(BadRecord(permission(), [screen("perm-digit-shown")]), choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial, outcome.error), (3, False, outcome.error))
        self.assertIn("OverflowError", outcome.error or "")
        self.assertNotIn("secret", outcome.error or "")  # the class only, never the message

    def test_confirm_wait_raising_after_a_key_is_3_partial(self) -> None:
        class FailsAfterKey(FakePorts):
            def read_ask(self, window: str) -> tuple[str, Ask] | None:
                if self.pressed():
                    raise ValueError("bad statusUpdatedAt")
                return (ID, self.ask)

        ports = FailsAfterKey(permission(), [screen("perm-digit-shown"), screen("perm-digit-after-1")])
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))
        self.assertEqual(ports.pressed(), ["1"])

    def test_asks_raising_is_3_not_partial(self) -> None:
        class NoSessions(FakePorts):
            def asks(self) -> Mapping[str, tuple[str, Ask]]:
                raise TypeError("pid is not a number")

        outcome = answer(NoSessions(permission(), ["x"]), choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial, outcome.error), (3, False, outcome.error))
        self.assertIn("TypeError", outcome.error or "")

    def test_windows_unread_is_1_nothing_typed_never_gone(self) -> None:
        # task:2026-12-16/mdv5kr: a loaded Mac's sessions read ran out of time, and the answer said gone of an
        # ask its hook still held, so the phone sent its Allow to the Mac
        class Unread(FakePorts):
            def asks(self) -> Mapping[str, tuple[str, Ask]]:
                raise phone_answer.WindowsUnread("bosun sessions --json took over 20 s")

        ports = Unread(permission(), [screen("perm-digit-shown")])
        outcome = answer(ports, choice="Yes")
        self.assertEqual(
            (outcome.exit, outcome.partial, ports.pressed()), (phone_answer.NOT_LOCKED, False, [])
        )
        self.assertIn("took over 20 s; nothing typed", outcome.error or "")

    def test_changed_ask_leaves_no_note(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], reads=[None])
        self.assertEqual(answer(ports, text="skip it").exit, 3)
        self.assertNotIn("note", [kind for kind, _ in ports.done])

    def test_screen_checked_before_each_key_of_a_step(self) -> None:
        keys = AnswerKeys(
            yes=("1", "Enter"), no=("n",), text_pick=("t",), text_submit=(), question=lambda n: (str(n),)
        )
        reader = AskReader(read=CLAUDE.read, watch=CLAUDE.watch, keys=keys, shows=claude_prompts.screen_shows)
        ports = FakePorts(
            permission(), [screen("perm-digit-shown"), screen("perm-digit-after-1")], reader_=reader
        )
        outcome = answer(ports, choice="Yes")
        self.assertEqual((outcome.exit, outcome.partial), (3, True))
        self.assertEqual(ports.pressed(), ["1"])  # Enter never pressed into what replaced the prompt


def namespace(choice: str | None = None, text: str | None = None, json: bool = True) -> argparse.Namespace:
    return argparse.Namespace(id=ID, choice=choice, text=text, json=json)


class TestAnswerCommand(unittest.TestCase):
    def run_command(self, ports: object, args: argparse.Namespace, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
            code = phone_live.answer_command({}, args, ports)  # type: ignore[arg-type]
        return code, out.getvalue(), err.getvalue()

    def test_json_is_printed(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown")], locked=False)
        code, out, _ = self.run_command(ports, namespace(choice="Yes"))
        self.assertEqual((code, json.loads(out)["exit"], json.loads(out)["id"]), (1, 1, ID))

    def test_without_json_the_error_goes_to_stderr(self) -> None:
        ports = FakePorts(question(), [screen("q-digit-shown")])
        code, out, err = self.run_command(ports, namespace(choice="Durian", json=False))
        self.assertEqual((code, out), (4, ""))
        self.assertIn("not one of the question's options", err)

    def test_text_is_read_from_stdin_without_its_newline(self) -> None:
        ports = FakePorts(permission(), [screen("perm-digit-shown"), screen("perm-text-after-pick")])
        ports.takes_input_after = 1
        code, _, _ = self.run_command(ports, namespace(text="-"), stdin="skip it\n")
        self.assertEqual(code, 0)
        self.assertEqual(ports.done[-1], ("paste", "skip it"))

    def test_anything_escaping_still_prints_json(self) -> None:
        class Broken(FakePorts):
            def lock(self, timeout: float) -> bool:
                raise RuntimeError("lock folder gone")

        code, out, _ = self.run_command(Broken(permission(), ["x"]), namespace(choice="Yes"))
        self.assertEqual((code, json.loads(out)["exit"], json.loads(out)["partial"]), (3, 3, False))

    def test_an_unexpected_error_s_traceback_goes_to_stderr_never_into_the_json(self) -> None:
        """The JSON names the class only (it may reach the phone); the traceback, with its message, is for the
        relay's log."""

        class Broken(FakePorts):
            def lock(self, timeout: float) -> bool:
                raise RuntimeError("lock folder gone")

        code, out, err = self.run_command(Broken(permission(), ["x"]), namespace(choice="Yes"))
        self.assertEqual(code, 3)
        self.assertNotIn("lock folder gone", out)
        self.assertIn("Traceback", err)
        self.assertIn("RuntimeError: lock folder gone", err)

        class BadKeys(FakePorts):
            def press(self, window: str, key: str) -> None:
                raise OverflowError("secret screen text")

        code, out, err = self.run_command(
            BadKeys(permission(), [screen("perm-digit-shown")]), namespace(choice="Yes")
        )
        self.assertEqual(code, 3)
        self.assertNotIn("secret", out)
        self.assertIn("OverflowError: secret screen text", err)

    def test_windows_unreadable_before_any_key_is_3_not_partial(self) -> None:
        class Unreadable(FakePorts):
            def asks(self) -> Mapping[str, tuple[str, Ask]]:
                raise OSError("tmux is gone")

        code, out, _ = self.run_command(Unreadable(permission(), ["x"]), namespace(choice="Yes"))
        self.assertEqual((code, json.loads(out)["partial"]), (3, False))


class TestLivePorts(unittest.TestCase):
    """phone_live's ports: the text is bosun's paste, never the phone's, whatever the relay's mark says."""

    def test_text_lands_on_the_pasted_list_not_the_phone_list(self) -> None:
        state = Path(tempfile.mkdtemp())
        environ = {"BOSUN_STATE_DIR": str(state), "BOSUN_VIA_RELAY": "1", "PATH": os.environ.get("PATH", "")}
        with (
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch("phone_live.subprocess.run") as run,
        ):
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            ports = phone_live.LivePorts(os.environ)
            ports.note(WINDOW, "skip it")
            self.assertTrue(ports.paste(WINDOW, "skip it"))
        argv, kwargs = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(argv[1:], ["send", "--no-item", WINDOW, "-"])
        self.assertEqual(kwargs["input"], "skip it")
        self.assertNotIn("BOSUN_VIA_RELAY", kwargs["env"])  # send notes it as bosun's paste, too
        now = datetime.now(UTC)
        self.assertIn(activity.prompt_hash("skip it"), events.pasted_hashes(state, WINDOW, now))
        self.assertEqual(events.phone_hashes(state, WINDOW, now), set())

    def test_reads_stay_within_the_answers_budget(self) -> None:
        """Each read gets at most 10 s (the windows 20 s) and never past the answer's 50 s; with nothing left
        it is not run."""
        ports = phone_live.LivePorts({"BOSUN_STATE_DIR": "/nonexistent"})
        with mock.patch("phone_live.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "[]", "")
            ports.deadline = time.monotonic() + 3
            ports.tmux("list-windows")
            self.assertLessEqual(run.call_args.kwargs["timeout"], 3)
            ports.deadline = time.monotonic() + 300
            self.assertEqual(ports.entries(), [])
            self.assertEqual(run.call_args.kwargs["timeout"], phone_live.SESSIONS_SECONDS)
            ports.deadline = time.monotonic() - 1
            calls = run.call_count
            with self.assertRaises(subprocess.TimeoutExpired):
                ports.tmux("list-windows")
            with self.assertRaises(phone_answer.WindowsUnread):  # never no windows (task:2026-12-16/mdv5kr)
                ports.entries()
            self.assertEqual(run.call_count, calls)

    def test_the_bridge_goes_by_the_asks_own_key_and_session(self) -> None:
        state = Path(tempfile.mkdtemp())
        ports = phone_live.LivePorts({"BOSUN_STATE_DIR": str(state)})
        ports.harness[WINDOW] = "claude"
        self.assertFalse(ports.bridge_waiting(WINDOW, ID))  # an ask it never read
        ports.calls[ID] = ("toolu_1", "session-1")
        self.assertFalse(ports.bridge_waiting(WINDOW, ID))
        prompt_bridge.request(state, WINDOW, "toolu_1", "session-1", "Bash")
        self.assertTrue(ports.bridge_waiting(WINDOW, ID))
        ports.bridge_hand(WINDOW, ID, Decision("yes"))
        self.assertFalse(ports.bridge_taken(WINDOW, ID))
        self.assertEqual(prompt_bridge.claim(state, WINDOW, "toolu_1", "session-1"), Decision("yes"))
        prompt_bridge.clear(state, WINDOW, "toolu_1")  # the hook printed and left: its receipt stays
        self.assertFalse(ports.bridge_withdraw(WINDOW, ID))  # read: it had it
        ports.harness[WINDOW] = "codex"  # an agent with no hook of its own
        self.assertFalse(ports.bridge_waiting(WINDOW, ID))
        with self.assertRaises(LookupError):
            ports.bridge_hand(WINDOW, ID, Decision("yes"))

    def test_target_is_the_window_id_by_exact_name(self) -> None:
        env = {"BOSUN_STATE_DIR": "/nonexistent", "BOSUN_SESSION_NAME": "acme", "BOSUN_TMUX_SOCKET": "sock"}
        listing = "@1\tacme-api-2\n@7\tacme-api\n"
        with mock.patch("phone_live.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, listing, "")
            ports = phone_live.LivePorts(env)
            self.assertEqual(ports.target(WINDOW), "@7")
            self.assertEqual(run.call_args.args[0][:5], ["tmux", "-L", "sock", "list-windows", "-t"])
            self.assertEqual(run.call_args.args[0][5], "=acme")
            with self.assertRaises(LookupError):
                ports.target("acme-web")
            self.assertEqual(ports.screen("acme-web"), "")  # no window shows no prompt

    def test_press_sends_the_key_to_the_window_id(self) -> None:
        with mock.patch("phone_live.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "@7\tacme-api\n", "")
            phone_live.LivePorts({"BOSUN_STATE_DIR": "/nonexistent"}).press(WINDOW, "Escape")
        self.assertEqual(run.call_args.args[0], ["tmux", "send-keys", "-t", "@7", "Escape"])

    def test_the_send_stays_inside_the_answers_budget(self) -> None:
        self.assertLess(phone_answer.TOTAL_SECONDS, 60)  # the relay kills an answer at 60 s
        with mock.patch("phone_live.subprocess.run") as run, mock.patch("phone_live.time.monotonic") as clock:
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            clock.return_value = 1000.0
            ports = phone_live.LivePorts({"BOSUN_STATE_DIR": "/nonexistent"})
            self.assertTrue(ports.paste(WINDOW, "x"))
            self.assertEqual(run.call_args.kwargs["timeout"], phone_live.SEND_SECONDS)
            self.assertEqual(run.call_args.kwargs["env"]["BOSUN_SEND_WAIT_SECONDS"], "25")
            clock.return_value = 1000.0 + phone_answer.TOTAL_SECONDS - 12  # 12 s left of the budget
            self.assertTrue(ports.paste(WINDOW, "x"))
            self.assertEqual(run.call_args.kwargs["timeout"], 12)
            self.assertEqual(run.call_args.kwargs["env"]["BOSUN_SEND_WAIT_SECONDS"], "7")
            clock.return_value = 1000.0 + phone_answer.TOTAL_SECONDS
            run.reset_mock()
            self.assertFalse(ports.paste(WINDOW, "x"))  # nothing left: no send at all
            run.assert_not_called()

    def test_a_failed_send_is_no_paste(self) -> None:
        with mock.patch("phone_live.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, "", "bosun: window is waiting")
            self.assertFalse(phone_live.LivePorts({"BOSUN_STATE_DIR": "/nonexistent"}).paste(WINDOW, "x"))
            run.side_effect = subprocess.TimeoutExpired("bosun", 1)
            self.assertFalse(phone_live.LivePorts({"BOSUN_STATE_DIR": "/nonexistent"}).paste(WINDOW, "x"))


class TestPlan(unittest.TestCase):
    def test_find_by_rebuilt_id(self) -> None:
        asks = {ID: (WINDOW, permission())}
        self.assertEqual(phone_answer.find(ID, asks), (ID, (WINDOW, permission())))
        self.assertIsNone(phone_answer.find("x", asks))

    def test_plan_of_a_permission_text(self) -> None:
        planned = phone_answer.plan((ID, (WINDOW, permission())), None, "no", CLAUDE_KEYS)
        assert isinstance(planned, phone_answer.Plan)
        self.assertEqual(planned.steps, (phone_answer.Press(("4",)), phone_answer.Prompt("no")))


if __name__ == "__main__":
    unittest.main()
