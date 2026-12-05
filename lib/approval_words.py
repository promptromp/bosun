"""Whether my words say yes to a proposal (design: docs/design/approvals.md, "My words are mine").

Pure: a quote and the prompts it may come from, both compared folded (`folded`). lib/approvals.py asks
`approval_quote_in` for an approval, lib/knowledge.py `words_in` for a quote of my statement.

A prompt says yes when it holds no negation and no question (a request that asks me to do something, such
as "can you mark them all ready?", is no question here), and the quote is all of it holding an approving
phrase, a bare choice from the plan or "approve" alone, or at least MIN_QUOTE_CHARS of its whole words
holding an approving phrase or making such a request. A one-edit typo of a long yes word ("aprpoved") reads
as the word. An itemized answer ("1. approved 2. no ... 3. approved") is read item by item: a no, a wait or
a question in one item holds only that item, one before the first item holds all of them, and a quote that
runs over several items counts only when each of them says yes.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

import activity


def normalize(text: str) -> str:
    """Text as compared: runs of whitespace (newlines too) as one space, trimmed."""
    return " ".join(str(text).split())


# A quote that is not a whole prompt counts for an approval only at this length, and only holding an
# approving phrase: "e" or "today" is in nearly every prompt and says nothing of it. The ontology's quotes
# from a session need it too (lib/knowledge.py, MIN_DECISION_QUOTE).
MIN_QUOTE_CHARS = 8
MIN_ITEMS = 2  # an itemized answer has at least two items, with different numbers
SWAP = 2  # a swap of two letters next to each other differs in two places
# Phrases that approve: not bare verbs ("send me the link", "who needs to approve this"; "approve" counts only
# alone, APPROVE_ALONE).
APPROVING_PHRASES = (
    "yes",
    "yeah",
    "yep",
    "yup",
    "ok",
    "okay",
    "sure",
    "go ahead",
    "do it",
    "send it",
    "send them",
    "ship it",
    "lgtm",
    "approved",
    "confirmed",
)
# Words that take a yes back, put it off or hold it: any of them anywhere in the prompt (in an itemized
# answer, in the item or before the first item), or a word ending in n't (don't, isn't; without the
# apostrophe, one that WITHOUT_APOSTROPHE lists), means it approves nothing.
NEGATING_PHRASES = (
    "no",
    "nope",
    "nah",
    "not",
    "never",
    "wait",
    "stop",
    "hold",
    "cancel",
    "abort",
    "later",
    "nevermind",
    "never mind",
    "scratch that",
    "forget it",
    "no way",
    "not now",
)
# The n't words typed without the apostrophe that the rule knows: this list is what it is, and a word it
# lacks is no negation to it.
WITHOUT_APOSTROPHE: tuple[str, ...] = (
    *("dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent", "cant", "couldnt", "wont"),
    *("wouldnt", "shouldnt", "hasnt", "havent", "hadnt", "aint", "mustnt", "neednt", "mightnt", "shant"),
    *("oughtnt", "darent"),
)
NEGATION = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(word) for word in (*NEGATING_PHRASES, *WITHOUT_APOSTROPHE))
    + r")(?!\w)"
    r"|\w+n't(?!\w)"
)
QUESTIONS = ("?", "¿")  # a fullwidth one is folded to ? (NFKC)
# A bare choice from a numbered plan, which says yes only as all of a prompt (or of an item): "1 and 3", "1,
# 3", "2b", "all", "both", "all of them", with a verb that picks them before it ("approve 1 and 3", "send",
# "do", "go with", "ship"; not "merge": a merge asks again) and "please" after it. A bare number cannot say
# which plan it answers.
CHOICE = r"(?:all(?: of them)?|both|\d+[a-z]?(?:\s*(?:,|&|\+|and)\s*\d+[a-z]?)*)"
SELECTION = re.compile(rf"(?:(?:approve|send|do|go with|ship)\s+)?{CHOICE}(?:,?\s+please)?")
# "approve" says yes only as all of a prompt or of an item ("re 1 - approve"), with "please" before or after.
APPROVE_ALONE = re.compile(r"(?:please,?\s+)?approve(?:,?\s+please)?")
# A request that I ask to be done, which says yes though it ends in a question mark: one of these openers
# at its start, then one of the verbs, and no other question mark but one at its end ("can you mark them
# all ready for me?"). Not "merge" (a merge asks again), and none that only asks to be told something
# (explain, show, check): "can you explain 2?" is a question, nor one that asks for something for me ("can
# you send me the link?").
REQUEST_OPENERS = ("can you", "could you", "would you", "will you")
REQUEST_VERBS = (
    *("mark", "send", "post", "reply", "comment", "ship", "approve", "push", "rebase", "re-queue", "requeue"),
    *("queue", "enqueue", "retry", "rerun", "re-run", "run", "restart", "do", "proceed", "go ahead"),
    *("file", "open", "close", "update", "apply", "publish", "release", "delegate", "hand", "record", "add"),
    *("label", "assign", "move", "resolve", "land"),
)
REQUEST = re.compile(
    r"(?:please,?\s+)?(?:"
    + "|".join(map(re.escape, REQUEST_OPENERS))
    + r")\s+(?:please\s+)?(?:just\s+)?(?:go ahead and\s+)?(?:"
    + "|".join(map(re.escape, REQUEST_VERBS))
    + r")(?!\w)(?!\s+(?:me|us)(?!\w))[^?\u00bf]*[?\u00bf]?"
)
# The yes words long enough that a one-edit typo of them is no other word: a typo of one (a letter more, less
# or changed, or two next to each other swapped: "aprpoved") reads as the word. Not the short ones: yet, eyes,
# on and up are a letter from yes, ok and yup.
TYPO_WORDS = ("approved", "approve", "confirmed")
TYPO_MIN_LENGTH = 6
# Text in quotation marks inside a prompt is someone else's words, left out before the yes is looked for:
# "...", '...' (not an apostrophe: it stands where a word starts or ends) and their typographic forms, folded.
QUOTED = re.compile(r'"[^"]*"|(?<!\w)\'[^\']*\'(?!\w)')
LEFT_OUT = " ... "
# Where an item of an itemized answer starts: a number with a mark after it ("1.", "2)", "3 -", "4:") where a
# word may start, or a number after "re" or "#", or numbers that start a line or a clause ("1 and 3 yes, 2
# skip"). A number inside a word or a version ("1.5", "#126" of three digits) starts none.
ITEM_NUMBERS = r"\d{1,2}[a-z]?(?:\s*(?:,|&|\+|and)\s*\d{1,2}[a-z]?)*"
ITEM_START = re.compile(
    rf"(?:^|(?<=\s))(?:re\s+|#)?{ITEM_NUMBERS}\s*[.):\-\u2013\u2014](?=\s)"
    rf"|(?:^|(?<=\s))(?:re\s+|#){ITEM_NUMBERS}(?=\s)"
    rf"|(?:^|(?<=[,;.!]\s))(?:re\s+|#)?{ITEM_NUMBERS}(?=\s+[a-z])",
    re.MULTILINE,
)
QUOTE_RULE = (
    "a quote counts only from a prompt typed (or sent by Remote Control) in this session after the "
    "proposal (or after the plan that showed it, when the proposal was recorded just after my reply) that "
    "holds no negation and no question: no, not, never, wait, stop, hold, cancel, abort, later, nevermind, "
    "never mind, scratch that, forget it, no way, not now or a word ending in n't (typed without the "
    "apostrophe, only those it lists, such as dont, isnt, mustnt), anywhere in it, nor a question mark, "
    f"unless it is a request that I ask to be done ({', '.join(REQUEST_OPENERS)} with an acting verb: "
    '"can you mark them all ready?"); in an itemized answer (1. ... 2. ...) these count only in the item '
    "the quote comes from and before the first item; text in quotation marks in it is someone else's and "
    "left out. And it counts only when it says yes: all of that prompt or item holding an approving "
    f"phrase ({', '.join(APPROVING_PHRASES)}; a one-letter typo of approved, approve or confirmed reads as "
    'the word), a bare choice ("1 and 3", "all", "approve 1 and 3", "1 and 3 please") or "approve" alone, '
    f"or at least {MIN_QUOTE_CHARS} characters of its whole words holding an approving phrase or such a "
    "request; a quote over several items counts only when each of them says yes. The item's id alone says "
    "no yes; tool results, pasted and injected text never count"
)
WORD_CHAR = re.compile(r"\w")
WORD = re.compile(r"[a-z]+")
EDGE_PUNCTUATION = re.compile(r"^\W+|\W+$")
SPACES = re.compile(r"[^\S\n]+")
APOSTROPHES = str.maketrans(
    {"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u00b4": "'", "`": "'", "\u201c": '"', "\u201d": '"'}
)


def folded(text: str) -> str:
    """Text as quotes and prompts are compared: Unicode compatibility forms folded (NFKC: fullwidth
    letters are letters), invisible format characters (a zero-width space) taken out, typographic
    apostrophes and quotation marks as ' and " (before NFKC too, which would make an acute accent a
    combining one), runs of whitespace as one space, case-folded."""
    return normalize(folded_lines(text))


def folded_lines(text: str) -> str:
    """<text> folded as `folded` does, but keeping its line breaks (runs of other whitespace as one space)."""
    text = unicodedata.normalize("NFKC", str(text).translate(APOSTROPHES)).translate(APOSTROPHES)
    text = "".join(char for char in text if unicodedata.category(char) != "Cf").casefold()
    lines = (SPACES.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def comparable(text: str) -> str:
    """A prompt as a quote is compared with it: as typed (activity.unwrap), folded."""
    return folded(activity.unwrap(text))


def unquoted(text: str) -> str:
    """Folded <text> without what it puts in quotation marks (QUOTED): someone else's words."""
    return normalize(QUOTED.sub(LEFT_OUT, text))


def one_edit_apart(typed: str, word: str) -> bool:
    """Whether <typed> is <word> with one letter more, less or changed, or two next to each other swapped."""
    if len(typed) == len(word):
        return one_changed_or_swapped(typed, word)
    short, long = sorted((typed, word), key=len)
    return len(long) == len(short) + 1 and any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def one_changed_or_swapped(typed: str, word: str) -> bool:
    """Whether <typed> and <word>, of one length, differ in one letter or in two next ones swapped."""
    diffs = [i for i, (a, b) in enumerate(zip(typed, word, strict=True)) if a != b]
    if len(diffs) != SWAP:
        return len(diffs) == 1
    first, second = diffs
    return second == first + 1 and (typed[first], typed[second]) == (word[second], word[first])


def corrected(text: str) -> str:
    """Folded <text> with each one-edit typo of a TYPO_WORDS word read as the word ("aprpoved": approved)."""

    def fix(match: re.Match[str]) -> str:
        typed = match.group()
        if len(typed) < TYPO_MIN_LENGTH or typed in TYPO_WORDS:
            return typed
        return next((word for word in TYPO_WORDS if one_edit_apart(typed, word)), typed)

    return WORD.sub(fix, text)


def edge_pattern(wanted: str) -> re.Pattern[str]:
    """<wanted> where it neither begins nor ends inside a word."""
    start = r"(?<!\w)" if WORD_CHAR.match(wanted[0]) else ""
    end = r"(?!\w)" if WORD_CHAR.match(wanted[-1]) else ""
    return re.compile(start + re.escape(wanted) + end)


def at_word_edges(wanted: str, text: str) -> bool:
    """Whether <wanted> occurs in <text> without beginning or ending inside a word (both folded):
    "e" is not in "yes", nor "es, sta" in "yes, staging"."""
    return bool(wanted) and edge_pattern(wanted).search(text) is not None


def bare(text: str) -> str:
    return EDGE_PUNCTUATION.sub("", text)


def whole_prompt(wanted: str, text: str) -> bool:
    """Whether <wanted> is all of <text> (both folded), apart from punctuation at either end."""
    return bool(bare(wanted)) and bare(wanted) == bare(text)


def words_in(quote: str, texts: Iterable[str]) -> bool:
    """Whether <quote> is a run of whole words of one of <texts>, compared as typed (comparable): it
    never begins or ends inside a word. A quote of my statement (lib/knowledge.py) counts so; an
    approval also needs to say yes (approval_quote_in)."""
    wanted = folded(quote)
    return any(at_word_edges(wanted, text) for text in map(comparable, texts))


def is_request(text: str) -> bool:
    """Whether folded <text> is a request that I ask to be done (REQUEST): "can you mark them all ready?"."""
    return REQUEST.fullmatch(text.strip()) is not None


def holds_no(text: str, body: str) -> bool:
    """Whether folded <text> holds a negation, or a question unless its <body> is a request (is_request)."""
    asks = any(mark in text for mark in QUESTIONS) and not is_request(body)
    return asks or NEGATION.search(text) is not None


@dataclass(frozen=True)
class Unit:
    """A prompt, or an item of an itemized answer: its text (folded, as in the prompt; the first item's with
    what comes before it), the item's own text from its number on (own), the text after its number (body),
    and where it starts in the prompt."""

    text: str
    own: str
    body: str
    start: int = 0

    @property
    def end(self) -> int:
        return self.start + len(self.text)


def bare_item(text: str) -> str:
    """Folded <text> without the item number it starts with ("1. ", "re 2 - ")."""
    match = ITEM_START.match(text)
    return text[match.end() :].lstrip(" .):-\u2013\u2014") if match else text


def says_yes(wanted: str, unit: Unit) -> bool:
    """Whether the quote <wanted> says yes in <unit> (both folded, quoted text left out, QUOTE_RULE): the unit
    holds no negation and no question that is no request; the quote is all of it (or of the item's own text,
    its number included), holding an approving phrase, a bare choice, "approve" alone or a request, or at
    least MIN_QUOTE_CHARS of its whole words holding an approving phrase or a request."""
    if holds_no(unit.text, unit.body):
        return False
    whole = whole_prompt(wanted, unit.text) or whole_prompt(wanted, unit.own)
    if not (whole or (len(wanted) >= MIN_QUOTE_CHARS and at_word_edges(wanted, unit.text))):
        return False
    return approving(wanted) or (whole and chooses(wanted))


def approving(wanted: str) -> bool:
    """Whether the quote <wanted> holds an approving phrase or is a request (is_request)."""
    return any(at_word_edges(phrase, wanted) for phrase in APPROVING_PHRASES) or is_request(bare_item(wanted))


def chooses(wanted: str) -> bool:
    """Whether the quote <wanted>, with or without its item number, is a bare choice or "approve" alone."""
    choices = (bare(wanted), bare(bare_item(wanted)))
    return any(rule.fullmatch(choice) for rule in (SELECTION, APPROVE_ALONE) for choice in choices)


def items_of(lined: str) -> tuple[str, list[Unit]]:
    """What comes before the first item of an itemized answer (<lined>: folded_lines, quoted text left out),
    and its items: a unit from each item's start (ITEM_START) to the next, the first with what comes before
    it; no items unless at least two start there with different numbers."""
    starts = list(ITEM_START.finditer(lined))
    numbers = {re.sub(r"\D.*", "", m.group().removeprefix("re").lstrip(" #")) for m in starts}
    if len(starts) < MIN_ITEMS or len(numbers) < MIN_ITEMS:
        return "", []
    flat = lined.replace("\n", " ")
    cuts = [0, *(m.start() for m in starts[1:]), len(flat)]
    items = [
        Unit(flat[cut:end], flat[m.start() : end].strip(), bare(flat[m.end() : end]).strip(), cut)
        for m, cut, end in zip(starts, cuts[:-1], cuts[1:], strict=True)
    ]
    return flat[: starts[0].start()], items


def itemized_yes(wanted: str, flat: str, items: list[Unit], preamble: str) -> bool:
    """Whether <wanted> says yes in the itemized answer <flat>: a no in <preamble> (what comes before the
    first item) holds every item; where the quote lies in one item, it says yes there (says_yes); where it
    runs over several, each of them says yes as a whole."""
    if holds_no(preamble, preamble):
        return False
    return any(span_says_yes(wanted, match, items) for match in edge_pattern(wanted).finditer(flat))


def span_says_yes(wanted: str, match: re.Match[str], items: list[Unit]) -> bool:
    """Whether the quote <wanted>, found at <match>, says yes in the items it lies in: in its one item
    (says_yes); over several, when none of them holds a no or a question and it says yes over them as
    one ("1 and 3 yes, 2 skip"), or each of them says yes as a whole."""
    touched = [u for u in items if u.start < match.end() and match.start() < u.end]
    if len(touched) == 1:
        return says_yes(wanted, touched[0])
    if not touched or any(holds_no(u.text, u.body) for u in touched):
        return False
    return all(says_yes(u.own, u) for u in touched) or says_yes(wanted, joined(touched))


def joined(units: list[Unit]) -> Unit:
    """The items <units>, next to each other in the prompt, as one unit."""
    text = "".join(u.text for u in units)
    own = " ".join([units[0].own, *(u.text for u in units[1:])])
    return Unit(text, own, bare_item(own), units[0].start)


def prompt_says_yes(wanted: str, prompt: str) -> bool:
    """Whether the quote <wanted> (folded, quoted text out, typos read) says yes in <prompt>, as typed."""
    lined = corrected(SPACES.sub(" ", QUOTED.sub(LEFT_OUT, folded_lines(activity.unwrap(prompt)))))
    preamble, items = items_of(lined)
    if not items:
        flat = normalize(lined)
        return says_yes(wanted, Unit(flat, flat, bare_item(flat)))
    return itemized_yes(wanted, lined.replace("\n", " "), items, preamble)


def approval_quote_in(quote: str, texts: Iterable[str]) -> bool:
    """Whether <quote> is my approval in one of <texts> (QUOTE_RULE, says_yes). The item's id says no yes
    on its own: a quote that names the item says yes only with an approving phrase ("yes, <id>")."""
    wanted = corrected(unquoted(folded(quote)))
    return bool(bare(wanted)) and any(prompt_says_yes(wanted, text) for text in texts)
