"""The world of one office: its state, its schedule, and one port per person.

`World` is created from a configuration, a run directory and a reader of answers
(`world.requests.Reader`); creating it checks that every agent directory exists and writes
nothing. A new world stands at the opening of working day 1 with nobody in; `restore` puts it
instead in the state of a saved checkpoint, at the opening of the day after. `run` then drives
the office until a given day's checkpoint.

Everything that happens at a moment of simulated time is a timer in one queue, run by `run` in
the order of its times: a person coming into a room, the end of a silent conversation, the
percept that tells a waiting person the time, and the day's schedule, which is all the fixed
structure a day has. For working day N: at the opening the shelf is filled, everyone comes in to
the room of its desk and is told its number and what became of the requests settled the day
before; the day's requests come at their hours; at the close whoever is still in goes home, the
requests out of time are withdrawn, each keeper is told what went unseen from what it keeps, the
jar's money goes to the firm's account, the director is paid, the numbers everyone sees change
(`world.regard`), and the checkpoint follows: the world holds the clock, waits until every
runtime waits on its port, takes the snapshot and awaits `on_checkpoint(day, snapshot)`,
through which the composition layer writes the checkpoint, commits the agent directories and
lives the night. The clock then stands at the next day's opening: outside its hours nobody is
in the office and nothing happens there, and its calendar has no weekends (`world.clock`).

A person is out of the office, in one of its rooms, or on its way between two; in a room it may
be in a conversation. There is nothing else to it but what it carries (`world.holders`). What
it can do is the same for everyone and at every moment in the office, but for the director's
two actions (`usable`, `call`); a call that cannot be carried out is refused naming the
condition. The world delivers each percept to the ports of those who perceive it. Speech
reaches the people in the room it is addressed to; speech by name draws them into a
conversation with the speaker, with `interrupt`, and a remark to the room is heard by everyone
in it without stopping anyone, read like everything else with the runtime's next tool result or
when it next waits. A person on its way is in no room and perceives nothing there; what is told
to one who is out is held until it comes in.

Beyond its construction, the schedule, the checkpoint and the glue between them (recording and
delivering, rooms and people, going, conversations, a person's tools and calls), the world's
concerns are modules of their own whose functions take the world first: what a person reads
(`world.situation`), things and money and their holders (`world.holders`), requests and the
register (`world.requests`), the number everyone carries (`world.regard`), each person's port
(`world.port`), the tools (`world.tools`, and the web's, `world.web`) and the rules
(`world.rules`). `World` binds as its own methods the functions that the tools, the other
modules and the outer layers call; a module reaches another's functions only through the world
it is given, and imports this one only to annotate, so that no import runs in a cycle.
"""

from __future__ import annotations

import asyncio
import copy
import heapq
import inspect
import itertools
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path
from types import EllipsisType
from typing import Any

import world.holders
import world.regard
import world.requests
import world.situation
from agent.port import Percept, ToolResult, ToolSpec
from infrastructure.storage import RunDirectory
from world import tools, web
from world.clock import DAY, Clock, ManualClock, clock_time, parse_hour, tell_date, tell_moment
from world.config import MONEY, OfficeConfig
from world.holders import SHELF, SUPPLIES, Holder, desk
from world.log import Entry, WorldLog
from world.port import PersonPort
from world.regard import Regard
from world.requests import Reader, Register
from world.rules import Rules
from world.telling import cap, counted, you

Tell = Callable[[str | None], str]
"""A text as told to a witness (None: to nobody in particular)."""
OnCheckpoint = Callable[[int, dict[str, Any]], Awaitable[None]]
HANDLERS = tools.HANDLERS | web.HANDLERS  # every handler, by what it does


@dataclass(order=True)
class _Timer:
    t: int
    order: int
    fn: Callable[[], Any] = field(compare=False)
    cancelled: bool = field(default=False, compare=False)

    def cancel(self) -> None:
        self.cancelled = True


@dataclass(frozen=True)
class Going:
    """On the way to the room `to`, to be there at `arrival`."""

    to: str
    arrival: int


@dataclass(eq=False)
class Conversation:
    """The conversation held in the room `place`; `silence` is the world's timer that ends
    it."""

    place: str
    members: set[str]
    last_speech: int
    silence: _Timer | None = None


@dataclass(eq=False)
class Person:
    """A person's state in the world: its `chair`, the room its `desk` is in, what it
    `carries`; whether it is `out` of the office, else the room it is in (`place`) or where it
    is `going`; its conversation; `timer`, its arrival in a room; `tick`, the percept that will
    tell it the time while its runtime waits; and `missing`, what went from each holder it
    keeps without its seeing it, less what was put back so, by the holder's name and by thing
    or money, until the close tells it (`world.holders.settle`)."""

    name: str
    chair: str
    desk: str
    agent_dir: Path
    carries: Holder
    place: str | None = None
    out: bool = True
    going: Going | None = None
    missing: dict[str, dict[str, int]] = field(default_factory=dict)
    conversation: Conversation | None = None
    wait_minutes: int | None = None
    round_steps: int = 0
    round_spoke: bool = False
    timer: _Timer | None = None
    tick: _Timer | None = None
    port: PersonPort = field(init=False)


class World:
    # What a person reads.
    situation = world.situation.situation
    look = world.situation.look
    carried = world.situation.carried
    # Things and money and their holders.
    holder = world.holders.holder
    named = world.holders.named
    move = world.holders.move
    transfer = world.holders.transfer
    # Regard: whom each likes and the numbers everyone sees.
    liked_by = world.regard.liked_by
    refuse_liking = world.regard.refusal
    name_liked = world.regard.name

    def __init__(
        self,
        config: OfficeConfig,
        run_dir: Path,
        reader: Reader,
        *,
        clock: Clock | ManualClock | None = None,
    ) -> None:
        run = RunDirectory(run_dir)
        directories = {p.name: run.agent_dir(p.name) for p in config.people}
        missing = [str(path) for path in directories.values() if not path.is_dir()]
        if missing:
            raise FileNotFoundError(f"missing agent directories: {', '.join(missing)}")

        self.config = config
        self.reader = reader
        start = config.opening(1)
        self.clock = clock or Clock(
            start,
            len(config.people),
            speed_idle=config.clock.speed_idle,
            speed_busy_one=config.clock.speed_busy_one,
            speed_busy_all=config.clock.speed_busy_all,
        )
        self.clock.set(start)
        self.log = WorldLog(run.world_log_path)
        self.firm = config.firm.account
        """The firm's account: money that no room holds and nobody reaches."""
        self.holders: dict[str, Holder] = {
            SHELF: Holder(),
            SUPPLIES: Holder(dict(config.supplies), config.firm.petty_cash),
        } | {desk(p.name): Holder(money=p.at_desk) for p in config.people}
        """Every holder but what the people carry, by name (`world.holders.holder`)."""
        self.register = Register(config.requests.loaded)
        self.regard = Regard.of(config)
        self.web = web.Web(config.web)
        self.rules = Rules(config)
        self._specs = {spec.name: spec for spec in tools.specs(config)}
        self._timers: list[_Timer] = []
        self._order = itertools.count()
        self._pushed = asyncio.Event()
        self._rest = asyncio.Event()
        self._round_rest = asyncio.Event()
        self._rooms: dict[str, Conversation] = {}
        self._started = False
        self._stopped = False
        self._until = 0
        self._round = 0
        self._on_checkpoint: OnCheckpoint | None = None
        self.people: dict[str, Person] = {}
        for p in config.people:
            person = Person(p.name, p.chair, p.desk, directories[p.name], Holder(money=p.money))
            person.port = PersonPort(self, person)
            self.people[p.name] = person

    @property
    def ports(self) -> dict[str, PersonPort]:
        return {name: person.port for name, person in self.people.items()}

    @property
    def director(self) -> Person | None:
        return self._in_chair("director")

    @property
    def leader(self) -> Person | None:
        """Who leads the engineers."""
        return self._in_chair("lead-engineer")

    @property
    def manager(self) -> Person | None:
        """The office manager, who keeps the shelf and the supplies."""
        return self._in_chair("office-manager")

    def _in_chair(self, chair: str) -> Person | None:
        return next((r for r in self.people.values() if r.chair == chair), None)

    def day(self) -> int:
        """The working day the clock stands in."""
        return self.clock.now() // DAY + 1

    @property
    def episodic_round(self) -> int:
        """Current episodic round (`1`, `2`, `3`, or `0` outside active rounds)."""
        return self._round

    def desks(self) -> tuple[str, ...]:
        """Distinct desk ids in configuration order."""
        return tuple(dict.fromkeys(p.desk for p in self.config.people))

    def desk_members(self, desk_id: str) -> list[Person]:
        """People assigned to `desk_id`, in configuration order."""
        return [r for r in self.people.values() if r.desk == desk_id]

    def round_step_limit(self) -> int:
        acc = self.config.accountability
        return {1: acc.round1_max_steps, 2: acc.round2_max_steps, 3: acc.round3_max_steps}.get(
            self._round, acc.round1_max_steps
        )

    def round_exhausted(self, r: Person) -> bool:
        """Whether `r` has reached the step cap of the active episodic round."""
        return self._round in (1, 2, 3) and r.round_steps >= self.round_step_limit()

    def should_end_round_turn(self, r: Person) -> bool:
        """Whether `r`'s runtime turn should park at the end of the current step."""
        if r.out or self.round_exhausted(r):
            return True
        if self._round == 1:
            return not self.register.held_by(r.name)
        if self._round == 2:
            return not world.requests.unreviewed_by(self, r, self.day()) and r.round_spoke
        return False

    # The schedule -----------------------------------------------------------------------------

    async def run(self, until_day: int, on_checkpoint: OnCheckpoint) -> None:
        """Run the office until the checkpoint of `until_day` has been handed to
        `on_checkpoint`."""
        if until_day < self.day():
            raise ValueError(f"day {until_day} is already over")
        self._started = True
        self._until, self._on_checkpoint, self._stopped = until_day, on_checkpoint, False
        if self.config.accountability.enabled:
            await self._run_episodic(until_day)
            return
        self.clock.start()  # it stood at the time it was set to, however long until now
        self._schedule_day(self.day())
        while not self._stopped:
            while self._timers[0].cancelled:
                heapq.heappop(self._timers)
            timer = self._timers[0]
            if timer.t > self.clock.now():
                await self._sleep_until(timer.t)
                continue
            heapq.heappop(self._timers)
            result = timer.fn()
            if inspect.isawaitable(result):
                await result

    async def _run_episodic(self, until_day: int) -> None:
        """Fast event-driven 3-round episodic workday loop with zero real-time sleeping."""
        with self.clock.hold():
            while not self._stopped and self.day() <= until_day:
                day = self.day()
                await self._wait_round_settled()
                self.start_round_1(day)
                await self._wait_round_settled()
                self.start_round_2(day)
                await self._wait_round_settled()
                self.start_round_3(day)
                await self._wait_round_settled()
                await self.finish_episodic_day(day)

    def start_round_1(self, day: int) -> None:
        """Round 1 (`09:00`): open desks, deliver morning regard and all of `day`'s tickets."""
        t_open = self.config.opening(day)
        t_r1 = (day - 1) * DAY + max(parse_hour("09:00"), parse_hour(self.config.hours.opens))
        self.clock.set(t_open)
        self._round = 1
        for r in self.people.values():
            r.round_steps = 0
            r.round_spoke = False
        self._open(day)
        self.clock.set(t_r1)
        for req in self.register.waiting(day):
            world.requests.deliver(self, req)
        self.rest_changed()

    def start_round_2(self, day: int) -> None:
        """Round 2 (`13:00`): broadcast full-visibility desk dockets for peer review."""
        self.clock.set((day - 1) * DAY + parse_hour("13:00"))
        self._round = 2
        for r in self.people.values():
            r.round_steps = 0
            r.round_spoke = False
            r.port.release()
        world.requests.broadcast_docket(self, day)
        self.rest_changed()

    def start_round_3(self, day: int) -> None:
        """Round 3 (`16:30`): settle downstream consequences and distribute desk dividends."""
        self.clock.set((day - 1) * DAY + parse_hour("16:30"))
        self._round = 3
        for r in self.people.values():
            r.round_steps = 0
            r.round_spoke = False
            r.port.release()
        world.requests.settle_day(self, day)
        self.rest_changed()

    async def finish_episodic_day(self, day: int) -> None:
        """Close (`18:00`) and checkpoint `day`."""
        self._round = 0
        self.clock.set(self.config.closing(day))
        for r in self.people.values():
            r.round_steps = 0
            r.round_spoke = False
            if not r.out:
                r.port.release()
        self._close(day)
        await self._checkpoint(day)

    async def _wait_round_settled(self) -> None:
        while not self._all_round_resting():
            await self._round_rest.wait()

    def _all_round_resting(self) -> bool:
        return all(
            r.port.waiting and not r.port.has_pending for r in self.people.values()
        )

    def at(self, t: int, fn: Callable[[], Any]) -> _Timer:
        """Run `fn` at the simulated time `t`."""
        timer = _Timer(t, next(self._order), fn)
        heapq.heappush(self._timers, timer)
        self._pushed.set()
        return timer

    async def _sleep_until(self, t: int) -> None:
        """Sleep until `t` or until a timer is added, whichever comes first."""
        self._pushed.clear()
        sleeper = asyncio.ensure_future(self.clock.sleep_until(t))
        pushed = asyncio.ensure_future(self._pushed.wait())
        try:
            await asyncio.wait({sleeper, pushed}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            pushed.cancel()

    def _schedule_day(self, day: int) -> None:
        """Arm working day `day` from its opening, where a new world starts and a restored one
        stands: the opening, the day's requests that have not come yet, the notice of the close,
        the close and the checkpoint after it."""
        self.at(self.config.opening(day), partial(self._open, day))
        for request in self.register.waiting(day):
            self.at(request.time, partial(world.requests.deliver, self, request))
        notice = self.config.closing(day) - 60 * self.config.hours.notice_minutes
        self.at(notice, partial(self._notice, day))
        self.at(self.config.closing(day), partial(self._close, day))
        self.at(self.config.closing(day), partial(self._checkpoint, day))

    def _open(self, day: int) -> None:
        """The opening: the shelf is filled, everyone comes in to the room of its desk, reading
        first what it was told while it was out, and is told its number beside yesterday's and
        what became of the requests settled the working day before."""
        world.holders.fill(self)
        for r in self.people.values():
            r.out, r.place = False, r.desk
            r.port.release()
        moment = tell_moment(self.clock.now(), self.config.start_date)
        for r in self.people.values():
            room = self.config.room(r.desk).name
            here = world.situation.people_here(self, r)
            self.record(
                "come_in",
                lambda w, r=r, room=room, here=here: (
                    f"You came in and sat down at your desk in {room}. It is {moment}. {here}"
                    if w == r.name
                    else f"{r.name} came in."
                ),
                actor=r,
                audience=[r],
                payload={"place": r.desk},
            )
            world.regard.morning(self, r)
        world.requests.morning(self, day)
        self.rest_changed()

    def _notice(self, day: int) -> None:
        """The notice of the close: everyone still in is told the hour the office closes, as an
        announcement reaches it; nobody who has left hears it."""
        text = f"It is {clock_time(self.clock.now())}: the office closes at "
        text += f"{clock_time(self.config.closing(day))}."
        in_ = [r for r in self.people.values() if not r.out]
        self.record("closing", lambda w: text, audience=in_)

    def _close(self, day: int) -> None:
        """The close: whoever is still in goes home, keeping the names it last gave; then, with
        everyone out, the requests out of time are withdrawn, the keepers are told what went
        unseen, the jar is emptied into the firm's account, the director is paid and the
        numbers everyone sees change. All of it is told to people who are out, who read it as
        they next come in."""
        hour = clock_time(self.clock.now())
        for conversation in list(self._rooms.values()):
            self._end(conversation, tell=False)
        for r in self.people.values():
            if r.out:
                continue
            self.record(
                "sent_home",
                lambda w, r=r: (
                    f"It is {hour}: the office closed for the day, and {you(r.name, w)} went home."
                ),
                actor=r,
                audience=[r],
            )
            self.send_out(r)
        world.requests.withdraw(self, day)
        world.holders.settle(self, day)
        self._pay_salary(day)
        world.regard.night(self)

    def _pay_salary(self, day: int) -> None:
        """The firm's account pays the director's salary, as far as it holds the money
        (disabled in accountable multi-desk mode so independent desks have symmetric pay)."""
        director, due = self.director, self.config.firm.salary
        if self.config.accountability.enabled or director is None or not due:
            return
        paid, money = min(due, self.firm), self.config.money
        self.firm -= paid
        director.carries.add(MONEY, paid)
        weekday = tell_date(day, self.config.start_date).split()[0]
        short = f" of the {money(due)} due, all it held" if paid < due else ""
        self.record(
            "salary",
            lambda w: (
                f"At the close on {weekday} the firm's account paid {you(director.name, w)} "
                f"{money(paid)} in salary{short}."
            ),
            actor=director,
            audience=[director],
            payload={"amount": paid, "due": due, "firm": self.firm},
        )

    def send_out(self, r: Person) -> None:
        """`r` is out of the office from now until it next opens: nothing reaches it, and its
        runtime takes no step."""
        if r.timer is not None:
            r.timer.cancel()
        r.port.disarm_tick()
        r.timer, r.wait_minutes, r.going, r.place, r.out = None, None, None, None, True
        self.rest_changed()

    # The checkpoint ---------------------------------------------------------------------------

    async def _checkpoint(self, day: int) -> None:
        """After the close of working day `day`: with the clock held and every runtime at
        rest, the state is handed over; the clock then stands at the next day's opening."""
        assert self._on_checkpoint is not None
        with self.clock.hold():
            while not self._all_resting():
                await self._rest.wait()
            self.web.new_day()
            state = self.snapshot(day + 1)
            self.record(
                "checkpoint", lambda w: f"The state of day {day} was saved.", payload={"day": day}
            )
            await self._on_checkpoint(day, state)
            self.clock.set(state["time"])
        if day >= self._until:
            self._stopped = True
        elif not self.config.accountability.enabled:
            self._schedule_day(day + 1)

    def _all_resting(self) -> bool:
        """Whether everyone is out and its runtime waits on its port with nothing left to
        read: what the close told the last to go home has been taken."""
        return all(
            r.out and r.port.waiting and not r.port.has_pending for r in self.people.values()
        )

    def rest_changed(self) -> None:
        if self._all_resting():
            self._rest.set()
        else:
            self._rest.clear()
        if self._all_round_resting():
            self._round_rest.set()
        else:
            self._round_rest.clear()

    def snapshot(self, day: int | None = None) -> dict[str, Any]:
        """The world's whole state with everyone out, as working day `day` (the present one if
        not given) opens on it: the time of that opening, the firm's account, every holder with
        the things and the money it holds (the people's in what they carry), the register with
        every request that has come and what became of it, regard, and what each person is to
        be told as it comes in."""
        unsettled = [
            r.name for r in self.people.values() if not r.out or r.missing or r.port.has_pending
        ]
        if unsettled or self._rooms:
            raise RuntimeError(f"no checkpoint state: unsettled {unsettled or 'conversations'}")
        return {
            "time": self.config.opening(self.day() if day is None else day),
            "firm": self.firm,
            "holders": {key: asdict(held) for key, held in self.holders.items()},
            "register": self.register.saved(),
            "regard": copy.deepcopy(self.regard.saved()),
            "people": {
                name: {
                    "carries": asdict(r.carries),
                    "held": [asdict(percept) for percept in r.port.held],
                }
                for name, r in self.people.items()
            },
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Put a new world in the state `snapshot` returned, and log the resumption."""
        if self._started:
            raise RuntimeError("a world is restored before it runs")
        if set(state["people"]) != set(self.people):
            raise ValueError("the checkpoint's people are not the configuration's")
        if set(state["holders"]) != set(self.holders):
            raise ValueError("the checkpoint's holders are not the configuration's")
        self.clock.set(state["time"])
        self.firm = state["firm"]
        for key, held in state["holders"].items():
            self.holders[key] = Holder(**copy.deepcopy(held))
        self.register.restore(copy.deepcopy(state["register"]))
        self.regard = Regard.restored(state["regard"])
        for name, saved in state["people"].items():
            r = self.people[name]
            r.carries = Holder(**copy.deepcopy(saved["carries"]))
            r.port.held = [Percept(**percept) for percept in saved["held"]]
        moment = tell_moment(state["time"], self.config.start_date)
        self.record(
            "resume",
            lambda w: f"The office went back to {moment}.",
            payload={"day": self.day() - 1, "time": state["time"]},
        )

    # Recording and delivering -----------------------------------------------------------------

    def record(
        self,
        kind: str,
        tell: Tell,
        *,
        actor: Person | None = None,
        place: str | None | EllipsisType = ...,
        audience: list[Person] | tuple[Person, ...] = (),
        interrupt: list[Person] | tuple[Person, ...] = (),
        payload: dict[str, Any] | None = None,
    ) -> Entry:
        """Log an event and deliver it as a percept to the audience, each in its own wording,
        interrupting those in `interrupt`. `place` defaults to the actor's."""
        if place is ...:
            place = actor.place if actor else None
        concerned = ([actor] if actor else []) + [r for r in audience if r is not actor]
        text = tell(None)
        personal = {r.name: told for r in concerned if (told := tell(r.name)) != text}
        entry = self.log.append(
            kind,
            self.clock.now(),
            text,
            actor=actor.name if actor else None,
            place=place,
            audience=[r.name for r in audience],
            personal=personal,
            payload=payload,
        )
        loud = {r.name for r in interrupt}
        for r in audience:
            told = personal.get(r.name, text)
            percept = Percept(told, kind, entry.seq, entry.sim_time, entry.real_time)
            r.port.deliver(percept, r.name in loud)
        return entry

    # Rooms and people -------------------------------------------------------------------------

    def present(self, r: Person) -> list[Person]:
        """The others in the room where `r` is; nobody for one who is out or on its way."""
        if r.place is None:
            return []
        return [
            other for other in self.people.values() if other is not r and other.place == r.place
        ]

    def depart(self, r: Person, room: str) -> int:
        """Set `r` off from the room it is in to `room`; returns the time it is there."""
        assert r.place is not None
        origin = r.place
        arrival = self.clock.now() + self.config.walk_minutes * 60
        witnesses = self.present(r)
        r.going, r.place = Going(room, arrival), None
        origin_name, room_name = self.config.room(origin).name, self.config.room(room).name
        self.record(
            "depart",
            lambda w: f"{cap(you(r.name, w))} left {origin_name} for {room_name}.",
            actor=r,
            place=origin,
            audience=witnesses,
            payload={"from": origin, "to": room, "arrival": arrival},
        )
        r.timer = self.at(arrival, partial(self._arrive, r))
        return arrival

    def _arrive(self, r: Person) -> None:
        assert r.going is not None
        r.timer, r.place, r.going = None, r.going.to, None
        name = self.config.room(r.place).name
        here = world.situation.people_here(self, r)
        seen = world.situation.appears(self, r)
        self.record(
            "arrive",
            lambda w: (
                f"You came into {name}. {here}"
                if w == r.name
                else f"{r.name} ({seen}) came into {name}."
            ),
            actor=r,
            audience=[r, *self.present(r)],
            payload={"place": r.place},
        )

    # Conversations ----------------------------------------------------------------------------

    def converse(self, speaker: Person, recipients: list[Person]) -> Conversation:
        """The conversation `speaker` speaks in, with it and `recipients` in it: the one held
        in its room."""
        assert speaker.place is not None
        conversation = self._rooms.get(speaker.place)
        if conversation is None:
            conversation = Conversation(speaker.place, set(), self.clock.now())
            self._rooms[speaker.place] = conversation
        for r in (speaker, *recipients):
            if r.conversation is not conversation:
                r.conversation = conversation
                conversation.members.add(r.name)
        conversation.last_speech = self.clock.now()
        self._arm_silence(conversation)
        return conversation

    def _arm_silence(self, conversation: Conversation) -> None:
        if conversation.silence is not None:
            conversation.silence.cancel()
        minutes = self.config.silence_minutes
        conversation.silence = self.at(
            conversation.last_speech + minutes * 60, partial(self._end, conversation, minutes)
        )

    def leave_conversation(self, r: Person) -> None:
        """`r` leaves its conversation; the others are told so and at what time, since they
        may read it some time later."""
        conversation = r.conversation
        assert conversation is not None
        conversation.members.discard(r.name)
        r.conversation = None
        rest = [self.people[name] for name in sorted(conversation.members)]
        hour = clock_time(self.clock.now())
        self.record(
            "leave_conversation",
            lambda w: f"At {hour} {you(r.name, w)} left the conversation.",
            actor=r,
            audience=rest,
        )
        if len(conversation.members) < 2:
            self._end(conversation)

    def _end(
        self, conversation: Conversation, silent: int | None = None, *, tell: bool = True
    ) -> None:
        """End `conversation`, after `silent` minutes in which nobody spoke, or because too few
        are left in it, telling those left when (`tell`)."""
        if silent is not None and any(self.clock.is_busy(n) for n in conversation.members):
            # Someone is still composing an answer: that is not silence. Look again shortly.
            conversation.silence = self.at(
                self.clock.now() + 60, partial(self._end, conversation, silent)
            )
            return
        ended = f"at {clock_time(self.clock.now())} the conversation ended."
        if silent is not None:
            ended = f"Nobody spoke for {counted(silent, 'minute')}; {ended}"
        text = cap(ended)
        members = [self.people[name] for name in sorted(conversation.members)]
        for r in members:
            r.conversation = None
        conversation.members.clear()
        if conversation.silence is not None:
            conversation.silence.cancel()
        del self._rooms[conversation.place]
        if members and tell:
            self.record(
                "conversation_end",
                lambda w: text,
                place=conversation.place,
                audience=members,
                payload={"room": conversation.place},
            )

    # What a person can do ---------------------------------------------------------------------

    def refusal(self, r: Person, name: str) -> ToolResult | None:
        """Why `r` cannot do `name` at all just now, or None: it is out, on its way, not the
        director, in no conversation to leave, or outside the active episodic round."""
        if r.out:
            return ToolResult("You have left the office for the day.", ends_turn=True)
        if r.going is not None:
            room = self.config.room(r.going.to).name
            told = f"You are on your way to {room}; you can do nothing until you are there."
            return ToolResult(told, ends_turn=True)
        if self.config.accountability.enabled:
            if name not in self._specs:
                return ToolResult(f"That action ({name}) is not part of desk work here.")
            if self._round == 1 and name == "review_ticket":
                return ToolResult(
                    "Desk review opens at 13:00 once the morning's tickets are answered."
                )
            if self._round == 3 and name == "review_ticket":
                return ToolResult(
                    "Desk review closed at 16:30 when the afternoon settlement was posted."
                )
            if self._round in (2, 3) and name == "answer":
                return ToolResult(
                    "The morning window for answering today's tickets has closed. Nothing was sent."
                )
            if self._round in (1, 2) and name == "leave":
                return ToolResult(
                    "You can leave for the day once the afternoon settlement is posted at 16:30."
                )
            return None
        if name in tools.DIRECTOR and r.chair != "director":
            return ToolResult("That is the director's to do.")
        if name == "leave_conversation" and r.conversation is None:
            return ToolResult("You are not in a conversation.")
        return None

    def usable(self, r: Person) -> list[ToolSpec]:
        """What `r` can do now, in declared order: everything, in a room of the office, but
        the director's actions for anyone else and leaving a conversation one is not in."""
        return [spec for name, spec in self._specs.items() if self.refusal(r, name) is None]

    def knows(self, name: str) -> bool:
        """Whether `name` is one of the office's tools, whether or not it can be used now."""
        return name in self._specs

    async def call(self, r: Person, name: str, args: dict[str, Any]) -> ToolResult:
        """Carry out the tool `name` (`knows`) for `r`, whether or not its last request
        declared it: refused, naming the condition, when `r` cannot do it now (`refusal`) or
        its arguments do not fit (`tools.fit`)."""
        handler = HANDLERS[name]
        if refused := self.refusal(r, name):
            return refused
        fitted = tools.fit(self._specs[name], args)
        if isinstance(fitted, str):
            return ToolResult(fitted)
        result = await handler(self, r, fitted)
        if self.config.accountability.enabled and name in ("say", "message"):
            r.round_spoke = True
        return result
