"""Claude Code's PostToolUse hook for this repository: Python just changed, formatted, checked for long lines.

`.claude/settings.json` runs it after Edit, Write and MultiEdit, and after Bash. It reads the hook's JSON on
stdin.

- After an edit of a Python file inside a project whose `pyproject.toml` configures ruff (this checkout or a
  worktree of it), it runs `ruff format` on that file, then `ruff check --select E501` on it.
- After a Bash command that names a `.py` file (a script that edits files, as a window often writes them), it
  runs the same check, without formatting, on the Python files changed but not committed in the command's git
  tree.

A line over the limit is told to the agent at once (exit 2, the lines on stderr), so a long comment, docstring
or test string is wrapped as it is written, not at the commit hook. Anything else (another file, no ruff
config, a hook payload it cannot read, ruff or git missing) passes in silence: this only speeds the commit
hook's checks, never replaces them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


BLOCK = 2  # Claude Code shows a PostToolUse hook's stderr to the agent when it exits 2
PYTHON_SUFFIXES = (".py", ".pyi")
MAX_FILES = 200  # a tree with more changed Python files than this is checked by the commit hook alone
EDIT_HEADER = "Lines over the length limit (ruff E501); wrap them now:"
BASH_HEADER = "Lines over the length limit (ruff E501) in the Python files changed here; wrap them now:"


def read_payload(text: str) -> dict[str, Any] | None:
    """The hook's JSON object, or None when it is not one."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def tool_input(data: dict[str, Any], key: str) -> str | None:
    """A string field of the tool call's input, or None."""
    found = data.get("tool_input")
    value = found.get(key) if isinstance(found, dict) else None
    return value if isinstance(value, str) and value else None


def edited_file(data: dict[str, Any]) -> Path | None:
    """The Python file an Edit, Write or MultiEdit changed, when it is one that is there; None otherwise."""
    path = tool_input(data, "file_path")
    if path is None or not path.endswith(PYTHON_SUFFIXES):
        return None
    return Path(path) if Path(path).is_file() else None


def git_lines(cwd: str, *args: str) -> list[str]:
    """A git command's NUL- or newline-separated output in `cwd`; empty when git fails."""
    try:
        result = subprocess.run(
            ["git", "-C", cwd, *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [part for part in result.stdout.replace("\0", "\n").splitlines() if part]


def changed_python(cwd: str) -> list[Path]:
    """The Python files changed but not committed (modified, added or new) in the git tree of `cwd`."""
    top = git_lines(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return []
    names = git_lines(top[0], "diff", "--name-only", "-z", "--diff-filter=d", "HEAD")
    names += git_lines(top[0], "ls-files", "--others", "--exclude-standard", "-z")
    paths = sorted({Path(top[0]) / name for name in names if name.endswith(PYTHON_SUFFIXES)})
    return [path for path in paths if path.is_file()][:MAX_FILES]


def bash_files(data: dict[str, Any]) -> list[Path]:
    """The Python files a Bash command may have changed: none unless the command names a `.py` file."""
    command = tool_input(data, "command")
    cwd = data.get("cwd")
    if command is None or ".py" not in command or not isinstance(cwd, str) or not cwd:
        return []
    return changed_python(cwd)


def ruff_project(path: Path) -> Path | None:
    """The nearest folder above `path` whose pyproject.toml configures ruff, or None."""
    for folder in path.parents:
        pyproject = folder / "pyproject.toml"
        if pyproject.is_file():
            return folder if "[tool.ruff" in pyproject.read_text(errors="replace") else None
    return None


def ruff(project: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """ruff of this environment, run in `project`; None when it cannot run."""
    try:
        return subprocess.run(
            [sys.executable, "-m", "ruff", *args],
            cwd=project, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None


def long_lines(paths: list[Path], project: Path) -> str:
    """ruff's E501 findings for `paths` under their project's config, one per line; empty when none."""
    result = ruff(
        project, "check", "--select", "E501", "--output-format", "concise", "--no-cache", *map(str, paths)
    )
    if (
        result is None or result.returncode != 1
    ):  # 0: clean; anything else: ruff failed, which is not ours to report
        return ""
    return "\n".join(line for line in result.stdout.splitlines() if "E501" in line)


def check(paths: list[Path], formatted: bool) -> str:
    """The E501 findings of `paths` (formatted first when `formatted`), grouped by their ruff project."""
    projects: dict[Path, list[Path]] = {}
    for path in paths:
        project = ruff_project(path.resolve())
        if project is not None:
            projects.setdefault(project, []).append(path)
    found = []
    for project, members in projects.items():
        if formatted:
            ruff(project, "format", "--no-cache", *map(str, members))  # a syntax error is the commit hook's
        found.append(long_lines(members, project))
    return "\n".join(part for part in found if part)


def main() -> int:
    data = read_payload(sys.stdin.read())
    if data is None:
        return 0
    edited = edited_file(data)
    paths, header = ([edited], EDIT_HEADER) if edited else (bash_files(data), BASH_HEADER)
    found = check(paths, formatted=edited is not None) if paths else ""
    if not found:
        return 0
    print(f"{header}\n{found}", file=sys.stderr)
    return BLOCK


if __name__ == "__main__":
    sys.exit(main())
