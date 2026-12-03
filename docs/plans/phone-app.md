# The phone app, into bosun: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** bosun's iPhone companion app, now in its own proof-of-concept repository, lives in this repository under
`phone/`, linted and tested like `app/`, built by CI, and still uploadable to TestFlight by its owner, with no
personal or account value committed.

**Architecture:** One fresh snapshot of the proof of concept (its commit `c626851`), cleaned in a scratch folder
before its first commit here, so that no commit of this branch ever holds what the cleaning removed. Every
identifier the app is signed and run with comes from `app/publisher.json` through one small tool
(`tools/phone_identity.py`), with fixed suffixes in a tracked xcconfig; the signing keys come from environment
variables the owner sets. `phone/build.sh` replaces the proof of concept's Makefile, as `app/build.sh` does for the
menu bar app.

**Tech stack:** Swift 6 (SwiftUI, ActivityKit, CloudKit, App Intents), xcodegen, SwiftPM for the shared codec's
tests, bash 3.2, Python 3 standard library, GitHub Actions on a hosted macOS runner.

**Spec:** the design approved in conversation on 2026-12-03, restated under "Approved design" below. The app's own
design is the proof of concept's MVP spec (`docs/superpowers/specs/2026-12-02-companion-mvp-design.md` in its
checkout); Task 8 turns it into `docs/design/phone.md`.

## Approved design

- **Where:** `phone/` holds the app, its three extensions, the shared code, the stand-in Mac (`Probe`), the UI
  tests, the CloudKit schema and the build script. One pull request, through the merge queue. The proof-of-concept
  checkout stays on the owner's Mac as the archive; its history does not come over.
- **Identifiers:** read from `app/publisher.json` (its `bundle_id` and `team_id`), with fixed suffixes. The iCloud
  container keeps its `.poc` name for now, so the owner's TestFlight app and its data carry on.
- **Signing and upload:** the App Store Connect key comes from environment variables the owner sets. Nothing in the
  repository names another project or a key.
- **Rules:** the same Swift lint limits as `app/`; files over the limits are split. `phone/` gets its rules in the
  test selection, smoke, VM and spelling checks; the secrets and forbidden-terms hooks see everything that comes in.
- **CI:** a `phone` job on macOS, run only when `phone/` (or what it is built from) changes: the shared code's unit
  tests and an unsigned simulator build. The UI tests stay a local run.
- **Docs:** a guide `docs/phone-app.md`, a design note `docs/design/phone.md`, both in the site's nav and the README.
- **Later, not here:** one Swift package of the record format shared with bosun.app, the product container, a
  TestFlight upload from CI, CodeQL over `phone/`.
- **The owner's two requirements:** nothing personal or sensitive is committed; CI passes and a TestFlight upload
  from the new place works.

## Global constraints

- `app/publisher.json`'s `bundle_id` and `team_id` appear in no tracked file but that one, also not inside a
  longer id. Docs write `<bundle_id>`.
- The identifiers stay exactly the proof of concept's, from `<bundle_id>`: app `<bundle_id>.phone`, extensions
  `<bundle_id>.phone.notify`, `<bundle_id>.phone.intents`, `<bundle_id>.phone.activity`, UI tests
  `<bundle_id>.phone.uitests`, stand-in Mac `<bundle_id>.probe`, app group `group.<bundle_id>.phone`, container
  `iCloud.<bundle_id>.poc`, `CLOUDKIT_ENV = Production`, `MARKETING_VERSION = 0.1`.
- Deployment targets iOS 18.0 and macOS 15.0, `SWIFT_VERSION` 6.0, Swift 6 language mode: unchanged.
- Never committed, in files or commit messages: a home path (`/Users/<name>`), a person's name or email, an App
  Store Connect key, key id, issuer id or key path, a provisioning profile, a `.p8` file, a device name, or the name
  of any other project of the owner's. The forbidden-terms hook (`tools/forbidden_terms.py`) passes on every file
  and message; it flags one ordinary word the proof of concept uses for items set aside for later, so write "set
  aside" or "left for later" instead and rerun the hook.
- Swift: `app/.swift-format` (2 spaces, 110 columns) and `app/.swiftlint.yml`'s limits (cyclomatic 10, function
  body 60, type body 300, file 400, names of 2+ characters except `id`, `force_unwrapping` an error outside tests),
  linted with the SwiftLint version `app/Package.resolved` pins. A limit that trips is met by splitting, never by
  raising it; a finding is suppressed only inline with why.
- Shell: bash 3.2 (`CLAUDE.md`, Gotchas), shellcheck `-S style`, shfmt, `tools/shell_complexity.py`. Python:
  ruff, mypy `--strict`, complexipy, lizard.
- Subagents never sign, archive, export or upload, and never touch App Store Connect, iCloud, the CloudKit Console
  or the owner's keys; the coordinator steps do that. Never read `~/.config/bosun` (the forbidden-terms hook reads
  its list itself). Never run `bin/bosun` against the real HOME, `install.sh`, `get.sh` or `bosun
  init|update|uninstall`.
- The proof-of-concept checkout (`$POC`, whose path the coordinator gives) is read-only for this plan, except in
  coordinator step C2.
- No `--no-verify`, no `SKIP=`, no bare `git stash`, no `git clean`. Commits end with the attribution line the
  session gives.

## Review focus

1. **A fresh clone** (no `Config/Publisher.xcconfig`, no `Config/Local.xcconfig`, no `.xcodeproj`) builds with
   `phone/build.sh sim`: the identity is made first. Task 2 checks it from a new detached worktree.
2. **A missing or malformed `app/publisher.json`** stops the build with the key's name and leaves no half-written
   file behind, and an earlier good file untouched. Task 1's tests.
3. **The identifiers carry over:** every target's bundle id, app group, container and CloudKit environment equal
   the proof of concept's, or the owner's installed app stops updating or loses its data. Task 2 compares the build
   settings of both checkouts, printing only same or different.
4. **A later upload is accepted:** build numbers rise across uploads from any branch and from `main`. Task 6's
   check of `phone/build.sh build-number`.
5. **Signing without its variables** stops before archiving, names the missing variable, and prints no value.
   Task 6's check.

---

### Task 1: The identity tool

**Files:**

- Create: `tools/phone_identity.py`, `tests/unit/test_phone_identity.py`, `tests/unit/test_publisher_values.py`
- Modify: `pyproject.toml` (`impacted_map`)

**Interfaces:**

- Produces: `python3 -I tools/phone_identity.py xcconfig --out <path> [--publisher <path>]` and
  `python3 -I tools/phone_identity.py export-options --method {app-store-connect,developer-id} --out <path>
  [--publisher <path>]`, standard library only (CI and the build script run it with the system `python3`). Exit 0
  silently; exit 2 with one line on stderr on a bad publisher file. `--publisher` defaults to
  `<repo>/app/publisher.json`.
- In the module: `Publisher` (frozen dataclass: `bundle_id: str`, `team_id: str`),
  `read_publisher(path: Path) -> Publisher`, `IdentityError(Exception)`, `xcconfig_text(p: Publisher) -> str`,
  `export_options_text(p: Publisher, method: str) -> str`, `write_atomically(path: Path, text: str) -> None`,
  `main(argv: Sequence[str] | None = None) -> int`.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_phone_identity.py`, loading the tool as the other
  `tests/unit` files load a `tools/` module (see `tests/unit/test_app_icons.py`), with a placeholder publisher
  `{"bundle_id": "com.example.bosun", "team_id": "EXAMPLE123", "releases": "..."}` in a temp folder:
  - `test_the_xcconfig_names_the_prefix_and_the_team`: `xcconfig_text` contains `"BUNDLE_PREFIX = com.example.bosun\n"`
    and `"DEVELOPMENT_TEAM = EXAMPLE123\n"`, and its first line starts with `// Made by tools/phone_identity.py`.
  - `test_a_bad_team_is_refused_by_its_key_not_its_value`: `team_id` `"bad"` raises `IdentityError` whose text
    contains `team_id` and not `bad`; the same for a `bundle_id` of `"nodots"`, and for each key missing.
  - `test_a_refusal_writes_nothing_and_keeps_the_last_good_file`: `main([... "xcconfig", "--out", out, "--publisher",
    bad])` returns 2; `out` does not exist; then with `out` holding `"old"`, it still holds `"old"`.
  - `test_export_options_are_a_plist_with_the_team`: `plistlib.loads` of `export_options_text(p,
    "app-store-connect")` gives `method` `app-store-connect`, `destination` `export`, `teamID` `EXAMPLE123`,
    `signingStyle` `automatic`, `manageAppVersionAndBuildNumber` `False`, `uploadSymbols` `True`; with
    `developer-id`, `method` `developer-id` and no `uploadSymbols` key.
  - `test_the_cli_writes_the_file_and_prints_nothing`: exit 0, stdout and stderr empty, file text equals
    `xcconfig_text`.

  And `tests/unit/test_publisher_values.py`, `test_no_tracked_file_but_the_publisher_names_its_ids`: for every
  path `git ls-files` lists except `app/publisher.json`, its bytes contain neither the real `bundle_id` nor the real
  `team_id`; a failure names the files, never the values.

- [ ] **Step 2: Run them to see them fail**

  Run: `uv run pytest tests/unit/test_phone_identity.py tests/unit/test_publisher_values.py -q`
  Expected: the identity tests fail (no module); the publisher test passes already (it guards what comes next).

- [ ] **Step 3: Implement `tools/phone_identity.py`**: `bundle_id` must match `^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$`,
  `team_id` `^[A-Z0-9]{10}$`; the plist through `plistlib.dumps`; the write through a temp file in the target's
  folder and `os.replace`. Its docstring says what reads it (`phone/build.sh`, CI) and that it never prints a value.

- [ ] **Step 4: Add the `impacted_map` lines** `tools/phone_identity.py=tests/unit/test_phone_identity.py` and
  `*=tests/unit/test_publisher_values.py` (it reads every tracked file), then run the tests and the rules' own
  tests.

  Run: `uv run pytest tests/unit/test_phone_identity.py tests/unit/test_publisher_values.py tests/unit/test_impacted_rules.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit** (the hooks run: ruff, mypy, complexity, the impacted unit tests)

  `git commit -m "The phone app's identity from app/publisher.json: tools/phone_identity.py, and a test that no other file names its ids"`

### Task 2: The snapshot, cleaned, built from the identity

**Files:**

- Create: `phone/` (from `$POC` at `c626851`, see Step 1), `phone/build.sh`, `phone/Config/Base.xcconfig`,
  `phone/.gitignore`, `tests/unit/test_phone_config.py`
- Modify: `phone/project.yml`, `pyproject.toml` (`impacted_map`), `tests/smoke_selection.txt`,
  `tests/vm_selection.txt`, `_typos.toml` only for real words

**Interfaces:**

- Consumes: Task 1's `tools/phone_identity.py xcconfig`.
- Produces: `phone/build.sh <command>`, usage in its header, run from anywhere (it `cd`s to its own folder):
  `gen` (identity, then `xcodegen generate --quiet`), `sim` (Debug, `generic/platform=iOS Simulator`,
  `CODE_SIGNING_ALLOWED=NO`), `mac` (the `BosunProbe` scheme, `generic/platform=macOS`, unsigned), `test` (`swift
  test --scratch-path .build/spm`), `uitest` (as the old Makefile's: `DEVICE` default `iPhone 17`, `DEVICE_ID`,
  `TEST_ARGS`, `BOSUN_SHOTS_DIR`, `BOSUN_SHOT_SUFFIX` passed as `TEST_RUNNER_…`), `ci` (`gen`, `sim`, `mac`),
  `clean`. Derived data in `phone/.build/`. The project is `phone/BosunPhone.xcodeproj` (project.yml `name:
  BosunPhone`); scheme and target names unchanged.
- `phone/Config/Base.xcconfig` (tracked) includes `Publisher.xcconfig` (made by `gen`, git-ignored) first, derives
  every id in the global constraints from `$(BUNDLE_PREFIX)`, sets `CLOUDKIT_ENV`, `MARKETING_VERSION` and
  `CURRENT_PROJECT_VERSION = 1`, and ends with `#include? "Local.xcconfig"` (git-ignored: a fork's own values).

- [ ] **Step 1: Make the snapshot in a scratch folder, not in the worktree**: `git -C "$POC" archive c626851 | tar
  -x -C <scratch>/phone`. Remove `docs/superpowers/`, `tools/` (its icon script comes back in Task 5, its signing
  wrapper never), `Resources/` (the logo is `docs/assets/logo.png` here), `README.md` (Task 8 writes the docs),
  `Makefile` and `Config/Local.xcconfig.example`. Then, still in scratch, until each prints nothing:
  - `uv run python tools/forbidden_terms.py <every file>` from this worktree, with paths relative to the scratch
    folder (absolute paths trip it on the folder's own name); reword each hit;
  - `grep -rIl` for `/Users/`, the publisher's `bundle_id` and `team_id` (read from `app/publisher.json` into a
    variable, never printed), `@`-addresses, and `with-asc-env`.

- [ ] **Step 2: Write the failing test** `tests/unit/test_phone_config.py`:
  `test_every_id_comes_from_the_prefix`: resolving `phone/Config/Base.xcconfig` with `BUNDLE_PREFIX =
  com.example.bosun` (a small `$(VAR)` substitution in the test, the includes skipped) gives `PHONE_BUNDLE_ID`
  `com.example.bosun.phone`, `NOTIFY_BUNDLE_ID` `com.example.bosun.phone.notify`, `INTENTS_BUNDLE_ID`
  `com.example.bosun.phone.intents`, `PROBE_BUNDLE_ID` `com.example.bosun.probe`, `CLOUDKIT_CONTAINER`
  `iCloud.com.example.bosun.poc`, `APP_GROUP` `group.com.example.bosun.phone`, `CLOUDKIT_ENV` `Production`,
  `MARKETING_VERSION` `0.1`; `test_the_includes_come_in_order`: the first include line names `Publisher.xcconfig`
  and the last line is `#include? "Local.xcconfig"`; `test_the_project_reads_base`: project.yml's `configFiles`
  maps Debug and Release to `Config/Base.xcconfig`. Add `phone/Config/*=tests/unit/test_phone_config.py` and
  `phone/project.yml=tests/unit/test_phone_config.py` to `impacted_map`. Run it to see it fail (no
  `phone/Config/Base.xcconfig` yet): `uv run pytest tests/unit/test_phone_config.py -q`.

- [ ] **Step 3: Write `phone/Config/Base.xcconfig`, `phone/.gitignore` (`.build/`, `.swiftpm/`, `*.xcodeproj/`,
  `Config/Publisher.xcconfig`, `Config/Local.xcconfig`, `DerivedData/`, `xcuserdata/`, `*.xcarchive`, `shots/`) and
  `phone/build.sh`**; point project.yml's `configFiles` at `Config/Base.xcconfig` and its header comment at
  `build.sh`. `build.sh` finds `xcodegen` on `PATH` and, missing, says `xcodegen is not installed (brew install
  xcodegen)` and exits 2. Then the test passes.

- [ ] **Step 4: Copy the scratch tree into `phone/` and give it its rules**: `phone/**` in `impacted_map` for
  `tests/unit/test_impacted_rules.py` (check whether `**` covers the depth, as `CLAUDE.md` says, or `app/`'s one
  line per depth is needed), `ignore phone/**` in `tests/smoke_selection.txt`, `none phone/**` in
  `tests/vm_selection.txt`.

  Run: `uv run pytest tests/unit/test_impacted_rules.py tests/unit/test_smoke_selection.py tests/unit/test_vm_selection.py tests/unit/test_phone_config.py tests/unit/test_publisher_values.py -q`
  Expected: all pass.

- [ ] **Step 5: Build and test it**

  Run: `phone/build.sh test && phone/build.sh sim && phone/build.sh mac`
  Expected: `Executed 164 tests, with 0 failures`; both builds exit 0.

- [ ] **Step 6: The identifiers carry over.** For the targets `BosunPhone`, `BosunPhoneNotify`,
  `BosunPhoneIntents`, `BosunPhoneActivity`, `BosunPhoneUITests` and `BosunProbe`, read
  `PRODUCT_BUNDLE_IDENTIFIER`, `CLOUDKIT_CONTAINER`, `APP_GROUP` and `CLOUDKIT_ENV` from `xcodebuild
  -showBuildSettings` in `$POC` (its `make gen` first) and in `phone/`, and print one line per target and key:
  `same` or `different`, never a value; and whether `phone/`'s `DEVELOPMENT_TEAM` equals the publisher's `team_id`.
  Expected: every line `same`. Put the script in the report, not in the repository.

- [ ] **Step 7: A fresh clone builds.** Commit (Step 8), then `git worktree add --detach <scratch>/fresh HEAD`
  and run `phone/build.sh sim` there; then `git worktree remove <scratch>/fresh`.
  Expected: it builds with no file but what git tracks.

- [ ] **Step 8: Commit** (all hooks pass: forbidden terms, secrets, typos, shellcheck, shfmt, the shell limits,
  bash 3.2)

  `git commit -m "phone/: the iPhone companion app, a snapshot of its proof of concept, built from app/publisher.json by phone/build.sh"`

### Task 3: Formatted, and SwiftLint's mechanical findings

**Files:**

- Create: `phone/.swift-format` (symlink to `../app/.swift-format`), `phone/.swiftlint.yml`,
  `phone/Tests/.swiftlint.yml` and `phone/UITests/.swiftlint.yml` (symlinks to `../../app/Tests/.swiftlint.yml`),
  `phone/Package.resolved`
- Modify: `phone/Package.swift`, every Swift file under `phone/` that a finding names

**Interfaces:**

- Produces: `phone/.swiftlint.yml` is `parent_config: ../app/.swiftlint.yml` with `included:` `Phone`,
  `PhoneActivity`, `PhoneIntents`, `PhoneNotify`, `Probe`, `Shared`, `Tests`, `UITests` and `excluded: .build`.
  `phone/Package.swift` depends on `SimplyDanny/SwiftLintPlugins` with `app/Package.swift`'s requirement, and
  `phone/Package.resolved` pins `app/Package.resolved`'s revision. The lint command, from `phone/`: `swift package
  plugin --allow-writing-to-package-directory swiftlint lint --strict`; the format check: `swift format lint
  --strict -r Phone PhoneActivity PhoneIntents PhoneNotify Probe Shared Tests UITests Package.swift`.

- [ ] **Step 1: Add the config files and the dependency; run the lint once** and confirm it reads the parent
  (a scratch run earlier found about 520 findings: about 450 `identifier_name`, 24 `opening_brace`, then the
  structural ones of Task 4). Expected: findings of the parent's rules; a count in the report.

- [ ] **Step 2: Format, nothing else**: `swift format format -i -r` over the paths above. Then `phone/build.sh test
  && phone/build.sh sim && phone/build.sh mac`. Commit: `git commit -m "phone/: formatted by swift-format with the
  repo's config, no other change"`

- [ ] **Step 3: Rename the short names** (`identifier_name`): each to the word it stands for in its scope (`s` for
  a status becomes `status`); never to another short form. A new name that shadows an outer one is chosen again.
  Then build and test as in Step 2. Commit: `git commit -m "phone/: names of two letters or more, as SwiftLint asks"`

- [ ] **Step 4: The other mechanical findings**: `opening_brace`, `force_unwrapping` outside the test folders,
  `line_length`, `optional_data_string_conversion` (`String(decoding: data, as: UTF8.self)`),
  `multiple_closures_with_trailing_closure` (`Button { } label: { }`), `empty_count`, and swift-format's two left
  (`OnlyOneTrailingClosureArgument`, `EndOfLineComment`). Build and test, then commit:
  `git commit -m "phone/: SwiftLint's and swift-format's remaining findings, short of the size limits"`

- [ ] **Step 5: Check what is left**

  Run: the lint command and the format check above.
  Expected: format clean; lint findings only of `file_length`, `type_body_length`, `function_body_length`,
  `cyclomatic_complexity` and `function_parameter_count`.

### Task 4: Within the size limits, and the hooks on

**Files:**

- Modify: the files Task 3's Step 5 lists (from the scratch run: `Shared/Codec/Records.swift`,
  `Shared/Phone/PhoneShared.swift`, `Phone/Sources/Voice.swift`, `Phone/Sources/PhoneModel.swift`,
  `Shared/Activity/CardControl.swift`, `Shared/Codec/CloudShared.swift`, `Tests/CodecTests/CodecTests.swift`,
  `Phone/Sources/BosunPhoneApp.swift`, `PhoneNotify/NotificationService.swift`, `Probe/main.swift`,
  `Shared/Codec/CardMode.swift`, `Shared/Codec/DemoData.swift`, `Shared/Codec/Lifecycle.swift`), new files beside
  them, `tools/swift_hook.sh`, `.pre-commit-config.yaml`, and CI's lint copy of it if there is one (`grep -rn
  fail_fast .github`)

**Interfaces:**

- Produces: `tools/swift_hook.sh <check> [app|phone]` (default `app`; `format`, `lint`, `test`), which `cd`s to
  that package and runs that package's format paths; hooks `swift-format-phone`, `swiftlint-phone` and
  `swift-test-phone` on `files: ^phone/`, each `tools/swift_hook.sh <check> phone`. The test hook runs `swift test
  -Xswiftc -warnings-as-errors` in `phone/`.

- [ ] **Step 1: Split by responsibility, in the same folder** (a file moved to another folder changes which
  target compiles it: project.yml lists folders, `Package.swift`'s codec target is `Shared/Codec`): one file per
  record type, per store, per test subject; extensions in files of their own; parameters past SwiftLint's count
  gathered into a struct; long functions into named steps. No behaviour changes. Build and test after each file
  (`phone/build.sh test && phone/build.sh sim && phone/build.sh mac`), one commit per split file or group:
  `git commit -m "phone/: <file> split by <what>, within the size limits"`.

- [ ] **Step 2: Run the UI tests** (about 13 minutes; check at 25 that it still runs)

  Run: `phone/build.sh uitest`
  Expected: every UI test passes (the proof of concept had 7 suites passing at `c626851`).

- [ ] **Step 3: The hooks**: `tools/swift_hook.sh` takes the package; three hooks for `phone/`. Then:

  Run: `uv run pre-commit run --all-files`
  Expected: every hook passes, the three new ones among them.

- [ ] **Step 4: Commit** `git commit -m "phone/: the Swift hooks for phone/, through tools/swift_hook.sh's package argument"`

### Task 5: The icons, made from bosun's logo

**Files:**

- Create: `tools/phone_icons.py` (from `$POC`'s `tools/make_icons.py`), `tests/unit/test_phone_icons.py`
- Modify: `phone/build.sh` (an `icons` command), `pyproject.toml` (`impacted_map`)

**Interfaces:**

- Produces: `uv run python tools/phone_icons.py [--logo docs/assets/logo.png] [--out phone]`, writing the three
  1024-pixel icons into `<out>/Phone/Resources/Assets.xcassets/AppIcon.appiconset/` and `KnotGlyph.png`, `@2x`,
  `@3x` into `<out>/Shared/Assets.xcassets/KnotGlyph.imageset/`, as before. Not executable, no shebang (it is run
  through `uv run python`).

- [ ] **Step 1: Write the failing tests**, skipped without Pillow as `tests/unit/test_app_icons.py` is: run into a
  temp folder, `test_the_three_icons_are_1024_square` (and `icon-1024.png` has no transparent pixel),
  `test_the_glyph_is_16_32_48_with_alpha`, `test_what_it_makes_is_what_is_committed` (pixel for pixel against
  `phone/`).

- [ ] **Step 2: Run them to see them fail**: `uv run pytest tests/unit/test_phone_icons.py -q` — no module.

- [ ] **Step 3: Bring the script over**, typed for mypy `--strict` and within the complexity limits, its default
  logo `docs/assets/logo.png`; `build.sh icons` runs it. Add `tools/phone_icons.py=tests/unit/test_phone_icons.py`
  and the icon folders' `=tests/unit/test_phone_icons.py` lines to `impacted_map`.

- [ ] **Step 4: Run them to see them pass**, and `git status` shows no icon changed.

- [ ] **Step 5: Commit** `git commit -m "tools/phone_icons.py: the phone app's icons and glyph from bosun's logo"`

### Task 6: Signing and upload

**Files:**

- Modify: `phone/build.sh`

**Interfaces:**

- Consumes: Task 1's `export-options`.
- Produces: `phone/build.sh archive|upload|probe-signed|build-number`. Signing reads `APPLE_API_KEY_PATH`,
  `APPLE_API_KEY_ID` and `APPLE_API_ISSUER_ID` (the names `release-app.yml` uses for its key), checks each before
  anything else (a missing one: `<NAME> is not set`, exit 2; no file at the path: `no key file at
  APPLE_API_KEY_PATH`, exit 2), and never prints a value or runs with `set -x`. The team comes from
  `Config/Publisher.xcconfig`, never from the command line. The build number is the UTC time, `date -u
  +%Y%m%d.%H%M` (two integers, above the proof of concept's last build 53, rising from any branch); `archive` and
  `probe-signed` pass it as `CURRENT_PROJECT_VERSION`. `upload` = archive, export with `export-options --method
  app-store-connect` into `.build/export/`, `xcrun altool --upload-app -t ios --apiKey --apiIssuer`, as the old
  Makefile did; `probe-signed` exports with `--method developer-id`.

- [ ] **Step 1: Write the commands** from the old Makefile's (`$POC`'s `Makefile`, `archive` through
  `probe-signed`), with the variables above.

- [ ] **Step 2: Check the refusals and the number** (nothing is signed or uploaded)

  Run: `env -u APPLE_API_KEY_PATH -u APPLE_API_KEY_ID -u APPLE_API_ISSUER_ID phone/build.sh upload; echo "exit=$?"`
  Expected: `APPLE_API_KEY_PATH is not set` (or the first missing one), `exit=2`, no `xcodebuild` started.
  Run: `APPLE_API_KEY_PATH=/nonexistent APPLE_API_KEY_ID=x APPLE_API_ISSUER_ID=y phone/build.sh upload; echo "exit=$?"`
  Expected: `no key file at APPLE_API_KEY_PATH`, `exit=2`.
  Run: `phone/build.sh build-number | grep -Ex '[0-9]{8}\.[0-9]{4}'`
  Expected: one line.

- [ ] **Step 3: Commit** `git commit -m "phone/build.sh: archive, upload and the stand-in's Developer ID build, the key from APPLE_API_* and the build number from the clock"`

### Task 7: CI's phone job

**Files:**

- Modify: `.github/workflows/ci.yml`, `.github/rulesets/main.json`

**Interfaces:**

- Produces: the `changes` job's output `phone`: `true` off pull requests and merge groups, and when a changed file
  is under `phone/`, or is `tools/phone_identity.py`, `tools/swift_hook.sh`, `app/publisher.json`,
  `app/.swift-format`, `app/.swiftlint.yml`, `app/Tests/.swiftlint.yml`, `.github/workflows/ci.yml` or under
  `.github/actions/setup-uv/`. A job `phone`, `needs: changes`, `if: needs.changes.outputs.phone == 'true'`,
  `runs-on: macos-26` (its default Xcode has the iOS 26 SDK the app needs; `macos-latest` may not), `timeout-minutes:
  30`, `persist-credentials: false`. Steps: print `xcodebuild -version` and fail in one line below Xcode 26;
  install xcodegen at the version `xcodegen --version` gives on the owner's Mac, from its GitHub release's
  `xcodegen.zip`, checked against the SHA-256 the release lists (`gh api repos/yonaskolb/XcodeGen/releases/tags/<tag>
  --jq '.assets[] | select(.name=="xcodegen.zip") | .digest'`; VERSION and SHA256 bumped together, as gitleaks'),
  onto `$GITHUB_PATH`; in `phone/`, `swift test -Xswiftc -warnings-as-errors`, the lint command, the format check;
  then `phone/build.sh ci`. `phone` added to the ruleset's required checks in `main.json` (applied after the merge,
  in C4).

- [ ] **Step 1: Write the job and the output.**

- [ ] **Step 2: Check the workflow**

  Run: `uv run pre-commit run actionlint --all-files && uv run pre-commit run zizmor --all-files`
  Expected: both pass. (The job itself runs on the pull request, C3.)

- [ ] **Step 3: Commit** `git commit -m "CI: a phone job on macOS when phone/ or what it is built from changes, and it in the ruleset's list"`

### Task 8: The docs

**Files:**

- Create: `docs/phone-app.md`, `docs/design/phone.md`
- Modify: `docs/development.md`, `mkdocs.yml` (`nav`), `README.md`, `CLAUDE.md`, `ROADMAP.md` if it names a phone
  or companion item

**Interfaces:**

- Consumes: the commands and variables of Tasks 2, 5 and 6; `$POC`'s README, MVP spec and
  `docs/superpowers/followups/2026-12-03-companion-build-2.md` as sources (read, not copied: no ids, no forbidden
  word, no other project's name).

- [ ] **Step 1: Write them**:
  - `docs/phone-app.md` (the guide): what the app does (Waiting, History, Macs, Settings, the Lock Screen card,
    Siri and AirPods), who can have it today (its owner, through TestFlight), the stand-in Mac, and that requests
    and answers stay in the user's own iCloud private database.
  - `docs/design/phone.md` (the design note): the records and their zones and subscriptions, card mode and its
    one-alert rule, the waiting rules, where the ids come from (a table in `<bundle_id>` form), what is not built
    (bosun's Mac side does not send yet; the product container; upload from CI; the shared Swift package; CodeQL
    over `phone/`), and the follow-ups for the next build.
  - `docs/development.md`: a section "The phone app" (`phone/build.sh`'s commands, xcodegen, the signing
    variables, uploading to TestFlight, the build number).
  - `mkdocs.yml`: the guide and the design note in `nav` (this plan is there already); `README.md`: the guide's row in the guide
    table and a sentence beside the menu bar app's; `CLAUDE.md`: a "Where things live" bullet for `phone/`
    (`build.sh`, `Config/Base.xcconfig`, `tools/phone_identity.py`, `tools/phone_icons.py`, the hooks, the CI job).

- [ ] **Step 2: Check them**

  Run: `uv run mkdocs build --strict && uv run python tools/check_links.py && uv run pre-commit run --all-files`
  Expected: all pass.

- [ ] **Step 3: Commit** `git commit -m "Docs: the phone app's guide and design note, building and uploading it, and its place in CLAUDE.md"`

### Coordinator steps (not for subagents)

- **C1, nothing sensitive:** over every file `git diff --name-only main...HEAD` lists and every message `git log
  --format=%B main..HEAD` holds: the forbidden-terms tool, a search for home paths, the owner's name and email, the
  other project's name, `.p8`, `AuthKey`, and the key id and issuer id (compared through the owner's wrapper,
  counts only); `detect-secrets` on the changed files; `gitleaks git --log-opts=main..HEAD` if it is installed (CI
  runs it either way).
- **C2, TestFlight from the new place:** the proof of concept's signing wrapper (in `$POC`, never pushed) also
  exports `APPLE_API_KEY_PATH`, `APPLE_API_KEY_ID` and `APPLE_API_ISSUER_ID`. From a detached worktree of the
  branch's head, with no other change: `<wrapper> phone/build.sh upload`; wait for processing (`VALID`, internal
  testing); the owner installs it and finds Waiting and History as before (same container) and the card working.
- **C3, the pull request:** with the owner's go, push and open it (what changed in which docs, the body's last line
  the session's); watch CI to green, the `phone` job included, allowing one round for the runner's Xcode.
- **C4, the required check:** after the merge, with the owner's go, apply `.github/rulesets/main.json` (`gh api -X
  PUT repos/{owner}/{repo}/rulesets/<id> --input .github/rulesets/main.json`).
