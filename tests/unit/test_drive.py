"""tests/sandbox/drive.py's walk of a wizard by its questions, against a stand-in wizard that draws its
screens with the real wizard's header and terminal (lib/init_wizard.py, lib/init_terminal.py): the walk
passes when it names every question in order, and fails at once, saying how, when a question is new to
it, gone, or the last of more; and --screens keeps each screen as the terminal got it."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import init_terminal
import init_wizard


ROOT = Path(__file__).resolve().parents[2]
DRIVE = ROOT / "tests" / "sandbox" / "drive.py"
LIB = Path(init_wizard.__file__).parent
# Asks each title given as an argument, one screen each with the wizard's header, a key each, then the plan.
WIZARD = f"""
import sys
sys.path.insert(0, {str(LIB)!r})
from {init_terminal.__name__} import TerminalUi
from {init_wizard.__name__} import footer, header
titles = sys.argv[1:]
ui = TerminalUi()
for number, title in enumerate(titles, 1):
    ui.show("\\n".join([*header(number, len(titles), title), *footer("(enter) next")]))
    ui.key()
ui.show("The plan: nothing has changed yet")
ui.key()
print("set up")
"""


def answered(walk: list[str]) -> list[str]:
    """The steps of a walk of <walk>: each question answered with Enter, then the plan accepted."""
    return [
        *(part for title in walk for part in (f"?{title}", "<enter>")),
        "nothing has changed yet",
        "y",
        "set up",
        "",
    ]


def walked(
    steps: list[str], asked: list[str], screens: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """drive.py taking <steps> through a wizard that asks <asked>."""
    with tempfile.TemporaryDirectory() as tmp:
        kept = ["--screens", str(screens)] if screens else []
        command = [sys.executable, "-c", WIZARD, *asked]
        return subprocess.run(
            [sys.executable, str(DRIVE), *kept, f"{tmp}/log", *steps, "--", *command],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )


class TestWalk(unittest.TestCase):
    def test_every_question_in_order_passes(self) -> None:
        result = walked(answered(["One?", "Two?", "Three?"]), ["One?", "Two?", "Three?"])
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_question_new_to_the_walk_fails_it_saying_so(self) -> None:
        result = walked(answered(["One?", "Two?"]), ["One?", "New?", "Two?"])
        self.assertEqual(result.returncode, 1)
        last = result.stdout.strip().splitlines()[-1]
        self.assertIn("the wizard asked 'New?' (step 2 of 3), where the walk expected 'Two?'", last)
        self.assertIn("a question the walk does not know", last)

    def test_a_question_gone_fails_it_naming_the_one_asked_instead(self) -> None:
        result = walked(answered(["One?", "Gone?", "Two?"]), ["One?", "Two?"])
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "'Two?' (step 2 of 2), where the walk expected 'Gone?': that one is gone or moved", result.stdout
        )

    def test_more_questions_after_the_walks_last_fail_it(self) -> None:
        result = walked(answered(["One?", "Two?"]), ["One?", "Two?", "Three?"])
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "'Two?' is the walk's last question, but the wizard has 3 steps: it asks 1 more", result.stdout
        )

    def test_a_step_with_no_keys_leaves_its_screen_to_the_next_step(self) -> None:
        steps = ["?One?", "", "step 1 of 2", "<enter>", *answered(["Two?"])]
        self.assertEqual(walked(steps, ["One?", "Two?"]).returncode, 0)

    def test_the_screen_is_shown_before_what_went_wrong(self) -> None:
        lines = walked(answered(["One?"]), ["Other?"]).stdout.strip().splitlines()
        self.assertIn("Other?", "\n".join(lines[:-1]))
        self.assertTrue(lines[-1].startswith("the walk is off: "), lines[-1])


class TestScreens(unittest.TestCase):
    def test_each_screen_is_kept_as_the_terminal_got_it_and_in_one_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "screens"
            result = walked(answered(["One?", "Two?"]), ["One?", "Two?"], folder)
            self.assertEqual(result.returncode, 0, result.stdout)
            second = (folder / "02.ansi").read_text()
            self.assertIn("step 2 of 2", second)
            self.assertIn("\x1b[1;36mTwo?", second)  # the title in the wizard's accent
            page = (folder / "screens.html").read_text()
            self.assertIn("step 1 of 2: One?", page)
            self.assertIn('<span style="font-weight:bold;color:#00a6b2">Two?</span>', page)
            self.assertNotIn("\x1b", page)


if __name__ == "__main__":
    unittest.main()
