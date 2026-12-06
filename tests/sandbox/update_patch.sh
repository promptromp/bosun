#!/bin/bash
# Usage: tests/sandbox/update_patch.sh [--failing | --again] <copy of bosun>
#
# Makes "the next version" of bosun out of a copy of it, for the update's tests (tests/smoke.sh,
# "bosun update"): the ledger's format goes up by one (from the copy's, N, to N+1), with the migration
# that takes it there added to the copy's own, one line
# of the orchestrator's policy changes, the repo sessions' hook settings change (their Stop hook's
# timeout, so each repo window's launch changed and the update restarts it), and the format's digest
# is recorded under N+1 (tests/unit/test_store_formats.py). Only the copy changes; commit it to have the
# new version.
#
# The migration records the field `update_patch` in ledger.json, stamped as a write saves it, so the
# ledger still passes its own check. On the real data, never on a rehearsal's copy, it first sleeps
# UPDATE_PATCH_SLEEP seconds (default 0): bosun itself has no such pause, so this is how a test acts
# while writes are paused.
#   --failing  the migration changes ledger.json, then fails, on the real data only (the rehearsal's
#              copy passes): a failure inside the freeze, which the update puts back
#   --again    the version after the next one: all of the next one (the ledger's format N+1 among it), and
#              another line of policy.md changed, so that it is a version of its own that reads the data as
#              the next one does: an update to it changes nothing a version reads the data by, and going back
#              over it restores nothing (bosun update --back)
set -euo pipefail

usage() { awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; }
FAILING=0
AGAIN=0
case "${1:-}" in
  --failing)
    FAILING=1
    shift
    ;;
  --again)
    AGAIN=1
    shift
    ;;
esac
case "${1:-}" in
  -h | --help)
    usage
    exit 0
    ;;
  "")
    usage >&2
    exit 2
    ;;
esac
TREE="$1"
[ -f "$TREE/lib/ledger.py" ] || {
  echo "update_patch.sh: $TREE is not a copy of bosun" >&2
  exit 2
}

python3 - "$TREE" "$FAILING" "$AGAIN" <<'PY'
import re
import sys
from pathlib import Path

tree, failing, again = Path(sys.argv[1]), sys.argv[2] == "1", sys.argv[3] == "1"


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"update_patch.sh: {path} does not hold {old!r} once")
    path.write_text(text.replace(old, new))


found = re.search(r"^LEDGER_FORMAT = (\d+)$", (tree / "lib" / "ledger.py").read_text(), re.MULTILINE)
if not found:
    raise SystemExit("update_patch.sh: lib/ledger.py sets no LEDGER_FORMAT")
old, new = int(found.group(1)), int(found.group(1)) + 1
replace_once(tree / "lib" / "ledger.py", f"\nLEDGER_FORMAT = {old}\n", f"\nLEDGER_FORMAT = {new}\n")

fail = (
    '    if not rehearsal:\n'
    '        raise MigrationError("update_patch: the migration of the ledger failed on purpose")\n'
    if failing
    else ""
)
migration = f'''def _update_patch(ctx: Context) -> int:
    """tests/sandbox/update_patch.sh: the ledger from format {old} to {new}, the field update_patch added."""
    import json as _json
    import os as _os
    import time as _time

    rehearsal = ctx.state_dir.parent.name == "rehearsal"
    if not rehearsal:
        _time.sleep(float(_os.environ.get("UPDATE_PATCH_SLEEP") or 0))
    path = ctx.state_dir / "ledger.json"
    data = _json.loads(path.read_text())
    saved = ledger.ledger_changes.JOURNAL in data and not ledger.edited_outside(data)
    data["update_patch"] = "migrated"
    if saved:
        ledger.stamp(data, ledger.saved_position(data))
    path.write_text(_json.dumps(data, indent=2, sort_keys=True))
{fail}    return len(data.get("items", {{}}))


REGISTRY = (*REGISTRY, Migration("ledger", {old}, {new}, _update_patch, "{{n}} items migrated"))


'''
anchor = "# Each store's format in this code, in the order they are migrated (the lock order).\n"
replace_once(tree / "lib" / "migrations.py", anchor, migration + anchor)

replace_once(
    tree / "lib" / "common.sh",
    '    signal_hook_settings "$1"\n    bridge_hook_settings "$1"\n',
    '    signal_hook_settings "$1" | jq -c \'.hooks.Stop[0].hooks[0].timeout = 11\'\n    bridge_hook_settings "$1"\n',
)

policy = tree / "orchestrator" / "policy.md"
lines = policy.read_text().splitlines(keepends=True)
lines[0] = lines[0].rstrip("\n") + (" (the version after the next one)\n" if again else " (the next version)\n")
policy.write_text("".join(lines))

sys.path.insert(0, str(tree / "lib"))
import ledger  # noqa: E402  (the patched copy's)

digests = tree / "tests" / "unit" / "test_store_formats.py"
text = digests.read_text()
start = text.index('    "ledger": {\n')
end = text.index("    },\n", start)
entry = f'        {new}: "{ledger.format_digest()}",  # pragma: allowlist secret\n'
digests.write_text(text[:end] + entry + text[end:])
PY
