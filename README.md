<p align="center">
  <img src="docs/assets/bosun.png" alt="bosun" width="280">
</p>

<p align="center">
  <strong>Turn your coding agents into proactive teammates.</strong>
</p>

> **bosun** /ˈboʊsən/ BOH-sən, *noun*: the senior hand who runs a ship's deck crew, the go-between for the
> officers who set the course and the hands who do the work.

This bosun is the go-between for you and your coding agents (Claude Code, Codex and Antigravity). It notices
new work before you ask, hands each task to the right agent and follows it to done, and runs the work around
the code: reviews, follow-ups, hand-offs and the people you are waiting on. Everything it handles becomes a
structured record: a work ledger of what is in flight, and an ontology of how your
organization actually works, sourced, reviewed and improved every day. People and their agents
start from what the organization already knows, instead of finding it out again.

## Why bosun

- **Proactive, not prompted.** Bosun does not wait for you to push it. Cheap watchers notice new
  Slack mentions, review requests and replies; the orchestrator triages them, hands each task to
  the right repo session and checks in hourly, asking you only what needs you.
- **A structured work ledger.** Every ask, task, pull request, ticket and person you are waiting on
  is a typed item with a state machine and evidence rules: work cannot be marked done on a guess,
  and nothing silently drops between days, sessions or people.
- **Organizational knowledge that compounds.** An ontology of people, process and product keeps
  how things are done here: processes, owners, decisions, environments, lessons. Each fact carries
  its source and authority, and you confirm facts in short review batches, so agents work from
  knowledge you trust rather than from a guess or a stale wiki page.
- **Continuous learning.** Every evening bosun reads the day's sessions and the ledger, finds what
  went wrong (a stalled task, a duplicate message, a rule that was missing) and proposes the fix,
  quoting its evidence. You approve what it learns.
- **You stay in command.** Nothing goes out under your name, whether a Slack reply, a merge or a
  ticket change, until you have approved that exact action. Approve in one line, at the Mac or from your phone
  (Claude Code's Remote Control, or Approve in bosun's [iPhone app](docs/phone-app.md)).
  Each session reaches only the connectors you name for it: none for a repo session, unless you say.
- **Built to be shared.** The waste that costs most sits between people: context explained again,
  hand-offs dropped, a lesson one team learned that another has to learn again. Bosun's ledger and
  ontology are records a whole organization can build on, so every engineer and every agent
  works from the same picture (the ontology reaches the agents with `BOSUN_KNOWLEDGE_ENABLED=1`, which `bosun
  init` recommends). Today they serve one engineer; sharing them across a team is next on the
  [roadmap](ROADMAP.md).

## How it works

```mermaid
flowchart LR
  watchers["Watchers<br/>Slack, reviews, replies"] -->|events| orch
  you(("You<br/>phone or terminal")) <-->|"asks and approvals"| orch["Orchestrator"]
  orch <--> ledger[("Work ledger")]
  orch <--> kg[("Ontology")]
  orch -->|tasks| repos["Repo sessions<br/>Claude Code, Codex or Antigravity"]
  repos -->|reports| ledger
  orch -->|"approved actions only"| world["Slack, GitHub, tracker"]
  ledger -.-> learn["Daily learning"]
  repos -.-> learn
  learn -.->|"proposed fixes"| you
```

The orchestrator and one agent session per repository run in tmux on your Mac. Claude Code sessions
can be resumed from your phone with Remote Control. A watchdog checks every five minutes that all of
it is alive, and a local console shows the ledger, the sessions, the ontology and what
bosun did for you.

## A day with bosun

- **08:00.** Your Mac wakes (or you log in during your hours), logins are refreshed and every repo session
  resumes where it stopped. With the menu bar app, its icon turns green.
- **Morning.** The orchestrator reads Slack, your pull requests and the reviews you were asked
  for, records each in the ledger and hands the work to the right session.
- **All day.** Watchers turn new mentions and replies into events; repo sessions report back;
  the orchestrator chases the people you are waiting on and checks in every hour.
- **When something would go out.** You get one line to approve: this message, to this person,
  in this thread.
- **18:30.** Learning reviews the day and proposes fixes; new facts about how things work wait
  for your review.

## Quick start

On a Mac:

```bash
curl -fsSL https://raw.githubusercontent.com/promptromp/bosun/main/get.sh | sh
```

You need macOS, [Homebrew](https://brew.sh) and [Claude Code](https://claude.com/claude-code). If
anything is missing, it says what, gives you the lines to run, and stops; run the same line again once
they are done. Then it asks a few questions, one key each. Bosun works out your repos and hours from how
you already use your agents and recommends a setup; nothing changes until you have seen the plan, and it
asks for `sudo` once, for the wake schedule. Its last question offers to start bosun now; after that it starts
on its own, on your schedule. [Getting started](docs/getting-started.md) walks you through it, and through how you
work with bosun once it runs.

To run the repo sessions on [Codex](https://developers.openai.com/codex/cli), with the orchestrator on
Claude Code, end the line with `| BOSUN_HARNESS=codex sh`, or pick it in the questions if Codex is already
installed and logged in. See [Running repo sessions on Codex](docs/configuration.md#running-repo-sessions-on-codex).

Prefer to look first? [`get.sh`](get.sh) is short, and `sh -s -- --dry-run` after the pipe says what it
would do. A new install takes the newest dated release. To update later, run `bosun update` (`bosun update
--check` says whether there is one), or the same line again: it shows its plan and asks first,
and brings the running agents along ([Updating](docs/updating.md)). [Setup](docs/setup.md) has the details
and other ways to install, and [Configuration](docs/configuration.md) the settings and logins.
[`bosun uninstall`](docs/updating.md#uninstall) takes it all off again: it says what goes and what stays, and
asks first.

On a Mac, an optional [menu bar app](docs/menu-bar-app.md) shows at a glance whether bosun is well, from
login whatever the hour, and has Start and Stop, updates, the console and a Settings window (the schedule, starting
at login) in its menu. An [iPhone app](docs/phone-app.md) is where bosun asks you things while you are away from
the Mac, through a relay you turn on with `bosun phone relay on`. It is an early version that only its maintainer
has, through TestFlight.

## Status

- **macOS only** (launchd, `pmset`, `caffeinate`) for now. Linux is next, and the installer's checks are
  already split by OS so it can follow.
- **Claude Code, Codex and Antigravity** run repo sessions, window by window. The orchestrator needs Claude
  Code, and Codex and Antigravity windows do not have everything yet: see
  [what they lack](docs/design/harnesses.md#what-windows-do-not-have-yet).
- **Antigravity (`agy`) windows are a preview.** They are built and tested against a stand-in, in the smoke
  and Docker suites, but the live run on the real `agy` (`tests/sandbox.sh mac live agy`) has not passed yet.
  See [Running repo sessions on Antigravity](docs/configuration.md#running-repo-sessions-on-antigravity-a-preview),
  which also says what Google has not said about driving `agy` unattended.
- **One engineer, one Mac** today. A ledger and ontology shared across a team is next.
- **The proactive parts are off in bosun's own defaults** while they mature: events, approvals,
  learning, the ontology and the Slack watcher. `bosun init` recommends turning them on (the Slack watcher only
  with Slack's plugin installed); you choose in its questions, or later in `bosun.env`
  ([Configuration](docs/configuration.md)).

## Documentation

The guides, design notes and roadmap are also a website, with search:
[promptromp.github.io/bosun](https://promptromp.github.io/bosun/).

| Guide | What it covers |
|---|---|
| [Getting started](docs/getting-started.md) | From the install line to your first morning, and how you work with bosun day to day: the orchestrator, your phone, what wakes it |
| [Setup](docs/setup.md) | What you need, the install, the first start, and what to do when stuck |
| [The menu bar app](docs/menu-bar-app.md) | The icon, its menu, stopping and starting, starting at login, its Settings window |
| [The phone app](docs/phone-app.md) | The iPhone app, an early version: requests on the Lock Screen, answering by button, card or voice, your Macs |
| [Updating and uninstalling](docs/updating.md) | Updating, update channels, trying a branch, going back, and taking bosun off |
| [Configuration](docs/configuration.md) | Config files, model and effort, connectors, Codex and Antigravity windows, logins, where bosun keeps things |
| [How a day runs](docs/day.md) | What runs when: the morning, check-ins, the watchdog, the evening, and how windows are resumed and refreshed |
| [Commands](docs/commands.md) | Every `bosun` command |
| [Orchestrator](docs/orchestrator.md) | Chores, delegated tasks, the ledger, outreach, tasks, tickets, workstreams |
| [The ledger](docs/ledger.md) | The record of every piece of work: kinds, states, rules, links, trackers |
| [Permissions](docs/permissions.md) | What needs your approval, and approvals bound to the exact call |
| [Events](docs/events.md) | Events from repo sessions and the Slack watcher |
| [Ontology](docs/knowledge.md) | What bosun knows about your organization: people, process and product |
| [Learning](docs/learning.md) | The daily learning run |
| [Watchdog](docs/watchdog.md) | Health checks and alerts |
| [Console](docs/console.md) | The local web console and the Impact view |
| [Development](docs/development.md) | Working on bosun, and testing without waiting for the schedule |
| [Known limits](docs/limits.md) | What bosun does not do yet |

Design notes for each part are in [docs/design](docs/design/), and what comes next is in the
[roadmap](ROADMAP.md).

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Report security problems privately, as
[SECURITY.md](SECURITY.md) describes.
