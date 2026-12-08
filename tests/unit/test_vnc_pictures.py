"""tools/vnc_pictures.py: DES and VNC authentication, the PNG it writes, and its RFB client against a
stand-in server that speaks as Virtualization.framework's does (VNC authentication, raw pixels, a size
pseudo-encoding)."""

from __future__ import annotations

import contextlib
import io
import socket
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import vnc_pictures


# Made up, as tart makes them up.
PASSWORD = "cricket-patient"  # noqa: S105  # pragma: allowlist secret  gitleaks:allow
CHALLENGE = bytes(range(16))
WIDTH, HEIGHT = 3, 2
# blue, green, red, unused for each pixel: a red one, a green one, a blue one, then white
PIXELS = bytes([0, 0, 255, 0, 0, 255, 0, 0, 255, 0, 0, 0] + [255, 255, 255, 0] * 3)


def unpng(data: bytes) -> tuple[int, int, bytes]:
    """Width, height and the RGB rows (filter bytes left out) of a PNG png() wrote."""
    width, height = struct.unpack(">II", data[16:24])
    rest, idat = data[8:], b""
    while rest:
        (length,) = struct.unpack(">I", rest[:4])
        if rest[4:8] == b"IDAT":
            idat += rest[8 : 8 + length]
        rest = rest[12 + length :]
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    return width, height, b"".join(raw[row * stride + 1 : (row + 1) * stride] for row in range(height))


class StandIn:
    """One connection of a VNC server: VNC authentication, then a size change and the screen in raw pixels for
    the first request, and nothing more after (the screen does not change)."""

    def __init__(self) -> None:
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.url = f"vnc://:{PASSWORD}@127.0.0.1:{self.listener.getsockname()[1]}"
        self.encodings: list[int] = []
        self.authenticated = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self) -> None:
        conn, _ = self.listener.accept()
        with conn:
            conn.sendall(b"RFB 003.008\n")
            conn.recv(12)
            conn.sendall(b"\x01\x02")
            assert conn.recv(1) == b"\x02"
            conn.sendall(CHALLENGE)
            self.authenticated = conn.recv(16) == vnc_pictures.vnc_response(PASSWORD, CHALLENGE)
            conn.sendall(struct.pack(">I", 0 if self.authenticated else 1))
            if not self.authenticated:
                return
            conn.recv(1)
            name = b"Virtualization"
            conn.sendall(
                struct.pack(">HH", 1, 1)
                + vnc_pictures.PIXEL_FORMAT
                + b"\0\0\0"
                + struct.pack(">I", len(name))
                + name
            )
            _, count = struct.unpack(">BxH", conn.recv(4))
            self.encodings = list(struct.unpack(f">{count}i", conn.recv(4 * count)))
            conn.recv(10)  # the first request
            resize = struct.pack(">HHHHi", 0, 0, WIDTH, HEIGHT, vnc_pictures.DESKTOP_SIZE)
            raw = struct.pack(">HHHHi", 0, 0, WIDTH, HEIGHT, vnc_pictures.RAW) + PIXELS
            conn.sendall(
                b"\x02" + b"\0\0" + struct.pack(">H", 2) + resize + raw
            )  # a bell first, then the update
            conn.recv(10)  # asks for changes: there are none
            conn.recv(1)  # until the client goes


class TestDes(unittest.TestCase):
    def test_the_standards_examples(self) -> None:
        # FIPS 81's and the classic worked example's keys, blocks and results (public test vectors)
        cases = [
            ("133457799BBCDFF1", "0123456789ABCDEF", "85E813540F0AB405"),  # pragma: allowlist secret
            ("0E329232EA6D0D73", "8787878787878787", "0000000000000000"),  # pragma: allowlist secret
        ]
        for key, block, expected in cases:
            self.assertEqual(
                vnc_pictures.des_encrypt(bytes.fromhex(key), bytes.fromhex(block)).hex().upper(), expected
            )

    def test_the_vnc_key_is_the_password_with_each_bytes_bits_reversed(self) -> None:
        key = bytes(int(f"{byte:08b}"[::-1], 2) for byte in b"cricket-")
        expected = vnc_pictures.des_encrypt(key, CHALLENGE[:8]) + vnc_pictures.des_encrypt(key, CHALLENGE[8:])
        self.assertEqual(vnc_pictures.vnc_response(PASSWORD, CHALLENGE), expected)


class TestPng(unittest.TestCase):
    def test_the_pixels_in_red_green_blue_order(self) -> None:
        width, height, rgb = unpng(vnc_pictures.png(WIDTH, HEIGHT, PIXELS))
        self.assertEqual((width, height), (WIDTH, HEIGHT))
        self.assertEqual(rgb[:9], bytes([255, 0, 0, 0, 255, 0, 0, 0, 255]))
        self.assertEqual(rgb[9:], bytes([255]) * 9)


class TestServerOf(unittest.TestCase):
    def test_tarts_address(self) -> None:
        server = vnc_pictures.server_of("vnc://:some-words-here@127.0.0.1:59978")
        self.assertEqual(server, vnc_pictures.Server("127.0.0.1", 59978, "some-words-here"))

    def test_anything_else_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            vnc_pictures.server_of("http://127.0.0.1:5900")


class TestScreen(unittest.TestCase):
    def test_a_picture_through_vnc_authentication_and_a_size_change(self) -> None:
        server = StandIn()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(vnc_pictures, "QUIET_SECONDS", 0.1):
            out = Path(tmp) / "screen.png"
            vnc_pictures.snap(server.url, out)
            self.assertTrue(server.authenticated)
            self.assertIn(
                vnc_pictures.DESKTOP_SIZE, server.encodings
            )  # or Virtualization.framework stops the VM
            self.assertIn(vnc_pictures.EXTENDED_DESKTOP_SIZE, server.encodings)
            self.assertEqual(unpng(out.read_bytes())[:2], (WIDTH, HEIGHT))

    def test_a_blank_screen_is_taken_again_on_a_new_connection(self) -> None:
        frames = iter([bytes(4) * (WIDTH * HEIGHT), PIXELS])
        fake = mock.Mock(width=WIDTH, height=HEIGHT, steady=lambda: next(frames))
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(vnc_pictures, "Screen", return_value=fake) as screen,
            mock.patch.object(vnc_pictures, "BLANK_PAUSE_SECONDS", 0),
        ):
            out = Path(tmp) / "screen.png"
            vnc_pictures.snap("vnc://:x@127.0.0.1:5900", out)
            self.assertEqual(screen.call_count, 2)
            self.assertEqual(unpng(out.read_bytes())[2][:3], bytes([255, 0, 0]))

    def test_a_screen_that_stays_blank_is_no_picture(self) -> None:
        fake = mock.Mock(width=WIDTH, height=HEIGHT, steady=lambda: bytes(4) * (WIDTH * HEIGHT))
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(vnc_pictures, "Screen", return_value=fake),
            mock.patch.object(vnc_pictures, "BLANK_PAUSE_SECONDS", 0),
        ):
            out = Path(tmp) / "screen.png"
            with self.assertRaisesRegex(ValueError, "stayed blank"):
                vnc_pictures.snap("vnc://:x@127.0.0.1:5900", out)
            self.assertFalse(out.exists())

    def test_follow_answers_every_name_also_one_whose_picture_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            failing = mock.patch.object(vnc_pictures, "snap", side_effect=[ConnectionError("closed"), None])
            names = mock.patch.object(sys, "stdin", io.StringIO("01\n../no\n02\n"))
            with failing as snap, names, contextlib.redirect_stdout(out):
                vnc_pictures.follow("vnc://:x@127.0.0.1:5900", Path(tmp))
            self.assertEqual(out.getvalue().splitlines(), ["01 failed", "02 ok"])
            self.assertEqual([call.args[1].name for call in snap.call_args_list], ["01.png", "02.png"])
            self.assertEqual((Path(tmp) / "errors.txt").read_text(), "01: closed\n")


if __name__ == "__main__":
    unittest.main()
