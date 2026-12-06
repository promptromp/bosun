# shellcheck shell=sh
# The installer's look in sh (docs/design/init.md, "The look"), for preflight.sh and install.sh: what
# lib/term_look.py says in Python, line for line (tests/unit/test_term_look.py holds them to it). A `==>`
# heading per phase, the detail under it dimmed, and a mark per line: ✓ there or done, ! for you to do,
# - for later, ✗ missing. Colour only for a person at a terminal (https://no-color.org), or when the parent
# showing these lines on one says so (BOSUN_COLOR=1); ASCII marks where the locale is not UTF-8. Plain sh.

# Decided once, as this file is sourced: inside the helpers' $(...) stdout is a pipe, never the terminal.
LOOK_COLOUR=0
if [ -z "${NO_COLOR:-}" ] && [ "${TERM:-}" != dumb ] && { [ -t 1 ] || [ "${BOSUN_COLOR:-}" = 1 ]; }; then
  LOOK_COLOUR=1
fi
look_colour() { [ "$LOOK_COLOUR" = 1 ]; }
look_utf8() {
  case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8* | *[Uu][Tt][Ff]8*) return 0 ;;
  esac
  return 1
}
# <code> <text>: <text> in the SGR colour <code> when colour is wanted.
look_paint() {
  if look_colour; then printf '\033[%sm%s\033[0m' "$1" "$2"; else printf '%s' "$2"; fi
}
# <unicode> <ascii>: the mark the locale can show.
look_mark() {
  if look_utf8; then printf '%s' "$1"; else printf '%s' "$2"; fi
}
look_heading() { # <text> [note]
  printf '%s %s' "$(look_paint '1;34' '==>')" "$(look_paint 1 "$1")"
  [ -z "${2:-}" ] || printf ' %s' "$(look_paint 2 "$(look_mark '·' '-') $2")"
  printf '\n'
}
look_line() { # <colour> <mark> <text>
  printf '    %s %s\n' "$(look_paint "$1" "$2")" "$3"
}
look_ok() { look_line 32 "$(look_mark '✓' '+')" "$1"; }
look_todo() { look_line 33 '!' "$1"; }
look_later() { look_line 2 '-' "$1"; }
look_fail() { look_line 31 "$(look_mark '✗' 'x')" "$1"; }
look_detail() { printf '    %s\n' "$(look_paint 2 "$1")"; }
