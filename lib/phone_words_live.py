"""`bosun phone asks`, `bosun phone allow|deny <ask id> --quote '<my words>'` and `bosun phone pick <ask id>
--option '<label>' --quote '<my words>'`: the live side of lib/phone_words.py
(design: docs/design/prompt-answers.md, "Answered in the orchestrator's chat").

Only the orchestrator answers so, in the session where I typed the words: the session that runs the command
(agent_state.calling_session) must be the orchestrator's window, an agent whose prompts bosun reads, with its
transcript there. A terminal, launchd or a detached process (no agent among its parents) is refused, so that
leaving the session never skips the check; the phone's relay keeps `bosun phone answer`, which takes no
--quote. The check, the spent prompt's record and the answer run under the answer's lock
(phone_live.ANSWER_LOCK), so one prompt of mine never answers two asks, nor races the phone's answer.
The answer itself is lib/phone_answer.py's, as the phone's: the ask read again before the first key, the
screen checked before every key, or handed to the agent's own hook (agy's hold, Claude Code's bridge).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agent_state
import approvals
import events
import phone_answer
import phone_live
import phone_words
from agent_files import Ask


WORDS_FILE = "phone-words.json"  # the prompts of mine that answered a window's ask, so that none answers two
KEEP = 200  # entries kept: a prompt older than events.CLASSIFIED_HOURS never counts anyway
MAX_QUOTE = 500  # as `ledger approve`'s --quote (ledger.MAX_QUOTE_LENGTH)
ORCHESTRATOR_ONLY = (
    "only the orchestrator answers a window's ask on my words, in its own session where I typed them; "
    "a terminal, launchd, another window or a detached process is refused. On the phone or at the Mac I "
    "answer it myself"
)
SessionOf = Callable[[], "agent_state.CallingSession | None"]


@dataclass(frozen=True)
class Asked:
    """One `bosun phone allow|deny|pick`: the answer, the ask's id, my quoted words, and pick's option."""

    answer: str  # phone_words.ALLOW, DENY or PICK
    ask_id: str
    quote: str
    option: str | None = None


class WordPorts(phone_live.LivePorts):
    """phone_live's ports, the answer's lock taken once for the check and the answer, and an answer that is
    not the phone's: phone-typed.json, which says the phone answered, is left alone."""

    def lock(self, timeout: float) -> bool:
        return self.held is not None or super().lock(timeout)

    def answered(self, ask_id: str) -> None:  # noqa: ARG002 (the port's signature; the phone's record only)
        return None


class SpentUnreadable(Exception):
    """The spent list is there but cannot be read: nothing is answered, since a prompt in it could then
    answer a second ask."""


def read_spent(state_dir: Path) -> list[dict[str, Any]]:
    """The spent list (WORDS_FILE): none when there is no file; SpentUnreadable when it cannot be read."""
    path = state_dir / WORDS_FILE
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise SpentUnreadable(str(path)) from error
    entries = data.get("spent") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise SpentUnreadable(str(path))
    return [e for e in entries if isinstance(e, dict)]


def write_spent(state_dir: Path, entries: list[dict[str, Any]]) -> None:
    phone_live.replace_json(state_dir, WORDS_FILE, {"spent": entries[-KEEP:]})


def orchestrator_transcript(
    ports: phone_live.LivePorts, orchestrator: str, session_of: SessionOf
) -> Path | str:
    """The transcript of the orchestrator's session running this command, one bosun reads; else why not."""
    session = session_of()
    if session is None or not orchestrator:
        return ORCHESTRATOR_ONLY
    transcript = session.transcript
    if not session.verifies_quotes or transcript is None or not transcript.is_file():
        return f"bosun cannot check my words in this {session.agent_name} session: {ORCHESTRATOR_ONLY}"
    pids = {
        int(entry["agent"].get("pid") or 0) for entry in ports.entries() if entry.get("name") == orchestrator
    }
    return transcript if session.pid in pids else ORCHESTRATOR_ONLY


def checked(asked: Asked, ask: Ask, transcript: Path, env: Mapping[str, str]) -> phone_words.Spoken | str:
    """My words for <asked> checked in <transcript> (phone_words.spoken), the spent list read; why not, also
    when the spent list cannot be read."""
    state_dir = Path(env["BOSUN_STATE_DIR"])
    speaker = events.speaker(state_dir, env.get("BOSUN_ORCHESTRATOR", ""), env.get("BOSUN_DRAIN_PROMPT", ""))
    prompts = approvals.transcript_prompts(str(transcript))(ask.started)
    replies = approvals.transcript_replies(str(transcript))()
    try:
        spent = {str(e.get("digest")) for e in read_spent(state_dir)}
    except SpentUnreadable as error:
        return f"the list of my words already used ({error}) cannot be read; nothing typed"
    return phone_words.spoken(asked.ask_id, ask, asked.quote, prompts, replies, speaker=speaker, spent=spent)


def spend(state_dir: Path, asked: Asked, window: str, words: phone_words.Spoken) -> None:
    """The prompt recorded as spent before any key: a failed answer spends it too; a retry asks me again."""
    entry = {
        "digest": words.digest,
        "prompt_at": words.at,
        "ask": asked.ask_id,
        "window": window,
        "answer": asked.answer,
        **({"option": asked.option} if asked.option is not None else {}),
        "quote": asked.quote,
        "at": datetime.now(UTC).isoformat(),
    }
    write_spent(state_dir, [*read_spent(state_dir), entry])


def refusal(why: str, window: str | None = None) -> phone_answer.Outcome:
    return phone_answer.Outcome(phone_answer.REFUSED, why, window, reason=phone_answer.TEXT_REFUSED)


NOT_ANSWERED_SO = (
    "only a window's permission prompt (allow or deny) or question (pick one of its options) is answered so; "
    "the phone or the Mac answers it"
)
NOT_AN_OPTION = "--option is not one of the question's options, exactly as bosun phone asks lists them"


def found_ask(ports: WordPorts, asked: Asked) -> tuple[str, Ask, str] | phone_answer.Outcome:
    """The window, the ask and its label for <asked>'s answer; else the outcome that ends it."""
    located = phone_answer.find(asked.ask_id, ports.asks())
    if located is None:
        return phone_answer.Outcome(
            phone_answer.GONE, "no window waits at that ask now", reason=phone_answer.GONE_REASON
        )
    window, ask = located[1]
    choice = phone_words.label(ask, asked.answer, asked.option)
    if choice:
        return window, ask, choice
    fits = phone_words.answerable(ask) and (asked.answer == phone_words.PICK) == (
        ask.kind == phone_words.QUESTION
    )
    return refusal(NOT_AN_OPTION if fits else NOT_ANSWERED_SO, window)


def answer(
    env: Mapping[str, str],
    asked: Asked,
    ports: WordPorts | None = None,
    session_of: SessionOf = agent_state.calling_session,
) -> phone_answer.Outcome:
    """The ask answered on my words, or why not; nothing typed unless every check passed."""
    ports = ports or WordPorts(env)
    if not asked.quote or len(asked.quote) > MAX_QUOTE:
        return refusal(f"--quote takes my exact words, 1 to {MAX_QUOTE} characters")
    if not ports.lock(phone_answer.LOCK_SECONDS):
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, "another answer still runs; nothing typed")
    transcript = orchestrator_transcript(ports, env.get("BOSUN_ORCHESTRATOR", ""), session_of)
    if isinstance(transcript, str):
        return refusal(transcript)
    found = found_ask(ports, asked)
    if isinstance(found, phone_answer.Outcome):
        return found
    window, ask, choice = found
    words = checked(asked, ask, transcript, env)
    if isinstance(words, str):
        return refusal(words, window)
    spend(Path(env["BOSUN_STATE_DIR"]), asked, window, words)
    return phone_answer.answer(asked.ask_id, choice, None, ports)


def said(outcome: phone_answer.Outcome, asked: Asked) -> str:
    if outcome.exit == phone_answer.OK:
        answered = f"'{asked.option}'" if asked.answer == phone_words.PICK else asked.answer
        return f"ok: {outcome.window}'s ask answered {answered} on your words ('{asked.quote}')"
    return f"bosun: {outcome.error or 'not answered'}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun phone", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("asks")
    for name in (phone_words.ALLOW, phone_words.DENY):
        answering = commands.add_parser(name)
        answering.add_argument("id")
        answering.add_argument("--quote", required=True)
    picking = commands.add_parser(phone_words.PICK)
    picking.add_argument("id")
    picking.add_argument("--option", required=True)
    picking.add_argument("--quote", required=True)
    return parser


def main(argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    args = build_parser().parse_args(list(argv))
    if args.command == "asks":
        print("\n".join(phone_words.lines(phone_live.LivePorts(env).asks())))
        return 0
    asked = Asked(args.command, args.id, approvals.normalize(args.quote), getattr(args, "option", None))
    try:
        outcome = answer(env, asked)
    except Exception as error:  # noqa: BLE001 (a backstop: one line, never a traceback with screen text)
        outcome = phone_answer.Outcome(phone_answer.GONE, phone_answer.unexpected(error))
    stream = sys.stdout if outcome.exit == phone_answer.OK else sys.stderr
    print(said(outcome, asked), file=stream)
    return outcome.exit


if __name__ == "__main__":
    with contextlib.suppress(BrokenPipeError):
        sys.exit(main(sys.argv[1:]))
