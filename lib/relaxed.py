#!/usr/bin/env python3
"""Relaxed commands, pure: named families of commands outside bosun's own allowlist that a window's hook may
approve without asking, because I named the family for that window myself. The list is the window's
`relaxed:` in sessions.yml, else BOSUN_RELAXED in bosun.env (window_list, lib/common.sh); only I set either:
`bosun config` writes neither (lib/config_change.py), `bosun settings` has no such key, and the orchestrator's
guard refuses a command that names BOSUN_RELAXED. The launch reads the list once (an unknown name stops it,
`check`) and hands it to the agent's hooks in their environment, under the same name.

Each family names one program and the exact verbs it may run there, each verb with the options it may take;
any other verb or option, any value read from a file or a URL (file://, fileb://, http://, https://) and
anything a shell could read in more than one way get no answer, and the agent asks as it would without the
family. A name may pin an AWS profile, `aws-spot@<profile>`: the command must then say `--profile <profile>`
itself, since the window's default profile is no part of the command. Which agents read the list:
lib/launch/<harness>.sh; on agy, lib/agy_state.py's PreToolUse hook.

The one git family, git-local, never widens what bosun's own git rules refuse: each of its verbs but `bundle`
must also pass them (lib/agy_state.py's git_allows, handed in as `Where.git_rules`), and it is narrower still:
no push in any form, no merge, reset, rebase or clean, no checkout or switch that throws work away (a force,
`-B`, `-C`, a path; no checkout in a chain), no stash dropped or cleared, a pull only with --ff-only. What it
adds is `git bundle`, whose file is a plain `*.bundle` in the window's folder or its conversation's own
scratch folder (`Where.places`; in a chain the scratch folder only), and commands chained with `&&` or `;`,
each of them git-local's (lib/agy_state.py's runs_only_bosuns_commands): bosun's own table approves only a
command alone, since it approves merges, resets and pushes. No family names gh or bosun. Pure but for the git
family's few looks at the disk (a path that exists, a symlink, where a folder resolves).
Design: docs/design/prompt-answers.md, "Relaxed commands"."""

from __future__ import annotations

import argparse
import itertools
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


# What `aws` takes before or after its verb that is no option of the verb: how it prints, which profile and
# region. Never --endpoint-url, --debug (it prints credentials), --no-verify-ssl, --ca-bundle,
# --no-sign-request, --cli-input-json or --cli-input-yaml (read a file), --cli-auto-prompt (asks).
AWS_GLOBAL_VALUED = frozenset({"--profile", "--region", "--output", "--query", "--color"})
AWS_GLOBAL_FLAGS = frozenset({"--no-cli-pager", "--no-paginate"})
AWS_OUTPUTS = frozenset({"json", "text", "table", "yaml", "yaml-stream"})
PAGINATION = frozenset({"--max-items", "--page-size", "--starting-token"})  # the CLI's own, on any listing
EC2_LISTING = PAGINATION | {"--filters", "--max-results", "--next-token"}
DRY_RUN = frozenset({"--dry-run", "--no-dry-run"})
# A value bosun never passes on: the CLI reads a file (file://, fileb://) or, with cli_follow_urlparam, a URL,
# for a whole value and, in its shorthand, for a key written `Key@=` (`Name@=file:///etc/hosts` read the file,
# AWS CLI 2.44, 2026-12-16). So any of those, anywhere in a value.
REMOTE_VALUE = re.compile(r"(?:file|fileb|https?)://|@=", re.IGNORECASE)
WAITER = re.compile(r"[a-z]+(?:-[a-z]+)*")
PROFILE_NAME = re.compile(r"[A-Za-z0-9_.+=-]+")


@dataclass(frozen=True)
class Verb:
    """`aws <service> <verb>`: <options> take a value (one or more words), <flags> none; <paths> says the
    words right after the verb may be `s3://` paths (`s3 ls`), at most one; <waiters> the waiters `wait` may
    name (`ec2 wait instance-running`)."""

    service: str
    verb: str
    options: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()
    paths: bool = False
    waiters: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Where:
    """Where a git family's command runs: in <cwd>; a file it writes only under one of <places> (the window's
    folder, its conversation's scratch folders); each verb but `bundle` also within bosun's own git rules
    (<git_rules>, over the words after `git`); a branch named as <plain_branch> takes it; <chained>, after or
    before other commands in one line, whose effects the hook cannot see."""

    cwd: str
    places: tuple[str, ...]
    git_rules: Callable[[list[str]], bool]
    plain_branch: Callable[[str], bool]
    chained: bool = False


@dataclass(frozen=True)
class Family:
    """A family I may name for a window: <summary> says what it lets the window run, <verbs> exactly that (an
    aws family's), or <git> (a git family's: whether `git ...` is one of its commands, `Where` it runs)."""

    program: str
    summary: str
    verbs: tuple[Verb, ...] = field(default=())
    git: Callable[[list[str], Where], bool] | None = None


def ec2(verb: str, *options: str, flags: frozenset[str] = DRY_RUN) -> Verb:
    """An ec2 listing <verb>: its own <options>, and ec2's filters and pages."""
    return Verb("ec2", verb, EC2_LISTING | frozenset(options), flags)


SPOT_READS = (
    ec2(
        "describe-spot-price-history",
        "--instance-types",
        "--product-descriptions",
        "--availability-zone",
        "--start-time",
        "--end-time",
    ),
    ec2("describe-spot-instance-requests", "--spot-instance-request-ids"),
    Verb(
        "ec2",
        "get-spot-placement-scores",
        PAGINATION
        | {"--instance-types", "--target-capacity", "--target-capacity-unit-type", "--region-names"}
        | {"--max-results", "--next-token"},
        DRY_RUN | {"--single-availability-zone", "--no-single-availability-zone"},
    ),
)
WAITERS = frozenset(
    {
        "instance-exists",
        "instance-running",
        "instance-status-ok",
        "instance-stopped",
        "instance-terminated",
        "spot-instance-request-fulfilled",
        "system-status-ok",
    }
)
# git-local: what a window does with its own clone without asking, and nothing that leaves it or throws work
# away. A verb's shape here comes on top of bosun's own git rules (`Where.git_rules`), but for `bundle`, which
# those have no rule for and which is read here alone.
QUIET = frozenset({"-q", "--quiet"})
TRACKING = frozenset({"-t", "--track", "--no-track"})
CHECKOUT_FLAGS = QUIET | TRACKING  # never -f/--force, -B, -m/--merge, -p, --ours/--theirs, --orphan, `--`
SWITCH_FLAGS = CHECKOUT_FLAGS | {"-d", "--detach"}  # never -f/--force, --discard-changes, -C, --orphan
STASH_SAVES = QUIET | {"-u", "--include-untracked", "-k", "--keep-index"}  # never -p, -a, a pathspec
STASH_MESSAGE = frozenset({"-m", "--message"})
STASH_RESTORES = QUIET | {"--index"}
STASH_SHOWS = frozenset({"-p", "--patch", "--stat"})
STASH_REF = re.compile(r"stash@\{[0-9]+\}|[0-9]+")
PULL_FLAGS = QUIET | {"--ff-only"}  # never --rebase, --no-ff, a merge
BUNDLE_FLAGS = QUIET | {"--progress", "--no-progress"}
BUNDLE_SETS = frozenset({"--all", "--branches", "--tags"})  # which refs a bundle takes, read only
# A bundle's file: the strict characters (no glob, `~`, `=`, `$` or space), a name ending in .bundle.
CREATED = 2  # the most names a checkout or switch that makes a branch takes: the new one and where it starts
GIT_VERB = 2  # `git <verb>`: the fewest words a git command of the family has
BUNDLE_FILE = re.compile(r"[A-Za-z0-9_./-]*[A-Za-z0-9_-]\.bundle")


def bosuns_rules_alone(_rest: list[str], _where: Where) -> bool:
    """A read (status, log, diff, show) or a fetch: bosun's own rules are the whole check."""
    return True


def names_fit(names: list[str], creating: bool, where: Where) -> bool:
    """Whether a checkout or switch's <names> are one branch to go to, or with <creating> a new branch and at
    most where it starts (a branch, or HEAD)."""
    if creating:
        new, *start = names
        return (
            len(names) <= CREATED
            and where.plain_branch(new)
            and all(name == "HEAD" or where.plain_branch(name) for name in start)
        )
    return len(names) == 1 and where.plain_branch(names[0])


def branch_move_fits(rest: list[str], flags: frozenset[str], create: frozenset[str], where: Where) -> bool:
    """Whether a checkout or switch's words are only <flags>, at most one of <create>, and `names_fit`."""
    names = [word for word in rest if not word.startswith("-")]
    options = [word for word in rest if word.startswith("-")]
    creating = [word for word in options if word in create]
    known = set(options) <= flags | create
    return known and len(creating) <= 1 and bool(names) and names_fit(names, bool(creating), where)


def checkout_fits(rest: list[str], where: Where) -> bool:
    """`git checkout [-b <new>] <branch>`, alone: never a path, which a checkout would restore over the work
    tree's changes (a name that is a file or folder in <cwd> is refused even when it is a branch too). Never
    in a chain, where an earlier command (a stash pop, a pull) could make a name a path after this look:
    `git switch` takes only branches."""
    names = [word for word in rest if not word.startswith("-")]
    on_disk = any(os.path.lexists(os.path.join(where.cwd, name)) for name in names)
    return (
        not where.chained and not on_disk and branch_move_fits(rest, CHECKOUT_FLAGS, frozenset({"-b"}), where)
    )


def switch_fits(rest: list[str], where: Where) -> bool:
    """`git switch [-c <new>] <branch>`, `--detach` but no force."""
    return branch_move_fits(rest, SWITCH_FLAGS, frozenset({"-c", "--create"}), where)


def stash_saves(args: list[str]) -> bool:
    """`git stash [push] [-m <message>] ...`: STASH_SAVES and one message, no pathspec."""
    index = 0
    while index < len(args):
        word = args[index]
        if word in STASH_MESSAGE:
            index += 1
            if index >= len(args):
                return False
        elif word.partition("=")[0] != "--message" and word not in STASH_SAVES:
            return False
        index += 1
    return True


def stash_picks(args: list[str], options: frozenset[str]) -> bool:
    """A stash's <options> and at most one stash by its index (`stash@{1}`, `1`)."""
    refs = [word for word in args if not word.startswith("-")]
    others = [word for word in args if word.startswith("-")]
    return len(refs) <= 1 and all(map(STASH_REF.fullmatch, refs)) and set(others) <= options


def stash_fits(rest: list[str], _where: Where) -> bool:
    """`git stash` saves, lists, shows and puts back (push, list, show, apply, pop); never drop, clear,
    branch, store or create."""
    if not rest or rest[0].startswith("-"):
        return stash_saves(rest)
    verb, args = rest[0], rest[1:]
    picks = {"show": STASH_SHOWS, "apply": STASH_RESTORES, "pop": STASH_RESTORES}
    if verb == "push":
        return stash_saves(args)
    if verb == "list":
        return not args
    return verb in picks and stash_picks(args, picks[verb])


def pull_fits(rest: list[str], _where: Where) -> bool:
    """`git pull --ff-only ...`: a fast-forward or nothing, never a merge commit or a rebase."""
    options = {word for word in rest if word.startswith("-")}
    return "--ff-only" in options and options <= PULL_FLAGS


def under_place(path: str, place: str) -> bool:
    """Whether <path> (its folder resolved) is under <place> as resolved, by no hidden name below it."""
    relative = os.path.relpath(path, os.path.realpath(place))
    parts = relative.split(os.sep)
    return relative != "." and parts[0] != ".." and not any(part.startswith(".") for part in parts)


def bundle_file(word: str, where: Where) -> bool:
    """Whether <word> names a plain `*.bundle` (BUNDLE_FILE) that is no symlink, in a folder that resolves
    under one of the window's places (`under_place`). git writes a bundle through a symlink at its path
    (2.54), so what may change the path between this check and the run must not run first: in a chain,
    lib/agy_state.py's places are the scratch folders alone."""
    if not BUNDLE_FILE.fullmatch(word):
        return False
    path = os.path.join(where.cwd, word)
    if os.path.islink(path):
        return False
    resolved = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return any(under_place(resolved, place) for place in where.places)


def revision_fits(word: str, where: Where) -> bool:
    return word == "HEAD" or word in BUNDLE_SETS or where.plain_branch(word)


def bundle_fits(rest: list[str], where: Where) -> bool:
    """`git bundle create [<flags>] <file> <ref>...`, `git bundle verify [-q] <file>`, `git bundle list-heads
    <file> [<ref>...]`: refs by plain names, HEAD or the sets of BUNDLE_SETS, a file `bundle_file` takes."""
    if not rest:
        return False
    verb, args = rest[0], rest[1:]
    flags = {"create": BUNDLE_FLAGS, "verify": QUIET, "list-heads": frozenset()}.get(verb)
    options = list(itertools.takewhile(lambda word: word.startswith("-"), args))
    after = args[len(options) :]
    if flags is None or not set(options) <= flags or not after or not bundle_file(after[0], where):
        return False
    refs = after[1:]
    if verb == "verify":
        return not refs
    return (bool(refs) or verb == "list-heads") and all(revision_fits(ref, where) for ref in refs)


GIT_LOCAL: dict[str, Callable[[list[str], Where], bool]] = {
    "status": bosuns_rules_alone,
    "log": bosuns_rules_alone,
    "diff": bosuns_rules_alone,
    "show": bosuns_rules_alone,
    "fetch": bosuns_rules_alone,  # a configured remote and plain branches, bosun's fetch shape
    "pull": pull_fits,
    "checkout": checkout_fits,
    "switch": switch_fits,
    "stash": stash_fits,
}


def git_local(words: list[str], where: Where) -> bool:
    """Whether `git <verb> ...` is git-local's: `bundle` by `bundle_fits` alone, any other verb of GIT_LOCAL
    by its shape there and bosun's own git rules (`Where.git_rules`)."""
    if len(words) < GIT_VERB or words[0] != "git":
        return False
    verb, rest = words[1], words[2:]
    if verb == "bundle":
        return bundle_fits(rest, where)
    shape = GIT_LOCAL.get(verb)
    return shape is not None and shape(rest, where) and where.git_rules(words[1:])


FAMILIES: dict[str, Family] = {
    "aws-read": Family(
        "aws",
        "AWS reads that return no secret and write no file: EC2's instances, spot prices and requests, "
        "instance types, subnets, key pairs, zones, regions, images, security groups, VPCs and volumes, "
        "`ec2 wait`, `s3 ls`, Cost Explorer's costs and forecast, service quotas, `sts get-caller-identity`",
        (
            ec2("describe-instances", "--instance-ids"),
            *SPOT_READS,
            ec2("describe-instance-type-offerings", "--location-type"),
            ec2("describe-instance-types", "--instance-types"),
            ec2("describe-subnets", "--subnet-ids"),
            ec2("describe-key-pairs", "--key-names", "--key-pair-ids"),
            ec2(
                "describe-availability-zones",
                "--zone-names",
                "--zone-ids",
                flags=DRY_RUN | {"--all-availability-zones"},
            ),
            ec2("describe-regions", "--region-names", flags=DRY_RUN | {"--all-regions"}),
            ec2("describe-images", "--image-ids", "--owners", "--executable-users"),
            ec2("describe-security-groups", "--group-ids", "--group-names"),
            ec2("describe-vpcs", "--vpc-ids"),
            ec2("describe-volumes", "--volume-ids"),
            Verb(
                "ec2",
                "wait",
                frozenset({"--instance-ids", "--spot-instance-request-ids", "--filters", "--max-results"}),
                DRY_RUN,
                waiters=WAITERS,
            ),
            Verb(
                "s3",
                "ls",
                frozenset({"--page-size"}),
                frozenset({"--recursive", "--human-readable", "--summarize"}),
                paths=True,
            ),
            Verb(
                "ce",
                "get-cost-and-usage",
                frozenset(
                    {
                        "--time-period",
                        "--granularity",
                        "--filter",
                        "--metrics",
                        "--group-by",
                        "--next-page-token",
                    }
                ),
            ),
            Verb(
                "ce",
                "get-cost-forecast",
                frozenset(
                    {"--time-period", "--metric", "--granularity", "--filter", "--prediction-interval-level"}
                ),
            ),
            Verb("service-quotas", "get-service-quota", frozenset({"--service-code", "--quota-code"})),
            Verb(
                "service-quotas",
                "list-service-quotas",
                PAGINATION | {"--service-code", "--max-results", "--next-token"},
            ),
            Verb("sts", "get-caller-identity"),
        ),
    ),
    "aws-spot": Family(
        "aws",
        "EC2 spot requests: ask for spot instances (`ec2 request-spot-instances`), cancel requests, and read "
        "spot prices, requests and placement scores; never terminate an instance",
        (
            *SPOT_READS,
            Verb(
                "ec2",
                "request-spot-instances",
                frozenset(
                    {
                        "--spot-price",
                        "--client-token",
                        "--instance-count",
                        "--type",
                        "--valid-from",
                        "--valid-until",
                        "--launch-group",
                        "--availability-zone-group",
                        "--launch-specification",
                        "--tag-specifications",
                        "--instance-interruption-behavior",
                    }
                ),
                DRY_RUN,
            ),
            Verb("ec2", "cancel-spot-instance-requests", frozenset({"--spot-instance-request-ids"}), DRY_RUN),
        ),
    ),
    "git-local": Family(
        "git",
        "git in the window's own clone: status, log, diff, show, fetch, `pull --ff-only`, checkout (alone) "
        "and switch of branches (no force, no path), stash (no drop or clear), `git bundle create|verify|"
        "list-heads` with its file in the window's folder or its conversation's scratch folder, and those "
        "chained with && or ;. Never a push, merge, reset, rebase or clean",
        git=git_local,
    ),
}


@dataclass(frozen=True)
class Grant:
    """A family named for a window, pinned to an AWS profile or not."""

    family: str
    profile: str | None = None

    def __str__(self) -> str:
        return f"{self.family}@{self.profile}" if self.profile else self.family


def grants_in(text: str) -> tuple[list[Grant], list[str]]:
    """The grants a list names (comma-separated, `<family>` or `<family>@<profile>`), and what is wrong with
    it, one line per name that is no family or no profile name."""
    grants: list[Grant] = []
    problems: list[str] = []
    for name in (part.strip() for part in text.split(",")):
        if not name:
            continue
        family, at, profile = name.partition("@")
        if family not in FAMILIES:
            problems.append(
                f"{family!r} is no family of relaxed commands (bosun knows {', '.join(FAMILIES)})"
            )
        elif at and FAMILIES[family].program != "aws":
            problems.append(f"{name!r}: only an aws family takes a profile after an @")
        elif at and not PROFILE_NAME.fullmatch(profile):
            problems.append(f"{name!r}: after the @ comes an AWS profile's name")
        else:
            grants.append(Grant(family, profile if at else None))
    return grants, problems


@dataclass(frozen=True)
class Read:
    """An aws command as the families read it: its service, verb, the words after it, its profiles."""

    service: str
    verb: str
    rest: list[str]
    profiles: list[str]


def option_name(word: str) -> str:
    return word.partition("=")[0]


def global_option(words: list[str], index: int) -> tuple[int, str, str] | None:
    """The global option at <words>[index]: where the next word after it is, its name and its value ("" for a
    flag); None when it is no global option bosun takes, or its value is missing or does not fit."""
    name, has_value, value = words[index].partition("=")
    if name in AWS_GLOBAL_FLAGS and not has_value:
        return index + 1, name, ""
    if name not in AWS_GLOBAL_VALUED:
        return None
    if not has_value:
        if index + 1 >= len(words):
            return None
        value, index = words[index + 1], index + 1
    return (index + 1, name, value) if value_fits(name, value) else None


def leading_globals(words: list[str]) -> tuple[int, list[str]] | None:
    """Where the service is in <words> (after `aws`), past the global options before it (`global_option`), and
    the profiles those name; None when one of them does not fit."""
    index, profiles = 1, []
    while index < len(words) and words[index].startswith("-"):
        option = global_option(words, index)
        if option is None:
            return None
        index, name, value = option
        if name == "--profile":
            profiles.append(value)
    return index, profiles


def read_aws(words: list[str]) -> Read | None:
    """<words> (`aws ...`) as its service, verb and what follows; None when it is not that shape."""
    found = leading_globals(words)
    if found is None:
        return None
    index, profiles = found
    if index + 1 >= len(words):
        return None
    return Read(words[index], words[index + 1], words[index + 2 :], profiles)


def value_fits(option: str, value: str) -> bool:
    """Whether <value> may follow <option>: no file or URL the CLI would read, no word it would take as an
    option, and only a known output format."""
    if not value or value.startswith("-") or REMOTE_VALUE.search(value):
        return False
    return option != "--output" or value in AWS_OUTPUTS


def leading_words_fit(verb: Verb, words: list[str]) -> int | None:
    """How many words right after the verb are its positionals (a waiter, an `s3://` path), None when they do
    not fit it."""
    leading = list(itertools.takewhile(lambda word: not word.startswith("-"), words))
    if verb.waiters:
        fits = len(leading) == 1 and leading[0] in verb.waiters
    elif verb.paths:
        fits = len(leading) <= 1 and all(word.startswith("s3://") for word in leading)
    else:
        fits = not leading
    return len(leading) if fits else None


def option_groups(words: list[str]) -> list[tuple[str, list[str]]] | None:
    """<words> as each option and the words after it up to the next one; None when the first is no option."""
    groups: list[tuple[str, list[str]]] = []
    for word in words:
        if word.startswith("-"):
            groups.append((word, []))
        elif groups:
            groups[-1][1].append(word)
        else:
            return None
    return groups


def group_fits(verb: Verb, option: str, after: list[str]) -> bool:
    """Whether <option> and the words <after> it are what <verb> or `aws` takes: a flag alone (a word after it
    the CLI would take as a positional), a valued option with values that fit, `--name=value` with nothing
    after it."""
    name, has_value, value = option.partition("=")
    valued = name in verb.options or name in AWS_GLOBAL_VALUED
    if has_value:
        return valued and not after and value_fits(name, value)
    if name in verb.flags or name in AWS_GLOBAL_FLAGS:
        return not after
    return valued and bool(after) and all(value_fits(name, one) for one in after)


def options_fit(verb: Verb, words: list[str], profiles: list[str]) -> bool:
    """Whether <words>, after the verb's positionals, are only options it or `aws` takes (`group_fits`); adds
    the profiles they name to <profiles>."""
    groups = option_groups(words)
    if groups is None or not all(group_fits(verb, option, after) for option, after in groups):
        return False
    for option, after in groups:
        name, has_value, value = option.partition("=")
        if name == "--profile":
            profiles.extend([value] if has_value else after)
    return True


def verb_fits(verb: Verb, read: Read) -> list[str] | None:
    """The profiles <read> names when it is <verb> with what that takes; None when it is not."""
    if (read.service, read.verb) != (verb.service, verb.verb):
        return None
    skip = leading_words_fit(verb, read.rest)
    if skip is None:
        return None
    profiles = list(read.profiles)
    return profiles if options_fit(verb, read.rest[skip:], profiles) else None


def granted(grant: Grant, profiles: list[str]) -> bool:
    """Whether a command naming <profiles> is within <grant>: any, or exactly the one it pins, said once."""
    return grant.profile is None or profiles == [grant.profile]


def aws_allows(family: Family, grant: Grant, read: Read) -> bool:
    """Whether the aws command <read> is one of <family>'s verbs, within <grant>'s profile."""
    for verb in family.verbs:
        profiles = verb_fits(verb, read)
        if profiles is not None and granted(grant, profiles):
            return True
    return False


def allows(words: Sequence[str], grants: Sequence[Grant], where: Where | None = None) -> bool:
    """Whether the simple command <words> is one of the families <grants> name, within their profiles; a git
    family's only when it is told `Where` the command runs."""
    words = list(words)
    if not words:
        return False
    read = read_aws(words) if words[0] == "aws" else None
    for grant in grants:
        family = FAMILIES[grant.family]
        if family.program != words[0]:
            continue
        if family.git is not None:
            if where is not None and family.git(words, where):
                return True
        elif read is not None and aws_allows(family, grant, read):
            return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    """`check --list=<list>`: the list as the hook reads it (its grants, comma-separated), exit 0; or what is
    wrong with it on stderr, exit 1. `families`: each family and what it lets a window run."""
    parser = argparse.ArgumentParser(prog="relaxed.py")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--list", default="")
    commands.add_parser("families")
    args = parser.parse_args(argv)
    if args.command == "families":
        for name, family in FAMILIES.items():
            print(f"{name}\t{family.summary}")
        return 0
    grants, problems = grants_in(args.list)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(",".join(map(str, grants)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
