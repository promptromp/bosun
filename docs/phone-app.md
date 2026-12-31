# The phone app

bosun's iPhone app is where bosun asks you something while you are away from the Mac, and where you answer. A
request reaches the Lock Screen in about a second, Siri can read it to you on AirPods, and you answer with a
button, from the Lock Screen card, by voice or by typing. The app also lists what is still waiting, what you
answered, and each Mac that runs bosun, with a few controls for it.

It is an early version. bosun sends the phone its requests through the relay, a small helper you turn on with
`bosun phone relay on` ([Setting up the Mac](#setting-up-the-mac)). The relay is built from a checkout, and the app
is not in the App Store: only its maintainer has it, through TestFlight.

Design: [design/phone.md](design/phone.md). Building it: [The phone app](development.md#the-phone-app) in the
development guide.

## Who can have it

| Who | How |
|---|---|
| Its maintainer | TestFlight, as an internal tester of the publisher's App Store Connect team |
| Anyone else | Not yet: there is no public TestFlight link and no App Store release. You can build it under your own Apple developer account ([A fork's own app](development.md#a-forks-own-app)) |

The app needs iOS 18 or newer, and the iPhone signed in to the same iCloud account as the Mac that sends to it. It
runs on an iPad too (iPadOS 18 or newer, the same iCloud account): there it turns with the iPad, in every
orientation, and takes any size in Stage Manager and Split View. On an iPhone it stays upright.

## Where your requests go

Requests and answers stay in your own iCloud account: the private CloudKit database of the app's iCloud container,
which only devices signed in to your Apple ID can read. There is no server of bosun's in between, and no push key:
iCloud delivers the notifications itself. Nobody else, the app's publisher included, can read that database.

Several Macs can share one iCloud account (a work laptop and a Mac at home). Each one has a name, which the app
puts on every request, answer and control, so you always know which Mac is asking.

## Setting up the Mac

The phone hears from a Mac only while the relay runs there. Build it (`phone/build.sh relay`, [The
relay](#the-relay)), then:

```sh
bosun phone relay on --bundle phone/.build/export-relay/BosunRelay.app
bosun phone relay status
```

`on` checks the build (its bundle id and signature; a warning when it is not the publisher's Developer ID), places
it at `~/.local/share/bosun-relay/BosunRelay.app` and keeps it running as a launchd job. Later `bosun phone relay
on`, with no `--bundle`, starts the copy placed already. Over a running relay, `on` first waits for launchd to stop
it (up to 15 seconds: the relay finishes its pass), then starts the new one. `bosun phone relay off` is the only way
to stop it: quitting or stopping bosun leaves it running, so that the phone can start bosun again (the quit and
`bosun app remove` say so). `off` keeps the placed copy and the relay's state; `bosun uninstall` removes them.

**The name and the id.** Each Mac has two:

- **its name** (`BOSUN_MAC_NAME`), what the phone shows ("Work", "Home"). `bosun init` asks for it last, offering the
  Mac's own name, and `bosun settings set BOSUN_MAC_NAME=Home` changes it: at most 40 characters, no `|`. Renaming
  a Mac changes only what the phone shows;
- **its id** (`BOSUN_DEPLOYMENT`), the key its records are filed under in iCloud. It is never asked: `bosun init`
  makes it once from the Mac's network name, and on an install from before that, `bosun phone relay on` writes it
  the first time. Don't change it: the phone would take the Mac for a new one.

**What reaches the phone.** A window that waits at a prompt becomes a request about 10 seconds later while you are
away from the Mac. While you are using the Mac (a key or the mouse in the last minute) it waits up to 2 minutes
first, since you may answer it at the desk; one the phone can only send you back to the Mac for waits until you
have left the Mac, however long that takes.

**An answer from the phone** reaches the window only while it still waits at that same prompt: bosun reads the
prompt again just before the first key, and checks the screen before every key. A late answer, or one for a prompt
that changed, types nothing. Approve is the Mac's one-time Yes; the choice that saves a permission rule stays at
the Mac. A typed reply to a permission refuses the call and sends your text to the window as a new message.

On Claude Code, while the relay is on, an answer to a question or a Bash command goes through no keys at all: the
window's own hook waits at the prompt while it shows, and takes the phone's answer as Claude Code's decision
(`BOSUN_PHONE_BRIDGE`: `auto` by default, on while the relay is; `1` always; `0` keeps the keys alone; it also needs
`BOSUN_HOOK_SIGNALS`, on by default). A window gets the hook when it starts, so windows running before you turned
the relay on get it at their next restart (`bosun refresh`). Answering at the Mac still works, and wins: the hook
then lets go, and a late answer from the phone changes nothing. Design: [Answering a window's
prompts](design/prompt-answers.md).

On an `agy` window, with the relay on, a command bosun does not approve by itself comes to the phone before `agy`
asks at the Mac: the window reads waiting, and its card shows the command with Allow (it runs once, as written)
and Deny (the agent reads that you declined it). Nothing is typed; bosun's own hook holds the command until you
answer, for at most `BOSUN_PHONE_HOOK_WAIT_SECONDS` (900 by default). Meanwhile `agy`'s screen at the Mac says
"Running command...", though the command has not started, and bosun's events and alerts say the window waits at
your phone. The window's top border says so too: that bosun holds the command for your phone, until when, the
command, and how to answer at the Mac instead. Press the tmux prefix and `A` in the window (`Ctrl-b A` unless you
changed the prefix), or run `bosun phone at-mac <window>`, and `agy`'s own dialog asks at once, with all its
choices; it approves nothing. Unanswered by the end of the wait, or ended at the Mac (Esc),
the hook lets go and `agy`'s own dialog asks there, as before: no answer never approves anything. A typed reply is
refused, and a subagent's command, one that names `git`, `gh` or `bosun`, or one too long to show whole goes
straight to `agy`'s dialog. Windows get this at their next start ([design](design/prompt-answers.md#agys-prompts-on-the-phone)).

`agy`'s own dialog ("Run this command?") is a card too, `git push` and `gh pr create` included, when bosun can see
on the window's screen that it asks about the command bosun's hook left to `agy`: Allow presses Enter on its "Yes,
run command" (the command runs once), Deny presses Esc (cancelled, and `agy`'s turn ends); bosun checks the screen
again before the key, and never picks "always allow". A command too long or with a secret in it stays at the Mac
([design](design/prompt-answers.md#agys-own-dialog-by-keys)).

**Or answer it in the orchestrator's chat.** Ask the orchestrator what waits (at the Mac or by Remote Control): it
lists each window's permission prompt, an `agy` command held for your phone, `agy`'s own dialog or a Claude Code
permission, with its id, the command, whole, and what Allow and Deny do, and asks you. Your reply there that says allow or deny answers it as the phone's Allow or
Deny would (`bosun phone allow|deny`). bosun checks your words itself: only your own prompt in that chat, typed
after the orchestrator showed you that command, counts; never its own judgment, an events line or a message from
the phone, and one reply answers one prompt ([design](design/prompt-answers.md#answered-in-the-orchestrators-chat)).
A window's question (Claude Code's or Codex's) the same way: the orchestrator shows you the question and every
option, and your reply that plainly chooses one answers it as tapping that option would (`bosun phone pick`); if
you leave the choice to it, it asks you again.

**If your answer doesn't reach the window**, its request comes back to Waiting as "Needs you at the Mac", with the
reason: bosun no longer saw the request on screen and stopped (it may have pressed a key first, so check the
window), it refused the answer, it was busy and typed nothing, or it can't tell. There is no answer button for it
anywhere, since the relay types only one answer per request. It leaves Waiting once its Mac closes it, or after 24
hours, and History keeps your answer with the reason under it. After an answer in the app, the app checks the Macs
for about a minute and a half, so the request comes back within seconds; after one from a notification, the Lock
Screen card or Siri, it comes back the next time you open the app.

**A message from the phone** ("Tell a window…") goes to the window as `bosun send` sends one: an idle window takes
it at once, a busy one adds it to the running turn, and a window waiting at a prompt refuses it. It counts as your
words for what bosun tracks (which item a window works on), but it is never taken as your approval of an
orchestrator's proposal, which needs your words at the Mac or in Remote Control. It can't start with `/`, `!` or
`#` (a slash command, the shell or memory), and is at most 2,000 characters.

**What can't be answered from the phone** shows as "Needs you at the Mac", with no buttons:

- the agent's own dialogs: signing in, trusting a folder, Claude Code's auto-mode setup;
- a Claude Code permission prompt for anything but a command: reading or changing a file (such as a read outside
  the window's folder), fetching a page, an MCP tool. bosun answers a prompt by pressing keys in the window only
  once it has checked on the Mac's screen that the prompt is the one asked about, and it can check only a
  command's;
- a prompt from a subagent, and anything bosun can't read exactly (a prompt it doesn't know fails closed);
- Codex's approval of edits (it names the files, not the changes: you answer it at the Mac), its other dialogs,
  and its questions with more than one question, more than nine options or your own words; and prompts in agy
  windows other than its command dialog. A Codex window asks you at all only if its flags say so: with bosun's default
  (`BOSUN_CODEX_FLAGS="--no-daemon --approve-for-me"`) Codex's own reviewer decides and nothing reaches the phone;
- the "Type something." row of a question, which takes no text from the phone yet;
- the orchestrator's proposals that the phone may not answer (a message to send to someone, any other outward
  call): they show with what they would do, and you approve them at the Mac, in the orchestrator's window;
- a request whose answer from the phone didn't reach its window (above);
- "Unlock the Mac: ...": a step you approved that needs the Mac unlocked, such as a TestFlight upload. It comes once per
  approval, with [events](events.md) on, and goes when you unlock the Mac; the orchestrator then hands the step over.

**"Approval in the wrong window".** You typed "approved all" (or "yes to all", "1 and 3 approved") in a repo window that
waited for nothing, while proposals or decisions waited for you. It approved nothing: words typed in a repo window never
do. The phone says so once, with how many still wait; answer them here or in the orchestrator's window. The notice goes
once one of them is answered, or after a day. It needs [events](events.md) on. For a Codex window it comes when the
turn that got your words ends, because Codex reports them only then. Its card says "For your information" and has
nothing to answer; a tap on its notification opens the Waiting list. It never stands in the way of a request you
can answer: Siri and the Lock Screen card go to the newest of those, and to the notice only when there is none. In
History it reads "no longer needed". (An app from before this shows the card as "Needs you at the Mac", though there
is nothing to do there.)

**The orchestrator's proposals.** Some proposals you can approve from the phone: a task to accept, a plan on a task
already accepted ("Approve plan", such as a pre-approval of work to come), a learning change that messages no one,
and `gh pr ready` or `gh pr merge` on your own PR. Each comes as a request whose title leads with the action ("Merge
PR: CSV export, part 2"), with a line under it saying what it is about ("GitHub PR · merge · acme/exporter#103").
Its buttons are **Approve** and **Reject**, both behind Face ID, in the app, in the notification and on the Lock
Screen card. The request's page shows the exact call or change. Approve lets bosun make exactly that call, once (or
accepts the task, or says yes to the plan or the learning change, which the orchestrator then carries out); Reject
drops the proposal (a task is declined for good). A swipe only hides it on this phone: it records nothing at the Mac,
where the proposal still waits.

**Other… on a proposal.** To say something about a proposal instead ("approve, but squash it first", "reject
because it should wait for Monday", a question), tap **Other…** on its card in Waiting, on its Lock Screen card, or
on its page, at the Mac's proposals too. The cards' Other… opens the page with the box already open and the keyboard
up (on the Lock Screen card it takes Voice's place: a proposal takes no spoken answer). Say it or type it and send
it, behind Face ID. Your words go to the orchestrator as a note about that proposal, never as an approval, even when
they say approve: it may revise the proposal, which comes back to the phone as a new request for you to approve,
answer you in its window, or drop it. The request stays in Waiting, with "You wrote: …"
under its title, so Approve and Reject still work.

**A decision for you.** A choice only you can make (two ways to do some work, an open point a window reported) comes
as a request with its options as buttons, titled with the question and "Decision" under it with the work it is for.
Tap an option, or answer in your own words by voice or typed. A question only you can answer in words (a budget, a
name) comes with no buttons, for your voice or typed answer. bosun records your answer on the decision, and the
orchestrator passes it to the window doing the work. It approves nothing: anything it leads to, such as a message or
a merge, is still asked of you on its own ([decisions](orchestrator.md#decisions-for-you)).

**A pre-approval.** Ask the orchestrator to send you one ("send me a pre-approval for merging #102 and #111 to my
phone") and it comes as a request of its own: its title leads with "Pre-approve" and names the PRs ("Pre-approve:
merge: acme/exporter#102, acme/exporter#111"), its line says when it ends, and its page lists every PR and what bosun
may do. Approve, behind Face ID, gives it: bosun then merges (or marks ready) each PR once it is ready, with no new
question, until then. Reject declines it. A merge a pre-approval covers sends you no request of its own
([Permissions](permissions.md#approving-ahead-of-time)).

## The tabs

The app has three tabs, shown as icons: Waiting, History and Macs. Above each, the header shows bosun's knot and
name, and a gear at the right that opens Settings. When a Mac takes new work from the phone, a round pencil button
floats in the bottom right corner and opens [Compose](#compose).

| Tab | What it shows |
|---|---|
| **Waiting** (a tray, with a count badge) | What needs you: every request of the last 24 hours that is still open, newest first, one card each, and below them what your agents are doing now |
| **History** (a clock) | What left Waiting in the last year (at most 5,000 entries), grouped by day, with the answer and how it was given, and each request's text |
| **Macs** (a computer) | One row per Mac that has reported, or sent a request in the last day, with a dot that is green when it reported in the last 15 minutes |
| **Settings** (the gear in the header, not a tab) | The Lock Screen card, the permissions, Siri, and the version |

### Waiting

Waiting is a to-do list. "Needs you" heads the requests, with their count in an amber chip, and "Working" the
windows at work, with theirs in a teal one; when no request waits, the list says "Nothing needs you" (with "· 2
snoozed" when some are set aside). When there is nothing at all to show, no cards, no snoozed requests and no
Working rows, the screen says "Nothing waiting" and when you last answered.

**Needs you** has one card per request, newest first, whatever Mac it came from. A card shows, top to bottom:

- the Mac and the window that ask ("Work · invoice-exporter"), and how long ago;
- the title, in bold;
- for an orchestrator proposal or a decision, a line saying what it is and why it came up: the first line of the
  recap the orchestrator stored with it (the page shows the whole recap);
- for a choice with a recommendation, the recommended answer itself under a small "★ Recommended", cut to two lines.
  **More** opens the card in place: the whole answer, the request's own text, and the other options. **Less** folds
  it again;
- a box that says what answering will do. It is the line the Mac sent with the request. Otherwise the box shows the
  first two lines of the request's text (not for a choice with a recommendation, whose More shows the text), and a
  request with no text has no box;
- the buttons.

The buttons depend on the request:

- **A yes-or-no request:** Approve, Deny, and round buttons to snooze and for more.
- **A choice with a recommendation:** Use recommended, Choose…, and the round buttons. The button keeps those
  short words whatever the answer's length; the answer itself is on the card, above.
- **A choice without one:** Choose… and the round buttons.
- **A command too long for the card** (a Bash permission over 600 characters): bosun sends all of it, up to
  10,000 characters, while Claude Code waits at the prompt. The card offers only Review command, which opens the
  request's page with the whole command, scrollable and in a monospaced font, and Approve and Reject below it, each
  after Face ID. That page is the only place that answers it: never the notification, the Lock Screen card, Siri or
  a swipe. Tapping its Lock Screen card opens the page. A command with a secret in it, or longer than 10,000
  characters, reads "Needs you at the Mac", as before.
- **One of the agent's own dialogs** (Claude Code's, Codex's or agy's: signing in, trusting a folder): "Needs you at
  the Mac" in place of the answers, and the line "Answer it at the Mac. bosun never answers this one for you." There
  is no answer button here, on the request's page, in the notification, on the Lock Screen card or in Siri. Snooze
  and dismiss still work.
- **A permission prompt only the Mac can answer** (a read outside the window's folder, a file change, a command
  with a secret in it): the title says what the window wants to do ("phone wants to read a file outside its
  folder", "acme-api wants to change a file"), the text is the file or command, and the line says it is Claude
  Code's permission prompt and why only the Mac can answer it. "Needs you at the Mac" in place of the answers, as
  for a dialog.
- **A request whose answer didn't reach its window:** the same "Needs you at the Mac", with the line saying why
  ("Didn't reach the window: …") and whether to check or answer it at the Mac.
- **A request whose answer is not sent yet:** you answered it, but the phone has not got the answer to iCloud yet
  (no network, or the upload was cut short). It stays in Waiting with "Not sent yet" and what you answered in place
  of the buttons, and a **Send now** that tries again; the phone also tries each time you open bosun. While Send now
  runs it says "Sending…"; when a try fails, the line says why ("iCloud didn't answer within 30 seconds", "The phone
  couldn't reach iCloud", "iCloud wants you to sign in again", "Your iCloud storage is full"). It takes no
  second answer. The Lock Screen card says "Not sent yet" until the answer goes, then "Answered", and History says
  "Not sent yet" under the answer until then.

Approve, Use recommended and Deny send the answer at once. Anything that cannot be taken back is a separate tap.
Every answer needs the phone unlocked: a notification's Approve, Deny, Reply and Use recommended, the Lock Screen
card's buttons, Siri's answers and Siri's message reply ask for Face ID or the passcode first. Reading what waits
still works while locked. The more button (three dots) offers Open, Answer by voice, Snooze and Dismiss. Swiping a
card left still shows Dismiss, in red in light and dark mode alike.

Tap the card itself for the whole request: the full text, every option (the recommended one starred), a large
microphone button and a field for a typed answer. Labels never run off a button: a long one is cut short with "…".
At large text sizes the card's buttons stack, one under the other, and the count line moves into the list.

**The fold.** The first two cards show. The rest are under "Show 2 more", which opens them in place ("Show fewer"
closes them again). With three requests all three show: the fold never hides just one.

**Snooze.** The round clock button sets a request aside until later. It offers an hour, the next evening (18:00) and
the next morning (09:00), in the phone's time zone ("In an hour (15:32)", "This evening (18:00)", "Tomorrow morning
(09:00)"). A choice that would end after the request expires is not offered, and when none fits the menu says
"Expires at 14:32". So a snoozed request always comes back while you can still answer it. A snoozed request leaves
Needs you, the badge, the Lock Screen card and Siri, and its notification goes. A row, "Snoozed · 1", appears under
the cards; it opens the list of snoozed requests, each with when it comes back ("until 17:00") and Wake now, which
brings it back at once. When the time comes the request returns to Waiting and a quiet notification, "Back: Push
fix-rounding?", says so: no sound, it does not light the screen, and it waits with your notifications. Snoozing is
this phone's: another phone, the iPad or a Mac does not see it. It never extends the 24 hours, and an answer from
another device clears it. When everything left is snoozed, the line says "Nothing needs you · 2 snoozed", and Siri
says how many are snoozed and when the next is back.

**Working** lists the windows on your Macs that are working or that wait, working first, and last those whose agent
exited ("agent exited 10:21 (status 0)"): start one again at its Mac with `bosun refresh <window>`. A row has the window's
name, the Mac and what it is doing ("Work · running the tests"), and on the right how long. A window the Mac says
waits reads one of three ways (a fourth when iCloud cannot be read, below):

- "waits on you" (amber), when you have a request from that window that is not answered. Tap the row to go to its
  card, which unfolds if it is folded;
- "waits on you · snoozed", when all of its requests are snoozed. Tap the row for the Snoozed list;
- "waits at the Mac", when you have no request from it (you just answered, or it asked a question that never became a
  request). Tap the row for the Mac's page.

A working row also opens its Mac's page. Windows that are idle are counted in a footer ("2 idle"). A Mac that has not
reported for 15 minutes shows its rows dimmed with "as of 14:02" ("as of yesterday 17:42" when the report is from
yesterday), and its windows are not counted in the headline's "working". A Mac that has not reported for 24 hours is
left out altogether. The section is not shown when no Mac reports what its windows do, or when no window works or
waits.

When iCloud cannot be read, the phone cannot tell what a waiting window waits on, so those rows read "Lab · waiting"
(tap for the Mac's page) rather than "waits at the Mac", the Needs you line shows "Couldn't reach iCloud. Try
again." instead of "Nothing needs you", and the headline leaves "Nothing needs you" out: "2 working", or "Not up to
date" when nothing else is left to say. Pull down to refresh reloads the requests and the Macs together.

A request leaves Waiting for History when:

- you answer it, in any of the ways, on this phone or on another device signed in to your Apple ID (it comes back
  if the answer [doesn't reach the window](#setting-up-the-mac));
- you swipe it away ("dismissed" in History);
- its Mac says it is no longer needed, for example because you answered it at the Mac ("closed on Home");
- it is older than 24 hours ("expired").

History also reads the older requests from iCloud itself, so a request that left Waiting while the app was closed
still gets an entry, with its text: "not answered here" when the phone saw no answer to it (you may have answered it
at the Mac, or it expired). It reads what is new each time it opens or you pull down, and **Show older** at the end of
the list reads further back, a page at a time, a year at most.

The badge, the Lock Screen card and Siri's "What does bosun need" all count the same requests. Answering a request
anywhere also clears its notifications, at the Mac too ([the Lock Screen card](#the-lock-screen-card) says when). If
iCloud cannot be reached, Waiting says "Couldn't reach iCloud. Try again." rather than "Nothing waiting".

### Macs

A Mac's page shows what it last reported: running or stopped, its schedule (days, start time, awake until, start
at login), its agents with their versions (and a warning when windows run an older one), and bosun's version. The
controls each send one command to that Mac, after a sheet that names the command and Face ID:

| Control | What the Mac would run |
|---|---|
| Schedule's Edit, or Start at login | `bosun settings set KEY=VALUE... --json` |
| Restart idle windows on the new version | `bosun refresh` |
| Update to the new version | `bosun update --yes` |
| Start bosun | `bosun morning --now --background` |
| Stop bosun for today | `bosun quit --let-finish` or `--stop-now` |
| Tell a window | `bosun send --no-item WINDOW -`, the text on its standard input |

The sheet then follows the command: Sent, Running, Done, or the failure in one line, and "Waiting for Home to wake"
while that Mac sleeps. A message to a busy window ends as "Delivered, it takes it when its turn ends": it is in the
window's queue, and nothing more waits on the agent. An update, and a stop that lets windows finish, take longer
than the sheet waits: the Mac only starts them, the sheet says "update started" or "stop started", and the Mac's
page shows the rest. A command the Mac sees more than an hour after you sent it expires and never runs. The relay
runs each one for real; its test command (`serve-commands --dry-run`) only marks them done with "would run: bosun
...". A field the Mac has not reported shows as "—", and its control does nothing.

Schedule shows what the Mac last reported: an on day teal, an off day an outline, then Starts at and Awake until.
The page always shows the Mac's own values, never a change you have not sent or that the Mac has not reported back
yet. To change them, press **Edit** in the section's heading. The editor has the seven days, which you press to turn
on or off (at least one stays on; on a small iPhone such as the SE they sit in two rows, so that each is a full-size
button), and the two times. **Review** stays off until something differs from what the Mac reported. It opens the
command sheet, which names only what you changed ("Home will change its schedule: days Mon–Sat, starts at 09:05.")
and sends it with Face ID. Back returns to the editor; Close closes both. While a change to the wake needs the
Mac's password, Days and Starts at keep their values with a lock beside them, on the page and in the editor, and the
note under them says what to do; Awake until can still change. Run `bosun settings allow-wake` once in Terminal on
the Mac ([the wake without a password](commands.md#the-wake-without-a-password)), and its next report unlocks all
three. If the Mac refuses a change anyway (its report was older than its settings), the sheet says why in bosun's
words, such as "Failed: moving the Mac's wake needs your password: run this in Terminal, or once there: bosun
settings allow-wake". Start at login stays a switch on the page.

"Tell a window…" is on the page of a Mac that reported windows, and in the menu of a working row in Waiting (press
and hold, "Tell this window…"). Its sheet has a picker of the Mac's windows, a field you can type or dictate into,
and a count that turns red past 2,000 characters. A message that is over 2,000 characters or starts with `/` (which
an agent would run as its own command) is refused with the reason under the field, and the button stays off until
the message is allowed; one that starts with `!` or `#` the Mac refuses, and the sheet shows its reason ([A message
from the phone](#setting-up-the-mac)). Send with Face ID, and the sheet follows the command as above. While the
message is sent, the window and the text are locked.

**Forget a Mac you no longer use.** Any Mac can be forgotten: swipe its row left and tap Forget, or tap Forget This
Mac at the bottom of its page, below the stop buttons, then confirm. It leaves the list, and its record leaves
iCloud. It stays away until it reports or sends a request again, even after the app restarts. A green Mac is
reporting, so it comes back within 5 minutes, and the confirmation says so: to keep a Mac away for good, turn its
relay off on that Mac (`bosun phone relay off`).

### Settings

- **Lock-screen card:** Show the card (whether there is a card at all; [below](#the-lock-screen-card)); Quiet
  notifications while it shows (card mode, below); Start it each morning, which opens Shortcuts so that you can add
  an automation that runs "Show bosun card" (an app cannot start the card by itself in the background).
- **Permissions:** Notifications, and Microphone and speech, each with its state and a way to allow it.
- **Siri:** "Approve by voice needs Face ID", on by default. It changes nothing now: every answer needs the phone
  unlocked, so voice approval behaves as a plain approve.
- **Appearance:** System, Light or Dark for the app's own screens. System, the default, follows the phone's setting.
  The Lock Screen card and notifications always follow the phone.
- **About:** the version and build number.

For debugging, tapping Version seven times within 3 seconds shows a fourth tab, Diagnostics, with the screens the
app was first tested with; seven more taps hide it again.

**Send diagnostics.** At the bottom of Diagnostics' Status page, Send diagnostics sends the app's state to your
bosun orchestrator so it can tell what is happening: iCloud's account, the answers still in the outbox and whether a
save of each is in flight, the Retry outbox caption, the last failed save and its CloudKit code, the Macs, the app's
version and build, iOS's, and the log's last 200 lines (never an answer's words). It goes as a command to the Mac
that reported last, whose relay takes it ("Waiting for the Mac…", then "Delivered: <Mac> handed them to its
orchestrator."); the orchestrator gets it as a `phone-diagnostics` event and reads the file it names. When it can't
get there (the save to iCloud fails, no Mac takes diagnostics yet, or the Mac doesn't take it within two minutes),
the button says why and offers Share diagnostics… and Copy diagnostics, so you can still get them out another way.

## Compose

Compose sends bosun new work in your own words, typed or said: a task, a question, someone to reach out to, a note.
bosun files it in the ledger as yours, and the orchestrator works out what it is and hands it on. Whatever goes
outward still comes back to you: a message to someone, a merge or a push is a Needs-you card with its own Approve.

**Where it is.** A round button with a pencil, floating in the bottom right corner of Waiting, History and Macs:
above the tab bar on an iPhone and in a narrow iPad window, and above the bottom edge on a full-width iPad, whose tabs
are at the top. It is a button of its own, never one of the tabs, and a list scrolls its last row clear of it. It
goes while you scroll down a list, so it never sits over a row you are reading, and comes back as soon as the list
stops or you scroll back up. A
page you open from a list (a request, an item) has none. It shows only when a Mac takes compose: one whose bosun and
relay are new enough, which the Mac says in its report. Tapping it opens the sheet and leaves you on the tab you were
on. VoiceOver calls it "Compose".

**The sheet.**

- **To:** the Mac that reported most recently, with how long ago ("reported 2m ago"), teal when that is within 15
  minutes and amber when older. With several Macs it is a menu; with one it is a label.
- **What is it?** bosun decides (the default), Task, Question, Reach out or Note. A hint only says what you mean;
  the orchestrator still decides, and the line under the chips says what each one leads to.
- **Details, optional:** the Project and the Window, from what that Mac reported. "bosun picks" leaves them to the
  orchestrator.
- **The composer,** at the foot of the sheet, right above the keyboard: the text, up to 2,000 characters, the mic and
  Send. A text that starts with `/`, `!` or `#` (an agent would take it as one of its own commands) is refused under
  it, and Send stays off.
- **Send,** the round arrow, after Face ID. The sheet closes at once and a note at the top says "Sent to Home · bosun
  files it as a task". With no network it says "Saved on this phone": the phone keeps it and sends it when the
  network is back.

**The composer** is the same in the sheet and on an item's page: a card whose field takes its whole width and grows
as you type, to eight lines, then scrolls inside itself (fewer lines at the largest text sizes, so the page above it
stays in sight). Under the text, the mic adds what you say to what is there (tap it again to stop) and Send sends it.
A count ("1,650 / 2,000") shows once the text nears the limit.

**Photos.** + at the left end of the tool row adds a photo from your library or the camera, up to four, when the
Mac's bosun and relay take them (otherwise there is no +). Each photo goes scaled to 2048 pixels and without its
metadata (no location, no camera details), never the original. They wait as thumbnails above the text; the x on one
removes it. The words are still needed: photos go with a message, not instead of one. The phone keeps them with the
message until it is filed, so a message waiting for the network, edited or sent again keeps its photos. On the Mac
the orchestrator sees them when it routes the item, a Claude Code or Codex window it hands the item to gets a copy
(never an agy window), and bosun deletes them 14 days after the item ends. iCloud's copy goes as soon as the Mac has
them.

**When it lands.** The Mac reads it the next time it reads iCloud. Within an hour of sending it is filed as a task
you sent and accepted, as a phone Approve is. Later than that it is filed proposed, and waits for your Approve
like any proposal. After 24 hours it is not sent at all.

**From you,** on Waiting between Needs you and Working, lists what you sent. First the composes still on their way:

| Row | Pill |
|---|---|
| "waiting for network": kept on this phone | grey, offline |
| "filing": the Mac reported in the last 15 minutes, so it files it soon, or it is filing it now | grey |
| "queued · Lab last reported 20 min ago": the Mac has not reported for a while (asleep or offline) | grey |
| "not filed: ..." or "not sent after 24 h" | amber |

Then the items themselves, open ones and those closed in the last day, each with its Mac, the window it is with and
what it is doing under its title ("Home · with api · delegated"). The pill is teal while a window works on it
("working"), navy for a reply you have not read ("1 reply"), amber when something in it waits on you ("waits on
you"), grey otherwise. It stays on one line: beside the title when it fits in what the title leaves, else under it,
so it never takes the title's room.

A compose the Mac has not taken yet can be cancelled: swipe its row left, or open it and tap **Cancel it**. If the
Mac took it in the meantime, the cancel loses and says "Too late to cancel: the Mac took it." Its page also has
**Edit**, which opens the sheet with its words and takes the old one back as it sends the new one, and, once it ended
without an item, **Send again**.

**An item's page** shows a pill and where it stands ("Home · accepted · with api · filed 25m ago", and what the
window is doing), **What it started** (a pull request, a message waiting on your Approve; tap one with a link to
open it), and the **thread**: the orchestrator's lines on the left, yours on the right. The composer at the bottom
sends a note on the item, after Face ID; it shows in the thread, faded, with where it stands ("sending", then
"sent"), until the Mac lists it in the thread, so it never disappears in between. **A reply is a note, never an
approval**, whatever it says: what waits on you comes as a Needs-you card.

After a send the app reads the Macs again a few times over the next minute or two, so that the row moves on without
a pull to refresh. While an item's page is open, it also reads its Mac on its own: every 5 seconds while a reply of
yours is on its way, every 10 for five minutes after the item last changed, then every 30. bosun's answers, your
reply's progress and the pill show without leaving the page.

### Compose by voice

Say **"Tell bosun"** (or "New task for bosun", "Send bosun a task"), and Siri asks "What should bosun do?". Say it,
and bosun sends your words as the sheet's Send does: to the Mac that reported most recently of those that take
compose, after Face ID, filed as a task you sent and accepted. Siri then says "Sent to Home. bosun files it as a
task.", or "Saved on this phone" when there is no network, and it shows in From you like any compose. The same
action is in Spotlight and Shortcuts as **New for bosun**, where you type the words instead.

Siri asks for the words after the phrase: an App Shortcut's phrase can't carry free text, so "Tell bosun to fix the
export" in one breath does not send "fix the export". Say "Tell bosun", then the task.

It needs the phone unlocked, as "Answer in bosun" does, and Face ID every time on top, as the sheet does, since bosun
files what it sends as accepted. If Face ID can't ask from Siri, bosun opens to ask there; where it can't open
either, nothing is sent and Siri says to send it from compose. It sends nothing, and says why, when the words are
empty, over 2,000 characters or start with `/`, `!` or `#`, when none of your Macs takes compose yet ("Update bosun
on the Mac"), or when iCloud doesn't answer.

## The Lock Screen card

The card is a Live Activity: it stays on the Lock Screen and in the Dynamic Island and shows the newest request
still waiting, with Approve and Deny (or the recommended answer and Choose) and a Voice button, or "Needs you at the
Mac" for one of the agent's own dialogs or a request whose answer didn't reach its window. For a long command it says
"Review command" and has no buttons: tapping it opens the command's page in bosun. When you answer the request it
shows, the card says so and, with more waiting, offers Next. On a locked phone its buttons ask for Face
ID first.

If you tap a button on a request that was already taken care of, at the Mac for example, before the card caught up,
the card says so: "Already handled at the Mac" (or "Already dismissed on this phone", "Expired: no longer waiting"),
with Next when more wait. For a proposal or a decision it says how it was settled and when: "Approved at the Mac,
09:24", "Rejected on another device, 09:24" or "Answered at the Mac, 09:21: 6b", and History shows the same line
under it for a day. So it does for a Claude Code window's own permission or question: "Allowed at the Mac, 09:24",
"Denied at the Mac, 09:24" or "Answered at the Mac, 09:21: Banana" (Codex and agy windows still say only where). Nothing is sent. If your answer had already gone when the Mac closed the request, bosun does
not use it: the card turns from "Answered" to "Already handled at the Mac", and History says under your answer that
it was not used. iOS keeps a card for 8 hours, and up to 4 more on the Lock Screen, then ends it.

**Show the card** in Settings decides whether there is a card at all. On (the default), a card starts by itself when
you open bosun and a request is waiting that no card has shown yet, or when one arrives while bosun is open. Swiping
the card away means "not now": it comes back with the next new request, not for the ones it already showed. Off, no
card starts, also not from Siri or Shortcuts. Turning it on starts a card at once, idle when nothing waits; an idle
card is what lets a new request show on the Lock Screen while bosun is closed, since iOS lets an app start a card
only while it is open (or from Siri and Shortcuts). If iOS has Live Activities off for bosun, Settings says so.

The card changes only when iOS lets the app run: when you open it, answer a notification, or when a quiet push
from iCloud wakes it. A quiet push comes with each new request, and another whenever one of your Macs closes a
request, for example because you answered it at the Mac. Then bosun takes that request off the card (which moves to
the next one waiting, or goes idle) and clears its notification, without you opening the app.

The card follows Waiting: a request the app no longer shows leaves the card, which moves to the newest request still
waiting, or says "Nothing needs you" when none is (it stays, so that the next request can reach it while bosun is
closed). A request you answered stays on the card as answered for a minute, then the card moves on.

These quiet pushes are iOS's to deliver when it chooses. On a charged phone you are using, it is usually a matter of
seconds; in Low Power Mode or on a low battery it can be much later, and several close together may come as one.
iOS never wakes an app you swiped closed. So the card can lag behind the Mac. It catches up the next time bosun runs:
when you open it or answer a notification, and often sooner, with the next request's quiet push.

**Card mode** ("Quiet notifications while it shows", off by default): while the card shows, an ordinary request
does not alert twice. Either the card alerts and the notification arrives quietly in Notification Center, or the
notification alerts and the card stays silent. When the phone cannot tell which happened in time, both alert:
card mode may give you two alerts, but never none. A time-sensitive request always alerts as usual, card or not,
so that it is read on AirPods and passes a Focus.

**A request that comes late** (more than 10 minutes after it was sent, because the relay just started or the Mac
slept) arrives quietly: no sound or banner, but in Notification Center and Waiting with its own text and buttons, and
on the card without an alert. A backlog of old requests never makes a burst of alerts. The plain "bosun needs you"
alerts only when the phone could not fetch what a notification was about; one with nothing new behind it arrives
quietly.

## Siri and AirPods

With Announce Notifications on (iOS Settings, Notifications) and AirPods in, Siri reads a new request aloud while
the phone stays in your pocket. You can also say:

| Phrase | What happens |
|---|---|
| "What does bosun need" | Siri reads the newest waiting request |
| "Answer in bosun" (or "Respond in bosun", "Give bosun an answer") | Siri asks what to tell bosun, and sends what you say as the answer to the newest request |
| "Approve in bosun" | Approves the newest request |
| "Securely approve in bosun" | The same as "Approve in bosun", which also needs the phone unlocked |
| "Show bosun card" | Starts the Lock Screen card |
| "Tell bosun" (or "New task for bosun", "Send bosun a task") | Siri asks what bosun should do, then sends it as new work after Face ID ([Compose by voice](#compose-by-voice)) |

When iCloud can't be reached and the phone has nothing saved to read, "What does bosun need" says "There was a
problem getting bosun's latest activity" instead of saying nothing waits. "Approve in bosun" and "Answer in bosun"
then do nothing and say so ("There was a problem getting bosun's latest activity, so nothing was approved", "..., so
your answer wasn't sent"), rather than acting on a guess.

"Approve in bosun" and "Answer in bosun" need the phone unlocked: iOS asks for Face ID or the passcode before they
run, and so does a message sent with "Send a message to bosun" or a Reply to an announced request. When the newest
request is one of the agent's own dialogs, or one whose answer didn't reach its window, both say it needs you at
the Mac and record nothing, a message reply fails and records nothing, Siri announces it without offering a Reply,
and "What does bosun need" adds "It needs you at the Mac."

A spoken answer in the app ("Answer by voice" on a notification, or the microphone button) listens at once and
shows what it heard. On a choice it ticks the option it understood ("option two", "the second one", "the
recommended one"); "Send what I said" sends your words instead.

## The relay

The relay is `BosunRelay`, a small signed Mac helper in `phone/Relay/`. It carries requests, answers and commands
between iCloud and bosun, and runs only bosun's own commands. `bosun phone relay on` places it and runs it as a
launchd job, and `bosun phone relay off` is its only off switch ([Setting up the Mac](#setting-up-the-mac)). `bosun
phone relay status` says how it is: the job, its switch in Login Items, and the relay's own status (below). `bosun
doctor` has a line for it: not installed, off, or running with its last good poll and last error, and a warning for
a job that is loaded but not running. Design: [design/phone-relay.md](design/phone-relay.md).

It needs the Developer ID build, signed in to the same iCloud account as the phone. The unsigned `phone/build.sh
mac` build only shows that it compiles. The Developer ID export is manual: set `BOSUN_RELAY_PROFILE` to the name of
a Developer ID provisioning profile for the relay's bundle id, then run `phone/build.sh relay`. The build prints the
variable's name, never a value, and leaves `phone/.build/export-relay/BosunRelay.app`.

```sh
R=phone/.build/export-relay/BosunRelay.app/Contents/MacOS/BosunRelay
$R run --bosun /path/to/bosun [--state DIR] [--deployment NAME] [--label JOB-LABEL]   # the loop launchd keeps running
$R status --json [--state DIR]                                # whether it runs, its health and last poll
```

- **`run`** never exits on purpose. A setup problem is logged once and tried again every 10 seconds, and `status`
  shows it as `misconfigured`. That includes its arguments: a flag it doesn't know is ignored with one log line,
  and a missing or unusable `--bosun`, or a known flag without a value, is `misconfigured`. A second copy started
  by hand says "the relay is already running (pid N)" and exits 0.
- **`status --json`** always exits 0 and prints `contract` and `running`, plus `health` (`ok`, `noAccount`,
  `offline`, `throttled`, `bosunTooOld`, `reportFailed`, `storeFailed` (iCloud refused a write) or
  `misconfigured`), `lastGoodPoll` (the last pass with no store error), `lastError`,
  `pausedUntil`, `openAsks` and `build` once the relay has written them. A relay run with `--label` (the launchd
  job's) records the label too, and `status --json` then adds `loginItem`, the job's switch in System Settings >
  General > Login Items, read when you ask, so it is right while the relay is stopped: `on`, `off`, `not
  registered` or `not found`. Without a label it leaves `loginItem` out.
- **The state folder** of the launchd job is `relay` in bosun's state folder (`~/.local/state/bosun/relay`), private
  to you. A relay run by hand without `--state` uses `~/Library/Application Support/BosunRelay`.
- **Its log** is `relay.launchd.out` in bosun's log folder. Every line starts with its time (UTC).
  - **Commands:** for each command, one line when it was claimed (with when the phone sent it, and how many seconds
    that took) and one when it finished (its result, and how long bosun took), and one more if its outcome reached
    iCloud late. A command that expired or was refused gets one line. When a sheet sat at "Sent" for minutes, a long
    claim time means the Mac was slow to pick it up. A short one means the phone saw the answer late.
  - **How iCloud and bosun answer it:** a line each time its health changes (`health offline (was ok for 3600 s):
    saving an ask: no network; trying again after 5, 10, 20, 40, then every 60 s`, then `health ok (was offline for
    74 s)` when iCloud answers again), one for each time iCloud asks it to wait (`iCloud asked to wait 30 s: nothing
    runs until ...`), and any other error (iCloud refusing a write, `bosun phone report` failing) once, until a poll
    goes through with no error. A healthy relay writes nothing about its polls.
  - The lines carry ids, actions, times, results and the relay's own reasons, never a message's text or a record's
    contents.

### The old stand-in commands

The relay keeps the stand-in's test commands, which play a Mac for the phone: they send requests, report a canned
Mac status and answer commands without running them.

```sh
$R status                                                     # the container, environment and account
$R send --deployment home --variant timeSensitive --title "Deploy?" --body "PR 12 is green" --window ci
$R send --deployment home --variant active --title "Which base?" --body "Branch from?" --option main --option release
$R watch --deployment home --timeout 120                      # the answers, as they arrive
$R send --deployment home --variant active --title "Push fix-rounding?" --body "PR 12" --window invoice-exporter \
  --effect "Pushes 3 commits and opens a pull request. Nothing is merged."   # the line a card's box shows
$R mac-report --deployment home --scenario outdated           # a Mac status: current, outdated, update, stopped, password
$R mac-report --deployment home --scenario working            # what each window does, for the Working list
$R serve-commands --deployment home --dry-run --timeout 600   # answers the phone's commands with "would run: ..."
```

`--effect TEXT` (at most 300 characters) is a new field on the request record. A request with an effect needs the
`effect` field deployed first: in the CloudKit Console, "Deploy Schema Changes" to Production, as for any new field.
The `working` scenario reports two windows working, one waiting and one idle. `--close <id>,<id>` lists requests as
closed on that Mac, in its Mac record and in its Closes record, whose quiet push takes them off the card; that needs
the `Closes` record type deployed first, as above.

`$R help` lists every command and option. `--deployment` is the Mac's id, the key its records go by (default
`$BOSUN_DEPLOYMENT`, else `default`).
