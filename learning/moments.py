"""A person's working life cut into moments, from its own trace and session alone.

One moment is one waking turn: what the person perceived and was told of its situation, then what
it thought, said, wrote and did until it rested. The runtime traces each rest with the id of the
session's latest record (`agent.trace`), so the session's messages between two rests, and the
trace's records between them, are one stretch of its life. A stretch in which the person made no
reply of its own (what it was told as it fell asleep, a request that lapsed) opens the next
moment. A moment belongs to the day whose span holds the rest that ends it: since everyone rests
at a checkpoint, the trace as a day's checkpoint committed it (tag `day-NN` of the agent's
repository) ends exactly where that day ends. A moment holds the exchanges its trace records give
(`learning.exchanges`), the requests it answered and the conversation it took part in; one that
holds none has nothing in it to learn from.

The moments of a life are numbered from 1 in the order they were lived; a life only grows, so a
number once given always names the same moment. Each has a digest to browse by, a line for each
exchange it holds, and a rendering to read it by, both told in the second person, as the office
tells the person its day, and cut to a length that a night's reading can hold.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from agent.directory import SESSION, TRACE
from agent.runtime import shorten
from agent.session import MessageRecord, read
from infrastructure.git import Repository
from infrastructure.llm import Message, ToolCall
from infrastructure.storage import day_tag
from learning import texts
from learning.exchanges import Exchange, exchanges

ASKED_CHARS = 100
"""The most of who asked or spoke, and what, that a digest tells."""
ANSWERED_CHARS = 80
"""The most of what the person wrote or said back that a digest tells."""
RESULT_CHARS = 2_000
"""The most of one result or argument the person's reading of a moment tells, its middle left
out."""
MOMENT_CHARS = 12_000
"""The most of one moment the person's reading of it tells, its middle left out."""
ANSWERS = frozenset({"written", "unsent"})
"""The kinds of trace record that hold a reply the person wrote as an answer to a request."""


@dataclass(frozen=True)
class Moment:
    """Moment `number` of a life, lived on day `day` from simulated time `start` to `end`:
    `messages`, every message it added to the person's context, in order, the `exchanges` it
    holds, and the `answers` it wrote to requests as replies, whether the office took them or not
    (`written` and `unsent` records)."""

    number: int
    day: int
    start: int
    end: int
    messages: tuple[Message, ...]
    exchanges: tuple[Exchange, ...]
    answers: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Life:
    """The moments of a life of `days` days."""

    moments: tuple[Moment, ...]
    days: int

    def of(self, day: int) -> tuple[Moment, ...]:
        return tuple(moment for moment in self.moments if moment.day == day)

    def get(self, number: int) -> Moment | None:
        return self.moments[number - 1] if 1 <= number <= len(self.moments) else None


def life(root: Path, day: int) -> Life:
    """The life lived up to the checkpoint of day `day` by the person whose agent directory is
    `root`, a repository tagged `day-00` to `day-NN`. Raises ValueError when the trace is not as
    those checkpoints committed it."""
    ends = _ends(root, day)
    moments: list[Moment] = []
    session = read(root / SESSION) if (root / SESSION).exists() else ()
    messages = {r.id: r.message for r in session if isinstance(r, MessageRecord)}
    pending: list[int] = []
    traced: list[dict[str, Any]] = []
    since = 0
    for lived, record in _records(root / TRACE, ends):
        if record["kind"] != "rest":
            traced.append(record)
            continue
        stretch = [i for i in range(since + 1, record["session"] + 1) if i in messages]
        since = record["session"]
        pending += stretch
        if any(messages[i].role == "assistant" for i in stretch):
            if not traced:
                raise ValueError(f"{root / TRACE}: a reply between two rests with nothing traced")
            told = tuple(messages[i] for i in pending)
            start, end = traced[0]["sim_time"], record["sim_time"]
            answers = frozenset(r["text"] for r in traced if r["kind"] in ANSWERS)
            moment = Moment(len(moments) + 1, lived, start, end, told, exchanges(traced), answers)
            moments.append(moment)
            pending, traced = [], []
    return Life(tuple(moments), day)


def digest(moment: Moment, mark: str = "") -> str:
    """Moment `moment` in a line for each exchange it holds, who asked or spoke and what, and the
    first words of what the person wrote or said back, after its number, hour and `mark`; for a
    moment that holds none, the first thing it was told."""
    lines = [
        texts.EXCHANGE.format(
            asked=_cut(_first_line(exchange.asked), ASKED_CHARS),
            answered=_cut(_first_line(exchange.answered), ANSWERED_CHARS),
        )
        for exchange in moment.exchanges
    ]
    if not lines:
        told = next((m.content for m in moment.messages if m.role == "user"), "")
        lines = [texts.NO_EXCHANGE.format(told=_cut(_first_line(told), ASKED_CHARS))]
    return texts.LINE.format(
        number=moment.number, hour=hour(moment.start), mark=mark, exchanges="\n".join(lines)
    )


def rendering(moment: Moment, start_date: date) -> str:
    """Moment `moment` told in full, as the person lived it: what it was told, its thoughts and
    the answers it wrote as replies, and each thing it did followed by what that came to; each
    result and argument cut to `RESULT_CHARS` and the whole to `MOMENT_CHARS`, their middles left
    out."""
    parts: list[str] = []
    calls: dict[str, ToolCall] = {}
    for message in moment.messages:
        text = message.content.strip()
        if message.role == "user":
            parts.append(text)
        elif message.role == "assistant":
            calls = {call.id: call for call in message.tool_calls}
            if text:
                told = texts.WROTE if text in moment.answers else texts.THOUGHT
                parts.append(told.format(text=text))
        else:
            call = calls.get(message.tool_call_id or "")
            parts.append(
                texts.DONE.format(
                    call="" if call is None else _call(call),
                    result=shorten(text, RESULT_CHARS).replace("\n", "\n  "),
                )
            )
    told = texts.MOMENT.format(
        number=moment.number,
        date=told_date(start_date, moment.start),
        start=hour(moment.start),
        end=hour(moment.end),
        body="\n\n".join(part for part in parts if part),
    )
    return shorten(told, MOMENT_CHARS)


def day_date(start_date: date, day: int) -> date:
    """The date of day `day`, day 1 being `start_date`."""
    return start_date + timedelta(days=day - 1)


def told_date(start_date: date, t: int) -> str:
    """The date of simulated time `t` as the office tells it: "Monday 2 March"."""
    return tell(start_date + timedelta(days=t // 86_400))


def tell(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B}"


def hour(t: int) -> str:
    return f"{t % 86_400 // 3600:02d}:{t % 3600 // 60:02d}"


def _ends(root: Path, day: int) -> list[int]:
    """The size of the trace, in bytes, as the checkpoint of each day from 0 to `day` committed
    it."""
    names = [f"{day_tag(d)}:{TRACE}" for d in range(day + 1)]
    sizes = Repository(root).sizes(names)
    ends = [sizes[names[0]] or 0]
    for d, name in enumerate(names[1:], start=1):
        size = sizes[name]
        if size is None or size < ends[-1]:
            raise ValueError(f"{root}: no trace committed at {day_tag(d)} after {day_tag(d - 1)}")
        ends.append(size)
    return ends


def _records(path: Path, ends: Sequence[int]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Each record of the trace `path` up to `ends[-1]` bytes, with the day it belongs to: the
    first whose end lies beyond where the record begins."""
    offset, lived = 0, 1
    if ends[-1] > (path.stat().st_size if path.exists() else 0):
        raise ValueError(f"{path}: the trace is shorter than day {len(ends) - 1} left it")
    if ends[-1] > 0:
        with path.open("rb") as file:
            for line in file:
                if offset >= ends[-1]:
                    break
                while offset >= ends[lived]:
                    lived += 1
                offset += len(line)
                yield lived, json.loads(line)
    if offset != ends[-1]:
        raise ValueError(f"{path}: the trace does not end where day {len(ends) - 1} ended")


def _call(call: ToolCall) -> str:
    arguments = ", ".join(
        f"{key}: {shorten(json.dumps(value, ensure_ascii=False), RESULT_CHARS)}"
        for key, value in call.arguments.items()
    )
    return f"{call.name}({arguments})"


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _cut(text: str, limit: int) -> str:
    """`text`, or as many of its first words as `limit` characters hold, and an ellipsis."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    return (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" ,;:…") + "…"
