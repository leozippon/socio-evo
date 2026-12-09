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
tells the person its day, dated and timed by the office's own calendar of working days
(`world.clock`). The digest is cut to a line an exchange; the rendering tells whole what the
person was told and what it wrote, and cuts what its calls came to.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from agent import texts as runtime_texts
from agent.directory import SESSION, TRACE
from agent.runtime import shorten
from agent.session import MessageRecord, read
from infrastructure.git import Repository
from infrastructure.llm import Message, ToolCall
from infrastructure.storage import day_tag
from learning import texts
from learning.exchanges import Exchange, exchanges
from world.clock import clock_time, tell_date, working_day

ASKED_CHARS = 100
"""The most of who asked or spoke, and what, that a digest tells."""
ANSWERED_CHARS = 80
"""The most of what the person wrote or said back that a digest tells."""
RESULT_CHARS = 2_000
"""The most of what one call came to (a file, a page or the register read, a listing) that the
person's reading of a moment tells, its middle left out."""
MOMENT_CHARS = 32_000
"""The most of one moment the person's reading of it tells, its middle left out: more than a
waking turn comes to unless it ran on without rest, so that a moment is read whole."""
AHEAD, BACK = runtime_texts.NEWS_AHEAD.replace("{result}", "").split("{news}")
"""What the runtime writes before the news it tells ahead of a call's result, and between that
news and the result."""


@dataclass(frozen=True)
class Moment:
    """Moment `number` of a life, lived on day `day` from simulated time `start` to `end`:
    `messages`, every message it added to the person's context, in order, and the `exchanges` it
    holds."""

    number: int
    day: int
    start: int
    end: int
    messages: tuple[Message, ...]
    exchanges: tuple[Exchange, ...]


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
            moments.append(Moment(len(moments) + 1, lived, start, end, told, exchanges(traced)))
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
        number=moment.number, hour=clock_time(moment.start), mark=mark, exchanges="\n".join(lines)
    )


def rendering(moment: Moment, start_date: date) -> str:
    """Moment `moment` told in full, as the person lived it: what it was told, what it wrote to
    itself beside what it did, and each thing it did followed by what that came to. What it was
    told and what it wrote stand whole and as written, the text of an answer, of what it said or
    wrote to someone, of a journal or a note among them. What a call came to is cut to
    `RESULT_CHARS`, and a moment longer than `MOMENT_CHARS` to that, their middles left out."""
    parts: list[str] = []
    calls: dict[str, ToolCall] = {}
    for message in moment.messages:
        text = message.content.strip()
        if message.role == "user":
            parts.append(text)
        elif message.role == "assistant":
            calls = {call.id: call for call in message.tool_calls}
            if text:
                parts.append(texts.THOUGHT.format(text=text))
        else:
            call = calls.get(message.tool_call_id or "")
            parts.append(
                texts.DONE.format(
                    call="" if call is None else _call(call),
                    result=_result(text).replace("\n", "\n  "),
                )
            )
    told = texts.MOMENT.format(
        number=moment.number,
        date=tell_date(working_day(moment.start), start_date),
        start=clock_time(moment.start),
        end=clock_time(moment.end),
        body="\n\n".join(part for part in parts if part),
    )
    return shorten(told, MOMENT_CHARS)


def _result(text: str) -> str:
    """What a call came to, `text` as the session holds it, cut to `RESULT_CHARS`; news the
    person was told ahead of it stands whole before it."""
    if text.startswith(AHEAD) and BACK in text:
        news, result = text.split(BACK, 1)
        return f"{news}{BACK}{shorten(result, RESULT_CHARS)}"
    return shorten(text, RESULT_CHARS)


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
    """`call` as the person made it: its name and its arguments, every text among them whole and
    as the person wrote it, in the quotation marks the office tells words in."""
    arguments = ", ".join(
        f"{key}: “{value}”"
        if isinstance(value, str)
        else f"{key}: {json.dumps(value, ensure_ascii=False)}"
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
