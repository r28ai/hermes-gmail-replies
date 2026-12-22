"""Who a reply goes to, and the headers that keep it in its conversation. No network here."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

_ADDRESS = re.compile(r'[^\s<>"(),:;@]+@[^\s<>"(),:;@]+')
_GMAIL = {"gmail.com", "googlemail.com"}


class Unanswerable(Exception):
    """This message can't be answered. The text says why."""


@dataclass(frozen=True)
class Person:
    email: str
    name: str = ""
    main: bool = False
    """The account's own address, and the one it sends from by default."""

    def __str__(self) -> str:
        """`"Müller, Jörg" <jorg@example.de>`, quoted so a comma in a name can't split it."""
        if not self.name:
            return self.email
        quoted = self.name.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{quoted}" <{self.email}>'


@dataclass(frozen=True)
class Reply:
    sender: Person
    to: tuple[Person, ...]
    cc: tuple[Person, ...]
    subject: str
    thread_id: str
    in_reply_to: str | None
    references: str | None
    asked_by: Person | None
    """The original's sender, when they asked for replies to go to someone else."""

    @property
    def recipients(self) -> tuple[Person, ...]:
        return self.to + self.cc


def people(header: str | None) -> tuple[Person, ...]:
    """The addresses in a To, Cc, From or Reply-To header.

    Gmail decodes names before returning them, so `"Müller, Jörg" <j@x.de>` can arrive as
    `Müller, Jörg <j@x.de>`. The standard parser reads that as two people. A piece with no address
    in it belongs to the name that follows.
    """
    found: list[Person] = []
    waiting: list[str] = []
    for piece in _split(header or ""):
        named = re.fullmatch(r"(?s)(.*)<([^<>]*)>[^<>]*", piece)
        address = _ADDRESS.fullmatch(named[2].strip()) if named else _ADDRESS.search(piece)
        if address is None:
            waiting.append(piece)
            continue
        name = ", ".join([*waiting, named[1]]) if named else ""
        found.append(Person(address[0], _display_name(name)))
        waiting = []
    return tuple(_unique(found))


def _split(header: str) -> list[str]:
    """Split on the commas and semicolons outside quotes and angle brackets."""
    pieces, start, quoted, angled, escaped = [], 0, False, False, False
    for at, char in enumerate(header):
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"' and not angled:
            quoted = not quoted
        elif char in "<>" and not quoted:
            angled = char == "<"
        elif char in ",;" and not quoted and not angled:
            pieces.append(header[start:at])
            start = at + 1
    pieces.append(header[start:])
    return [piece.strip() for piece in pieces if piece.strip()]


def _display_name(text: str) -> str:
    """The name as a person reads it: no quoting, and nothing invisible that could disguise it."""
    text = re.sub(r"\\(.)", r"\1", re.sub(r'(?<!\\)"', "", text))
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _unique(found: Iterable[Person], besides: Iterable[Person] = ()) -> list[Person]:
    seen = {person.email.lower() for person in besides}
    kept = []
    for person in found:
        if person.email.lower() not in seen:
            seen.add(person.email.lower())
            kept.append(person)
    return kept


def _mailbox(email: str) -> str:
    """One spelling per mailbox: `Me+shop@x.com` is `me@x.com`, and Gmail ignores dots."""
    local, _, domain = email.lower().rpartition("@")
    local = local.partition("+")[0]
    if domain in _GMAIL:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def reply_to(message: Mapping, mine: Sequence[Person], reply_all: bool = False) -> Reply:
    """The reply to `message`, a Gmail message as Charter returns it.

    `mine` is every address the user sends from, the default first.
    """
    labels = message.get("labelIds") or []
    if "DRAFT" in labels:
        raise Unanswerable(
            "That message is a draft that was never sent, so nobody can be answered."
        )

    headers = message.get("headers") or {}
    own = {_mailbox(person.email): person for person in reversed(mine)}
    author, asked, addressed, copied = (
        people(headers.get(name)) for name in ("From", "Reply-To", "To", "Cc")
    )

    def others(candidates: Iterable[Person]) -> tuple[Person, ...]:
        return tuple(p for p in candidates if _mailbox(p.email) not in own)

    # A message the user sent continues to the people it was sent to. A contact form also writes
    # from the user's own address, but it arrives without the SENT label and its Reply-To is the
    # customer. A note to self has nobody else in it and stays with its author.
    if "SENT" in labels:
        to = others(addressed) or others(copied) or others(asked) or addressed
    else:
        to = others(asked) or others(author) or others(addressed) or asked or author
    if not to:
        raise Unanswerable("That message has no address to answer.")

    cc = tuple(_unique(others(addressed + copied), besides=to)) if reply_all else ()
    answered = {person.email.lower() for person in to}
    passed_over = [p for p in others(author) if p.email.lower() not in answered]

    # Answer from the address the other person already knows, never from one they haven't seen.
    met = author + addressed + copied if "SENT" in labels else addressed + copied
    sender = next((own[_mailbox(p.email)] for p in met if _mailbox(p.email) in own), mine[0])

    message_id = _line(headers.get("Message-ID"))
    earlier = _line(headers.get("References")) or _line(headers.get("In-Reply-To"))
    return Reply(
        sender=sender,
        to=to,
        cc=cc,
        subject=_subject(headers.get("Subject")),
        thread_id=message["threadId"],
        in_reply_to=message_id or None,
        references=" ".join(part for part in (earlier, message_id) if part) or None,
        asked_by=passed_over[0] if passed_over else None,
    )


def _line(value: str | None) -> str:
    return " ".join((value or "").split())


def _subject(original: str | None) -> str:
    """`Re: ` once, whatever case the last mail client wrote it in."""
    subject = _line(original)
    return subject if subject.lower().startswith("re:") else f"Re: {subject}".strip()
