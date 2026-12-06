"""Projects (docs/design/projects.md, part 3): something I work on that lasts, the repos it lives in,
and which project each ledger item belongs to. Pure over the ledger's items: the ledger stores projects
as items of kind `project` and the explicit tie as an `in_project` link; everything else here is
computed on read, never copied.

An item's project is the first of these that gives one:

1. explicit: its own `in_project` link;
2. repo: a repo of the item (workstreams.item_repos) that an active or paused project lists; repos of two
   projects leave it unassigned, both named (a conflict);
3. inherited: the project of where it came from (the lineage walk workstreams use), only for an item with no
   repo of its own: a task for repo B that came out of repo A's review belongs to B;
4. workstream: its workstream's `in_project`;
5. unassigned.

Layered beside workstreams: neither changes the other.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import lineage
import workstreams
from lineage import Index


Item = dict[str, Any]
Items = Mapping[str, Item]


class ProjectError(Exception):
    pass


KIND = lineage.PROJECT_KIND
PREFIX = "proj:"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
PROPOSED, ACTIVE, PAUSED, ARCHIVED = "proposed", "active", "paused", "archived"
STATES = (PROPOSED, ACTIVE, PAUSED, ARCHIVED)
# A project counts (for resolution, and later for scope) once I said yes to it, until it is archived.
COUNTING = (ACTIVE, PAUSED)
# A repo is in at most one project that is not archived: a second claim is refused.
CLAIMING = (PROPOSED, ACTIVE, PAUSED)
TRANSITIONS = {
    PROPOSED: {ACTIVE, ARCHIVED},
    ACTIVE: {PAUSED, ARCHIVED},
    PAUSED: {ACTIVE, ARCHIVED},
    ARCHIVED: {PROPOSED, ACTIVE},
}
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
UNASSIGNED_NAME = "unassigned"  # `list --project unassigned`

EXPLICIT = "explicit"
BY_REPO = "repo"
INHERITED = "inherited"
WORKSTREAM = "workstream"
UNASSIGNED = "unassigned"
CONFLICT = "conflict"
BASES = (EXPLICIT, BY_REPO, INHERITED, WORKSTREAM, UNASSIGNED, CONFLICT)


# ---- projects ----------------------------------------------------------------------------------------


def project_id(name: str) -> str:
    """The id for a slug or id given on the command line (proj:<slug>), refused if malformed."""
    slug = name.removeprefix(PREFIX)
    if not SLUG.match(slug):
        raise ProjectError(
            f"project ids look like proj:<slug> (lower case letters, digits, dashes), not {name!r}"
        )
    return PREFIX + slug


def default_area(project: str) -> str:
    """The ontology entity a project's facts are about, unless it names another."""
    return "project/" + project.removeprefix(PREFIX)


def is_project(item: Item | None) -> bool:
    return bool(item) and (item or {}).get("kind") == KIND


def projects(items: Items) -> dict[str, Item]:
    return {item_id: item for item_id, item in items.items() if is_project(item)}


def listed(item: Item, field: str) -> list[str]:
    """A project's list field: its strings, nothing for one that is not a list (written outside `ledger
    project`, which only writes lists), never a string read as its letters."""
    value = (item.get("fields") or {}).get(field)
    return [entry for entry in value if isinstance(entry, str)] if isinstance(value, list) else []


def aliases(item: Item) -> list[str]:
    return listed(item, "aliases")


def repos(item: Item) -> list[str]:
    return listed(item, "repos")


def check_repo(repo: str) -> str:
    if not REPO.match(repo):
        raise ProjectError(f"a project's repos are owner/repo, not {repo!r}")
    return repo


def names_of(project: str, item: Item) -> set[str]:
    return {
        project.casefold(),
        project.removeprefix(PREFIX).casefold(),
        *(a.casefold() for a in aliases(item)),
    }


def find(items: Items, name: str) -> str:
    """The project a name stands for: its id, its slug, or one of its aliases (any case)."""
    folded = name.strip().casefold()
    found = [project for project, item in projects(items).items() if folded in names_of(project, item)]
    if len(found) == 1:
        return found[0]
    known = ", ".join(sorted(projects(items))) or "none yet (bosun ledger project add <slug> --title ...)"
    raise ProjectError(f"no project {name!r}; projects: {known}")


def alias_owner(items: Items, alias: str) -> str | None:
    """The project that already answers to <alias> (as an id, slug or alias), if any."""
    folded = alias.casefold()
    return next((p for p, item in projects(items).items() if folded in names_of(p, item)), None)


def repo_claims(items: Items, states: Iterable[str] = CLAIMING) -> dict[str, list[str]]:
    """Each repo and the projects in <states> that list it (more than one only in a ledger merged from two
    replicas that each took it)."""
    wanted, claims = set(states), dict[str, list[str]]()
    for project, item in sorted(projects(items).items()):
        if item.get("state") in wanted:
            for repo in repos(item):
                claims.setdefault(repo.casefold(), []).append(project)
    return claims


def check_claim(items: Items, project: str, repo: str) -> None:
    """Refuse <repo> for <project> when another project that is not archived lists it."""
    others = [p for p in repo_claims(items).get(repo.casefold(), []) if p != project]
    if others:
        raise ProjectError(
            f"{repo} is already in {others[0]}; a repo is in one project. To move it: bosun ledger project "
            f"remove-repo '{others[0]}' '{repo}', then add it here"
        )


def check_transition(item: Item, state: str) -> None:
    current = str(item.get("state"))
    if state not in TRANSITIONS.get(current, set()):
        allowed = ", ".join(sorted(TRANSITIONS.get(current, set()))) or "none"
        raise ProjectError(f"{item['id']} is {current}; it can become: {allowed}")


def needs_my_yes(item: Item | None, state: str | None = None, adds_repo: bool = False) -> bool:
    """Whether a change widens what bosun treats as mine: a project becoming active, or an active (or
    paused) project gaining a repo. Only my own yes may make it (the ledger checks how)."""
    if state is not None:
        return state == ACTIVE and (item or {}).get("state") != ACTIVE
    return adds_repo and (item or {}).get("state") in COUNTING


# ---- my yes on record -------------------------------------------------------------------------------------
# What `ledger project` writes with my yes (ledger.my_yes): the transition to active, with the repos it
# covered, and each repo added to an active or paused project. A project made active, or given a repo, any
# other way (an outside edit of ledger.json, which the next write adopts; another Mac's journal, whose rebuild
# checks only that the move is allowed) has none, so validate warns of it and the scope (stage C2) counts
# only what my yes covers.


def last_activation(item: Item) -> int | None:
    """The index in <item>'s history of its last transition to active; None for none."""
    history = item.get("history") or []
    return next(
        (i for i in range(len(history) - 1, -1, -1) if is_activation(history[i])),
        None,
    )


def is_activation(entry: Any) -> bool:
    return isinstance(entry, dict) and entry.get("event") == "transition" and entry.get("to") == ACTIVE


def covered_repos(item: Item) -> set[str] | None:
    """The repos (casefolded) my yes covers in a counting project: those its last activation listed, and those
    added since with a yes; None when that activation carries no yes, or there is none."""
    start = last_activation(item)
    history = item.get("history") or []
    if start is None or not history[start].get("yes"):
        return None
    covered: set[str] = set()
    for entry in history[start:]:
        if isinstance(entry, dict) and entry.get("yes"):
            covered |= {str(repo).casefold() for repo in entry.get("repos") or []}
    return covered


def scope_repos(item: Item) -> list[str]:
    """What a project brings into bosun's scope (stage C2): the repos of an active or paused project that my
    yes covers; nothing for any other project."""
    if not is_project(item) or item.get("state") not in COUNTING:
        return []
    covered = covered_repos(item)
    return [] if covered is None else [repo for repo in repos(item) if repo.casefold() in covered]


def yes_findings(items: Mapping[str, Item]) -> list[tuple[str, str, str]]:
    """An active or paused project with no yes of mine on record for its last activation, or with repos my yes
    does not cover, as (code, item, message)."""
    found = []
    for item_id, item in sorted(items.items()):
        if not is_project(item) or item.get("state") not in COUNTING:
            continue
        covered = covered_repos(item)
        if covered is None:
            message = (
                "is counted, but no yes of mine is on record for its activation; set it again from a terminal"
            )
            found.append(("project-without-my-yes", item_id, message))
            continue
        extra = [repo for repo in repos(item) if repo.casefold() not in covered]
        if extra:
            message = f"lists {', '.join(extra)} with no yes of mine on record; add it again from a terminal"
            found.append(("project-repo-without-my-yes", item_id, message))
    return found


# ---- resolution ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    project: str = ""
    basis: str = UNASSIGNED
    via: str = ""  # the repo, the item it came from, or the workstream
    candidates: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        shown = {
            "project": self.project,
            "basis": self.basis,
            "via": self.via,
            "candidates": list(self.candidates),
        }
        return {key: value for key, value in shown.items() if value}

    def text(self) -> str:
        if self.basis == CONFLICT:
            return f"unassigned: {' or '.join(self.candidates)} ({self.via or 'conflict'})"
        if not self.project:
            return "unassigned"
        return f"{self.project} ({self.basis}{': ' + self.via if self.via else ''})"


NONE = Resolution()
# The workstream an item resolves to, if any (workstreams.Resolver, with the site's rules).
WorkstreamOf = Callable[[str], str]


def stored_in_project(item: Item) -> list[str]:
    """The project(s) an item is stored in_project (at most one, once validated)."""
    return [str(entry["id"]) for entry in item.get("links") or [] if entry.get("rel") == lineage.IN_PROJECT]


class Resolver:
    """Resolves every item's project once (memoised), over one ledger snapshot."""

    def __init__(
        self, items: Items, index: Index | None = None, workstream_of: WorkstreamOf | None = None
    ) -> None:
        self.items = items
        self.index = index or Index.of(items)
        self.workstream_of = workstream_of
        self.memo: dict[str, Resolution] = {}
        self.claims = repo_claims(items, COUNTING)

    def resolve(self, item_id: str) -> Resolution:
        return self.walk(item_id, frozenset())

    def walk(self, item_id: str, stack: frozenset[str]) -> Resolution:
        if item_id in self.memo:
            return self.memo[item_id]
        item = self.items.get(item_id)
        if item is None or is_project(item) or item_id in stack:
            return NONE
        own_repos = workstreams.item_repos(item_id, item)
        found = (
            self.explicit(item_id)
            or self.by_repo(own_repos)
            or (None if own_repos else self.inherited(item_id, stack | {item_id}))
            or self.by_workstream(item_id)
            or NONE
        )
        self.memo[item_id] = found
        return found

    def explicit(self, item_id: str) -> Resolution | None:
        stored = sorted(p for p in stored_in_project(self.items[item_id]) if is_project(self.items.get(p)))
        if len(stored) > 1:
            return Resolution(basis=CONFLICT, via="two in_project links", candidates=tuple(stored))
        return Resolution(stored[0], EXPLICIT) if stored else None

    def by_repo(self, own_repos: Iterable[str]) -> Resolution | None:
        found = {
            repo: self.claims[repo.casefold()] for repo in sorted(own_repos) if repo.casefold() in self.claims
        }
        owners = sorted({project for claimed in found.values() for project in claimed})
        if len(owners) > 1:
            return Resolution(basis=CONFLICT, via=", ".join(found), candidates=tuple(owners))
        return Resolution(owners[0], BY_REPO, next(iter(found))) if owners else None

    def inherited(self, item_id: str, stack: frozenset[str]) -> Resolution | None:
        """From where it came from (spawned_from, produced_by), else from what carries it on."""
        carried = (lineage.FOLDED_INTO, lineage.DUPLICATE_OF)
        carriers = [link.target for link in self.index.out(item_id) if link.rel in carried]
        for sources in (lineage.ups(self.index, item_id), carriers):
            found = self.from_sources(sources, stack)
            if found:
                return found
        return None

    def from_sources(self, sources: list[str], stack: frozenset[str]) -> Resolution | None:
        found = {source: self.walk(source, stack) for source in sources}
        owners = sorted({r.project for r in found.values() if r.project})
        if len(owners) > 1:
            return Resolution(basis=CONFLICT, via=", ".join(found), candidates=tuple(owners))
        if not owners:
            return None
        source = next(s for s, r in found.items() if r.project == owners[0])
        return Resolution(owners[0], INHERITED, source)

    def by_workstream(self, item_id: str) -> Resolution | None:
        ws = self.workstream_of(item_id) if self.workstream_of else ""
        if not ws or ws not in self.items:
            return None
        found = self.explicit(ws)
        return Resolution(found.project, WORKSTREAM, ws) if found and found.project else None

    def members(self, project: str) -> list[str]:
        return [i for i in sorted(self.items) if self.resolve(i).project == project]

    def unassigned(self) -> list[str]:
        return [
            i for i in sorted(self.items) if not is_project(self.items[i]) and not self.resolve(i).project
        ]


def matches(resolution: Resolution, wanted: str) -> bool:
    """`list --project <p|unassigned>`: <wanted> is a project id, or "unassigned"."""
    return not resolution.project if wanted == UNASSIGNED_NAME else resolution.project == wanted


# ---- lint ------------------------------------------------------------------------------------------------


def lint(resolver: Resolver) -> list[tuple[str, str, str]]:
    """What looks wrong, as (code, item, message): a repo two projects claim, an explicit tie that differs
    from the project of the item's own repo, and an item a conflict leaves unassigned (where it arises)."""
    items, findings = resolver.items, []
    for repo, claimed in sorted(repo_claims(items).items()):
        if len(claimed) > 1:
            findings.append(("repo-in-two-projects", repo, f"is in {' and '.join(claimed)}; keep it in one"))
    for item_id in sorted(items):
        if not is_project(items[item_id]):
            findings += item_findings(resolver, item_id) + workstream_findings(resolver, item_id)
    return findings


def workstream_findings(resolver: Resolver, ws: str) -> list[tuple[str, str, str]]:
    """A workstream with no in_project whose repos are all one counting project's: suggest the tie."""
    item = resolver.items[ws]
    ws_repos = (item.get("fields") or {}).get("repos") or []
    if item.get("kind") != workstreams.KIND or not ws_repos or stored_in_project(item):
        return []
    owners = {tuple(resolver.claims.get(str(repo).casefold(), [])) for repo in ws_repos}
    if len(owners) != 1 or len(project := next(iter(owners))) != 1:
        return []
    command = f"bosun ledger link '{ws}' {lineage.IN_PROJECT} '{project[0]}'"
    return [("workstream-in-one-project", ws, f"its repos are all in {project[0]}: {command}")]


def item_findings(resolver: Resolver, item_id: str) -> list[tuple[str, str, str]]:
    found = resolver.resolve(item_id)
    if found.basis == CONFLICT:
        return [("project-conflict", item_id, found.text())]
    by_repo = resolver.by_repo(workstreams.item_repos(item_id, resolver.items[item_id]))
    if found.basis == EXPLICIT and by_repo and by_repo.project and by_repo.project != found.project:
        message = f"is tied to {found.project}, but its repo {by_repo.via} is in {by_repo.project}"
        return [("project-differs-from-repo", item_id, message)]
    return []
