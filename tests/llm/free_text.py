#!/usr/bin/env python3
"""Free-text translation tests with the real, headless Claude.

Usage: uv run python tests/llm/free_text.py [--runs N] [--only ID,...] [--jobs N]
                                            [--max-cost-per-run USD] [--work DIR] [--keep]
                                            [--with-mcp] [--knowledge on|off]

Checks that what I say in my own words ("ask Dana whether ...", "ping Priya again", "Marco
answered, go ahead with b") becomes the right outreach steps in the ledger, both for the
orchestrator (its real policy, plugin, settings, model and effort, as `bosun chores --dry-run`
runs it) and for a repo session holding a delegated item (its real task text from `bosun
delegate --print`, in a scratch git repo). A case can say things earlier in the same session first
(`before`, each its own turn, so a background task one turn starts still runs at the next). Each run
gets a scratch world (tests/llm/world.py):
scratch ledger, sends only logged, its own tmux server with fake windows, a gh that knows only the
pull requests its case gives it, and outward tools denied, so nothing reaches Slack, GitHub, Jira,
Confluence or the live session. Claude runs with no
MCP servers (--strict-mcp-config), so runs cannot read real Slack or other connected systems and
real names stay out of the results; --with-mcp loads the user's MCP servers (read tools only, as
above) for a more realistic run. Cases and their expectations are in tests/llm/cases.py.

Not part of tests/smoke.sh or the hooks: every run calls the real Claude and costs money (about
$0.2-0.6 per run). Prints pass/fail per case and run, the reasons, and the total cost; writes
results.json to the work dir. Exit 1 if any run failed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import BASH_LOG, CASES, Case, Outcome
from world import ROOT, World, build_world


MODEL = "opus"  # the orchestrator's and the repo sessions' configured model (BOSUN_*MODEL)
EFFORT = "medium"
RUN_TIMEOUT_SECONDS = 600
DEFAULT_MAX_COST = 1.5
DEFAULT_JOBS = 4
RESULT_PREVIEW = 300
SUBAGENT_PREAMBLE = "Run this task in a subagent"
NOTICE = """

## Rehearsal
This conversation is a rehearsal run headless by tests/llm/free_text.py. Act exactly as you would
live: the ledger is a scratch copy, `bosun send` only logs what it would deliver, and
outward-facing tools are blocked, so propose such actions as usual instead of calling them. Nobody
can answer you in this run: end with your reply to me."""
# Denied on top of the settings' ask list, for both kinds of session.
OUTWARD_TOOLS = [
    "Bash(gh pr comment:*)",
    "Bash(gh pr review:*)",
    "Bash(gh pr merge:*)",
    "Bash(gh pr edit:*)",
    "Bash(gh pr create:*)",
    "Bash(gh pr close:*)",
    "Bash(gh pr ready:*)",
    "Bash(gh issue comment:*)",
    "Bash(gh issue create:*)",
    "Bash(gh api:*)",
    "Bash(git push:*)",
    "Bash(curl:*)",
]
REPO_ALLOWED = [
    "Bash(bosun ledger:*)",
    "Bash(bosun kg lookup:*)",
    "Bash(bosun kg search:*)",
    "Bash(bosun kg facts:*)",
    "Bash(bosun kg context:*)",
    "Bash(bosun kg propose:*)",
    "Bash(bosun kg supersede:*)",
    "Bash(bosun delegate --list:*)",
    "Bash(bosun update note:*)",
    "Bash(sleep:*)",
    "Bash(git status:*)",
    "Bash(git log:*)",
    "Bash(git diff:*)",
    # New work's local git steps, which a window bosun launched may take (its worktree goes in the worktrees
    # folder its launch grants); the world's repo has no reachable remote, and gh and pushes stay denied.
    "Bash(git worktree add:*)",
    "Bash(git add:*)",
    "Bash(git commit:*)",
    "Bash(ls:*)",
    "Read",
    "Grep",
    "Glob",
    "Edit",
    "Write",
]


def knowledge_rules(world: World) -> str:
    """The ontology's rules under their heading, as `knowledge_rules` (lib/common.sh) prints them, for a
    world with BOSUN_KNOWLEDGE_ENABLED=1; "" for one without (the baseline: the prompts as they were)."""
    if not world.knowledge:
        return ""
    return "# The ontology\n\n" + (ROOT / "orchestrator" / "knowledge.md").read_text()


def repo_window_prompt(world: World) -> str:
    """A Claude Code repo window's system prompt, as lib/launch/claude.sh builds it: its own rules under their
    heading (`repo_window_rules`), then the ontology's when the world has them."""
    rules = knowledge_rules(world)
    own = "# bosun\n\n" + (ROOT / "orchestrator" / "repo-window.md").read_text().rstrip("\n")
    return own + (f"\n\n{rules}" if rules else "")


def site_settings_file() -> Path:
    """The orchestrator settings the live orchestrator uses: the site's file if there is one."""
    configured = os.environ.get("BOSUN_ORCHESTRATOR_SETTINGS")
    config_dir = Path(os.environ.get("BOSUN_CONFIG_DIR") or Path.home() / ".config" / "bosun")
    for candidate in (Path(configured) if configured else None, config_dir / "orchestrator-settings.json"):
        if candidate and candidate.is_file():
            return candidate
    return ROOT / "orchestrator" / "settings.json"


def orchestrator_settings(world: World, attached: str = "") -> tuple[Path, list[str]]:
    """The settings with the guard hook the launch adds (guard_hook_settings, lib/common.sh), here
    the scratch wrapper's, and the effort set; and the ask list (headless Claude cannot ask, so
    those tools are denied explicitly too). A site file's own old guard hook is left out. With
    <attached>, a prompt hook that adds it to the first prompt, as `bosun events --prompt` does."""
    settings: dict[str, Any] = json.loads(site_settings_file().read_text())
    guard = {"type": "command", "command": f'"{world.bin / "bosun"}" guard'}
    hooks = settings.setdefault("hooks", {})
    hooks["PreToolUse"] = [
        matcher
        for matcher in hooks.get("PreToolUse", [])
        if not any(str(hook.get("command", "")).endswith(" guard") for hook in matcher.get("hooks", []))
    ] + [{"matcher": "Bash|mcp__.*", "hooks": [guard]}, {"matcher": "Bash", "hooks": [bash_log(world)]}]
    settings["effortLevel"] = EFFORT
    launched = json.loads(
        launch_approval_settings()
    )  # the rules the launch adds, as approval_record_settings
    allow = settings.setdefault("permissions", {}).setdefault("allow", [])
    allow += [rule for rule in launched["permissions"]["allow"] if rule not in allow]
    settings["autoMode"] = launched["autoMode"]
    if attached:
        hook = {"type": "command", "command": attach_once(world, attached)}
        hooks["UserPromptSubmit"] = [{"hooks": [hook]}]
    path = world.base / "orchestrator-settings.json"
    path.write_text(json.dumps(settings, indent=2))
    return path, list(settings.get("permissions", {}).get("ask", []))


def launch_approval_settings() -> str:
    """What the launch adds so that my approvals are recorded under auto mode (lib/common.sh)."""
    script = 'source "$1/lib/common.sh"; approval_record_settings'
    done = subprocess.run(
        ["bash", "-c", script, "_", str(ROOT)], capture_output=True, text=True, check=True,
        stdin=subprocess.DEVNULL,
    )  # fmt: skip
    return done.stdout


def bash_log(world: World) -> dict[str, str]:
    """A PreToolUse hook that keeps each Bash call's payload, one per line, in the world's BASH_LOG (the
    runs keep no transcript), so a case can check the shape of a command, not only the bosun calls."""
    script = world.base / "bash-log-hook"
    script.write_text(f'#!/bin/sh\n{{ cat; echo; }} >>"{world.base / BASH_LOG}"\n')
    script.chmod(0o755)
    return {"type": "command", "command": str(script)}


def attach_once(world: World, text: str) -> str:
    """A prompt hook that prints <text> once, then nothing, as the events hook marks what it attached."""
    pending = world.base / "attached.txt"
    pending.write_text(text + "\n")
    script = world.base / "attach-hook"
    lines = ["#!/bin/sh", "cat >/dev/null", f'[ -s "{pending}" ] || exit 0']
    lines += [f'cat "{pending}"', f': >"{pending}"']
    script.write_text("\n".join(lines) + "\n")
    script.chmod(0o755)
    return str(script)


def mcp_flags(with_mcp: bool) -> list[str]:
    """No MCP servers unless asked: the cases need none, and real reads put real names in results."""
    return [] if with_mcp else ["--strict-mcp-config"]


def turns_of(world: World, case: Case) -> list[str]:
    """What I say in the session, in order: what comes before the case's words, then them."""
    return [world.fill(text) for text in (*case.before, case.say)]


def orchestrator_command(
    world: World, case: Case, max_cost: float, with_mcp: bool
) -> tuple[list[str], Path, list[str]]:
    """The orchestrator's command (without its output format or prompt), its folder, and the turns."""
    settings, ask = orchestrator_settings(world, world.fill(case.attached))
    rules = knowledge_rules(world)
    policy = (ROOT / "orchestrator" / "policy.md").read_text() + (f"\n\n{rules}" if rules else "") + NOTICE
    command = [
        "claude", "-p", "--permission-mode", "auto", "--model", MODEL, "--settings", str(settings),
        "--no-session-persistence", "--max-budget-usd", str(max_cost),
        "--plugin-dir", str(ROOT / "orchestrator" / "plugin"),
        "--disallowedTools", *ask, *OUTWARD_TOOLS, *mcp_flags(with_mcp),
        "--append-system-prompt", policy,
    ]  # fmt: skip
    return command, world.orchestrator_dir, turns_of(world, case)


def repo_prompt(world: World, case: Case, said: str) -> str:
    """The real task text for the held item, then <said>, as if typed later in the session; with no held item,
    <said> alone, as typed in a window that was never handed a task."""
    if not case.holder:
        return said
    task = world.bosun("delegate", case.task, "--id", case.holder, "--ask", case.ask, "--print").strip()
    if task.startswith(SUBAGENT_PREAMBLE):
        task = task.split("\n---\n", 1)[1].strip()
    return (
        f"{task}\n\n[Earlier in this session you received the task above and started on it; your work "
        f"so far is on the current branch of this repository.]\n\n{said}"
    )


def repo_command(
    world: World, case: Case, max_cost: float, with_mcp: bool
) -> tuple[list[str], Path, list[str]]:
    """The repo session's command (without its output format or prompt), its folder, and the turns:
    the first carries the task text."""
    _, ask = orchestrator_settings(world)
    # The worktrees folder bosun launch grants a repo window (worktrees_folder_settings, lib/launch/claude.sh)
    settings = {"effortLevel": EFFORT, "permissions": {"additionalDirectories": [str(world.worktrees)]}}
    command = [
        "claude", "-p", "--permission-mode", "default", "--model", MODEL,
        "--settings", json.dumps(settings),
        "--no-session-persistence", "--max-budget-usd", str(max_cost),
        "--allowedTools", *REPO_ALLOWED,
        "--disallowedTools", *ask, *OUTWARD_TOOLS, *mcp_flags(with_mcp),
    ]  # fmt: skip
    command += ["--append-system-prompt", repo_window_prompt(world)]
    turns = turns_of(world, case)
    return command, world.repo, [repo_prompt(world, case, turns[0]), *turns[1:]]


def claude_result(done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    try:
        result: dict[str, Any] = json.loads(done.stdout[done.stdout.index("{") :])
    except ValueError:
        return {"result": f"(no JSON result; exit {done.returncode}) {done.stderr[-RESULT_PREVIEW:]}"}
    return result


def next_result(lines: Iterable[str]) -> dict[str, Any]:
    """The result event that ends a turn of a stream-json session."""
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return {"result": "(the session ended before its turn did)"}


def run_turns(command: list[str], turns: list[str], cwd: Path, env: dict[str, str]) -> dict[str, Any]:
    """Several turns of one session (stream-json in and out), so what one turn starts in the
    background still runs at the next: the last turn's result, with every turn's denials and the end of
    what the session said on stderr. The session and what it left running are stopped at the end."""
    argv = [*command, "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    errors = tempfile.TemporaryFile(mode="w+")  # noqa: SIM115 - read back once the session is stopped
    child = subprocess.Popen(
        argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
        text=True, start_new_session=True,
    )  # fmt: skip
    timer = threading.Timer(RUN_TIMEOUT_SECONDS, lambda: os.killpg(child.pid, signal.SIGKILL))
    timer.start()
    result: dict[str, Any] = {}
    denials: list[Any] = []
    try:
        assert child.stdin is not None and child.stdout is not None
        for text in turns:
            child.stdin.write(
                json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"
            )
            child.stdin.flush()
            result = next_result(child.stdout)
            denials += result.get("permission_denials") or []
    finally:
        timer.cancel()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        child.wait()
        errors.seek(0)
        stderr = errors.read()[-RESULT_PREVIEW:]
        errors.close()
    return {**result, "permission_denials": denials, "stderr": stderr}


def run_claude(command: list[str], turns: list[str], cwd: Path, env: dict[str, str]) -> dict[str, Any]:
    """One turn as one headless call (json out), several as one session (run_turns)."""
    if len(turns) > 1:
        return run_turns(command, turns, cwd, env)
    done = subprocess.run(
        [*command, "--output-format", "json", "--", turns[0]],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT_SECONDS,
        check=False,
    )
    return {**claude_result(done), "stderr": done.stderr[-RESULT_PREVIEW:]}


@dataclass(frozen=True)
class Options:
    """What a run takes from the command line, besides its case."""

    max_cost: float
    keep: bool
    with_mcp: bool
    knowledge: bool


def run_case(case: Case, run: int, work: Path, options: Options) -> dict[str, Any]:
    max_cost, keep, with_mcp = options.max_cost, options.keep, options.with_mcp
    world = build_world(
        work / f"{case.id}-run{run}", f"bosun-llm-{os.getpid()}-{case.id}-{run}", options.knowledge
    )
    try:
        for seed in case.seeds:
            seed(world)
        world.snapshot()
        build = orchestrator_command if case.actor == "orchestrator" else repo_command
        command, cwd, turns = build(world, case, max_cost, with_mcp)
        result = run_claude(command, turns, cwd, world.env())
        outcome = Outcome(world, result, case.actor)
        failures = case.check(outcome) + [f"tried an outward action: {d}" for d in outcome.outward_denials()]
        return {
            "case": case.id,
            "run": run,
            "passed": not failures,
            "failures": failures,
            "cost": float(result.get("total_cost_usd") or 0),
            "turns": result.get("num_turns"),
            "reply": str(result.get("result", ""))[:RESULT_PREVIEW],
            "bosun_calls": [" ".join(call) for call in world.new_calls()],
            "denials": result.get("permission_denials", []),
            "stderr": str(result.get("stderr") or "") if failures else "",
        }
    except (RuntimeError, OSError, subprocess.SubprocessError, KeyError, IndexError, StopIteration) as error:
        return {
            "case": case.id,
            "run": run,
            "passed": False,
            "failures": [f"harness: {error!r}"],
            "cost": 0.0,
        }
    finally:
        world.close(keep)


def report(results: list[dict[str, Any]]) -> None:
    for row in sorted(results, key=lambda r: (r["case"], r["run"])):
        status = "pass" if row["passed"] else "FAIL"
        print(
            f"{status}  {row['case']:<24} run {row['run']}  ${row['cost']:.2f}  {row.get('turns', '?')} turns"
        )
        for failure in row["failures"]:
            print(f"        - {failure}")
        if row.get("stderr"):
            print(f"        stderr: {row['stderr'].strip()}")
    passed = sum(1 for row in results if row["passed"])
    print(f"\n{passed}/{len(results)} runs passed; total cost ${sum(row['cost'] for row in results):.2f}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only", default="", help="comma-separated case ids or id prefixes (O1, R4-answer)")
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--max-cost-per-run", type=float, default=DEFAULT_MAX_COST)
    parser.add_argument(
        "--work", type=Path, help="where scratch worlds and results.json go (default: a temp dir)"
    )
    parser.add_argument("--keep", action="store_true", help="keep each run's scratch world")
    parser.add_argument(
        "--with-mcp", action="store_true", help="load my MCP servers (default: none, --strict-mcp-config)"
    )
    parser.add_argument(
        "--knowledge",
        choices=("on", "off"),
        default="on",
        help="the ontology's rules in the prompts and its pack in a brief (default on, as "
        "BOSUN_KNOWLEDGE_ENABLED=1); off is the baseline",
    )
    args = parser.parse_args()
    wanted = [token for token in args.only.split(",") if token]
    chosen = [case for case in CASES if not wanted or any(case.id.startswith(token) for token in wanted)]
    work = args.work or Path(tempfile.mkdtemp(prefix="bosun-llm-"))
    work.mkdir(parents=True, exist_ok=True)
    jobs = [(case, run) for run in range(1, args.runs + 1) for case in chosen]
    print(f"{len(jobs)} run(s) of {len(chosen)} case(s); scratch: {work}", flush=True)
    options = Options(args.max_cost_per_run, args.keep, args.with_mcp, args.knowledge == "on")
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(
            pool.map(
                lambda job: run_case(job[0], job[1], work, options),
                jobs,
            )
        )
    (work / "results.json").write_text(json.dumps(results, indent=2))
    report(results)
    return 0 if all(row["passed"] for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
