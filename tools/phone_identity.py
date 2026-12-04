"""The phone app's identity, from app/publisher.json: the one file that may hold the publisher's bundle id and
Team ID. `phone/build.sh` and CI run this with the system `python3 -I` (standard library only) to make what
Xcode reads, so no other tracked file names either value:

    python3 -I tools/phone_identity.py xcconfig --out phone/Config/Publisher.xcconfig [--publisher <path>]
    python3 -I tools/phone_identity.py export-options --method {app-store-connect,developer-id} --out <path>
        [--profile <name>] [--publisher <path>]

`--profile` names the provisioning profile of a manual Developer ID export, required for that method only.
It exits 0 and prints nothing; on a publisher file it refuses it exits 2 with one line on stderr naming the
key, never the value, and leaves any earlier output file as it was. It never prints a value.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PUBLISHER = ROOT / "app" / "publisher.json"
BUNDLE_ID = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
TEAM_ID = re.compile(r"[A-Z0-9]{10}")
METHODS = ("app-store-connect", "developer-id")


class IdentityError(Exception):
    """A publisher file that cannot be used. The text names a key, never a value."""


@dataclass(frozen=True)
class Publisher:
    bundle_id: str
    team_id: str


def read_publisher(path: Path) -> Publisher:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise IdentityError(f"{path.name} cannot be read as JSON") from None
    if not isinstance(data, dict):
        raise IdentityError(f"{path.name} is not a JSON object")
    values: dict[str, str] = {}
    for key, rule in (("bundle_id", BUNDLE_ID), ("team_id", TEAM_ID)):
        value = data.get(key)
        if not isinstance(value, str) or not rule.fullmatch(value):
            raise IdentityError(f"{path.name}: {key} is missing or malformed")
        values[key] = value
    return Publisher(**values)


def xcconfig_text(p: Publisher) -> str:
    return (
        "// Made by tools/phone_identity.py from app/publisher.json; do not edit, do not commit.\n"
        f"BUNDLE_PREFIX = {p.bundle_id}\n"
        f"DEVELOPMENT_TEAM = {p.team_id}\n"
    )


def export_options_text(p: Publisher, method: str, profile: str | None = None) -> str:
    options: dict[str, object] = {
        "method": method,
        "destination": "export",
        "teamID": p.team_id,
        "signingStyle": "automatic",
        "manageAppVersionAndBuildNumber": False,
    }
    if method == "app-store-connect":
        options["uploadSymbols"] = True
    else:
        if not profile:
            raise IdentityError("a developer-id export needs a profile name")
        options["signingStyle"] = "manual"
        options["signingCertificate"] = "Developer ID Application"
        options["provisioningProfiles"] = {f"{p.bundle_id}.probe": profile}
    return plistlib.dumps(options).decode()


def write_atomically(path: Path, text: str) -> None:
    data = text.encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="phone_identity.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("xcconfig", "export-options"):
        one = sub.add_parser(name)
        one.add_argument("--out", type=Path, required=True)
        one.add_argument("--publisher", type=Path, default=DEFAULT_PUBLISHER)
        if name == "export-options":
            one.add_argument("--method", choices=METHODS, required=True)
            one.add_argument("--profile", default=None)
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    if args.command == "export-options" and (args.method == "developer-id") != bool(args.profile):
        ap.error("--profile is required for --method developer-id, and for it only")
    try:
        publisher = read_publisher(args.publisher)
    except IdentityError as error:
        print(f"phone_identity: {error}", file=sys.stderr)
        return 2
    if args.command == "xcconfig":
        write_atomically(args.out, xcconfig_text(publisher))
    else:
        write_atomically(args.out, export_options_text(publisher, args.method, args.profile))
    return 0


if __name__ == "__main__":
    sys.exit(main())
