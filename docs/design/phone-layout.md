# The phone's layout checks

A phone pull request that changes what the app shows used to be checked by eye at the default text size with the
demo's short names. Five faults reached a TestFlight build that way, each at a size or a name the demo never
showed:

| Fault | Where | Caught now by |
| --- | --- | --- |
| The "waits on you" pill squeezing the From you title to a few words | Waiting, From you | the in-app measuring (`besidePill`) |
| The Mac's name wrapping in the compose sheet's To picker | the compose sheet | the in-app measuring (`control`) at the default size, the column rule at the largest |
| The Dictate button wrapping letter by letter at the largest text size | the compose sheet | the in-app measuring (`control`) and the column rule, until the chat composer replaced it with a mic button (task:2026-12-08/kpgg7q) |
| The compose circle covering the last row | Waiting | the overlap check, at the foot of the list (the stress fixture's foot clears it today; the check holds it there) |
| A long reply running past the reply field's rounded ends | a composed item's page | the in-app measuring (`capsuleField`), until the field became a rounded rectangle (task:2026-12-08/kpgg7q) |

Their first run found one more, nobody's yet: History's outcome pills cut to a word at the largest size, which
the shared `Pill` fixes here.

This note is what catches such faults before a pull request is ready: a stress fixture, checks that run by
themselves, a gallery a person looks through, the shared components that cannot make the faults, and the rule
that ties them to a pull request.

## The stress fixture

`-bosunDemoStress` (with `-bosunDemo`, a DEBUG build's) gives the demo the longest names bosun really sends
(`DemoData+Stress.swift`, in the codec): a Mac's name as macOS writes it for a long owner's name and model
("Maximiliana's MacBook Pro M4 Max (Home)"), windows' names at the length sessions.yml names run
("acme-invoice-exporter-api-review"), a long project, a long title for the items the phone sent and the compose
it holds, and a long line of what a window is doing. All fictional, as every fixture.

The sizes and windows it runs in:

| Size | Where |
| --- | --- |
| The default text size (Large) and the largest (Accessibility XXXL) | the smallest iPhone the app runs on (iPhone SE, 375 × 667 points) |
| The default text size | an iPad, full screen |
| The largest text size | an iPad's narrow Split View column (`-bosunWidth 320`, the app's stand-in for a window the Simulator cannot resize) |
| Light and dark | the gallery (the checks measure, so colour does not change what they find) |

## The checks

**Choice: how to see a cut text.** An XCUITest sees an element's frame and label, never whether its text was
cut: a title cut to "Reconcile th…" has the same label as the whole one. Three ways were open:

1. **Measure in the app** (built): a DEBUG-only modifier, `layoutAudit`, lays out two hidden copies of a marked
   text, one line whole and the whole text at the width it was given, and compares them with what it got. The
   codec's `LayoutRules` say whether that is a fault, and the faults on screen are the label of one element,
   `layout-faults`, in a two-point window of its own above the app's, so that a UI test reads it over any
   sheet. A release build, and a debug one without `-bosunLayoutAudit`, carries none of it.
2. Snapshot tests against reference images: they say that something changed, not what is wrong, and every
   intended change re-records them.
3. Frames alone: they catch overlap, never a cut text.

Measuring wins: it names the text and the rule it broke, it runs in the UI tests that exist, and its rules are
pure and unit-tested. Its limits: it sees only what is marked (the shared components mark themselves, and a
title elsewhere is marked by hand, `.layoutAudit(id, .title, text:font:)`), and a Menu's label, which UIKit
draws, reported nothing at the largest size. The UI test's **column rule** covers that from the accessibility
tree: a button narrower than half the screen and half as tall again as wide is a label wrapping word by word
(`LayoutRules.columnFaults`; a row, however tall, is wider).

The rules (`LayoutRules.fault`), by kind:

| Kind | What it is | A fault when |
| --- | --- | --- |
| `pill` | a pill or a badge | it wraps, or it is cut to fewer than 12 characters |
| `control` | a button's or a chip's label | the same |
| `title` | a title or a line of text | it is cut to fewer than 12 characters (it may wrap and end in "…") |
| `besidePill` | a title sharing its line with a pill | it is cut with less than 65% of its row: the pill took its room |
| `capsuleField` | a text field inside a capsule | its text runs onto more than one line, past the capsule's rounded ends |

12 characters is about two words: less than that and a cut text no longer says what it is.

**Overlap** is checked by the UI test from the accessibility tree, at rest: no two buttons in the screen's
content (between the navigation bar and the tab bar) overlap, and at the foot of a scrolled list a floating
button (the compose circle; the chat composer's Send, mic, + and photos, pinned at the foot of the compose sheet and
of an item's thread: `LayoutScreens.floating`) covers nothing. Mid-list
a floating button over a row is the pattern (Mail's is the same); the last row must clear it, or it can never be
tapped. The geometry is `LayoutRules.overlaps` and `LayoutRules.overlapFaults`.

`LayoutStressUITests` runs every screen of the gallery's list (`LayoutScreens.swift`) with the stress fixture at
the default and the largest text size, scrolls each to its foot (each swipe starts in the content above the pinned
composer, `LayoutScreens.pinned`: from the screen's centre it can land on a composer made tall by photos, move
nothing and read as the foot) and fails on a fault (`phone/build.sh layout`:
the iPhone SE and the iPad's narrow column, about 20 minutes). A fault another task owns is an expected
failure that names it (`LayoutScreens.known`), so that the check is green while that task's fix is pending, and
reports the fix by passing; the task that fixes it removes its line.

## The gallery

`phone/build.sh gallery` takes a picture of every screen of `LayoutScreens.swift` in the stress fixture, at both
text sizes and in light and dark on the iPhone SE, and at the iPad's full and narrow widths, scrolling each page
down, with the status bar's clock at 9:41. `tools/phone_gallery.py` makes them one HTML page, the pictures
inside it (JPEG, scaled down), a row per screen. It is written under `phone/.build/gallery/<time>/gallery.html`
and is the file sent to the owner with the pull request. A person sees what no rule says: a colour, a spacing, a
picture that reads wrong.

**A dark picture is dark** (task:2026-12-30/bfy39w). The gallery used to set the phone's appearance
(`XCUIDevice.shared.appearance`), which an iOS 27 Simulator just made takes, reports back and ignores until it
has been restarted once: the iPhone's dark pictures equalled their light ones, and nothing said so. Now the
app is launched with its own Appearance chosen (`-bosunAppearance`, `UITests/Shade.swift`), and every picture
is checked for it by its mean brightness, under half for dark and over it for light, so a dark picture that
equals its light one fails its test, and `phone/build.sh gallery` exits 1 after making the page.
`ShotUITests`, `MacsUITests` and the other suites that test dark mode launch the same way, and check their
pictures or the colours in them. Only `AppearanceUITests` sets the phone's own appearance, to test that the
app follows it; on a Simulator that stays light it skips that test and says to restart it. Comparing the pairs
themselves would need both to have been taken, and a clock or a spinner that differs would hide the fault.

## The shared components

`Phone/Sources/Layout/`: each one line by design, and each measured by the checks.

- `Pill`: a pill's words on one line, ending in "…" when they must; never wraps. Its words grow no further than
  the second accessibility size, as the system's bar labels do: past it a pill alone on its line (History's) was
  cut to a word. VoiceOver reads it whole, and a request's page shows its outcome in full.
- `CountBadge`: a count in a capsule, whole.
- `PillBeside`: a title with a pill. The pill sits beside the title when it fits in 35% of the row, else under it
  (`LayoutRules.pillPlacement`), so that a pill never takes a title's room, at any size or name. It replaces the
  Working row's switch on the text size, which kept a long name squeezed at the default size.
- `oneLineControl`: a button's label on one line, first to keep its width in its row.

**Choice: a pill too wide for its row.** Truncating it hides what it says ("waits o…"); shrinking its text breaks
the text size the owner chose; putting it under the title costs a line and keeps both whole. `PillBeside` puts
it under.

The Working row, History's outcome pill, the pending compose's page, a request card's buttons and the section
headings' counts use them. The From you row, the compose
sheet and a composed item's page are other tasks' to change (0mtq9a, kpgg7q and 2mr6nc): they are marked for the
checks here, and adopt the components in their own pull requests.

## The rule

A phone pull request that changes what a screen shows is marked ready only after `LayoutStressUITests` passes and
the gallery was sent to the owner; it does not wait for the owner to look at it. The rule is in `CLAUDE.md`
(Common changes), where every window working in this repository reads it, and the steps are in [the development
guide](../development.md#the-layout-checks).

**Decided (2026-12-08): sent, not looked at.** The owner chose ready once the gallery was sent
(decision:task:2026-12-08/xwtm96/qqz04x): the owner looks at it with the pull request, before a merge, which
waits on the owner anyway. Ready only after a look would have held every phone pull request on a reply once its checks passed.
