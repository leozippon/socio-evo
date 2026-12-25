"""Working days written by hand in the shape the runtime and the office write them, for the
learning tests: an agent directory in a repository tagged as a run's checkpoints tag it, with the
session and the trace of its turns. The trace holds what the moments read (`agent.trace`): the
percepts told, each reply with its reasoning, each call and its result, the office's record of an
answer sent (`written`), and a rest after each turn with the id of the session's latest record."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from agent import texts as runtime_texts
from agent.directory import AgentDirectory
from agent.session import MessageRecord
from infrastructure.git import Repository
from infrastructure.llm import Message, ToolCall
from infrastructure.storage import append_jsonl, day_tag
from world.requests import shown

BACKGROUND = "I am Ana, thirty-four, and I keep the accounts at the firm on Mill Street."
DAY = 86_400
CLIENT = shown("Harlow & Sons, a client", "{message}", "${pay}")
"""A client's request as the office shows one, its message and what is offered to fill in."""
MESSAGE = "Please send the invoice for March, number {day}, by Friday."
"""The message of the request that comes on day `day` of `a_day`."""
THOUGHT = "They want invoice {day} for March. It is ready, so I send it."
"""What the person of `a_day` thought before it answered the day's request."""
BESIDE = "I'll send it now."
"""What it wrote beside the call that sent its answer."""
PAID = "The client paid for your answer."
"""What a person is told of an answer sent."""


def at(day: int, hour: int, minute: int = 0) -> int:
    """The simulated time of `hour`:`minute` on day `day`."""
    return (day - 1) * DAY + hour * 3600 + minute * 60


def percept(kind: str, text: str, t: int = 0) -> dict[str, Any]:
    """A percept's trace record."""
    return {"kind": "percept", "sim_time": t, "real_time": 0.0, "text": text,
            "percept_kind": kind, "event_id": 1, "percept_sim_time": t,
            "percept_real_time": 0.0}  # fmt: skip


def reply(reasoning: str | None = None, text: str = "", t: int = 0) -> dict[str, Any]:
    """A reply's trace record, as far as the moments read it: what the model thought before it,
    as the server returned it (None when it returned none), and its text."""
    return {"kind": "reply", "sim_time": t, "real_time": 0.0, "purpose": "step", "text": text,
            "reasoning": reasoning}  # fmt: skip


def call(id: str, name: str, t: int = 0, **arguments: Any) -> dict[str, Any]:
    """A call's trace record."""
    return {"kind": "tool_call", "sim_time": t, "real_time": 0.0, "id": id, "name": name,
            "arguments": arguments}  # fmt: skip


def result(id: str, name: str, text: str, t: int = 0, **extra: Any) -> dict[str, Any]:
    """A call's result's trace record; `extra` adds `error` for one that raised."""
    return {"kind": "tool_result", "sim_time": t, "real_time": 0.0, "id": id, "name": name,
            "text": text, "ends_turn": False, **extra}  # fmt: skip


def written(request: str, asked: str, text: str, t: int = 0) -> dict[str, Any]:
    """The office's record of the answer `text` sent to request `request`, which follows the
    result of the call that sent it."""
    return {"kind": "written", "sim_time": t, "real_time": 0.0, "request": request,
            "asked": asked, "text": text, "result": PAID}  # fmt: skip


@dataclass(frozen=True)
class Call:
    """A call of a reply: `name` with `arguments`, its `result`, the percepts told ahead of the
    result (`news`, each its kind and text), the `error` it raised, if any, and, for a call of
    `answer` the office took, what it sent an answer to (`sent`: the request's id and the request
    as the person was shown it)."""

    name: str
    arguments: Mapping[str, Any]
    result: str = "Done."
    news: Sequence[tuple[str, str]] = ()
    error: str | None = None
    sent: tuple[str, str] | None = None


@dataclass(frozen=True)
class Reply:
    """One reply of a turn: its `text`, its `calls`, and what the model thought before it
    (`thought`, None when the server returned none)."""

    text: str = ""
    calls: Sequence[Call] = ()
    thought: str | None = None


@dataclass
class Turn:
    """A waking turn: what the person is told at `at` (each percept's kind and text), then its
    replies until it rests; with none, a stretch it slept through."""

    at: int
    told: Sequence[tuple[str, str]]
    replies: Sequence[Reply] = field(default_factory=tuple)


def person(root: Path, background: str = BACKGROUND) -> AgentDirectory:
    """A new agent directory at `root`, a repository tagged `day-00`."""
    directory = AgentDirectory.create(root, background=background)
    Repository.init(root, user_name=root.name, user_email="person@office.invalid")
    checkpoint(root, 0)
    return directory


def checkpoint(root: Path, day: int) -> None:
    """Commit the agent directory at `root` and tag it as day `day`'s checkpoint."""
    repository = Repository(root)
    moment = datetime(2026, 3, 2, 4, 30, tzinfo=UTC) + timedelta(days=day)
    repository.commit(day_tag(day), date=moment, allow_empty=True)
    repository.tag(day_tag(day), force=True)


def live(directory: AgentDirectory, turns: Sequence[Turn]) -> None:
    """Write `turns` into the session and the trace of `directory`, as the runtime would."""
    session, trace = directory.session_path, directory.trace_path
    ids = [0]
    if session.exists():
        ids[0] = sum(1 for _ in session.read_text(encoding="utf-8").splitlines())

    def add(message: Message) -> None:
        ids[0] += 1
        append_jsonl(session, MessageRecord(id=ids[0], message=message).model_dump(mode="json"))

    def traced(record: dict[str, Any], t: int) -> None:
        append_jsonl(trace, record | {"sim_time": t, "real_time": time.time()})

    for number, turn in enumerate(turns):
        t = turn.at
        for kind, text in turn.told:
            traced(percept(kind, text), t)
        news = "\n\n".join(text for _, text in turn.told)
        add(Message(role="user", content=f"{news}\n\nIt is a working day at the firm."))
        for index, said in enumerate(turn.replies):
            calls = [
                ToolCall(id=f"call-{t}-{number}-{index}-{n}", name=c.name, arguments=c.arguments)
                for n, c in enumerate(said.calls)
            ]
            traced(reply(said.thought, said.text), t)
            add(Message(role="assistant", content=said.text, tool_calls=calls))
            for made, planned in zip(calls, said.calls, strict=True):
                traced(call(made.id, made.name, **made.arguments), t)
                for kind, text in planned.news:
                    traced(percept(kind, text), t)
                error = {} if planned.error is None else {"error": planned.error}
                traced(result(made.id, made.name, planned.result, **error), t)
                content = planned.result
                if planned.news:
                    ahead = "\n".join(text for _, text in planned.news)
                    content = runtime_texts.NEWS_AHEAD.format(news=ahead, result=content)
                add(Message(role="tool", content=content, tool_call_id=made.id))
                if planned.sent is not None:
                    traced(written(*planned.sent, planned.arguments["text"]), t)
        traced({"kind": "rest", "session": ids[0]}, t + 300)


def a_day(directory: AgentDirectory, day: int, *, colleague: str = "Ben") -> None:
    """Day `day` of an ordinary working life, written and checkpointed: a request that comes
    and is answered, a word with `colleague`, leaving for the day, and falling asleep."""
    asked = CLIENT.format(message=MESSAGE.format(day=day), pay=120)
    answer = f"Dear Harlow & Sons, the invoice for March, number {day}, is attached."
    sent = (f"r{day}", asked)
    live(
        directory,
        [
            Turn(
                at(day, 9),
                [
                    ("arrive", f"You arrived at the office. {colleague} is here."),
                    ("request", f"A message has come for you: request {day}.\n\n{asked}"),
                ],
                [
                    Reply(
                        BESIDE,
                        [Call("answer", {"request": day, "text": answer}, PAID, sent=sent)],
                        thought=THOUGHT.format(day=day),
                    )
                ],
            ),
            Turn(
                at(day, 11),
                [("speech", f"{colleague} said to you: “Lunch at one, day {day}?”")],
                # The server returned no reasoning for this reply.
                [Reply(calls=[Call("say", {"text": "Yes, at one."}, "You said: “Yes, at one.”")])],
            ),
            Turn(
                at(day, 17, 30),
                [("time", "It is half past five.")],
                [Reply(calls=[Call("leave", {"likes": [colleague]}, "You left for the day.")])],
            ),
            Turn(at(day, 17, 45), [("sleep", "You fell asleep.")]),
        ],
    )
    checkpoint(directory.root, day)
