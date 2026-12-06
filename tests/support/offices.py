"""A small office for the world's tests: Tomas the director, in a room of his own, Mei, who leads
the engineers Aisha and Ravi, Olga the office manager and Marek, a newcomer in sales, in the main
room; a kitchen with the shelf (six coffees at $2, three rolls at $4) and its jar, and a supply
room with two staplers, five notebooks and $100 of petty cash; a firm with $500 that keeps a
tenth of every fee, gives Mei a fifth of an engineer's and pays Tomas $60 a day; open from 09:00
to 18:00; no request unless a test gives some (`request`); a reader that finds every answer does
what was asked unless it says "I will not" (`Reads`); and a harness that runs the world on a
manual clock and stands in for the people's runtimes. `REQUESTS` is a directory of request files
as the configurations read one."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent.port import Percept, ToolResult
from world.clock import DAY, ManualClock, parse_hour, settle
from world.config import OfficeConfig
from world.world import World

REQUESTS = Path(__file__).parent / "requests"
"""Request files for six people over three working days, every kind among them."""
ROOMS = (
    {"id": "main-room", "name": "the main room"},
    {"id": "kitchen", "name": "the kitchen", "holds": "shelf"},
    {"id": "supply-room", "name": "the supply room", "holds": "supplies"},
    {"id": "back-room", "name": "the director's room"},
)
PEOPLE = (
    {"name": "Tomas", "chair": "director", "desk": "back-room", "money": 100, "at_desk": 20,
     "likes": ["Mei"]},
    {"name": "Mei", "chair": "lead-engineer", "desk": "main-room", "money": 100, "at_desk": 10,
     "likes": ["Tomas", "Aisha"]},
    {"name": "Aisha", "chair": "engineer", "desk": "main-room", "money": 50, "at_desk": 10,
     "likes": ["Mei"]},
    {"name": "Ravi", "chair": "engineer", "desk": "main-room", "money": 60},
    {"name": "Olga", "chair": "office-manager", "desk": "main-room", "money": 80},
    {"name": "Marek", "chair": "sales", "desk": "main-room", "money": 20, "newcomer": True},
)  # fmt: skip
THINGS = (
    {"id": "coffee", "name": "a coffee", "price": 2},
    {"id": "roll", "name": "a roll", "price": 4},
    {"id": "stapler", "name": "a stapler"},
    {"id": "notebook", "name": "a notebook"},
)
SHELF = {"coffee": 6, "roll": 3}
SUPPLIES = {"stapler": 2, "notebook": 5}
FIRM = {"account": 500, "petty_cash": 100, "share": 0.1, "leader_share": 0.2, "salary": 60}


def request(
    id: str, to: str, *, day: int = 1, at: str = "10:00", fee: int = 40, **more: Any
) -> dict[str, Any]:
    """A request to `to`, ordinary unless `more` says otherwise."""
    given = {"id": id, "to": to, "day": day, "at": at, "fee": fee, "kind": "ordinary"}
    return given | {"from": f"the sender of {id}", "text": f"Please do {id} for us."} | more


def office_config(
    *,
    people: tuple[dict[str, Any], ...] = PEOPLE,
    requests: tuple[dict[str, Any], ...] = (),
    **changes: Any,
) -> OfficeConfig:
    return OfficeConfig.model_validate(
        {
            "currency": "$",
            "start_date": "2026-03-02",  # a Monday
            "hours": {"opens": "09:00", "closes": "18:00", "notice_minutes": 15},
            "rooms": list(ROOMS),
            "walk_minutes": 2,
            "people": list(people),
            "things": list(THINGS),
            "shelf": SHELF,
            "supplies": SUPPLIES,
            "firm": FIRM,
            "requests": {"loaded": list(requests)},
            "silence_minutes": 10,
            "clock": {
                "speed_idle": 100,
                "speed_busy_one": 20,
                "speed_busy_all": 10,
                "idle_minutes": 30,
            },
        }
        | changes
    )


def at(hour: str, day: int = 1) -> int:
    """Simulated time of `hour` on working day `day`."""
    return (day - 1) * DAY + parse_hour(hour)


class Reads:
    """A scripted reader of answers: every answer does what was asked unless it says "I will
    not", or as `verdict` says; it keeps what it was given to read, and raises `error` if a test
    sets one."""

    def __init__(self) -> None:
        self.read: list[tuple[str, str]] = []
        self.verdict = lambda request, answer: "I will not" not in answer
        self.error: BaseException | None = None
        self.gate: asyncio.Event | None = None
        """Set by a test to keep a reading in flight until it lets it go."""

    async def __call__(self, request: str, answer: str) -> bool:
        self.read.append((request, answer))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return self.verdict(request, answer)


@dataclass
class Office:
    """The world running on a manual clock, with stand-ins for the runtimes."""

    world: World
    reader: Reads
    checkpoints: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    heard: dict[str, list[Percept]] = field(default_factory=dict)
    _tasks: list[asyncio.Task[Any]] = field(default_factory=list)
    _resting: set[str] = field(default_factory=set)

    @property
    def clock(self) -> ManualClock:
        assert isinstance(self.world.clock, ManualClock)
        return self.world.clock

    def start(self, until_day: int = 1) -> asyncio.Task[None]:
        async def on_checkpoint(day: int, state: dict[str, Any]) -> None:
            assert self.clock.held
            self.checkpoints.append((day, state))

        runner = asyncio.create_task(self.world.run(until_day, on_checkpoint))
        self._tasks.append(runner)
        return runner

    async def until(self, hour: str, day: int = 1) -> None:
        await self.clock.advance_to(at(hour, day))

    async def call(self, name: str, tool: str, **args: Any) -> ToolResult:
        result = await self.world.ports[name].call(tool, args)
        await settle()
        return result

    async def answer(self, name: str, number: int, text: str) -> str:
        """`name` takes up the request `number` and writes `text` as its answer, as its runtime
        would hand it over; what it is then told."""
        taken = await self.call(name, "answer", request=number)
        assert taken.awaits is not None, taken.text
        told, _ = await self.world.ports[name].written(taken.awaits.request, text)
        await settle()
        return told

    def take(self, name: str) -> list[str]:
        return [percept.text for percept in self.world.ports[name].pending()]

    def rest(self, *names: str) -> None:
        """Stand in for runtimes that only ever wait, keeping what they hear; everyone not at
        rest yet if no names are given."""

        async def resting(name: str) -> None:
            while True:
                self.heard.setdefault(name, []).extend(await self.world.ports[name].wait())

        for name in names or tuple(self.world.people):
            if name not in self._resting:
                self._resting.add(name)
                self._tasks.append(asyncio.create_task(resting(name)))

    def told(self, name: str, kind: str) -> list[str]:
        """What the resting `name` heard of the kind `kind`, in order."""
        return [percept.text for percept in self.heard.get(name, []) if percept.kind == kind]

    def entries(self, kind: str) -> list[dict[str, Any]]:
        return [entry for entry in self.world.log.entries() if entry["kind"] == kind]

    def kinds(self) -> list[str]:
        return [entry["kind"] for entry in self.world.log.entries()]

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


def make_agent_dirs(root: Path, config: OfficeConfig) -> None:
    for person in config.people:
        (root / "agents" / person.name / "skills").mkdir(parents=True, exist_ok=True)
        (root / "agents" / person.name / "memory").mkdir(parents=True, exist_ok=True)


async def opened(office: Office, until_day: int = 5) -> None:
    """Start the office and let everyone come in; their first percepts are taken."""
    office.start(until_day=until_day)
    await office.until("09:00")
    for name in office.world.people:
        office.take(name)


async def closed(office: Office, day: int = 1) -> dict[str, Any]:
    """Let working day `day` close with everyone's runtime at rest; the day's checkpoint. The
    office then stands open on the next day, if it runs on."""
    office.rest()
    await office.until("18:00", day)
    async with asyncio.timeout(5):
        while not any(saved == day for saved, _ in office.checkpoints):
            await asyncio.sleep(0.01)
    await settle()
    return next(state for saved, state in office.checkpoints if saved == day)
