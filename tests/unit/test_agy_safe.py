"""bosun's plugin for agy approves reads and small writes in the workspace, keeping agy's sandbox."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

import agy_safe
import agy_state


class SafeCase(unittest.TestCase):
    """A workspace with a source folder, a hidden one, and a symlink that leads out of it."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.top = Path(scratch.name)
        self.work = self.top / "repo"
        (self.work / "src").mkdir(parents=True)
        (self.work / "src" / "x.py").write_text("x = 1\n")
        (self.work / ".git").mkdir()
        (self.top / "outside").mkdir()
        os.symlink(self.top / "outside", self.work / "out")

    def safe(self, command: str) -> bool:
        return agy_state.safe_in_workspace(command, str(self.work)) is not None


class ReadsTest(SafeCase):
    def test_reads_in_the_workspace_are_safe(self) -> None:
        for command in (
            "ls",
            "ls -la src",
            "ls -1",
            "pwd",
            "cat src/x.py",
            "head -20 src/x.py",
            "head -n 5 src/x.py",
            "tail -n5 src/x.py",
            "wc -l src/x.py",
            "grep -rn needle src",
            "grep -c needle src/x.py",
            "rg -n needle",
            "rg -t py needle src",
            "find . -name '*.py'",
            "find src -type f -maxdepth 2 -print",
            "stat src/x.py",
            "file src/x.py",
            "diff -u src/x.py src/x.py",
            "du -sh src",
            "sort -n src/x.py",
            "uniq -c src/x.py",
            "cut -d = -f 1 src/x.py",
            "echo done",
            "printf '%s\\n' done",
            "basename src/x.py",
            "true",
            "cat -- src/x.py",
        ):
            with self.subTest(command):
                self.assertTrue(self.safe(command))

    def test_anything_outside_or_hidden_is_left_to_agy(self) -> None:
        for command in (
            "cat /etc/passwd",
            "cat ../secret",
            "cat src/../../secret",
            "cat ~/notes",
            "cat .env",
            "cat src/.env",
            "ls .git",
            "ls out",  # a symlink out of the workspace
            "cat out/file",
            "grep -rn needle /",
            "find / -name x",
            "find . -newer ../x",
            "find -L .",
        ):
            with self.subTest(command):
                self.assertFalse(self.safe(command))

    def test_options_that_write_run_or_follow_are_left_to_agy(self) -> None:
        for command in (
            "grep -f patterns src",  # patterns from a file
            "grep -R needle src",  # follows symlinks
            "grep -e needle src",
            "grep --include=x needle src",  # no long option at all
            "rg -L needle",
            "rg -z needle",
            "rg --pre cat needle",
            "find . -exec rm {} ;",
            "find . -delete",
            "find . -fprint list",
            "sort -o sorted src/x.py",
            "sort --compress-program=sh src/x.py",
            "uniq src/x.py written.txt",
            "du -L src",
            "tail -f src/x.py",
            "ls --color=always",
            "echo -x hi",
            "wc -20 src/x.py",
            "rg -uu needle",  # hidden and ignored files
            "rg -u needle",
            "rg -g '*.env' needle",
            "ls -L src",
            "ls -RH src",
            "diff -r src src",
            "stat -f %N src/x.py",
        ):
            with self.subTest(command):
                self.assertFalse(self.safe(command))

    def test_other_programs_chains_and_tricks_are_left_to_agy(self) -> None:
        for command in (
            "date",
            "rm src/x.py",
            "sed -i s/a/b/ src/x.py",
            "python3 -c 'print(1)'",
            "ls; rm -rf src",
            "ls && rm -rf src",
            "ls | sh",
            "cat src/x.py > copy.py",  # only echo and printf write with a redirection
            "env ls",
            "X=1 ls",
            "sudo ls",
            "ls $HOME",
            "ls $(pwd)",
            "ls `pwd`",
            "ls src/*",
            "/bin/ls",
            "./ls",
            "cat =ls",  # zsh: the program's path
            "cat {/etc/passwd,src/x.py}",
            "ls {..,src}",
            "ls src{,}",
            "cat src/[ab]",
            "cat src/x?",
        ):
            with self.subTest(command):
                self.assertFalse(self.safe(command))


class LookupsTest(SafeCase):
    """Read-only lookups (task 0ppxk4): where a program or a TeX file is, a known tool's version, alone or
    chained, with `2>&1` and `|| true` after each."""

    # The two commands an agy window held for the phone's Allow, 15 minutes each.
    KPSEWHICH = (
        "kpsewhich tcolorbox.sty booktabs.sty tikz.sty microtype.sty fancyhdr.sty titlesec.sty "
        "geometry.sty amsmath.sty amssymb.sty fontspec.sty enumitem.sty tabularx.sty colortbl.sty "
        "hyperref.sty mdframed.sty 2>&1 || true"
    )
    WHICH = "which pdflatex xelatex lualatex typst weasyprint pandoc pdftoppm gs 2>&1 || true"
    WHICH_AND_PYTHON = (
        f"{WHICH}; uv run python -c "
        "\"for pkg in ('jinja2', 'yaml'):\n    try: __import__(pkg); print(pkg, 'ok')\n"
        "    except Exception: print(pkg, 'missing')\""
    )

    def test_lookups_are_safe(self) -> None:
        for command in (
            self.KPSEWHICH,
            self.WHICH,
            "which pdflatex",
            "which -a python3",
            "type -a python3",
            "command -v pdflatex",
            "command -V uv || true",
            "kpsewhich article.cls fontawesome5.sty texgyre.otf",
            "python3 --version",
            "pdflatex --version 2>&1",
            "uv --version && python3 --version",
            "which pdflatex 2>&1 || true; kpsewhich tcolorbox.sty 2>&1 || true",
            "which pdflatex;kpsewhich tcolorbox.sty",
        ):
            with self.subTest(command):
                self.assertTrue(self.safe(command))

    def test_the_held_python_import_is_still_left_to_agy(self) -> None:
        """An import runs the module's own code, the folder first on sys.path, and `uv run` may sync and
        build: no shape of `python -c` bounds it, so a chain with one is left to agy, whatever else it has."""
        self.assertFalse(self.safe(self.WHICH_AND_PYTHON))
        for command in ("python3 -c 'import yaml'", "uv run python -c 'import yaml; print(yaml.__file__)'"):
            with self.subTest(command):
                self.assertFalse(self.safe(command))

    def test_what_runs_writes_or_hides_is_left_to_agy(self) -> None:
        for command in (
            "command pdflatex",  # runs it
            "command -p pdflatex",
            "command -v",
            "which",
            "which ./tool",
            "which /usr/bin/env",
            "which -c x",
            "type --all python3",
            "kpsewhich cmr10.tfm",  # TeX would make the font on a miss
            "kpsewhich cmr10.pk",
            "kpsewhich latex.fmt",
            "kpsewhich -mktex=tex x.sty",
            "kpsewhich --var-value TEXMFHOME",
            "kpsewhich ../x.sty",
            "kpsewhich",
            "latexmk --version",  # reads the folder's latexmkrc first
            "yarn --version",
            "go --version",
            "cargo --version",
            "date --version",
            "git --version",  # git and gh have their own tables
            "python3 --version --help",
            "python3 -V",
            "which x || rm -rf src",  # `||` only before true
            "which x; true",
            "which x && ls src",  # a chain of lookups only
            "which x | sh",
            "which x 2>&1 > out.txt",
            "which x 2>/dev/null",
            "which x 2>&1&",
            "which x 2>&12>&1",
            "which x 2>&1& true",
            "which 'x'",
            'which "x"',
            "which $(echo sh)",
            "which `echo sh`",
            "X=1 which x",
            "env which x",
            "|| true",
            "which x ||",
        ):
            with self.subTest(command):
                self.assertFalse(self.safe(command))


class WritesTest(SafeCase):
    def test_small_writes_in_the_workspace_are_safe(self) -> None:
        for command in (
            "echo a note > NOTES.txt",
            "echo a note >> src/NOTES.md",
            "echo a note >NOTES.txt",
            "printf 'a\\n' > src/a.txt",
            "touch src/new.py",
            "mkdir -p src/a/b",
        ):
            with self.subTest(command):
                self.assertTrue(self.safe(command))

    def test_writes_anywhere_else_are_left_to_agy(self) -> None:
        (self.work / "link").symlink_to(self.work / "src" / "x.py")
        for command in (
            "echo x > .git/config",
            "echo x > .agents/hooks.json",
            "echo x > .envrc",
            "echo x > /tmp/x",
            "echo x > ../x",
            "echo x > out/x",  # through a symlink out
            "echo x > link",  # onto a symlink, even one that stays in
            "echo x > a > b",
            "echo x 2> err.txt",
            "echo x >| clobbered.txt",
            "echo x\n> newline.txt",
            "echo x\n>> newline.txt",
            "echo {a,b} > braces.txt",
            "echo x > $HOME/x",
            "cat src/x.py > copy.py",
            "ls > listing.txt",
            "touch ../x",
            "touch .hidden",
            "mkdir -p ../x",
            "mkdir out/x",
            "touch -r /etc/passwd src/x.py",
        ):
            with self.subTest(command):
                self.assertFalse(self.safe(command))


class PathTest(unittest.TestCase):
    def test_plain_paths(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for word, expected in (
                (".", True),
                ("src", True),
                ("src/", True),
                ("./src", True),
                ("", False),
                ("/", False),
                ("..", False),
                ("-", False),
                ("~", False),
                ("a/.git", False),
                ("=ls", False),
                ("a{b,c}", False),
                ("a*", False),
            ):
                with self.subTest(word):
                    self.assertEqual(agy_safe.plain_path(word, folder), expected)


if __name__ == "__main__":
    unittest.main()
