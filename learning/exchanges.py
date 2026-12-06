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
  or that failed, was not said. What reached the person after the last thing it said got no
  reply and is left out. With nothing said back,
  or nothing that reached it before, the moment holds no conversation.

A moment may hold several exchanges, requests answered in the order they were sent and then the
conversation, and each is an example: the chat `user: asked`, `assistant: answered`, with no
system prompt and no tools. An example the trainer might find longer than `max_length` is dropped
and recorded (`Dropped`), by the session's estimate of tokens and `LENGTH_MARGIN`, since the
trainer refuses every job of a night for one such example, and would again on every resumption.

The dataset of a night (`dataset`) is tonight's examples and as many drawn again from the
person's earlier nights, or all of them when there are fewer, drawn without replacement and
shuffled in with tonight's by one seed of the run, the person and the night, so that a night
resumed draws the same. `dataset.jsonl` holds one `{"messages": [...]}` a line, all the trainer
reads; `provenance.jsonl`, line for line, the moment and day each comes from, the request it
answers (None for a conversation), the night it was kept and why, and for one drawn again the
seed it was drawn by (`drawn`, None for tonight's).
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue

from agent.session import estimate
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
LENGTH_MARGIN = 1.25
"""How much longer than the session's estimate (`agent.session.estimate`, characters / 3, of each
message as JSON) an example's real tokens are allowed to be. On 502 moments of the town, rendered
with the served tokenizer and chat template as the trainer renders them, the real tokens ran from
0.71 to 1.02 times the estimate; an example is kept only if its estimate is at most `max_length` /
1.25, so that one at the highest ratio seen still falls a fifth short of the limit."""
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
            if QUOTE in record["text"]:  # carried: the office quotes the words back
                answered = speaking[1]
                said.append(speaking[2])
            speaking = None
    if said and answered:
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


class Dropped(StrictModel):
    """An exchange of moment `moment` of day `day` left out for being longer than the trainer
    may take: about `tokens` by the estimate."""

    moment: int
    day: int
    request: str | None = None
    tokens: int


def examples(moment: Moment, kept: Kept, max_length: int) -> list[Example | Dropped]:
    """The example of each exchange of `moment`, kept as `kept`, or why it was dropped, for a
    trainer that takes `max_length` tokens."""
    made: list[Example | Dropped] = []
    for exchange in moment.exchanges:
        messages = (
            {"role": "user", "content": exchange.asked},
            {"role": "assistant", "content": exchange.answered},
        )
        tokens = sum(estimate(json.dumps(m, ensure_ascii=False)) for m in messages)
        where = {"moment": kept.moment, "day": kept.day, "request": exchange.request}
        if tokens * LENGTH_MARGIN > max_length:
            made.append(Dropped(**where, tokens=tokens))
        else:
            made.append(Example(**where, why=kept.why, messages=messages))
    return made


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
