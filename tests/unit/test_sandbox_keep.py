"""tools/sandbox_keep.py: the Mac VM suites' kept run folders pruned to the newest few."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import sandbox_keep


class SandboxKeepTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "bosun-sandbox"
        self.root.mkdir()

    def run_folder(self, name: str) -> Path:
        folder = self.root / name / "pictures"
        folder.mkdir(parents=True)
        (folder / "01.png").write_bytes(b"png")
        return folder.parent

    def names(self) -> set[str]:
        return {entry.name for entry in self.root.iterdir()}

    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sandbox_keep.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_the_newest_are_kept(self) -> None:
        for day in range(1, 9):
            self.run_folder(f"run-2026120{day}-101500")
        code, out, _ = self.run_main("prune", str(self.root), "--keep", "5")
        self.assertEqual(code, 0)
        self.assertEqual(self.names(), {f"run-2026120{day}-101500" for day in range(4, 9)})
        self.assertIn("pruned 3", out)

    def test_newest_by_the_time_in_the_name_across_suites(self) -> None:
        # By name alone "app-..." sorts before "run-...", whatever their times.
        self.run_folder("run-20261201-090000")
        self.run_folder("app-20261203-090000")
        self.run_folder("work-20261202-090000")
        self.run_folder("live-20261204-090000")
        sandbox_keep.prune(self.root, 2)
        self.assertEqual(self.names(), {"app-20261203-090000", "live-20261204-090000"})

    def test_as_many_as_kept_or_fewer_leaves_all(self) -> None:
        for second in range(3):
            self.run_folder(f"run-20261208-10000{second}")
        code, out, _ = self.run_main("prune", str(self.root), "--keep", "3")
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(len(self.names()), 3)

    def test_only_run_folders_are_touched(self) -> None:
        self.run_folder("run-20261201-090000")
        self.run_folder("run-20261202-090000")
        (self.root / "notes").mkdir()
        (self.root / "run-20261101-090000.txt").write_text("a file\n")
        (self.root / "run-20261101-090000-copy").mkdir()
        elsewhere = Path(self.root.parent) / "elsewhere"
        elsewhere.mkdir()
        (self.root / "run-20261101-080000").symlink_to(elsewhere)
        sandbox_keep.prune(self.root, 1)
        self.assertEqual(
            self.names(),
            {
                "run-20261202-090000",
                "notes",
                "run-20261101-090000.txt",
                "run-20261101-090000-copy",
                "run-20261101-080000",
            },
        )
        self.assertTrue(elsewhere.is_dir())

    def test_a_missing_root_is_nothing_to_do(self) -> None:
        code, out, err = self.run_main("prune", str(self.root / "absent"))
        self.assertEqual((code, out, err), (0, "", ""))

    def test_the_default_keeps_five(self) -> None:
        for minute in range(10, 17):
            self.run_folder(f"run-20261208-10{minute}00")
        self.run_main("prune", str(self.root))
        self.assertEqual(len(self.names()), sandbox_keep.KEEP)
        self.assertEqual(sandbox_keep.KEEP, 5)

    def test_a_negative_count_is_a_usage_error(self) -> None:
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            sandbox_keep.main(["prune", str(self.root), "--keep", "-1"])
        self.assertEqual(raised.exception.code, 2)

    def test_a_folder_it_cannot_delete_fails_the_run(self) -> None:
        old = self.run_folder("run-20261201-090000")
        self.run_folder("run-20261202-090000")
        old.chmod(0o500)
        self.addCleanup(old.chmod, 0o700)
        code, _, err = self.run_main("prune", str(self.root), "--keep", "1")
        self.assertEqual(code, 1)
        self.assertIn("could not delete", err)


if __name__ == "__main__":
    unittest.main()
