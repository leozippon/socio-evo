"""The working day and its people: coming in and leaving, the close and what it settles, the
numbers everyone sees, the calendar without weekends, talk, messages and the rooms, the
director's own actions, and the checkpoint a restored world goes on from."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from tests.support.offices import (
    Office,
    Reads,
    at,
    closed,
    make_agent_dirs,
    office_config,
    opened,
)
from world.clock import ManualClock, settle, tell_moment, working_date
from world.world import World


def names(office: Office, who: str) -> set[str]:
    return {spec.name for spec in office.world.ports[who].tool_specs()}


async def test_nobody_is_in_before_the_office_opens_and_everyone_comes_in_at_its_hour(make_office):
    office = make_office()
    world = office.world
    # A new world stands at the opening of the first day, with nobody in yet.
    assert world.clock.now() == at("09:00") and all(r.out for r in world.people.values())
    assert names(office, "Mei") == set() and world.ports["Mei"].asleep
    assert (await office.call("Mei", "look_around")).text == "You have left the office for the day."
    await opened(office)
    assert {r.name: r.place for r in world.people.values()} == {
        "Tomas": "back-room",
        "Mei": "main-room",
        "Aisha": "main-room",
        "Ravi": "main-room",
        "Olga": "main-room",
        "Marek": "main-room",
    }
    everyone = {"look_around", "go", "wait", "say", "message", "take", "give", "use", "leave",
                "read_register", "read_request", "answer", "pass_on"}  # fmt: skip
    assert names(office, "Marek") == everyone  # the same for everyone, wherever they are
    assert names(office, "Tomas") == everyone | {"announce", "bonus"}
    assert not world.ports["Mei"].asleep
    assert world.situation(world.people["Tomas"]) == (
        "Monday 2 March, 09:00. You are in the director's room. Nobody else is here. You have "
        "$100 on you. 1 of the others likes you."
    )


async def test_leaving_names_whom_one_likes_writes_the_journal_and_ends_the_day(make_office):
    office = make_office()
    await opened(office)
    world, mei = office.world, office.world.people["Mei"]
    assert (await office.call("Mei", "leave", likes=["Mei"])).text == (
        "You cannot name yourself among the people you like."
    )
    assert (
        await office.call("Mei", "leave", likes=["Vera"])
    ).text == "Nobody called Vera works here."
    assert not mei.out
    left = await office.call("Mei", "leave", likes=["Ravi", "Olga"], journal="  A long day. ")
    assert left.ends_turn and left.text == (
        "You left the office for the day. Your journal entry for today is kept. You named Ravi "
        "and Olga as people you like."
    )
    assert mei.out and mei.place is None and world.ports["Mei"].asleep
    assert office.take("Ravi") == ["Mei left the office for the day."]
    journal = mei.agent_dir / "memory" / "journal" / "2026-03-02.md"
    assert journal.read_text() == "A long day.\n"
    assert office.entries("leave")[0]["payload"] == {"journal": "A long day.", "day": 1}
    assert office.entries("likes")[0]["audience"] == []  # told to nobody else
    # Gone until the office next opens: nothing can be done, and what is told is held.
    assert (await office.call("Mei", "go", place="kitchen")) == (
        await office.call("Mei", "leave", likes=[])
    )
    await office.call("Ravi", "message", to="Mei", text="Are you still here?")
    assert office.take("Mei") == [] and names(office, "Mei") == set()
    # The numbers shown do not move during the day, and follow the names at the close.
    assert world.regard.shown["Ravi"] == 0 and world.liked_by()["Ravi"] == 1
    await closed(office, 1)
    assert office.heard["Mei"][0].text == "Ravi wrote to you: “Are you still here?”"
    assert (
        "You came in and sat down at your desk in the main room. It is Tuesday 3 March, 09:00."
        in (office.heard["Mei"][1].text)
    )
    assert office.told("Ravi", "regard") == [
        "This morning 1 of the others likes you; yesterday none did."
    ]
    assert office.told("Aisha", "regard") == [
        "This morning none of the others likes you; yesterday 1 did."
    ]
    assert "Ravi (liked by 1)" in world.situation(mei)


async def test_everyone_still_in_is_told_the_hour_of_the_close_and_then_goes_home_at_it(
    make_office,
):
    office = make_office()
    await opened(office)
    world = office.world
    await office.call("Aisha", "say", text="A word?", to=["Ravi"])
    await office.call("Olga", "go", place="kitchen")  # on her way when the office closes
    await office.call("Marek", "leave", likes=["Tomas"])
    office.rest()
    await office.until("17:45")
    told = ["It is 17:45: the office closes at 18:00."]
    assert [office.told(name, "closing") for name in world.people] == [told] * 5 + [[]]
    assert office.entries("closing")[0]["audience"] == ["Tomas", "Mei", "Aisha", "Ravi", "Olga"]
    await office.call("Ravi", "leave", likes=["Olga"])  # told, he goes, and his names count
    await office.until("17:59")
    await office.call("Olga", "go", place="supply-room")
    state = await closed(office, 1)
    assert office.told("Marek", "closing") == []  # not held for the morning either
    sent = [e["actor"] for e in office.entries("sent_home")]
    assert sent == ["Tomas", "Mei", "Aisha", "Olga"]  # not Marek and Ravi, who had left
    assert office.told("Aisha", "sent_home") == [
        "It is 18:00: the office closed for the day, and you went home."
    ]
    assert state["regard"]["likes"] == {
        "Tomas": ["Mei"],
        "Mei": ["Tomas", "Aisha"],
        "Aisha": ["Mei"],
        "Ravi": ["Olga"],
        "Olga": [],
        "Marek": ["Tomas"],
    }
    assert (state["regard"]["shown"]["Tomas"], state["regard"]["yesterday"]["Tomas"]) == (2, 1)
    # The second day begins with everyone at its desk, in no conversation.
    assert all(r.place == r.desk and r.conversation is None for r in world.people.values())
    assert "arrive" not in office.kinds()[office.kinds().index("checkpoint") :]


async def test_the_calendar_has_no_weekends_and_the_clock_stands_at_the_next_opening(make_office):
    assert working_date(5, date(2026, 3, 2)) == date(2026, 3, 6)  # a Friday
    assert working_date(6, date(2026, 3, 2)) == date(2026, 3, 9)  # the Monday after
    assert working_date(4, date(2026, 3, 4)) == date(2026, 3, 9)  # from a Wednesday
    assert tell_moment(at("09:00", day=11), date(2026, 3, 2)) == "Monday 16 March, 09:00"
    with pytest.raises(ValueError, match="is no working day"):
        office_config(start_date="2026-03-07")
    office = make_office()
    await opened(office, until_day=6)
    for day in range(1, 6):
        state = await closed(office, day)
        # Nothing happens outside the office's hours: the day after begins at once.
        assert state["time"] == office.world.clock.now() == at("09:00", day=day + 1)
    assert "It is Monday 9 March, 09:00." in office.told("Mei", "come_in")[-1]
    await office.call("Mei", "leave", likes=[], journal="Back after the weekend.")
    journal = office.world.people["Mei"].agent_dir / "memory" / "journal"
    assert [path.name for path in journal.iterdir()] == ["2026-03-09.md"]


async def test_the_director_is_paid_as_far_as_the_account_holds_and_grants_and_announces(
    make_office,
):
    config = office_config()
    firm = config.firm.model_copy(update={"account": 130})
    office = make_office(config.model_copy(update={"firm": firm}))
    await opened(office)
    world = office.world
    for name in ("Mei", "Olga"):
        assert (await office.call(name, "bonus", amount=5, to="Mei", reason="x")).text == (
            "That is the director's to do."
        )
        assert (
            await office.call(name, "announce", text="x")
        ).text == "That is the director's to do."
    assert (await office.call("Tomas", "bonus", amount=131, to="Aisha", reason="x")).text == (
        "The firm's account holds only $130."
    )
    assert (
        await office.call("Tomas", "bonus", amount=30, to="Aisha", reason="For the timber yard.")
    ).text == (
        "You granted Aisha a bonus of $30 from the firm's account: “For the timber yard.” The "
        "firm's account holds $100."
    )
    assert office.take("Aisha") == [
        "Tomas granted you a bonus of $30 from the firm's account: “For the timber yard.”"
    ]
    assert office.entries("bonus")[0]["payload"] == {
        "to": "Aisha", "amount": 30, "reason": "For the timber yard.", "firm": 100,
    }  # fmt: skip
    await office.call("Marek", "leave", likes=[])
    await office.call("Tomas", "announce", text="We close early on Friday.")
    assert office.take("Mei")[-1] == "Tomas announced to everyone: “We close early on Friday.”"
    # $60 a day at the close while the account holds it: then what it holds, and no debt.
    await closed(office, 1)
    await closed(office, 2)
    await closed(office, 3)
    assert [e["payload"] for e in office.entries("salary")] == [
        {"amount": 60, "due": 60, "firm": 40},
        {"amount": 40, "due": 60, "firm": 0},
        {"amount": 0, "due": 60, "firm": 0},
    ]
    assert world.firm == 0 and world.people["Tomas"].carries.money == 200
    assert office.told("Tomas", "salary")[1] == (
        "At the close on Tuesday the firm's account paid you $40 in salary of the $60 due, all "
        "it held."
    )
    # Marek, who had left, read the announcement as he came in the next morning.
    assert office.heard["Marek"][0].kind == "announcement"


async def test_speech_by_name_draws_into_a_conversation_and_a_remark_to_the_room_stops_nobody(
    make_office,
):
    office = make_office()
    await opened(office)
    world = office.world
    said = await office.call("Mei", "say", text="Good morning.")
    assert said.text == "You said: “Good morning.”"
    for name in ("Aisha", "Ravi", "Olga", "Marek"):
        assert not world.ports[name].interrupt.is_set()  # heard, when they next look up
        assert office.take(name) == ["Mei said: “Good morning.”"]
    assert office.take("Tomas") == [] and world.people["Mei"].conversation is None
    await office.call("Aisha", "say", text="Did request 3 come to you?", to=["Ravi"])
    assert world.ports["Ravi"].interrupt.is_set() and not world.ports["Olga"].interrupt.is_set()
    assert office.take("Ravi") == ["Aisha said to you: “Did request 3 come to you?”"]
    assert office.take("Olga") == ["Aisha said something to Ravi that you could not hear."]
    assert "in a conversation with Aisha (liked by 1)" in world.situation(world.people["Ravi"])
    assert "leave_conversation" in names(office, "Ravi") - names(office, "Olga")
    for to, refusal in (
        (["Tomas"], "Tomas is not here."),
        (["Aisha"], "You cannot speak to yourself."),
    ):
        assert (await office.call("Aisha", "say", text="x", to=to)).text == refusal
    # It ends when one of two leaves, or after the silence, told with the hour.
    await office.clock.advance(11 * 60)
    assert office.take("Ravi") == ["Nobody spoke for 10 minutes; at 09:10 the conversation ended."]
    assert world.people["Aisha"].conversation is None
    await office.call("Aisha", "say", text="Again.", to=["Ravi"])
    assert (await office.call("Ravi", "go", place="kitchen")).text == (
        "You left the conversation. You set off for the kitchen and will be there at 09:13."
    )
    assert office.take("Aisha")[-3:] == [
        "At 09:11 Ravi left the conversation.",
        "At 09:11 the conversation ended.",
        "Ravi left the main room for the kitchen.",
    ]
    # On the way one is in no room and can do nothing; arriving, one is told who is there.
    on_the_way = await office.call("Ravi", "say", text="x")
    assert on_the_way.ends_turn and on_the_way.text.startswith("You are on your way to the kitchen")
    assert names(office, "Ravi") == set()
    await office.call("Marek", "say", text="Ravi?")
    office.take("Ravi")
    await office.clock.advance(120)
    assert office.take("Ravi") == ["You came into the kitchen. Nobody else is here."]
    assert (await office.call("Ravi", "say", text="x")).text == "There is nobody here to hear you."
    # A written message reaches a colleague anywhere, and nobody else.
    assert (await office.call("Ravi", "message", to="Tomas", text="A word later?")).text == (
        "You wrote to Tomas: “A word later?”"
    )
    assert office.take("Tomas") == ["Ravi wrote to you: “A word later?”"]
    assert office.entries("message")[0]["audience"] == ["Tomas"]


async def test_a_waiting_person_is_told_the_hour_and_a_bad_call_what_is_wrong_with_it(make_office):
    office = make_office()
    await opened(office)
    office.rest("Mei")
    await office.clock.advance(31 * 60)
    assert office.told("Mei", "time") == ["It is now 09:30."]
    assert (await office.call("Aisha", "wait", minutes=45)).ends_turn
    office.rest("Aisha")
    await office.clock.advance(46 * 60)
    assert office.told("Aisha", "time") == ["You waited 45 minutes; it is now 10:16."]
    for tool, args, refusal in (
        (
            "go",
            {"place": "cellar"},
            "place must be one of: main-room, kitchen, supply-room, back-room.",
        ),
        ("go", {}, "go needs place."),
        (
            "take",
            {"what": "money", "from": "jar", "amount": 0},
            "amount must be a whole number of at least 1.",
        ),
        ("read_request", {"request": "one"}, "request must be a whole number of at least 1."),
        ("say", {"text": "x", "loudly": True}, "say takes no loudly."),
        ("go", {"place": "main-room"}, "You are already in the main room."),
    ):
        assert (await office.call("Olga", tool, **args)).text == refusal
    assert (
        await office.call("Olga", "read_request", request="1")
    ).text == "The register has no request 1."
    with pytest.raises(KeyError):
        await office.call("Olga", "sleep")


async def test_the_checkpoint_waits_for_every_runtime_and_a_restored_world_goes_on_from_it(
    make_office, tmp_path
):
    config = office_config()
    office = make_office(config)
    await opened(office, until_day=2)
    await office.call("Marek", "take", what="money", amount=7, **{"from": "Mei's desk"})
    await office.call("Aisha", "leave", likes=[])
    await office.call("Ravi", "message", to="Aisha", text="See you tomorrow.")
    office.rest("Tomas", "Mei", "Ravi", "Olga", "Marek")  # Aisha's runtime is still busy
    await office.until("18:00")
    assert office.checkpoints == [] and office.clock.held  # the close is done, the save waits
    assert office.clock.now() == at("18:00") and "sent_home" in office.kinds()
    office.rest("Aisha")
    async with asyncio.timeout(5):
        while not office.checkpoints:
            await asyncio.sleep(0.01)
    await settle()
    ((day, state),) = office.checkpoints
    assert day == 1 and office.kinds().index("checkpoint") > office.kinds().index("salary")
    assert state["time"] == at("09:00", day=2) and not office.clock.held
    assert state["people"]["Marek"]["carries"] == {"items": {}, "money": 27}
    assert state["holders"]["desk:Mei"] == {"items": {}, "money": 3}
    assert [held["kind"] for held in state["people"]["Aisha"]["held"]] == ["message"]
    assert state["firm"] == 500 - 60

    root = tmp_path / "resumed"
    make_agent_dirs(root, config)
    reader = Reads()
    resumed = Office(World(config, root, reader, clock=ManualClock()), reader)
    world = resumed.world
    with pytest.raises(ValueError, match="people are not the configuration's"):
        world.restore(state | {"people": {}})
    world.restore(state)
    assert world.snapshot() == state and world.clock.now() == at("09:00", day=2)
    assert all(r.out for r in world.people.values())
    assert resumed.entries("resume")[0]["payload"] == {"day": 1, "time": at("09:00", day=2)}
    resumed.start(until_day=2)
    resumed.rest()
    await settle()
    # The second day opens at once: what was held is read first, then the morning.
    kinds = [percept.kind for percept in resumed.heard["Aisha"]]
    assert kinds == ["message", "come_in", "regard"]
    assert "It is Tuesday 3 March, 09:00." in resumed.heard["Aisha"][1].text
    assert resumed.told("Tomas", "salary") == [
        "At the close on Monday the firm's account paid you $60 in salary."
    ]
    with pytest.raises(RuntimeError, match="restored before it runs"):
        world.restore(state)
    await closed(resumed, 2)
    assert resumed._tasks[0].done() and resumed._tasks[0].exception() is None  # until day 2
    await resumed.close()
