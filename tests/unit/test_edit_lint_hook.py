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


def test_the_repository_settings_run_it_after_every_edit_and_bash_command() -> None:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    entries = settings["hooks"]["PostToolUse"]
    for matcher in ("Edit|Write|MultiEdit", "Bash"):
        commands = [
            hook["command"] for entry in entries if entry["matcher"] == matcher for hook in entry["hooks"]
        ]
        assert commands == ['cd "$CLAUDE_PROJECT_DIR" && uv run --quiet python tools/edit_lint_hook.py'], (
            matcher
        )


def test_an_edit_is_formatted_before_the_check(tmp_path: Path) -> None:
    source = project(tmp_path, config="[tool.ruff]\nline-length = 40\n") / "mod.py"
    source.write_text("x = call(aaaaaaaaaa, bbbbbbbbbb, cccccccccc, dddddddddd)\n")
    result = run_hook(edit_of(source))
    assert (result.returncode, result.stderr) == (0, ""), (
        "the formatter wraps code, so nothing is left to tell"
    )
    assert source.read_text().count("\n") > 1


def git_project(tmp_path: Path) -> Path:
    pkg = project(tmp_path)
    git_project_at(tmp_path)
    return pkg


def git_project_at(tmp_path: Path) -> None:
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                                                 "commit", "-qm", "base"]):  # fmt: skip
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)


def bash_in(cwd: Path, command: str) -> dict[str, object]:
    return {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}


def test_a_bash_command_naming_python_checks_the_changed_files(tmp_path: Path) -> None:
    pkg = git_project(tmp_path)
    (pkg / "new.py").write_text(LONG)  # untracked
    (pkg / "fine.py").write_text("x = 1\n")
    result = run_hook(bash_in(pkg, "python3 - <<'EOF'\nopen('pkg/new.py', 'w')\nEOF"))
    assert result.returncode == 2, result.stderr
    assert "in the Python files changed here" in result.stderr
    assert "new.py:1:" in result.stderr and "fine.py" not in result.stderr
    assert (pkg / "new.py").read_text() == LONG, "a Bash command's files are checked, never formatted"


def test_a_bash_command_not_naming_python_or_outside_git_passes(tmp_path: Path) -> None:
    (tmp_path / "repo").mkdir()
    pkg = git_project(tmp_path / "repo")
    (pkg / "new.py").write_text(LONG)
    assert run_hook(bash_in(pkg, "ls -la")).returncode == 0
    elsewhere = tmp_path / "plain"
    elsewhere.mkdir()
    (elsewhere / "pyproject.toml").write_text("[tool.ruff]\nline-length = 20\n")
    (elsewhere / "mod.py").write_text(LONG)
    assert run_hook(bash_in(elsewhere, "python3 mod.py")).returncode == 0
    assert run_hook({"tool_name": "Bash", "tool_input": {"command": "python3 x.py"}}).returncode == 0


def test_a_committed_long_line_is_not_told_after_bash(tmp_path: Path) -> None:
    pkg = project(tmp_path)
    (pkg / "old.py").write_text(LONG)
    git_project_at(tmp_path)
    assert run_hook(bash_in(pkg, "uv run pytest pkg/old.py")).returncode == 0
