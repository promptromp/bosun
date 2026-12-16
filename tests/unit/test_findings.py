"""lib/findings.py: which results are kept, where, and that a copy is never overwritten."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import findings


class FindingsCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(os.path.realpath(tmp.name))
        self.home = root / "home"
        self.state = self.home / ".local" / "state" / "bosun"
        self.work = self.home / "Development" / "acme.worktrees" / "fix"
        self.work.mkdir(parents=True)
        self.state.mkdir(parents=True)

    def file(self, name: str, text: str = "what I found\n") -> Path:
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def kept(self, *results: str, item: str = "task:2026-01-05/ab12cd") -> findings.Kept:
        return findings.kept_results(self.state, item, list(results), self.work, self.home)


class LocalFileTest(FindingsCase):
    def test_a_plain_file_in_the_home_folder_is_kept_by_its_absolute_or_relative_path(self) -> None:
        path = self.file("findings-ab12cd.md")
        self.assertEqual(findings.local_file(str(path), self.work), path)
        self.assertEqual(findings.local_file("findings-ab12cd.md", self.work), path)
        self.assertIsNone(findings.why_left(path, self.home))

    def test_a_url_a_folder_a_link_or_a_missing_file_is_no_local_file(self) -> None:
        link = self.work / "link.md"
        link.symlink_to(self.file("target.md"))
        for result in ("https://github.com/acme/api/pull/7", str(self.work), str(link), "missing.md", ""):
            with self.subTest(result=result):
                self.assertIsNone(findings.local_file(result, self.work))

    def test_a_local_file_is_left_as_given_where_keys_live_or_too_big_and_says_why(self) -> None:
        secret = self.home / ".ssh" / "id_ed25519"
        secret.parent.mkdir()
        secret.write_text("key")
        big = self.file("big.log")
        os.truncate(big, findings.MAX_BYTES + 1)
        outside = self.home.parent / "elsewhere.md"
        outside.write_text("x")
        kept = self.kept(str(secret), str(big), str(outside))
        self.assertEqual(kept.results, [str(secret), str(big), str(outside)])
        self.assertEqual(
            kept.lines(),
            [
                f"left {secret} as given: it is in a dot folder of your home folder",
                f"left {big} as given: it is over 5 MB",
                f"left {outside} as given: it is outside your home folder",
            ],
        )
        self.assertFalse((self.state / "findings").exists())

    def test_a_file_git_tracks_is_left_as_given_without_a_word(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.work)], check=True, stdin=subprocess.DEVNULL)
        path = self.file("docs/plan.md")
        subprocess.run(
            ["git", "-C", str(self.work), "add", "docs/plan.md"], check=True, stdin=subprocess.DEVNULL
        )
        kept = self.kept(str(path))
        self.assertEqual((kept.results, kept.lines()), ([str(path)], []))
        self.assertEqual(len(self.kept(str(self.file("findings.md"))).made), 1)  # untracked beside it: kept


class KeepTest(FindingsCase):
    def test_a_report_s_file_is_copied_into_its_item_s_folder_and_named_by_its_copy(self) -> None:
        path = self.file("findings-ab12cd.md")
        kept = self.kept(str(path), "https://github.com/acme/api/pull/7")
        copy = self.state / "findings" / "task-2026-01-05-ab12cd" / "findings-ab12cd.md"
        self.assertEqual(kept.results, [str(copy), "https://github.com/acme/api/pull/7"])
        self.assertEqual(copy.read_text(), "what I found\n")
        self.assertEqual(oct(copy.stat().st_mode & 0o777), "0o600")
        self.assertEqual(kept.lines(), [f"kept a copy of {path} at {copy}"])
        self.assertTrue(path.exists())  # the worktree's file stays until bosun worktrees removes it

    def test_the_same_bytes_reuse_the_copy_and_other_bytes_take_a_new_name(self) -> None:
        path = self.file("findings.md")
        first = self.kept(str(path))
        again = self.kept(str(path))
        self.assertEqual(again.results, first.results)
        self.assertEqual(again.lines(), [])
        path.write_text("a second round\n")
        second = self.kept(str(path))
        self.assertTrue(second.results[0].endswith("/findings-2.md"))
        self.assertEqual(Path(first.results[0]).read_text(), "what I found\n")

    def test_a_copy_already_in_the_store_stays_as_given(self) -> None:
        [copy] = self.kept(str(self.file("findings.md"))).results
        self.assertEqual(self.kept(copy).results, [copy])
        self.assertTrue(findings.is_kept(self.state, Path(copy)))

    def test_once_makes_no_second_copy_of_a_file_that_changed_since_its_first(self) -> None:
        path = self.file("findings.md")
        [copy] = self.kept(str(path)).results
        path.write_text("changed since\n")
        again = findings.kept_results(
            self.state, "task:2026-01-05/ab12cd", [str(path)], self.work, self.home, once=True
        )
        self.assertEqual((again.results, again.lines()), ([str(path)], []))
        self.assertEqual(os.listdir(Path(copy).parent), ["findings.md"])

    def test_copy_of_finds_a_file_s_copy_by_its_name_and_bytes(self) -> None:
        path = self.file("findings.md")
        self.assertIsNone(findings.copy_of(self.state, path))
        [copy] = self.kept(str(path)).results
        self.assertEqual(findings.copy_of(self.state, path), Path(copy))
        path.write_text("changed\n")
        self.assertIsNone(findings.copy_of(self.state, path))
        self.assertIsNone(findings.copy_of(self.state, self.file("other.md", "changed!\n")))
        self.assertIsNone(findings.copy_of(self.state, self.file("same-bytes-other-name.md")))

    def test_a_copy_that_cannot_be_made_leaves_the_result_and_says_why(self) -> None:
        path = self.file("findings.md")
        (self.state / "findings").write_text("not a folder")
        kept = self.kept(str(path))
        self.assertEqual(kept.results, [str(path)])
        self.assertIn(f"could not keep a copy of {path}", kept.lines()[0])


if __name__ == "__main__":
    unittest.main()
