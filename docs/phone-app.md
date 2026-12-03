# The phone app

bosun's iPhone app is where bosun asks you something while you are away from the Mac, and where you answer. A
request reaches the Lock Screen in about a second, Siri can read it to you on AirPods, and you answer with a
button, from the Lock Screen card, by voice or by typing. The app also lists what is still waiting, what you
answered, and each Mac that runs bosun, with a few controls for it.

It is an early version. bosun's own Mac side does not send requests to the phone yet: today the requests come from
a stand-in Mac, `BosunProbe`, which is part of the app's code ([The stand-in Mac](#the-stand-in-mac)). The app is
not in the App Store either; only its maintainer has it, through TestFlight.

Design: [design/phone.md](design/phone.md). Building it: [The phone app](development.md#the-phone-app) in the
development guide.

## Who can have it

| Who | How |
|---|---|
| Its maintainer | TestFlight, as an internal tester of the publisher's App Store Connect team |
| Anyone else | Not yet: there is no public TestFlight link and no App Store release. You can build it under your own Apple developer account ([A fork's own app](development.md#a-forks-own-app)) |

The app needs iOS 18 or newer, and the iPhone signed in to the same iCloud account as the Mac that sends to it.

## Where your requests go

Requests and answers stay in your own iCloud account: the private CloudKit database of the app's iCloud container,
which only devices signed in to your Apple ID can read. There is no server of bosun's in between, and no push key:
iCloud delivers the notifications itself. Nobody else, the app's publisher included, can read that database.

Several Macs can share one iCloud account (a work laptop and a Mac at home). Each one has a name, which the app
puts on every request, answer and control, so you always know which Mac is asking.

## The tabs

The app has four tabs, shown as icons: Waiting, History, Macs and Settings.

| Tab | What it shows |
|---|---|
| **Waiting** (a tray, with a count badge) | Every request of the last 24 hours that is still open, grouped by Mac, newest first. Each row has the window that asks, its age, the title, and quick buttons |
| **History** (a clock) | What left Waiting in the last 30 days (at most 500 entries), grouped by day, with the answer and how it was given |
| **Macs** (a computer) | One row per Mac that reported or sent a request in the last day, with a dot that is green when it reported in the last 15 minutes |
| **Settings** (a gear) | The Lock Screen card, the permissions, Siri, and the version |

### Waiting

The quick buttons depend on the request:

- **A yes-or-no request:** Approve, Deny, and a round microphone button for a spoken answer.
- **A choice with a recommendation:** a starred button with the recommended answer's own words ("★ Retry in the
  queue"), Choose, and the microphone.
- **A choice without one:** Choose and the microphone.

Tap a row for the whole request: the full text, every option (the recommended one starred), a large microphone
button and a field for a typed answer. Labels never run off a button: a long one is cut short with "…", and the
buttons wrap to a second line at large text sizes.

A request leaves Waiting for History when:

- you answer it, in any of the ways, on this phone or on another device signed in to your Apple ID;
- you swipe it away ("dismissed" in History);
- its Mac says it is no longer needed, for example because you answered it at the Mac ("closed on Home");
- it is older than 24 hours ("expired").

The badge, the Lock Screen card and Siri's "What does bosun need" all count the same requests. Answering a request
anywhere also clears its notifications. If iCloud cannot be reached, Waiting says "Couldn't reach iCloud. Try
again." rather than "Nothing waiting".

### Macs

A Mac's page shows what it last reported: running or stopped, its schedule (days, start time, awake until, start
at login), its agents with their versions (and a warning when windows run an older one), and bosun's version. The
controls each send one command to that Mac, after a sheet that names the command and Face ID:

| Control | What the Mac would run |
|---|---|
| A change to the schedule | `bosun settings set KEY=VALUE... --json` |
| Restart idle windows on the new version | `bosun refresh` |
| Update to the new version | `bosun update --yes` |
| Start bosun | `bosun morning --now --background` |
| Stop bosun for today | `bosun quit --let-finish` or `--stop-now` |

The sheet then follows the command: Sent, Running, Done, or the failure in one line, and "Waiting for Home to wake"
while that Mac sleeps. A command the Mac sees more than an hour after you sent it expires and never runs. Today
only the stand-in Mac answers these commands, and it runs nothing: it marks each one done with "would run: bosun
...". A field the Mac has not reported shows as "—", and its control is greyed.

### Settings

- **Lock-screen card:** Show the card (starts or ends it); Quiet notifications while it shows (card mode, below);
  Start it each morning, which opens Shortcuts so that you can add an automation that runs "Show bosun card" (an
  app cannot start the card by itself in the background).
- **Permissions:** Notifications, and Microphone and speech, each with its state and a way to allow it.
- **Siri:** "Approve by voice needs Face ID", on by default.
- **About:** the version and build number.

For debugging, tapping Version seven times shows a fifth tab, Diagnostics, with the screens the app was first
tested with; seven more taps hide it again.

## The Lock Screen card

The card is a Live Activity: it stays on the Lock Screen and in the Dynamic Island and shows the newest request
still waiting, with Approve and Deny (or the recommended answer and Choose) and a Voice button. When you answer the
request it shows, the card says so and, with more waiting, offers Next. On a locked phone its buttons ask for Face
ID. iOS keeps a card for 8 hours, and up to 4 more on the Lock Screen, then ends it; start it again from Settings or with Siri.

The card changes only when iOS lets the app run: when you open it, answer a notification, or when a quiet push
from iCloud wakes it. iOS rations those wake-ups and never wakes an app you swiped closed, so the card can lag
behind a notification.

**Card mode** ("Quiet notifications while it shows", off by default): while the card shows, an ordinary request
does not alert twice. Either the card alerts and the notification arrives quietly in Notification Center, or the
notification alerts and the card stays silent. When the phone cannot tell which happened in time, both alert:
card mode may give you two alerts, but never none. A time-sensitive request always alerts as usual, card or not,
so that it is read on AirPods and passes a Focus.

## Siri and AirPods

With Announce Notifications on (iOS Settings, Notifications) and AirPods in, Siri reads a new request aloud while
the phone stays in your pocket. You can also say:

| Phrase | What happens |
|---|---|
| "What does bosun need" | Siri reads the newest waiting request |
| "Answer in bosun" (or "Respond in bosun", "Give bosun an answer") | Siri asks what to tell bosun, and sends what you say as the answer to the newest request |
| "Approve in bosun" | Approves the newest request |
| "Securely approve in bosun" | The same, after Face ID or the passcode |
| "Show bosun card" | Starts the Lock Screen card |

With "Approve by voice needs Face ID" on (the default) and the phone locked, "Approve in bosun" records nothing and
tells you to say "Securely approve in bosun", and "Answer in bosun" asks you to unlock first. Turn the setting off
to answer and approve from a locked phone by voice alone.

A spoken answer in the app ("Answer by voice" on a notification, or the microphone button) listens at once and
shows what it heard. On a choice it ticks the option it understood ("option two", "the second one", "the
recommended one"); "Send what I said" sends your words instead.

## The stand-in Mac

Until bosun's Mac side is built, `BosunProbe` plays a Mac: a small Mac app with a command line, in `phone/Probe/`.
It sends requests, reports a canned Mac status, and answers the phone's commands without running them. It needs
the Developer ID build (`phone/build.sh probe-signed`, the maintainer's signing), signed in to the same iCloud
account as the phone; the unsigned `phone/build.sh mac` build only shows that it compiles.

```sh
P=phone/.build/export-probe/BosunProbe.app/Contents/MacOS/BosunProbe
$P status                                                     # the container, environment and account
$P send --deployment home --variant timeSensitive --title "Deploy?" --body "PR 12 is green" --window ci
$P send --deployment home --variant active --title "Which base?" --body "Branch from?" --option main --option release
$P watch --deployment home --timeout 120                      # the answers, as they arrive
$P mac-report --deployment home --scenario outdated           # a Mac status: current, outdated, update, stopped, password
$P serve-commands --deployment home --dry-run --timeout 600   # answers the phone's commands with "would run: ..."
```

`$P help` lists every command and option. `--deployment` is the Mac's name (default `$BOSUN_DEPLOYMENT`, else
`default`).
