# Design note: the apps' look

bosun has two apps of its own today, bosun.app in the menu bar and the iPhone app, and may get an iPad app. This note
gives them one look, taken from bosun's own knot and docs site, and one place that look is written down: a
`DESIGN.md` at the repository's root, from which each app's colours and type are generated.

Status: proposed on 2026-12-05. The direction, the list style, the header, the wordmark's face, the knot without its
fill and the approach were chosen by the owner over mockups on a private design canvas; what this note adds on its
own is marked as a call. The knot without its fill is in (below). The owner asked to see the look on TestFlight
at once, so Waiting, the header, the tabs, the card's colours and the fonts were built first with hand-written tokens;
`DESIGN.md` and its generator follow in the same pull request.

## Why

The phone shows four looks, none of them bosun's:

- Waiting uses the console's colours (`phone/Phone/Sources/Waiting/Palette.swift`, an indigo accent);
- History, Macs and Settings are stock iOS lists in system blue;
- the Lock Screen card uses system green, red and blue buttons;
- bosun.app is plain macOS.

The owner asked for something "a little more elegant and designed", not splashy, that carries over to the Mac and a
future iPad app. The structure and the flow of the screens stay; how they look changes.

## Goals

1. One look across the phone, the Mac app and a future iPad app, written down once in `DESIGN.md`.
2. Every phone screen restyled to it: Waiting, a request, History, Macs and a Mac's page, Settings, the Lock Screen
   card and its Dynamic Island, in light and dark.
3. An app header on the phone: the knot and "bosun" at the top left, a gear at the top right that opens Settings,
   with room for an account picture or a side menu later.
4. The Mac app takes the same accent and state colours where macOS lets it (part 2).
5. Accessible as before or better: Dynamic Type at every size, VoiceOver labels, contrast of at least 4.5:1 for text.

## Non-goals

- New features, new screens or a different flow, except Settings moving from its tab to the header's gear.
- The console and the docs site. `DESIGN.md` can later generate the console's CSS custom properties too; until then
  they keep their own (the docs site already is the source of these colours).
- A custom tab bar, navigation bar or menu: Apple's glass chrome stays.
- Animations beyond what SwiftUI does already.
- A new app icon.

## Anti-goals

What would make this a failure even if it shipped:

- **Brand over content:** a large logo, gradients, colour used as decoration. Colour means a state, nothing else.
- **Cards with borders and shadows**, the look the owner called outdated.
- **Losing what Apple gives for free:** Liquid Glass, Dynamic Type, dark mode, VoiceOver.
- **Two sources of truth:** a hex value typed by hand in one app and not in `DESIGN.md`.

## The look

### Colour

From the knot: navy is the ink and the actions, amber means something needs you, teal means something is working, on
warm neutrals. One colour, one meaning (the owner's pick, 2026-12-05, option C of the canvas's "Waiting: sections,
colours and text" row): teal never marks an action, amber never marks anything but what needs you.

| Token | Light | Dark | Use |
|---|---|---|---|
| ground | `#F6F5F1` | `#0D1720` | every screen's background |
| fill | `#ECE9E2` | `#23313D` | secondary buttons, text fields |
| section | `#FFFFFF` | `#162330` | a form's grouped rows and a list's sections, a step above the ground |
| ink | `#132A3E` | `#E6EDF2` | text; as `action`, a primary button's ground, a link, the selected tab |
| on-action | `#FFFFFF` | `#0D1720` | text on a primary button |
| muted | `#56677A` | `#93A4B3` | secondary text, icons |
| line | `#E4E0D6` | `#1F2D39` | the thin line between rows |
| teal | `#0B7A72` | `#3CC2B4` | what is working (the Lock Screen card's buttons until it follows, below) |
| on-teal | `#FFFFFF` | `#052220` | text on teal |
| teal-text | `#0B7A72` | `#5FD1C4` | teal as text: a working pill's words, the Working count |
| teal-soft | `#E1F3F1` | `#0F302E` | a working pill's ground, the Working count's chip |
| amber | `#E6A020` | `#F0B54A` | "needs you": the rail along a request, the at-the-Mac icon, the badge |
| amber-text | `#8A5300` | `#F4C35E` | "needs you" as text |
| amber-soft | `#FDF1D8` | `#3A2A0E` | an amber chip's ground |
| problem | `#B42318` | `#F97066` | what failed, or what deletes, forgets or stops |

The rules: one primary action per row is a navy pill (light in dark mode); everything else is navy on the ground or
on fill. Each state the apps show has one colour (calls, where the mockups did not show the state):

| State | Colour | Today |
|---|---|---|
| waits on you; a warning that needs your look (an answer that did not reach its window, windows on an older version, already answered) | amber, as text amber-text with a warning symbol | orange |
| working; a Mac that reported lately; a card's answered chip | teal | green, blue |
| an action: the primary answer, a link (More, Show N more, Wake now), the selected tab | navy (`action`) | teal |
| a switch that is on (`switchOn`: navy's dark value is near white and would hide the knob) | teal | green |
| failed (a refused message, a command's error) or destroys (forget, stop, delete) | problem, as text with an error symbol | red |
| resting, idle, not heard from lately | muted | grey |

The values pass 4.5:1 for their text uses; the builder checks each pair with the Xcode plugin's contrast audit and
adjusts a value in `DESIGN.md` if one fails.

### Type

- **The wordmark** ("bosun" beside the knot in the header): Fredoka Bold, the owner's pick of six display faces,
  chosen because its round stroke ends match the knot's rope. It is set in the bundled font itself, so it follows
  Dynamic Type like the titles; VoiceOver reads it as "bosun". (A call: an earlier draft drew it as an image to
  carry no font file, but the font is 159 KB and scales cleanly.)
- **Titles** (a screen's title, a request's title, section labels): Atkinson Hyperlegible Next, the
  docs site's face, bold or semibold. It is made for legibility and is under the SIL Open Font License, so its font
  files and licence ship in the app bundle.
- **Everything else:** SF Pro, the system font.
- Both scale with Dynamic Type: the titles through `Font.custom(_:size:relativeTo:)`.
- Sizes (points, at the default text size): screen title 36, request title 21, section label 15, body 16 to 17,
  secondary 14. Nothing below 13.

### Shape and space

- **No card boxes.** Lists of things (Waiting, History, Macs) are open lists on the ground: rows separated by space
  and a thin line, the title carrying the order. This is the owner's pick of the three mockups (the others were soft
  borderless cards and full-width square bands).
- **Forms with controls** (Settings, a Mac's page) keep iOS's grouped sections, filled with `fill`, no border, no
  shadow, because controls read better grouped. (A call: the owner saw the open list, not a form.)
- Buttons are fully round pills, 40 to 44 points tall; icon-only buttons are 44-point circles with no ground in a
  list and glass in a toolbar. The one floating button, Compose, is a 56-point circle in the bottom trailing corner
  above the tab bar, on the action colour (glass tinted with it on iOS 26) with a soft shadow: a circle and not a
  pill, so that it never reads as a navy answer pill or as a tab.
- Margins 20 points; corners, where something is rounded, follow iOS 26's concentric shapes.

### The phone's frame

- **The knot** is bosun's logo without the light-blue fill its loops had (`docs/assets/logo.png`, changed on this
  branch with every picture made from it: bosun.app's icon and menu bar picture, the console's logo, the phone's
  icons and the card's glyph, and the docs site's logo, favicon and home-page copy). The header shows it in its
  colours; the one-colour `KnotGlyph` stays where a template is needed (the Dynamic Island). On the phone the knot in
  colour is **knocked out** (the owner's pick of four, 2026-12-05): its navy outline is cut away, so the ground shows
  between the strands and one picture reads on light and dark, where the light-gray outline the dark copies had read
  as a bright rim. That is the header's mark, the launch screen's knot and the app icon in its three looks
  (`knock_out` in `tools/phone_icons.py`); `tools/phone_logo_options.py` renders the four options, the knot on a soft
  tile among them, in case the choice changes after it is seen on the device.
- **The header** on Waiting, History and Macs, in the navigation bar itself: the knot (30 points) and the wordmark as
  the leading toolbar item, a glass gear button as the trailing one, which opens Settings as a sheet. Below it, each
  screen keeps the system's large title, set in Atkinson through the navigation bar's appearance, so it still
  collapses into the inline title on scroll while the header's items stay. The knot is small on purpose: Apple's
  guidance is to keep a logo from taking content's space. (A call: the header on every tab, and Settings as a sheet.)
- **The launch screen** (the owner's ask, 2026-12-05): bosun's ground with the knot (112 points wide) over "bosun" in
  Fredoka Bold, in ink, light and dark (`LaunchMark` and `LaunchGround` in the app's asset catalog, named by
  Info.plist's `UILaunchScreen`). `tools/phone_icons.py` makes both, the colours read from `Palette.swift`, so the
  launch screen cannot drift from the app's ground and ink. It shows only while iOS starts the app; the app adds no
  wait of its own. Apple's guidance is a launch screen that looks like the first screen and avoids branding: a call to
  show the mark anyway, on the first screen's ground, since the owner asked for it and it costs no time.
- **The tab bar** keeps Apple's glass and has three tabs: Waiting, History, Macs. The hidden Diagnostics tab stays as
  it is. (A call: Settings leaves the tab bar, since the gear opens it.)

### Screens

- **Waiting:** no summary under the title (the chips count); "Working" as a section heading as big as the large
  titles (28 points, ink), and "Needs you" as a softer caption over the cards (18 points, semibold, soft ink), each
  with the count in a chip of the section's colour, amber or teal; each request as an open row with
  a thin amber rail at the screen's edge: its window and Mac with the time on one line, the title, what the action
  does in one or two plain lines, then the primary answer as a navy pill, the other as a fill pill, Snooze and More
  as bare icons; a request only the Mac can answer says "Needs you at the Mac" in amber. A Working row's second line
  has a request's description style (body size, ink-soft), two lines at most, ending in "…" when cut. "Show N more"
  and the Snoozed row as today, their links navy.
  A proposal's row is laid out like any request: bosun's title as the title, its body below. bosun-phone-asks
  (PR #132) makes that title the action and the body the item, so the row reads action first; the phone parses
  nothing and has no code of its own for proposals, whichever pull request lands first.
- **A choice with a recommendation** (the owner's pick, 2026-12-05, option A of the canvas's "Long answers" row): the
  answer button never carries the option's words, which a long option cut to "★ Roll back the invoice-exp…". It says
  **Use recommended**, the same words as the notification's action and Siri's phrase, beside Choose…. The row shows
  the recommended option under a small amber "★ Recommended", two lines at most, and **More** opens the row in place:
  the whole option, the request's own text, and the other options under "Or" (`Recommendation` in
  `phone/Shared/Codec/WaitingCards.swift`, drawn by `RecommendationBlock`). The Lock Screen card does the same in one
  line: the option after a teal star under the title, and Use recommended on the button. Each option is a short
  label today; a line of why for each, in More, would need bosun to send each option's description.
- **A request:** glass back, Snooze and More buttons; a "Needs you" chip with the window and Mac; the question as the
  title; the context; the answers as an open list of choices with the recommended one marked; a filled field for
  your own answer; one wide navy "Send answer" at the bottom.
- **History, Macs:** the same open rows. A Mac's page: the grouped form above, with "Forget This Mac" in problem red.
- **Settings:** the grouped form, opened from the gear. **Appearance** (the owner's ask, 2026-12-05): System, Light or
  Dark as a segmented row, System by default (`Appearance` in `phone/Shared/Codec/Appearance.swift`, kept in the app's
  folder, set on the app's windows by `AppearanceWindows`, so sheets and alerts follow it). Apple's guidance is to avoid
  an app-specific appearance setting, so people need not change two settings for one look; the owner chose to offer it
  with System as the default, which keeps the guidance's behaviour until someone picks otherwise. It reaches only the
  app's own screens: the Lock Screen card and notifications follow the phone, which the row's footer says.
- **The Lock Screen card and Dynamic Island:** a dark navy card; the knot and the wordmark, an amber "Needs you"
  chip (no count: the waiting card does not know one, and counting would change what the card does); the first
  request's title and its window; Approve as a teal pill and Deny as a translucent one, in place of system green and
  red; the answered chip teal, the idle one muted. The Lock Screen cuts a card off at 160 points
  (`phone/Shared/CardViews/CardViews.swift`), so the pills may be 36 points tall there and the wordmark may go if the
  choice card would not fit. Siri, the buttons' intents and what the card does are unchanged. The card's Approve stays teal
  for now, though teal otherwise means only working: a navy pill would not show on the navy card, and a light one,
  as Waiting's in dark mode, is left for the owner to decide.
- **Dark mode:** the same layout with the dark values above. Every screen has bosun's ground, never the system's black:
  History, Macs, a Mac's page, Settings, a request's page and the sheets are `BosunForm` or `BosunList`
  (`phone/Phone/Sources/BosunForm.swift`: the ground behind, rows on `section`, switches on `switchOn`); each tab's
  root has the ground under every state, so its empty and error screens ("Nothing waiting", "No answers yet", no Mac
  yet) do too, in light as in dark (`phone/UITests/GroundUITests.swift` samples the screen behind each); so does
  Diagnostics, whose sample cards were black on black before (task:2026-12-30/ktyr77); and a
  prominent button's words are `on-action`, as the style's white would vanish on dark mode's near-white navy.

### The Mac app (part 2)

bosun.app's menu stays a native macOS menu, so the look shows in three places only: the knot in the menu bar (as
today, a template image), the menu's health dots in the state colours (ok teal, warning amber, error problem, resting
muted, the update badge teal), and teal as the app's accent in the Settings window's controls. The menu's highlighted
item follows the system's accent colour, which an app cannot set. This is the bosun window's code (`app/`); it is handed over through the orchestrator once part 1
has landed and the tokens exist.

### The iPad, later

The tokens, type and open lists carry over unchanged. On an iPad, Waiting, History and Macs become a sidebar
(`NavigationSplitView`), and the header's gear moves to the sidebar's foot. That design waits for the iPad app.

## Approaches

1. **`DESIGN.md` as the one source, with code generated from it.** Chosen. A `DESIGN.md` at the root, in Google's
   DESIGN.md format (the tokens in YAML front matter, then the fixed sections: Overview, Colors, Typography, Layout,
   Elevation and Depth, Shapes, Components, Do's and Don'ts), which agents and design tools read. A script writes a
   Swift file of the tokens for the phone and one for the Mac app; a unit test fails while a generated file differs
   from what the script would write, as `tools/contract_samples.py` and its test do for the menu bar app's samples.
   The two apps stay separate packages with their own CI jobs. Cost: one small script and its test.
2. **A shared Swift package** both apps import, with the components themselves (buttons, chips). It ties the two
   apps' builds and CI jobs together, the console could never use it, and the Mac app would use little of it, since
   its menu stays native. Not chosen.
3. **Restyle the phone directly** and match the Mac by eye. Fastest, and the way the four looks came about. Not
   chosen.

## How it is built

- `DESIGN.md` at the repository's root, beside `README.md` and `ROADMAP.md`, since it covers every surface bosun
  draws; a root page of the docs site through `ROOT_PAGES` in `tools/mkdocs_hooks.py`. Each colour token is a light
  and dark pair (`ground: {light: "#F6F5F1", dark: "#0D1720"}`). Google's format is an alpha; where it names no
  modes, `DESIGN.md` says in its Colors section that bosun's tokens extend it this way.
- **Waiting first.** The mockups are not in the repository, so the builder restyles Waiting alone first (the tokens,
  the header, the tab bar and the open rows) and the owner reviews its screenshots, light and dark, before the other
  screens follow.
- `tools/design_tokens.py`: reads the front matter, writes `phone/Shared/Design/BosunTokens.swift` (colours as
  light/dark pairs, the type sizes, spacing) and `app/Sources/BosunMenuCore/BosunTokens.swift` (the same values as
  plain data, which the AppKit shell turns into `NSColor`; the core stays pure). A `--check` mode for the test. The
  front matter is a small, fixed YAML subset; the script reads it without a new dependency, or with one already in
  the dev group.
- `tests/unit/test_design_tokens.py`: the generated files match the script's output, every colour has a light and a
  dark value, and the names match between the two apps' files. Its rule in `impacted_map`.
- The phone: `Palette.swift` is replaced by the generated tokens and a small hand-written layer of SwiftUI styles
  (the pill buttons, the open row, the section label, the header). Every `Color.blue`, `.green`, `.red` and `.tint`
  in the screens goes (today in `RequestView`, `HistoryView`, `AsksView`, `MessageSheet`, `MacPageView`,
  `CommandSendSection`, `MacsView`, `VoiceAnswerView`, `CardViews` and `BosunCardWidget`).
- The font files, Atkinson Hyperlegible Next Regular, SemiBold and Bold, with `OFL.txt`, in the app and in the Live
  Activity extension (each target that draws them), registered through `UIAppFonts`, with Fredoka beside them:
  `phone/Shared/Fonts/`, each with its SIL Open Font License text, downloaded from Google's fonts repository with
  the owner's yes on 2026-12-05. Both are variable fonts; `BosunType` sets the weight on their weight axis.
- Tests: the phone's UI tests follow the three tabs and the gear (`SettingsUITests`, `SettingsCardUITests` and the
  rest that open Settings); `ShotUITests` takes the screenshots of every screen in light and dark, which the owner
  reviews before the pull request is merged. The Xcode plugin's contrast, Dynamic Type and VoiceOver audits run over
  the restyled views.

## Open question

- **The phone's oldest iOS.** `phone/project.yml` targets iOS 18.0, and the look leans on iOS 26 (the glass buttons,
  concentric corners, the navigation subtitle Waiting already guards with `#available`). Raising the target to iOS 26
  drops those fallbacks and an iOS 18 look nobody uses; keeping 18 needs that fallback look designed and screenshot.

## Left to the builder

- The SwiftUI structure of the styles and the exact spacing, within the sizes above.
- The Swift names of the tokens, kept the same in both generated files.
- How the script reads the YAML.
- The Dynamic Island's compact and minimal views, in the same colours.
