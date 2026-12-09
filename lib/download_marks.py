"""macOS's download mark on an agent's own programs, and taking it off where Gatekeeper would let them
through.

A program a Homebrew cask installs carries the mark (com.apple.quarantine). macOS holds its first launch from
a window of bosun's tmux server, most likely for a prompt on the screen that nobody answers, and every later
launch of that file waits behind it; a copy without the mark starts at once (seen in the Mac VM, 2026-12-06
and 2026-12-09: docs/design/harnesses.md#the-code-mode-hosts-first-launch). A person who answered the prompt
would let it through; bosun does what that answer does, for an agent's own programs only, and only once
codesign confirms what Gatekeeper checks first: a valid signature, notarized by Apple, with a Developer ID of
the team that signed the agent's own command. Whatever is not confirmed keeps its mark, and the launch goes
on.

Shared by the agent modules (lib/codex_state.py, lib/claude_state.py), which say which programs are
theirs; neither imports the other. Every tool runs with no terminal as its input, and none of them ever
starts a program it looks at."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path


QUARANTINE = "com.apple.quarantine"
# codesign asks Apple over the network whether a program was notarized (a bare program cannot carry the
# ticket): past this, the answer counts as no, the mark stays, and the window starts without waiting longer
CODESIGN_SECONDS = 30
Run = Callable[[Sequence[str], float | None], "subprocess.CompletedProcess[str]"]


def run(argv: Sequence[str], timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=timeout
    )


def marked(path: Path, runner: Run = run) -> bool:
    """Whether <path> carries the download mark. False where there is no xattr (not macOS): nothing marks
    it."""
    try:
        return runner(["xattr", "-p", QUARANTINE, str(path)], None).returncode == 0
    except OSError:
        return False


def signing_team(path: Path, runner: Run = run) -> str | None:
    """The Team ID of the Developer ID that signed <path>, as codesign reports it; None: unsigned, ad hoc or
    unreadable. Only names the team a requirement is then checked against (notarized_for): it proves
    nothing."""
    try:
        result = runner(["codesign", "-dv", "--verbose=2", str(path)], CODESIGN_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in (result.stderr + result.stdout).splitlines():
        key, _, value = line.partition("=")
        if key == "TeamIdentifier" and value.strip() not in ("", "not set"):
            return value.strip()
    return None


def requirement(team: str) -> str:
    """What a program must meet to be let through: notarized by Apple, and signed by a certificate Apple
    issued (anchor apple generic) to <team>."""
    return f'notarized and anchor apple generic and certificate leaf[subject.OU] = "{team}"'


def notarized_for(path: Path, team: str, runner: Run = run) -> bool:
    """Whether codesign confirms that <path>'s signature is valid and meets requirement(team): exit 0 only.
    A codesign that fails, cannot be run or takes longer than CODESIGN_SECONDS is a no."""
    argv = ["codesign", "--verify", "--strict", "--check-notarization", f"-R={requirement(team)}", str(path)]
    try:
        return runner(argv, CODESIGN_SECONDS).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def take_off(path: Path, runner: Run = run) -> str | None:
    """Takes the mark off <path>; None when done, else why not (xattr's own words)."""
    try:
        result = runner(["xattr", "-d", QUARANTINE, str(path)], None)
    except OSError as error:
        return str(error)
    return None if result.returncode == 0 else (result.stderr.strip() or f"xattr exited {result.returncode}")


def let_through(
    signer: Path, programs: Iterable[Path], runner: Run = run, dry_run: bool = False
) -> list[str]:
    """Takes the download mark off each of <programs> that carries it and that codesign confirms Apple
    notarized for the team that signed <signer> (the agent's own command, which may be among them). A line per
    marked program, saying what came of it; nothing when none is marked, or for a mark another launch took
    off meanwhile. <dry_run>: says what it would take off, and takes nothing off."""
    held = [path for path in programs if marked(path, runner)]
    if not held:
        return []
    team = signing_team(signer, runner)
    if team is None:
        names = ", ".join(str(path) for path in held)
        return [f"left macOS's download mark on {names}: {signer} is not signed with a Developer ID"]
    lines = [one_through(signer, team, path, runner, dry_run) for path in held]
    return [line for line in lines if line]


def one_through(signer: Path, team: str, path: Path, runner: Run, dry_run: bool) -> str:
    """let_through for one marked program: what came of it; empty when another window's launch took the mark
    off while this one checked (xattr -d then finds none, which is no failure)."""
    if not notarized_for(path, team, runner):
        return (
            f"left macOS's download mark on {path}: codesign did not confirm that Apple notarized it for "
            f"team {team}, which signed {signer.name}"
        )
    if dry_run:
        return f"would take macOS's download mark off {path} (notarized by Apple, signed by team {team})"
    why = take_off(path, runner)
    if why is None:
        return (
            f"took macOS's download mark off {path} (notarized by Apple, signed by team {team}, as "
            f"{signer.name} is)"
        )
    return "" if not marked(path, runner) else f"could not take macOS's download mark off {path}: {why}"


def would_let_through(signer: Path, path: Path, runner: Run = run) -> bool:
    """Whether let_through would take <path>'s mark off, changing nothing: what bosun doctor asks."""
    team = signing_team(signer, runner)
    return team is not None and notarized_for(path, team, runner)


def installed(agent_bin: str) -> Path | None:
    """The program <agent_bin> runs, through its links (Homebrew's bin links to the cask's); None: none."""
    found = shutil.which(agent_bin)
    return None if found is None else Path(os.path.realpath(found))


def clears() -> bool:
    """Whether bosun launch takes the marks off (BOSUN_CLEAR_DOWNLOAD_MARKS, passed by the caller; 1 unless
    0)."""
    return os.environ.get("BOSUN_CLEAR_DOWNLOAD_MARKS", "1") != "0"


def running(path: Path) -> bool:
    """Whether a process runs <path> itself (its command line starts with it, not one that only names it)
    and has used some CPU: a launch macOS holds sits before its first instruction (_dyld_start), at no CPU
    time."""
    result = subprocess.run(
        ["ps", "-axww", "-o", "time=,command="],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    for line in result.stdout.splitlines():
        cpu, _, command = line.strip().partition(" ")
        command = command.lstrip()
        if (command == str(path) or command.startswith(f"{path} ")) and cpu.strip("0:.") != "":
            return True
    return False


@dataclass(frozen=True)
class Wording:
    """How bosun doctor names an agent's program in its line: <program> ("Codex's code-mode host"), <window>
    ("Codex window"), <signer> (the command whose team counts, "codex"), and <held>: what a held first
    launch does, then what a person can do about it, with the program's path at {path}."""

    program: str
    window: str
    signer: str
    held: str


def finding(program: Path, signer: Path, words: Wording) -> tuple[str, str]:
    """What bosun doctor says of <program>: fine with no download mark, or once it is seen running (macOS
    let it start), or when the next window's launch will take the mark off (let_through would); a warning
    otherwise, since whether it was ever let through is kept where only root reads it (syspolicyd's
    ExecPolicy), and a launch over ssh left the mark as it was. Changes nothing: it never launches the
    program or touches its mark."""
    if not marked(program):
        return (
            "ok",
            f"{words.program} has no download mark, so macOS does not hold its first launch ({program})",
        )
    if running(program):
        return "ok", f"{words.program} runs, so macOS let it start ({program})"
    if clears() and would_let_through(signer, program):
        return "ok", (
            f"{words.program} ({program}) carries macOS's download mark, which bosun takes off when it "
            f"starts the next {words.window}: Apple notarized it for the team that signed {words.signer}"
        )
    why = (
        "BOSUN_CLEAR_DOWNLOAD_MARKS is 0, so bosun leaves it"
        if not clears()
        else f"codesign did not confirm that Apple notarized it for the team that signed {words.signer}, so "
        "bosun leaves it"
    )
    return "warn", (
        f"{words.program} ({program}) carries macOS's download mark and is not running now ({why}): "
        + words.held.format(path=program)
    )
