"""A person's port: its reach into the world, as `agent.port.WorldPort` declares it, its inbox,
and the percepts that reach it while its runtime waits: whatever the world delivers to it, the
hour within its idle interval or once the minutes it asked to wait are over, and that a wait was
cut short; what is told to it while it is out of the office is held until it next comes in.
"""

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any

from agent.port import Percept, ToolResult, ToolSpec
from world.clock import clock_time
from world.telling import counted

if TYPE_CHECKING:
    from world.world import Person, World


class PersonPort:
    """One person's reach into the world: `agent.port.WorldPort`, and the owner of its inbox.

    `wait` returns as soon as a percept is pending. While the person is in the office it is told
    something within the idle interval of simulated time (or within the minutes it asked to
    wait, and if something else ends that wait sooner, that it did); while it is out nothing
    reaches it, and what was told to it meanwhile is held and delivered as it comes in. To the
    runtime a person out of the office is asleep: it takes no step."""

    def __init__(self, world: World, person: Person) -> None:
        self._world = world
        self._person = person
        self._inbox: list[Percept] = []
        self.held: list[Percept] = []
        self._arrived = asyncio.Event()
        self._interrupt = asyncio.Event()
        self.waiting = False

    def rules(self) -> str:
        return self._world.rules.text(self._person.name)

    def tool_specs(self) -> list[ToolSpec]:
        """What the person can do now (`World.usable`)."""
        return self._world.usable(self._person)

    def knows(self, name: str) -> bool:
        return self._world.knows(name)

    @property
    def asleep(self) -> bool:
        return self._person.out

    def situation(self) -> str:
        return self._world.situation(self._person)

    def sim_time(self) -> int:
        return self._world.clock.now()

    def set_busy(self, busy: bool) -> None:
        self._world.clock.set_busy(self._person.name, busy)

    async def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        return await self._world.call(self._person, name, args)

    def pending(self) -> list[Percept]:
        taken, self._inbox = self._inbox, []
        self._arrived.clear()
        self._interrupt.clear()
        return taken

    async def wait(self) -> list[Percept]:
        world, r = self._world, self._person
        self.waiting = True
        asked, began, armed = r.wait_minutes, world.clock.now(), False
        try:
            if not self._inbox and not r.out and not world.config.accountability.enabled:
                self._arm_tick()
                armed = True
            world.rest_changed()
            await self._arrived.wait()
            if asked and (not armed or r.tick is not None):  # news came before the minutes
                self._end_wait(began)
            return self.pending()
        finally:
            self.waiting = False
            r.wait_minutes = None
            self.disarm_tick()
            world.rest_changed()

    @property
    def interrupt(self) -> asyncio.Event:
        return self._interrupt

    @property
    def has_pending(self) -> bool:
        return bool(self._inbox)

    def deliver(self, percept: Percept, interrupt: bool) -> None:
        if self._person.out or (
            self._world.config.accountability.enabled
            and self._world.round_exhausted(self._person)
        ):
            self.held.append(percept)
            return
        self._inbox.append(percept)
        self._arrived.set()
        if interrupt:
            self._interrupt.set()

    def step_finished(self) -> bool:
        """Record a completed runtime step and report whether the person's turn in the current
        episodic round is over."""
        if not self._world.config.accountability.enabled:
            return False
        self._person.round_steps += 1
        return self._world.should_end_round_turn(self._person)

    def release(self) -> None:
        """Deliver what was held while the person was out."""
        held, self.held = self.held, []
        for percept in held:
            self.deliver(percept, False)

    def _arm_tick(self) -> None:
        """Make sure the person hears something within its idle interval, or within the minutes
        it asked to wait."""
        world, r = self._world, self._person
        asked = r.wait_minutes
        minutes = asked or world.config.clock.idle_minutes
        r.wait_minutes = None
        r.tick = world.at(world.clock.now() + minutes * 60, partial(self._tick, asked))

    def disarm_tick(self) -> None:
        r = self._person
        if r.tick is not None:
            r.tick.cancel()
            r.tick = None

    def _end_wait(self, began: int) -> None:
        """The person's wait for the minutes it asked, begun at `began`, was ended sooner by
        what it has just been told: it is told so, and the time, after that, unless not a minute
        went by, when what it was told came as it began to wait, or before (news that came while
        it was still deciding to wait), and there was no wait to speak of; or unless it is out,
        its day over."""
        world, r = self._world, self._person
        now = world.clock.now()
        if now - began < 60 or r.out:
            return
        text = f"That ended the wait you began at {clock_time(began)}; it is now {clock_time(now)}."
        world.record(
            "time",
            lambda w: text,
            actor=r,
            audience=[r],
            payload={"waited_minutes": (now - began) // 60, "cut_short": True},
        )

    def _tick(self, asked: int | None) -> None:
        world, r = self._world, self._person
        r.tick = None
        hour = clock_time(world.clock.now())
        text = (
            f"You waited {counted(asked, 'minute')}; it is now {hour}."
            if asked
            else f"It is now {hour}."
        )
        world.record(
            "time", lambda w: text, actor=r, audience=[r], payload={"waited_minutes": asked}
        )
