"""tests/sandbox/drive.py's walk of a wizard by its questions, against a stand-in wizard that draws its
screens with the real wizard's header and terminal (lib/init_wizard.py, lib/init_terminal.py): the walk
passes when it names every question in order, and fails at once, saying how, when a question is new to
it, gone, or the last of more; and --screens keeps each screen as the terminal got it."""

from __future__ import annotations

import importlib.util
import io
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Self
from unittest import mock

import init_terminal
import init_wizard


ROOT = Path(__file__).resolve().parents[2]
DRIVE = ROOT / "tests" / "sandbox" / "drive.py"
LIB = Path(init_wizard.__file__).parent
_SPEC = importlib.util.spec_from_file_location("drive", DRIVE)
assert _SPEC and _SPEC.loader
drive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(drive)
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
    steps: list[str], asked: list[str], screens: Path | None = None, options: tuple[str, ...] = ()
) -> subprocess.CompletedProcess[str]:
    """drive.py taking <steps> through a wizard that asks <asked>."""
    with tempfile.TemporaryDirectory() as tmp:
        kept = [*options, *(["--screens", str(screens)] if screens else [])]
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

    def test_a_walk_that_fails_ends_while_the_wizard_still_writes(self) -> None:
        # a pipeline, as `cat get.sh | sh`, whose wizard draws a question the walk does not know and then
        # more than a terminal holds: killing only the first process left the rest waiting for their output
        # to drain
        wizard = (
            "import sys; sys.stdout.write('\\x1b[H\\x1b[2Jbosun setup \\u00b7 step 1 of 1\\n\\nOther?\\n\\n'"
            " + 'more words ' * 50000); sys.stdout.flush(); sys.stdin.readline()"
        )
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "wizard.sh"
            script.write_text(f"{sys.executable} -c {shlex.quote(wizard)}\n")
            piped = ["sh", "-c", f"cat {script} | sh"]
            result = subprocess.run(
                [sys.executable, str(DRIVE), f"{tmp}/log", "?One?", "<enter>", "--", *piped],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("the wizard asked 'Other?'", result.stdout.strip().splitlines()[-1])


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


class Host(threading.Thread):
    """What tests/sandbox/mac.sh does for --pictures: each name in <folder>/want answered with <name>.done."""

    def __init__(self, folder: Path) -> None:
        super().__init__(daemon=True)
        self.folder = folder
        self.stopped = threading.Event()

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        # Stopped and joined before the test's folder goes: a write of <name>.done after it began removing the
        # folder failed its removal ("Directory not empty").
        self.stopped.set()
        self.join()

    def run(self) -> None:
        while not self.stopped.is_set():
            want = self.folder / "want"
            for name in want.read_text().split() if want.exists() else []:
                (self.folder / f"{name}.done").write_text("ok\n")
            time.sleep(0.05)


class TestPictures(unittest.TestCase):
    def test_cut_holds_back_what_could_start_a_clear(self) -> None:
        clear = drive.CLEAR
        self.assertEqual(drive.cut(f"a{clear}b{clear[:2]}"), (["a", "b"], clear[:2]))
        self.assertEqual(drive.cut("no screen yet"), (["no screen yet"], ""))
        self.assertEqual(drive.cut(f"a{clear}"), (["a", ""], ""))

    def test_a_picture_before_each_screen_is_replaced_and_at_the_end(self) -> None:
        taken: list[str] = []
        out = io.StringIO()
        pictures = mock.Mock(take=lambda name: taken.append(f"{name}:{out.getvalue()}"))
        mirror = drive.Mirror(out, pictures)
        clear = drive.CLEAR
        for part in ["install", f"ed{clear[:2]}", f"{clear[2:]}one", f"{clear}two"]:
            mirror.pass_on(part)
        mirror.end()
        self.assertEqual(
            taken, ["00:installed", f"01:installed{clear}one", f"02:installed{clear}one{clear}two"]
        )
        self.assertEqual(out.getvalue(), f"installed{clear}one{clear}two")

    def test_one_not_answered_is_written_down_and_no_more_are_asked_for(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(drive, "PICTURE_SECONDS", 0.2):
            pictures = drive.Pictures(Path(tmp))
            pictures.take("00")
            pictures.take("01")
            self.assertEqual((Path(tmp) / "missed").read_text(), "00\n")
            self.assertEqual((Path(tmp) / "want").read_text(), "00\n")

    def test_a_walk_asks_for_one_picture_a_screen_numbered_as_the_screens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder, screens = Path(tmp) / "pictures", Path(tmp) / "screens"
            folder.mkdir()
            with Host(folder):
                result = walked(
                    answered(["One?", "Two?"]), ["One?", "Two?"], screens, ("--pictures", str(folder))
                )
            self.assertEqual(result.returncode, 0, result.stderr)
            asked = (folder / "want").read_text().split()
            self.assertEqual(asked, [path.stem for path in sorted(screens.glob("*.ansi"))])
            self.assertIn("Two?", result.stdout)  # mirrored
            self.assertFalse((folder / "missed").exists())

    def test_a_walk_that_fails_has_a_picture_of_the_screen_it_failed_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder, screens = Path(tmp) / "pictures", Path(tmp) / "screens"
            folder.mkdir()
            pictures = ("--pictures", str(folder))
            with Host(folder):
                result = walked(answered(["One?", "Two?"]), ["One?", "New?"], screens, pictures)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("the wizard asked 'New?'", result.stderr)  # mirrored: the report goes to stderr
            asked = (folder / "want").read_text().split()
            self.assertEqual(asked, [path.stem for path in sorted(screens.glob("*.ansi"))])


if __name__ == "__main__":
    unittest.main()
