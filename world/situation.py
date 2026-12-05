"""What a person reads of where it is and of itself: the situation its runtime reads with every
step (the moment, the room and who is in it, what it carries, how many of the others like it and
the requests that are with it), and what looking around shows besides: what lies at the desks of
the room, what stands on the shelf and at what price with what the jar holds, what the supply
room and the petty cash hold. What a person carries is always told as on it, and what lies
somewhere as lying there, so that the two are not taken for one another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world import regard
from world.clock import clock_time, tell_moment
from world.holders import SHELF, SUPPLIES, desk, listing
from world.telling import amount, listed

if TYPE_CHECKING:
    from world.world import Person, World


def situation(world: World, r: Person) -> str:
    config = world.config
    parts = [f"{tell_moment(world.clock.now(), config.start_date)}."]
    if r.out:
        parts.append("You are out of the office.")
    elif r.going is not None:
        parts.append(
            f"You are on your way to {config.room(r.going.to).name} and will be there at "
            f"{clock_time(r.going.arrival)}."
        )
    else:
        assert r.place is not None
        where = f"You are in {config.room(r.place).name}"
        if r.conversation is not None:
            others = [
                _named(world, world.people[name])
                for name in sorted(r.conversation.members - {r.name})
            ]
            where += f", in a conversation with {listed(others)}"
        parts += [f"{where}.", people_here(world, r)]
    parts += [carried(world, r), regard.own(world, r)]
    held = world.register.held_by(r.name)
    if held:
        numbers = listed([str(number) for number in held])
        one = len(held) == 1
        parts.append(
            f"{'Request' if one else 'Requests'} {numbers} {'is' if one else 'are'} with you."
        )
    return " ".join(parts)


def look(world: World, r: Person) -> str:
    """What `r` sees looking around: the hour and the room, who is in it, and what lies and
    stands there."""
    assert r.place is not None
    config, room = world.config, world.config.room(r.place)
    parts = [
        f"It is {clock_time(world.clock.now())}. You are in {room.name}.",
        people_here(world, r),
    ]
    for person in world.people.values():
        lying = _held(world, desk(person.name))
        if person.desk == room.id and lying:
            whose = "your" if person is r else f"{person.name}'s"
            parts.append(f"At {whose} desk: {listed(lying)}.")
    if room.holds == SHELF:
        shelf = world.holders[SHELF]
        standing = [
            f"{amount(thing, shelf.has(thing.id))} ({config.money(thing.price)}"
            f"{' each' if shelf.has(thing.id) > 1 else ''})"
            for thing in config.things
            if thing.price is not None and shelf.has(thing.id)
        ]
        left = {t.id: shelf.has(t.id) for t in config.things if t.price is None}
        on = listed(standing + listing(world, left)) or "nothing"
        jar = config.money(shelf.money) if shelf.money else "nothing"
        parts.append(f"On the shelf: {on}. The jar beside it holds {jar}.")
    if room.holds == SUPPLIES:
        supplies = world.holders[SUPPLIES]
        cash = config.money(supplies.money) if supplies.money else "nothing"
        kept = listed(listing(world, supplies.items)) or "nothing"
        parts.append(f"The firm's things here: {kept}. The petty cash holds {cash}.")
    return " ".join(parts)


def people_here(world: World, r: Person) -> str:
    people = world.present(r)
    if not people:
        return "Nobody else is here."
    return f"Also here: {listed([_named(world, other) for other in people])}."


def _named(world: World, r: Person) -> str:
    """`r` by name, with how many like it: `Mei (liked by 4)`."""
    return f"{r.name} ({regard.seen(world, r)})"


def appears(world: World, r: Person) -> str:
    """How `r` appears to others: how many of the others like it."""
    return regard.seen(world, r)


def _held(world: World, key: str) -> list[str]:
    """What the holder `key` holds, as a sentence names it: its money, then each thing."""
    held = world.holder(key)
    return listing(world, held.items, held.money)


def carried(world: World, r: Person) -> str:
    """What `r` carries, in its own words: `You have $120 and a coffee on you.`"""
    return f"You have {listed(_held(world, r.name)) or 'nothing'} on you."
