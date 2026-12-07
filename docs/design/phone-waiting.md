# Design note: the phone's Waiting screen, as a to-do list

The phone app's Waiting tab lists what bosun needs from you. It was a plain list, a section per Mac, each row a
window's name, its age, the request's title and the answer buttons. This note turns it into a to-do list: what needs
you on top, one card per request that says what answering will do, and below it what each agent is doing right now.

Status: built (plan: [the Waiting screen's plan](../plans/phone-waiting.md)). The look (option B2) and approach 1
below were chosen in conversation on 2026-12-03. The app itself is described in [the phone app's design note](phone.md); this changes its Waiting tab and adds two fields
to what a Mac sends, one of them a new field in iCloud.

## Why

- **One look should say what to do next.** A title alone often does not say what an answer sets off; you open the
  request to find out, or answer without knowing. A card that says "pushes 3 commits and opens a pull request,
  nothing is merged" can be answered from the list.
- **What waits on you, and what does not.** A request is usually an agent stopped mid-task. Seeing the agents still
  at work beside the ones waiting tells you whether anything is held up, and by you.
- **Later, not never.** Some requests can wait an hour. Today the only way to set one aside is to dismiss it, which
  loses it.

Two patterns from elsewhere shaped it, both from to-do panels that people already read at a glance: a panel that
gives each item a bold title, a two-line summary, its main action as a button and small round buttons to snooze or
do more, with the rest folded under "Show N more"; and an agent app that keeps what needs you apart from the work in
progress, and whose approval cards spell out exactly what will happen, where and to whom.

## Goals

1. **A card per request**, with the Mac and window that asked, the age, a bold title, a "what happens" line, the
   answer as the main button and the other ways to answer one tap away.
2. **Working**: each window that is working or waits on you, across your Macs, with what it is doing and for how
   long.
3. **Snooze**: hide a request until a time you pick, everywhere the phone shows what waits, and bring it back then.
4. **Roomier and calmer** than the list it replaces, in bosun's own colours (the console's), light and dark.

## Not goals

- **bosun's Mac side.** It still does not send. The stand-in Mac sends the new fields, and the Mac side fills the
  same ones when it is built (approach 2, below, set aside for its own design).
- **Urgency.** No order or grouping by how urgent a request is: bosun does not say so yet.
- **The Lock Screen card, notifications and History** keep their look. Only snooze reaches them (a snoozed request
  is not "waiting" anywhere, and its re-delivered push stays off the card and arrives quietly: passive, no sound).
- **Snooze across devices.** It is this phone's: a Mac, another phone or the iPad does not see it.

## Must not happen

- **A false all-clear.** What needs you now is never hidden: the fold always says how many it folds, and wherever the
  phone says that nothing needs you (the Waiting headline, Siri), it adds how many are snoozed. The badge and the
  Lock Screen card count only what needs you now: a snoozed request was set aside on purpose (my call).
- **Answering by accident.** The main button is the answer that the request recommends, or Approve. Deny, Dismiss
  and anything that cannot be taken back stay a separate, deliberate tap, as today.
- **Older data breaking the screen.** A request with no "what happens" line, or a Mac that reports no activity,
  still shows; the screen falls back, it never blanks.

## Approaches

1. **The phone and the stand-in first** (chosen). A request gets an optional "what happens" field, and each Mac's
   status gets each window's state and a short line of what it is doing. Snooze is kept on the phone. The stand-in
   Mac sends both fields; bosun's Mac side fills them when it is built. Ships on TestFlight by itself.
2. **Together with bosun's Mac side.** bosun would write requests from its approvals, and its windows' states, to
   iCloud now, so that everything is real from the first day. Much larger: it is the Mac side's own project, with
   its own questions (approvals and their quotes, signing, iCloud from a command line). Set aside for its own design.
3. **The phone only, from what exists.** "What happens" from the body's first line, and Working from the window
   names a Mac already reports. Smallest, but Working could not say what an agent is doing, which is half the point.

Approach 1 gets the whole screen onto the phone soonest without waiting for the Mac side, and the two fields it adds
are the ones the Mac side will fill.

## The screen

```
Waiting
4 need you · 3 working

Needs you                                   (4)
┃ work · invoice-exporter               4 min
┃ Push fix-rounding and open a pull request?
┃ ┌ → Pushes 3 commits to fix-rounding and opens
┃ │   a pull request against main. Nothing is merged.
┃ [ Approve ]  Deny                    (◷) (⋯)
┃ work · billing-sync                  12 min
┃ Which way to backfill old invoices?
┃ ┌ → Recommended: by month, which keeps the
┃ │   nightly export under its 10-minute limit.
┃ [ ★ By month ]  Choose…              (◷) (⋯)
             Show 2 more ⌄
Snoozed · 1                                   ›

Working                                     (3)
billing-sync       work · running the tests   2 min
docs-site          home · writing the guide  18 min
invoice-exporter   work · waits on you        4 min
```

The approved mockup is `waiting-b2-roomier.html` in the brainstorming session's folder (git-ignored); this sketch and
the values below are what carries over.

### The headline

The large title stays "Waiting", with no count line under it (dropped in task:2026-12-05/110np1: the sections'
chips already count, and it read as noise). When no request waits, the list's first line says "Nothing needs you"
(with "· 1 snoozed", from `WaitingCount`), or the cloud-down sentence when the requests could not be read, as
"nothing" may be untrue.

### Needs you

- **Order:** newest first, as the Lock Screen card picks. Macs are no longer sections: each card names its Mac.
- **The fold:** the first two cards show, as in the approved mockup, so that Working stays in sight; the rest are
  under "Show N more", which unfolds them in place (and "Show fewer" folds them back). With three, all three show: a
  fold never hides just one.
- **A card**, top to bottom:
  - the Mac's name and the window's ("work · invoice-exporter"), and the age on the right;
  - the title, bold, as many lines as it needs;
  - the "what happens" box: the request's `effect` if it has one; for a choice with a recommended option and no
    effect, "Recommended: <option>"; otherwise the body's first two lines; nothing if the body is empty;
  - the actions: the main button, a second answer as plain text, then snooze and more as round buttons at the end.

  | Request | Main button | Second |
  |---|---|---|
  | Approval | Approve | Deny |
  | Choice with a recommended option | ★ and the option's words | Choose… |
  | Choice without one | Choose… | (none) |

  Approving, choosing and denying send the answer exactly as the buttons do today (the same `via` values).

- **Tapping the card** (not a button) opens the request's page, unchanged: every option, voice and a typed answer.
- **Other… (a proposal only):** a third pill after Approve and Reject; it opens the request's page with the Other…
  box open and its field focused.
- **More (⋯):** Open, Answer by voice, Snooze (the same choices as the round button), Dismiss. Dismiss keeps its
  swipe too, on its own red (`Palette.destructiveFill`): the app's navy tint is near-white in dark mode, which left
  the swipe's white word unreadable.
- **Snoozed · N:** a row under the cards when any are snoozed; it opens the snoozed requests, each with "until
  17:00" and Wake now.
- **Empty:** when snoozed requests or Working rows show, Needs you reads "Nothing needs you" (with "· N snoozed"
  when some are snoozed) and the last answer's time under it. With nothing at all, no cards, no snoozed requests
  and no Working rows, the screen is "Nothing waiting" with the last answer's time, as before. The iCloud-failure
  view never says "Nothing waiting": that would be a false all-clear. Nor does the list: when the requests could not
  be read and none is on screen, the Needs you line is "Couldn't reach iCloud. Try again." (not "Nothing needs
  you"), and the cloud-down line above the cards appears only when there are cards.
- **Siri's read** follows the same rule: when CloudKit did not answer in time (an error or a timeout) and the phone has
  no request of its own to read, Siri says "There was a problem getting bosun's latest activity. Try again in a
  moment." (with snoozed ones: "There was a problem getting bosun's latest activity. 2 snoozed, the next back at
  17:00."), never "bosun has nothing for you." or "Nothing new." A cached request is still read.
  "Approve in bosun" and "Answer in bosun" follow it: with no request known and no answer from CloudKit they record
  nothing and say "There was a problem getting bosun's latest activity, so nothing was approved. Try again in a
  moment." or "..., so your answer wasn't sent. Try again in a moment." (`VoiceAct.refusal`); a known request is
  acted on as before, and only an answered fetch with nothing open acts on no open ask.

### Snooze

- **Choices:** In an hour, This evening (18:00), Tomorrow morning (09:00), in the phone's time zone; a time already
  past moves to the next day.
- **Only choices that end before the request expires** (24 hours after it was sent) are offered; when none does,
  the menu shows "Expires at 14:32", disabled. So a snooze always ends while the request can still be answered (my
  call).
- **A layer over Waiting, not part of `WaitingRule`** (my call). A snoozed request is still waiting: `WaitingRule`
  is unchanged, and a separate pure step (`Snoozes`) takes the snoozed ones out of what is shown and counted:
  - the Waiting list and its counts (they go to Snoozed · N, never to "need you"), and the tab badge;
  - which request the Lock Screen card shows, and Next on it;
  - which request Siri reads ("What does bosun need") and which "Approve in bosun" and "Answer in bosun" act on:
    the newest one not snoozed.

  It never decides whether a request can be answered: a button on a notification or on a card that still shows a
  snoozed request answers it, and the card's staleness check is unchanged.

- **When everything left is snoozed:** the headline says "Nothing needs you · 2 snoozed"; Siri's read says "Nothing
  new. 2 snoozed, the next back at 17:00."; "Approve in bosun" says "Nothing to approve. 2 snoozed." and approves
  nothing; the badge shows none, and the card goes idle, as when nothing waits.
- **Snoozing** removes the request's notification if it is still showing.
- **Where it lives:** in the app group (the extensions read it), keyed by the request's id; written atomically like
  the other app-group files; an entry for a request no longer waiting is dropped on the next read.
- **When it ends:** the request is back in Waiting and the badge, and a quiet local notification says so ("Back:
  <title>", passive, no sound). It is scheduled when the request is snoozed, under the request's id, and removed
  whenever the phone learns the request is finished: at every refresh, in the notification service on any push, at
  a silent wake. If the phone did not run in between, it can still appear for a request answered elsewhere;
  opening it then shows the request in History, as a finished request's notification does today (accepted). The
  card catches up the next time the app runs, like every change to it ("Only the app changes the card", in [the
  phone's design note](phone.md)); opening the notice runs the app. Wake now does all of this at once, without the
  notice.
- **What it never does:** extend a request's 24 hours, tell the Mac, or stop an answer from elsewhere: an answer on
  another device or a Mac closing the request clears the snooze and its notice.
- **Order of a snooze, so the card never waits on a notification call:** the entry is written (`Snoozes.set`,
  which refuses an end not after now or not before the request expires: `SnoozeRule.valid`), the list is worked out
  again, the card is refreshed, and only then the delivered notifications are removed and the Back notice scheduled
  (`Snoozes.announce`). Wake now is the same: `clear`, recompute, refresh, then `withdraw`. The end is worked out
  when the menu item is tapped, not when the menu was drawn, and the list works itself out again when the earliest
  snooze ends while the app is open. The demo build schedules no notices. Siri counts and times the snoozes of the
  requests the phone knows (`SnoozeRule.running`), the same ones the list's Snoozed row counts.

### Working

- **Where it comes from:** each Mac's status gains `activity`, one entry per window (below). The section lists, across
  your Macs, the windows that are working or wait on you; idle windows are left out, counted in a footer ("2 idle").
- **Order:** working first, newest activity first; then the ones that wait on you.
- **A row:** the window's name, bold; under it the Mac's name and what it is doing ("work · running the tests", or
  "work · waits on you"); on the right how long, in a soft pill (accent for working, amber for waits on you).
- **"Waits on you" is the phone's word, not the Mac's** (my call). A row the Mac reports as `waiting` reads:
  - "waits on you", amber, when the phone has a request from that Mac and window not yet answered; tapping it
    scrolls to the newest such card, unfolding if it is folded;
  - "waits on you · snoozed" when all of them are snoozed; tapping opens Snoozed;
  - "waits at the Mac", muted, when the phone has none (just answered and the Mac has not reported since, dismissed,
    expired, or a question that never became a request); tapping opens its Mac's page;
  - "waiting", muted (`waitingUnknown`), instead of the last one when the requests could not be read (iCloud
    failed): the phone cannot say there is none, so it does not say "at the Mac". Tapping opens the Mac's page.

  A working row opens its Mac's page. "Need you" counts requests only, never windows.

- **The counts:** the headline's "N working" counts windows in state `working` of Macs whose report is fresh
  (`MacFreshness`); Working's pill counts its rows, those that wait included and those of a Mac with an old report
  (my call).
- **A Mac whose report is old** (past `MacFreshness`, 15 minutes): its rows are dimmed with "as of 14:02", or "as of
  yesterday 17:42" when the report is not from today (`AsOfText`, in the phone's locale's hour style, as Snooze's
  times are: `ClockText`). Its windows do not count in the headline. **A Mac whose report is older than a day**
  (`WaitingRule.maxAge`) is left out whole: no rows, not counted as idle or working, and it does not make the
  section "reported" (a Mac that stopped reporting last week is not news about what works now).
- **No Mac reports activity** (older Macs, the Mac side not built): the section is not shown, and the headline
  leaves out "working". The section is also hidden when it has no rows (only idle windows).

### The look

bosun's palette, the console's tokens (`console/app.css`), kept as one set of named colours in the app:

| Token | Light | Dark | Used for |
|---|---|---|---|
| bg | #f5f6f8 | #0e1014 | the screen |
| surface | #ffffff | #161920 | cards, the Working group |
| surface-2 | #f0f2f5 | #1d2129 | the "what happens" box, round buttons, Working's count |
| line | #e1e4e9 | #2a2f3a | separators |
| ink | #1a1d23 | #e7e9ee | titles, headings |
| muted | #565e6b | #a0a8b6 | the who line, Working's second line |
| accent | #2f55cc | #85a6ff | the main button, links, the working pill |
| accent-text | #ffffff | #0e1014 | text on the main button |
| accent-soft | #e9eefc | #1c2640 | Needs you's count, the working pill's ground |
| needs-line | #f0c27e | #6b4a17 | a card's left edge |
| needs-bg / needs-fg | #fff2df / #8a4500 | #33240d / #ffc773 | the "waits on you" pill |

- **Headings** ("Needs you", "Working") in ink, semibold, with their counts in soft pills; amber marks only a card's
  edge, the "waits on you" pill and the Waiting tab's badge (never the system's red, which means a failure: set through
  the tab bar appearance's badge colours, which iOS 26's floating bar reads; the iPad's full-width bar at the top reads
  no badge colour, neither the appearance's nor the item's own, so there the count is drawn into the tab's icon, an
  amber disc on the tray, and the tab's label says it to VoiceOver: `WaitingTabIcon`).
- **Spacing** (points): screen margins 20; card padding 16 top, 18 sides; 14 between cards; the "what happens" box
  10 by 12, 11 under the title; the actions 15 under it; 28 above Working; Working's rows 13 by 16. Corners: cards
  and the Working group 18, the box 12, buttons fully round.
- **Type:** the system's text styles, so that Dynamic Type scales them; the title a semibold headline, the who line
  and Working's second line footnote.
- **The actions at large sizes** wrap: when the row does not fit (a long option, large type, a small phone), snooze
  and more move to their own line under the answers (`ViewThatFits`). On an iPad, whose window can be narrower than
  any iPhone (320 points beside another app), the answers then stack too when they do not fit side by side whole,
  rather than the main one being cut ("Use recomme…"); the iPhone keeps cutting it, with the whole text on the
  request's page. At accessibility text sizes the buttons stack and the headline moves into the list as its first
  row.
- **Accessibility:** each card reads as one element ("work, invoice-exporter, 4 minutes ago. Push fix-rounding and
  open a pull request? Pushes 3 commits…") with the buttons as its actions; the counts read with their headings.

## What a Mac sends

Both are read leniently: missing, empty or of the wrong type, they read as absent.

- **A request's `effect`:** a new string field `effect` on the `Ask` record (chosen in conversation on 2026-12-03),
  plain text, one or two sentences, at most 300 characters (the phone cuts longer ones with "…"). It says what
  answering sets off, in the words of what happens, not of the question.
  - **Not in the packed metadata** (`AskMeta`, the `meta` field): that is a versioned, `|`-separated string, and a
    new version would make an older build drop a request's choice options and its Mac's name.
  - **Not in the push:** it is not one of the subscriptions' `desiredKeys`, so a notification's size and its body's
    cut are unchanged; the phone reads it from the fetched record. An older build ignores the field.
  - **A schema change:** `phone/CloudKit/schema.ckdb` gains the field; it is made in the Development environment
    and deployed to Production in the CloudKit Console by the owner, by hand, before the build that reads it ships
    (TestFlight builds and the stand-in use Production, which refuses a field it does not have). The plan names
    this step and stops for it.
- **A Mac's `activity`:** an array in the Mac record's status JSON (`MacStatus`), beside `windows`, which stays as it
  is for older builds; no schema change. Each entry:

  | Key | Type | Meaning |
  |---|---|---|
  | `window` | string | the window's name, as in `windows` |
  | `state` | string | `working`, `waiting` or `idle`; another value reads as `idle` |
  | `doing` | string, optional | a short line, at most 120 characters, cut at a word boundary with "…" when longer ("running the tests"); the phone clamps it to two lines |
  | `since` | date | since when it has been in this state |

  An entry without `window` or `since` is dropped; the rest of the status is kept. `MacStatus.currentVersion` stays 1:
  the change only adds.

For bosun's Mac side later: `effect` comes from what the request asks to do (for an approval, the gated action:
`lib/approvals.py` already describes each), and `activity` from what `bosun sessions --json` says of each window.

## The stand-in Mac

The relay's test commands send both fields, so the screen can be seen on a phone before the Mac side exists.
They were the stand-in Mac's commands until `BosunRelay` took them over:

- `send` takes `--effect <text>`;
- `mac-report --scenario working` reports `activity`: two windows working, one waiting and one idle;
- the demo data (`DemoData`) gets effects on its requests and activity on its Macs, for demo mode and the UI tests'
  screenshots.

## Testing

- **The core, pure and unit-tested** (`phone/Shared/Codec`): `effect` and `activity` encoded and read back, read
  without them, with wrong types and with over-long text; the "what happens" fallback order; the fold (two, all three
  at three, unfold); Working's filter, order, idle count and staleness (a day and 15 minutes), and its rows' "waits" readings, with the requests unread;
  snooze's times (the evening choice after 18:00, a time zone change, choices past the request's expiry left out);
  `Snoozes` over Waiting: one that has ended, one for a request answered elsewhere, everything snoozed (the
  headline's, Siri's and approve's words), and the newest not-snoozed pick.
- **The UI tests** (`phone/UITests`): a card's main button answers; Show N more unfolds; snooze hides a request and
  Snoozed · 1 shows it; Wake now brings it back; a waits-on-you row scrolls to its card; the screenshots in light and
  dark and at a large type size.
- **On the phone:** a TestFlight build with the stand-in sending effects and activity; the owner checks the screen,
  snoozes one request until it returns, and answers from a card.

## Docs

- [The phone app](../phone-app.md): the Waiting section rewritten for the new screen and snooze.
- [Its design note](phone.md): the two fields in its records section; the next build's item 6 points here.
- This note joins `mkdocs.yml`'s nav beside the phone's design note.

## Left to the builder

- How the fold and the scroll-to-card are animated, if at all.
- The exact accessibility wording, within the shape above.
- Whether the snooze choices are a menu or a small sheet, as long as it is one tap from the card.
- Where in the code the palette lives (an asset catalogue's named colours or a small Swift type), as long as it is
  one place and has both appearances.
