# The tmux server, and the windows it loses

Who starts bosun's tmux server, and what `bosun start` brings back when the server went without a `bosun stop`.

## What happened

A terminal app was force-quit while it hung. bosun's tmux server (`tmux -L bosun`) died with it, and with the server
every window. `bosun start` brought back the windows of the window list (the orchestrator, `sessions.yml`, checkin),
but not the windows opened with `bosun send --new`: those had to be opened again by hand, one by one.

## Why the server went with the terminal

macOS groups the processes an app starts into a coalition, named after the app (`application.<bundle id>...`). A
child inherits its parent's coalition at fork, and leaving the process group or the session (`setsid`, which tmux
does to become a daemon) does not leave it. When an app is force-quit, macOS ends every process of its coalition.

So a tmux server started from a terminal's shell is in that terminal's coalition for as long as it runs, and so is
everything its windows start. Whatever starts the server first owns it: the morning launchd job starts it only on a
morning when no session exists, and a `bosun start` or install run from a terminal earlier in the day made the
server that terminal's. `launchctl print pid/<pid>` shows a process's coalitions without root.

## Decision: launchd starts the server

A launchd job of its own, `<BOSUN_LAUNCHD_LABEL>.tmux` (`templates/launchd-tmux.plist`), starts the server. It runs
`bosun start --server <socket>`, which starts a tmux server on that socket with `exit-empty off`, so that it stays
until a session is made on it, and exits. The job has no schedule, no `RunAtLoad` and no `KeepAlive`: nothing but a
kickstart runs it. `AbandonProcessGroup` keeps the server running after the job ends, and `ProcessType Interactive`
keeps it from a daemon's throttling, as for the morning job.

Before it makes the session, `bosun start` (`start_tmux_server` in `lib/common.sh`):

1. leaves a running server as it is;
2. otherwise kickstarts the job and waits up to 15 seconds (`BOSUN_TMUX_JOB_SECONDS`) for the server to answer;
3. makes the session with `tmux -N new-session`, which never starts a server of its own, so the session can only land
   on the job's server. If that server went in the meantime (a restart's old server, ending with its last session),
   it tries once more;
4. sets `exit-empty` back on, so that the server ends with its last session, as `bosun stop` expects.

The job is used only when its plist names the socket the start uses, so a start with another `BOSUN_TMUX_SOCKET` (a
test's, a second config's) never kickstarts a job for a server it would not use. Without the job (a checkout, Linux,
a socket the plist cannot name plainly), or when the kickstart fails or the server does not come up in time, the start
starts the server itself, as before, and logs that the server then ends with the terminal app that ran it. `bosun
doctor` says whether the job is loaded, and whether the running server belongs to an app.

The server keeps the job's environment rather than the terminal's, as it already did on mornings when the morning job
started it: the windows' shells are login shells, which read your startup files.

A server that is already running stays in the coalition it is in. The fix takes effect the next time the server
starts: after `bosun stop` and `bosun start`, `bosun start --restart` from outside bosun's windows, or a restart of the
Mac.

### Considered

- **Leave it, and say "never force-quit your terminal".** The terminal app is not the only way. Any app that starts
  `bosun start` from its shell (an editor's terminal, say) would own the server.
- **Start the server from the morning job only.** A `bosun start` during the day still needs a server, and must not
  wait for a morning.
- **Run the whole start through a job, as `morning --now --background` does.** That moves every start's output and
  exit code into launchd's logs. Only the server's process needs to be launchd's.

## Decision: start brings back the windows a loss took

Every launch record (`launches/<session>/<window>.json`, `lib/launch_record.py`) says whether its window is open:

- `bosun launch` writes it open when it runs in a pane of bosun's tmux server (every window it starts, those opened
  with `send --new` among them);
- tmux's `window-unlinked` hook, which bosun sets on its server (`set_window_hooks`: at a start, a refresh and a
  `send --new`), runs `bosun hook window-closed` when a window closes. While the session still exists, the window was
  closed in it (by hand, or its shell ended), and its record is marked closed. When the session is gone too, the hook
  changes nothing;
- `bosun stop` marks every window of the session closed. `bosun quit` stops through it.

When `bosun start` makes the session, it reopens every window that is outside the window list, is recorded open, and
is not open now (`reopen_windows`, `bosun-start`). Each window starts as its last launch recorded (`recorded_restart`):
in its folder, on its agent, with the `--model` and `--effort` that `send --new` gave it. `bosun launch` then resumes
its conversation by its name. `bosun start --restart` reads the list before it kills the session, so its windows come
back too.

The rule:

- A window opened with `--new` comes back when the server went without a `bosun stop`: a force-quit terminal app, a
  crash, a restart of the Mac.
- It never comes back after you closed it, nor after a `bosun stop` or `bosun quit`.

A window whose folder is gone stays closed, and the start says so.

The hook does not run when the server is killed. A SIGTERM to the server ran no `window-unlinked` hook in a test on
tmux 3.8. Even if one did, the "session still exists" check would find no session and change nothing. A kill-session
does run the hook for each window, and the same check makes those hooks change nothing.

When a whole app's processes end at once (a logout, a coalition), a window's agent can die a moment before the server.
Its window then closes while the session still exists. So the hook looks a second time, 2 seconds later. It marks the
window closed only if the session is still there on the same server: the hook passes the server's pid, so a session of
the same name on a new server (`start --restart`) does not count. A server going down is gone within those seconds,
and so are its hooks' processes.

### Considered

- **The watchdog keeps a list of the open windows every 5 minutes.** A window closed in the last few minutes before
  a loss would come back. The hook is exact.
- **Never bring them back, but say which were lost.** That leaves a person to open them again by hand.

## Where it is checked

- `tests/unit/test_launch_record.py`: open, closed, a stop, the window list skipped, old records.
- `tests/smoke.sh`:
  - `reopen-windows`: a `--new` window back after a SIGTERM to the server, resuming its conversation, and after its
    agent was killed a moment before the server; not after a close by hand or a stop; back after `--restart`;
  - `tmux-job`: a start kickstarts the job and makes its session on that server, and `--restart` on a new one; it
    starts the server itself when the kickstart fails or the socket is not the job's;
  - the install and uninstall sections: the job's plist, doctor's line, its removal.
- The Mac VM's `run` suite, part `tmux-job` (`tests/install_e2e.sh`):
  - the server a `bosun start` from the VM's shell makes is not in that shell's coalition;
  - a `--new` window comes back after a SIGTERM to the server, and after its agent was killed just before the server;
    not after a close or a stop;
  - `start --restart` from the shell gets a new server, the job's, with the `--new` window back;
  - the server survives the job being unloaded and loaded again (an update's reload, an uninstall's order).
