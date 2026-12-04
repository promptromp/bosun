#!/bin/sh
# One of a Swift package's checks, run from its folder: the menu bar app's (app/, the default) or the iPhone
# app's (phone/). The pre-commit hooks of .pre-commit-config.yaml, each on files under its package only. Only on
# a Mac: the menu bar app is AppKit and the phone app needs Apple's SDKs, which no other system has, and GitHub's
# Linux images do ship a `swift`, so CI's Linux `lint` job must not try. Off a Mac, or on a Mac without a Swift
# toolchain, it says so in one line and passes; CI's macOS `app` job runs the app's for real.
#
#   tools/swift_hook.sh format [app|phone]   swift format lint --strict over the package's folders (the
#                                            toolchain's swift-format, app/.swift-format; phone/'s is a link to it)
#   tools/swift_hook.sh lint [app|phone]     SwiftLint, through the SwiftLintPlugins command plugin the
#                                            package's Package.resolved pins
#   tools/swift_hook.sh test [app|phone]     swift test with warnings as errors (incremental: seconds)
#
# The coverage floor is `uv run python tools/swift_coverage.py` after `swift test --enable-code-coverage`.
#
# Several checkouts of this repository (git worktrees: parallel agents) run these at the same time, and SwiftPM
# keeps the clones and downloads of its dependencies in one cache for the whole Mac
# (~/Library/Caches/org.swift.swiftpm). Twice, in two worktrees, a resolve failed there with "'swiftlintplugins':
# Couldn't check out revision", and a rerun passed. So `swift package resolve`, the step the failure came from,
# runs holding a lock beside the cache (lib/run_locked.py), and the check then finds its dependencies in the
# checkout's own .build. The lock covers that resolve and nothing else: a build that has to resolve again later
# does not take it. A warm checkout resolves in about a second. The cache stays shared: a per-checkout
# --cache-path would download the 76 MB SwiftLint binary again for every worktree.
set -eu

usage() {
  echo "usage: swift_hook.sh format|lint|test [app|phone]" >&2
  exit 2
}

check=${1:-}
package=${2:-app}
case $package in
  app)
    name="the app"
    off_mac="the app is AppKit; CI's macOS app job runs it"
    no_swift="CI's app job runs it"
    ;;
  phone)
    name="the phone app"
    off_mac="it needs Apple's SDKs"
    no_swift="it needs Xcode"
    ;;
  *) usage ;;
esac
if [ "$(uname -s)" != Darwin ]; then
  echo "not a Mac: skipping $name's $check check ($off_mac)"
  exit 0
fi
if ! command -v swift >/dev/null 2>&1; then
  echo "swift is not installed: skipping $name's $check check ($no_swift)"
  exit 0
fi
# A git hook runs with git's variables for this repository (GIT_INDEX_FILE, GIT_DIR, ...), and SwiftPM's own git
# commands, which check its dependencies out under .build, took them: a checkout then used this repository's index
# ("'swiftlintplugins': Couldn't check out revision ...: unable to read tree"), and could write the dependency's
# files into it. That, not two resolves at once, was the failure the lock below was first added for. They go.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR \
  GIT_NAMESPACE GIT_PREFIX
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../$package"

# resolve: SwiftPM's dependencies in this checkout's .build, one resolve at a time on the Mac (see above). A
# resolve is tried once more, saying so, only when its error is a failed checkout (the failure seen; SwiftPM's
# apostrophe there is typographic, so the match is on the words after it). A wait for the lock that ran out
# (run_locked.py's BUSY, 75) or any other error fails at once, with the first error.
# The wait is SWIFT_HOOK_LOCK_WAIT seconds, 900 unless set (to try the fail-at-once path).
BUSY=75
resolve() {
  cache="${HOME:?}/Library/Caches/org.swift.swiftpm"
  mkdir -p "$cache"
  locked_resolve() {
    python3 "$here/../lib/run_locked.py" "$cache/bosun-resolve.lock" "${SWIFT_HOOK_LOCK_WAIT:-900}" \
      "another swift package resolve held $cache/bosun-resolve.lock for 15 minutes" -- swift package resolve
  }
  errors="$(mktemp)"
  status=0
  locked_resolve 2>"$errors" || status=$?
  cat "$errors" >&2
  if [ "$status" -ne 0 ] && [ "$status" -ne "$BUSY" ] && grep -q "check out revision" "$errors"; then
    echo "swift_hook.sh: swift package resolve failed to check a dependency out; trying once more" >&2
    status=0
    locked_resolve || status=$?
  fi
  rm -f "$errors"
  return "$status"
}

# format: swift format over the package's own folders (phone/'s are those of its .swiftlint.yml).
format() {
  case $package in
    app) set -- Sources Tests ;;
    phone) set -- Phone PhoneActivity PhoneIntents PhoneNotify Relay Shared Tests UITests ;;
  esac
  exec swift format lint --strict -r "$@" Package.swift
}

case $check in
  format) format ;;
  lint)
    resolve
    exec swift package plugin --allow-writing-to-package-directory swiftlint lint --strict
    ;;
  test)
    resolve
    exec swift test -Xswiftc -warnings-as-errors
    ;;
  *) usage ;;
esac
