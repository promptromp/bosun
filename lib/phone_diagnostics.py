"""`bosun phone diagnostics` (task:2026-12-16/jwtfnb): the phone's diagnostics, sent from its Status page.

Only the relay runs it, as `bosun phone diagnostics --command <record> --json`, with the command's
arguments on standard input: a JSON object whose `bundle` is the phone's state as a JSON object (the
Status rows with iCloud's account, the outbox and what is in flight, the Retry outbox caption, the last
failed save, the Macs, the versions, the log's last lines). It is kept in $BOSUN_STATE_DIR/phone-
diagnostics/<record>.json, its strings redacted (the newest KEEP files stay), and the orchestrator is
told: a `phone-diagnostics` event with events on, else a phone message to its window. It is what the phone
saw, never my words: it approves nothing. A retry of the same record keeps the file it has and tells
nobody again. It prints one JSON object on every exit: {exit, file, repeat, error}. Exit 0: kept; 2:
usage; 4: refused (not a JSON object, or over BYTE_LIMIT); 5: kept, but the orchestrator could not be
told (its event not queued, or with events off no window or the message not taken)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import event_model
import events
import redact


OK = 0
USAGE = 2
REFUSED = 4
NOT_TOLD = 5
FOLDER = "phone-diagnostics"
# The most the bundle may take (the phone sends at most 48,000 bytes: `DiagnosticsBundle.byteLimit`).
BYTE_LIMIT = 64_000
KEEP = 20
COMMAND = re.compile(r"cmd-[A-Za-z0-9-]{1,80}")
EVENT = event_model.PHONE_DIAGNOSTICS

# Runs `bosun send --no-item <window> -` with the text as the relay's; whether send took it.
Deliver = Callable[[str, str], bool]


@dataclass(frozen=True)
class Result:
    exit: int
    file: str | None = None
    repeat: bool = False
    error: str | None = None

    def json(self) -> dict[str, Any]:
        return {"exit": self.exit, "file": self.file, "repeat": self.repeat, "error": self.error}


def parse(argv: Sequence[str], raw: str) -> tuple[str, dict[str, Any]] | Result:
    """The command record and the bundle, or why not (exit 2 for the arguments, 4 for the bundle)."""
    args = [arg for arg in argv if arg != "--json"]
    if (
        args[:1] != ["--command"]
        or len(args) != len(["--command", "<record>"])
        or not COMMAND.fullmatch(args[1])
    ):
        return Result(USAGE, error="usage: bosun phone diagnostics --command <cmd-record> [--json]")
    bundle = _bundle(raw)
    return bundle if isinstance(bundle, Result) else (args[1], bundle)


def _bundle(raw: str) -> dict[str, Any] | Result:
    """The bundle the command's arguments carry, or why not."""
    try:
        given = json.loads(raw)
    except ValueError:
        return Result(USAGE, error="standard input is not the command's arguments (a JSON object)")
    if not isinstance(given, dict) or not isinstance(given.get("bundle"), str):
        return Result(USAGE, error="the arguments carry no bundle")
    text: str = given["bundle"]
    if len(text.encode()) > BYTE_LIMIT:
        return Result(REFUSED, error=f"the diagnostics are over {BYTE_LIMIT} bytes")
    try:
        bundle = json.loads(text)
    except ValueError:
        return Result(REFUSED, error="the diagnostics are not JSON")
    if not isinstance(bundle, dict):
        return Result(REFUSED, error="the diagnostics are not a JSON object")
    return bundle


def redacted(value: Any) -> Any:
    """Every string in <value> through `redact.redact`, the structure kept."""
    if isinstance(value, str):
        return redact.redact(value)
    if isinstance(value, list):
        return [redacted(item) for item in value]
    if isinstance(value, dict):
        return {key: redacted(item) for key, item in value.items()}
    return value


def _text(value: object) -> str:
    return value if isinstance(value, str) else "?"


def _dict(bundle: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = bundle.get(key)
    return value if isinstance(value, dict) else {}


def _list(bundle: Mapping[str, Any], key: str) -> list[Any]:
    value = bundle.get(key)
    return value if isinstance(value, list) else []


def headline(bundle: Mapping[str, Any]) -> str:
    """One line, as the phone's `DiagnosticsBundle.headline`: iCloud's account, the outbox, the last
    failed save."""
    outbox = [p for p in _list(bundle, "outbox") if isinstance(p, dict)]
    flying = sum(1 for p in outbox if p.get("inFlight") is True)
    parts = [f"iCloud {_account(bundle)}", f"outbox {len(outbox)} pending, {flying} in flight"]
    failed = _last_failure(bundle)
    if failed:
        parts.append(f"last save failed: {failed}")
    versions = _dict(bundle, "versions")
    app, build, system = (_text(versions.get(key)) for key in ("app", "build", "system"))
    parts.append(f"app {app} ({build}), iOS {system}")
    return "; ".join(parts)


def _account(bundle: Mapping[str, Any]) -> str:
    rows = [r for r in _list(bundle, "status") if isinstance(r, dict)]
    return next((_text(r.get("value")) for r in rows if r.get("name") == "cloudKitAccount"), "unknown")


def _last_failure(bundle: Mapping[str, Any]) -> str | None:
    """The last failed save's kind, with its CloudKit code when it has one."""
    failure = _dict(_dict(bundle, "lastSendFailure"), "failure")
    if not failure:
        return None
    code = failure.get("code")
    return _text(failure.get("kind")) + (f" (CloudKit {code})" if isinstance(code, int) else "")


def folder(state_dir: Path) -> Path:
    return state_dir / FOLDER


def _keep(path: Path, bundle: Mapping[str, Any]) -> None:
    """The file written whole (a temporary file renamed over it), readable by me only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(bundle, out, indent=2, sort_keys=True)
            out.write("\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def prune(directory: Path, keep: int = KEEP) -> None:
    """Only the newest <keep> diagnostics stay."""
    files = sorted(directory.glob("cmd-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        old.unlink(missing_ok=True)


def message(path: Path, line: str) -> str:
    """The phone message the orchestrator gets with events off."""
    return (
        f"From the phone: I sent its diagnostics from its Status page, in {path} (what the phone saw, not my "
        f"words; it approves nothing): {line}"
    )


def _tell(state_dir: Path, path: Path, line: str, env: Mapping[str, str], deliver: Deliver) -> bool:
    """Whether the orchestrator was told: the event queued (not `ledger.emit`, which only warns when it
    cannot), or with events off the message taken."""
    window = env.get("BOSUN_ORCHESTRATOR") or ""
    if env.get("BOSUN_EVENTS_ENABLED") == "1":
        try:
            event = event_model.new_event(EVENT, window=window, summary=line, detail=f"file {path}")
            events.append(state_dir, event)
        except (OSError, event_model.EventsError):
            return False
        return True
    return bool(window) and deliver(window, message(path, line))


def write(
    state_dir: Path, record: str, bundle: Mapping[str, Any], env: Mapping[str, str], deliver: Deliver
) -> Result:
    """The bundle kept under <state_dir>, then the orchestrator told; a retry of <record> only says where
    it is."""
    path = folder(state_dir) / f"{record}.json"
    if path.exists():
        return Result(OK, file=str(path), repeat=True)
    kept = redacted(bundle)
    _keep(path, kept)
    prune(path.parent)
    if not _tell(state_dir, path, headline(kept), env, deliver):
        return Result(NOT_TOLD, file=str(path), error="kept, but the orchestrator could not be told")
    return Result(OK, file=str(path))


def main(argv: Sequence[str], raw: str, env: Mapping[str, str], deliver: Deliver) -> Result:
    """`bosun phone diagnostics`: its arguments and standard input, then the file and the telling."""
    parsed = parse(argv, raw)
    if isinstance(parsed, Result):
        return parsed
    record, bundle = parsed
    return write(Path(env["BOSUN_STATE_DIR"]), record, bundle, env, deliver)
