"""lib/window_set.py: `bosun window set`, one listed window's model and effort changed in sessions.yml after a
backup, adopted.json's copy of the entry kept in step, and the command that undoes it."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import adoption
import window_set
from window_set import Request


LISTED = """\
# my windows
sessions:
  - name: space-katana
    dir: ~/Development/space-katana
    harness: codex # kept
  - name: acme-docs
    dir: ~/Development/acme-docs
    effort: high
"""
ADDED = {"name": "acme-web", "dir": "/w/acme-web", "harness": "codex", "model": "gpt-6.2-astra"}


class WindowSetTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.sessions = self.root / "sessions.yml"
        self.sessions.write_text(LISTED)

    def run_set(self, request: Request) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = window_set.run(request, self.sessions, self.state, "20261212-1")
        return code, out.getvalue(), err.getvalue()

    def adopt(self, listed: dict[str, str]) -> adoption.Adoption:
        record = adoption.Adoption(
            "acme-web", "acme-web", "codex", "01a1", "/w/acme-web", "2026-12-12T20:00:00+00:00", False, listed
        )
        adoption.put(self.state, record)
        return record

    def test_the_model_set_with_a_backup_the_undo_and_the_refresh_said(self) -> None:
        code, out, _ = self.run_set(Request("space-katana", "space-katana", {"model": "gpt-6.3-astra"}))
        self.assertEqual(code, 0)
        self.assertEqual(
            self.sessions.read_text(),
            LISTED.replace("codex # kept\n", "codex # kept\n    model: gpt-6.3-astra\n"),
        )
        self.assertEqual((self.root / "sessions.yml.pre-init-20261212-1").read_text(), LISTED)
        self.assertIn("model   - (the default) -> gpt-6.3-astra", out)
        self.assertIn("effort  - (the default), as before", out)
        self.assertIn("undo    bosun window set space-katana --model -\n", out)
        self.assertIn("next    bosun refresh space-katana:", out)

    def test_the_undo_puts_back_the_old_values_of_what_changed_only(self) -> None:
        request = Request("acme-docs", "acme-docs", {"model": "opus", "effort": None})
        code, out, _ = self.run_set(request)
        self.assertEqual(code, 0)
        self.assertIn("undo    bosun window set acme-docs --model - --effort high\n", out)
        argv = ["set", "--sessions-file", str(self.sessions), "--state-dir", str(self.state), "--stamp", "2"]
        undo = ["--window", "acme-docs", "--name", "acme-docs", "--model", "-", "--effort", "high"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(window_set.main([*argv, *undo]), 0)
        self.assertEqual(self.sessions.read_text(), LISTED)

    def test_a_dry_run_or_nothing_to_change_writes_nothing(self) -> None:
        code, out, _ = self.run_set(Request("space-katana", "space-katana", {"model": "x"}, dry_run=True))
        self.assertEqual(code, 0)
        self.assertIn("would write sessions.yml\n", out)
        code, out, _ = self.run_set(Request("acme-docs", "acme-docs", {"effort": "high"}))
        self.assertEqual(code, 0)
        self.assertIn("nothing to change", out)
        self.assertNotIn("undo", out)
        self.assertEqual(self.sessions.read_text(), LISTED)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["sessions.yml", "state"])

    def test_refused_with_nothing_written(self) -> None:
        for request, why in (
            (Request("nope", "nope", {"model": "opus"}), "it lists no window nope"),
            (Request("acme-docs", "acme-docs", {"model": "a b"}), "'a b' cannot be a model's name"),
        ):
            with self.subTest(why):
                code, _, err = self.run_set(request)
                self.assertEqual(code, window_set.REFUSED)
                self.assertIn(why, err)
        self.assertEqual(self.sessions.read_text(), LISTED)

    def test_adopt_s_copy_of_the_entry_kept_in_step(self) -> None:
        """So that `bosun adopt --forget` still finds the entry as written and takes it out."""
        self.sessions.write_text(LISTED + "  - name: acme-web\n    dir: /w/acme-web\n    harness: codex\n"
                                 "    model: gpt-6.2-astra\n")  # fmt: skip
        self.adopt(ADDED)
        code, out, _ = self.run_set(Request("acme-web", "acme-web", {"model": "gpt-6.3-astra"}))
        self.assertEqual(code, 0)
        self.assertIn("kept adopted.json's copy of the entry in step", out)
        found = adoption.find(self.state, "acme-web")
        assert found is not None
        self.assertEqual(found.listed, {**ADDED, "model": "gpt-6.3-astra"})

    def test_a_copy_that_differs_is_left_as_it_is(self) -> None:
        self.sessions.write_text(LISTED + "  - name: acme-web\n    dir: /w/acme-web\n    harness: codex\n")
        self.adopt(ADDED)  # the entry was changed by hand since bosun adopt wrote it
        code, out, _ = self.run_set(Request("acme-web", "acme-web", {"effort": "low"}))
        self.assertEqual(code, 0)
        self.assertIn("copy of the entry differs", out)
        found = adoption.find(self.state, "acme-web")
        assert found is not None
        self.assertEqual(found.listed, ADDED)

    def test_a_copy_that_cannot_be_written_puts_sessions_yml_back(self) -> None:
        text = (
            LISTED
            + "  - name: acme-web\n    dir: /w/acme-web\n    harness: codex\n    model: gpt-6.2-astra\n"
        )
        self.sessions.write_text(text)
        self.adopt(ADDED)
        with mock.patch.object(adoption, "put", side_effect=OSError("disk full")):
            code, _, err = self.run_set(Request("acme-web", "acme-web", {"model": "gpt-6.3-astra"}))
        self.assertEqual(code, window_set.REFUSED)
        self.assertIn("sessions.yml is as it was", err)
        self.assertEqual(self.sessions.read_text(), text)

    def test_it_needs_a_key_to_set(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            window_set.parse(["set", "--sessions-file", "f", "--state-dir", "d", "--stamp", "s",
                              "--window", "w", "--name", "w"])  # fmt: skip
        self.assertEqual(stopped.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
