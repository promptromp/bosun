"""An agent's own screens read as waiting (lib/agent_files.py): a dialog of its own, from its record's
waitingFor, and a screen before its session, which no record tells of (agent_files.start_screen,
`agent_state starting`)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

import agent_files
import agent_state


STARTED = 1_800_000_000.0


class OwnDialogTest(unittest.TestCase):
    def test_a_waiting_record_says_what_it_waits_at(self) -> None:
        cases = [
            (
                {"status": "waiting", "waitingFor": "dialog open"},
                True,
                agent_files.OWN_SCREENS["dialog open"],
            ),
            (
                {"status": "waiting", "waitingFor": "start screen"},
                True,
                agent_files.OWN_SCREENS["start screen"],
            ),
            # Claude Code's default for a tool's prompt, an elicitation, an older Claude Code with no field.
            ({"status": "waiting", "waitingFor": "permission prompt"}, False, agent_files.PROMPT_WORDS),
            ({"status": "waiting", "waitingFor": "input needed"}, False, agent_files.PROMPT_WORDS),
            ({"status": "waiting"}, False, agent_files.PROMPT_WORDS),
            # A dialog's field on a record that no longer waits says nothing.
            ({"status": "idle", "waitingFor": "dialog open"}, False, agent_files.PROMPT_WORDS),
            (None, False, agent_files.PROMPT_WORDS),
            # A command bosun's hook holds for the phone: the phone answers it, so it is no screen of its own.
            ({"status": "waiting", "waitingFor": "phone hook"}, False, agent_files.PHONE_HOOK_WORDS),
            ({"status": "busy", "waitingFor": "phone hook"}, False, agent_files.PROMPT_WORDS),
        ]
        for record, own, words in cases:
            with self.subTest(record=record):
                self.assertEqual(agent_files.at_own_dialog(record), own)
                self.assertEqual(agent_files.waits_at(record), words)

    def test_the_phone_hook_words_say_the_command_has_not_started(self) -> None:
        """agy's screen says the command runs while the hook holds it: the words say why it waits, and where
        the answer is (task:2026-12-16/5x1t6d)."""
        record = {"status": "waiting", "waitingFor": agent_files.PHONE_HOOK}
        self.assertTrue(agent_files.at_phone_hook(record))
        words = agent_files.waits_at(record)
        self.assertTrue(words.startswith("your phone"))
        self.assertIn("has not started", words)
        self.assertIn("bosun phone at-mac", words)  # task:2026-12-16/jz0ta4: answered at the Mac too

    def test_the_words_never_name_what_the_screen_shows(self) -> None:
        for words in agent_files.OWN_SCREENS.values():
            self.assertIn("only you can answer", words)


class StartScreenTest(unittest.TestCase):
    def test_an_agent_without_a_record_waits_at_its_start_screen_after_a_while(self) -> None:
        settle = agent_files.START_SCREEN_SECONDS
        self.assertIsNone(agent_files.start_screen("claude", 41, STARTED, STARTED + settle - 1))
        shown = agent_files.start_screen("claude", 41, STARTED, STARTED + settle)
        assert shown is not None
        self.assertEqual(
            {k: shown[k] for k in ("pid", "harness", "status", "waitingFor", "sessionId", "transcript")},
            {
                "pid": 41,
                "harness": "claude",
                "status": "waiting",
                "waitingFor": agent_files.START_SCREEN,
                "sessionId": None,
                "transcript": None,
            },
        )
        # Since the agent started: the wait is counted from its launch.
        self.assertEqual(shown["statusUpdatedAt"], int(STARTED * 1000))
        self.assertTrue(agent_files.at_own_dialog(shown))

    def test_an_agent_bosun_did_not_start_is_one_at_once(self) -> None:
        """An agent typed in a window's shell (task:2026-12-21/srf21m): no settling makes it bosun's."""
        shown = agent_files.start_screen("agy", 41, STARTED, STARTED + 1, outside=True)
        assert shown is not None
        self.assertEqual((shown["status"], shown["waitingFor"]), ("waiting", agent_files.STARTED_OUTSIDE))
        self.assertEqual(shown["statusUpdatedAt"], int(STARTED * 1000))
        self.assertTrue(agent_files.at_own_dialog(shown))
        self.assertIn("bosun refresh", agent_files.waits_at(shown))
        # One that has gone (its start unknown) is none.
        self.assertIsNone(agent_files.start_screen("agy", 41, None, STARTED + 1, outside=True))

    def test_an_unknown_start_is_no_wait(self) -> None:
        self.assertIsNone(agent_files.start_screen("claude", 41, None, STARTED))

    def test_the_command(self) -> None:
        with (
            mock.patch.object(agent_files, "process_start", return_value=STARTED),
            mock.patch("agent_state.time.time", return_value=STARTED + 60),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["starting", "claude", "41"]), 0)
        self.assertIn('"waitingFor": "start screen"', printed.call_args.args[0])
        with (
            mock.patch.object(agent_files, "process_start", return_value=STARTED),
            mock.patch("agent_state.time.time", return_value=STARTED + 5),
        ):
            self.assertEqual(agent_state.main(["starting", "claude", "41"]), agent_files.NOT_FOUND)
        with mock.patch("builtins.print"):
            self.assertEqual(agent_state.main(["starting", "nope", "41"]), agent_files.USAGE)
            self.assertEqual(agent_state.main(["starting", "claude", "x"]), agent_files.USAGE)

    def test_the_command_names_an_agent_bosun_did_not_start(self) -> None:
        outside = agent_files.LaunchSettings(None, None, False)
        with (
            mock.patch.object(agent_state.AGENTS["agy"], "launch_settings", return_value=outside),
            mock.patch.object(agent_files, "process_start", return_value=STARTED),
            mock.patch("agent_state.time.time", return_value=STARTED + 5),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["starting", "agy", "41"]), 0)
        self.assertIn('"waitingFor": "started outside bosun"', printed.call_args.args[0])

    def test_an_agent_with_a_record_of_its_own_is_at_its_start_screen_however_started(self) -> None:
        """A Claude typed in a window's shell gets a record of its own once past its start screen."""
        typed = agent_files.LaunchSettings(None, None, False)
        with (
            mock.patch.object(agent_state.AGENTS["claude"], "launch_settings", return_value=typed),
            mock.patch.object(agent_files, "process_start", return_value=STARTED),
            mock.patch("agent_state.time.time", return_value=STARTED + 60),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["starting", "claude", "41"]), 0)
        self.assertIn('"waitingFor": "start screen"', printed.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
