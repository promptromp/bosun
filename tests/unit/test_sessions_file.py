"""lib/sessions_file.py: one window's entry added to sessions.yml or taken out, as text, proved by reading the
file again with Ruby's YAML, as bosun reads it."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sessions_file
from sessions_file import Doubt


ENTRY = {"name": "acme-web", "dir": "~/Development/acme-web", "harness": "codex"}
LISTED = """\
# One tmux window per entry, written by `bosun init`.
sessions:
  - name: acme-api
    dir: ~/Development/acme-api
    # a comment of mine, kept
    model: sonnet
  - name: acme-docs
    dir: ~/Development/acme-docs

# the end
"""


class AddTest(unittest.TestCase):
    def test_the_entry_goes_last_in_the_list_and_every_other_line_stays(self) -> None:
        new = sessions_file.add(LISTED, ENTRY)
        added = "  - name: acme-web\n    dir: ~/Development/acme-web\n    harness: codex\n"
        self.assertEqual(
            new,
            LISTED.replace(
                "    dir: ~/Development/acme-docs\n", f"    dir: ~/Development/acme-docs\n{added}"
            ),
        )
        names = [entry["name"] for entry in sessions_file.document(new)[1]]
        self.assertEqual(names, ["acme-api", "acme-docs", "acme-web"])

    def test_a_list_indented_its_own_way_is_followed(self) -> None:
        text = "sessions:\n- name: acme-api\n  dir: /work/acme-api\nother: 1\n"
        new = sessions_file.add(text, ENTRY)
        self.assertEqual(
            new,
            "sessions:\n- name: acme-api\n  dir: /work/acme-api\n"
            "- name: acme-web\n  dir: ~/Development/acme-web\n  harness: codex\nother: 1\n",
        )

    def test_the_empty_list_bosun_init_writes_becomes_a_list(self) -> None:
        text = "# header\nsessions: []\n"
        self.assertEqual(
            sessions_file.add(text, ENTRY),
            "# header\nsessions:\n  - name: acme-web\n    dir: ~/Development/acme-web\n    harness: codex\n",
        )

    def test_a_file_with_no_sessions_gets_them_and_an_empty_one_too(self) -> None:
        for text in ("", "# nothing yet\n", "other: 1"):
            with self.subTest(text=text):
                new = sessions_file.add(text, ENTRY)
                self.assertTrue(new.startswith(text))
                self.assertEqual(sessions_file.document(new)[1], [ENTRY])

    def test_a_value_yaml_would_read_otherwise_is_quoted(self) -> None:
        new = sessions_file.add("sessions: []\n", {**ENTRY, "model": "yes", "dir": "/a b/c: d"})
        self.assertEqual(sessions_file.document(new)[1], [{**ENTRY, "model": "yes", "dir": "/a b/c: d"}])

    def test_what_it_cannot_prove_is_refused(self) -> None:
        refused = {
            "a window it lists already": LISTED.replace("acme-docs", "acme-web"),
            "flow style": "sessions: [{name: acme-api, dir: /work}]\n",
            "an alias": "base: &b {dir: /work}\nsessions:\n  - name: acme-api\n    <<: *b\n",
            "not a mapping": "- name: acme-api\n",
            "entries without a name": "sessions:\n  - dir: /work\n",
            "a name twice": "sessions:\n  - name: a\n  - name: a\n",
            "tabs": "sessions:\n\t- name: acme-api\n",
            "not YAML": "sessions: [\n",
            "a quoted key": '"sessions":\n  - name: acme-api\n',
        }
        for why, text in refused.items():
            with self.subTest(why=why), self.assertRaises(Doubt):
                sessions_file.add(text, ENTRY)

    def test_a_result_that_reads_back_otherwise_is_refused(self) -> None:
        reads = iter([{"sessions": []}, {"sessions": [], "surprise": 1}])
        with self.assertRaises(Doubt):
            sessions_file.add("sessions: []\n", ENTRY, read=lambda _text: next(reads))


class RemoveTest(unittest.TestCase):
    def test_the_entry_adopt_wrote_goes_and_nothing_else(self) -> None:
        added = sessions_file.add(LISTED, ENTRY)
        self.assertEqual(sessions_file.remove(added, "acme-web", ENTRY), LISTED)

    def test_an_entry_in_the_middle_goes_with_its_comments_left_to_the_others(self) -> None:
        text = LISTED.replace(
            "  - name: acme-api",
            "  - name: acme-web\n    dir: ~/Development/acme-web\n    harness: codex\n  - name: acme-api",
        )
        self.assertEqual(sessions_file.remove(text, "acme-web", ENTRY), LISTED)

    def test_the_last_entry_leaves_an_empty_list(self) -> None:
        text = sessions_file.add("sessions: []\n", ENTRY)
        self.assertEqual(sessions_file.document(sessions_file.remove(text, "acme-web", ENTRY))[1], [])

    def test_an_entry_changed_since_or_missing_is_refused(self) -> None:
        added = sessions_file.add(LISTED, ENTRY)
        with self.assertRaises(Doubt):
            sessions_file.remove(added.replace("harness: codex", "harness: claude"), "acme-web", ENTRY)
        with self.assertRaises(Doubt):
            sessions_file.remove(LISTED, "acme-web", ENTRY)


if __name__ == "__main__":
    unittest.main()


class ChangeTest(unittest.TestCase):
    """2026-12-12: no command set a listed window's model; `bosun window set` writes through this."""

    def test_a_key_set_replaced_and_taken_out_every_other_line_kept(self) -> None:
        added = sessions_file.change(LISTED, "acme-docs", {"model": "gpt-6.3-astra", "effort": "high"})
        self.assertEqual(
            added,
            LISTED.replace(
                "    dir: ~/Development/acme-docs\n",
                "    dir: ~/Development/acme-docs\n    model: gpt-6.3-astra\n    effort: high\n",
            ),
        )
        replaced = sessions_file.change(LISTED, "acme-api", {"model": "opus"})
        self.assertEqual(replaced, LISTED.replace("    model: sonnet\n", "    model: opus\n"))
        taken = sessions_file.change(LISTED, "acme-api", {"model": None})
        self.assertEqual(taken, LISTED.replace("    model: sonnet\n", ""))
        self.assertIn("    # a comment of mine, kept\n", taken)

    def test_a_comment_after_the_value_stays(self) -> None:
        text = "sessions:\n  - name: acme-api\n    dir: ~/a\n    model: sonnet   # for now\n"
        new = sessions_file.change(text, "acme-api", {"model": "opus"})
        self.assertEqual(new, text.replace("sonnet   # for now", "opus   # for now"))

    def test_what_it_says_already_changes_nothing(self) -> None:
        self.assertIs(sessions_file.change(LISTED, "acme-api", {"model": "sonnet", "effort": None}), LISTED)

    def test_refused_where_it_cannot_be_sure(self) -> None:
        cases = {
            "it lists no window acme-web": (LISTED, "acme-web"),
            "not written as keys on lines of their own": (
                "sessions:\n  - {name: acme-api, dir: ~/a}\n",
                "acme-api",
            ),
            "goes on over more than one line": (
                "sessions:\n  - name: acme-api\n    dir: ~/a\n    model: >\n      sonnet\n",
                "acme-api",
            ),
            "not written as a list under": ("sessions: [{name: acme-api, dir: ~/a}]\n", "acme-api"),
        }
        for why, (text, name) in cases.items():
            with self.subTest(why), self.assertRaisesRegex(Doubt, why):
                sessions_file.change(text, name, {"model": "opus"})

    def test_a_first_line_it_would_take_out_is_refused(self) -> None:
        text = "sessions:\n  - model: sonnet\n    name: acme-api\n    dir: ~/a\n"
        with self.assertRaisesRegex(Doubt, "starts with model"):
            sessions_file.change(text, "acme-api", {"model": None})
        self.assertEqual(
            sessions_file.change(text, "acme-api", {"model": "opus"}), text.replace("sonnet", "opus")
        )

    def test_a_result_that_reads_otherwise_is_refused(self) -> None:
        # A reader that sees one more change than the one made: never written.
        def read(text: str) -> object:
            doc = sessions_file.read_yaml(text)
            if "opus" in text:
                doc["sessions"][1]["dir"] = "elsewhere"
            return doc

        with self.assertRaisesRegex(Doubt, "without changing what else the file says"):
            sessions_file.change(LISTED, "acme-api", {"model": "opus"}, read)

    def test_only_key_lines_may_differ(self) -> None:
        before = ["a: 1\n", "  model: x\n"]
        self.assertTrue(sessions_file._only_keys_changed(before, ["a: 1\n", "  model: y\n"], ["model"]))
        self.assertFalse(sessions_file._only_keys_changed(before, ["a: 2\n", "  model: y\n"], ["model"]))


class SystemRubyTest(unittest.TestCase):
    """The file read by SYSTEM_RUBY when the first ruby on the PATH does not get to it."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.working = str(shutil.which("ruby"))

    def first(self, script: str) -> None:
        (self.work / "ruby").write_text(script)
        (self.work / "ruby").chmod(0o755)

    def read(self, text: str, second: str) -> object:
        with (
            mock.patch.dict(os.environ, {"PATH": str(self.work)}),
            mock.patch.object(sessions_file, "SYSTEM_RUBY", second),
        ):
            return sessions_file.read_yaml(text)

    def test_one_that_is_killed_fails_or_is_missing(self) -> None:
        self.assertEqual(self.read("a: 1\n", self.working), {"a": 1})
        for script in ("#!/bin/sh\nkill -KILL $$\n", "#!/bin/sh\necho half; exit 1\n"):
            with self.subTest(script):
                self.first(script)
                self.assertEqual(self.read("a: 1\n", self.working), {"a": 1})

    def test_a_mistake_in_the_yaml_is_not_tried_again(self) -> None:
        (self.work / "ruby").symlink_to(self.working)
        second = self.work / "second"
        second.write_text(f"#!/bin/sh\n: >'{self.work}/ran'\n")
        second.chmod(0o755)
        with self.assertRaisesRegex(Doubt, "it does not read as YAML bosun takes: .*line"):
            self.read("a: [\n", str(second))
        self.assertFalse((self.work / "ran").exists())

    def test_neither_runs(self) -> None:
        self.first("#!/bin/sh\nexit 5\n")
        with self.assertRaisesRegex(Doubt, r"failed \(exit 5\)"):
            self.read("a: 1\n", str(self.work / "none"))
        with self.assertRaisesRegex(Doubt, r"failed \(exit 5\).*; nor did the next one: .*failed \(exit 1\)"):
            self.read("a: 1\n", str(shutil.which("false")))
