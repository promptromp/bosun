"""Codex's approval of edits (lib/codex_asks.py, and lib/codex_state.py's record): the patch of the unanswered
call, the files its dialog shows, the record that reads waiting and names them, and the card the phone shows
and never answers (decided 2026-12-16: at the Mac, as Claude Code's Edit), over the screens and session files
Codex 0.178.0 wrote (tests/sandbox/live.sh's adopt-facts, its edits probe)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_asks
import codex_state
import phone_answer
import phone_live
import phone_words
from agent_files import Ask
from codex_asks import Pending, Turn
from test_codex_asks import APPROVAL, WINDOW, rollout, screen
from test_phone_answer import ID, FakePorts


ONE = "/Users/admin/fx-edit-1.txt"
TWO = ("/Users/admin/fx-edit-2.txt", "/Users/admin/fx-edit-3.txt")
EDITS = screen("edits-0.178.0.txt")
EDITS_TWO = screen("edits-two-0.178.0.txt")
NOW = datetime(2026, 12, 16, 17, 0, tzinfo=UTC)


def edits_record(files: tuple[str, ...] = TWO) -> dict[str, Any]:
    pending = Pending("call_2", 1_700_000_005_000, (), (files,))
    found = codex_asks.edits_fields(pending, files)
    return {"status": "waiting", "sessionId": "s-1", "statusUpdatedAt": 1_700_000_005_000, **found}


def edits_card(files: tuple[str, ...] = TWO) -> Ask:
    ask = codex_asks.read_ask(edits_record(files), Path("/nonexistent"), WINDOW)
    assert ask is not None
    return ask


class PatchTest(unittest.TestCase):
    def test_the_unanswered_call_names_its_patch_s_files(self) -> None:
        (one,) = codex_asks.unanswered(rollout("edits-0.178.0.jsonl"))
        self.assertEqual((one.commands, one.patches), ((), ((ONE,),)))
        (two,) = codex_asks.unanswered(rollout("edits-two-0.178.0.jsonl"))
        self.assertEqual(two.patches, (TWO,))

    def test_every_kind_of_file_a_patch_names(self) -> None:
        patch = "*** Begin Patch\n*** Add File: a\n+x\n*** Update File: b\n@@\n"
        patch += "*** Delete File: c\n*** End Patch"
        self.assertEqual(codex_asks.patch_files(patch), ("a", "b", "c"))
        own = {"type": "custom_tool_call", "name": "apply_patch", "input": patch}
        self.assertEqual(codex_asks.call_patches(own), (("a", "b", "c"),))
        by_name = {"type": "custom_tool_call", "input": "tools.apply_patch(p)"}  # no string: nothing read
        self.assertEqual(codex_asks.call_patches(by_name), ())


class EditsScreenTest(unittest.TestCase):
    def test_the_recorded_dialogs_show_their_files(self) -> None:
        self.assertEqual(codex_asks.shown_edits(EDITS), (ONE,))
        self.assertEqual(codex_asks.shown_edits(EDITS_TWO), TWO)
        self.assertEqual(codex_asks.shown_edits(screen("edits-short-0.178.0.txt")), TWO)  # a short pane
        self.assertEqual(codex_asks.shown_edits(screen("edits-0.178.0.ansi")), (ONE,))  # with its colours

    def test_a_wrapped_destination_is_joined_again(self) -> None:
        wrapped = EDITS_TWO.replace("/Users/admin/fx-edit-2.txt", "/Users/admin/fx-\nedit-2.txt")
        self.assertEqual(codex_asks.shown_edits(wrapped), TWO)

    def test_no_other_screen_shows_edits(self) -> None:
        for name in ("edits-cancelled-0.178.0.txt", "approval-0.178.0.txt", "question-plan-0.178.0.txt"):
            with self.subTest(name=name):
                self.assertIsNone(codex_asks.shown_edits(screen(name)))

    def test_an_edits_dialog_is_no_command_s(self) -> None:
        self.assertIsNone(codex_asks.shown_command(EDITS))
        # an older command dialog above it never lends its command to the edits dialog's keys
        self.assertIsNone(codex_asks.shown_command(APPROVAL + EDITS))
        self.assertEqual(codex_asks.shown_edits(APPROVAL + EDITS), (ONE,))

    def test_the_files_name_one_call_or_nothing(self) -> None:
        turn = codex_asks.read_turn(rollout("edits-two-0.178.0.jsonl"))
        found = codex_asks.asked_fields(EDITS_TWO, turn)
        self.assertEqual(found["askedEdits"], list(TWO))
        self.assertEqual(found["askedCall"], turn.pending[0].call_id)
        self.assertNotIn("askedCommand", found)
        # the one call that patches: the dialog's files, whatever the patch named (a relative path, say)
        self.assertEqual(codex_asks.asked_fields(EDITS, turn)["askedEdits"], [ONE])
        other = Pending("call_9", None, (), (("../fx-edit-1.txt",),))
        found = codex_asks.asked_fields(EDITS_TWO, Turn((other, turn.pending[0])))
        self.assertEqual(found["askedCall"], turn.pending[0].call_id)  # of two, the one naming those files
        twice = Turn((turn.pending[0], Pending("call_9", None, (), (tuple(reversed(TWO)),))))
        self.assertEqual(codex_asks.asked_fields(EDITS_TWO, twice), {})
        self.assertEqual(codex_asks.asked_fields(EDITS, Turn((other, turn.pending[0]))), {})


class EditsRecordTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        environment = mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": temp.name})
        environment.start()
        self.addCleanup(environment.stop)

    def test_the_edits_dialog_reads_waiting_and_names_its_files(self) -> None:
        with mock.patch.object(codex_state, "window_screen", return_value=EDITS_TWO):
            found = codex_state.asking(rollout("edits-two-0.178.0.jsonl"), WINDOW)
        self.assertEqual((found["status"], found["askedEdits"]), ("waiting", list(TWO)))


class EditsCardTest(unittest.TestCase):
    def test_the_card_names_the_files_and_the_phone_never_answers_it(self) -> None:
        ask = edits_card()
        self.assertEqual((ask.kind, ask.tool), ("permission", codex_asks.EDITS_TOOL))
        self.assertEqual(ask.body, "\n".join(TWO))
        self.assertIn(WINDOW, ask.title)
        self.assertFalse(codex_asks.READER.answerable(ask))
        self.assertFalse(codex_asks.screen_shows(ask, EDITS_TWO))

    def test_the_phone_shows_it_at_the_mac_with_why(self) -> None:
        shown = phone_live._ask_of(edits_record(), "codex", Path("/nonexistent"), WINDOW, NOW)
        assert shown is not None
        self.assertEqual((shown.kind, shown.yes, shown.no), ("dialog", None, None))
        self.assertEqual(shown.effect, codex_asks.EDITS_AT_THE_MAC)
        self.assertEqual(shown.body, "\n".join(TWO))
        self.assertFalse(phone_words.answerable(shown))  # nor does the orchestrator's chat list it to answer

    def test_allow_presses_nothing(self) -> None:
        ask = edits_card()
        ports = FakePorts(ask, [EDITS_TWO], reader_=codex_asks.READER, reads=[(ID, ask), None])
        self.assertNotEqual(phone_answer.answer(ID, "Allow", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), [])


if __name__ == "__main__":
    unittest.main()
