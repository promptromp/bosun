#!/usr/bin/env python3
"""Pictures of a Tart VM's screen, from the host, through the VNC server `tart run --vnc-experimental` starts
(Virtualization.framework's, which reads the VM's own display: nothing in the guest needs a permission):

    vnc_pictures.py snap <vnc-url> <out.png>      one picture, once the screen has stopped changing
    vnc_pictures.py follow <vnc-url> <folder>     a picture <folder>/<name>.png for each name read on stdin,
                                                  then "<name> ok" printed on stdout, or "<name> failed"

`follow` is how tests/sandbox/mac.sh answers a part that asks for pictures (tests/sandbox/drive.py's
--pictures): the names come from the VM and the answers go back to it, through ssh. A picture that could not
be taken is answered too, so the VM never waits for it; why is in <folder>/errors.txt.

Only the standard library: an RFB 3.8 client that takes raw 32-bit pixels, VNC authentication (DES, written
out below, since the standard library has none), and PNG written by hand.
"""

from __future__ import annotations

import select
import socket
import struct
import sys
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


# A picture is taken once the screen has not changed for QUIET_SECONDS, or as it is after STEADY_SECONDS.
QUIET_SECONDS = 0.6
STEADY_SECONDS = 5.0
CONNECT_SECONDS = 10.0
# A blank screen (one colour) is taken again on a new connection, this many times in all, this long apart.
BLANK_TRIES = 3
BLANK_PAUSE_SECONDS = 1.0

# DES (FIPS 46-3): the tables, 1-based bit positions as the standard gives them.
_IP = [
    58, 50, 42, 34, 26, 18, 10, 2, 60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6,
    64, 56, 48, 40, 32, 24, 16, 8, 57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3,
    61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7,
]  # fmt: skip
_FP = [_IP.index(position) + 1 for position in range(1, 65)]
_E = [
    32, 1, 2, 3, 4, 5, 4, 5, 6, 7, 8, 9, 8, 9, 10, 11, 12, 13, 12, 13, 14, 15, 16, 17,
    16, 17, 18, 19, 20, 21, 20, 21, 22, 23, 24, 25, 24, 25, 26, 27, 28, 29, 28, 29, 30, 31, 32, 1,
]  # fmt: skip
_P = [
    16, 7, 20, 21, 29, 12, 28, 17, 1, 15, 23, 26, 5, 18, 31, 10,
    2, 8, 24, 14, 32, 27, 3, 9, 19, 13, 30, 6, 22, 11, 4, 25,
]  # fmt: skip
_PC1 = [
    57, 49, 41, 33, 25, 17, 9, 1, 58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35, 27, 19, 11, 3,
    60, 52, 44, 36, 63, 55, 47, 39, 31, 23, 15, 7, 62, 54, 46, 38, 30, 22, 14, 6, 61, 53, 45, 37,
    29, 21, 13, 5, 28, 20, 12, 4,
]  # fmt: skip
_PC2 = [
    14, 17, 11, 24, 1, 5, 3, 28, 15, 6, 21, 10, 23, 19, 12, 4, 26, 8, 16, 7, 27, 20, 13, 2,
    41, 52, 31, 37, 47, 55, 30, 40, 51, 45, 33, 48, 44, 49, 39, 56, 34, 53, 46, 42, 50, 36, 29, 32,
]  # fmt: skip
_SHIFTS = [1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1]
_S = [  # eight boxes, each four rows of sixteen
    [
        14, 4, 13, 1, 2, 15, 11, 8, 3, 10, 6, 12, 5, 9, 0, 7,
        0, 15, 7, 4, 14, 2, 13, 1, 10, 6, 12, 11, 9, 5, 3, 8,
        4, 1, 14, 8, 13, 6, 2, 11, 15, 12, 9, 7, 3, 10, 5, 0,
        15, 12, 8, 2, 4, 9, 1, 7, 5, 11, 3, 14, 10, 0, 6, 13,
    ],
    [
        15, 1, 8, 14, 6, 11, 3, 4, 9, 7, 2, 13, 12, 0, 5, 10,
        3, 13, 4, 7, 15, 2, 8, 14, 12, 0, 1, 10, 6, 9, 11, 5,
        0, 14, 7, 11, 10, 4, 13, 1, 5, 8, 12, 6, 9, 3, 2, 15,
        13, 8, 10, 1, 3, 15, 4, 2, 11, 6, 7, 12, 0, 5, 14, 9,
    ],
    [
        10, 0, 9, 14, 6, 3, 15, 5, 1, 13, 12, 7, 11, 4, 2, 8,
        13, 7, 0, 9, 3, 4, 6, 10, 2, 8, 5, 14, 12, 11, 15, 1,
        13, 6, 4, 9, 8, 15, 3, 0, 11, 1, 2, 12, 5, 10, 14, 7,
        1, 10, 13, 0, 6, 9, 8, 7, 4, 15, 14, 3, 11, 5, 2, 12,
    ],
    [
        7, 13, 14, 3, 0, 6, 9, 10, 1, 2, 8, 5, 11, 12, 4, 15,
        13, 8, 11, 5, 6, 15, 0, 3, 4, 7, 2, 12, 1, 10, 14, 9,
        10, 6, 9, 0, 12, 11, 7, 13, 15, 1, 3, 14, 5, 2, 8, 4,
        3, 15, 0, 6, 10, 1, 13, 8, 9, 4, 5, 11, 12, 7, 2, 14,
    ],
    [
        2, 12, 4, 1, 7, 10, 11, 6, 8, 5, 3, 15, 13, 0, 14, 9,
        14, 11, 2, 12, 4, 7, 13, 1, 5, 0, 15, 10, 3, 9, 8, 6,
        4, 2, 1, 11, 10, 13, 7, 8, 15, 9, 12, 5, 6, 3, 0, 14,
        11, 8, 12, 7, 1, 14, 2, 13, 6, 15, 0, 9, 10, 4, 5, 3,
    ],
    [
        12, 1, 10, 15, 9, 2, 6, 8, 0, 13, 3, 4, 14, 7, 5, 11,
        10, 15, 4, 2, 7, 12, 9, 5, 6, 1, 13, 14, 0, 11, 3, 8,
        9, 14, 15, 5, 2, 8, 12, 3, 7, 0, 4, 10, 1, 13, 11, 6,
        4, 3, 2, 12, 9, 5, 15, 10, 11, 14, 1, 7, 6, 0, 8, 13,
    ],
    [
        4, 11, 2, 14, 15, 0, 8, 13, 3, 12, 9, 7, 5, 10, 6, 1,
        13, 0, 11, 7, 4, 9, 1, 10, 14, 3, 5, 12, 2, 15, 8, 6,
        1, 4, 11, 13, 12, 3, 7, 14, 10, 15, 6, 8, 0, 5, 9, 2,
        6, 11, 13, 8, 1, 4, 10, 7, 9, 5, 0, 15, 14, 2, 3, 12,
    ],
    [
        13, 2, 8, 4, 6, 15, 11, 1, 10, 9, 3, 14, 5, 0, 12, 7,
        1, 15, 13, 8, 10, 3, 7, 4, 12, 5, 6, 11, 0, 14, 9, 2,
        7, 11, 4, 1, 9, 12, 14, 2, 0, 6, 10, 13, 15, 3, 5, 8,
        2, 1, 14, 7, 4, 10, 8, 13, 15, 12, 9, 0, 3, 5, 6, 11,
    ],
]  # fmt: skip


def _permute(value: int, table: list[int], width: int) -> int:
    """The bits of <value> (<width> bits wide, bit 1 the highest) in the order <table> names them."""
    out = 0
    for position in table:
        out = (out << 1) | ((value >> (width - position)) & 1)
    return out


def _subkeys(key: int) -> list[int]:
    halves = _permute(key, _PC1, 64)
    left, right = halves >> 28, halves & 0xFFFFFFF
    keys = []
    for shift in _SHIFTS:
        left = ((left << shift) | (left >> (28 - shift))) & 0xFFFFFFF
        right = ((right << shift) | (right >> (28 - shift))) & 0xFFFFFFF
        keys.append(_permute((left << 28) | right, _PC2, 56))
    return keys


def _feistel(half: int, subkey: int) -> int:
    mixed = _permute(half, _E, 32) ^ subkey
    out = 0
    for box in range(8):
        six = (mixed >> (42 - 6 * box)) & 0x3F
        out = (out << 4) | _S[box][16 * (((six & 0x20) >> 4) | (six & 1)) + ((six >> 1) & 0xF)]
    return _permute(out, _P, 32)


def des_encrypt(key: bytes, block: bytes) -> bytes:
    """One 8-byte <block> encrypted with the 8-byte <key> (DES, ECB)."""
    state = _permute(int.from_bytes(block, "big"), _IP, 64)
    left, right = state >> 32, state & 0xFFFFFFFF
    for subkey in _subkeys(int.from_bytes(key, "big")):
        left, right = right, left ^ _feistel(right, subkey)
    return _permute((right << 32) | left, _FP, 64).to_bytes(8, "big")


def vnc_response(password: str, challenge: bytes) -> bytes:
    """VNC authentication's answer to a 16-byte <challenge>: DES with the password's first 8 bytes as the key,
    each byte's bits in reverse order (RFC 6143, 7.2.2, as every VNC server does it)."""
    key = bytes(int(f"{byte:08b}"[::-1], 2) for byte in password.encode()[:8].ljust(8, b"\0"))
    return des_encrypt(key, challenge[:8]) + des_encrypt(key, challenge[8:16])


def png(width: int, height: int, bgrx: bytes) -> bytes:
    """A PNG of <width> x <height> pixels given as 4 bytes each, blue, green, red and one unused."""
    rows = bytearray()
    for y in range(height):
        row = bgrx[y * width * 4 : (y + 1) * width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        rows += b"\0" + rgb

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + chunk(b"IEND", b"")
    )


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    password: str


def server_of(url: str) -> Server:
    """vnc://:<password>@<host>:<port>, as tart prints it."""
    parts = urlsplit(url)
    if parts.scheme != "vnc" or not parts.hostname:
        raise ValueError(f"not a vnc:// address: {url}")
    return Server(parts.hostname, parts.port or 5900, parts.password or "")


# What this client takes: raw pixels, and the screen's size changing (Virtualization.framework's server stops
# the whole VM, not only the connection, when a client does not take the size pseudo-encodings).
RAW, DESKTOP_SIZE, EXTENDED_DESKTOP_SIZE = 0, -223, -308
SECURITY_NONE, SECURITY_VNC = 1, 2
COLOUR_MAP, BELL, CUT_TEXT = 1, 2, 3  # the server's messages besides an update (0)
ENCODINGS = (RAW, DESKTOP_SIZE, EXTENDED_DESKTOP_SIZE)
# The pixels it reads: 32 bits, true colour, little-endian red << 16 | green << 8 | blue, so the bytes are
# blue, green, red and one unused. Virtualization.framework's server sends that already; another is refused.
PIXEL_FORMAT = bytes.fromhex("2018000100ff00ff00ff100800")


class Screen:
    """One RFB connection, which takes the whole screen in raw pixels, then each change to it."""

    def __init__(self, server: Server) -> None:
        self.sock = socket.create_connection((server.host, server.port), timeout=CONNECT_SECONDS)
        self._handshake(server.password)
        self.width, self.height = struct.unpack(">HH", self._read(4))
        pixel_format = self._read(16)
        self._read(struct.unpack(">I", self._read(4))[0])  # its name
        if pixel_format[:13] != PIXEL_FORMAT:
            raise ConnectionError(f"pixels this client does not read: {pixel_format.hex()}")
        self.sock.sendall(struct.pack(f">BxH{len(ENCODINGS)}i", 2, len(ENCODINGS), *ENCODINGS))
        self.pixels = bytearray(self.width * self.height * 4)

    def _read(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            part = self.sock.recv(count - len(data))
            if not part:
                raise ConnectionError("the VNC server closed the connection")
            data += part
        return bytes(data)

    def _handshake(self, password: str) -> None:
        self._read(12)
        self.sock.sendall(b"RFB 003.008\n")
        offered = self._read(self._read(1)[0])
        if not offered:
            raise ConnectionError(self._read(struct.unpack(">I", self._read(4))[0]).decode(errors="replace"))
        if SECURITY_VNC in offered:
            self.sock.sendall(bytes([SECURITY_VNC]))
            self.sock.sendall(vnc_response(password, self._read(16)))
        elif SECURITY_NONE in offered:
            self.sock.sendall(bytes([SECURITY_NONE]))
        else:
            raise ConnectionError(f"no security type this client knows: {list(offered)}")
        if struct.unpack(">I", self._read(4))[0] != 0:
            raise ConnectionError("the VNC server refused the password")
        self.sock.sendall(b"\x01")  # shared

    def _ask(self, *, changes: bool) -> None:
        self.sock.sendall(struct.pack(">BBHHHH", 3, int(changes), 0, 0, self.width, self.height))

    def _next_update(self, seconds: float) -> bool:
        """The next update applied, if one starts within <seconds>; other messages skipped."""
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            if not select.select([self.sock], [], [], left)[0]:
                return False
            kind = self._read(1)[0]
            if kind == 0:
                self._update()
                return True
            self._skip(kind)
        return False

    def _update(self) -> None:
        (count,) = struct.unpack(">xH", self._read(3))
        for _ in range(count):
            x, y, width, height, encoding = struct.unpack(">HHHHi", self._read(12))
            if encoding == RAW:
                self._paint(x, y, width, self._read(width * height * 4))
            elif encoding == DESKTOP_SIZE:
                self._resize(width, height)
            elif encoding == EXTENDED_DESKTOP_SIZE:
                self._read(16 * self._read(4)[0])  # its screens
                self._resize(width, height)
            else:
                raise ConnectionError(f"the VNC server sent encoding {encoding}, which was not asked for")

    def _paint(self, x: int, y: int, width: int, data: bytes) -> None:
        row_bytes = width * 4
        for row in range(len(data) // row_bytes if row_bytes else 0):
            start = ((y + row) * self.width + x) * 4
            self.pixels[start : start + row_bytes] = data[row * row_bytes : (row + 1) * row_bytes]

    def _resize(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.pixels = bytearray(width * height * 4)

    def _skip(self, kind: int) -> None:
        if kind == COLOUR_MAP:
            _, count = struct.unpack(">xHH", self._read(5))
            self._read(count * 6)
        elif kind == CUT_TEXT:
            self._read(struct.unpack(">3xI", self._read(7))[0])
        elif kind != BELL:
            raise ConnectionError(f"unknown message {kind} from the VNC server")

    def steady(self) -> bytes:
        """The whole screen, once it has not changed for QUIET_SECONDS (Terminal.app draws what it was sent a
        moment later), or as it is after STEADY_SECONDS."""
        self._ask(changes=False)
        if not self._next_update(CONNECT_SECONDS):
            raise ConnectionError("the VNC server sent no picture")
        deadline = time.monotonic() + STEADY_SECONDS
        while time.monotonic() < deadline:
            self._ask(changes=True)
            if not self._next_update(QUIET_SECONDS):
                break
        return bytes(self.pixels)

    def close(self) -> None:
        self.sock.close()


def blank(pixels: bytes) -> bool:
    """Every pixel the same: a screen not painted yet (Virtualization.framework's first frame on a new
    connection can be all black, at the display's first size), or nothing on it worth a picture."""
    return pixels == pixels[:4] * (len(pixels) // 4)


def snap(url: str, out: Path) -> None:
    """One picture of the screen, on a new connection each try until one is not blank."""
    for attempt in range(BLANK_TRIES):
        if attempt:
            time.sleep(BLANK_PAUSE_SECONDS)
        screen = Screen(server_of(url))
        try:
            pixels = screen.steady()  # first: an update may change the size
            width, height = screen.width, screen.height
        finally:
            screen.close()
        if not blank(pixels):
            out.write_bytes(png(width, height, pixels))
            return
    raise ValueError(f"the screen stayed blank ({width}x{height}, one colour) over {BLANK_TRIES} tries")


def follow(url: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for line in sys.stdin:
        name = line.strip()
        if not name or "/" in name:
            continue
        result = "ok"
        try:
            snap(url, folder / f"{name}.png")
        except (OSError, ValueError, struct.error) as error:
            result = "failed"
            with (folder / "errors.txt").open("a") as errors:
                errors.write(f"{name}: {error}\n")
        print(name, result, flush=True)


def main(argv: list[str]) -> int:
    if len(argv) != len(("command", "url", "path")) or argv[0] not in ("snap", "follow"):
        print(__doc__, file=sys.stderr)
        return 2
    if argv[0] == "snap":
        snap(argv[1], Path(argv[2]))
    else:
        follow(argv[1], Path(argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
