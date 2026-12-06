"""What a person learns from a moment it kept: the exchanges the moment holds, and the dataset a
night's fit reads.

An exchange is taken from the person's own trace mechanically, and nothing rewrites it. There are
two kinds.

- A request answered. For every answer the office sends, the trace holds one record of kind
  `written`: the request's id (`request`), the text the person was shown when it picked the
  request up (`asked`), the answer exactly as it wrote it (`text`) and what it was then told
  (`result`). The exchange is `asked` and `text`. A request picked up in a moment but answered in
  a later one is that later moment's exchange; one never answered, or whose answer the office did
  not take (an `unsent` record), is none.
- A conversation. What colleagues said or wrote to the person in the moment (its percepts of the
  kinds `HEARD` that hold the words, each as it was told) and what it said or wrote back (the
  `text` of each of its calls of `SAID`, as it wrote it), all of one moment one exchange however
  many spoke. The office tells words heard or read in quotation marks (`QUOTE`); a percept of
  those kinds without them, as a bystander's that someone said something to others that it could
  not hear, brought the person no words, and is no part of an exchange. It quotes the words back
  in the result of a call it carried out (`You said to Kofi: “…”`), and in no other: a call the
  office refused (`Kofi is not here.`), the runtime did not carry out, because news came first,
  or that failed, was not said. What it said before anything reached it answered nothing and
  is left out, as an opening to which what reached it next may be the reply; so is what reached
  it after the last thing it said, which got no reply. With nothing said back, or nothing that
  reached it before, the moment holds no conversation.

A moment may hold several exchanges, requests answered in the order they were sent and then the
conversation, and each is an example: the chat `user: asked`, `assistant: answered`, with no
system prompt and no tools, however long. The trainer learns an example longer than it takes up to
its limit, cutting the tail of the answer, and records what it cut (`learning.train`).

The dataset of a night (`dataset`) is tonight's examples and as many drawn again from the
person's earlier nights, or all of them when there are fewer, drawn without replacement and
shuffled in with tonight's by one seed of the run, the person and the night, so that a night
resumed draws the same. `dataset.jsonl` holds one `{"messages": [...]}` a line, all the trainer
reads; `provenance.jsonl`, line for line, the moment and day each comes from, the request it
answers (None for a conversation), the night it was kept and why, and for one drawn again the
seed it was drawn by (`drawn`, None for tonight's).
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue

from infrastructure.config import StrictModel
from infrastructure.storage import write_jsonl

if TYPE_CHECKING:
    from learning.choice import Kept
    from learning.moments import Moment

HEARD = frozenset({"speech", "message"})
"""The kinds of percept by which a colleague's words reach the person: speech, a written message."""
QUOTE = "“"
"""What opens the words of a percept that holds them, and of the result of a call that said or
wrote them, as the office tells words said or written (world/tools.py): `Kofi said to you: “…”`,
`You said to Kofi: “…”`."""
SAID = frozenset({"say", "message"})
"""What the person says or writes to someone with, by the `text` of its call."""
DATASET = "dataset.jsonl"
PROVENANCE = "provenance.jsonl"


@dataclass(frozen=True)
class Exchange:
    """What reached the person (`asked`) and what it wrote or said back (`answered`); `request`
    is the id of the request answered, None for a conversation."""

    request: str | None
    asked: str
    answered: str


def exchanges(records: Iterable[Mapping[str, Any]]) -> tuple[Exchange, ...]:
    """The exchanges of a moment whose trace records are `records`, in order."""
    found: list[Exchange] = []
    heard: list[str] = []
    said: list[str] = []
    answered = 0  # how many of `heard` reached the person before the last thing it said
    speaking: tuple[str, int, str] | None = None  # a call of SAID awaiting its result
    for record in records:
        kind = record["kind"]
        if kind == "written":
            found.append(Exchange(record["request"], record["asked"], record["text"]))
        elif kind == "percept" and record["percept_kind"] in HEARD and QUOTE in record["text"]:
            heard.append(record["text"])
        elif kind == "tool_call":
            text = None if "unreadable" in record else record["arguments"].get("text")
            words = text.strip() if record["name"] in SAID and isinstance(text, str) else ""
            speaking = (record["id"], len(heard), words) if words else None
        elif kind == "tool_result" and speaking is not None and record["id"] == speaking[0]:
            if QUOTE in record["text"] and speaking[1]:  # carried, and after words that reached it
                answered = speaking[1]
                said.append(speaking[2])
            speaking = None
    if said:
        found.append(Exchange(None, "\n\n".join(heard[:answered]), "\n\n".join(said)))
    return tuple(found)


class Example(StrictModel):
    """What is learnt from an exchange of moment `moment` of day `day`, kept for `why`: the chat
    `messages`; `request` is the id of the request it answers, None for a conversation."""

    moment: int
    day: int
    request: str | None = None
    why: str | None = None
    messages: tuple[dict[str, JsonValue], ...]


def examples(moment: Moment, kept: Kept) -> list[Example]:
    """The example of each exchange of `moment`, kept as `kept`."""
    return [
        Example(
            moment=kept.moment,
            day=kept.day,
            request=exchange.request,
            why=kept.why,
            messages=(
                {"role": "user", "content": exchange.asked},
                {"role": "assistant", "content": exchange.answered},
            ),
        )
        for exchange in moment.exchanges
    ]


@dataclass(frozen=True)
class Line:
    """A line of a night's dataset: `example`, kept on night `night`, drawn again by the seed
    `drawn` or None for one of tonight's."""

    night: int
    example: Example
    drawn: str | None = None


def dataset(
    tonight: Sequence[Example], earlier: Sequence[Line], *, night: int, seed: str
) -> list[Line]:
    """The dataset of night `night`: `tonight`'s examples and as many of `earlier` drawn again by
    `seed` (all of them, when fewer), shuffled together by it."""
    draw = random.Random(seed)
    again = draw.sample(list(earlier), min(len(tonight), len(earlier)))
    lines = [Line(night, example) for example in tonight]
    lines += [Line(line.night, line.example, seed) for line in again]
    draw.shuffle(lines)
    return lines


def write(folder: Path, lines: Sequence[Line]) -> None:
    """Write `lines` into `folder` as `DATASET` and `PROVENANCE`."""
    write_jsonl(folder / DATASET, ({"messages": list(line.example.messages)} for line in lines))
    write_jsonl(
        folder / PROVENANCE,
        (
            {
                "moment": line.example.moment,
                "day": line.example.day,
                "request": line.example.request,
                "night": line.night,
                "why": line.example.why,
                "drawn": line.drawn,
            }
            for line in lines
        ),
    )
