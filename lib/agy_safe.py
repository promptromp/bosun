"""The commands bosun's plugin for agy approves and leaves in agy's sandbox: reads, and small writes, inside
the workspace (task 16xwvs). agy asks before such a command in some sessions (1.5.30 on a Gemini API key
runs in its Default mode and asks before every command, `ls` too), and an unattended window waits at that
dialog until someone answers.

The answer is `auto_approve` with `BypassSandbox` false: no dialog, and agy's sandbox stays wherever agy has
one. A probe on a key (1.5.30, Default mode) showed agy then runs the command with no sandbox at all (a write
outside the workspace and the network both went through), so nothing here leans on the sandbox: each command
is checked on its own, and fails closed.

- A program by its exact name, from a fixed table, each with the options it may take: short options only (no
  long option, which GNU tools would take abbreviated), none that writes, runs another program, follows a
  symlink out of a folder or reads a file of its own (`grep -f`, `sort -o`, `find -exec`, `rg --pre`, `du
  -L`...).
- Every path it names relative, under the window's own folder as written and as resolved (a symlink that leads
  out refuses), with no `..` and no part starting with `.` (`.git`, `.agents`, `.env`, `.github`...): those
  are left to agy.
- A write only as `touch` or `mkdir` of such a path, or `echo`/`printf` with one `>` or `>>` to one.
- A read-only lookup (task 0ppxk4), alone or in a chain of lookups (`agy_state.lookup_chain`), each with
  `2>&1` after it if it likes and `|| true` after it: where a program is (`which`, `command -v`, `type`, by
  bare names), where TeX finds a source file (`kpsewhich`, no option: `-mktex=` makes files, and so would a
  font name, `.tfm` or `.pk`, by TeX's defaults), and `--version` of a tool from a fixed list (VERSIONED). Not
  any tool: one that ignores its arguments would just run, and some read the folder's own files first
  (`latexmkrc`, `.yarnrc.yml`'s `yarnPath`, a `go.mod` or `rust-toolchain.toml` that downloads a toolchain).
  Never `python -c`: an import runs the module's code, the folder first on `sys.path`, and `uv run` may sync
  and build the environment, so no shape bounds what it runs.

This module is pure over the words (agy_state's lexer reads the line, refuses anything the shell could read
otherwise, and asks here); only the paths are looked up on disk.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import NamedTuple


# The answer that approves a command and keeps agy's sandbox, wherever agy has one.
KEEP_SANDBOX = json.dumps(
    {"decision": "auto_approve", "overwrite": {"BypassSandbox": False}}, separators=(",", ":")
)

PATHS, TEXT, PATTERN, NOTHING = "paths", "text", "pattern", "nothing"  # what a program's other words are


class Rule(NamedTuple):
    """What a program may take: short option letters alone, letters followed by a value (the rest of the word,
    or the next word), plain numbers (`head -20`), what its other words are, and at most how many."""

    letters: str = ""
    values: str = ""
    numbers: bool = False
    words: str = PATHS
    most: int | None = None


READERS: dict[str, Rule] = {
    "ls": Rule(letters="1ACFGRSTUWabcdfghiklmnopqrstuwx@,"),  # no -L or -H (symlinks)
    "cat": Rule(letters="benstuv"),
    "head": Rule(values="nc", numbers=True),
    "tail": Rule(letters="qr", values="nc", numbers=True),
    "wc": Rule(letters="clmwL"),
    # No -f (patterns from a file), -R/-S/-O/-p (symlinks), -Z/-z (decompressing), -d/-D (devices), and no -e:
    # the pattern is the first word.
    "grep": Rule(letters="EFGHILUVabchilnoqrsvwx", values="ABCm", words=PATTERN),
    # No -L (follow symlinks), -u (hidden and ignored files), -z (decompressors), -g (globs), --pre (a
    # program).
    "rg": Rule(letters="FHSUVabchilnoqsvwx", values="ABCmtT", words=PATTERN),
    "pwd": Rule(letters="LP", words=NOTHING),
    "stat": Rule(letters="Flnqrsx"),  # no -f or -t, which take a value on macOS only
    "file": Rule(letters="bhiN"),
    "diff": Rule(letters="aBbdEiNpqstuwy", values="UC", most=2),  # no -r (a symlink in a folder followed)
    "du": Rule(letters="acghkmsx", values="d"),  # no -L or -H (symlinks)
    "sort": Rule(letters="bdfghiMnrRsuV", values="kt"),  # no -o (a file it writes), -T, --compress-program
    "uniq": Rule(letters="cdiu", values="fs", most=1),  # a second path is the file it writes
    "cut": Rule(letters="ns", values="bcdf"),
    "basename": Rule(words=TEXT),
    "dirname": Rule(words=TEXT),
    "echo": Rule(letters="neE", words=TEXT),
    "printf": Rule(words=TEXT),
    "true": Rule(words=NOTHING),
}

WRITERS: dict[str, Rule] = {
    "touch": Rule(letters="acm"),
    "mkdir": Rule(letters="pv"),
}

ECHOES = frozenset({"echo", "printf"})  # what may write its words into a file with `>` or `>>`

# find's expression: the tests and actions that read, and what each takes after it (a value, or a path).
FIND_TESTS = {
    "-name": "value", "-iname": "value", "-path": "value", "-ipath": "value", "-type": "value",
    "-maxdepth": "value", "-mindepth": "value", "-size": "value", "-mtime": "value", "-mmin": "value",
    "-newer": "path", "-empty": "", "-print": "", "-print0": "", "-prune": "", "-depth": "", "-not": "",
    "-and": "", "-or": "", "-a": "", "-o": "", "!": "", "(": "", ")": "",
}  # fmt: skip


# ---- read-only lookups: where a program or a TeX file is, and a known tool's version -----------------------

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+.-]*")  # a program's bare name: no path, no option
# A TeX source or font file by name: never a .tfm, .pk, .mf or .fmt, which kpsewhich would make on a miss.
TEX_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+.-]*\.(?:sty|cls|tex|bib|bst|cfg|def|fd|clo|ldf|lua|otf|ttf)")
WHERE_IS = {"which": Rule(letters="as"), "type": Rule(letters="afptP")}  # then bare names
SHELL_BUILTINS = frozenset({"command", "type"})  # every shell runs its own, before PATH
# Tools whose --version prints and exits before running anything of the folder. Not git, gh or bosun (their
# own tables), nor a tool that runs the folder's files first or fetches a toolchain by them (latexmk, npm,
# yarn, pnpm, go, cargo, rustc, gradle). A version manager's shim (pyenv, nvm, rbenv, jenv) still reads the
# folder's version file to pick which installed tool answers; one set to install a missing version on use
# could fetch it, which bosun does not see.
VERSIONED = frozenset({
    "python", "python3", "uv", "node", "ruby", "perl", "java", "make", "cmake", "clang", "gcc", "swift",
    "pdflatex", "xelatex", "lualatex", "latex", "tex", "bibtex", "biber", "kpsewhich", "pandoc", "jq", "rg",
    "docker", "aws",
})  # fmt: skip


def all_match(pattern: re.Pattern[str], words: list[str] | None) -> bool:
    """Whether there are <words> and each is all <pattern>."""
    return bool(words) and all(pattern.fullmatch(word) for word in words or ())


def command_looks_up(args: list[str]) -> bool:
    """`command -v` (or `-V`) of bare names: never `command <program>`, which runs it."""
    return len(args) > 1 and args[0] in ("-v", "-V") and all_match(NAME, args[1:])


LOOKUPS: dict[str, Callable[[list[str]], bool]] = {
    "command": command_looks_up,
    "which": lambda args: all_match(NAME, options_and_words(args, WHERE_IS["which"])),
    "type": lambda args: all_match(NAME, options_and_words(args, WHERE_IS["type"])),
    "kpsewhich": lambda args: all_match(TEX_FILE, args),  # no option at all
}


def looks_up(words: list[str]) -> bool:
    """Whether the simple command <words> is a read-only lookup: `which` or `type` of bare names, `command -v`
    (or `-V`) of them, `kpsewhich` of TeX source or font files with no option, or `<tool> --version` of a tool
    in VERSIONED."""
    name, args = words[0], words[1:]
    if args == ["--version"]:
        return name in VERSIONED
    check = LOOKUPS.get(name)
    return check is not None and check(args)


def plain_path(word: str, folder: str) -> bool:
    """Whether <word> names a place under <folder>: relative, no `..`, no part starting with `.` but `.`
    itself, nothing that is not a plain name, and under it as resolved too (a symlink out refuses)."""
    if not plain_name(word):
        return False
    resolved, top = os.path.realpath(os.path.join(folder, word)), os.path.realpath(folder)
    return resolved == top or resolved.startswith(top.rstrip(os.sep) + os.sep)


def plain_name(word: str) -> bool:
    """Whether <word> is a relative path, as written, with no `..`, no part starting with `.` but `.`, and
    nothing a shell expands (a glob, braces, zsh's `=program`)."""
    if not word or word.startswith(("/", "-", "~", "=")) or any(c in word for c in "\0*?[]{}"):
        return False
    parts = [part for part in word.split("/") if part]
    return bool(parts) and not any(part.startswith(".") and part != "." for part in parts)


def options_and_words(args: list[str], rule: Rule) -> list[str] | None:
    """The words of <args> that are not options or their values, by <rule>; None for an option it does not
    take (a long one, a letter not in its table)."""
    words: list[str] = []
    index, ended = 0, False
    while index < len(args):
        word = args[index]
        index += 1
        if ended or word == "-" or not word.startswith("-"):
            words.append(word)
        elif word == "--":
            ended = True
        else:
            taken = short_options(word[1:], rule)
            if taken is None:
                return None
            index += taken
    return words


def short_options(cluster: str, rule: Rule) -> int | None:
    """How many next words a cluster of short options (`-rn`, `-A2`, `-n`) takes as its value: 0 or 1; None
    when it holds a letter the rule does not take, a long option, or a number the program does not read."""
    if cluster.startswith("-") or not cluster:
        return None
    if cluster.isdigit() and rule.numbers:
        return 0
    for position, letter in enumerate(cluster):
        if letter in rule.values:
            return 0 if position + 1 < len(cluster) else 1
        if letter not in rule.letters:
            return None
    return 0


def safe_command(words: list[str], folder: str) -> bool:
    """Whether the simple command <words>, run in <folder>, is one of READERS or WRITERS by its rule, or a
    find that only reads, every path in it under <folder> (`plain_path`)."""
    if words[0] == "find":
        return find_reads(words[1:], folder)
    rule = READERS.get(words[0]) or WRITERS.get(words[0])
    others = None if rule is None else options_and_words(words[1:], rule)
    if rule is None or others is None or (rule.most is not None and len(others) > rule.most):
        return False
    return words_safe(others, rule, folder)


def words_safe(others: list[str], rule: Rule, folder: str) -> bool:
    """Whether the words of a command that are not its options are what <rule> says they may be."""
    if rule.words == NOTHING:
        return not others
    if rule.words == TEXT:
        return True
    if rule.words == PATTERN:
        others = others[1:]  # the pattern, never a path (no -e in their tables)
    return all(plain_path(word, folder) for word in others)


def find_reads(args: list[str], folder: str) -> bool:
    """Whether `find <args>` only lists: its starting points under <folder>, then only FIND_TESTS, each with
    its value (a pattern, a number, or a path under <folder>)."""
    index = 0
    while index < len(args) and args[index] not in FIND_TESTS:
        index += 1
    return all(plain_path(start, folder) for start in args[:index]) and find_expression(args[index:], folder)


def find_expression(args: list[str], folder: str) -> bool:
    """Whether <args> are FIND_TESTS only, each with the value it takes (a path under <folder> for one)."""
    index = 0
    while index < len(args):
        takes = FIND_TESTS.get(args[index])
        if takes is None or (takes and index + 1 >= len(args)):
            return False
        if takes == "path" and not plain_path(args[index + 1], folder):
            return False
        index += 2 if takes else 1
    return True


def writes_safely(words: list[str], target: str, folder: str) -> bool:
    """Whether `<words> > <target>` (or `>>`) is an echo or printf of words alone into a file under <folder>,
    whose name is a plain path (`plain_path`) and which is no symlink."""
    if words[0] not in ECHOES or not safe_command(words, folder) or not plain_path(target, folder):
        return False
    return not os.path.islink(os.path.join(folder, target))
