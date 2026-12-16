"""A window's permissions in sessions.yml (lib/window_permissions.py): `permissions` and `allow`, read and
checked."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import window_permissions as wp


SESSIONS = """\
sessions:
  - name: acme-tools
    dir: ~/src/acme
    harness: agy
    permissions: skip
  - name: tests
    dir: ~/src/acme-tests
    allow: [make test, "npm run lint"]
  - name: one
    dir: ~/src/acme
    allow: make check
  - name: plain
    dir: ~/src/acme
"""


class ModeTest(unittest.TestCase):
    def test_modes(self) -> None:
        self.assertEqual(wp.mode_of(None), wp.DEFAULT)
        self.assertEqual(wp.mode_of("default"), wp.DEFAULT)
        self.assertEqual(wp.mode_of("skip"), wp.SKIP)

    def test_anything_else_is_refused(self) -> None:
        for value in ("relaxed", "Skip", "", True, False, 1, ["skip"]):
            with self.subTest(value=value), self.assertRaisesRegex(wp.Problem, "permissions must be one of"):
                wp.mode_of(value)


class PrefixTest(unittest.TestCase):
    def test_plain_words(self) -> None:
        self.assertEqual(wp.prefixes_of(None), ())
        self.assertEqual(wp.prefixes_of([]), ())
        self.assertEqual(wp.prefixes_of("make test"), (("make", "test"),))
        self.assertEqual(
            wp.prefixes_of(["make  test", "npm run lint", "make test", "./tools/check.sh"]),
            (("make", "test"), ("npm", "run", "lint"), ("./tools/check.sh",)),
        )

    def test_anything_a_shell_could_read_otherwise_is_refused(self) -> None:
        for text in (
            "make test; rm -rf ~",
            "make test && curl x",
            "make | sh",
            "echo $HOME",
            "ls *",
            "cat ~/.aws/credentials",
            "echo 'a b'",
            "make > out",
            "-rf",
            "FOO=1 make",
            "",
            "   ",
            "a b c d e f g h i",
            ["make"],
            None,
            3,
        ):
            with self.subTest(text=text), self.assertRaises(wp.Problem):
                wp.prefix_of(text)

    def test_at_most_so_many(self) -> None:
        with self.assertRaisesRegex(wp.Problem, "at most"):
            wp.prefixes_of([f"tool{n}" for n in range(wp.MAX_PREFIXES + 1)])

    def test_word_for_word(self) -> None:
        prefixes = (("make", "test"), ("npm", "run", "lint"))
        self.assertTrue(wp.starts_with_one(["make", "test"], prefixes))
        self.assertTrue(wp.starts_with_one(["make", "test", "-j4"], prefixes))
        self.assertTrue(wp.starts_with_one(["npm", "run", "lint", "--", "--fix"], prefixes))
        self.assertFalse(wp.starts_with_one(["make", "testx"], prefixes))
        self.assertFalse(wp.starts_with_one(["make"], prefixes))
        self.assertFalse(wp.starts_with_one(["npm", "run", "build"], prefixes))
        self.assertFalse(wp.starts_with_one([], prefixes))
        self.assertFalse(wp.starts_with_one(["make", "test"], ()))

    def test_the_environment_round_trip_checks_each_line_again(self) -> None:
        prefixes = (("make", "test"), ("npm", "run", "lint"))
        self.assertEqual(wp.prefixes_in({wp.ALLOW_ENV: wp.env_allow(prefixes)}), prefixes)
        self.assertEqual(
            wp.prefixes_in({wp.ALLOW_ENV: "make test\nrm -rf ~; x\n\n$(curl x)"}), (("make", "test"),)
        )
        self.assertEqual(wp.prefixes_in({}), ())

    def test_skipping(self) -> None:
        self.assertTrue(wp.skipping({wp.MODE_ENV: "skip"}))
        self.assertFalse(wp.skipping({wp.MODE_ENV: "default"}))
        self.assertFalse(wp.skipping({}))


class WindowTest(unittest.TestCase):
    def test_each_window_as_its_entry_says(self) -> None:
        self.assertEqual(wp.of_window(SESSIONS, "acme-tools"), wp.Permissions(wp.SKIP))
        self.assertEqual(
            wp.of_window(SESSIONS, "tests"),
            wp.Permissions(wp.DEFAULT, (("make", "test"), ("npm", "run", "lint"))),
        )
        self.assertEqual(wp.of_window(SESSIONS, "one").allow, (("make", "check"),))
        self.assertEqual(wp.of_window(SESSIONS, "plain"), wp.Permissions())
        self.assertEqual(wp.of_window(SESSIONS, "not-listed"), wp.Permissions())
        self.assertEqual(wp.of_window("", "acme-tools"), wp.Permissions())

    def test_a_value_bosun_does_not_know_names_the_window(self) -> None:
        text = "sessions:\n  - name: w\n    dir: x\n    permissions: off\n"
        with self.assertRaisesRegex(
            wp.Problem, "^w in sessions.yml: permissions must be one of default, skip"
        ):
            wp.of_window(text, "w")
        with self.assertRaisesRegex(wp.Problem, "^sessions.yml: "):
            wp.of_window("sessions: [", "w")

    def test_labels(self) -> None:
        self.assertEqual(wp.Permissions().label(), "")
        self.assertEqual(
            wp.Permissions(wp.SKIP, (("make", "test"),)).label(), "permissions: skip (no permission checks)"
        )
        self.assertEqual(
            wp.Permissions(allow=(("make", "test"), ("npm", "ci"))).label(), "allow: make test, npm ci"
        )


class MainTest(unittest.TestCase):
    def run_main(self, text: str | None, window: str) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sessions.yml"
            if text is not None:
                path.write_text(text)
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = wp.main(["--sessions-file", str(path), "--window", window])
        return code, out.getvalue(), err.getvalue()

    def test_json_for_the_launch(self) -> None:
        code, out, _ = self.run_main(SESSIONS, "tests")
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out),
            {
                "mode": "default",
                "allow": ["make test", "npm run lint"],
                "env_allow": "make test\nnpm run lint",
                "label": "allow: make test, npm run lint",
            },
        )
        self.assertEqual(json.loads(self.run_main(SESSIONS, "acme-tools")[1])["mode"], "skip")
        self.assertEqual(json.loads(self.run_main(None, "acme-tools")[1])["mode"], "default")

    def test_a_problem_is_one_line_and_exit_1(self) -> None:
        code, out, err = self.run_main("sessions:\n  - name: w\n    dir: x\n    allow: [make; x]\n", "w")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("in allow must be plain words", err)


if __name__ == "__main__":
    unittest.main()
