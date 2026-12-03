#!/bin/bash
# Usage: phone/build.sh <command>
#
# Builds bosun's iPhone companion app and its stand-in Mac (BosunProbe), from anywhere: it works in its own
# folder. Nothing here signs or touches the network.
#
#   gen      the identity (Config/Publisher.xcconfig, from app/publisher.json by tools/phone_identity.py),
#            then the Xcode project BosunPhone.xcodeproj from project.yml with xcodegen
#   sim      gen, then the app for the Simulator (Debug, unsigned)
#   mac      gen, then BosunProbe for macOS (Debug, unsigned)
#   test     the shared codec's tests with swift test (no Xcode project needed)
#   uitest   gen, then the UI tests in the Simulator, in demo mode, unsigned. DEVICE names the simulator
#            (default "iPhone 17"), DEVICE_ID picks one by id instead, TEST_ARGS adds xcodebuild arguments,
#            BOSUN_SHOTS_DIR (an absolute folder) has the screenshot tests write their images there, with
#            BOSUN_SHOT_SUFFIX in their names
#   icons    the app icons and the knot glyph again from docs/assets/logo.png (tools/phone_icons.py, through uv)
#   ci       gen, sim and mac
#   clean    removes what the commands made: .build, the project and the identity
#
# Every identifier is derived from app/publisher.json (Config/Base.xcconfig); a git-ignored
# Config/Local.xcconfig overrides them for a fork. Builds go to phone/.build.
# Exit status: 0 done, 1 failed (test and uitest: swift's or xcodebuild's own status), 2 usage or xcodegen
# missing.
set -Eeuo pipefail

PHONE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="BosunPhone.xcodeproj"
DERIVED=".build/DerivedData"
UITEST_DERIVED=".build/DerivedUITests"

die() {
  echo "phone/build.sh: $*" >&2
  exit 1
}

die_usage() {
  echo "phone/build.sh: $*" >&2
  echo "Usage: phone/build.sh gen|sim|mac|test|uitest|icons|ci|clean" >&2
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
    -destination "$destination" -derivedDataPath "$DERIVED" CODE_SIGNING_ALLOWED=NO ||
    die "xcodebuild could not build $scheme"
  echo "built $PHONE_DIR/$DERIVED/Build/Products/$made"
}

build_sim() {
  build BosunPhone 'generic/platform=iOS Simulator' Debug-iphonesimulator/BosunPhone.app
}

build_mac() {
  build BosunProbe 'generic/platform=macOS' Debug/BosunProbe.app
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
    -derivedDataPath "$UITEST_DERIVED" CODE_SIGNING_ALLOWED=NO ${extra[@]+"${extra[@]}"}
}

clean() {
  rm -rf .build "$PROJECT" Config/Publisher.xcconfig
}

main() {
  [ $# -eq 1 ] || die_usage "takes one command"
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
    icons) icons ;;
    ci)
      gen
      build_sim
      build_mac
      ;;
    clean) clean ;;
    *) die_usage "unknown command: $1" ;;
  esac
}

main "$@"
