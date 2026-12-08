"""`bosun init`'s wizard: one screen per question, one key per answer, a preview of each choice.

The questions only turn the recommended answers into yours: lib/init_plan.py still decides what they
mean, and nothing changes until you accept the plan on the last screen. The terminal is behind `Ui`
(lib/init_terminal.py) and the machine behind `Machine` (lib/init.py), so this file only needs a list
of keys to test. Design: docs/design/init.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

import agent_state
import awake
import connectors
import init_plan
import term_look
from init_plan import Answers, Facts, Plan, Repo, RepoUse


ENTER = "\n"
BOLD, DIM, RESET = "\x1b[1m", "\x1b[2m", "\x1b[0m"
# The terminal's own palette (16 colours, so its theme decides the shades): what is asked and the keys
# that answer it in bold cyan, what is picked or recommended in green. The terminal strips it all where
# colour is not wanted (lib/term_look.py, wants_color: NO_COLOR, TERM=dumb, not a terminal).
ACCENT, GOOD = "\x1b[1;36m", "\x1b[32m"
MAX_TOGGLES = 9  # one digit each
BAR_START = "00"
RULER = "00          06          12          18          24"
CHUNKS_PER_DAY = 48
CUSTOM = "custom"


class Quit(Exception):
    """You pressed q, or the input ended: nothing was changed."""


class Restart(Exception):
    """You pressed r: back to the first question."""


class Ui(Protocol):
    def show(self, text: str) -> None: ...  # a new screen
    def say(self, text: str) -> None: ...  # more on this screen
    def key(self) -> str: ...  # one key, lowercase; ENTER for Return, "" at the end of the input
    def line(self, prompt: str) -> str: ...  # a line of text


@dataclass(frozen=True)
class Machine:
    """What the wizard needs from outside it."""

    plan: Callable[[Answers], Plan]
    repo_use: Callable[[str], RepoUse | None]  # the folder you typed; None if it is not one


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    changes: Mapping[str, Any] = field(default_factory=dict)
    preview: tuple[str, ...] = ()
    recommended: bool = False


def bold(text: str) -> str:
    return f"{BOLD}{text}{RESET}"


def dim(text: str) -> str:
    return f"{DIM}{text}{RESET}"


def accent(text: str) -> str:
    return f"{ACCENT}{text}{RESET}"


def good(text: str) -> str:
    return f"{GOOD}{text}{RESET}"


def toggle(mark: bool, number: int) -> str:
    """`[x] (1)` for a numbered choice that can be switched on and off."""
    return f"[{good('x') if mark else ' '}] {accent(f'({number})')}"


def paragraphs(texts: Sequence[str], indent: str = "") -> list[str]:
    """Each of <texts> in lines that fit the screen (init_plan.wrap), broken between words."""
    return [line for text in texts for line in init_plan.wrap(text, indent)]


def header(step: int, steps: int, title: str, intro: Sequence[str] = ()) -> list[str]:
    where = f"{dim(f'bosun setup {term_look.DOT} step {step} of {steps}')}  {term_look.step_bar(step, steps)}"
    return [where, "", accent(title), *paragraphs(intro), ""]


def preview_lines(option: Option) -> list[str]:
    return paragraphs(option.preview, "     ")


def option_lines(option: Option) -> list[str]:
    recommended = f" {good('(recommended)')}" if option.recommended else ""
    return [f"{accent(f'({option.key})')}  {bold(option.label)}{recommended}", *preview_lines(option), ""]


def footer(*keys: str) -> list[str]:
    """The keys this screen takes, then the way out, on a line of their own when one would not fit."""
    way_out = ("(r) restart", "(q) quit and change nothing")
    if len("   ".join((*keys, *way_out))) <= init_plan.LINE_WIDTH:
        return [dim("   ".join((*keys, *way_out)))]
    return [dim("   ".join(keys)), dim("   ".join(way_out))]


def pressed(ui: Ui, allowed: Sequence[str]) -> str:
    """The next key that means something here; q and r end the question."""
    while True:
        key = ui.key()
        if key in ("", "q"):
            raise Quit
        if key == "r":
            raise Restart
        if key in allowed:
            return key


def choose(ui: Ui, top: Sequence[str], options: Sequence[Option], keep_screen: bool = False) -> Option:
    """Ask for one of <options>; Return takes the recommended one."""
    by_key = {option.key: option for option in options}
    recommended = next((option for option in options if option.recommended), None)
    if recommended:
        by_key[ENTER] = recommended
    lines = [*top, *(line for option in options for line in option_lines(option))]
    lines += footer("(enter) the recommended one") if recommended else footer()
    (ui.say if keep_screen else ui.show)("\n".join(lines))
    return by_key[pressed(ui, list(by_key))]


# ---- the repos -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class RepoChoice:
    directory: str  # as sessions.yml says it: ~/Development/api
    prompts: int = 0
    use: RepoUse | None = None
    repo: Repo | None = None  # the entry it already has, with its options


def repo_choices(facts: Facts, answers: Answers) -> list[RepoChoice]:
    """What is chosen now, then the rest of what was found, most used first."""
    uses = {init_plan.tilde(use.dir, facts.home): use for use in facts.repos}
    choices = [
        RepoChoice(r.dir, uses[r.dir].prompts if r.dir in uses else 0, uses.get(r.dir), r)
        for r in answers.repos
    ]
    chosen = {r.dir for r in answers.repos}
    others = [use for directory, use in uses.items() if directory not in chosen]
    others.sort(key=lambda use: -use.prompts)  # stable: ties stay newest first
    choices += [RepoChoice(init_plan.tilde(use.dir, facts.home), use.prompts, use) for use in others]
    return choices[:MAX_TOGGLES]


def used_label(prompts: int, days: int) -> str:
    """A repo's count, said plainly: the prompts you typed there, in any agent, over the history read."""
    if not prompts:
        return ""
    return f"you typed {prompts} {'prompt' if prompts == 1 else 'prompts'} here in the last {days} days"


def repo_screen(top: Sequence[str], choices: Sequence[RepoChoice], chosen: set[str], days: int) -> str:
    width = max((len(choice.directory) for choice in choices), default=0)
    lines = [*top]
    for number, choice in enumerate(choices, 1):
        used = used_label(choice.prompts, days)
        mark = toggle(choice.directory in chosen, number)
        lines.append(f"  {mark}  {choice.directory:<{width}}  {dim(used)}".rstrip())
    if not choices:
        lines.append(dim("  None found. Add one, or carry on and add them to sessions.yml later."))
    lines.append("")
    return "\n".join([*lines, *footer("(1-9) switch", "(a) add a folder", "(enter) next")])


def add_repo(ui: Ui, machine: Machine, facts: Facts, choices: list[RepoChoice], chosen: set[str]) -> None:
    typed = ui.line("Folder: ").strip()
    use = machine.repo_use(typed) if typed else None
    if use is None:
        return
    directory = init_plan.tilde(use.dir, facts.home)
    if all(choice.directory != directory for choice in choices):
        choices.append(RepoChoice(directory, use.prompts, use))
    chosen.add(directory)


def chosen_repos(choices: Sequence[RepoChoice], chosen: set[str]) -> tuple[Repo, ...]:
    taken = set(init_plan.RESERVED_WINDOWS) | {
        c.repo.name for c in choices if c.repo and c.directory in chosen
    }
    return tuple(
        choice.repo or Repo(init_plan.window_name(choice.directory, taken), choice.directory)
        for choice in choices
        if choice.directory in chosen
    )


def ask_repos(ui: Ui, facts: Facts, answers: Answers, machine: Machine, top: Sequence[str]) -> Answers:
    choices = repo_choices(facts, answers)
    chosen = {r.dir for r in answers.repos}
    while True:
        ui.show(repo_screen(top, choices, chosen, facts.history_days))
        digits = [str(n) for n in range(1, min(len(choices), MAX_TOGGLES) + 1)]
        key = pressed(ui, [*digits, "a", ENTER])
        if key == ENTER:
            break
        if key == "a":
            add_repo(ui, machine, facts, choices, chosen)
            continue
        chosen.symmetric_difference_update({choices[int(key) - 1].directory})
    repos = chosen_repos(choices, chosen)
    uses = init_plan.in_scope(facts, [c.use for c in choices if c.directory in chosen and c.use])
    return replace(
        answers,
        repos=repos,
        repos_dir=init_plan.recommended_repos_dir(facts, uses),
        repo_mask=init_plan.recommended_mask(facts, uses),
    )


# ---- the orchestrator's connectors ---------------------------------------------------------------

EVERY_SERVER = connectors.EVERYTHING
CONNECTORS_INTRO = (
    (
        "The orchestrator reads Slack, your tracker and the like through these: tick the ones it needs. "
        "Repo windows get none (BOSUN_CONNECTORS in bosun.env, or connectors: in sessions.yml, gives them "
        "some)."
    ),
)


@dataclass(frozen=True)
class ConnectorChoice:
    name: str
    note: str = ""  # why it is listed, if not because `claude mcp list` shows it


def connector_choices(facts: Facts, answers: Answers) -> list[ConnectorChoice]:
    """`all` if the answer is, then each server found, then each name of the answer not found (a URL
    pattern, which `claude mcp list` never shows, marked as one)."""
    allowed = connectors.parse(answers.orchestrator_connectors)
    choices = [ConnectorChoice(EVERY_SERVER, "every server, as before")] if allowed.everything else []
    choices += [ConnectorChoice(name) for name in facts.connectors]
    choices += [
        ConnectorChoice(name, "a pattern" if connectors.is_url(name) else "not found")
        for name in allowed.names
        if name not in facts.connectors
    ]
    return choices


def chosen_connectors(answers: Answers) -> set[str]:
    allowed = connectors.parse(answers.orchestrator_connectors)
    return {EVERY_SERVER} if allowed.everything else set(allowed.names)


def switch_connector(chosen: set[str], name: str) -> None:
    """`all` stands alone: switching it on switches every server off, and a server on switches it off."""
    if name in chosen:
        chosen.discard(name)
        return
    chosen.difference_update(chosen if name == EVERY_SERVER else {EVERY_SERVER})
    chosen.add(name)


def connector_screen(top: Sequence[str], choices: Sequence[ConnectorChoice], chosen: set[str]) -> str:
    shown = choices[:MAX_TOGGLES]
    width = max((len(choice.name) for choice in shown), default=0)
    lines = [*top]
    for number, choice in enumerate(shown, 1):
        note = f"  {dim(choice.note)}" if choice.note else ""
        lines.append(f"  {toggle(choice.name in chosen, number)}  {choice.name:<{width}}{note}".rstrip())
    if len(choices) > len(shown):
        hidden = len(choices) - len(shown)
        lines.append(dim(f"  {hidden} more, kept as they are: BOSUN_ORCHESTRATOR_CONNECTORS in bosun.env"))
    lines.append("")
    return "\n".join([*lines, *footer("(1-9) switch", "(enter) next")])


def ask_connectors(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    """Which MCP servers and connectors the orchestrator may reach. Nothing is ticked by its name."""
    choices = connector_choices(facts, answers)
    chosen = chosen_connectors(answers)
    while True:
        ui.show(connector_screen(top, choices, chosen))
        key = pressed(ui, [*(str(n) for n in range(1, min(len(choices), MAX_TOGGLES) + 1)), ENTER])
        if key == ENTER:
            break
        switch_connector(chosen, choices[int(key) - 1].name)
    names = [choice.name for choice in choices if choice.name in chosen]
    value = EVERY_SERVER if EVERY_SERVER in chosen else ", ".join(names)
    return replace(answers, orchestrator_connectors=value)


# ---- the schedule --------------------------------------------------------------------------------


def day_bar(start: str, until: str) -> list[str]:
    """The awake window on a day's ruler, half an hour to a character."""
    first = init_plan.minutes(start) // init_plan.HALF_HOUR
    last = init_plan.minutes(until) // init_plan.HALF_HOUR
    span = (last - first) % CHUNKS_PER_DAY or CHUNKS_PER_DAY
    awake = {(first + n) % CHUNKS_PER_DAY for n in range(span)}
    return [RULER, "".join("█" if chunk in awake else "·" for chunk in range(CHUNKS_PER_DAY))]


def schedule_option(key: str, days: str, start: str, until: str, recommended: bool = False) -> Option:
    label = f"{init_plan.describe_days(days)}, {start} to {until}"
    return Option(
        key, label, {"days": days, "start": start, "until": until}, tuple(day_bar(start, until)), recommended
    )


def schedule_options(answers: Answers) -> list[Option]:
    """The recommended schedule, the same hours on weekdays, bosun's defaults, or your own."""
    candidates = [
        (answers.days, answers.start, answers.until),
        (init_plan.DEFAULT_DAYS, answers.start, answers.until),
        (init_plan.DEFAULT_DAYS, init_plan.DEFAULT_START, init_plan.DEFAULT_UNTIL),
    ]
    options: list[Option] = []
    for days, start, until in dict.fromkeys(candidates):
        key = str(len(options) + 1)
        options.append(schedule_option(key, days, start, until, recommended=not options))
    options.append(Option(str(len(options) + 1), "Something else", {CUSTOM: True}))
    return options


def typed_schedule(ui: Ui, answers: Answers) -> Answers:
    """Ask for each part, keeping the current one on Return, until the three make sense together."""
    current = answers
    while True:
        days = ui.line(f"Days, from {awake.DAY_LETTERS} (R is Thursday, U Sunday) [{current.days}]: ").strip()
        start = ui.line(f"Start, HH:MM [{current.start}]: ").strip()
        until = ui.line(f"Awake until, HH:MM [{current.until}]: ").strip()
        current = replace(
            current, days=days or current.days, start=start or current.start, until=until or current.until
        )
        problems = init_plan.schedule_problems(current)
        if not problems:
            return current
        ui.show("\n".join([*problems, ""]))
        current = answers


def ask_schedule(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    hours = init_plan.usual_hours(facts)
    said = init_plan.wrap(hours[:1].upper() + hours[1:])
    picked = choose(ui, [*top[:-1], *(dim(line) for line in said), ""], schedule_options(answers))
    if picked.changes.get(CUSTOM):
        return typed_schedule(ui, answers)
    return replace(answers, **picked.changes)


# ---- how proactive, which model, the wake, AWS -----------------------------------------------------

FEATURES_ON = {"events": True, "approvals": True, "learning": True, "knowledge": True}
FEATURES_OFF = {
    "events": False,
    "approvals": False,
    "learning": False,
    "knowledge": False,
    "slack_watch": False,
}
PROACTIVE_PREVIEW = (
    "Reports from your sessions reach the orchestrator as they happen, not at the next check-in.",
    "Anything going out under your name waits for your yes to that exact call, in one line.",
    "Each evening a learning run proposes what to fix, quoting its evidence (at most $2 a run).",
    "The ontology in your agents' hands: briefs carry what it knows, windows record what you state.",
)
SLACK_PREVIEW = "A small model also looks for new Slack mentions every 15 minutes (at most $1.50 a day)."
QUIET_PREVIEW = (
    "Sessions come up each morning and the orchestrator runs its chores and hourly check-ins.",
    "Outward actions stop at a permission prompt, which waits until you look. No learning, no ontology.",
)


def feature_options(facts: Facts) -> list[Option]:
    options = []
    if facts.slack_plugin:
        options.append(
            Option(
                "1",
                "Proactive, with the Slack watcher",
                {**FEATURES_ON, "slack_watch": True},
                (*PROACTIVE_PREVIEW, SLACK_PREVIEW),
                recommended=True,
            )
        )
    plain = {**FEATURES_ON, "slack_watch": False}
    options.append(
        Option(str(len(options) + 1), "Proactive", plain, PROACTIVE_PREVIEW, not facts.slack_plugin)
    )
    options.append(
        Option(str(len(options) + 1), "Keep sessions running, and little else", FEATURES_OFF, QUIET_PREVIEW)
    )
    return options


def ask_features(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    intro = [*top[:-1]]
    if not facts.slack_plugin:
        note = "The Slack watcher is not offered: the Slack plugin for Claude Code is not installed."
        intro += [dim(line) for line in init_plan.wrap(note)]
    picked = choose(ui, [*intro, ""], feature_options(facts))
    return replace(answers, **picked.changes)


def agent_default_option(facts: Facts, answers: Answers) -> Option:
    """The first choice: no model named, so the windows start as your own sessions do."""
    agent = agent_state.AGENTS[agent_state.ORCHESTRATOR_HARNESS].PROFILE.display_name
    model, effort = facts.agent_default
    now = ", ".join(part for part in (model, effort and f"{effort} effort") if part)
    preview = (
        f"Now {now}, as /model and /effort last saved it."
        if now
        else f"Now {agent}'s own choice for your plan.",
        "A /model or /effort in your own sessions moves bosun's windows too.",
    )
    changes = {"model": init_plan.AGENT_DEFAULT}
    recommended = answers.model == init_plan.AGENT_DEFAULT
    return Option("1", f"{agent}'s default", changes, preview, recommended=recommended)


def model_options(facts: Facts, answers: Answers) -> list[Option]:
    known = (
        ("opus", "The strongest, and the one that uses your plan's limits fastest."),
        ("sonnet", "Cheaper, and enough for most of the work in a repo."),
    )
    names = [init_plan.AGENT_DEFAULT, *(name for name, _ in known)]
    options = [agent_default_option(facts, answers)]
    options += [
        Option(str(n), name, {"model": name}, (text,), recommended=name == answers.model)
        for n, (name, text) in enumerate(known, 2)
    ]
    if answers.model not in names:
        keep = Option("4", f"{answers.model}, as now", {"model": answers.model}, recommended=True)
        options.append(keep)
    return options


def ask_model(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    picked = choose(ui, top, model_options(facts, answers))
    return replace(answers, **picked.changes)


ADVISORS = (
    ("", "Leave it to Claude Code", ("Your own /advisor choice applies, if you made one (it may be on).",)),
    (
        "fable",
        "Fable",
        (
            "Each Claude window consults Fable at key moments, and their subagents too.",
            "It uses more of your plan; on some plans Fable needs your consent first (/advisor).",
        ),
    ),
    ("opus", "Opus", ("Consulted at key moments; it advises Opus and Sonnet windows, not Fable ones.",)),
    ("off", "Off", ("No advisor in bosun's windows, whatever /advisor says.",)),
)
ADVISOR_INTRO = (
    "Claude Code's advisor: a stronger model a session consults before hard steps.",
    "Its effort cannot be chosen; only the model.",
)


def advisor_options(answers: Answers) -> list[Option]:
    options = [
        Option(str(n), label, {"advisor": value}, preview, recommended=value == answers.advisor)
        for n, (value, label, preview) in enumerate(ADVISORS, 1)
    ]
    if answers.advisor not in [value for value, _, _ in ADVISORS]:
        changes = {"advisor": answers.advisor}
        options.append(Option(str(len(options) + 1), f"{answers.advisor}, as now", changes, recommended=True))
    return options


def ask_advisor(ui: Ui, answers: Answers, top: Sequence[str]) -> Answers:
    picked = choose(ui, top, advisor_options(answers))
    return replace(answers, **picked.changes)


# repos, schedule, features, model, advisor, wake, the Mac's name (the menu bar question: total_steps)
ALWAYS_ASKED = 7
AUTO_PREVIEW = (
    "A safety check reviews each action and blocks risky ones.",
    "Nothing to accept first, and it uses slightly more tokens.",
    "If it blocks several in a row, the session waits at a prompt, and the watchdog tells you.",
)
BYPASS_PREVIEW = (
    "No safety checks at all, and Claude's docs say it offers no protection against prompt injection.",
    "You also accept its warning once before the first start, or the sessions stop there.",
)


def permission_options(answers: Answers) -> list[Option]:
    return [
        Option(
            "1",
            "Auto mode",
            {"permissions": init_plan.AUTO},
            AUTO_PREVIEW,
            answers.permissions == init_plan.AUTO,
        ),
        Option(
            "2",
            "Skip permission checks",
            {"permissions": init_plan.BYPASS},
            BYPASS_PREVIEW,
            answers.permissions == init_plan.BYPASS,
        ),
    ]


def ask_permissions(ui: Ui, answers: Answers, top: Sequence[str]) -> Answers:
    picked = choose(ui, top, permission_options(answers))
    return replace(answers, **picked.changes)


def wake_options(facts: Facts, answers: Answers) -> list[Option]:
    command = init_plan.wake_command(facts, replace(answers, wake=True))
    yes = ["The Mac wakes itself for the morning run."]
    if command:
        yes += [f"Runs: {command}", "That needs your password once, after you accept the plan."]
    if facts.has_battery:
        yes.append(init_plan.LAPTOP_WAKE_NOTE)
    if facts.repeating_wake:
        yes.append(f"pmset keeps only one repeating event, so this replaces: {facts.repeating_wake}")
    no: tuple[str, ...] = (
        "The morning run then happens the next time the Mac is awake after its start time.",
    )
    cancel = init_plan.cancel_wake_command(facts, replace(answers, wake=False))
    if cancel:
        no += (f"bosun's repeating wake is cancelled: {cancel}, which needs your password once.",)
    return [
        Option("y", "Yes, wake the Mac on schedule", {"wake": True}, tuple(yes), recommended=answers.wake),
        Option("n", "No", {"wake": False}, no, recommended=not answers.wake),
    ]


def ask_wake(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    picked = choose(ui, top, wake_options(facts, answers))
    return replace(answers, **picked.changes)


def menu_app_options(facts: Facts, answers: Answers) -> list[Option]:
    both = (
        "bosun.app goes in ~/Applications; its menu bar icon says at a glance whether bosun is well.",
        "It opens at login (Open at Login: `bosun app login on`), and the console runs as a job for it.",
        "When you log in on a scheduled day, within your hours, bosun starts (BOSUN_START_AT_LOGIN=1).",
        "bosun update keeps the app current.",
    )
    only = (
        both[0],
        both[1],
        "It starts at the morning time, or when you click Start.",
        both[3],
    )
    no = ["bosun runs as before; `bosun app install` adds the app whenever you like."]
    if facts.app_present:
        no = ["bosun.app stays in ~/Applications, as it is; `bosun app remove` takes it away."]
    app, login = answers.menu_app, answers.start_at_login
    return [
        Option(
            "y",
            "Show bosun in the menu bar and start it during your hours",
            {"menu_app": True, "start_at_login": True},
            both,
            recommended=app and login,
        ),
        Option(
            "m",
            "Show bosun in the menu bar only",
            {"menu_app": True, "start_at_login": False},
            only,
            recommended=app and not login,
        ),
        Option("n", "No menu bar app", {"menu_app": False}, tuple(no), recommended=not app),
    ]


MENU_APP_TITLE = "Add bosun to the menu bar, and start it when you log in?"


def start_at_login_options(answers: Answers) -> list[Option]:
    preview = (
        "When you log in on a scheduled day, within your hours, bosun starts (BOSUN_START_AT_LOGIN=1).",
        "It never overrides a Quit or Stop that day, and a reload of bosun's jobs never starts it.",
    )
    off = ("bosun starts at the morning time, or when you run `bosun start`.",)
    return [
        Option(
            "y",
            "Yes, start it when I log in during my hours",
            {"start_at_login": True},
            preview,
            recommended=answers.start_at_login,
        ),
        Option("n", "No", {"start_at_login": False}, off, recommended=not answers.start_at_login),
    ]


def ask_menu_app(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    return replace(answers, **choose(ui, top, menu_app_options(facts, answers)).changes)


def ask_start_at_login(ui: Ui, answers: Answers, top: Sequence[str]) -> Answers:
    return replace(answers, **choose(ui, top, start_at_login_options(answers)).changes)


MAC_NAME_INTRO = (
    "The iPhone app shows it beside what this Mac reports (BOSUN_MAC_NAME).",
    "At most 40 characters, no |. `bosun settings set` changes it later.",
)


def typed_mac_name(ui: Ui, answers: Answers) -> Answers:
    """Ask until the name is one `init_plan.mac_name_problem` accepts; Return keeps the current one."""
    while True:
        name = ui.line(f"Name [{answers.mac_name}]: ").strip() or answers.mac_name
        problem = init_plan.mac_name_problem(name)
        if not problem:
            return replace(answers, mac_name=name)
        ui.say(f"'{name}' {problem}\n")


def ask_mac_name(ui: Ui, answers: Answers, top: Sequence[str]) -> Answers:
    """The name the phone shows for this Mac, the Mac's own name as recommended: Return keeps it, and with a
    name set, (n) takes it away, so the phone shows the Mac's id (as `settings set` with an empty name)."""
    shown = answers.mac_name or "(none: the phone shows the Mac's id)"
    clear = ("(n) no name",) if answers.mac_name else ()
    ui.show("\n".join([*top, f"  {shown}", "", *footer("(c) change it", *clear, "(enter) keep it")]))
    key = pressed(ui, [ENTER, "c", *(["n"] if clear else [])])
    if key == "c":
        return typed_mac_name(ui, answers)
    return replace(answers, mac_name="") if key == "n" else answers


def ask_aws(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    """Which of the SSO profiles found should each morning log in to."""
    profiles = facts.aws_sso_profiles[:MAX_TOGGLES]
    chosen = set(answers.aws_sso_profiles)
    while True:
        lines = [*top]
        for number, profile in enumerate(profiles, 1):
            lines.append(f"  [{'x' if profile in chosen else ' '}] ({number})  {profile}")
        ui.show("\n".join([*lines, "", *footer("(1-9) switch", "(enter) next")]))
        key = pressed(ui, [*(str(n) for n in range(1, len(profiles) + 1)), ENTER])
        if key == ENTER:
            return replace(answers, aws_sso_profiles=tuple(p for p in profiles if p in chosen))
        chosen.symmetric_difference_update({profiles[int(key) - 1]})


# ---- the whole conversation ----------------------------------------------------------------------


def has_a_choice_of_agents(facts: Facts) -> bool:
    """Claude Code runs the orchestrator, so it is always there to pick."""
    return any(agent != agent_state.ORCHESTRATOR_HARNESS for agent in facts.ready_agents)


def harness_options(facts: Facts, answers: Answers) -> list[Option]:
    offered = [
        a for a in agent_state.AGENTS if a == agent_state.ORCHESTRATOR_HARNESS or a in facts.ready_agents
    ]
    return [
        Option(
            str(n),
            agent_state.AGENTS[a].PROFILE.display_name,
            {"harness": a},
            agent_state.AGENTS[a].PROFILE.setup_preview,
            answers.harness == a,
        )
        for n, a in enumerate(offered, 1)
    ]


def ask_harness(ui: Ui, facts: Facts, answers: Answers, top: Sequence[str]) -> Answers:
    return replace(answers, **choose(ui, top, harness_options(facts, answers)).changes)


def total_steps(facts: Facts, answers: Answers, asks_connectors: bool) -> int:
    return (
        ALWAYS_ASKED
        + 1  # the menu bar question, or the start at login one alone when there is no app to offer
        + (not facts.app_unavailable and not answers.menu_app)  # the start question after "No"
        + asks_connectors
        + has_a_choice_of_agents(facts)
        + (answers.harness == agent_state.ORCHESTRATOR_HARNESS)
        + bool(facts.aws_sso_profiles)
    )


def ask_all(ui: Ui, facts: Facts, answers: Answers, machine: Machine) -> Answers:
    step = 0
    # Asked when there is something to tick: a server found, or one the answer names.
    asks_connectors = bool(connector_choices(facts, answers))

    def top(title: str, intro: Sequence[str] = ()) -> Sequence[str]:
        nonlocal step
        step += 1
        return header(step, total_steps(facts, answers, asks_connectors), title, intro)

    windows_intro = ("Each gets a window: one session that keeps running in that repo.",)
    answers = ask_repos(ui, facts, answers, machine, top("Which repos should get a window?", windows_intro))
    if asks_connectors:
        title = "Which connectors may the orchestrator use?"
        answers = ask_connectors(ui, facts, answers, top(title, CONNECTORS_INTRO))
    answers = ask_schedule(ui, facts, answers, top("When should bosun run?"))
    answers = ask_features(ui, facts, answers, top("How proactive should it be?"))
    if has_a_choice_of_agents(facts):
        answers = ask_harness(ui, facts, answers, top("Which agent should run the repo sessions?"))
    on_claude = answers.harness == agent_state.ORCHESTRATOR_HARNESS
    who = "sessions" if on_claude else "orchestrator"
    answers = ask_model(ui, facts, answers, top(f"Which model should the {who} use?"))
    answers = ask_advisor(ui, answers, top("Should a stronger model advise Claude's windows?", ADVISOR_INTRO))
    if on_claude:
        answers = ask_permissions(ui, answers, top("How should repo sessions handle permissions?"))
    answers = ask_wake(ui, facts, answers, top("Should the Mac wake by itself?"))
    if not facts.app_unavailable:  # with no signed build to install, there is nothing to offer
        answers = ask_menu_app(ui, facts, answers, top(MENU_APP_TITLE))
    if facts.app_unavailable or not answers.menu_app:  # the start alone: it works without the app
        answers = ask_start_at_login(ui, answers, top("Start bosun when you log in?"))
    if facts.aws_sso_profiles:
        answers = ask_aws(ui, facts, answers, top("Which AWS SSO profiles should each morning log in to?"))
    return ask_mac_name(ui, answers, top("What should the phone call this Mac?", MAC_NAME_INTRO))


def accepted(ui: Ui, facts: Facts, answers: Answers, plan: Plan, config_dir: str) -> bool:
    """The plan, as `bosun init` prints it. Blocked, it can only be restarted or left."""
    text = init_plan.render_plan(plan, answers, facts, config_dir)
    keys = ("(y) do it",) if not plan.blockers else ()
    ui.show("\n".join([text, *footer(*keys)]))
    return pressed(ui, ["y"] if not plan.blockers else []) == "y"


def run(ui: Ui, facts: Facts, recommended: Answers, machine: Machine, config_dir: str) -> Answers | None:
    """Your answers once you accept the plan, or None if you quit."""
    while True:
        try:
            answers = ask_all(ui, facts, recommended, machine)
            if accepted(ui, facts, answers, machine.plan(answers), config_dir):
                return answers
        except Restart:
            continue
        except Quit:
            return None


# ---- before and after ----------------------------------------------------------------------------

START_TEXT = (
    "One window per repo, plus the orchestrator, which starts its morning chores right away: it reads "
    "your pull requests and Slack, records them, and asks you before anything goes out."
)
START_PREVIEW = (START_TEXT,)


def ask_start(ui: Ui) -> bool:
    top = ["", accent("bosun is set up. Start the windows now?"), ""]
    options = [
        Option("y", "Yes, start them", preview=START_PREVIEW, recommended=True),
        Option("n", "Not now", preview=("They start at the scheduled time, or with `bosun start`.",)),
    ]
    try:
        return choose(ui, top, options, keep_screen=True).key == "y"  # what install.sh said stays visible
    except (Quit, Restart):
        return False
