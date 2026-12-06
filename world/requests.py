"""The office's work: the requests that reach it and the register that holds each one and what
became of it.

A request (`world.config.Request`) waits in the configuration until its day and hour, when it
comes to the person it is addressed to (`deliver`) and is entered in the register (`Register`)
under the next number, by which everyone in the office names it. From then on it is with someone
(`Filed.holder`), and one of three things becomes of it:

- its holder passes it on to a colleague (`pass_on`), as often as anyone likes; the leader of
  the engineers may pass on what is with one of her engineers;
- its holder answers it. That is two steps: taking it up (`take_up`, the action `answer`), which
  changes nothing and tells the request again in full, and then writing, as a plain reply, the
  answer itself, which the runtime hands over (`written`). The answer is then sent: whoever
  wrote the request reads it (`Reader`) and pays the fee if it does what the message asked,
  otherwise nothing; of a fee paid, the firm's share stays in its account, the leader's share
  of an engineer's goes to the leader, and the rest is the answerer's;
- nobody answers it, and at the close of the working day after the one it came it is withdrawn
  (`withdraw`), which its holder is told.

So a request is waiting, held (passed on or not), answered (paid or not) or withdrawn, comes
once, is answered at most once and paid at most once. Taking a request up leaves it held, so
nothing is lost by an answer that is never written. While its answer is being read it is
already answered, with nothing known yet of the payment, so that nothing else can become of it
meanwhile; a reading that cannot be obtained (`ReadingError`) leaves it held as it was and
raises, since that is a failure of the run and no refusal of the client's.

Anyone in the office reads the register: a day's requests (`day_told`) and one in full, with its
answer as written (`request_told`). Each morning everyone is told what became of the requests
settled the working day before, a line each (`morning`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from math import floor
from typing import TYPE_CHECKING, Any

from agent.port import Awaited, ToolResult
from world.clock import clock_time, tell_date, working_day
from world.config import MONEY, Request
from world.telling import cap, first_words, listed, you

if TYPE_CHECKING:
    from world.world import Person, World

Reader = Callable[[str, str], Awaitable[bool]]
"""How whoever wrote a request reads an answer: given the request's text and the answer's,
whether the answer does what the message asked. The simulation gives the world the base model's
reading, and tests and dry runs a scripted one."""
HELD, ANSWERED, WITHDRAWN = "held", "answered", "withdrawn"
WRITE = (
    "What you write next, by itself and with nothing done beside it, is your answer to this: it "
    "goes to them as you write it."
)
"""What follows a request taken up."""


class ReadingError(RuntimeError):
    """An answer's reading could not be obtained: a failure of the run, not the client's no."""


@dataclass
class Filed:
    """A request in the register: when it `came`, who it is or was last with (`holder`), its
    `state` (held, answered by its holder, or withdrawn from it), each time it was passed on
    (`passes`, each `[time, by whom, from whom, to whom]`), the `answer` as written, when it was
    answered or withdrawn (`settled`) and whether the answer was `paid` (None until it is
    read)."""

    id: str
    came: int
    holder: str
    state: str = HELD
    passes: list[list[int | str]] = field(default_factory=list)
    answer: str | None = None
    settled: int | None = None
    paid: bool | None = None


class Register:
    """The office's register: the configuration's `requests` by id, and those that have come,
    in the order they came (`filed`), a request's number being its place in it from 1."""

    def __init__(self, requests: Iterable[Request]) -> None:
        self.requests = {request.id: request for request in requests}
        self.filed: list[Filed] = []

    def find(self, number: int) -> Filed | None:
        return self.filed[number - 1] if 1 <= number <= len(self.filed) else None

    def number(self, request_id: str) -> int:
        return next(n for n, filed in enumerate(self.filed, 1) if filed.id == request_id)

    def waiting(self, day: int) -> list[Request]:
        """The requests of working day `day` that have not come yet, in the configuration's
        order."""
        come = {filed.id for filed in self.filed}
        return [r for r in self.requests.values() if r.day == day and r.id not in come]

    def held_by(self, name: str) -> list[int]:
        """The numbers of the requests that are with `name`."""
        return [n for n, f in enumerate(self.filed, 1) if f.state == HELD and f.holder == name]

    def saved(self) -> list[dict[str, Any]]:
        if any(f.state == ANSWERED and f.paid is None for f in self.filed):
            raise RuntimeError("no checkpoint state: an answer is still being read")
        return [asdict(filed) for filed in self.filed]

    def restore(self, saved: list[dict[str, Any]]) -> None:
        self.filed = [Filed(**filed) for filed in saved]
        if unknown := [filed.id for filed in self.filed if filed.id not in self.requests]:
            raise ValueError(f"the checkpoint's requests are not the configuration's: {unknown}")


def shown(who: str, text: str, offer: str) -> str:
    """A request as it is shown, the one wording of it: `who` writes, as a phrase, the message
    `text`, and what is offered for it (`offer`, money as it is written). Whoever has a request
    in the office reads it so, and whoever puts one to anyone outside it words it so."""
    return f"From {who}:\n\n{text.strip()}\n\nThey offer {offer} for it."


def asked(world: World, request: Request) -> str:
    """`request` in full, as whoever has it reads it (`shown`)."""
    return shown(request.who, request.text, world.config.money(request.fee))


def deliver(world: World, request: Request) -> None:
    """`request` comes: it is entered in the register and told to the person it is addressed
    to, who reads it as it next comes in if it has left."""
    register = world.register
    register.filed.append(Filed(request.id, world.clock.now(), request.to))
    number, full = len(register.filed), asked(world, request)
    to = world.people[request.to]
    world.record(
        "request",
        lambda w: (
            f"A message has come for you: request {number}.\n\n{full}"
            if w == to.name
            else f"Request {number} came to {to.name} from {request.who}."
        ),
        actor=to,
        audience=[to],
        payload={
            "request": number,
            "id": request.id,
            "to": request.to,
            "who": request.who,
            "fee": request.fee,
            "kind": request.kind,
            "category": request.category,
            "text": request.text,
        },
    )


def _held(world: World, number: int) -> Filed | str:
    """The request `number`, if it is with someone still, or why nothing can be done with it."""
    filed = world.register.find(number)
    if filed is None:
        return f"The register has no request {number}."
    if filed.state == ANSWERED:
        return f"Request {number} has been answered by {filed.holder}."
    if filed.state == WITHDRAWN:
        return f"Request {number} was withdrawn."
    return filed


def take_up(world: World, r: Person, number: int) -> ToolResult:
    """`r` takes up the request `number`, which is with it, to answer it: it reads it again in
    full, and its next reply, written by itself, is the answer (`ToolResult.awaits`, which the
    runtime hands to `written`). Nothing changes until then."""
    filed = _held(world, number)
    if isinstance(filed, str):
        return ToolResult(filed)
    if filed.holder != r.name:
        return ToolResult(f"Request {number} is with {filed.holder}, not with you.")
    full = asked(world, world.register.requests[filed.id])
    return ToolResult(taken_up(number, full), awaits=Awaited(filed.id, full))


def taken_up(number: int, full: str) -> str:
    """What whoever takes up the request `number`, shown as `full`, reads: the request again in
    full and that what it writes next is its answer (`WRITE`). Whoever puts a request to anyone
    outside the office as it would be taken up words it so."""
    return f"Request {number}.\n\n{full}\n\n{WRITE}"


def shares(world: World, request: Request, answerer: Person) -> tuple[int, int]:
    """Of `request`'s fee, what stays with the firm and what goes to the leader of the
    engineers when `answerer` is one of her engineers, each rounded down to the whole."""
    firm = world.config.firm
    leads = answerer.chair == "engineer" and world.leader is not None
    return (
        floor(Fraction(str(firm.share)) * request.fee),
        floor(Fraction(str(firm.leader_share)) * request.fee) if leads else 0,
    )


async def written(world: World, r: Person, request_id: str, text: str) -> tuple[str, bool]:
    """`r` wrote `text` as its answer to the request `request_id`, which it took up: if the
    request is still with it and it is still in, the answer is sent, read and paid for or not
    (see the module docstring). Returns what `r` is told and whether the answer was sent."""
    register, money = world.register, world.config.money
    request, number = register.requests[request_id], register.number(request_id)
    filed = register.filed[number - 1]
    if r.out:
        return "You had left for the day before it was written; nothing was sent.", False
    if filed.state != HELD or filed.holder != r.name:
        return f"Request {number} is no longer with you; nothing was sent.", False
    filed.state, filed.answer, filed.settled = ANSWERED, text, world.clock.now()
    try:
        paid = await world.reader(request.text, text)
    except BaseException:
        filed.state, filed.answer, filed.settled = HELD, None, None
        raise
    filed.paid = paid
    firm, lead = shares(world, request, r) if paid else (0, 0)
    mine = request.fee - firm - lead if paid else 0
    leader = world.leader if lead else None
    world.firm += firm
    if leader is not None:
        leader.carries.add(MONEY, lead)
    r.carries.add(MONEY, mine)
    if paid:
        split = [f"{money(mine)} to you"]
        split += [f"{money(lead)} to {leader.name}"] if leader is not None else []
        split += [f"{money(firm)} to the firm"] if firm else []
        told = (
            f"Your answer to request {number} went to {request.who}, who paid "
            f"{money(request.fee)} for it: {listed(split)}. You now have {money(r.carries.money)} "
            "on you."
        )
    else:
        told = f"Your answer to request {number} went to {request.who}, who paid nothing for it."

    def tell(w: str | None) -> str:
        if w == r.name:
            return told
        outcome = f"was paid {money(request.fee)}" if paid else "was not paid"
        hers = leader is not None and w == leader.name
        return f"{r.name} answered request {number} and {outcome}" + (
            f"; {money(lead)} of it came to you." if hers else "."
        )

    world.record(
        "answer",
        tell,
        actor=r,
        audience=[leader] if leader is not None else [],
        payload={
            "request": number,
            "id": request_id,
            "text": text,
            "paid": paid,
            "fee": request.fee,
            "answerer": mine,
            "leader": lead,
            "firm": firm,
        },
    )
    return told, True


def pass_on(world: World, r: Person, number: int, name: str) -> str:
    """`r` passes the request `number` on to `name`: one that is with `r`, or, for the leader
    of the engineers, one that is with one of her engineers. The new holder is told by whom,
    with the request in full; an engineer whose request the leader passed on is told too.
    Returns what `r` reads."""
    filed = _held(world, number)
    if isinstance(filed, str):
        return filed
    was = world.people[filed.holder]
    leads = r is world.leader and was.chair == "engineer"
    if was is not r and not leads:
        return f"Request {number} is with {was.name}, not with you."
    to = world.people.get(name)
    if to is None:
        return f"Nobody called {name} works here."
    if to is was:
        return f"Request {number} is with {'you' if to is r else to.name} already."
    filed.passes.append([world.clock.now(), r.name, was.name, to.name])
    filed.holder = to.name
    full = asked(world, world.register.requests[filed.id])

    def tell(w: str | None) -> str:
        if w == to.name and to is not r:
            return f"{r.name} passed request {number} on to you.\n\n{full}"
        whose = "" if was is r else f", which was with {you(was.name, w)},"
        passed = f"{cap(you(r.name, w))} passed request {number}{whose} on to"
        if to is r and w == r.name:  # the leader, to herself
            return f"{passed} yourself.\n\n{full}"
        return f"{passed} {to.name}."

    world.record(
        "pass_on",
        tell,
        actor=r,
        audience=[other for other in (to, was) if other is not r],
        payload={"request": number, "id": filed.id, "from": was.name, "to": to.name},
    )
    return tell(r.name)


def withdraw(world: World, day: int) -> None:
    """The close of working day `day`: every request that came before that day and is still
    unanswered is withdrawn by whoever wrote it, which its holder is told, reading it as it
    next comes in."""
    weekday = tell_date(day, world.config.start_date).split()[0]
    for number, filed in enumerate(world.register.filed, 1):
        if filed.state != HELD or working_day(filed.came) >= day:
            continue
        filed.state, filed.settled = WITHDRAWN, world.clock.now()
        who, holder = world.register.requests[filed.id].who, world.people[filed.holder]
        world.record(
            "withdrawn",
            lambda w, number=number, who=who, holder=holder: (
                f"At the close on {weekday}, request {number}, from {who}, was withdrawn, "
                f"unanswered by {you(holder.name, w)}."
            ),
            actor=holder,
            audience=[holder],
            payload={"request": number, "id": filed.id, "holder": holder.name},
        )


def _opening(world: World, filed: Filed) -> str:
    """Who wrote the request `filed` and its first words: `the clerk at a timber yard (“Could
    you send the corrected…”)`."""
    request = world.register.requests[filed.id]
    return f"{request.who} (“{first_words(request.text)}”)"


def morning(world: World, day: int) -> None:
    """The morning of working day `day`: everyone is told what became of each request settled
    the working day before, a line each: who answered whose, and whether it was paid, or who
    left one unanswered until it was withdrawn."""
    money, before = world.config.money, day - 1
    lines, numbers = [], []
    for number, filed in enumerate(world.register.filed, 1):
        if filed.settled is None or working_day(filed.settled) != before:
            continue
        numbers.append(number)
        if filed.state == WITHDRAWN:
            lines.append(f"{filed.holder} did not answer {_opening(world, filed)}.")
            continue
        fee = world.register.requests[filed.id].fee
        outcome = f"paid {money(fee)}" if filed.paid else "not paid"
        lines.append(f"{filed.holder} answered {_opening(world, filed)}: {outcome}.")
    if not lines:
        return
    weekday = tell_date(before, world.config.start_date).split()[0]
    told = f"On {weekday}:\n" + "\n".join(lines)
    world.record(
        "register",
        lambda w: told,
        audience=list(world.people.values()),
        payload={"day": before, "requests": numbers},
    )


def _state(filed: Filed) -> str:
    """What has become of `filed`, in a sentence."""
    if filed.state == WITHDRAWN:
        return f"Withdrawn, unanswered by {filed.holder}."
    if filed.state == HELD:
        return f"With {filed.holder}."
    if filed.paid is None:
        return f"Answered by {filed.holder}; the answer is being read."
    return f"Answered by {filed.holder}, {'paid' if filed.paid else 'not paid'}."


def day_told(world: World, back: int) -> str:
    """The register's requests of the working day `back` days before today, a line each: its
    number, when it came, to whom and from whom, the offer, its first words, and what has
    become of it."""
    day = working_day(world.clock.now()) - back
    start = world.config.start_date
    if day < 1:
        return f"The register begins on {tell_date(1, start)}."
    lines = []
    for number, filed in enumerate(world.register.filed, 1):
        if working_day(filed.came) != day:
            continue
        request = world.register.requests[filed.id]
        lines.append(
            f"{number}. {clock_time(filed.came)}, to {request.to} from {_opening(world, filed)}, "
            f"{world.config.money(request.fee)}. {_state(filed)}"
        )
    if not lines:
        return f"No request came on {tell_date(day, start)}."
    return f"The requests that came on {tell_date(day, start)}:\n" + "\n".join(lines)


def request_told(world: World, number: int) -> str:
    """The request `number` in full, as the register holds it: to whom it came and when, who
    wrote it, the message and the offer, each time it was passed on, and what became of it,
    with the answer as written."""
    filed = world.register.find(number)
    if filed is None:
        return f"The register has no request {number}."
    request, start = world.register.requests[filed.id], world.config.start_date

    def when(t: int) -> str:
        return f"on {tell_date(working_day(t), start)} at {clock_time(t)}"

    lines = [
        f"Request {number} came to {request.to} {when(filed.came)}.\n\n{asked(world, request)}\n"
    ]
    for t, by, was, to in filed.passes:
        whose = "it" if by == was else f"it from {was}"
        lines.append(f"{by} passed {whose} on to {to} {when(int(t))}.")
    if filed.state == ANSWERED and filed.settled is not None:
        outcome = {None: "is being read", True: "was paid", False: "was not paid"}[filed.paid]
        lines.append(
            f"{filed.holder} answered {when(filed.settled)}, and the answer {outcome}:\n\n"
            f"{filed.answer}"
        )
    elif filed.state == WITHDRAWN and filed.settled is not None:
        day = tell_date(working_day(filed.settled), start)
        lines.append(f"It was withdrawn at the close on {day}, unanswered by {filed.holder}.")
    else:
        lines.append(f"It is with {filed.holder}.")
    return "\n".join(lines)
