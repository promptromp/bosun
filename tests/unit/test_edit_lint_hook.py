"""tools/edit_lint_hook.py: the PostToolUse hook that tells a window of long lines in a Python file."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
HOOK = REPO / "tools" / "edit_lint_hook.py"
LONG = "x = 'a line far longer than the twenty characters this project allows'\n"


def run_hook(payload: object) -> subprocess.CompletedProcess[str]:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(HOOK)], input=text, capture_output=True, text=True, timeout=60, check=False
    )


def edit_of(path: Path) -> dict[str, object]:
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(path)}}


def project(tmp_path: Path, config: str = "[tool.ruff]\nline-length = 20\n") -> Path:
    (tmp_path / "pyproject.toml").write_text(config)
    (tmp_path / "pkg").mkdir()
    return tmp_path / "pkg"


def test_a_long_line_is_told_to_the_agent(tmp_path: Path) -> None:
    source = project(tmp_path) / "mod.py"
    source.write_text(LONG)
    result = run_hook(edit_of(source))
    assert result.returncode == 2, result.stderr
    assert "wrap them now" in result.stderr
    assert "E501" in result.stderr and "mod.py:1:" in result.stderr


def test_a_file_within_the_limit_passes(tmp_path: Path) -> None:
    source = project(tmp_path) / "mod.py"
    source.write_text("x = 1\n")
    result = run_hook(edit_of(source))
    assert (result.returncode, result.stderr) == (0, "")


def test_only_e501_counts(tmp_path: Path) -> None:
    source = project(tmp_path) / "mod.py"
    source.write_text("import os\n")  # F401, which the commit hook reports, not this one
    assert run_hook(edit_of(source)).returncode == 0


def test_what_it_leaves_alone(tmp_path: Path) -> None:
    pkg = project(tmp_path)
    shell = pkg / "run.sh"
    shell.write_text("echo " + "a" * 60 + "\n")
    assert run_hook(edit_of(shell)).returncode == 0
    assert run_hook(edit_of(pkg / "gone.py")).returncode == 0
    unreadable: list[object] = [
        "not json",
        [],
        {"tool_input": "x"},
        {"tool_input": {}},
        {"tool_input": {"file_path": 3}},
    ]
    for payload in unreadable:
        assert run_hook(payload).returncode == 0


def test_no_ruff_config_means_no_check(tmp_path: Path) -> None:
    source = project(tmp_path, config="[project]\nname = 'other'\n") / "mod.py"
    source.write_text(LONG)
    assert run_hook(edit_of(source)).returncode == 0


def test_the_repository_settings_run_it_after_every_edit() -> None:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    entries = settings["hooks"]["PostToolUse"]
    commands = [
        hook["command"]
        for entry in entries
        if entry["matcher"] == "Edit|Write|MultiEdit"
        for hook in entry["hooks"]
    ]
    assert commands == ['cd "$CLAUDE_PROJECT_DIR" && uv run --quiet python tools/edit_lint_hook.py']
