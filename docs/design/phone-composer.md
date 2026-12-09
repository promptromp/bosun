# The phone's chat composer

Status: **built: the card** (task:2026-12-08/kpgg7q, which folds in task:2026-12-08/vn6f8c), **and its photos**
(task:2026-12-08/1amcsr, live since 2026-12-09, checked on a device:
[the next build](phone.md#the-next-build)'s item 12). The decisions are at the end.

## What it replaced

Two text boxes, each its own:

- the item page's reply box (`ComposeReplyBox`): a capsule field, `lineLimit(1...5)`, and a round Send. Past one
  line, the capsule's round ends cut into the first and last lines;
- the compose sheet's editor (`ComposeSheet.editor`): a big card near the top, the count, a Dictate pill under it,
  and a full-width Send bar at the sheet's foot. With the keyboard up on a small iPhone the editor, the chips and the
  Send bar fight for the screen, and Send sits far from where you type.

The ask: one composer, used in both places, anchored at the bottom like a chat app's; a squarer field that grows to
several lines without its corners cutting the text; a + menu for photos (the library, the camera; files later), a
mic and Send. It replaces the capsule and the Dictate pill.

## The component

`ChatComposer` (`phone/Phone/Sources/Composer/ChatComposer.swift`), with its pure rules in `ComposerRules`
(`phone/Shared/Codec/ComposerRules.swift`, unit tested):

- **The card:** the field across the card's whole width, a rounded rectangle (radius 20, continuous), never a
  capsule, so a fourth line keeps clear of the corners; under the text a row of tools, the count, the mic and Send
  on the right. Its left end is kept for + when photos come.
- **Lines:** the field grows from one line to eight, then scrolls inside itself (`lines`). At the accessibility
  sizes it grows to four, and from the third of them to two: there a line of body text is about 50 points, and eight
  lines filled an iPhone SE's screen, the thread or the sheet's To gone above it. The composer always takes its whole
  height, card and note (`fixedSize` vertically), so the line cap is the one thing that bounds it: a stack offered a
  height shares it out, and where the note wraps to three lines (an iPad's narrow column at the largest size) it gave
  the card half, which cut the field's second line under the tools (task:2026-12-08/yfqvb4).
- **Send** is on with words, when nothing is refused and nothing is on its way (`canSend`), and the sheet's only
  with a Mac to send to. Its VoiceOver label is the host's ("Send the reply", "Send with Face ID"); Face ID stays
  where it was. While a send is on its way the field and the mic take no input.
- **Count:** none for a short message; "1,650 / 2,000" from 80% of the limit (`count`), so the limit shows before
  the refusal does.
- **Mic:** dictation, `ComposeDictation`, in both hosts (the reply box had none); while listening it turns teal
  with a stop square. A host stops it when it sends or goes away.
- **The note under it:** the refusal or a failure in red, else the host's line ("A reply is a note, never an
  approval."); none when there is nothing to say.
- **Sizes:** the buttons grow with the text size, from 36 to 52 points, so at the largest size the field keeps
  most of the width.

The host owns the text, the dictation and what Send does; the component only draws. The same view goes in both
hosts. The identifiers are the host's prefix: `reply-text`, `-mic`, `-send`, `-note`, `-count`, and `compose-` the
same.

## The two looks (decided: the card)

| | Card (recommended) | Row |
|---|---|---|
| Layout | the field across the whole width; under the text a row of tools: + on the left, the count, mic and Send on the right | + outside the field on the left, the mic inside the field's trailing end, Send outside on the right |
| Text width | the whole card | the field less three buttons |
| At the largest size | the text keeps the width; the tool row stays one row | the field is squeezed between two 52-point buttons |
| Photos | thumbnails inside the card, above the text | thumbnails inside the field, above the text |
| Familiar from | ChatGPT, Claude, Gemini | Messages, WhatsApp |

**The card, as recommended and chosen** (decision:task:2026-12-08/kpgg7q/szqyv0). At the largest text size on an iPhone SE the row leaves the field about three fifths
of the width, and a message wraps every word or two, a long word hyphenated ("ex-port's"); the card gives the text
the whole width (two or three words a line) and keeps every button in reach of the thumb. It is also the one that
holds a thumbnail row without making the field taller than the screen allows.

The mocks of both looks (with photos, the + menu, both hosts, light and dark, iPhone, iPhone SE and iPad) are in the
pull request that built it. Two things they showed: at the largest size a thumbnail's remove button covered most of
the thumbnail (for the photos' build), and eight lines filled an iPhone SE's screen (hence the fewer lines above).

`ComposerUITests` covers the built composer in both hosts: empty, several lines, the count, listening, the keyboard up
and the largest size, light and dark, with no + and Send and Cancel in reach, and the field's two lines in the iPad's
narrow column at the largest size. In demo mode `BOSUN_COMPOSER_TEXT` gives
it a text to start with and `-bosunComposerListening` shows the mic listening (`ComposerDemo`).

## In the compose sheet

The composer is at the sheet's foot, in place of both the editor card and the Send bar: To, the hint chips, the
details and the Face ID line stay above it and scroll; the field and Send sit right above the keyboard. The sheet
loses its tallest part, so on a small iPhone with the keyboard up the chips stay visible above the composer (today
they hid behind the Send bar, and a test once tapped Send when it meant a chip).

## Photos: transport and how a window reads them (built)

Built in task:2026-12-08/1amcsr, as the design below says, with the owner's answers to its open questions (under
Decisions). What the build added to it:

- **Phone:** + is at the tool row's left end, a menu of Photo Library (`PhotosPicker`) and Camera (shown only where
  a camera is). Each photo is made ready when it is added (`PhotoEncoder`: ImageIO, 2048 px, upright, a JPEG written
  without any of the original's metadata; its tests check a camera JPEG with GPS and EXIF), so the thumbnail is what
  goes. The thumbnails sit above the text; a remove button's side is a third of the thumbnail at most
  (`ComposerRules.removeSide`; the mock's scaled glyph covered the photo at the largest text size). + shows only when
  the Mac takes photos (`MacStatus.takesPhotos`), and photos to a Mac that doesn't are refused under the composer. A
  compose's photos are kept in the App Group (`compose-photos/<command id>/`) until it leaves the queue, so the
  offline queue, Edit and Send again keep them; the record carries them as `photos` assets in the same save.
- **Relay:** after its claim it downloads only the `photos` field, checks each (`PhotoRules`), runs bosun with
  `--photos <inbox folder>`, removes the folder, and takes the photos out of iCloud in the same save as the finish
  (the claim's state entry keeps the `photos` marker, so a finish after a restart still does). A photo that is
  missing, too big or not a JPEG fails the compose ("the Mac couldn't fetch the photos; send it again"), never runs it
  without them. Every other read names the fields it needs (`RecordCodec.commandKeys`).
- **iCloud's copy ends** with the finish, a cancel from the phone, or the phone's own expiry of a compose with photos
  that no Mac took within the day (`expired`, as the relay would), so a Mac that never comes back leaves none behind.
- **bosun:** `phone compose --photos <folder>` checks the count (the args' `photos`), each file's size and that it is
  a JPEG, and keeps them in `phone-attachments/<item>/` as `cmd-<id>-<n>.jpg` (a retry finds them; a reply's join
  the item's); exit 5 when they can't be kept. The orchestrator's settings allow reading that folder, and the event
  names it. `bosun delegate` copies an item's photos into the window's attachments folder (only new ones on an
  update) and refuses an `agy` window before copying anything. `bosun morning` prunes them 14 days after their item
  ends, with their copies in the windows' folders and what the relay left in its inbox.

The research the design came from: Read-only research at `c22aeb4`; points marked *(external)* are CloudKit's or the agents' behaviour, to check live.

**What is there today.** Commands are records in the owner's private CloudKit database (every caller uses
`privateCloudDatabase`), so photo bytes would be readable only by the owner's iCloud account and count against its
quota *(external)*. A record holds about 1 MB, assets aside, and `args` is one string field, so photos cannot ride
in it. The repo uses no `CKAsset` yet. The relay polls whole records every 10 s, and so do the sweep, the relay's
claim and finish and the phone's send, re-read and cancel: a photo field on Command would be downloaded by each of
them unless they set `desiredKeys`.

**Smallest design that works:**

1. **Phone:** `PhotosPicker` (no library permission needed) or the camera (a camera usage string), at most four
   photos, each re-encoded to JPEG at most 2048 px on its long edge with **no metadata** (GPS and EXIF dropped,
   HEIC turned into JPEG, about 1 MB each), kept in the App Group beside the offline queue until the compose ends.
2. **Schema:** a `photos LIST<ASSET>` field on Command (a CloudKit schema deploy, which compose needed none of),
   and an `args.photos=<n>` marker, so an older relay or bosun refuses the command instead of filing it without
   its photos. Every fetch that does not need the photos leaves them out (`desiredKeys`).
3. **Relay:** after the claim, fetch only the photos, check count, size and that each is a JPEG, put them in
   `$BOSUN_STATE_DIR/relay/inbox/cmd-<id>/`, run `bosun phone compose ... --photos <dir>`, then remove the inbox.
   A failure fails the command ("couldn't fetch the photos"), which the phone can resend.
4. **bosun:** `phone compose` copies them into `$BOSUN_STATE_DIR/phone-attachments/<item>/` (a new state-files row)
   and records their names on the item; the event to the orchestrator says "with 2 photos".
5. **The window:** `bosun delegate`, which the orchestrator runs later as today, copies the item's photos into
   `<repo>.worktrees/.bosun-attachments/<item>/` itself, as `--attach` copies do, and the task header lists them;
   `delegate --update` brings photos sent in a reply. The window reads them like any attachment, without a prompt
   (Claude Code's Read and Codex's image viewer; JPEG to check live on both). An agy window is refused, as for
   `--attach` today.

**Alternatives:** the orchestrator passing `--attach` itself (less code, but the photos then depend on the model
remembering them, and need an exemption, a policy line and free-text tests); a separate Attachment record type (no
`desiredKeys` needed, but a new type, its own sweep, and no atomic save with its Command in the default zone).

**Gating:** bosun reports `compose: 2` (older phones check `>= 1`, so the bump is safe for them) and the relay adds
`composePhotos: 1` to the status it saves; the phone shows + only when both say yes. The contract fixtures follow
(`tools/contract_samples.py`).

**Open questions for the owner** (for task:2026-12-08/1amcsr): whether the orchestrator itself should see the
photos (today it would stop at a Read prompt); how long `phone-attachments/` is kept and what prunes it (a forget
of a person does not reach photos); the limits (count, size, quality) and whether originals are ever sent; what an
item handed to an agy window gets; whether the relay clears the photos from iCloud once bosun has them, and how a
photo compose to a Mac that never comes back expires.

## Decisions

- **The look: the card** (decided 2026-12-08, decision:task:2026-12-08/kpgg7q/szqyv0), over the row.
- **Photos: later** (decided 2026-12-08, decision:task:2026-12-08/kpgg7q/enmy3d): the composer now without +, room
  kept for it at the tool row's left end; photos end to end as above in task:2026-12-08/1amcsr.
- **Photos leave iCloud once bosun has them** (decided 2026-12-08, decision:task:2026-12-08/1amcsr/69hs22): the
  relay clears them in the finish's save.
- **4 photos, 2048 px, no originals** (decided 2026-12-08, decision:task:2026-12-08/1amcsr/bmrgej).
- **The orchestrator reads them to route** (decided 2026-12-08, decision:task:2026-12-08/1amcsr/f7krmk): its
  settings allow reading `phone-attachments/`, and the event names the folder. No policy line yet: wording the
  orchestrator acts on needs the paid free-text tests first.
- **agy refused; pick Claude or Codex** (decided 2026-12-08, decision:task:2026-12-08/1amcsr/hv7645): `bosun
  delegate` refuses an item with photos for an `agy` window.
- **Kept until 14 days after the item ends** (decided 2026-12-08, decision:task:2026-12-08/1amcsr/en84fd): the
  morning's prune.
