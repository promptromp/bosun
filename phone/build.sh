#!/bin/bash
# Usage: phone/build.sh <command>
#
# Builds bosun's iPhone companion app and the relay (BosunRelay, which carries the Mac's report and the phone's
# answers and commands through iCloud, and keeps the old stand-in's test commands),
# from anywhere: it works in its own folder. Everything but archive, upload and relay is unsigned and
# needs no account (the first `test` fetches SwiftLint's plugin through SwiftPM, so it needs the network); those
# three are the owner's, for a TestFlight upload and the Developer ID build of the relay.
#
#   gen      the identity (Config/Publisher.xcconfig, from app/publisher.json by tools/phone_identity.py),
#            then the Xcode project BosunPhone.xcodeproj from project.yml with xcodegen
#   sim      gen, then the app for the Simulator (Debug, unsigned)
#   mac      gen, then BosunRelay for macOS (Debug, unsigned)
#   test     the shared codec's tests with swift test (no Xcode project needed)
#   uitest   gen, then the UI tests in the Simulator, in demo mode, unsigned. DEVICE names the simulator
#            (default "iPhone 17"), DEVICE_ID picks one by id instead, TEST_ARGS adds xcodebuild arguments,
#            BOSUN_SHOTS_DIR (an absolute folder) has the screenshot tests write their images there, with
#            BOSUN_SHOT_SUFFIX in their names
#   layout   gen, then the layout checks (LayoutStressUITests, docs/design/phone-layout.md): every screen in the
#            stress fixture at the default and the largest text size, on an iPhone SE and in an iPad's narrow
#            column (simulators "bosun Layout iPhone SE" and "bosun Layout iPad", made the first time; LAYOUT_PHONE
#            and LAYOUT_PAD name others, for a second worktree's run beside the first). About 20
#            minutes; exit 1 on a fault. A phone pull request that changes what a screen shows is ready once this
#            passed and the gallery was sent
#   gallery  gen, then a picture of every screen in the stress fixture (GalleryUITests): the iPhone SE at both
#            text sizes, light and dark, the iPad full screen and in its narrow column, the clock at 9:41; then
#            one page of them (tools/phone_gallery.py) at .build/gallery/<UTC time>/gallery.html, whose path it
#            prints last. About 25 minutes; exit 1, with the page made, when a picture failed or is not in the
#            appearance its name says (a dark one that is light)
#   icons    the app icons, the knot glyph and the launch screen again from docs/assets/logo.png (tools/phone_icons.py)
#   ci       gen, then the app and its UI tests compiled for the Simulator (build-for-testing, not run), checked
#            to name no iCloud container (sim, uitest and ci build without one), then mac
#   build-number  prints the build number: the UTC date and time, <YYYYMMDD>.<HHMM without leading zeros>
#            (20261203.905 at 09:05, 20261203.5 at 00:05), so that it rises as a number's parts do
#   archive  gen, then the signed iOS archive of the app into .build/archive/BosunPhone.xcarchive
#   upload   archive, export it for App Store Connect into .build/export/, then upload the .ipa to TestFlight
#   relay    gen, then BosunRelay archived and exported Developer ID signed into .build/export-relay/. The
#            export is manual: the local Developer ID Application certificate and the provisioning profile
#            named by BOSUN_RELAY_PROFILE (exit 2 naming the variable when it is unset); it takes no
#            -allowProvisioningUpdates, since the key cannot use Apple's cloud-managed certificate.
#            The three signing commands read the App Store Connect API key from APPLE_API_KEY_PATH (the .p8
#            file), APPLE_API_KEY_ID and APPLE_API_ISSUER_ID, and check them first (exit 2 naming the
#            variable, never its value). The team comes from Config/Publisher.xcconfig. No value is printed.
#            upload's altool looks for AuthKey_<id>.p8 in API_PRIVATE_KEYS_DIR or its own folders: when that is
#            unset and the key file has exactly that name, its folder is named for the upload call only.
#   clean    removes what the commands made: .build, the project and the identity
#
# Every identifier is derived from app/publisher.json (Config/Base.xcconfig); a git-ignored
# Config/Local.xcconfig overrides them for a fork. Builds go to phone/.build.
# Exit status: 0 done, 1 failed (test and uitest: swift's or xcodebuild's own status), 2 usage, xcodegen
# missing, or a signing variable missing.
set -Eeuo pipefail

PHONE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="BosunPhone.xcodeproj"
DERIVED=".build/DerivedData"
UITEST_DERIVED=".build/DerivedUITests"
ARCHIVE=".build/archive/BosunPhone.xcarchive"
EXPORT=".build/export"
RELAY_ARCHIVE=".build/archive/BosunRelay.xcarchive"
RELAY_EXPORT=".build/export-relay"
# An unsigned build: no signing, and no iCloud container in its Info.plists (BosunContainerID empty), since without
# the entitlement creating a CKContainer traps, and the system may start the app (a snapshot after a change of
# appearance) without the demo flag that keeps it from CloudKit. Every CloudKit call checks for an empty id.
UNSIGNED=(CODE_SIGNING_ALLOWED=NO CLOUDKIT_CONTAINER=)

die() {
  echo "phone/build.sh: $*" >&2
  exit 1
}

die_usage() {
  echo "phone/build.sh: $*" >&2
  echo "Usage: phone/build.sh gen|sim|mac|test|uitest|layout|gallery|icons|ci|build-number|archive|upload|relay|clean" >&2
  exit 2
}

gen() {
  command -v xcodegen >/dev/null 2>&1 || {
    echo "phone/build.sh: xcodegen is not installed (brew install xcodegen)" >&2
    exit 2
  }
  python3 -I ../tools/phone_identity.py xcconfig --out Config/Publisher.xcconfig ||
    die "cannot make Config/Publisher.xcconfig from app/publisher.json"
  xcodegen generate --quiet || die "xcodegen failed"
}

# build <scheme> <destination> <what it made>: an unsigned Debug build into .build/DerivedData.
build() {
  local scheme="$1" destination="$2" made="$3"
  xcodebuild build -quiet -project "$PROJECT" -scheme "$scheme" -configuration Debug \
    -destination "$destination" -derivedDataPath "$DERIVED" "${UNSIGNED[@]}" ||
    die "xcodebuild could not build $scheme"
  echo "built $PHONE_DIR/$DERIVED/Build/Products/$made"
}

build_sim() {
  build BosunPhone 'generic/platform=iOS Simulator' Debug-iphonesimulator/BosunPhone.app
}

# build_sim_and_tests: the app and the UI tests compiled for the Simulator, unsigned; the tests are not run.
build_sim_and_tests() {
  xcodebuild build-for-testing -quiet -project "$PROJECT" -scheme BosunPhone -configuration Debug \
    -destination 'generic/platform=iOS Simulator' -derivedDataPath "$DERIVED" "${UNSIGNED[@]}" ||
    die "xcodebuild could not build BosunPhone and its UI tests"
  no_container "$DERIVED/Build/Products/Debug-iphonesimulator/BosunPhone.app"
  echo "built $PHONE_DIR/$DERIVED/Build/Products/Debug-iphonesimulator/BosunPhone.app (and its UI tests)"
}

# no_container <app>: the unsigned app and its extensions name no iCloud container (UNSIGNED).
no_container() {
  local plist value
  for plist in "$1/Info.plist" "$1"/PlugIns/*.appex/Info.plist; do
    [ -f "$plist" ] || continue
    value="$(/usr/libexec/PlistBuddy -c 'Print :BosunContainerID' "$plist" 2>/dev/null || true)"
    [ -z "$value" ] || die "an unsigned build names an iCloud container in ${plist#"$PHONE_DIR"/}"
  done
}

build_mac() {
  build BosunRelay 'generic/platform=macOS' Debug/BosunRelay.app
}

unit_tests() {
  swift test --scratch-path .build/spm
}

icons() {
  (cd "$PHONE_DIR/.." && uv run python tools/phone_icons.py) || die "cannot make the icons"
}

uitest() {
  local destination extra=()
  gen
  if [ -n "${DEVICE_ID:-}" ]; then
    destination="id=$DEVICE_ID"
  else
    destination="platform=iOS Simulator,name=${DEVICE:-iPhone 17}"
  fi
  # TEST_ARGS is a list of xcodebuild arguments, split on spaces as make did.
  # shellcheck disable=SC2206 # the split is the point
  [ -z "${TEST_ARGS:-}" ] || extra=($TEST_ARGS)
  TEST_RUNNER_BOSUN_SHOTS_DIR="${BOSUN_SHOTS_DIR:-}" TEST_RUNNER_BOSUN_SHOT_SUFFIX="${BOSUN_SHOT_SUFFIX:-}" \
    xcodebuild test -project "$PROJECT" -scheme BosunPhone -configuration Debug -destination "$destination" \
    -derivedDataPath "$UITEST_DERIVED" "${UNSIGNED[@]}" ${extra[@]+"${extra[@]}"}
}

# LAYOUT_PHONE and LAYOUT_PAD name other simulators, so that two worktrees' checks can run side by side.
LAYOUT_PHONE="${LAYOUT_PHONE:-bosun Layout iPhone SE}"
LAYOUT_PAD="${LAYOUT_PAD:-bosun Layout iPad}"
# The iPad's narrow Split View column, in points (the app's -bosunWidth stand-in for a window the Simulator cannot
# resize).
NARROW=320

# layout_sim <name> <device type>: the simulator's id, made the first time on the newest iOS runtime.
layout_sim() {
  local name="$1" type="$2" id
  # The line is "    <name> (<id>) (<state>)": the id is the first UUID on it.
  id="$(xcrun simctl list devices available | grep -F "    $name (" |
    grep -oE '[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}' | head -n 1)" || true
  if [ -z "$id" ]; then
    id="$(xcrun simctl create "$name" "com.apple.CoreSimulator.SimDeviceType.$type")" ||
      die "cannot make the simulator $name"
  fi
  echo "$id"
}

# layout_build: the app and its UI tests once, for test-without-building on each simulator.
layout_build() {
  gen
  xcodebuild build-for-testing -quiet -project "$PROJECT" -scheme BosunPhone -configuration Debug \
    -destination 'generic/platform=iOS Simulator' -derivedDataPath "$UITEST_DERIVED" "${UNSIGNED[@]}" ||
    die "xcodebuild could not build the UI tests"
}

# layout_run <simulator id> <width or empty> <label or empty> <gallery folder or empty> <tests...>
layout_run() {
  local id="$1" width="$2" label="$3" folder="$4" only=() test
  shift 4
  for test in "$@"; do only+=("-only-testing:BosunPhoneUITests/$test"); done
  TEST_RUNNER_BOSUN_LAYOUT_WIDTH="$width" TEST_RUNNER_BOSUN_GALLERY_LABEL="$label" \
    TEST_RUNNER_BOSUN_GALLERY_DIR="$folder" \
    xcodebuild test-without-building -project "$PROJECT" -scheme BosunPhone -configuration Debug \
    -destination "id=$id" -derivedDataPath "$UITEST_DERIVED" "${only[@]}"
}

layout() {
  local phone pad status=0
  phone="$(layout_sim "$LAYOUT_PHONE" iPhone-SE-3rd-generation)"
  pad="$(layout_sim "$LAYOUT_PAD" iPad-mini-A17-Pro)"
  layout_build
  layout_run "$phone" "" "" "" LayoutStressUITests || status=1
  layout_run "$pad" "$NARROW" "" "" LayoutStressUITests || status=1
  [ "$status" -eq 0 ] || die "the layout checks found faults (above, and in the result bundles under $UITEST_DERIVED)"
  echo "the layout checks passed on $LAYOUT_PHONE and in $LAYOUT_PAD's $NARROW-point column"
}

# clock_at_941 <simulator id>: booted, with the status bar a picture shows the same every time.
clock_at_941() {
  xcrun simctl boot "$1" 2>/dev/null || true
  xcrun simctl bootstatus "$1" >/dev/null || die "the simulator $1 did not boot"
  xcrun simctl status_bar "$1" override --time 9:41 --batteryState charged --batteryLevel 100 \
    --cellularBars 4 --wifiBars 3 || die "cannot set the status bar of $1"
}

gallery() {
  local phone pad folder status=0
  phone="$(layout_sim "$LAYOUT_PHONE" iPhone-SE-3rd-generation)"
  pad="$(layout_sim "$LAYOUT_PAD" iPad-mini-A17-Pro)"
  folder="$PHONE_DIR/.build/gallery/$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$folder"
  layout_build
  clock_at_941 "$phone"
  clock_at_941 "$pad"
  layout_run "$phone" "" iphone "$folder" GalleryUITests || status=1
  layout_run "$pad" "" ipad "$folder" GalleryUITests/testDefaultLight GalleryUITests/testDefaultDark || status=1
  layout_run "$pad" "$NARROW" ipad-narrow "$folder" GalleryUITests/testDefaultLight \
    GalleryUITests/testLargestLight || status=1
  (cd "$PHONE_DIR/.." && uv run python tools/phone_gallery.py "$folder") || die "cannot make the gallery page"
  [ "$status" -eq 0 ] || die "some pictures failed or are not in their appearance (above); the page has what was taken"
}

build_number() {
  local now
  now="$(date -u +%Y%m%d.%H%M)"
  echo "${now%.*}.$((10#${now#*.}))"
}

# require_signing_env: the three variables and the key file, before anything else. Names, never values.
require_signing_env() {
  local name
  for name in APPLE_API_KEY_PATH APPLE_API_KEY_ID APPLE_API_ISSUER_ID; do
    [ -n "${!name:-}" ] || {
      echo "phone/build.sh: $name is not set" >&2
      exit 2
    }
  done
  [ -f "$APPLE_API_KEY_PATH" ] || {
    echo "phone/build.sh: no key file at APPLE_API_KEY_PATH" >&2
    exit 2
  }
}

# asc_auth: the key's xcodebuild arguments, in ASC_AUTH. Called after require_signing_env; nothing echoes them.
asc_auth() {
  ASC_AUTH=(-authenticationKeyPath "$APPLE_API_KEY_PATH" -authenticationKeyID "$APPLE_API_KEY_ID"
    -authenticationKeyIssuerID "$APPLE_API_ISSUER_ID")
}

# archive_signed <scheme> <destination> <archive> <build number>: the team is in Config/Publisher.xcconfig.
archive_signed() {
  local scheme="$1" destination="$2" archive="$3" number="$4"
  rm -rf "$archive"
  xcodebuild archive -quiet -project "$PROJECT" -scheme "$scheme" -destination "$destination" \
    -archivePath "$archive" -derivedDataPath "$DERIVED" CURRENT_PROJECT_VERSION="$number" \
    -allowProvisioningUpdates "${ASC_AUTH[@]}" || die "xcodebuild could not archive $scheme"
  [ -d "$archive" ] || die "no archive was produced"
}

# export_signed <archive> <folder> <method> [<profile name>]: the options file (the team inside) is made by
# phone_identity.py. Developer ID is exported by hand with the named profile, so it takes no signing arguments.
export_signed() {
  local archive="$1" folder="$2" method="$3" profile="${4:-}" extra=()
  mkdir -p "$folder"
  if [ -n "$profile" ]; then
    extra=(--profile "$profile")
  fi
  python3 -I ../tools/phone_identity.py export-options --method "$method" --out "$folder/ExportOptions.plist" \
    ${extra[@]+"${extra[@]}"} || die "cannot make the export options from app/publisher.json"
  if [ "$method" = developer-id ]; then
    xcodebuild -exportArchive -archivePath "$archive" -exportPath "$folder" \
      -exportOptionsPlist "$folder/ExportOptions.plist" || die "xcodebuild could not export $archive"
  else
    xcodebuild -exportArchive -archivePath "$archive" -exportPath "$folder" \
      -exportOptionsPlist "$folder/ExportOptions.plist" -allowProvisioningUpdates "${ASC_AUTH[@]}" ||
      die "xcodebuild could not export $archive"
  fi
}

archive_app() {
  local number
  number="$(build_number)"
  archive_signed BosunPhone 'generic/platform=iOS' "$ARCHIVE" "$number"
  echo "archived $PHONE_DIR/$ARCHIVE (build $number)"
}

# altool_upload <ipa>: altool finds its key as AuthKey_<id>.p8 in API_PRIVATE_KEYS_DIR or its own folders, not by
# APPLE_API_KEY_PATH. Unless the folder is already set, a key file of that name has its folder named, for this call only.
altool_upload() (
  local dir
  if [ -z "${API_PRIVATE_KEYS_DIR:-}" ] && [ "$(basename "$APPLE_API_KEY_PATH")" = "AuthKey_${APPLE_API_KEY_ID}.p8" ]; then
    dir="$(cd "$(dirname "$APPLE_API_KEY_PATH")" && pwd)" && export API_PRIVATE_KEYS_DIR="$dir"
  fi
  xcrun altool --upload-app -f "$1" -t ios --apiKey "$APPLE_API_KEY_ID" --apiIssuer "$APPLE_API_ISSUER_ID"
)

upload_app() {
  local ipa
  archive_app
  rm -rf "$EXPORT"
  export_signed "$ARCHIVE" "$EXPORT" app-store-connect
  for ipa in "$EXPORT"/*.ipa; do break; done
  [ -f "$ipa" ] || die "no .ipa was exported"
  echo "exported $PHONE_DIR/$ipa"
  altool_upload "$ipa" || die "altool could not upload the build"
  echo "uploaded; it appears in App Store Connect > TestFlight after processing"
}

relay_signed() {
  local number
  number="$(build_number)"
  rm -rf "$RELAY_EXPORT"
  archive_signed BosunRelay 'generic/platform=macOS' "$RELAY_ARCHIVE" "$number"
  export_signed "$RELAY_ARCHIVE" "$RELAY_EXPORT" developer-id "$BOSUN_RELAY_PROFILE"
  [ -d "$RELAY_EXPORT/BosunRelay.app" ] || die "no BosunRelay.app was exported"
  echo "exported $PHONE_DIR/$RELAY_EXPORT/BosunRelay.app (build $number)"
  echo "run it: $PHONE_DIR/$RELAY_EXPORT/BosunRelay.app/Contents/MacOS/BosunRelay status"
}

# signed <command>: the variables first, then gen, then the command.
signed() {
  require_signing_env
  if [ "$1" = relay ]; then
    [ -n "${BOSUN_RELAY_PROFILE:-}" ] || {
      echo "phone/build.sh: BOSUN_RELAY_PROFILE is not set" >&2
      exit 2
    }
  fi
  gen
  asc_auth
  case "$1" in
    archive) archive_app ;;
    upload) upload_app ;;
    *) relay_signed ;;
  esac
}

clean() {
  rm -rf .build "$PROJECT" Config/Publisher.xcconfig
}

# absolute_key_path: a relative APPLE_API_KEY_PATH is the caller's, so it is made absolute before main changes folder.
absolute_key_path() {
  case "${APPLE_API_KEY_PATH:-}" in
    "" | /*) ;;
    *) APPLE_API_KEY_PATH="$PWD/$APPLE_API_KEY_PATH" ;;
  esac
}

main() {
  [ $# -eq 1 ] || die_usage "takes one command"
  absolute_key_path
  cd "$PHONE_DIR" || die "cannot enter $PHONE_DIR"
  case "$1" in
    gen) gen ;;
    sim)
      gen
      build_sim
      ;;
    mac)
      gen
      build_mac
      ;;
    test) unit_tests ;;
    uitest) uitest ;;
    layout | gallery) "$1" ;;
    icons) icons ;;
    ci)
      gen
      build_sim_and_tests
      build_mac
      ;;
    build-number) build_number ;;
    archive | upload | relay) signed "$1" ;;
    clean) clean ;;
    *) die_usage "unknown command: $1" ;;
  esac
}

main "$@"
