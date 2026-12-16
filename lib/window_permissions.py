#!/usr/bin/env python3
"""A window's permissions, as I set them for it by hand in its sessions.yml entry (docs/permissions.md,
"Per-window permissions"). Two keys, both off unless the entry says so, and never the orchestrator's (its
guard stays as it is):

  permissions: skip
      The window's agent runs with no permission checks at all: its own flag for that (each agent's
      lib/launch/<harness>.sh: Claude Code's --dangerously-skip-permissions, Codex's
      --dangerously-bypass-approvals-and-sandbox, agy's --dangerously-skip-permissions) in place of the
      permission flags BOSUN_<AGENT>_FLAGS gives every window; on agy, bosun's own PreToolUse hook approves
      every command at once, its sandbox lifted, with no hold for the phone. `default` (or no key) is what
      every window gets.
  allow: [<prefix>, ...]
      Commands the window's agent runs without asking, less than skip: each prefix is one or more plain words
      (`make test`, `npm run lint`), and a command runs when it starts with a prefix's words. Claude Code
      takes them as `Bash(<prefix>:*)` allow rules in the launch's settings; agy's hook approves a command
      (its sandbox kept, as the phone's Allow) that is one simple command, or such commands joined by && or ;,
      each starting with a prefix (agy_state's `plain_chain`: nothing a shell could read in two ways); Codex
      takes no such list per launch, so a Codex window with one does not start.

Only I set either: `bosun config sessions` refuses both keys (lib/config_change.py), and a launch reads them
from sessions.yml alone, never from the environment, so a window started again with `default` loses what an
earlier launch exported. A value bosun does not know stops the launch, as a connectors list does: a window
never starts with more or less than its entry says. Read at launch, so a change needs `bosun refresh
<window>`. Pure but for reading sessions.yml (through lib/sessions_file.py)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT = "default"
SKIP = "skip"
MODES = (DEFAULT, SKIP)
MODE_KEY = "permissions"  # the sessions.yml keys
ALLOW_KEY = "allow"
KEYS = (MODE_KEY, ALLOW_KEY)
# What a launch exports for the agent's hooks: the mode, and the prefixes a line each.
MODE_ENV = "BOSUN_PERMISSIONS"
ALLOW_ENV = "BOSUN_ALLOW"
# A prefix's word: no quote, glob, `$`, `~`, redirection or operator, so that it reads the same to every
# reader, and to Claude Code's rule parser. Neither an option nor an assignment first: a prefix names a
# program.
WORD = re.compile(r"[A-Za-z0-9_./:=@+%-]+")
MAX_PREFIXES = 50
MAX_WORDS = 8


class Problem(Exception):
    """The entry's permissions are not ones bosun knows; the text says which, in one line."""


@dataclass(frozen=True)
class Permissions:
    mode: str = DEFAULT
    allow: tuple[tuple[str, ...], ...] = ()

    def label(self) -> str:
        """What the window's border and `bosun context` say of it: "" for the default."""
        if self.mode == SKIP:
            return "permissions: skip (no permission checks)"
        if self.allow:
            return "allow: " + ", ".join(" ".join(prefix) for prefix in self.allow)
        return ""


def mode_of(value: object) -> str:
    """The entry's `permissions`: one of MODES; no key is the default."""
    if value is None:
        return DEFAULT
    if not isinstance(value, str) or value not in MODES:
        yaml = " (YAML reads on, off, yes and no as true or false)" if isinstance(value, bool) else ""
        raise Problem(f"permissions must be one of {', '.join(MODES)}, not {value!r}{yaml}")
    return value


def prefix_of(text: object) -> tuple[str, ...]:
    """One `allow` entry as its words; Problem unless each is a plain word and the first names a program."""
    if not isinstance(text, str):
        raise Problem(f"each entry of allow must be a command's first words, not {text!r}")
    words = tuple(text.split())
    if not words or len(words) > MAX_WORDS:
        raise Problem(f"each entry of allow must be 1 to {MAX_WORDS} words, not {text!r}")
    if not all(WORD.fullmatch(word) for word in words) or words[0].startswith("-") or "=" in words[0]:
        raise Problem(
            f"{text!r} in allow must be plain words, a program first (no quotes, $, ~, globs, "
            "redirections or ; & |)"
        )
    return words


def prefixes_of(value: object) -> tuple[tuple[str, ...], ...]:
    """The entry's `allow`: a list of prefixes (one string is a list of one); no key, or [], is none."""
    if value is None:
        return ()
    listed = value if isinstance(value, list) else [value]
    if len(listed) > MAX_PREFIXES:
        raise Problem(f"allow lists at most {MAX_PREFIXES} commands")
    return tuple(dict.fromkeys(prefix_of(text) for text in listed))


def of_entry(entry: Mapping[str, object]) -> Permissions:
    return Permissions(mode_of(entry.get(MODE_KEY)), prefixes_of(entry.get(ALLOW_KEY)))


def of_window(text: str, window: str, read: Callable[[str], Any] | None = None) -> Permissions:
    """Window <window>'s permissions in sessions.yml's <text>: the default for one it does not list. <read>
    reads YAML as bosun does (sessions_file.read_yaml, imported here: the agy hook, which imports this module,
    never reads sessions.yml, and sessions_file's imports reach every agent's module)."""
    import sessions_file  # noqa: PLC0415

    try:
        _doc, windows = sessions_file.document(text, read or sessions_file.read_yaml)
    except sessions_file.Doubt as doubt:
        raise Problem(f"sessions.yml: {doubt}") from doubt
    entry = next((one for one in windows if one["name"] == window), {})
    try:
        return of_entry(entry)
    except Problem as problem:
        raise Problem(f"{window} in sessions.yml: {problem}") from problem


def env_allow(prefixes: Sequence[Sequence[str]]) -> str:
    """The prefixes as the launch exports them (ALLOW_ENV): one a line, its words split by single spaces."""
    return "\n".join(" ".join(prefix) for prefix in prefixes)


def prefixes_in(env: Mapping[str, str]) -> tuple[tuple[str, ...], ...]:
    """The prefixes the launch exported (ALLOW_ENV), each checked again: a line that is no prefix is none."""
    found = []
    for line in env.get(ALLOW_ENV, "").splitlines():
        try:
            found.append(prefix_of(line))
        except Problem:
            continue
    return tuple(found)


def starts_with_one(words: Sequence[str], prefixes: Sequence[Sequence[str]]) -> bool:
    """Whether the command's <words> start with all of one prefix's words, word for word."""
    return any(
        len(words) >= len(prefix) and list(words[: len(prefix)]) == list(prefix) for prefix in prefixes
    )


def skipping(env: Mapping[str, str]) -> bool:
    """Whether the launch said this window runs with no permission checks (MODE_ENV)."""
    return env.get(MODE_ENV) == SKIP


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A window's permissions in sessions.yml, as JSON")
    parser.add_argument("--sessions-file", required=True, type=Path)
    parser.add_argument("--window", required=True)
    args = parser.parse_args(argv)
    path: Path = args.sessions_file
    try:
        found = of_window(path.read_text() if path.is_file() else "", args.window)
    except (Problem, OSError) as problem:
        print(problem, file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "mode": found.mode,
                "allow": [" ".join(prefix) for prefix in found.allow],
                "env_allow": env_allow(found.allow),
                "label": found.label(),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
