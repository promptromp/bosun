"""Claude Code's PostToolUse hook for this repository: a Python file just edited, checked for long lines.

`.claude/settings.json` runs it after Edit, Write and MultiEdit. It reads the hook's JSON on stdin, and
when the edited file is Python inside a project whose `pyproject.toml` configures ruff (this checkout or
a worktree of it), runs `ruff check --select E501` on that file alone. A line over the limit is told to
the agent at once (exit 2, the lines on stderr), so a long comment, docstring or test string is wrapped
as it is written, not at the commit hook. Anything else (another file, no ruff config, a hook payload it
cannot read, ruff missing) passes in silence: this only speeds the commit hook's check, never replaces it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


BLOCK = 2  # Claude Code shows a PostToolUse hook's stderr to the agent when it exits 2
PYTHON_SUFFIXES = (".py", ".pyi")


def edited_file(payload: str) -> Path | None:
    """The file the tool call edited, from the hook's JSON; None when there is none."""
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    tool_input = data.get("tool_input") if isinstance(data, dict) else None
    path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
    return Path(path) if isinstance(path, str) and path else None


def ruff_project(path: Path) -> Path | None:
    """The nearest folder above `path` whose pyproject.toml configures ruff, or None."""
    for folder in path.parents:
        pyproject = folder / "pyproject.toml"
        if pyproject.is_file():
            return folder if "[tool.ruff" in pyproject.read_text(errors="replace") else None
    return None


def long_lines(path: Path, project: Path) -> str:
    """ruff's E501 findings for `path` under its project's config, one per line; empty when none."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--select", "E501", "--output-format", "concise",
             "--no-cache", str(path)],
            cwd=project, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 1:  # 0: clean; anything else: ruff itself failed, which is not ours to report
        return ""
    return "\n".join(line for line in result.stdout.splitlines() if "E501" in line)


def main() -> int:
    path = edited_file(sys.stdin.read())
    if path is None or path.suffix not in PYTHON_SUFFIXES or not path.is_file():
        return 0
    project = ruff_project(path.resolve())
    if project is None:
        return 0
    found = long_lines(path, project)
    if not found:
        return 0
    print(f"Lines over the length limit (ruff E501); wrap them now:\n{found}", file=sys.stderr)
    return BLOCK


if __name__ == "__main__":
    sys.exit(main())
