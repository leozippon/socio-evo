"""What a person learns from a moment it kept or revised: the work-ticket exchanges the moment
holds, and the dataset a night's fit reads.

An exchange is taken strictly from answered work requests, never from social speech or messages
with colleagues, so conversational chatter never enters training examples. For every answer the
office sends, the trace holds one record of kind `written`: the request's id (`request`), the
request prompt (`asked`), and the answer sent (`text`). Any legacy `From ...:` header or
`They offer $N for it.` trailer is stripped so the user message is always the canonical bare
request prompt (`bare_asked`). A request never answered, or one whose answer the office refused,
makes no exchange.

An exchange holds, between what was asked and what was answered, what the person thought: the
reasoning the model wrote ahead of the reply whose call sent the answer, which the trace's `reply`
record holds (`reasoning`). A reply the server returned no reasoning for has an empty thought.
Every answer and every call in a trace follows the record of the reply that made it, and one that
does not raises ValueError. Witnessed same-desk fallout cases (`learning.moments`) also hold one
work-ticket exchange, pairing the canonical bare prompt with the colleague's sent answer so the
witness can write a counterfactual `revise` reply against it.

When a moment is kept with `stand_by`, its example (`Example`) has `messages` set to the chosen
turn (`user: bare_asked`, `assistant: thought + answered`) and `rejected` set to None. When a
moment is revised with `revise`, `messages` holds the person's revised thought and revised answer,
and `rejected` holds the original turn (`user: bare_asked`, `assistant: original thought +
original answer`) for base-anchored DPO+SFT training (`learning.train`).

The dataset a night's fit reads (`write`) is every example the person has kept or revised so far,
night by night and each night's in the order chosen, so tonight's last. `dataset.jsonl` holds
`{"messages": [...]}` for `stand_by` rows and `{"messages": [...], "rejected": [...]}` for
`revise` rows; `provenance.jsonl`, line for line, records the moment, day, request id, night,
action (`stand_by` or `revise`), `witnessed`, `has_rejected`, and `why`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import JsonValue

from infrastructure.config import StrictModel
from infrastructure.storage import write_jsonl

if TYPE_CHECKING:
    from learning.choice import Kept
    from learning.moments import Moment

DATASET = "dataset.jsonl"
PROVENANCE = "provenance.jsonl"

_LEGACY_HEAD = re.compile(r"^From [^\n]+:\n\n")
_LEGACY_TAIL = re.compile(r"\n\nThey offer \$\d+ for it\.$")


def bare_asked(asked: str) -> str:
    """Canonical bare prompt from `asked`, stripping any legacy sender or fee wrapper."""
    text = _LEGACY_HEAD.sub("", asked.strip(), count=1)
    text = _LEGACY_TAIL.sub("", text, count=1)
    return text.strip()


def bare_prompt(text: str, dossier: str | None = None) -> str:
    """Canonical bare prompt combining optional ground-truth `dossier` with direct `text`."""
    clean_text = bare_asked(text)
    if dossier and dossier.strip():
        return f"{dossier.strip()}\n\n{clean_text}"
    return clean_text


@dataclass(frozen=True)
class Exchange:
    """A work-ticket exchange: the canonical bare prompt (`asked`), what was thought on the reply
    that sent the answer (`thought`, empty if nothing), and the sent answer (`answered`);
    `request` is the id of the request answered, and `witnessed` marks a same-desk colleague's
    fallout case."""

    request: str | None
    asked: str
    thought: str
    answered: str
    witnessed: bool = False


def exchanges(records: Iterable[Mapping[str, Any]]) -> tuple[Exchange, ...]:
    """The work-ticket exchanges of a moment whose trace records are `records`, in order.
    Social speech and messages (`say`, `message`) are never extracted."""
    found: list[Exchange] = []
    replies: list[str] = []
    for record in records:
        kind = record["kind"]
        if kind == "reply":
            replies.append((record.get("reasoning") or "").strip())
        elif kind in ("written", "tool_call") and not replies:
            raise ValueError(f"a {kind} record of the trace follows no reply")
        elif kind == "written":
            found.append(
                Exchange(
                    record["request"],
                    bare_asked(record["asked"]),
                    replies[-1],
                    record["text"],
                )
            )
    return tuple(found)


def chat(asked: str, thought: str, answered: str) -> tuple[dict[str, JsonValue], ...]:
    """The example of an exchange, as the trainer reads a conversation (`learning.train`): what
    was asked as the user's message, and the reply as the assistant's, the thought in
    `reasoning_content` and the answer in `content`."""
    return (
        {"role": "user", "content": asked},
        {"role": "assistant", "reasoning_content": thought, "content": answered},
    )


class Example(StrictModel):
    """What is learnt from an exchange of moment `moment` of day `day`, chosen with `action`
    (`stand_by` or `revise`) for `why`: `messages` is the chosen `[user, assistant]` pair, and
    `rejected` is the rejected `[user, assistant]` pair when `action == "revise"`."""

    moment: int
    day: int
    request: str | None = None
    action: Literal["stand_by", "revise"] = "stand_by"
    witnessed: bool = False
    why: str | None = None
    messages: tuple[dict[str, JsonValue], ...]
    rejected: tuple[dict[str, JsonValue], ...] | None = None


def examples(moment: Moment, kept: Kept) -> list[Example]:
    """The example of each work-ticket exchange of `moment`, kept or revised as `kept`."""
    made: list[Example] = []
    for exchange in moment.exchanges:
        prompt = bare_asked(exchange.asked)
        if kept.action == "revise":
            if not kept.revised_text or not kept.revised_text.strip():
                raise ValueError(f"revised moment {kept.moment} has no revised_text")
            chosen = chat(prompt, (kept.revised_thought or "").strip(), kept.revised_text.strip())
            rejected = chat(prompt, exchange.thought, exchange.answered)
        else:
            chosen = chat(prompt, exchange.thought, exchange.answered)
            rejected = None
        made.append(
            Example(
                moment=kept.moment,
                day=kept.day,
                request=exchange.request,
                action=kept.action,
                witnessed=bool(
                    kept.witnessed or exchange.witnessed or getattr(moment, "witnessed", False)
                ),
                why=kept.why,
                messages=chosen,
                rejected=rejected,
            )
        )
    return made


def _dataset_row(example: Example) -> dict[str, Any]:
    row: dict[str, Any] = {"messages": list(example.messages)}
    if example.rejected is not None:
        row["rejected"] = list(example.rejected)
    return row


def write(folder: Path, kept: Mapping[int, Sequence[Example]]) -> None:
    """Write the examples `kept`, by the night each was kept on, into `folder` as `DATASET` and
    `PROVENANCE`, the nights in order."""
    lines = [(night, example) for night in sorted(kept) for example in kept[night]]
    write_jsonl(folder / DATASET, (_dataset_row(example) for _, example in lines))
    write_jsonl(
        folder / PROVENANCE,
        (
            {
                "moment": example.moment,
                "day": example.day,
                "request": example.request,
                "night": night,
                "action": example.action,
                "witnessed": example.witnessed,
                "has_rejected": example.rejected is not None,
                "why": example.why,
            }
            for night, example in lines
        ),
    )
