"""An agy command held for the phone, at the Mac (lib/agy_hold.py): the border that says so, put up and taken
down again, the model's command shown as data and never run by tmux, and the release that ends the hold
without approving anything."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Sequence
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agy_hold
import prompt_bridge


WINDOW = "repo"
KEY = "call_10971969990992817912"
SESSION = "00000001-0000-4000-8000-000000000001"
SOCKET = "/private/tmp/tmux-501/bosun"
PANE = "%7"
BOUND = "bind-key -T prefix A run-shell -b \"'/opt/bosun/bin/bosun' phone at-mac --pane #{pane_id}\"\n"


class FakeTmux:
    """tmux on a fake server: <keys> its prefix table, <window> the window's own options; every call kept."""

    def __init__(self, keys: str = "", window: dict[str, str] | None = None, refuse: str = "") -> None:
        self.keys, self.window, self.refuse = keys, dict(window or {}), refuse
        self.calls: list[list[str]] = []

    def __call__(self, socket: str, args: Sequence[str]) -> str | None:
        self.calls.append(list(args))
        if self.refuse and self.refuse in args:
            return None
        if list(args[:2]) == ["list-keys", "-T"]:
            return self.keys
        if list(args) == ["show-options", "-gv", "prefix"]:
            return "C-b\n"
        if args[0] == "show-options" and args[1] in ("-w", "-wv"):
            value = self.window.get(args[-1])
            if value is None:
                return ""
            return f"{value}\n" if args[1] == "-wv" else f"{args[-1]} {value}\n"
        return ""

    def sets(self) -> list[list[str]]:
        return [call for call in self.calls if call[0] == "set-option"]


def status(**fields: Any) -> dict[str, Any]:
    return {"socket": SOCKET, "pane": PANE, "status": "busy", **fields}


class BorderTextTest(unittest.TestCase):
    def test_it_says_the_phone_the_time_the_command_and_how_to_answer_here(self) -> None:
        text = agy_hold.border_text("pytest -q tests/", "13:05", "C-b A")
        self.assertIn("for your phone until 13:05", text)
        self.assertIn("pytest -q tests/", text)
        self.assertIn("answer here instead: C-b A", text)

    def test_every_hash_is_doubled_so_tmux_draws_the_command_as_written(self) -> None:
        text = agy_hold.border_text("echo #[fg=black,bg=black] #{pane_id} #(id) a##b", "13:05", "C-b A")
        self.assertIn("echo ##[fg=black,bg=black] ##{pane_id} ##(id) a####b", text)
        self.assertNotRegex(text.replace("##", ""), "#")

    def test_the_command_is_one_line_with_no_control_characters_cut_to_length(self) -> None:
        flat = agy_hold.one_line("echo a\n\techo b\x1b[31m\r\n" + "x" * 200)
        self.assertNotRegex(flat, r"[\x00-\x1f\x7f]")
        self.assertTrue(flat.startswith("echo a echo b [31m x"))
        self.assertEqual(len(flat), agy_hold.COMMAND_CHARS)
        self.assertTrue(flat.endswith("…"))


class ShowTest(unittest.TestCase):
    def test_the_border_goes_up_with_the_command_only_as_the_options_value(self) -> None:
        tmux = FakeTmux(keys=BOUND)
        command = "python3 #(touch /tmp/x) #{pane_id}"
        held = agy_hold.show(status(), WINDOW, command, 900, run=tmux, clock=lambda: 1_000_000.0)
        assert held is not None
        until = time.strftime("%H:%M", time.localtime(1_000_900))
        self.assertEqual(
            tmux.sets(),
            [
                [
                    "set-option", "-p", "-t", PANE, agy_hold.HOLD_OPTION,
                    agy_hold.border_text(command, until, "C-b A"),
                ],
                ["set-option", "-w", "-t", PANE, "pane-border-format", agy_hold.BORDER_FORMAT],
                ["set-option", "-w", "-t", PANE, "pane-border-status", "top"],
            ],
        )  # fmt: skip
        self.assertNotIn("touch", agy_hold.BORDER_FORMAT)
        self.assertEqual(
            held,
            {
                "socket": SOCKET,
                "pane": PANE,
                "since": 1_000_000_000,
                "before": {"pane-border-status": None, "pane-border-format": None},
            },
        )

    def test_without_the_key_the_border_names_the_command(self) -> None:
        tmux = FakeTmux()
        agy_hold.show(status(), WINDOW, "make", 900, run=tmux)
        self.assertIn("answer here instead: bosun phone at-mac repo", tmux.sets()[0][-1])

    def test_the_windows_own_options_are_kept_to_put_back(self) -> None:
        tmux = FakeTmux(window={"pane-border-status": "bottom"})
        held = agy_hold.show(status(), WINDOW, "make", 900, run=tmux)
        assert held is not None
        self.assertEqual(held["before"], {"pane-border-status": "bottom", "pane-border-format": None})

    def test_an_earlier_border_still_up_keeps_what_was_there_before_it(self) -> None:
        earlier = {"socket": SOCKET, "pane": PANE, "since": 1, "before": {"pane-border-status": "bottom"}}
        tmux = FakeTmux(window={"pane-border-status": "top", "pane-border-format": agy_hold.BORDER_FORMAT})
        held = agy_hold.show(status(held=earlier), WINDOW, "make", 900, run=tmux)
        assert held is not None
        self.assertEqual(held["before"], {"pane-border-status": "bottom", "pane-border-format": None})

    def test_no_pane_no_border(self) -> None:
        tmux = FakeTmux()
        self.assertIsNone(agy_hold.show({"status": "busy"}, WINDOW, "make", 900, run=tmux))
        self.assertEqual(tmux.calls, [])

    def test_tmux_refusing_takes_down_what_went_up(self) -> None:
        tmux = FakeTmux(refuse="pane-border-status")
        self.assertIsNone(agy_hold.show(status(), WINDOW, "make", 900, run=tmux))
        self.assertIn(["set-option", "-pu", "-t", PANE, agy_hold.HOLD_OPTION], tmux.calls)

    def test_tmux_missing_is_no_fault(self) -> None:
        def gone(_socket: str, _args: Sequence[str]) -> str | None:
            return None

        self.assertIsNone(agy_hold.show(status(), WINDOW, "make", 900, run=gone))


class TakeDownTest(unittest.TestCase):
    def test_the_windows_options_are_put_back_or_unset(self) -> None:
        tmux = FakeTmux()
        before = {"pane-border-status": "bottom", "pane-border-format": None}
        agy_hold.take_down({"socket": SOCKET, "pane": PANE, "since": 1, "before": before}, run=tmux)
        self.assertEqual(
            tmux.calls,
            [
                ["set-option", "-w", "-t", PANE, "pane-border-status", "bottom"],
                ["set-option", "-wu", "-t", PANE, "pane-border-format"],
                ["set-option", "-pu", "-t", PANE, agy_hold.HOLD_OPTION],
            ],
        )

    def test_nothing_noted_nothing_done(self) -> None:
        tmux = FakeTmux()
        for held in (None, "x", {"pane": PANE}, {"socket": SOCKET, "pane": PANE}):
            agy_hold.take_down(held, run=tmux)
        self.assertEqual(tmux.calls, [])


class StaleTest(unittest.TestCase):
    def test_a_border_is_stale_once_no_hook_waits_and_it_is_old_enough(self) -> None:
        held = {"since": 1_000_000}
        self.assertFalse(agy_hold.stale(held, True, 9_000_000))  # a hook holds it
        # its request not yet written
        self.assertFalse(agy_hold.stale(held, False, 1_000_000 + agy_hold.STALE_MS))
        self.assertTrue(agy_hold.stale(held, False, 1_000_001 + agy_hold.STALE_MS))
        self.assertTrue(agy_hold.stale({"since": "x"}, False, 0))
        self.assertFalse(agy_hold.stale(None, False, 9_000_000))


class ReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name)

    def hold(self) -> dict[str, dict[str, Any]]:
        """A hook holding call KEY of WINDOW: its request, and the windows' status files as agy_state reads
        them."""
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "run_command", {"command": "make"})
        return {WINDOW: {"pane": PANE, "deciding": {"window": WINDOW, "key": KEY}}, "other": {"pane": "%2"}}

    def run_release(self, statuses: dict[str, dict[str, Any]], *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = agy_hold.release_command(self.state, statuses, args)
        return code, out.getvalue(), err.getvalue()

    def test_a_release_is_a_marker_never_an_answer(self) -> None:
        self.hold()
        self.assertTrue(agy_hold.release(self.state, WINDOW, KEY))
        self.assertTrue(agy_hold.released(self.state, WINDOW, KEY))
        self.assertFalse(prompt_bridge.path(self.state, WINDOW, KEY, "answer").exists())
        self.assertIsNone(prompt_bridge.claim(self.state, WINDOW, KEY, SESSION))
        prompt_bridge.clear(self.state, WINDOW, KEY)
        self.assertFalse(agy_hold.released(self.state, WINDOW, KEY))

    def test_no_hold_nothing_released(self) -> None:
        self.assertFalse(agy_hold.release(self.state, WINDOW, KEY))
        self.assertFalse(agy_hold.release(self.state, WINDOW, "../escape"))
        self.assertFalse(agy_hold.released(self.state, WINDOW, KEY))

    def test_a_new_request_drops_a_release_left_from_before(self) -> None:
        self.hold()
        agy_hold.release(self.state, WINDOW, KEY)
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "run_command")
        self.assertFalse(agy_hold.released(self.state, WINDOW, KEY))

    def test_the_command_finds_the_hold_by_window_or_pane(self) -> None:
        self.assertEqual(self.run_release(self.hold(), WINDOW)[0], 0)
        prompt_bridge.clear(self.state, WINDOW, KEY)
        code, out, _ = self.run_release(self.hold(), "--pane", PANE)
        self.assertEqual(code, 0)
        self.assertIn("agy asks about the command in its window now", out)

    def test_the_window_its_hook_names_is_found_too(self) -> None:
        statuses = {"repo-conv": {"pane": PANE, "deciding": {"window": WINDOW, "key": KEY}}}
        prompt_bridge.request(self.state, WINDOW, KEY, SESSION, "run_command")
        self.assertEqual(self.run_release(statuses, WINDOW)[0], 0)

    def test_a_request_esc_left_behind_is_no_hold(self) -> None:
        statuses = self.hold()
        request = prompt_bridge.path(self.state, WINDOW, KEY, "json")
        stale = time.time() - prompt_bridge.FRESH_SECONDS - 1
        os.utime(request, (stale, stale))
        self.assertEqual(self.run_release(statuses, WINDOW)[0], 3)
        self.assertFalse(agy_hold.released(self.state, WINDOW, KEY))

    def test_the_command_says_when_nothing_is_held(self) -> None:
        statuses = self.hold()
        prompt_bridge.clear(self.state, WINDOW, KEY)  # the hook ended: its status file may still say so
        code, out, err = self.run_release(statuses, WINDOW)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("no command waits for the phone there", err)
        self.assertEqual(self.run_release(self.hold(), "--pane", "%2")[0], 3)  # a window that holds nothing

    def test_usage(self) -> None:
        for args in ((), ("--pane",), ("--window", WINDOW), (WINDOW, "extra")):
            with self.subTest(args):
                self.assertEqual(self.run_release(self.hold(), *args)[0], 2)


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class RealTmuxTest(unittest.TestCase):
    """The border on a tmux server of the test's own: the model's command shown as it is, never run."""

    def setUp(self) -> None:
        scratch = tempfile.mkdtemp(prefix="bh", dir="/tmp")  # a socket path must be short
        self.addCleanup(shutil.rmtree, scratch, True)
        self.dir = Path(scratch)
        self.socket = str(self.dir / "s")
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "t", "sleep 120")
        self.addCleanup(self.tmux, "kill-server")
        self.pane = self.tmux("display-message", "-p", "-t", "t", "#{pane_id}").strip()

    def tmux(self, *args: str) -> str:
        command = ["tmux", "-S", self.socket, *args]
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
        return done.stdout

    def test_formats_in_the_command_are_shown_and_run_nothing(self) -> None:
        planted = self.dir / "ran"
        command = f"echo #(touch {planted}) #{{pane_id}} ## end"
        held = agy_hold.show({"socket": self.socket, "pane": self.pane}, WINDOW, command, 900)
        assert held is not None
        shown = self.tmux("display-message", "-p", "-t", self.pane, agy_hold.BORDER_FORMAT)
        # the option's value, not expanded again (tmux draws its doubled # as one, seen with a client on)
        self.assertIn(f"##(touch {planted}) ##{{pane_id}} #### end", shown)
        border = self.tmux("show-options", "-wv", "-t", self.pane, "pane-border-status")
        self.assertEqual(border.strip(), "top")
        self.assertFalse(planted.exists())
        agy_hold.take_down(held)
        self.assertEqual(self.tmux("show-options", "-w", "-t", self.pane).strip(), "")
        self.assertEqual(self.tmux("show-options", "-p", "-t", self.pane).strip(), "")


if __name__ == "__main__":
    unittest.main()
