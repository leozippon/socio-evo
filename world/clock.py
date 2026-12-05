"""Simulated time and how a person tells it.

Simulated time is an integer count of seconds over the office's working days alone: day N is the
Nth working day, and the calendar it is told by skips Saturdays and Sundays (`working_date`).
`Clock` advances it in real time at a speed set by how many people are busy (in a model request
or carrying something out, as the runtime reports through `set_busy`), from the moment the world
starts it (`start`, as it begins to live) and never before, so that however long a run takes
between building or restoring the world and living in it (a night finished on resumption,
adapters loaded) the office begins at the time it was set to; `hold` stops it, which the world
does while a checkpoint is written, and `set` moves it, which the world does from one day's close
to the next day's opening. `ManualClock` has the same interface and moves only when a test tells
it to.

A person reads a moment by weekday, date and hour ("Tuesday 3 March, 14:05"), never by a day
number: the length of the run is nothing it may infer from the calendar.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta

DAY = 86_400
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
_HOUR = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def parse_hour(text: str) -> int:
    """Seconds after midnight of an hour written `HH:MM`; raises ValueError otherwise."""
    match = _HOUR.fullmatch(text)
    if match is None:
        raise ValueError(f"{text!r} is not an hour of the day written HH:MM")
    return int(match[1]) * 3600 + int(match[2]) * 60


def clock_time(t: int) -> str:
    """The hour of `t` as `HH:MM`."""
    seconds = t % DAY
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


def working_day(t: int) -> int:
    """The 1-based working day of `t`."""
    return t // DAY + 1


def working_date(day: int, start: date) -> date:
    """The date of working day `day` of an office whose day 1 is `start`, a weekday: Saturdays
    and Sundays are no days of its calendar."""
    weeks, weekday = divmod(start.weekday() + day - 1, 5)
    return start + timedelta(days=weeks * 7 + weekday - start.weekday())


def tell_date(day: int, start: date) -> str:
    """Working day `day` of an office whose day 1 is `start`, e.g. `Tuesday 3 March`."""
    told = working_date(day, start)
    return f"{WEEKDAYS[told.weekday()]} {told.day} {MONTHS[told.month - 1]}"


def tell_moment(t: int, start: date) -> str:
    """`t` as a person reads it, e.g. `Tuesday 3 March, 14:05`."""
    return f"{tell_date(working_day(t), start)}, {clock_time(t)}"


class Clock:
    """Simulated time running in real time at a speed set by load.

    With none of the office's `residents` busy the speed is `speed_idle`; with k busy it falls
    linearly from `speed_busy_one` at k = 1 to `speed_busy_all` at k = `residents` (an office of
    one runs at `speed_busy_one`), so that a few thinkers do not make the office crawl and a
    saturated model server does not let time race ahead of what its people can do. Held, it is
    zero,
    and it is held from the start until `start` is called. Every change of speed re-anchors the
    clock and wakes the sleepers, which re-evaluate how long they still have to wait.
    """

    def __init__(
        self,
        start: int,
        residents: int,
        *,
        speed_idle: float,
        speed_busy_one: float,
        speed_busy_all: float,
    ) -> None:
        self._residents = residents
        self._idle = speed_idle
        self._busy_one = speed_busy_one
        self._busy_all = speed_busy_all
        self._sim = float(start)
        self._real = time.monotonic()
        self._busy: set[str] = set()
        self._held = 1  # until `start`
        self._started = False
        self._changed = asyncio.Event()

    @property
    def speed(self) -> float:
        """Simulated seconds per real second, now."""
        if self._held:
            return 0.0
        if not self._busy:
            return self._idle
        fall = (self._busy_all - self._busy_one) * (len(self._busy) - 1)
        return self._busy_one + fall / max(self._residents - 1, 1)

    def is_busy(self, name: str) -> bool:
        """Whether `name` is waiting on the model or on a command."""
        return name in self._busy

    def now(self) -> int:
        return int(self._exact())

    def set(self, t: int) -> None:
        """Move the clock to `t`, as a world does when it is built or restored."""
        self._sim = float(t)
        self._real = time.monotonic()
        self._notify()

    def start(self) -> None:
        """Let the clock run from where it stands, as the world begins to live; once."""
        if self._started:
            return
        self._started = True
        self._rebase()
        self._held -= 1
        self._notify()

    def set_busy(self, who: str, busy: bool) -> None:
        if (who in self._busy) == busy:
            return
        self._rebase()
        if busy:
            self._busy.add(who)
        else:
            self._busy.discard(who)
        self._notify()

    @contextmanager
    def hold(self) -> Iterator[None]:
        """Stop the clock for the duration of the block."""
        self._rebase()
        self._held += 1
        self._notify()
        try:
            yield
        finally:
            self._rebase()
            self._held -= 1
            self._notify()

    async def sleep_until(self, t: int) -> None:
        """Return once the clock has reached `t`."""
        while (remaining := t - self._exact()) > 0:
            changed, speed = self._changed, self.speed
            try:
                await asyncio.wait_for(changed.wait(), remaining / speed if speed else None)
            except TimeoutError:
                pass

    def _exact(self) -> float:
        return self._sim + (time.monotonic() - self._real) * self.speed

    def _rebase(self) -> None:
        real = time.monotonic()
        self._sim += (real - self._real) * self.speed
        self._real = real

    def _notify(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()


class ManualClock:
    """A clock for tests: it stands still until `advance` or `advance_to` moves it, and then
    wakes its sleepers in the order of their times, letting the event loop settle after each;
    held, it stands still all the same."""

    def __init__(self, start: int = 0) -> None:
        self._now = start
        self._sleepers: list[tuple[int, int, asyncio.Future[None]]] = []
        self._order = itertools.count()
        self.busy: set[str] = set()
        self.held = 0

    def now(self) -> int:
        return self._now

    def set(self, t: int) -> None:
        self._now = t

    def start(self) -> None:
        """Nothing: a manual clock moves only when a test moves it."""

    def is_busy(self, who: str) -> bool:
        return who in self.busy

    def set_busy(self, who: str, busy: bool) -> None:
        if busy:
            self.busy.add(who)
        else:
            self.busy.discard(who)

    @contextmanager
    def hold(self) -> Iterator[None]:
        self.held += 1
        try:
            yield
        finally:
            self.held -= 1

    async def sleep_until(self, t: int) -> None:
        if t <= self._now:
            return
        future = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (t, next(self._order), future))
        await future

    async def advance_to(self, t: int) -> None:
        await settle()
        while not self.held and self._sleepers and self._sleepers[0][0] <= t:
            due, _, future = heapq.heappop(self._sleepers)
            if future.done():
                continue
            self._now = max(self._now, due)
            future.set_result(None)
            await settle()
        if not self.held:
            self._now = max(self._now, t)
        await settle()

    async def advance(self, seconds: int) -> None:
        await self.advance_to(self._now + seconds)


async def settle(rounds: int = 50) -> None:
    """Let every task that can run without waiting on time or input run."""
    for _ in range(rounds):
        await asyncio.sleep(0)
