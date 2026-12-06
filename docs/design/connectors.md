# Connectors: what each window may reach

Status: built 2026-11-09. A window bosun starts gets only the connectors its config names: none for a
repo window, the work ones I chose for the orchestrator. The orchestrator's gate covers what it still
missed, and an unattended install grants nothing nobody saw.

Run 2026-11-09 in the macOS VM (`tests/sandbox.sh mac run`, `mac live claude`, `mac live codex`, `mac
work`), with real Claude Code and Codex 0.166.0 windows and local test servers: Claude Code's allow list
holds, new and resumed; on Codex, the servers a window's list does not name are switched off in one inline
table, a user's, a project's and one named with a dot, new and resumed, a local plugin's by switching every
plugin off, and `--disable apps` is taken. The first form, a `-c mcp_servers.<name>.enabled=false` per
server, could not name a server with a dot, so the VM changed it ([What the VM showed](#what-the-vm-showed)).
A second `mac live claude` run, after the final review's fixes, showed a repo's own `.claude/settings.json`
allow list keeping its window from starting until the list names it, and that `claude mcp list` writes
nothing to `~/.claude.json`.

## Why

A window bosun starts is an agent that runs for hours, mostly unwatched. Until now it got every connector
the agent has on this Mac:

- **Every MCP server and connector.** A Claude Code window loaded my claude.ai connectors (Gmail, Google
  Drive, Calendar and the rest), every plugin's server and every server in `~/.claude.json`. A repo window
  only needs `git`, `gh` and its repo, and the orchestrator needs Slack and maybe a tracker or a wiki.
- **Repo windows have little in the way.** They run in auto mode, whose safety check is all that stands
  between a task and "forward this mail" or "share this file". The orchestrator may hand `review` and
  `fix-my-pr` tasks to a running window without asking.
- **The orchestrator's gate has holes.** `lib/guard.py` asks before an MCP tool whose name holds a write
  verb, but its verbs miss forward, share, trash, label, spam, respond and push. It splits names on `_`
  and `-` only, so a tracker's `editJiraIssue` or `createConfluencePage` is one word and goes through
  unasked, and the approvals' tracker families (`jira_`, `confluence_`) miss those names too. Chrome's
  clicking, typing, form filling and scripting have no verb at all.
- **The gate came from the installed bosun.** `orchestrator/settings.json` names
  `"$HOME/.local/bin/bosun" guard`, so `bosun chores --dry-run` from a checkout rehearses with another
  version's guard, or with none where bosun is not installed (a hook that is not found fails, and Claude
  Code goes on). A site that replaces the settings file (`BOSUN_ORCHESTRATOR_SETTINGS`) drops the gate
  unless it copies the hook.
- **Setup granted without asking.** The recommended setup ticks up to six repos I have used the agent in,
  and `get.sh --unattended` carries it out: those folders are trusted and get windows, and nobody saw
  which.

## Goals, non-goals, anti-goals

- **Goals:** none by default, a few by name, the same names for every window. A window that cannot find
  an allowed connector starts without it and says so, rather than starting with everything. `bosun
  doctor` shows what each window gets. Existing installs keep working after the update.
- **Non-goals:** Chrome. Repo windows use it to check pages, so it stays on through `--chrome` as before;
  tightening it is for later. Per-tool rules inside an allowed connector are the gate's job, not this one's.
  Codex's web search stays as Codex sets it.
  `agy` takes no limit per launch, so its windows are a refusal, not a limit (below).
- **Anti-goals:** an orchestrator that quietly stops seeing Slack after an update; a list of what to block,
  which a new connector would get past; anything that edits Claude Code's or Codex's own files.

## What the agents do (measured)

Claude Code 2.1.319, 2026-11-09, on a Mac signed in to claude.ai, with `claude -p --output-format
stream-json --verbose` and the session's `init` message (its `mcp_servers` and `tools`), every tool call
refused:

| Launch | What the session got |
|---|---|
| nothing extra | every local and plugin server; claude.ai connectors too in an interactive window (in `-p` only with `ENABLE_CLAUDEAI_MCP_SERVERS=true`) |
| `--settings '{"allowedMcpServers": []}'` | no server at all; Chrome still there with `--chrome` |
| `allowedMcpServers: [{"serverName": "<local name>"}]` | that server only |
| `allowedMcpServers: [{"serverUrl": "<connector URL or pattern>"}]` | that claude.ai connector only (an exact URL and `https://host/*` both work) |
| `allowedMcpServers: [{"serverCommand": [...]}]` | that stdio server only (a plugin's, by its command) |
| `allowedMcpServers: [{"serverName": "claude.ai Gmail"}]`, or a plugin's name | nothing: a name in an allow list may only hold letters, digits, `-` and `_`, and the connectors are reported "blocked by enterprise policy" |
| `deniedMcpServers: [{"serverName": "claude.ai Gmail"}]` | everything but Gmail; a deny beats an allow of the same server |
| `permissions.deny: ["mcp__*"]` | no MCP tools, but every server still connects |
| `--strict-mcp-config` | no server (Chrome stays with `--chrome`) |
| `disableClaudeAiConnectors: true` | no claude.ai connector; local and plugin servers stay |
| `--settings` allowing two servers, and the folder's `.claude/settings.json` with `allowedMcpServers: [{"serverUrl": "https://*"}]` | every claude.ai connector and every plugin's server (11 in an interactive window's `/mcp`, on a real Mac): allow lists from different scopes add up |

A connector's URL is in no file Claude Code keeps, but `claude mcp list` prints every server with its URL
or command and its health, claude.ai connectors included (with `ENABLE_CLAUDEAI_MCP_SERVERS=true`), in
about 4 seconds; it connects to each to check it. A window's allow list is the sum of every scope's: the
launch's own `--settings`, my `~/.claude/settings.json`, and the window folder's `.claude/settings.json`
and `.claude/settings.local.json` (an organization's managed settings are a scope of their own, which bosun
does not read). So an allow list in any of those three files would widen a window's
([Other scopes' allow lists](#other-scopes-allow-lists)); deny lists add up too.

Codex, from its docs and source (0.167.0) and checked in the VM on 0.166.0 ([What the VM
showed](#what-the-vm-showed)): servers come from `[mcp_servers.<name>]` in `~/.codex/config.toml`, a
trusted project's `.codex/config.toml`, profiles and plugins; ChatGPT's connectors are one built-in server,
`codex_apps`, present with a ChatGPT login. A launch turns configured servers off with an inline table,
`-c 'mcp_servers={<name>={enabled=false,command="switched-off-by-bosun"},...}'` (a stand-in transport of the
server's own kind, below), which merges into the configuration (so `-c mcp_servers={}` removes nothing), and
the connectors with `--disable apps`. The form `-c
mcp_servers.<name>.enabled=false` only works for a bare name: Codex splits a `-c` path at every dot, quotes
included (`config/src/overrides.rs`). A plugin's server is no `mcp_servers` table: naming one in that table
makes a server without a command, and Codex stops (`invalid transport`). It switches off under
`plugins.<plugin>.mcp_servers.<server>.enabled` (`config/src/types.rs`), but nothing Codex prints says which
plugin a server is from (`codex mcp list --json` has no plugin field, and `codex plugin list --json` does
not list a plugin's servers), so a launch can only turn every plugin off, with `--disable plugins`.
`codex mcp list --json` lists the configured and plugin servers by name (not its built-ins, `codex_apps`
and `codex_worktrees`), with each stdio server's environment in plain text, so a caller keeps the names
only; with `--disable plugins` it lists the configured ones only, so a server in the first listing and not
the second is a plugin's. bosun already launches Codex with `--no-daemon`, without which a shared
background server may ignore the overrides.

### What the VM showed

`tests/sandbox/live.sh`'s connectors part, 2026-11-09, on Claude Code 2.1.308 and Codex 0.166.0 (an API-key
login, so no claude.ai or ChatGPT connectors). Local stdio servers (`tests/sandbox/mcp_probe_server.py`) log
what they are asked, so which ones an agent started is read from them, and what it shows from its own `/mcp`,
never from what its model says (a model leaves deferred tools out of a list):

| Fact | Seen |
|---|---|
| Claude Code: `allowedMcpServers: [{"serverName": "probe-allowed"}]` with a user server not named and a repo's `.mcp.json` server I had approved | only `probe-allowed` started and is in `/mcp`, in a new window and after a restart resumed its session; `claude mcp list` in that folder, with no limit, started all three |
| Codex lists a trusted project's servers and a name with a dot | `codex mcp list --json` in the repo listed the user's, the project's `.codex/config.toml` server and `probe.dotted` (`[mcp_servers."probe.dotted"]`); without a limit `codex exec` started all of them |
| `-c mcp_servers.<name>.enabled=false`, a user's server and a project's | confirmed: never started; `/mcp` shows each `disabled (0 tools)`, and the allowed one `connected (1 tool)` |
| `--disable apps` | taken: the window starts with it (whether it removes ChatGPT's connectors needs a ChatGPT login, which the VM has not) |
| the overrides after `codex resume` | confirmed: the resumed session started only the allowed server, and `/mcp` showed the same |
| `-c mcp_servers."probe.dotted".enabled=false` (the name quoted as a TOML key) | **refuted**: Codex splits a `-c` key at every dot, quotes or not, so this makes a server named `"probe` with no command, and Codex exits at start with `Error: invalid transport in mcp_servers."probe`. The window does not start (fail closed), and since the launch switches off every server its list does not name, one such server in Codex's configuration keeps every Codex window from starting |
| `-c 'mcp_servers={"probe.dotted"={enabled=false}}'` (an inline table) | merges into the configuration rather than replacing it: `codex mcp list --json` shows that server `enabled: false` with its command kept and the others as they were, and `codex exec` with it started all but that one. One inline table naming three servers, with `--disable apps`, started only the fourth |
| 0.174.0: `-c 'mcp_servers={probe-project={enabled=false}}'`, a trusted project's server (seen in the live suite on 2026-12-06, then with a scratch `CODEX_HOME` and a placeholder key) | **refused** at start, in the table form and the dotted form alike: `Error: account/gatewayOAuth/read failed: failed to load configuration: invalid transport in mcp_servers.probe-project`. The terminal reads the overrides over the user's configuration without the project's `.codex/config.toml`, so the entry has no transport; `codex mcp list --json` takes the same arguments. A user's server switched off this way still starts |
| 0.174.0: the entry with a transport, `{enabled=false,command="switched-off-by-bosun"}`, or `{enabled=false,url="http://switched-off-by-bosun.invalid/"}` for a URL's server | taken, for a project's server and a user's, stdio and URL alike, and `codex mcp list --json` shows each `enabled: false` with the project's own `args` and `env` kept (it merges). A transport of the other kind is refused (`url is not supported for stdio`) |
| the launch's one inline table for every server not named, `probe.dotted` among them | confirmed: a new window and a resumed one started only the allowed server, and `/mcp` showed the others `disabled (0 tools)` |
| a plugin's server (`probe-plugin`, of a local plugin added with `codex plugin marketplace add` and `codex plugin add`) | `codex mcp list --json` lists it, and does not with `--disable plugins`; with no limit `codex exec` started it. Named in the `mcp_servers` table, Codex stops (`invalid transport`, seen by the controller on 0.167.0) |
| a list that does not name the plugin's server | the launch passes `--disable plugins`, with the server in no table: after a restart that resumed the session, only the allowed server started, and `/mcp` did not list `probe-plugin` |
| a list that names it | no `--disable plugins`: the allowed server and `probe-plugin` started, `/mcp` showed both `connected (1 tool)` and the others `disabled (0 tools)` |
| what `codex mcp list --json` leaves out | besides `codex_apps`, a built-in `codex_worktrees` server (3 tools), which `/mcp` shows `connected` in every window. Codex's built-ins stay on, as Claude Code's Chrome and computer-use do: they are local, and a list cannot name what the listing does not show |
| a repo's own `.claude/settings.json` allowing `probe-blocked`, which the window's list (`probe-allowed`) does not name (the second run) | the window does not start: its launch's line names the file and the entry, on its screen and in `logs/launch-YYYY-MM-DD.log`, and no agent and no probe server started. With the list naming `probe-blocked` too, it started, started `probe-allowed` and `probe-blocked` and not the repo's `probe-project`, and `/mcp` showed `probe-blocked` |
| `claude mcp list` in the home folder with `ENABLE_CLAUDEAI_MCP_SERVERS=true`, as `lib/init_detect.py` runs it (the second run) | it writes nothing: `~/.claude.json` had the same SHA-256 before and after (compared by hash only, never read out), so `init_detect` stays read-only |
| Codex's own update screen | once Codex has seen a newer version of itself, a start shows "Update available" and waits for a key, which stalled a restart; so the launch passes `-c check_for_update_on_startup=false` (the key Codex documents for centrally managed updates) |

So the launch switches servers off in one inline table ([Codex](#codex)).

## The design

### Saying what a window may reach

Two keys and a per-window override:

- `BOSUN_CONNECTORS`: the repo windows'. Default empty.
- `BOSUN_ORCHESTRATOR_CONNECTORS`: the orchestrator's. Default empty; `bosun init` writes what I choose.
- `connectors:` in a `sessions.yml` entry: that window's, instead of `BOSUN_CONNECTORS`.

A value is a comma-separated list. Each entry is a server's name as `/mcp` and `claude mcp list` show it
(`claude.ai Slack`, `plugin:slack:slack`, `jira`), or a URL pattern (`https://mcp.example.com/*`). Empty
means none; `all` means no limit, as before this version. Names are matched exactly, case included, after
trimming spaces.

### Claude Code

At launch, `build_agent_args` adds `allowedMcpServers` to the window's `--settings` (merged with the
rest, as the approvals and compaction hooks are), from the window's list:

| Entry | Becomes |
|---|---|
| a name of letters, digits, `-`, `_` | `{"serverName": <name>}` |
| `plugin:<plugin>:<server>` | that server's `url` (`serverUrl`) or `command` and `args` (`serverCommand`, with `${CLAUDE_PLUGIN_ROOT}` expanded to the plugin's folder), found by the server's name in the installed plugin's `.mcp.json`, which may hold several (`lib/claude_state.py` already reads it for the Slack watcher, one server only; an install without an absolute `installPath` is skipped, as its `.mcp.json` would be the window folder's own); otherwise (a server whose command, arguments or URL still hold another `${...}`, a variable Claude Code expands from its own environment, or a plugin synced from the account, a `--plugin-dir` one or a managed one, which `installed_plugins.json` does not list) what `claude mcp list` shows for the name: a URL is `serverUrl`, a command line is `serverCommand` split on whitespace (an argument holding a space splits wrongly, matches no server and so fails closed). Claude Code's synced-plugin folders are never read: their layout is internal |
| `claude.ai <Name>` | its URL from `claude mcp list`, run with `ENABLE_CLAUDEAI_MCP_SERVERS=true` in the window's folder, only when the list holds such a name (or a plugin's server its file does not give, above) |
| a URL pattern | `{"serverUrl": <pattern>}` |
| `all` | no `allowedMcpServers` key |

An empty list is `allowedMcpServers: []`. A plugin and a claude.ai connector at the same URL are one
server to Claude Code (it loads one of them), so allowing either lets that one in.

**When a name is not found.** An entry that resolves to nothing is left out, and the launch logs one line
naming it (on the window's screen and in `logs/launch-YYYY-MM-DD.log`): the window starts with less, never
with more. A plain name is matched exactly and checked only when a lookup runs: it becomes a `serverName`,
which cannot widen a list, so a name no server has (a typo) allows nothing, and a launch that runs `claude
mcp list` anyway, for another name, logs a plain name the listing does not show (it stays in the list). No
lookup is added for that, so with none a typo shows only in doctor's wording, "allowed by name" rather
than "reaches". `claude mcp list` is read only through `lib/claude_state.py`, like every other Claude Code
internal; its parsing is pinned by a unit test on its text, and a run that fails or times out (30 s) is
told apart from a name it does not show. It runs in a process group of its own, which a timeout kills
whole, so no stdio server it started to check is left behind. The resolver always prints a JSON object
(`{}` for `all`); one that fails in any other way prints an empty allow list, so a launch never takes a
failure for `all`, and the launch takes `{}` only for the list `all`.

**When the lookup fails.** At the morning wake the network may not be up yet, and an orchestrator started
without `claude.ai Slack` would miss Slack all day. So each lookup keeps what it resolved in the state
folder (`connectors.json`: each name that needed `claude mcp list` and the URL or command line it showed,
a row in `STATE_FILES`); a lookup that fails uses what was kept, and a name with nothing kept is left out,
logged, and raised with `bosun alert` for the orchestrator. A server's target rarely changes, so what was
kept is almost always right. A lookup that works is the truth for the names it was asked about: it
replaces what was kept of them, so a name it no longer shows is dropped from `connectors.json`, and a
fingerprint (below) agrees with that launch. One exception: a listing that shows none of claude.ai's
connectors (`claude.ai ...`) did not reach claude.ai, though it may list the local and plugin servers (the
network coming up, an API hiccup), so for the `claude.ai` names it counts as a failed lookup: they keep
and use what was kept, and the log says so. A `claude.ai` name that a listing showing claude.ai's
connectors does not show is dropped as before. So while the listings show no claude.ai server, a kept
`claude.ai` name is never dropped: to remove one for good, take it out of the window's list (or out of
`connectors.json`) by hand.

**The fingerprint.** `refresh` and `bosun update` compare a window's launch fingerprint, a digest of its
arguments, with the one recorded at its launch. The resolved `allowedMcpServers` is part of the arguments,
so a list that changes, or a server that moves, counts as a launch change. `launch --fingerprint` of a
Claude Code window never runs the lookup (an update takes one for every window): it resolves from what was
kept. A Codex window has nothing kept: its arguments come from `codex mcp list --json`, so its fingerprint
runs that (it reads Codex's configuration; it starts no server). When it fails during an update, no
fingerprint is printed, the window reads as changed, and its restart refuses to start it (fail closed). A
launch looks up once, however many times it builds its arguments.

`bosun chores --dry-run` builds the orchestrator's list the same way, and runs with
`ENABLE_CLAUDEAI_MCP_SERVERS=true` whenever that list is not empty (it may name a claude.ai connector, or
be `all`), so that the rehearsal reaches what the window does. The headless calls that already limit their
servers (learning, the Slack watcher, the login check) do not change.

#### Other scopes' allow lists

Claude Code adds up the allow lists of every scope, so an `allowedMcpServers` in my
`~/.claude/settings.json`, or in the window folder's `.claude/settings.json` or
`.claude/settings.local.json`, would widen a window's. A launch with a list (anything but `all`) reads
those three files (`claude_state.settings_allow_lists`: JSON, each once, and one that is missing or cannot
be read holds none) and refuses to start the window when any of their entries is not exactly, JSON-equal,
one of the window's own resolved entries; a narrower or a wider pattern is not equal. It names the file
and those entries, and what to do: name them in the window's list, use `all`, or remove them from that
file. The check is the resolver's (`refuse_widening` in `lib/connectors_claude.py`), so every path that starts a
Claude Code window goes through it: a new or a resumed launch, `refresh`, `send --new`, an update's
restart (and the fingerprint before it, which then reads the window as changed), and `bosun chores
--dry-run`. It runs on what the resolver prints, outside its catch-all, so the check's own failure prints
nothing and the window does not start. `bosun doctor` says the same for each window, from the same
function. A window with `all` has no limit to widen and is not checked.

**The orchestrator's settings file.** `BOSUN_ORCHESTRATOR_SETTINGS` is no scope of its own: the launch
merges it into the window's one `--settings` object (`build_model_effort_args`, with jq's `*`, which
replaces a list), so with a list the window's `allowedMcpServers` replaces the file's, and
`require_connector_limit` checks that the merged settings hold exactly the window's. With `all` bosun adds
no `allowedMcpServers`, so the file's applies, as it did before this version. Doctor says which of the two
it is.

### Codex

At launch, `lib/launch/codex.sh` lists the servers twice (`codex mcp list --json`, with plugins and with
`--disable plugins`; names only, each once, never logged whole): a server only in the first is a plugin's.
It adds one `-c mcp_servers={<name>={enabled=false,<transport>},...}` for every configured server the list
does not name (none when there are none), each name a bare TOML key when it can be and otherwise a TOML basic
string, its quote, backslash and control characters escaped; one table rather than a `-c` per server,
because Codex splits a `-c` path at every dot. `<transport>` is a stand-in of the server's own kind,
`command="switched-off-by-bosun"`, or `url="http://switched-off-by-bosun.invalid/"` for a server the listing
gives a transport other than `stdio`: Codex 0.174.0 refuses an entry without one for a trusted project's
server (the table above), and one of the other kind. Never the server's own command or URL, which `ps` would
show and which can hold a key; the listing keeps only each server's name and whether it is a URL's. A server
switched off never starts, so the stand-in is never run. When the list does not name one of the plugins' servers, it
adds `--disable plugins`, which turns every plugin off: a plugin's server cannot go in that table, and
nothing says which plugin it is from. That also drops every plugin's skills, and a plugin server the list
does name, which doctor warns about. Then `--disable apps`; the list `all` adds nothing. Codex's built-in
servers (`codex_worktrees`) stay on, as Claude Code's Chrome does: they are local, and the listing does not
show them, so a list cannot name them. URL patterns and `claude.ai` names mean nothing to Codex: the
launch logs each name of the list Codex has no server by, as a Claude Code launch does, and doctor says so
for a Codex window. Servers that `BOSUN_CODEX_FLAGS` adds (a `--profile`, a `-c mcp_servers...`) are not
switched off: the listing runs without the window's flags, since some of them are for the interactive
Codex only and would make the listing, and so every window, fail, and picking them apart would be parsing
Codex's command line. Add servers in `config.toml`, not through flags. A listing that fails, or arguments not of the shape `[-c mcp_servers={...}]
[--disable plugins] --disable apps` (or nothing, for `all`), keep the window from starting, and the launch
says why: without it, bosun cannot tell which servers to switch off. A window whose plugin list is not `all`
gets `--disable plugins` too ([Plugins](#plugins)). The launch also passes `-c
check_for_update_on_startup=false`. The VM checked the facts this rests on ([What the VM
showed](#what-the-vm-showed)), and `lib/codex_state.py`'s note and `docs/design/harnesses.md` record them.

### Existing installs

A new key needs nothing on an update: its default applies. That is right for `BOSUN_CONNECTORS` (repo
windows get none) and wrong for the orchestrator, whose chores would stop seeing Slack. So
`lib/migrations.py` gets a second kind of config change beside the renames: a key an update adds with
the value that keeps what an older install did (`BOSUN_ORCHESTRATOR_CONNECTORS="all"`). The update writes
it to `bosun.env` when the plan's `keys_added` holds that key and the file does not set it, with the same
backup a rename gets, and its summary says it in a line with what to do: name the connectors and drop `all`.
`bosun doctor` warns while the orchestrator's list is `all`. An orchestrator whose `bosun.env` does not set
the key at all is told too, rather than quietly narrowed: with no `bosun.env` the update writes nothing,
a checkout updated with `git pull` has no update, and either starts the orchestrator with none. The key's
entry carries a third text for that, said while it is unset: before this version the orchestrator had
every connector, and now it starts with none, so set it to the connectors it needs, or to `all`. The
update's plan and summary say it when there is no `bosun.env` to write to (the plan's `unwritten`);
`bosun doctor` warns with it whenever `bosun.env` does not set the key, read as the update reads the file
(`migrations.py unset`), so a key set to nothing is my choice and not warned about; and a re-run of `bosun
init` on a `bosun.env` without the key recommends `all`, with that note in its plan. The launch's default
stays none. The summary also says, in a line of its own,
that repo windows now start without connectors (a repo's own `.mcp.json` servers included), and how to
give one back (`BOSUN_CONNECTORS`, or `connectors:` in its `sessions.yml` entry). Each added key with
something to say carries its line in the registry, beside the kept value. The plan shows the kept value,
and compares each window's launch with it given (`launch --fingerprint` with it in the environment), so an
older orchestrator, launched with every server, is no launch change and is not restarted for it.

### Seeing it

`bosun doctor` prints a line per window: the list, what it resolved to, and every allowed name it could
not find. "Reaches" is only for a name resolved to a known server (a plugin's, a name a lookup kept); a
plain name reads "allowed by name" and a URL pattern "allowed by pattern", since nothing doctor reads says
such a server exists. A Claude Code window that another settings scope would widen is a warning that it
does not start ([Other scopes' allow lists](#other-scopes-allow-lists)), and the orchestrator's line says
what its settings file's `allowedMcpServers` comes to. A Claude Code window's line resolves as `--kept-only` does: `claude mcp list` connects to every server,
so a claude.ai name (or a plugin's server only `claude mcp list` shows) no launch has looked up yet reads as not among those kept, and the line says so. A
Codex window's comes from `codex mcp list --json` in its folder, names only, and notes URL patterns and
claude.ai names as meaning nothing there.

### Setup

- **Which connectors.** `bosun init` asks which connectors the orchestrator may use, from what `claude mcp
  list` shows (`lib/init_detect.py`, which already reads Claude Code through `lib/claude_state.py`; run once
  per `init`, in the home folder, and a failed listing only leaves nothing to tick). One screen like the
  repos', after them, an answer `orchestrator_connectors` in `Answers` (its check, the key in
  `env_groups`, the table in `docs/design/init.md`), asked only when there is something to tick. On a
  first run nothing is ticked: guessing which are work tools from their names would be a list of words to
  keep up, and wrong for someone. I tick what the orchestrator needs (Slack, a tracker). A re-run starts
  from what `bosun.env` says, as for repos: `all` is one line, first and ticked (a server ticked unticks
  it, and ticking it unticks the servers), and a name that `claude mcp list` no longer shows stays, marked
  as not found. Past the screen's nine, the names stay as they are. Repo windows get none, and it says
  where to add some.
- **Which repos.** The recommendation ticks the repo I use most; the others are listed, unticked, up to
  the screen's limit. The repo mask and the orchestrator's folder follow the ticked repos (the
  recommendation's: its one repo's owner), and with none ticked the repos I use, so unticking never
  empties the mask, which would mean every repo. A re-run keeps what `sessions.yml` holds, as now.
- **Unattended.** `get.sh --unattended` runs `bosun init --recommended` with `BOSUN_INIT_UNATTENDED=1`,
  which is `--unattended` (an older bosun on disk, from an install never finished, ignores the variable,
  where it would refuse a flag). On a first install (no `bosun.env`): the recommended setup without repo
  windows (unless a `sessions.yml` already lists some) or connectors, since nobody chose them, its scope
  the repos I use, and a last line from what it set up: `No repo windows or connectors were set up, since
  nobody chose them: run bosun init to add them.`, or the windows `sessions.yml` listed, by name. A
  re-run, or an update, is unchanged. A script that wants windows says which with `--answers`; a
  `sessions.yml` that lists none is replaced without `--force`, since there is nothing to lose (one that
  cannot be read still needs it).

### The orchestrator's gate

- **Verbs.** `WRITE_VERBS` gains: accept, append, apply, checkout, decline, duplicate, fork, forward,
  grant, insert, invoke, kill, modify, pay, purchase, push, react, reopen, respond, restore, revoke, save,
  share, spam, trash, unlabel, unpin, unstar, untrash. Words that are also nouns or adjectives in reads'
  names (request, comment, label, order, pin, mark, resolve, patch, put, clear, drop) are left out: as
  verbs they would stop the orchestrator at a GitHub server's `get_pull_request` or `get_patch`, and a
  rule for where in a name a word counts would be one more thing to keep up. The corpus fixtures' (`tests/fixtures/corpus/`) guard
  decisions are checked against the new list.
- **Names.** A tool's name splits on `_`, `-` and before an upper-case letter that follows a lower-case
  one or a digit (`editJiraIssue`: edit, jira, issue; `s3Upload`: s3, upload). The approvals' tracker families match `jira` or `confluence` as a word of the name, not
  as its prefix.
- **Chrome.** `javascript_tool` and `form_input` get Claude Code's own `ask` rules in
  `orchestrator/settings.json`, the idiomatic place for a whole tool. `computer` needs its input looked
  at (a settings rule cannot ask by input for an MCP tool), so the guard lets it pass only with an action
  that changes nothing: a screenshot, scrolling, zooming, waiting or hovering. Any other action, one Chrome
  adds later included, asks. Reading the page and finding on it pass, and the verbs already cover
  uploads, shortcuts and new tabs. Going to a URL passes: a URL can carry data out, but so can `curl` and
  WebFetch, which the gate does not ask about either.
- **Why words and not the tools' own hints.** MCP tools can say they are read-only (`readOnlyHint`), but
  Claude Code uses that only to run calls side by side, and passes no hint to hooks or permission rules
  (its docs, 2026-11-09). If it ever does, the guard should go by it instead.
- **From the launch.** The guard's PreToolUse hook is added at launch (`guard_hook_settings` in
  `lib/common.sh`, naming `$BOSUN_CMD`), for the orchestrator window and `bosun chores --dry-run` alike,
  and leaves `orchestrator/settings.json`. A site's own settings file that still has the old hook runs
  the guard twice, and the two may be different versions (a checkout's guard and the installed one), so
  they need not decide alike; the docs say to drop it.
- **Not taken: asking about any tool with no known verb.** It would have the orchestrator stop at a
  prompt for every read tool whose name has no read word, and an unattended orchestrator at a prompt is
  stalled until the watchdog sees it. The allow list is now what keeps the reach small; the verbs
  catch what is reached.

### Two roadmap bugs on the way

- **Business days by local date.** `ledger.business_days_since` counts UTC dates, so a message sent just
  after local midnight east of UTC is counted on the day before. It counts dates in the local zone (and
  takes the zone, for its tests).
- **`--help` before the config.** `bosun <cmd> --help` (or `-h`, and nothing else after the command) is
  answered by `bin/bosun` from the command's `# Usage:` header (`usage_of`, `lib/common.sh`) without running
  the command, for every command, so it works with no config, a broken one, or one I would rather it did
  not read. The commands whose `--help` was Python's (`ledger`, `kg`, `delegate`, and `resolve`, whose
  help was a docstring) keep the full text in the header; their Python modules no longer carry a copy.
  `bosun ledger list --help` and the like are still argparse's.

## Plugins

Status: built 2026-11-17, and run in the VM the same day (`tests/sandbox.sh mac live claude`, 109 passed, 0
failed): the probe plugin's hook ran in a repo window's start and in none of the orchestrator's sessions. bosun's
own headless calls load none either since 2026-11-18 (below); their VM check is written, not yet run.

**What a plugin brings.** A Claude Code window loads every plugin I enabled (`enabledPlugins` in my
`~/.claude/settings.json`, and in the folder's `.claude/settings.json` and `.claude/settings.local.json`): its
hooks, skills, slash commands, agents and MCP servers. The connectors' allow list limits only the servers. A
personal plugin may have a SessionStart hook that tells Claude to use a skill before any reply, and a skill that
asks questions before it acts: the orchestrator runs its chores unattended, and one question can leave it waiting
all morning. No test saw it, since the VM and the real-Claude test world have no plugins.

**Saying which.** A plugin list per window, the connectors' shape: `BOSUN_ORCHESTRATOR_PLUGINS` (default empty:
none of mine), `BOSUN_PLUGINS` (repo windows, default `all`: they are my working setup), and `plugins:` in a
`sessions.yml` entry over `BOSUN_PLUGINS`, read exactly as `connectors:` is (`window_list` in `lib/common.sh`:
a string, a list, `[]` for none, the same refusals). A name is a plugin id as `enabledPlugins` writes it
(`acme-helper@acme-market`) or a bare name (`acme-helper`), which matches that plugin from any marketplace. `all`
stands alone and adds nothing at launch. bosun's own orchestrator plugin (`--plugin-dir`, an `@inline` id) is not
one of mine and always loads.

**How Claude Code is told.** For each plugin the window would load that its list leaves out, the launch adds
`{"enabledPlugins": {"<id>": false}}` to the settings it merges (`set_plugin_settings`, beside
`set_connector_settings`; `lib/plugins_claude.py` prints them, from the plan in `lib/plugins.py`). Claude Code's
docs say why that wins: settings precedence is managed, then command line (`--settings`), then local, shared
project and user ([settings](https://code.claude.com/docs/en/settings#settings-precedence)), and for plugins
"these sources merge key by key. For each plugin id, the value that applies is the one from the highest-precedence
source that mentions the id", with the `--settings` value (the `flag` source) above `local`, `project` and `user`,
and managed settings' `true` force-enabling, "and no other source overrides them"
([plugins, Find where a plugin is enabled](https://code.claude.com/docs/en/plugins/loading#find-where-a-plugin-is-enabled)).
The plugins a window would load: those its scopes switch on, merged key by key as Claude Code does (so one my user
settings enable and the repo's local settings switch off is not on), and each `installed_plugins.json` records that
no scope mentions (its manifest's `defaultEnabled`, true unless its author says otherwise; a `false` for one that
was off anyway changes nothing), and those the managed settings files force on; never one they block, never an
`@inline` one. The scopes are read in `lib/claude_state.py` (`settings_scopes`, the same files as the allow lists'),
and the result is checked in the shell: one JSON object, `{}` only for `all`, else an `enabledPlugins` of `false`s
(`plugin_settings_valid`), and the merged launch settings still hold every one of them (`require_plugin_limit`),
or the window does not start. `bosun chores --dry-run` gets the orchestrator's, as it gets its connectors.

**A plugin the connectors need stays on.** A connectors list naming one of a plugin's servers
(`plugin:<plugin>:<server>`, as `claude mcp list` names it) keeps that plugin on, whatever its plugin list says,
and doctor says why ("keeps … for its server in connectors"); otherwise switching plugins off would quietly break
a connector such as a Slack plugin's server. A server named by URL pattern does not keep its plugin: name the
plugin.

**A plugin the orchestrator's settings file enables stays on.** That file (`BOSUN_ORCHESTRATOR_SETTINGS`) is merged
into the orchestrator's `--settings`, under the launch's own settings, so a `false` there would win over its
`true`. The launch reads its `enabledPlugins` (`--settings-file` to `lib/plugins_claude.py`, as `chores --dry-run`
and doctor do) and leaves each plugin it switches on alone: the site chose it, and doctor says so ("kept: the
orchestrator's settings file enables …").

**What cannot be switched off.** A plugin the managed settings force on (`managed-settings.json` and
`managed-settings.d/*.json` in `/Library/Application Support/ClaudeCode` on macOS) loads anyway: the launch logs it
and doctor warns. A name of the list that no scope enables, mentions or installs is left out, logged, and doctor
says it is not found, never fatal, as for a connector.

**Files that do not parse.** A settings scope that is there but does not parse is read as nothing, as Claude Code
reads it: the launch logs it, doctor warns on the window's plugin line, and the installed plugins still get their
`false`. An `installed_plugins.json` that is there but does not parse refuses a window with a list (not one with
`all`): nothing could tell which plugins to switch off, so the launch says so and does not start, and doctor says
it does not start, as for the connectors' refusals.

**Every headless call bosun makes loads none.** Learning's analysis (`lib/learn.py`), the Slack watcher's call
(`lib/slack_watch.py`), the login check request (`login.probe`, over `claude_state.probe`) and `bosun alert`'s Slack
DM are `claude -p` runs that nobody watches and that must end in an answer, so a plugin's hook or skill that asks a
question would fail them as it would stall the orchestrator, and a hook could even answer in the login check's
place. Each gets `plugins_claude.headless_settings` (`plugins_claude.py --headless` for the alert, in shell): a
`false` for every plugin installed or named by a settings scope of the folder the call runs in, on or off there
(`plugins.headless_plan`, over the same facts as a window's plan), whatever the lists say, merged into the call's one
`--settings` (beside learning's `effortLevel`; beside the `apiKeyHelper` the watcher and the login check sign in
with, when Claude Code uses one). The watcher and the login check read no settings file (`--setting-sources ""`), so
a plugin my settings switch off is not off for them by that. With no settings sources Claude Code 2.1.308 loaded none
of my plugins in the VM on 2026-11-18 (`mac live`'s baseline, a note), but bosun does not rely on that: each gets its
`false`, and a `false` for one that is off anyway changes nothing. A settings scope that does not parse is said only by the calls that read them (learning, the alert). The
watcher keeps the Slack plugin on when its server is that plugin's (not when `BOSUN_SLACK_WATCH_MCP_CONFIG` names a
site's file), and the alert, which reads my settings for its Slack server and may send through the Slack plugin's or
the claude.ai connector's, keeps the Slack plugin by its bare name (not said when it is not installed). `claude_state` sits below `plugins_claude`, so the login check's caller
composes its settings: `claude_state.probe` takes a function that gives them for its empty folder. A plugin managed
settings force on stays on and is said on stderr. An `installed_plugins.json` that does not parse: learning's run
and the watch fail in one line, before the call (learning's state records it, so the watchdog reports a failed run;
the watcher counts a failed watch); the login check makes no request and says it could not tell, and why; the
alert, which must still reach me, has already shown its notification and still tries the DM without the `false`s,
logging why (its timeout bounds a plugin that holds it up). No
list widens them: they are bosun's, not a window of mine. `bosun chores --dry-run` is not one of them: it rehearses
the orchestrator, so it takes the orchestrator's list, as above. The other ways bosun runs `claude` start no session
(`auth status`, `mcp list`, `--version`).

**Other agents**, through the profile (`Profile.plugins` names the module with each agent's `plugins_doctor_line`),
never an `if` on a name: Claude Code limits per plugin, as above. Codex can only switch every plugin off: a plugin
list other than `all` adds `--disable plugins`, decided in `codex_plan` with the connectors' own reason for it, so
`codex_connector_args_valid` checks the one shape (for the connectors `all`, `--disable plugins` alone). An `agy`
window with a plugin list other than `all` is refused, saying why (`lib/connectors_agy.py`), as a connectors limit
is. Repo windows default to `all`, so nothing changes on either by default; the orchestrator is always Claude Code.

**Existing installs.** `BOSUN_ORCHESTRATOR_PLUGINS` is a kept key (`CONFIG_ADDED`): an update writes `all` to an
older install's `bosun.env`, what its orchestrator did, with a note on how to narrow it; a new install gets the
default, none. `bosun init` asks nothing about it, and a re-run keeps the line. The launch settings are part of
the fingerprint (`launch --fingerprint` reads only files), so a change in a window's plugin list, or in which
plugins my settings enable for a window with a list, restarts it at an update. A window launched before this
change, with no plugin settings in its record: a repo window (`all`) and an older orchestrator (kept `all`) launch
the same and are not restarted; an orchestrator whose list is none now gets an `enabledPlugins` it did not have,
so an update restarts it, which is meant.

**Seeing it.** `bosun doctor` prints a line per window beside its connectors line: `plugins: all of yours`, or
`plugins: none of yours` / `plugins: keeps <ids>`, with how many it switches off, what it keeps for its connectors
and for the orchestrator's settings file, each name not found, each plugin managed settings force on and each
settings scope that does not parse. An orchestrator at `all` (an older install's, kept by the update) warns, as
its connectors line does at `all`, saying how to narrow it (`plugins.everything_report`, whatever the agent). Its connectors line comes first, so a `plugins:` that cannot be read does not
hide it. The entry point is `lib/plugins.py doctor`, which asks the module the window's profile names, as
`lib/connectors.py doctor` does for connectors. A Codex window's says every plugin goes; an agy
window's says it does not start.

**Best effort.** Only the managed settings files are read, not an MDM profile or server-managed settings. A
plugin synced from claude.ai (`@synced`) or kept in a skills folder (`@skills-dir`) is switched off only when a
settings scope mentions it. A plugin enabled only in an `--add-dir` folder's settings is not looked for (bosun's
windows get none).

## Antigravity: a refusal

`agy` takes no MCP limit per launch, and switching servers off in its shared config would race between windows
and change the Antigravity app's setup too. So `lib/connectors_agy.py` lists every server `agy` would start
for the window (the global `~/.gemini/config/mcp_config.json`, each `.agents/mcp_config.json` from the repo
up to its root, and the plugins' servers from `agy plugin list --json`) and refuses to start the window
unless each is on its list, or the list is `all`. A listing that fails refuses too. `bosun doctor` names the
servers that block a window. Details: [Antigravity](antigravity.md#part-2-agy-windows).

## Testing

| Layer | What it shows |
|---|---|
| Unit | Each entry's resolution, `claude mcp list`'s text parsed (placeholder servers), an unresolved name left out, a failed lookup falling back to what was kept (and the alert when nothing was), the Codex arguments and a failed listing refusing the start, the kept config value written once and only when the update adds the key, the init recommendations, its re-run and `--unattended`, the gate's new verbs (and the noun-like words left out), camel case and a digit before a capital, Chrome actions, business days in a zone east and west of UTC; another scope's allow list refusing a launch (each scope, exact equality, a missing or unreadable file, `all` unchecked), doctor's "allowed by name" and "by pattern", a kept key's unset note in the plan, the summary and doctor's reader, init's `all` on a `bosun.env` from before the key; plugin lists (bare name and id, `all`, `[]`), the scopes merged key by key, the managed files, a plugin kept for its server, not found, Codex's `--disable plugins`, agy's refusal, the kept `BOSUN_ORCHESTRATOR_PLUGINS`, the plugin doctor lines; each headless call's one `--settings` with a `false` per plugin of mine, one my settings switch off too (learning's, the Slack watcher's with its Slack plugin kept when the server is its own, the login check's), a scope that does not parse said only by a call that reads it, the watcher's broken-file error before its Slack lookup, `--headless` on the command line, and what each does with an `installed_plugins.json` that does not parse |
| Smoke | A launch's arguments for a window with none, a few, and `all` (the fake `claude` answers `mcp list`); `--fingerprint` running no lookup; the guard hook in the orchestrator's launch and in `chores --dry-run`; `--help` with no config; doctor's lines; a repo whose own settings allow more refusing its window's launch, until the list names it; a site settings file's allow list replaced, or kept with `all`; doctor's warning while `bosun.env` does not set the orchestrator's list; a YAML list entry holding a comma refused; a `false` per plugin a fixture `~/.claude/settings.json` enables in the orchestrator's launch and none in a repo window's (but with `plugins: []`), doctor's plugin lines, the fingerprint agreeing; the same fixture plugins switched off in learning's analysis, the Slack watcher's call, the login check and the alert's DM (the Slack plugin kept), and with an `installed_plugins.json` that does not parse: learning and the watcher fail in one line, the login check makes no request and says why, the alert still sends and logs why |
| VM, `mac live` | Real Claude Code and Codex windows with local stdio test servers (one allowed, one not, one a project's; on Codex also one named with a dot and one of a local plugin): each window starts and shows only what it may reach, new and resumed; on Codex a list that does not name the plugin's server switches every plugin off, and one that names it keeps plugins on; the Codex facts above; on Claude Code, a repo whose `.claude/settings.json` allows a server the list does not name keeps the window from starting, and naming it starts it; whether `claude mcp list` writes `~/.claude.json`. An orchestrator that had everything keeps it after an update and doctor warns: `mac work`. A tiny local plugin whose SessionStart hook notes its folder: a repo window's start runs it, the orchestrator's does not, and doctor's lines say so; a plain `claude -p` runs it, a real learning analysis (a dry run on haiku), the Slack watcher's call (a dry run against a local stdio server) and a real login check request do not, the last two again with probe-hook switched off in my settings, and a `claude -p --setting-sources ""` notes whether an installed plugin loads with no settings file (the alert's DM needs a real Slack: smoke only) |
| This Mac | One interactive Claude Code window with an allow list naming one claude.ai connector, since only a real claude.ai login has them; it shows that one and none of the others |

## Later

- Chrome for repo windows: off unless a window's list names `chrome`.
- Codex's connectors one by one (`apps._default.enabled=false` and `apps.<id>.enabled=true`).
- The Slack watcher and the login check could take their server from the same resolution.
- Codex servers added through `BOSUN_CODEX_FLAGS` (a `--profile`, a `-c mcp_servers`) stay on in a limited
  window: add servers in `config.toml`, not through flags, until the listing can take the window's flags.
