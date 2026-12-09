#!/usr/local/bin/python3
"""Run a command in a real terminal and answer it:

    drive.py [--screens <dir>] <log> <expected> <keys> ... -- <command...>

Waits for each <expected> text on the screen, then types its <keys> (`<enter>` and `<ctrl-c>` for
those keys; none, and the next step still reads the same screen), and at the end returns the command's
exit status. The wizard needs a real terminal to be
tested for real: one key at a time, /dev/tty behind `curl | sh`, and the terminal put back afterwards.

An <expected> that starts with `?` is a question of `bosun init`'s wizard, by its title, whole: the next
screen the wizard draws must be that question, at the step the walk counts for it (each new title is the
next step; the same title again is its screen drawn again, after a key that changed it), and the walk's
last question must be the wizard's last step. A walk with such steps names every question, so a question
screen it does not expect fails it at once, saying whether the question is new to the walk or one it
expects elsewhere (one gone or moved), with the screen: how a change to the wizard shows up.

--screens <dir>: every screen the command drew, as the terminal got it (colours and all), one file each
in <dir> (NN.ansi, the text before the first screen as 00.ansi: `cat` one in a terminal to see it), and
all of them in <dir>/screens.html.

--mirror: what the command writes is passed on to drive.py's own terminal as well (its size given to the
command's), so a real terminal app shows it; what went wrong then goes to stderr. --pictures <dir> (implies
--mirror): before each screen is replaced by the next, and once the command has ended, a picture of that
terminal is asked for, by the screen's number as in --screens: the number appended to <dir>/want, and the
picture taken once <dir>/<number>.done is there (tests/sandbox/mac.sh answers, from the host, with
tools/vnc_pictures.py). One not answered within PICTURE_SECONDS is written to <dir>/missed, and no more are
asked for.
"""

import codecs
import fcntl
import html
import os
import pty
import re
import select
import signal
import sys
import termios
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SGR = re.compile(r"\x1b\[([0-9;]*)m")
# What the wizard starts each screen with (lib/init_terminal.py's CLEAR), and a question screen's top
# (lib/init_wizard.py's header): where it is, then a blank line, then the question's title.
CLEAR = "\x1b[H\x1b[2J"
STEP = re.compile(r"bosun setup \S+ step (\d+) of (\d+)[^\n]*\n\n([^\n]+)\n")
TIMEOUT_SECONDS = 60
# After the last step, how long the command may take to finish (an install runs then): past it, the
# run fails and says what the screen showed, rather than waiting for the CI job's own timeout.
FINISH_SECONDS = 300
# How long a Ctrl-C waits after its text shows. A prompt shows before the command blocks in its read,
# and Python's input() notices a SIGINT that comes in between only when a read is interrupted, so a
# Ctrl-C sent at once can be lost and the command wait forever; a person is never that quick.
CTRL_C_SETTLE_SECONDS = 0.5
# How long a question screen nobody expected must stay as it is before the walk calls it off: the rest
# of what it waits for may still be on its way.
SETTLE_SECONDS = 0.5
CHUNK = 65536
# How long a picture may take to be answered (the host waits for the screen to stop changing first).
PICTURE_SECONDS = 20
# The colours of Terminal.app's Basic profile, for screens.html.
COLOURS = {
    "30": "#000000",
    "31": "#990000",
    "32": "#00a600",
    "33": "#999900",
    "34": "#0000b2",
    "35": "#b200b2",
    "36": "#00a6b2",
    "37": "#bfbfbf",
}


class Off(Exception):
    """The wizard is not where the walk expects it; the message says how."""


@dataclass(frozen=True)
class Asked:
    step: int
    steps: int
    title: str


class Pictures:
    """Pictures of the terminal drive.py mirrors into, asked for by name in <folder> and taken by the host."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.on = True

    def take(self, name: str) -> None:
        if not self.on:
            return
        with (self.folder / "want").open("a") as want:
            want.write(f"{name}\n")
        done = self.folder / f"{name}.done"
        deadline = time.monotonic() + PICTURE_SECONDS
        while not done.exists():
            if time.monotonic() >= deadline:
                self.on = False
                with (self.folder / "missed").open("a") as missed:
                    missed.write(f"{name}\n")
                return
            time.sleep(0.1)


def cut(text: str) -> tuple[list[str], str]:
    """<text> as the screens it ends (each followed by CLEAR, the last not yet), and the end held back
    because it could be the start of a CLEAR still on its way."""
    parts = text.split(CLEAR)
    last = parts[-1]
    held = next((last[-n:] for n in range(len(CLEAR) - 1, 0, -1) if last.endswith(CLEAR[:n])), "")
    parts[-1] = last[: len(last) - len(held)]
    return parts, held


class Mirror:
    """What the command writes, passed on to <out>, with a picture of each screen before the next one
    replaces it."""

    def __init__(self, out: TextIO, pictures: Pictures | None) -> None:
        self.out = out
        self.pictures = pictures
        self.held = ""
        self.screen = 0

    def pass_on(self, text: str) -> None:
        parts, self.held = cut(self.held + text)
        for number, part in enumerate(parts):
            if number:
                self._picture()
                self.screen += 1
                self.out.write(CLEAR)
            self.out.write(part)
        self.out.flush()

    def end(self) -> None:
        self.out.write(self.held)
        self.out.flush()
        self._picture()

    def _picture(self) -> None:
        if self.pictures:
            self.pictures.take(f"{self.screen:02d}")


class Terminal:
    """The command's side of the terminal: all it wrote, and where the last keys were typed."""

    def __init__(self, fd: int, mirror: Mirror | None = None) -> None:
        self.fd = fd
        self.mirror = mirror
        self.raw = ""
        self.mark = 0
        self.gone = False
        self.quiet_since = time.monotonic()
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def read(self, seconds: float) -> None:
        """What arrives in <seconds>; `gone` once the command has."""
        if not select.select([self.fd], [], [], seconds)[0]:
            return
        try:
            data = os.read(self.fd, CHUNK)
        except OSError:
            data = b""
        if not data:
            self.gone = True
            return
        text = self.decoder.decode(data)
        self.raw += text
        if self.mirror:
            self.mirror.pass_on(text)
        self.quiet_since = time.monotonic()

    def since_keys(self) -> str:
        return plain(self.raw[self.mark :])

    def asked(self) -> Asked | None:
        """The question on a screen drawn since the last keys, once its title is there."""
        start = self.raw.rfind(CLEAR)
        found = STEP.search(plain(self.raw[start:])) if start >= self.mark else None
        return Asked(int(found[1]), int(found[2]), found[3].strip()) if found else None

    def settled(self) -> bool:
        return time.monotonic() - self.quiet_since >= SETTLE_SECONDS

    def type(self, keys: str) -> None:
        if "<ctrl-c>" in keys:
            time.sleep(CTRL_C_SETTLE_SECONDS)
        if not keys:  # nothing typed, so the next step may still read this screen
            return
        os.write(self.fd, keys.replace("<enter>", "\r").replace("<ctrl-c>", "\x03").encode())
        self.mark = len(self.raw)


def plain(text: str) -> str:
    """<text> as it reads: no escape sequences, and lines ending in \\n alone (the terminal adds \\r)."""
    return ANSI.sub("", text).replace("\r", "")


def elsewhere(asked: Asked, expected: str, questions: list[str]) -> str:
    """What it means that the wizard asked <asked> where the walk expected <expected>."""
    asked_at = f"'{asked.title}' (step {asked.step} of {asked.steps})"
    where = f"the wizard asked {asked_at}, where the walk expected {expected}"
    if asked.title in questions:
        number = questions.index(asked.title) + 1
        return f"{where}: that one is gone or moved (the walk has '{asked.title}' as step {number})"
    return f"{where}: '{asked.title}' is a question the walk does not know"


def question_seen(terminal: Terminal, title: str, questions: list[str]) -> bool:
    """Whether question <title> is on the screen, at its step; Off if another is."""
    asked = terminal.asked()
    if asked is None:
        return False
    if asked.title != title:
        raise Off(elsewhere(asked, f"'{title}'", questions))
    number = questions.index(title) + 1
    if asked.step != number:
        raise Off(
            f"'{title}' is step {asked.step} of {asked.steps} in the wizard and step {number} in the walk: "
            "a question before it was added or taken away"
        )
    if title == questions[-1] and asked.step != asked.steps:
        raise Off(
            f"'{title}' is the walk's last question, but the wizard has {asked.steps} steps: it asks "
            f"{asked.steps - asked.step} more than the walk knows"
        )
    return True


def seen(terminal: Terminal, expected: str, questions: list[str]) -> bool:
    """Whether <expected> is on the screen; Off if, in a walk that names its questions, one it does not
    expect here is, and stays."""
    if expected.startswith("?"):
        return question_seen(terminal, expected[1:], questions)
    if expected in terminal.since_keys():
        return True
    asked = terminal.asked()
    if questions and asked and terminal.settled():
        raise Off(elsewhere(asked, f"'{expected}'", questions))
    return False


def walk(terminal: Terminal, steps: list[tuple[str, str]]) -> str:
    """Each step's text waited for, then its keys typed: "" once all are, else what went wrong."""
    questions = list(dict.fromkeys(expected[1:] for expected, _ in steps if expected.startswith("?")))
    for expected, keys in steps:
        deadline = time.monotonic() + TIMEOUT_SECONDS
        try:
            while not seen(terminal, expected, questions):
                if terminal.gone or time.monotonic() >= deadline:
                    return f"never saw: {expected}"
                terminal.read(0.2)
        except Off as off:
            return f"the walk is off: {off}"
        terminal.type(keys)
    return ""


def finish(terminal: Terminal) -> str:
    """Until the command has gone: "", or what went wrong past FINISH_SECONDS."""
    finish_by = time.monotonic() + FINISH_SECONDS
    while not terminal.gone:
        terminal.read(1.0)
        if time.monotonic() >= finish_by:
            return f"never finished within {FINISH_SECONDS} s of the last step"
    return ""


def painted(text: str, style: list[str]) -> str:
    """<text> for HTML, in <style> (SGR codes: bold, dim, a colour)."""
    css = []
    for code in style:
        css += ["font-weight:bold"] if code == "1" else ["opacity:0.6"] if code == "2" else []
        css += [f"color:{COLOURS[code]}"] if code in COLOURS else []
    escaped = html.escape(text)
    return f'<span style="{";".join(css)}">{escaped}</span>' if css and text else escaped


def screen_html(raw: str) -> str:
    """One screen as the terminal shows it: its colours kept, every other escape sequence left out."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-ln-z]", "", raw).replace("\r", "")
    out: list[str] = []
    style: list[str] = []
    position = 0
    for code in SGR.finditer(text):
        out.append(painted(text[position : code.start()], style))
        for number in code[1].split(";"):
            style = [] if number in ("", "0") else [*style, number]
        position = code.end()
    out.append(painted(text[position:], style))
    return "".join(out)


def keep_screens(raw: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    sections = []
    for number, screen in enumerate(raw.split(CLEAR)):
        (folder / f"{number:02d}.ansi").write_text(screen)
        found = STEP.search(plain(screen))
        title = f"step {found[1]} of {found[2]}: {found[3].strip()}" if found else "no question"
        title = "before the first screen" if not number else title
        sections.append(f"<h2>{number:02d} · {html.escape(title)}</h2>\n<pre>{screen_html(screen)}</pre>")
    page = (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>Screens</title><style>'
        "body{font-family:-apple-system,sans-serif;margin:2em}h2{font-size:1em;margin-top:2em}"
        "pre{font:13px/1.3 Menlo,monospace;background:#fff;color:#000;border:1px solid #ccc;padding:1em;"
        "width:fit-content;min-width:80ch}</style></head><body>\n"
        + "\n".join(sections)
        + "\n</body></html>\n"
    )
    (folder / "screens.html").write_text(page)


@dataclass
class Options:
    screens: Path | None = None
    pictures: Path | None = None
    mirror: bool = False


def options(argv: list[str]) -> tuple[Options, list[str]]:
    """The leading options, and the rest of <argv>."""
    chosen = Options()
    while argv[:1] and argv[0] in ("--screens", "--pictures", "--mirror"):
        flag = argv.pop(0)
        if flag == "--mirror":
            chosen.mirror = True
        elif flag == "--screens":
            chosen.screens = Path(argv.pop(0))
        else:
            chosen.pictures, chosen.mirror = Path(argv.pop(0)), True
    return chosen, argv


def start(command: list[str], chosen: Options) -> tuple[int, int]:
    """<command> in a terminal of its own: its process and that terminal's side of drive.py."""
    pid, fd = pty.fork()
    if pid == 0:
        if not chosen.mirror or "TERM" not in os.environ:  # mirrored, it is the terminal app's own
            os.environ["TERM"] = "xterm"
        os.execvp(command[0], command)  # noqa: S606 (the command under test)
    if chosen.mirror and sys.stdout.isatty():  # as big as the terminal it shows in
        fcntl.ioctl(fd, termios.TIOCSWINSZ, fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
    return pid, fd


def main(argv: list[str]) -> int:
    chosen, argv = options(list(argv))
    split = argv.index("--")
    log, steps, command = argv[0], argv[1:split], argv[split + 1 :]
    pid, fd = start(command, chosen)
    pictures = Pictures(chosen.pictures) if chosen.pictures else None
    mirror = Mirror(sys.stdout, pictures) if chosen.mirror else None
    terminal = Terminal(fd, mirror)
    problem = walk(terminal, list(zip(steps[::2], steps[1::2], strict=True))) or finish(terminal)
    Path(log).write_text(ANSI.sub("", terminal.raw))
    if chosen.screens:
        keep_screens(terminal.raw, chosen.screens)
    if mirror:  # the last screen's picture too: on a problem, the screen it went wrong on
        mirror.end()
    if problem:
        # the screen, then what went wrong, last: a caller may show only the end of this
        report = sys.stderr if mirror else sys.stdout
        print(ANSI.sub("", terminal.raw)[-1500:], file=report)
        print(problem, file=report)
        # the command's whole process group (the session pty.fork made: a pipeline's processes too), then the
        # terminal closed: an exiting process waits for its unread output to drain, which nobody reads now
        os.killpg(pid, signal.SIGKILL)
        os.close(fd)
    _, wait_status = os.waitpid(pid, 0)
    return 1 if problem else os.waitstatus_to_exitcode(wait_status)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
