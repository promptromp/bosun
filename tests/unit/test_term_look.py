"""The installer's look: lib/term_look.py, lib/look.sh and get.sh's own copy draw the same lines."""

from __future__ import annotations

import io
import subprocess
import unittest
from pathlib import Path

import term_look


ROOT = Path(__file__).resolve().parents[2]
UTF8 = {"LANG": "en_US.UTF-8"}
PLAIN = {"LANG": "C"}


def functions(source: str) -> str:
    """<source>'s functions: get.sh ends with `main "$@"`, left out as tests/unit/test_get_sh.py does."""
    text = (ROOT / source).read_text()
    return text.removesuffix('main "$@"\n') if source == "get.sh" else text


def sh(source: str, script: str, **env: str) -> str:
    """<script> run by /bin/sh after <source>'s functions, as a pipe would show it (TERM set, since /bin/sh
    takes it unset as dumb)."""
    done = subprocess.run(
        ["/bin/sh", "-c", f"{functions(source)}\n{script}"],
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "TERM": "xterm-256color", **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


class TwinsTest(unittest.TestCase):
    """Each helper of the sh copies prints what its Python one says, in colour and without, UTF-8 or not."""

    LINES = (
        ("look_heading 'Setting up'", term_look.heading("Setting up")),
        (
            "look_heading 'The plan' 'nothing has changed yet'",
            term_look.heading("The plan", "nothing has changed yet"),
        ),
        ("look_detail 'into ~/.local/share'", term_look.detail("into ~/.local/share")),
    )
    SH_ONLY = (
        ("look_ok git", term_look.ok("git")),
        ("look_todo 'GitHub CLI not logged in'", term_look.todo("GitHub CLI not logged in")),
        ("look_later 'its login is checked later'", term_look.later("its login is checked later")),
        ("look_fail 'missing: tmux'", term_look.fail("missing: tmux")),
    )

    def check(self, source: str, cases: tuple[tuple[str, str], ...]) -> None:
        for script, said in cases:
            for env, color, unicode in (
                (UTF8, False, True),
                (PLAIN, False, False),
                ({**UTF8, "BOSUN_COLOR": "1"}, True, True),
                ({**PLAIN, "BOSUN_COLOR": "1", "NO_COLOR": "1"}, False, False),
            ):
                with self.subTest(source=source, script=script, env=env):
                    run = "look_init; " + script if source == "get.sh" else script
                    self.assertEqual(sh(source, run, **env), term_look.render(said, color, unicode) + "\n")

    def test_look_sh_draws_as_term_look(self) -> None:
        self.check("lib/look.sh", self.LINES + self.SH_ONLY)

    def test_get_sh_draws_as_term_look(self) -> None:
        self.check("get.sh", self.LINES)


class RenderTest(unittest.TestCase):
    def test_without_colour_or_utf_8_it_is_plain_ascii(self) -> None:
        text = term_look.render(term_look.heading("The plan", "nothing has changed yet"), False, False)
        self.assertEqual(text, "==> The plan - nothing has changed yet")
        self.assertEqual(term_look.render(term_look.ok("git"), False, False), "    + git")
        self.assertEqual(term_look.render(term_look.fail("x"), False, False), "    x x")
        self.assertEqual(term_look.render("a … b", False, False), "a ... b")

    def test_outside_utf_8_only_the_marks_change_and_a_path_is_shown_as_it_is(self) -> None:
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        term_look.say(term_look.ok("~/Development/café — Acme\u2019s Mac"), out, PLAIN)
        out.seek(0)
        self.assertEqual(out.read(), "    + ~/Development/café — Acme\u2019s Mac\n")

    def test_a_terminal_that_cannot_write_the_marks_gets_ascii_and_no_error(self) -> None:
        out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        self.assertFalse(term_look.wants_unicode(out, UTF8))
        term_look.say(term_look.ok("naïve") + " " + term_look.step_bar(1, 4), out, UTF8)
        out.seek(0)
        self.assertEqual(out.read(), "    + na?ve " + "=" * term_look.BAR_WIDTH + "\n")

    def test_colour_only_for_a_terminal_or_a_parent_that_shows_one(self) -> None:
        tty, pipe = io.StringIO(), io.StringIO()
        tty.isatty = lambda: True  # type: ignore[method-assign]
        self.assertTrue(term_look.wants_color(tty, {}))
        self.assertFalse(term_look.wants_color(tty, {"NO_COLOR": "1"}))
        self.assertFalse(term_look.wants_color(tty, {"TERM": "dumb"}))
        self.assertFalse(term_look.wants_color(pipe, {}))
        self.assertTrue(term_look.wants_color(pipe, {term_look.COLOR_ENV: "1"}))
        self.assertFalse(term_look.wants_color(pipe, {term_look.COLOR_ENV: "1", "NO_COLOR": "1"}))

    def test_the_step_bar_fills_as_the_questions_go(self) -> None:
        def plain(step: int) -> str:
            return term_look.render(term_look.step_bar(step, 6), False, True)

        self.assertEqual(plain(3), term_look.BAR * term_look.BAR_WIDTH)
        bar = term_look.step_bar(3, 6)
        self.assertEqual(bar.count(term_look.BAR), term_look.BAR_WIDTH)
        self.assertTrue(bar.startswith(term_look.CYAN + term_look.BAR * 9))

    def test_the_closing_commands_line_up(self) -> None:
        rows = term_look.commands((("Watch it", "bosun attach"), ("Its health", "bosun doctor")))
        plain = [term_look.render(row, False, True) for row in rows]
        self.assertEqual(plain, ["  Watch it    bosun attach", "  Its health  bosun doctor"])


if __name__ == "__main__":
    unittest.main()
