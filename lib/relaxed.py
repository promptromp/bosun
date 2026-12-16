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
family. No family names git, gh or bosun, whose shapes (the push to a window's own branch, never main, never a
force push, never a merge) never read this list. A name may pin an AWS profile, `aws-spot@<profile>`: the
command must then say `--profile <profile>` itself, since the window's default profile is no part of the
command. Which agents read the list: lib/launch/<harness>.sh; on agy, lib/agy_state.py's PreToolUse hook.
Design: docs/design/prompt-answers.md, "Relaxed commands"."""

from __future__ import annotations

import argparse
import itertools
import re
import sys
from collections.abc import Sequence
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
class Family:
    """A family I may name for a window: <summary> says what it lets the window run, <verbs> exactly that."""

    program: str
    summary: str
    verbs: tuple[Verb, ...] = field(default=())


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


def allows(words: Sequence[str], grants: Sequence[Grant]) -> bool:
    """Whether the simple command <words> is one of the families <grants> name, within their profiles."""
    words = list(words)
    if not words:
        return False
    read = read_aws(words) if words[0] == "aws" else None
    if read is None:
        return False
    for grant in grants:
        family = FAMILIES[grant.family]
        if family.program != words[0]:
            continue
        for verb in family.verbs:
            profiles = verb_fits(verb, read)
            if profiles is not None and granted(grant, profiles):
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
