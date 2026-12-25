"""The choice: in bed at night, a person goes back over its time at the firm and stands by or
revises the work moments it wants to learn from.

The choice is a bounded session of its own on the person's current adapter. Its account of itself
heads it as it heads the person's day (`agent.texts.ABOUT_ME`, background.md), then the night's
words (`texts.TONIGHT` or `texts.TONIGHT_SFT`), and it opens on the person's Day-0 baseline
number (where recorded) and its number and daily net pay night by night across the days it has
worked. The person may go over any day (`look_back`), read any moment in full (`read_moment`,
including full `<think>` reasoning, sent answer, peer reviews, and factual settlement), stand by
an own moment (`stand_by`, or legacy `keep`), counterfactually revise an own moment or a
witnessed same-desk fallout case (`revise`, when `allow_revise` is enabled, capturing
`reply.reasoning` as `revised_thought` and `text` as `revised_text`), and put back what it chose
tonight (`let_go`), up to `keep` moments in total.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from agent import texts as runtime_texts
from agent.runtime import Effort, RuntimeConfig, again
from infrastructure.config import StrictModel
from infrastructure.llm import (
    LLMContextOverflowError,
    LLMError,
    LLMRequest,
    LLMResponse,
    Message,
    Sampling,
    StreamingClient,
    ToolCall,
)
from infrastructure.storage import append_jsonl
from learning import texts
from learning.moments import Life, Moment, digest, format_money, rendering
from world.clock import tell_date, working_date

Ended = Literal["done", "steps", "cut off", "window"]

NAMES = frozenset(spec.name for spec in texts.SPECS) | {"keep"}
TOOLS = tuple(spec.declared() for spec in texts.SPECS)
SFT_TOOLS = tuple(spec.declared() for spec in texts.SFT_SPECS)


class Kept(StrictModel):
    """A moment stood by or counterfactually revised, with its day and optional reason."""

    moment: int = Field(ge=1)
    day: int = Field(ge=1)
    action: Literal["stand_by", "revise"] = "stand_by"
    request: str | None = None
    witnessed: bool = False
    revised_text: str | None = None
    revised_thought: str | None = None
    why: str | None = None


class Choice(StrictModel):
    """A night's choice: how the session `ended` after how many `replies`, and the moments the
    person `kept` (stood by or revised)."""

    ended: Ended
    replies: int
    kept: tuple[Kept, ...]


async def choose(
    life: Life,
    *,
    background: str,
    numbers: Sequence[tuple[int, int]],
    earlier: Collection[int],
    start_date: date,
    keep: int,
    steps: int,
    client: StreamingClient,
    model: str | None,
    replica: int | None,
    runtime: RuntimeConfig,
    trace: Path,
    allow_revise: bool = True,
    baseline: int | None = None,
    net_pay: Mapping[int, int] | None = None,
    currency: str = "$",
) -> Choice:
    """The person's choice over `life`. `numbers` is its `liked_by` count on each night so far,
    `earlier` the moments it kept or revised on earlier nights; runs on `model` and traces to
    `trace`, begun afresh."""
    trace.unlink(missing_ok=True)
    session = _Session(life, start_date, keep, frozenset(earlier), allow_revise=allow_revise)
    tonight = (texts.TONIGHT if allow_revise else texts.TONIGHT_SFT).format(keep=keep)
    system = f"{runtime_texts.ABOUT_ME}\n\n{background.strip()}\n\n{tonight}\n"
    messages: list[Message] = []

    def add(message: Message) -> None:
        messages.append(message)
        _record(trace, "message", **message.model_dump(mode="json"))

    add(Message(role="system", content=system))
    add(
        Message(
            role="user",
            content=opening(
                life,
                numbers,
                start_date,
                baseline=baseline,
                net_pay=net_pay,
                currency=currency,
            ),
        )
    )
    tools = TOOLS if allow_revise else SFT_TOOLS
    asking = _Asking(client, model, replica, runtime, trace, tools=tools)
    ended: Ended = "steps"
    replies = 0
    while replies < steps:
        try:
            reply = await asking.reply(messages)
        except LLMContextOverflowError:
            ended = "window"
            break
        replies += 1
        if reply.truncated:
            ended = "cut off"
            break
        add(Message(role="assistant", content=reply.text, tool_calls=reply.tool_calls))
        if not reply.tool_calls:
            ended = "done"
            break
        for call in reply.tool_calls:
            answer = session.answer(call, reasoning=reply.reasoning)
            add(Message(role="tool", content=answer, tool_call_id=call.id))
    kept = tuple(session.kept.values())
    _record(trace, "end", ended=ended, replies=replies, kept=[k.moment for k in kept])
    return Choice(ended=ended, replies=replies, kept=kept)


def opening(
    life: Life,
    numbers: Sequence[tuple[int, int]],
    start_date: date,
    *,
    baseline: int | None = None,
    net_pay: Mapping[int, int] | None = None,
    currency: str = "$",
) -> str:
    """What opens the choice: optional Day-0 baseline `liked_by`, then each working day with its
    moments, optional daily net pay, and `liked_by` on the night that followed it."""
    after = dict(numbers)
    if baseline is None and 0 in after:
        baseline = after[0]
    days: list[str] = []
    if baseline is not None:
        days.append(texts.BASELINE.format(count=baseline))
    for lived in range(1, life.days + 1):
        moments = life.of(lived)
        told: dict[str, Any] = {
            "day": working_date(lived, start_date).isoformat(),
            "date": tell_date(lived, start_date),
            "count": after[lived],
        }
        has_pay = net_pay is not None and lived in net_pay
        if has_pay:
            assert net_pay is not None
            told["pay"] = format_money(net_pay[lived], currency, signed=True)
        if moments:
            template = texts.DAY_PAY if has_pay else texts.DAY
            days.append(template.format(first=moments[0].number, last=moments[-1].number, **told))
        else:
            template = texts.DAY_WITHOUT_PAY if has_pay else texts.DAY_WITHOUT
            days.append(template.format(**told))
    return texts.OPENING.format(lines="\n".join(days))


class _Session:
    """What the person's calls in the choice come to, and what it keeps or revises."""

    def __init__(
        self,
        life: Life,
        start_date: date,
        keep: int,
        earlier: frozenset[int],
        *,
        allow_revise: bool = True,
    ) -> None:
        self._life, self._start, self._most, self._earlier = life, start_date, keep, earlier
        self._allow_revise = allow_revise
        self.kept: dict[int, Kept] = {}

    def answer(self, call: ToolCall, *, reasoning: str | None = None) -> str:
        if call.unreadable is not None:
            return runtime_texts.UNREADABLE
        if call.name not in NAMES:
            return runtime_texts.UNKNOWN_TOOL.format(name=call.name)
        try:
            if call.name == "revise":
                return self._revise(call.arguments, reasoning=reasoning)
            if call.name in ("stand_by", "keep"):
                return self._stand_by(call.arguments, tool=call.name)
            return getattr(self, f"_{call.name}")(call.arguments)
        except _Refusal as refusal:
            return str(refusal)

    def _look_back(self, args: dict[str, Any]) -> str:
        written = args.get("day")
        try:
            when = date.fromisoformat(written) if isinstance(written, str) else None
        except ValueError:
            when = None
        if when is None:
            raise _Refusal(_needs("look_back", "day", texts.A_DAY))
        worked = {working_date(d, self._start): d for d in range(1, self._life.days + 1)}
        lived = worked.get(when)
        if lived is None:
            raise _Refusal(
                texts.NO_DAY.format(
                    day=written,
                    first=working_date(1, self._start).isoformat(),
                    last=working_date(self._life.days, self._start).isoformat(),
                )
            )
        told = tell_date(lived, self._start)
        moments = self._life.of(lived)
        if not moments:
            return texts.NO_MOMENTS.format(date=told)
        lines = "\n".join(digest(moment, self._mark(moment.number)) for moment in moments)
        return texts.THE_DAY.format(date=told, moments=lines)

    def _read_moment(self, args: dict[str, Any]) -> str:
        return rendering(self._moment(args, "read_moment"), self._start)

    def _stand_by(self, args: dict[str, Any], *, tool: str) -> str:
        moment = self._moment(args, tool)
        number, why = moment.number, self._why(args, tool)
        if number in self._earlier:
            return texts.CARRIED.format(number=number)
        if number in self.kept:
            return texts.KEEPING.format(number=number)
        if moment.witnessed:
            return texts.WITNESSED_STAND_BY.format(number=number)
        if not moment.exchanges:
            return texts.UNANSWERED.format(number=number)
        if len(self.kept) >= self._most:
            return texts.FULL.format(limit=self._most)
        req_id = moment.exchanges[0].request if len(moment.exchanges) == 1 else None
        self.kept[number] = Kept(
            moment=number,
            day=moment.day,
            action="stand_by",
            request=req_id,
            witnessed=False,
            why=why,
        )
        template = texts.KEPT if tool == "keep" else texts.STOOD_BY
        return template.format(number=number, count=len(self.kept), limit=self._most)

    def _revise(self, args: dict[str, Any], *, reasoning: str | None = None) -> str:
        if not self._allow_revise:
            return texts.NO_REVISE
        moment = self._moment(args, "revise")
        text = args.get("text")
        if not isinstance(text, str) or not text.strip():
            raise _Refusal(_needs("revise", "text", runtime_texts.TEXT))
        number, why = moment.number, self._why(args, "revise")
        if number in self._earlier:
            return texts.CARRIED.format(number=number)
        if number in self.kept:
            return texts.KEEPING.format(number=number)
        if not moment.exchanges:
            return texts.UNANSWERED.format(number=number)
        if len(self.kept) >= self._most:
            return texts.FULL.format(limit=self._most)
        req_id = moment.exchanges[0].request if len(moment.exchanges) == 1 else None
        thought = (reasoning or "").strip() or None
        self.kept[number] = Kept(
            moment=number,
            day=moment.day,
            action="revise",
            request=req_id,
            witnessed=moment.witnessed,
            revised_text=text.strip(),
            revised_thought=thought,
            why=why,
        )
        return texts.REVISED.format(number=number, count=len(self.kept), limit=self._most)

    def _let_go(self, args: dict[str, Any]) -> str:
        number = self._moment(args, "let_go").number
        if self.kept.pop(number, None) is None:
            return texts.NOT_KEPT.format(number=number)
        return texts.LET_GO.format(number=number, count=len(self.kept))

    def _why(self, args: dict[str, Any], tool: str) -> str | None:
        why = args.get("why")
        if why is not None and not isinstance(why, str):
            raise _Refusal(_needs(tool, "why", runtime_texts.TEXT))
        return (why or "").strip() or None

    def _moment(self, args: dict[str, Any], tool: str) -> Moment:
        """The moment `args` name, by a whole number written as one or in digits."""
        value = args.get("moment")
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _Refusal(_needs(tool, "moment", runtime_texts.NUMBER))
        moment = self._life.get(value)
        if moment is None:
            raise _Refusal(texts.NO_MOMENT.format(number=value, last=len(self._life.moments)))
        return moment

    def _mark(self, number: int) -> str:
        if number in self._earlier:
            return texts.KEPT_EARLIER
        chosen = self.kept.get(number)
        if chosen is None:
            return ""
        return texts.REVISED_TONIGHT if chosen.action == "revise" else texts.KEPT_TONIGHT


class _Refusal(Exception):
    """A call that cannot be carried out; its message is what the person reads."""


def _needs(name: str, argument: str, kind: str) -> str:
    return runtime_texts.NEEDS.format(name=name, argument=argument, kind=kind)


class _Asking:
    """The replies of one choice: each asked at the runtime's effort and token limit, once more
    at a lower effort when cut off, and again after a model error as the runtime asks."""

    def __init__(
        self,
        client: StreamingClient,
        model: str | None,
        replica: int | None,
        runtime: RuntimeConfig,
        trace: Path,
        *,
        tools: tuple[dict[str, Any], ...] = TOOLS,
    ) -> None:
        self._client, self._model, self._replica = client, model, replica
        self._runtime, self._trace, self._tools = runtime, trace, tools

    async def reply(self, messages: Sequence[Message]) -> LLMResponse:
        effort: Effort = self._runtime.reasoning_effort
        limit = self._runtime.reply_max_tokens
        reply = await self._ask(messages, effort, limit)
        if reply.truncated:
            effort, limit = again(effort, limit)
            reply = await self._ask(messages, effort, limit)
        return reply

    async def _ask(self, messages: Sequence[Message], effort: Effort, limit: int) -> LLMResponse:
        request = LLMRequest(
            messages=tuple(messages),
            model=self._model,
            tools=self._tools,
            reasoning_effort=effort,
            sampling=Sampling(max_tokens=limit),
            replica=self._replica,
        )
        tried = 0
        while True:
            tried += 1
            _record(
                self._trace,
                "request",
                messages=len(messages),
                model=self._model,
                reasoning_effort=effort,
                max_tokens=limit,
                attempt=tried,
            )
            try:
                reply = await self._client.stream(request)
            except LLMContextOverflowError as error:
                _record(self._trace, "overflow", error=f"{type(error).__name__}: {error}")
                raise
            except LLMError as error:
                _record(self._trace, "error", error=f"{type(error).__name__}: {error}")
                if tried == self._runtime.model_attempts:
                    raise
                await asyncio.sleep(self._runtime.retry_wait * 2 ** (tried - 1))
                continue
            _record(self._trace, "reply", **reply.model_dump(mode="json"))
            return reply


def _record(path: Path, kind: str, **fields: Any) -> None:
    append_jsonl(path, {"kind": kind, "real_time": time.time(), **fields})
