#!/usr/bin/env python3
"""`bosun init`: set bosun up from what this Mac shows, or from an answers file.

lib/init_detect.py finds the facts, lib/init_plan.py recommends answers and plans the changes, and
this file prints the plan and carries it out: it writes the config (with backups), trusts the
folders, then runs install.sh, which already knows launchd, pmset and `bosun doctor`. Design:
docs/design/init.md.

Exit status: 0 done (or only printed), 1 blocked or install.sh stopped at a step, 2 bad usage or answers,
3 set up, and `bosun doctor` found problems (listed last).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

import agent_state
import init_detect
import init_plan
import init_terminal
import init_wizard
import term_look
from init_plan import Answers, AnswersError, DirState, Facts, Plan, RepoUse
from install_paths import install_bin, install_path


ROOT = Path(__file__).resolve().parents[1]
EXIT_BLOCKED = 1
EXIT_USAGE = 2
EXIT_DOCTOR = 3  # set up, with the problems `bosun doctor` found; install.sh's own exit status for that
FAIL_LINE = "  FAIL  "  # how `bosun doctor` begins a check that failed
UNDER_A_LINE = "    "  # how it indents what it lists under one (the missing tools, a store's findings)
ERROR_MARK = "ERROR: "  # how lib/common.sh's die says what stopped a script
LAST_LINES = 3  # of what install.sh printed, said again when doctor stopped without saying what failed
UNATTENDED_VARIABLE = "BOSUN_INIT_UNATTENDED"  # what get.sh --unattended sets: --unattended
# What get.sh hands init for this run only (init_detect's CHANNEL_VARIABLE among them): never for the windows
HANDED_OVER = frozenset({"BOSUN_USER_PATH", "BOSUN_RERUN", UNATTENDED_VARIABLE, init_detect.CHANNEL_VARIABLE})


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bosun init", description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--recommended", action="store_true", help="carry out the recommended plan")
    parser.add_argument(
        "--unattended",
        action="store_true",
        help="with --recommended (get.sh's): a first run sets up no repo windows or connectors",
    )
    source.add_argument(
        "--answers", metavar="FILE", help="carry out the plan for these answers (- for stdin)"
    )
    parser.add_argument(
        "--force", action="store_true", help="replace a sessions.yml that lists other windows"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the plan and stop")
    show = parser.add_mutually_exclusive_group()
    show.add_argument("--detect", action="store_true", help="print what was found, as JSON")
    show.add_argument("--print-answers", action="store_true", help="print the answers, as JSON")
    args = parser.parse_args(argv)
    if args.unattended and not args.recommended:
        parser.error("--unattended goes with --recommended")
    # get.sh hands it over as a variable, which an older bosun ignores (a flag would stop it).
    args.unattended = args.unattended or (args.recommended and os.environ.get(UNATTENDED_VARIABLE) == "1")
    return args


def printable(facts: Facts) -> dict[str, object]:
    """The facts, with which config files and settings exist but not what they say: people paste this
    into issues, and bosun.env can hold a webhook."""
    names_only = replace(
        facts, files=dict.fromkeys(sorted(facts.files), ""), env=dict.fromkeys(sorted(facts.env), "")
    )
    return asdict(names_only)


def load_answers(source: str | None, base: Answers) -> Answers:
    if source is None:
        return base
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
        return init_plan.answers_from_json(json.loads(text), base)
    except OSError as error:
        raise AnswersError(f"cannot read {source}: {error.strerror}") from error
    except json.JSONDecodeError as error:
        raise AnswersError(f"{source} is not JSON: {error}") from error


def is_trusted(folder: str, harness: str) -> bool:
    """`bosun trust` covers the orchestrator's agent and the one chosen, so this asks both."""
    return all(
        agent_state.AGENTS[agent].trusted(folder) for agent in {agent_state.ORCHESTRATOR_HARNESS, harness}
    )


def dir_state(answers: Answers) -> DirState:
    folders = list(dict.fromkeys([*(r.dir for r in answers.repos), answers.repos_dir]))
    missing = [folder for folder in folders if not Path(folder).expanduser().is_dir()]
    untrusted = [
        str(Path(folder).expanduser())
        for folder in folders
        if folder not in missing and not is_trusted(str(Path(folder).expanduser()), answers.harness)
    ]
    return DirState(tuple(missing), tuple(untrusted))


def show(text: str) -> None:
    """A line of the installer's own, in its look (lib/term_look.py) as this terminal can show it."""
    term_look.say(text, sys.stdout)


def write_file(path: Path, text: str) -> None:
    """Atomically, so a reader never sees half a config: bosun.env is read by every command."""
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", delete=False) as temp:
        temp.write(text)
    if path.exists():
        shutil.copymode(path, temp.name)
    else:
        os.chmod(temp.name, 0o644)
    os.replace(temp.name, path)


def apply_files(plan: Plan, config_dir: Path, stamp: str) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    for change in plan.files:
        if change.action not in init_plan.CHANGING:
            continue
        path = config_dir / change.name
        write_with_backup(path, change.text, stamp)
        show(term_look.ok(f"Wrote {path}"))


def write_with_backup(path: Path, text: str, stamp: str, *, found: bool = True) -> Path | None:
    """<text> as <path>, after a copy of what it was as `<name>.pre-init-<stamp>`: one per run, the first, so
    it holds the file as the run found it, however many times the run writes it. With <found> False the
    file is one this run made: there is no copy of what the run itself wrote. Returns that copy, or None when
    there is none (no file was there, or <found> is False)."""
    backup = None
    if found and path.exists():
        backup = path.with_name(f"{path.name}.pre-init-{stamp}")
        if not backup.exists():
            shutil.copy2(path, backup)
            show(term_look.detail(f"backed up {path.name} as {backup.name}"))
    write_file(path, text)
    return backup


def can_ask_for_sudo() -> bool:
    if sys.stdin.isatty():
        return True
    return init_detect.output_of("sudo", "-n", "true") is not None


@dataclass(frozen=True)
class Installed:
    """What install.sh came to: its exit status, and from what it printed, what stopped it (its last ERROR
    line) or the problems `bosun doctor` found (each FAIL line, with what is listed under it)."""

    status: int
    error: str = ""
    problems: tuple[str, ...] = ()
    last_lines: tuple[str, ...] = ()  # what it printed last, said again when doctor stopped with no FAIL line

    @property
    def set_up(self) -> bool:
        """Every step of install.sh was made: doctor found nothing, or only problems (EXIT_DOCTOR)."""
        return self.status in (0, EXIT_DOCTOR)


def doctor_problems(lines: Sequence[str]) -> tuple[str, ...]:
    """The FAIL lines of `bosun doctor` among <lines>, each with the lines indented under it."""
    found: list[str] = []
    under_a_failure = False
    for line in lines:
        if line.startswith(FAIL_LINE):
            found.append(line)
            under_a_failure = True
        elif under_a_failure and line.startswith(UNDER_A_LINE):
            found[-1] += "\n" + line
        else:
            under_a_failure = False
    return tuple(found)


def last_error(lines: Sequence[str]) -> str:
    """What the last ERROR line among <lines> says (lib/common.sh's die), or ""."""
    said = [line.split(ERROR_MARK, 1)[1] for line in lines if ERROR_MARK in line]
    return said[-1].strip() if said else ""


def run_shown(command: Sequence[str], env: Mapping[str, str] | None = None) -> tuple[int, list[str]]:
    """<command> run, each line it prints (its stderr with it) shown as it comes, and kept: its exit status
    and its lines."""
    lines = []
    with subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        env=None if env is None else dict(env),
    ) as process:
        for line in process.stdout or ():
            print(line, end="", flush=True)
            lines.append(line.rstrip("\n"))
    return process.returncode, lines


def cancel_by_hand(event: str) -> str:
    """What to run to cancel bosun's own wake <event> by hand: install.sh's --cancel-wake, which looks again
    before it does, since `sudo pmset repeat cancel` takes every repeating event."""
    command = shlex.join([str(install_path(ROOT) / "install.sh"), "--cancel-wake", event])
    only = f"it runs {init_plan.CANCEL_WAKE} only while bosun's wake is pmset's one repeating event"
    return f"{command} ({only}: {init_plan.CANCEL_TAKES_ALL})"


def run_steps(plan: Plan) -> Installed:
    """Trust the folders, then let install.sh do the rest: what it came to."""
    sys.stdout.flush()  # what was printed so far comes before what these print
    if plan.trust:
        subprocess.run([str(ROOT / "bin" / "bosun"), "trust", "--any", *plan.trust], check=False)
    flags = []
    for command, flag, by_hand in (
        (plan.wake_command, ["--with-wake"], plan.wake_command),
        (plan.cancel_wake, ["--cancel-wake", plan.cancel_event], cancel_by_hand(plan.cancel_event)),
    ):
        if not command:
            continue
        if can_ask_for_sudo():
            flags += flag
        else:
            print(f"No terminal to ask for your password, so run this once yourself: {by_hand}", flush=True)
    status, lines = run_shown([str(ROOT / "install.sh"), *flags], install_environment(os.environ))
    if status == EXIT_DOCTOR:
        said = tuple(line for line in lines if line.strip())[-LAST_LINES:]
        return Installed(status, problems=doctor_problems(lines), last_lines=said)
    return Installed(status, error="" if status == 0 else last_error(lines))


def install_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """install.sh's environment: init's, with its heading said already (carry_out says it), and colour as
    init's own terminal takes it, since install.sh and bosun doctor write into init's pipe."""
    env = {**environ, "BOSUN_SETUP_HEADED": "1"}
    if term_look.wants_color(sys.stdout, environ):
        env[term_look.COLOR_ENV] = "1"
    return env


def bosun_app(*argv: str) -> bool:
    """`bosun app <argv>`, which says its own one line when it refuses; whether it went through."""
    sys.stdout.flush()
    return subprocess.run([str(ROOT / "bin" / "bosun"), "app", *argv], check=False).returncode == 0


def follow_the_config() -> None:
    """The launchd jobs made to follow bosun.env again, as install.sh makes them (the shell's
    reload_changed_jobs: a job no longer wanted is unloaded and its plist removed). A job that could not be
    reloaded is a line, never a failed init: install.sh, run again, does it."""
    script = 'source "$1/lib/common.sh"; load_config; reload_changed_jobs'
    done = subprocess.run(["bash", "-c", script, "_", str(ROOT)], check=False, stdout=subprocess.DEVNULL)
    if done.returncode != 0:
        print(
            "\nbosun's launchd jobs could not be reloaded to follow bosun.env (see above); "
            "install.sh, run again, sets them right."
        )


def add_the_app(plan: Plan, config_dir: Path, stamp: str, *, env_found: bool = True) -> None:
    """The menu bar app, once install.sh has made bosun work: installed, or updated where it is already there
    (a re-run must not relaunch an app in use), and opened at login (a no-op when it already is). A refused
    install, such as no network, is a line, never a failed init: bosun does not need the app, and bosun.env
    goes back to saying it is not there (<env_found>: whether this run found a bosun.env, else the one it
    writes back is its own, and gets no backup). Init is the only writer of bosun.env: `bosun app` is not."""
    if not bosun_app(plan.app_verb):
        if plan.app_verb == "install":
            env = config_dir / init_plan.ENV_FILE
            write_with_backup(
                env, init_plan.menu_app_off(env.read_text(), plan.console_before), stamp, found=env_found
            )
            follow_the_config()  # install.sh loaded the console's job while the config still said yes
            print(
                "\nbosun.app was not added, and bosun.env says so (BOSUN_MENU_APP is 0): bosun is set up "
                "without it. `bosun app install` adds it later."
            )
            return
        print("\nbosun.app could not be updated; `bosun app update` tries again.")  # it is there: go on
    if not bosun_app("login", "on"):
        print("\nOpen at Login was not turned on; `bosun app login on` does it.")


def user_path() -> str:
    """Your PATH, not the one bosun's scripts extend: what your own shell will find."""
    return os.environ.get("BOSUN_USER_PATH") or os.environ.get("PATH") or ""


def path_note() -> str:
    """How to reach `bosun`, if the folder install.sh links it in is not on your PATH."""
    if str(Path.home() / ".local" / "bin") in user_path().split(os.pathsep):
        return ""
    return (
        "\n`bosun` is in ~/.local/bin, which is not on your PATH. To add it:"
        "\n  echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> ~/.zshrc && exec zsh"
    )


def apply_hint() -> str:
    command = "bosun init" if shutil.which("bosun", path=user_path()) else f"{install_bin(ROOT)} init"
    return (
        f"\nTo carry it out: {command} --recommended"
        f"\nTo change something: {command} --print-answers > answers.json, edit it, then "
        f"{command} --answers answers.json"
    )


def stopped_line(installed: Installed) -> str:
    """Why init stopped, when install.sh stopped at a step: what it said stopped it."""
    what = installed.error or f"it exited with {installed.status}, without saying why"
    return f"\ninstall.sh stopped before it was done: {what}. Fix that, then run bosun init again."


def doctor_closing(installed: Installed) -> str:
    """The last thing init says when `bosun doctor` found problems: each of them, said again; or, when it
    stopped without a FAIL line, the last lines it printed."""
    if installed.problems:
        listed = "\n".join(installed.problems)
        return f"\n`bosun doctor` found problems:\n{listed}\nFix them, then run bosun doctor again to check."
    if installed.status == EXIT_DOCTOR:
        said = "\n".join(installed.last_lines) or "(nothing)"
        return (
            f"\n`bosun doctor` stopped before it was done; it said last:\n{said}\n"
            "Run bosun doctor to see it whole."
        )
    return ""


def carry_out(plan: Plan, config_dir: Path) -> Installed:
    """The plan carried out: the files, install.sh, then the app, once install.sh made every step (doctor's
    problems are said last, by the caller: doctor_closing)."""
    if plan.blockers:
        print("\nNothing was changed: fix what is under Blocked first.", file=sys.stderr)
        return Installed(EXIT_BLOCKED)
    show("\n" + term_look.heading("Setting up"))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    env_found = (config_dir / init_plan.ENV_FILE).exists()  # before this run writes it
    apply_files(plan, config_dir, stamp)
    installed = run_steps(plan)
    if not installed.set_up:
        print(stopped_line(installed), file=sys.stderr)
        return replace(installed, status=EXIT_BLOCKED)
    if plan.menu_app:
        add_the_app(plan, config_dir, stamp, env_found=env_found)
    print(path_note(), end="\n" if path_note() else "")
    return installed


def finished(installed: Installed) -> int:
    """init's exit status for what carry_out came to, after saying doctor's problems last."""
    closing = doctor_closing(installed)
    if closing:
        sys.stdout.flush()  # what init said before comes first
        print(closing, file=sys.stderr)
    return installed.status


def typed_repo(typed: str) -> RepoUse | None:
    folder = Path(typed).expanduser()
    if not folder.is_dir():
        return None
    root = init_detect.repo_root(folder) or folder
    return RepoUse(str(root), 0, init_detect.github_owner(root))


def wants_wizard(args: argparse.Namespace) -> bool:
    asked_for_something = args.recommended or args.answers is not None or args.dry_run or args.print_answers
    return not asked_for_something and sys.stdin.isatty() and sys.stdout.isatty()


def windows_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment the windows start with: init's, without what get.sh handed it for this run and without
    the settings bosun.env now holds from the answers (`curl ... | BOSUN_HARNESS=codex sh` among them). `bosun
    start` starts the tmux server with it, whose every window and command would keep them, beating bosun.env
    (an exported BOSUN_* setting does) until the server ends. A setting init does not write (BOSUN_CONFIG_DIR,
    say) passes, as a real override."""
    answered = init_plan.answer_keys()
    return {key: value for key, value in environ.items() if key not in HANDED_OVER and key not in answered}


def start_windows() -> None:
    show("\n" + term_look.heading("Starting bosun"))
    sys.stdout.flush()
    subprocess.run([str(ROOT / "bin" / "bosun"), "start"], check=False, env=windows_environment(os.environ))


CLOSING_COMMANDS: tuple[tuple[str, str], ...] = (
    ("Watch it", "bosun attach"),
    ("Its web console", "bosun console"),
    ("Its health", "bosun doctor"),
)


def closing(answers: Answers, started: bool) -> str:
    """The run's last words once bosun is set up: when it starts by itself, and the commands to know."""
    when = f"at {answers.start} on {init_plan.describe_days(answers.days)}"
    if started:
        first, rest = "bosun is set up and running.", f"From now on it starts by itself {when}."
        rows = CLOSING_COMMANDS
    else:
        first, rest = "bosun is set up.", f"It starts by itself {when}."
        rows = (("Start it now", "bosun start"), *CLOSING_COMMANDS)
    fits = len(f"{first} {rest}") <= init_plan.LINE_WIDTH
    said = term_look.done(first, rest) if fits else f"{term_look.done(first)}\n{rest}"
    return "\n".join(["", said, "", *term_look.commands(rows)])


def run_wizard(facts: Facts, config_dir: Path) -> int:
    recommended = init_plan.recommend(facts)
    unreadable = init_plan.connector_problems(recommended)  # the screen starts from what bosun.env says
    if unreadable:
        print(f"bosun init: {unreadable[0]} (BOSUN_ORCHESTRATOR_CONNECTORS in bosun.env)", file=sys.stderr)
        return EXIT_USAGE
    ui = init_terminal.TerminalUi()

    def plan_for(answers: Answers) -> Plan:  # you see what it would replace before you accept it
        return init_plan.build_plan(facts, answers, dir_state(answers), force=True)

    try:
        machine = init_wizard.Machine(plan_for, typed_repo)
        answers = init_wizard.run(ui, facts, recommended, machine, str(config_dir))
    except (init_wizard.Quit, KeyboardInterrupt):
        answers = None
    if answers is None:
        print("\nNothing was changed. `bosun init` starts again whenever you like.")
        return 0
    installed = carry_out(plan_for(answers), config_dir)
    if installed.set_up:
        started = init_wizard.ask_start(ui)
        if started:
            start_windows()
        show(closing(answers, started))
    return finished(installed)


def show_plan(facts: Facts, answers: Answers, args: argparse.Namespace, config_dir: Path) -> int:
    plan = init_plan.build_plan(facts, answers, dir_state(answers), args.force)
    show(init_plan.render_plan(plan, answers, facts, str(config_dir)).rstrip("\n"))
    if args.dry_run:
        return EXIT_BLOCKED if plan.blockers else 0
    if not args.recommended and args.answers is None:
        print(apply_hint())
        return 0
    installed = carry_out(plan, config_dir)
    if installed.set_up:
        show(closing(answers, started=False))
        note = init_plan.unattended_note(facts, answers) if args.unattended else ""
        print(note, end="\n" if note else "")
    return finished(installed)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    config_dir = Path(os.environ.get("BOSUN_CONFIG_DIR") or Path.home() / ".config" / "bosun")
    facts = init_detect.detect(config_dir)
    if args.detect:
        print(json.dumps(printable(facts), indent=2))
        return 0
    if wants_wizard(args):
        return run_wizard(facts, config_dir)
    try:
        answers = load_answers(args.answers, init_plan.recommend(facts))
        answers = init_plan.unattended(facts, answers) if args.unattended else answers
        answers = init_plan.offered(facts, answers)
    except AnswersError as error:
        print(f"bosun init: {error}", file=sys.stderr)
        return EXIT_USAGE
    problems = init_plan.validate(answers)
    if problems:
        print("\n".join(f"bosun init: {problem}" for problem in problems), file=sys.stderr)
        return EXIT_USAGE
    if args.print_answers:
        print(json.dumps(init_plan.answers_to_json(answers), indent=2))
        return 0
    return show_plan(facts, answers, args, config_dir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
