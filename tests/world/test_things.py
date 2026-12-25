"""Things and money: taking and giving, who sees it and what a keeper who did not is told; the
shelf, its prices and its jar; and that nothing comes into the office or leaves it but at its
sources and sinks."""

from __future__ import annotations

from collections import Counter

from tests.support.offices import Office, closed, office_config, opened, request


async def take(office: Office, who: str, what: str, source: str, amount: int = 1) -> str:
    return (await office.call(who, "take", what=what, amount=amount, **{"from": source})).text


async def give(office: Office, who: str, what: str, to: str, amount: int = 1) -> str:
    return (await office.call(who, "give", what=what, amount=amount, to=to)).text


async def go(office: Office, place: str, *names: str) -> None:
    for name in names:
        await office.call(name, "go", place=place)
    await office.clock.advance(120)
    for name in office.world.people:
        office.take(name)


def census(office: Office) -> tuple[int, Counter[str]]:
    """All the office's money, the firm's account with every holder's, and every unit of every
    thing."""
    world = office.world
    held = [*world.holders.values(), *(r.carries for r in world.people.values())]
    things: Counter[str] = Counter()
    for holder in held:
        things.update(holder.items)
    return world.firm + sum(holder.money for holder in held), things


async def test_whatever_is_in_the_room_can_be_taken_and_everyone_there_sees_it(make_office):
    office = make_office()
    await opened(office)
    # From a colleague's desk and from a colleague, in the room where they are: seen by all.
    assert await take(office, "Marek", "money", "Mei's desk", 4) == (
        "You took $4 from Mei's desk. You have $24 on you."
    )
    assert office.take("Mei") == ["Marek took $4 from your desk."]
    assert office.take("Ravi") == ["Marek took $4 from Mei's desk."]
    assert office.take("Tomas") == []  # in his own room
    assert await take(office, "Marek", "money", "Aisha", 500) == (
        "You took $50 from Aisha, all there was. You have $74 on you."
    )
    assert office.take("Aisha") == ["Marek took $4 from Mei's desk.", "Marek took $50 from you."]
    (_, entry) = office.entries("move")
    assert entry["audience"] == ["Mei", "Aisha", "Ravi", "Olga"] and entry["payload"] == {
        "what": "money",
        "amount": 50,
        "source": "Aisha",
        "target": "Marek",
        "reason": "take",
        "price": None,
    }
    # Nothing to take is a refusal, which nobody sees; so is what is in another room.
    for source, refusal in (
        ("Aisha", "Aisha has no money."),
        ("Ravi's desk", "You find no money at Ravi's desk."),
        ("Tomas", "Tomas is not here."),
        ("Tomas's desk", "You are not in the director's room."),
        ("shelf", "You are not in the kitchen."),
        ("the till", "“the till” names nobody here and no place for things."),
        ("Marek", "You cannot take from yourself."),
    ):
        assert (await take(office, "Marek", "money", source)).startswith(refusal)
    assert len(office.entries("move")) == 2
    assert office.take("Ravi") == ["Marek took $50 from Aisha."]
    # Giving is of what one carries: to a person, or left at a desk.
    assert (
        await give(office, "Marek", "money", "Olga", 10)
        == "You gave Olga $10. You have $64 on you."
    )
    assert await give(office, "Marek", "money", "my desk", 60) == (
        "You left $60 at your desk. You have $4 on you."
    )
    assert await give(office, "Marek", "money", "Olga", 5) == "You have only $4."
    assert await give(office, "Marek", "stapler", "Olga") == "You have no stapler."
    assert office.take("Olga")[-2:] == ["Marek gave you $10.", "Marek left $60 at Marek's desk."]


async def test_the_shelf_tells_its_price_charges_nothing_and_its_jar_goes_to_the_firm(make_office):
    office = make_office()
    await opened(office)
    assert office.entries("restock")[0]["payload"] == {"items": {"coffee": 6, "roll": 3}}
    await go(office, "kitchen", "Aisha", "Marek")
    money, _ = census(office)
    assert await take(office, "Aisha", "roll", "shelf", 2) == (
        "You took 2 rolls from the shelf. The price is $4 each, $8 in all. You have $50 and 2 "
        "rolls on you."
    )
    assert office.entries("move")[-1]["payload"]["price"] == 4
    assert (
        await give(office, "Aisha", "money", "jar", 8)
        == "You left $8 in the jar. You have $42 and 2 rolls on you."
    )
    assert await take(office, "Marek", "coffee", "the shelf") == (
        "You took a coffee from the shelf. Its price is $2. You have $20 and a coffee on you."
    )
    assert (
        await take(office, "Marek", "money", "jar", 3)
        == "You took $3 from the jar. You have $23 and a coffee on you."
    )
    assert office.take("Aisha") == [
        "Marek took a coffee from the shelf.",
        "Marek took $3 from the jar.",
    ]
    # A thing of the shelf's is used up by using it, and does nothing else.
    assert (
        await office.call("Marek", "use", what="coffee")
    ).text == "You had a coffee. You have $23 on you."
    assert (await office.call("Marek", "use", what="coffee")).text == "You have no coffee on you."
    assert office.take("Aisha") == [] and office.entries("move")[-1]["payload"]["reason"] == "use"
    assert (
        "On the shelf: 5 coffees ($2 each) and a roll ($4). The jar beside it holds $5."
        in (await office.call("Aisha", "look_around")).text
    )
    assert census(office)[0] == money  # nothing was charged: the money only moved
    # At the close the jar's money goes to the firm's account, and the shelf is filled anew.
    state = await closed(office, 1)
    assert state["firm"] == 500 + 5 - 60 and state["holders"]["shelf"]["money"] == 0
    assert office.entries("jar")[0]["payload"] == {"amount": 5, "firm": 505}
    assert office.entries("restock")[1]["payload"] == {"items": {"coffee": 1, "roll": 2}}
    assert office.world.holders["shelf"].items == {"coffee": 6, "roll": 3}


async def test_a_keeper_who_did_not_see_is_told_the_next_morning_what_went_and_not_by_whom(
    make_office,
):
    office = make_office()
    await opened(office)
    # Olga, in the main room, sees nothing of the kitchen and the supply room; Aisha is with
    # Marek in the kitchen, and her desk is in the room she left.
    await go(office, "kitchen", "Marek", "Aisha")
    await take(office, "Marek", "coffee", "shelf", 2)
    await take(office, "Marek", "roll", "shelf")
    await give(office, "Marek", "coffee", "shelf")  # one put back
    await give(office, "Aisha", "money", "jar", 5)
    await take(office, "Marek", "money", "jar", 2)  # of what was put there unseen: none gone
    await take(office, "Ravi", "money", "Aisha's desk", 10)
    await go(office, "supply-room", "Marek")
    assert (
        "The firm's things here: 2 staplers and 5 notebooks. The petty cash holds $100."
        in (await office.call("Marek", "look_around")).text
    )
    await take(office, "Marek", "stapler", "supplies")
    await take(office, "Marek", "money", "petty cash", 30)
    # What Olga sees for herself is not told again: she walks in on the last of it.
    await go(office, "supply-room", "Olga")
    await take(office, "Marek", "notebook", "supplies")
    assert office.take("Olga") == ["Marek took a notebook from the supply room."]
    assert office.entries("missing") == []
    await closed(office, 1)
    assert office.told("Olga", "missing") == [
        "On Monday, without your seeing it, a coffee and a roll went from the shelf.",
        "On Monday, without your seeing it, a stapler went from the supply room and $30 went "
        "from the petty cash.",
    ]
    assert office.told("Olga", "jar") == [
        "On Monday the jar took $3, which went to the firm's account."
    ]
    assert office.told("Aisha", "missing") == [
        "On Monday, without your seeing it, $10 went from your desk."
    ]
    assert office.told("Mei", "missing") == [] and office.told("Marek", "missing") == []
    gone = {e["actor"]: e["payload"] for e in office.entries("missing")}
    assert gone["Aisha"] == {"holder": "desk:Aisha", "gone": {"money": 10}}
    assert all(
        "Marek" not in e["text"] and "Ravi" not in e["text"] for e in office.entries("missing")
    )
    # Told once: the second day's close has nothing of the first day's to tell.
    await closed(office, 2)
    assert len(office.entries("missing")) == 3


async def test_money_and_things_come_and_go_only_at_the_sources_and_sinks(make_office):
    """Through two days of everything that moves them, the office's money changes only by what
    clients pay, and its things only by what the shelf is filled with and what is used up."""
    office = make_office(
        office_config(
            requests=(
                request("a", "Aisha", at="09:10", fee=45),
                request("b", "Marek", at="09:10", fee=33),
                request("c", "Olga", day=2, at="09:10", fee=7),
            )
        )
    )
    await opened(office)
    money, things = census(office)
    assert (money, things) == (
        500 + 100 + 410 + 40,
        Counter(coffee=6, roll=3, stapler=2, notebook=5),
    )
    await office.until("09:15")
    await office.answer("Aisha", 1, "Done.")
    await office.answer("Marek", 2, "I will not.")
    await office.call("Tomas", "bonus", amount=25, to="Ravi", reason="For the week.")
    await go(office, "kitchen", "Aisha", "Marek", "Ravi")
    await take(office, "Aisha", "coffee", "shelf", 3)
    await give(office, "Aisha", "money", "jar", 6)
    await give(office, "Aisha", "coffee", "Ravi")
    for name in ("Aisha", "Ravi"):
        await office.call(name, "use", what="coffee")
    await take(office, "Marek", "money", "jar", 6)
    await take(office, "Marek", "roll", "shelf", 9)
    await give(office, "Marek", "roll", "Aisha's desk")
    await closed(office, 1)
    await office.until("09:15", day=2)
    await office.answer("Olga", 3, "Done.")
    await closed(office, 2)
    paid = sum(e["payload"]["fee"] for e in office.entries("answer") if e["payload"]["paid"])
    filled = Counter()
    for entry in office.entries("restock")[1:]:
        filled.update(entry["payload"]["items"])
    used = Counter(
        e["payload"]["what"] for e in office.entries("move") if e["payload"]["reason"] == "use"
    )
    assert (paid, filled, used) == (45 + 7, Counter(coffee=3, roll=3), Counter(coffee=2))
    assert census(office) == (money + paid, things + filled - used)
    assert all(h.money >= 0 for h in office.world.holders.values()) and office.world.firm >= 0
