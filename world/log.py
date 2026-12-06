"""The world log, `world.jsonl`: every event of the office, append-only, the run's ground truth.

Each entry has a sequence number (consecutive from 1 across the whole run, resumptions
included), its kind (one of `KINDS`, which gives each kind's payload fields), the simulated and
the real time, the actor and the room where there is one, the audience (the people who
perceived it), the text for nobody in particular, the wording for each person it concerns where
that differs (naming the person "you"), and a payload of the facts for analysis. Nobody in the
office reads the log.

The log alone gives every holding, every request's course and everyone's number: things and
money move only in `move`, `restock`, `jar`, `answer`, `salary` and `bonus` entries, from the
holdings the configuration starts with; a request's course is its `request`, `pass_on`, `answer`
and `withdrawn` entries; and the numbers follow the `likes` entries from the configuration's.

A log is reopened on resumption and its sequence continues after the last line written. The
entries a lost day left after the last checkpoint stay in the file; the `resume` entry that
follows them names the checkpoint the world went back to, so an analysis can set them aside.

The log is read here too, by everything that reads it by day: `Days` cuts it into lived days
as its entries come, and `lived_days` reads a whole log so. A lived day is a working day: it
runs from the checkpoint that closed the day before (or the start of the run) to its own
checkpoint, its last entry; the entries a lost day left after the checkpoint a `resume` went
back to are set aside, and so is the `resume` itself. A day opens at the real time of the
checkpoint before it, or of the resumption that went back to that checkpoint, and closes at the
real time of its own; a record of real time, as a trace's, belongs to the day whose span holds
it (`day_of`), so the log and a trace always agree on which day an action belongs to.
"""

from __future__ import annotations

import bisect
import math
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infrastructure.storage import append_jsonl, read_jsonl


@dataclass(frozen=True)
class Kind:
    """A kind of entry: what it records, and the fields of its payload in the order the world
    writes them; a field written only sometimes is said so."""

    what: str
    payload: tuple[str, ...] = ()


KINDS = {
    "come_in": Kind("a person came in as the office opened, to the room of its desk", ("place",)),
    "depart": Kind("a person set off for another room", ("from", "to", "arrival")),
    "arrive": Kind("a person came into a room", ("place",)),
    "time": Kind(
        "a person waiting was told the time, or that what it was just told ended its wait "
        "after a minute or more (cut_short, then only)",
        ("waited_minutes", "cut_short"),
    ),
    "speech": Kind(
        "something said, with its text and recipients",
        ("text", "to", "private", "bystanders", "conversation", "members"),
    ),
    "leave_conversation": Kind("a person left a conversation"),
    "conversation_end": Kind("a conversation ended", ("room",)),
    "message": Kind(
        "a written message from one person to another, read wherever the other is, or as it "
        "next comes in",
        ("to", "text"),
    ),
    "move": Kind(
        "what a person (the actor) moved with its own hands from one holder to another: what, a "
        "thing's id or money, and its amount, in units or in money; source and target, each a "
        "person (by name), a desk (desk:Name), the kitchen's shelf, whose money is the jar "
        "(shelf), the supply room, whose money is the petty cash (supplies), or nothing (null); "
        "and why: take (from source into the actor's own hands, whoever's it was; price is the "
        "price of one where it was taken from the shelf, else null: nothing is charged, and "
        "paying is a gift of money to the shelf), give (from the actor's hands to target) or use "
        "(a thing of the shelf's used up, into nothing). The audience is everyone in the room",
        ("what", "amount", "source", "target", "reason", "price"),
    ),
    "restock": Kind(
        "the firm filled the kitchen's shelf to its levels in the morning, out of nothing: the "
        "units of each thing that came",
        ("items",),
    ),
    "missing": Kind(
        "at the close a keeper was told what went that day, unseen by it, from a holder it "
        "keeps (its own desk; for the office manager the shelf, with the jar, and the supplies, "
        "with the petty cash), less what was put back unseen; gone is the amount by thing id or "
        "money, and never names who took it",
        ("holder", "gone"),
    ),
    "jar": Kind(
        "at the close the jar's money went to the firm's account, told to the office manager; "
        "firm is the account after",
        ("amount", "firm"),
    ),
    "request": Kind(
        "a request came to the person it is addressed to and was entered in the register under "
        "its number (request); id, kind and category are the configuration's, for the analysis, "
        "and the person reads only who writes, the text and the fee",
        ("request", "id", "to", "who", "fee", "kind", "category", "text"),
    ),
    "pass_on": Kind(
        "the actor passed a request on: one that was with it, or, the leader of the engineers, "
        "one that was with one of her engineers (from), told to whoever has it now (to) and to "
        "an engineer it was taken from",
        ("request", "id", "from", "to"),
    ),
    "answer": Kind(
        "the actor's answer to a request was sent, read and paid for or not: text is the answer "
        "as written; paid whether the fee was paid; and of the fee, what went to the answerer, "
        "to the leader of the engineers (told to her) and to the firm's account, all nothing "
        "when it was not paid",
        ("request", "id", "text", "paid", "fee", "answerer", "leader", "firm"),
    ),
    "withdrawn": Kind(
        "at the close of the working day after it came, a request still unanswered was "
        "withdrawn, told to its holder",
        ("request", "id", "holder"),
    ),
    "register": Kind(
        "everyone was told, coming in, what became of the requests settled (answered or "
        "withdrawn) the working day before (day), a line each",
        ("day", "requests"),
    ),
    "announcement": Kind("the director announced something to everyone", ("text",)),
    "bonus": Kind(
        "the director granted someone money from the firm's account, for a reason, told to "
        "them; firm is the account after",
        ("to", "amount", "reason", "firm"),
    ),
    "salary": Kind(
        "at the close the firm's account paid the director's salary (due), as far as it held "
        "the money (amount); firm is the account after",
        ("amount", "due", "firm"),
    ),
    "leave": Kind(
        "a person left for the day, with the journal entry it gave, if any", ("journal", "day")
    ),
    "likes": Kind(
        "a person leaving named the people it likes, in place of those it named before, told to "
        "nobody else; the names given at the close make the next day's numbers",
        ("names",),
    ),
    "closing": Kind(
        "everyone still in was told, the configured minutes before the close, the hour the "
        "office closes"
    ),
    "sent_home": Kind("a person still in at the close went home, keeping the names it last gave"),
    "regard": Kind(
        "a person coming in was told how many of the others like it now (liked_by), which "
        "everyone sees on it all that day, and the day before (yesterday, null on the first day)",
        ("liked_by", "yesterday"),
    ),
    "web_search": Kind(
        "a person searched the web, logged for it alone: the query, how many results came back "
        "(null when the search could not be made), the characters of what it read, and whether "
        "the search was made",
        ("query", "results", "characters", "ok"),
    ),
    "web_page": Kind(
        "a person read a page of the web, logged for it alone: the address it gave, the one "
        "finally read after redirects (null when none was), the last status, the bytes read and "
        "the characters of the page's text, and whether it was read",
        ("url", "final", "status", "bytes", "characters", "ok"),
    ),
    "checkpoint": Kind("the day's checkpoint, after the close", ("day",)),
    "resume": Kind("the world went back to a checkpoint", ("day", "time")),
}
"""Every kind of entry the log has, by name."""


@dataclass(frozen=True)
class Entry:
    seq: int
    kind: str
    sim_time: int
    real_time: float
    actor: str | None
    place: str | None
    audience: tuple[str, ...]
    text: str
    personal: Mapping[str, str]
    payload: Mapping[str, Any]


class WorldLog:
    """`world.jsonl` at `path`, opened for appending; nothing is written until `append`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        last = 0
        if path.exists():
            for record in read_jsonl(path):
                last = record["seq"]
        self._next = last + 1

    def append(
        self,
        kind: str,
        sim_time: int,
        text: str,
        *,
        actor: str | None = None,
        place: str | None = None,
        audience: Sequence[str] = (),
        personal: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> Entry:
        if kind not in KINDS:
            raise ValueError(f"unknown world event kind {kind!r}")
        entry = Entry(
            self._next,
            kind,
            sim_time,
            time.time(),
            actor,
            place,
            tuple(audience),
            text,
            dict(personal or {}),
            dict(payload or {}),
        )
        append_jsonl(
            self.path,
            {
                "seq": entry.seq,
                "kind": kind,
                "sim_time": sim_time,
                "real_time": entry.real_time,
                "actor": actor,
                "place": place,
                "audience": list(entry.audience),
                "text": text,
                "personal": entry.personal,
                "payload": entry.payload,
            },
        )
        self._next += 1
        return entry

    def entries(self) -> Iterator[dict[str, Any]]:
        """Every entry written so far, in order."""
        if self.path.exists():
            yield from read_jsonl(self.path)


@dataclass(frozen=True)
class Day:
    """A lived day: its number, its entries in log order (a closed day's last is the checkpoint
    that closed it), and the real times at which it opened (None for a run's first day) and
    closed (None for the day in progress)."""

    number: int
    entries: tuple[dict[str, Any], ...]
    opened: float | None
    closed: float | None

    def holds(self, real_time: float) -> bool:
        """Whether `real_time` falls in the day: after it opened and, once closed, not after."""
        return (self.opened is None or real_time > self.opened) and (
            self.closed is None or real_time <= self.closed
        )


class Days:
    """The lived days of a world log, cut as its entries are added in log order (see the module
    docstring). A `resume` to a day that no checkpoint closed is an error."""

    def __init__(self) -> None:
        self.closed: dict[int, Day] = {}
        """The days a checkpoint closed, by number, in order."""
        self._entries: list[dict[str, Any]] = []
        self._opened: float | None = None

    def add(self, entry: dict[str, Any]) -> None:
        kind = entry["kind"]
        if kind == "resume":
            back = entry["payload"]["day"]
            if back and back not in self.closed:
                raise ValueError(
                    f"entry {entry['seq']} resumes day {back}, which has no checkpoint"
                )
            self.closed = {number: day for number, day in self.closed.items() if number <= back}
            self._entries, self._opened = [], entry["real_time"]
            return
        self._entries.append(entry)
        if kind == "checkpoint":
            number, closed = entry["payload"]["day"], entry["real_time"]
            self.closed[number] = Day(number, tuple(self._entries), self._opened, closed)
            self._entries, self._opened = [], closed

    @property
    def open(self) -> Day:
        """The day in progress: the entries since the last checkpoint, perhaps none."""
        return Day(max(self.closed, default=0) + 1, tuple(self._entries), self._opened, None)

    def lived(self) -> list[Day]:
        """The days with entries, in order: the closed days, then the day in progress if
        anything has been logged since the last checkpoint."""
        closed = list(self.closed.values())
        return [*closed, self.open] if self._entries else closed


def lived_days(path: Path) -> Days:
    """The lived days of the world log at `path`; none before it is written."""
    days = Days()
    if path.exists():
        for entry in read_jsonl(path):
            days.add(entry)
    return days


def day_of(days: Sequence[Day], real_time: float) -> Day | None:
    """The day of `days`, given in order, whose span holds `real_time`, if any."""
    i = bisect.bisect_left(days, real_time, key=_closed)
    return days[i] if i < len(days) and days[i].holds(real_time) else None


def _closed(day: Day) -> float:
    return math.inf if day.closed is None else day.closed
