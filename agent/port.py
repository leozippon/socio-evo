"""The contract between the agent runtime and the world.

The world implements `WorldPort` once per person. The runtime declares, in each request, the
tool specs the port offers at that moment, opens a step with the port's situation and the
percepts pending, forwards every tool call the model makes that is not one of its own file
tools and that names one of the world's tools, declared or not (the world refuses, naming the
condition, what cannot be done by the time it is carried out), and blocks on `wait` when the
person has nothing more to do; it takes no step while the person is asleep. The port owns the
person's inbox: the world delivers percepts into it, and sets `interrupt` when a delivered
percept must reach the person at once, which makes the runtime leave a reply's calls undone
and tell the percept. Which percepts interrupt is the world's to decide; one that does not
waits in the inbox, and the runtime takes it before it carries out its next call and tells it
ahead of that call's result, or takes it with `wait`.

Everything the person does in the world is a call, and what it writes beside its calls is its
own thought, which reaches nobody. A call that sent something in writing says so in its result
(`ToolResult.written`), and the runtime traces the exchange whole. A call the world itself could
not carry out raises `WorldFailure`, which the runtime does not answer like a failing tool: it
ends the runtime.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolSpec:
    """A tool as declared to the model: its name, what it does, and the JSON schema of its
    arguments (an object schema)."""

    name: str
    description: str
    parameters: dict[str, Any]

    def declared(self) -> dict[str, Any]:
        """The tool as the API takes it."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class WorldFailure(Exception):
    """The world could not do its own part in a call: neither a refusal nor the call's failing,
    it ends the runtime."""


@dataclass(frozen=True)
class Written:
    """What a call sent in writing: `request` is the world's own name for what was answered,
    `asked` what the person was shown of it, and `text` the answer as it was sent."""

    request: str
    asked: str
    text: str


@dataclass(frozen=True)
class ToolResult:
    """What a tool call came to: the text the person reads; whether the call ends the
    person's turn (going somewhere, leaving for the day, waiting), after which the runtime
    yields until the world has something to tell; and, if the call sent something in writing,
    what it sent (`written`)."""

    text: str
    ends_turn: bool = False
    written: Written | None = None


@dataclass(frozen=True)
class Percept:
    """Something the world tells one person, in the person's words: the text, the kind of
    world event it comes from, that event's sequence number in the world log, and both times."""

    text: str
    kind: str
    event_id: int
    sim_time: int
    real_time: float


class WorldPort(Protocol):
    """The world as one person reaches it."""

    def rules(self) -> str:
        """The standing rules of the world, told to this person: part of the system prompt,
        they never change during a run."""
        ...

    def tool_specs(self) -> list[ToolSpec]:
        """The world tools the person can use at this moment, in a fixed order: what the
        next request declares."""
        ...

    def situation(self) -> str:
        """The moment as this person sees it, as the world tells it: the time, where it is
        and with whom, and whatever else of itself the world tells it with every step."""
        ...

    def sim_time(self) -> int:
        """Simulated seconds since 00:00 of the first day, as the world counts its days."""
        ...

    def set_busy(self, busy: bool) -> None:
        """Tell the world whether this person is in a model request or a tool execution; the
        clock runs at its active speed while anyone is busy."""
        ...

    def knows(self, name: str) -> bool:
        """Whether `name` is one of the world's tools for this person, whether or not it can
        use it at this moment."""
        ...

    async def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        """Carry out a world tool. A tool that does not apply now returns a refusal naming the
        condition; an unknown name raises `KeyError`, and what the world itself could not do
        `WorldFailure`."""
        ...

    def pending(self) -> list[Percept]:
        """Return and clear the percepts delivered since the last take, and clear `interrupt`."""
        ...

    async def wait(self) -> list[Percept]:
        """Block until at least one percept is pending, then return and clear them as `pending`
        does. While the person is awake, the world guarantees a percept within its idle
        interval of simulated time; a sleeping person hears nothing until it wakes."""
        ...

    @property
    def interrupt(self) -> asyncio.Event:
        """Set while an interrupting percept is pending; cleared by `pending` and `wait`."""
        ...

    @property
    def asleep(self) -> bool:
        """Whether the person is asleep: what it is told is kept, and it takes no step until it
        wakes."""
        ...
