"""lib/sessions_file.py: one window's entry added to sessions.yml or taken out, as text, proved by reading the
file again with Ruby's YAML, as bosun reads it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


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
