#!/usr/bin/env python3
"""Where agy looks for a workspace's own files, and what in them would make an agy window unsafe to start.
Design: docs/design/antigravity.md.

Usage: agy_workspace.py hooks <dir>
           Prints each thing in a customization folder that keeps an agy window in <dir> from starting, one
           path per line, and exits 0 whether or not there are any. It looks in <dir> and in every folder
           above it up to and including the home folder (up to `/` for a folder outside it), by the path
           given and by its resolved path, at `.agents`, and at `.agent` and `.gemini` in each of those
           folders but the home folder itself (`~/.gemini` is agy's own global config, never looked at). In
           such a folder it finds, at any depth: a link, a folder named `plugins` or like `*hooks*` or
           `mcp*` (agy 1.5.13 runs the hooks of a plugin in `.agents/plugins/`, seen 2026-11-20, though `agy
           plugin list` does not list it), and a file named like `*hooks*`, `plugin.json`, `plugins.json`,
           `mcp*` (any extension) or `settings*.json`. Rules, skills and workflows are left alone: in the
           customization folder's own `rules`, `skills` and `workflows` folders only a link refuses (a
           skill's `references/mcp-protocol.md` is a document, seen on a real Mac 2026-12-14). It fails
           closed: a customization folder that is a link or a file, too large to look through, or
           unreadable, is printed too. agy runs a workspace's hooks outside its sandbox, so a window with
           any of these is not started (`check_agy_workspace`, lib/launch/agy.sh). The check runs when a
           window starts, not while it runs.

Exit codes: 0 done, 2 a command line that cannot be read.
"""

from __future__ import annotations

import fnmatch
import os
import sys
from pathlib import Path


AGENTS = ".agents"
BELOW_HOME = (".agent", ".gemini")  # looked at in every folder but home itself, whose .gemini is agy's own
PLUGINS_DIR = Path(AGENTS) / "plugins"  # a plugin per folder, found and loaded by agy
PLUGINS_FILE = Path(AGENTS) / "plugins.json"  # registers plugins from other folders
REFUSED_FILES = ("*hooks*", "plugin.json", "plugins.json", "mcp*", "settings*.json")  # case-folded globs
REFUSED_FOLDERS = ("plugins", "*hooks*", "mcp*")
LEFT_ALONE = ("rules", "skills", "workflows")  # in a customization folder: names inside them never refuse
MAX_ENTRIES = 5000  # a folder with more than this is not looked through, and refuses
COMMAND_WORDS = 2  # `hooks <dir>`


def workspace_folders(workdir: Path) -> list[Path]:
    """<workdir> and each folder above it up to its repo's root, the folder holding `.git`; <workdir>
    alone when there is none. (What the connectors check reads servers from.)"""
    folders = [workdir, *workdir.parents]
    for index, folder in enumerate(folders):
        if (folder / ".git").exists():
            return folders[: index + 1]
    return folders[:1]


def workspace_plugins(folder: Path) -> list[Path]:
    """The plugin folders in <folder>'s `.agents/plugins/`, sorted."""
    plugins = folder / PLUGINS_DIR
    return sorted(path for path in plugins.iterdir() if path.is_dir()) if plugins.is_dir() else []


def folders_up_to_home(workdir: Path, home: Path) -> list[Path]:
    """<workdir> and each folder above it, up to and including <home> when it is under it (else up to `/`),
    by the path as given and by its resolved path, nearest first, each once."""
    found: list[Path] = []
    for start in (workdir.resolve(), Path(os.path.abspath(workdir))):
        for root in (home.resolve(), Path(os.path.abspath(home))):
            if start == root or root in start.parents:
                chain = [start, *start.parents]
                chain = chain[: chain.index(root) + 1]
                break
        else:
            chain = [start, *start.parents]
        found.extend(folder for folder in chain if folder not in found)
    return found


def matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name.casefold(), pattern) for pattern in patterns)


def refused_entries(top: Path, folders: list[str], files: list[str], by_name: bool = True) -> list[Path]:
    """In one folder of a customization folder's walk: every link (never followed), and with <by_name> every
    file named as REFUSED_FILES says and every folder as REFUSED_FOLDERS says."""
    files_refused, folders_refused = (REFUSED_FILES, REFUSED_FOLDERS) if by_name else ((), ())
    found = [top / name for name in sorted(files) if refused_entry(top / name, files_refused)]
    return found + [top / name for name in sorted(folders) if refused_entry(top / name, folders_refused)]


def refused_entry(path: Path, patterns: tuple[str, ...]) -> bool:
    return path.is_symlink() or matches(path.name, patterns)


def left_alone(agents: Path, top: Path) -> bool:
    """Whether <top> is in one of <agents>' own LEFT_ALONE folders, whose names never refuse."""
    parts = top.relative_to(agents).parts
    return bool(parts) and parts[0].casefold() in LEFT_ALONE


def agents_findings(agents: Path) -> list[Path]:
    """What in one customization folder (`.agents`, `.agent`, `.gemini`) keeps a window from starting: the
    folder itself when it is a link, not a folder, too large or unreadable, and what `refused_entries` finds
    at any depth, by name only outside its rules, skills and workflows (LEFT_ALONE)."""
    if agents.is_symlink() or not agents.is_dir():
        return [agents]
    found: list[Path] = []
    seen = 0
    for top, folders, files in os.walk(agents, onerror=lambda _error: found.append(agents)):
        seen += len(folders) + len(files)
        if seen > MAX_ENTRIES:
            return [*found, agents]
        found.extend(refused_entries(Path(top), folders, files, not left_alone(agents, Path(top))))
    return list(dict.fromkeys(found))


def workspace_hooks(workdir: Path, home: Path | None = None) -> list[Path]:
    """Everything in a customization folder from <workdir> up to the home folder that keeps an agy window from
    starting, nearest folder first. Home's own `.agent` and `.gemini` are never looked at: `~/.gemini` is
    agy's global config."""
    home = home or Path.home()
    homes = {home.resolve(), Path(os.path.abspath(home))}
    found: list[Path] = []
    for folder in folders_up_to_home(workdir, home):
        names = (AGENTS,) if folder in homes else (AGENTS, *BELOW_HOME)
        for name in names:
            if os.path.lexists(folder / name):
                found.extend(agents_findings(folder / name))
    return list(dict.fromkeys(found))


def main(argv: list[str]) -> int:
    if len(argv) != COMMAND_WORDS or argv[0] != "hooks":
        print((__doc__ or "").strip(), file=sys.stderr)
        return 2
    for path in workspace_hooks(Path(argv[1])):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
