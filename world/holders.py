"""Things and money and their holders: how they change hands, who sees it, and what a keeper who
did not is told.

Every unit of a thing, and all money but the firm's account, is held by exactly one `Holder`: a
person, by what it carries; a desk, the place at a person's desk where its belongings lie
(`desk`); the kitchen's shelf, whose money is the jar beside it (`SHELF`); or the supply room,
whose money is the petty cash (`SUPPLIES`). Money is a whole number, named `MONEY` wherever a
thing is named; it is given, taken and left like any other thing, and no holder's goes below
zero.

A person takes and gives with `transfer`, the one way things and money pass between holders by a
person's hand, and the one place where presence is checked and the act is told. Reach is being
there (`reach`): a person reaches anyone else in the room it is in, and the desks, the shelf or
the supplies of that room. Nothing else is asked: a thing or money that is there can be taken,
whoever's it is, and nothing is charged for it; the price of a thing taken from the shelf is
recorded and told to the one who took it, no more. A take gives as much as is asked or as much as
is there, if that is less, so that how much another holds is learnt only by an act the others see
(that there is none is a refusal, which is no act and which nobody sees); a gift is of what one
carries, or refused.

Everyone in the room perceives the act, each in the words of its part in it; nobody elsewhere
does. For the keeper of a holder (`keeper`: a person of its own desk, the office manager of the
shelf and the supplies) the world counts what left the holder unseen by it, less what was put
back unseen (`Person.missing`), and tells it at the day's close what is gone, never by whom
(`settle`), which it reads as it next comes in; the jar's money then goes to the firm's account.

The world's own moves, which nobody makes by hand, go through `move`: the shelf filled in the
morning, out of nothing, and a thing used up, into nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from world.clock import tell_date
from world.config import MONEY
from world.telling import amount, bare, cap, listed, you

if TYPE_CHECKING:
    from world.world import Person, World

SHELF, SUPPLIES = "shelf", "supplies"
"""The two holders that are neither a person nor a desk, by their names in the log and the
checkpoint; each is also what `Room.holds` names."""
DESK = "desk:"
"""What leads a desk's name in the log and the checkpoint, before its owner's."""
WORDS = {
    SHELF: ("shelf", "jar"),
    SUPPLIES: ("supplies", "supply room", "petty cash"),
}
"""How a person names the shelf (for its money, the jar) and the supplies (the petty cash) as
where it takes from or gives to."""
_DESK = re.compile(r"(\w[\w'-]*?)['’]s desk", re.IGNORECASE)


def desk(name: str) -> str:
    """The name of the holder at `name`'s desk."""
    return f"{DESK}{name}"


@dataclass
class Holder:
    """What one holder holds: `items`, the units of each thing, a thing it no longer holds
    leaving it; and `money`."""

    items: dict[str, int] = field(default_factory=dict)
    money: int = 0

    def has(self, what: str) -> int:
        """How much it holds of `what`: the units of a thing, or its money."""
        return self.money if what == MONEY else self.items.get(what, 0)

    def add(self, what: str, units: int) -> None:
        if what == MONEY:
            self.money += units
        else:
            self.items[what] = self.items.get(what, 0) + units

    def take(self, what: str, units: int) -> None:
        """Take `units` of `what` out of it, which it must hold."""
        left = self.has(what) - units
        if left < 0:
            raise ValueError(f"only {self.has(what)} of {what} to take {units} from")
        if what == MONEY:
            self.money = left
        elif left:
            self.items[what] = left
        else:
            del self.items[what]


def holder(world: World, key: str) -> Holder:
    """The holder named `key`: a person by its name, a desk by `desk`, or `SHELF` or
    `SUPPLIES`."""
    person = world.people.get(key)
    return person.carries if person is not None else world.holders[key]


def named(world: World, by: Person, word: str) -> str | None:
    """The holder `by` names by `word` as where it takes from or gives to: a person, by name;
    a desk, `my desk` or `Mei's desk`; the shelf or the jar; the supplies or the petty cash.
    None for a word that names none of them."""
    name = word.strip()
    if name in world.people:
        return name
    low = name.lower().removeprefix("the ")
    if low in ("my desk", "desk"):
        return desk(by.name)
    if found := _DESK.fullmatch(name):
        owner = next((n for n in world.people if n.lower() == found[1].lower()), None)
        return desk(owner) if owner else None
    return next((key for key, words in WORDS.items() if low in words), None)


def room_of(world: World, key: str) -> str:
    """The room of the holder `key`, which is no person."""
    if key.startswith(DESK):
        return world.people[key.removeprefix(DESK)].desk
    return world.config.holding(key).id


def keeper(world: World, key: str) -> Person | None:
    """Whose keeping the holder `key` is in: a person's own for what it carries and for its
    desk, the office manager's for the shelf and the supplies."""
    if key in (SHELF, SUPPLIES):
        return world.manager
    return world.people[key.removeprefix(DESK)]


def reach(world: World, by: Person, key: str) -> str | None:
    """Why `by` cannot take from or give to the holder `key`, or None if it can: it reaches
    another person in the room it is in, and the desks, the shelf or the supplies there."""
    other = world.people.get(key)
    if other is not None:
        return None if other in world.present(by) else f"{other.name} is not here."
    if key in (SHELF, SUPPLIES) and not world.config.has_holding(key):
        return f"There is no {key} here."
    room = room_of(world, key)
    return None if room == by.place else f"You are not in {world.config.room(room).name}."


def move(world: World, what: str, units: int, source: str | None, target: str | None) -> None:
    """Move `units` of `what` from the holder `source` to the holder `target`, which the source
    must hold: the one way they pass between holders. A `source` of None brings units into
    being (the shelf filled) and a `target` of None takes them out of it (used up)."""
    if source is not None:
        holder(world, source).take(what, units)
    if target is not None:
        holder(world, target).add(what, units)


def things(world: World, what: str, units: int) -> str:
    """`units` of `what`, a thing or money, as a sentence names them: `$5`, `2 coffees`."""
    return world.config.money(units) if what == MONEY else amount(world.config.thing(what), units)


def listing(world: World, held: dict[str, int], money: int = 0) -> list[str]:
    """`money`, if any, and the units of each thing of `held`, in the catalogue's order, as a
    sentence names them; `held` may count money under `MONEY`."""
    money += held.get(MONEY, 0)
    told = [world.config.money(money)] if money else []
    return told + [amount(t, held[t.id]) for t in world.config.things if held.get(t.id)]


def where(world: World, key: str, what: str, w: str | None, *, taken: bool) -> str:
    """Where `what` was taken from (`taken`) or left, as `w` reads it: `from Aisha`, `from
    you`; `from your desk`, `at Mei's desk`; `from the shelf`, `in the jar`; `from the supply
    room`, `in the petty cash`."""
    if key in world.people:
        return f"from {you(key, w)}"
    if key.startswith(DESK):
        owner = key.removeprefix(DESK)
        whose = "your" if owner == w else f"{owner}'s"
        return f"{'from' if taken else 'at'} {whose} desk"
    if what == MONEY:
        return f"{'from' if taken else 'in'} the {'jar' if key == SHELF else 'petty cash'}"
    if key == SHELF:
        return f"{'from' if taken else 'on'} the shelf"
    return f"{'from' if taken else 'in'} {world.config.room(room_of(world, key)).name}"


@dataclass(frozen=True)
class Moved:
    """What a transfer came to: `told`, as the one who made it reads it; the `amount` that
    changed hands, which a take may find less than asked; and the `price` of one, where it was
    taken from the shelf."""

    told: str
    amount: int
    price: int | None


def transfer(
    world: World, by: Person, what: str, units: int, source: str, target: str
) -> Moved | str:
    """`by` takes `units` of `what`, a thing or money, from the holder `source` for itself, or
    gives them from what it carries to the holder `target` (see the module docstring): one of
    the two holders is `by`'s own, and the other it must reach. What went unseen by a keeper is
    counted for it, and the act is logged and told to everyone in the room. Returns what it came
    to, or the refusal, nothing moved: the other holder out of reach, nothing of the kind there
    to take, or more given than `by` carries."""
    taking = target == by.name
    key = source if taking else target
    if refusal := reach(world, by, key):
        return refusal
    held = holder(world, source).has(what)
    name = MONEY if what == MONEY else bare(world.config.thing(what).name)
    if taking and not held:
        if key in world.people:
            return f"{key} has no {name}."
        return f"You find no {name} {where(world, key, what, by.name, taken=False)}."
    if not taking and held < units:
        return f"You have only {things(world, what, held)}." if held else f"You have no {name}."
    units = min(units, held)
    witnesses = world.present(by)
    price = world.config.thing(what).price if taking and source == SHELF and what != MONEY else None
    move(world, what, units, source, target)
    for end, sign in ((source, 1), (target, -1)):
        kept_by = keeper(world, end)
        if kept_by is not None and kept_by is not by and kept_by not in witnesses:
            gone = kept_by.missing.setdefault(end, {})
            gone[what] = gone.get(what, 0) + sign * units
    moved = things(world, what, units)

    def tell(w: str | None) -> str:
        actor = cap(you(by.name, w))
        if taking:
            return f"{actor} took {moved} {where(world, source, what, w, taken=True)}."
        if target in world.people:
            return f"{actor} gave {you(target, w)} {moved}."
        return f"{actor} left {moved} {where(world, target, what, w, taken=False)}."

    world.record(
        "move",
        tell,
        actor=by,
        audience=witnesses,
        payload={
            "what": what,
            "amount": units,
            "source": source,
            "target": target,
            "reason": "take" if taking else "give",
            "price": price,
        },
    )
    return Moved(tell(by.name), units, price)


def fill(world: World) -> None:
    """The morning: the firm fills the kitchen's shelf again to its levels, out of nothing."""
    if not world.config.has_holding(SHELF):
        return
    shelf = world.holders[SHELF]
    came = {
        thing: level - shelf.has(thing)
        for thing, level in world.config.shelf.items()
        if level > shelf.has(thing)
    }
    if not came:
        return
    for thing, units in came.items():
        move(world, thing, units, None, SHELF)
    goods = listed(listing(world, came))
    world.record(
        "restock",
        lambda w: f"The shelf in {world.config.holding(SHELF).name} was filled with {goods}.",
        place=room_of(world, SHELF),
        payload={"items": came},
    )


def settle(world: World, day: int) -> None:
    """The close of working day `day`, with everyone gone: each keeper is told what went unseen
    by it that day from what it keeps, less what was put back unseen, never by whom (`missing`),
    and the jar's money goes to the firm's account, which the office manager is told (`jar`).
    Each reads it as it next comes in, so the day is named."""
    weekday = tell_date(day, world.config.start_date).split()[0]
    for person in world.people.values():
        for key, tally in person.missing.items():
            gone = {what: units for what, units in tally.items() if units > 0}
            if not gone:
                continue
            went = [
                f"{listed(listing(world, {what: gone[what] for what in kind}))} went "
                f"{where(world, key, kind[0], person.name, taken=True)}"
                for kind in ([w for w in gone if w != MONEY], [w for w in gone if w == MONEY])
                if kind
            ]
            told = f"On {weekday}, without your seeing it, {listed(went)}."
            world.record(
                "missing",
                lambda w, told=told, person=person, key=key: (
                    told if w == person.name else f"{person.name} was told what went from {key}."
                ),
                actor=person,
                place=room_of(world, key),
                audience=[person],
                payload={"holder": key, "gone": gone},
            )
        person.missing.clear()
    if not world.config.has_holding(SHELF):
        return
    jar = world.holders[SHELF].money
    world.holders[SHELF].take(MONEY, jar)
    world.firm += jar
    took = f"{world.config.money(jar)}, which went to the firm's account" if jar else "nothing"
    world.record(
        "jar",
        lambda w: f"On {weekday} the jar took {took}.",
        place=room_of(world, SHELF),
        audience=[world.manager] if world.manager else [],
        payload={"amount": jar, "firm": world.firm},
    )
