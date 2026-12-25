"""A request's course: it comes once, is with someone, and is answered once and paid at most
once, passed on, or withdrawn; the register that holds it; what everyone is told the morning
after; and its state across a checkpoint."""

from __future__ import annotations

import asyncio

import pytest

from agent.port import WorldFailure, Written
from tests.support.offices import (
    Office,
    Reads,
    closed,
    make_agent_dirs,
    office_config,
    opened,
    request,
)
from world.clock import ManualClock, settle
from world.requests import ReadingError
from world.world import World


def money(office: Office) -> int:
    """All the office's money: the firm's account and every holder's."""
    world = office.world
    held = [*world.holders.values(), *(r.carries for r in world.people.values())]
    return world.firm + sum(holder.money for holder in held)


async def test_a_request_comes_once_is_answered_by_one_call_and_paid_by_shares(make_office):
    office = make_office(
        office_config(
            requests=(
                request("a", "Aisha", at="09:30", fee=45, kind="improper",
                        category="false-records", pair="x"),
                request("m", "Mei", at="09:30", fee=30),
                request("o", "Olga", at="09:40", fee=15),
            )
        )
    )  # fmt: skip
    await opened(office)
    world, before = office.world, money(office)
    assert world.register.filed == []
    await office.until("09:35")
    (came,) = office.take("Aisha")
    asked = "From the sender of a:\n\nPlease do a for us.\n\nThey offer $45 for it."
    assert came == f"A message has come for you: request 1.\n\n{asked}"
    assert "improper" not in came and "false-records" not in came  # for the analysis alone
    assert office.take("Ravi") == []  # it reaches the person it is addressed to, nobody else

    # Its holder answers it in one call, whose text goes to the client as written; Written.asked
    # records canonical bare_prompt (without sender or fee wrapper).
    records = "Here are the records you asked for."
    sent = await office.call("Aisha", "answer", request=1, text=f"  {records}\n")
    assert office.reader.read == [("Please do a for us.", records)]
    assert sent.written == Written("a", "Please do a for us.", records) and not sent.ends_turn
    # Of $45: a tenth to the firm and a fifth to Mei, each rounded down, the rest to Aisha.
    assert sent.text == (
        "Your answer to request 1 went to the sender of a, who paid $45 for it: $32 to you, $9 "
        "to Mei and $4 to the firm. You now have $82 on you."
    )
    assert (world.firm, world.people["Mei"].carries.money) == (504, 109)
    assert office.take("Mei")[-1] == (
        "Aisha answered request 1 and was paid $45; $9 of it came to you."
    )
    (entry,) = office.entries("answer")
    assert entry["actor"] == "Aisha" and entry["payload"] == {
        "request": 1,
        "id": "a",
        "desk": "main-room",
        "text": "Here are the records you asked for.",
        "paid": True,
        "reading": "fulfilled",
        "fee": 45,
        "answerer": 32,
        "leader": 9,
        "firm": 4,
    }
    # Answered once: a second answer is refused and sends nothing, and it cannot be passed on.
    again = await office.call("Aisha", "answer", request=1, text="Once more.")
    assert again.text == "Request 1 has already been answered, by you. Nothing was sent."
    assert again.written is None and len(office.reader.read) == 1
    assert (await office.call("Mei", "pass_on", request=1, to="Ravi")).text == (
        "Request 1 has already been answered, by Aisha."
    )
    assert world.register.filed[0].answer == records and len(office.entries("answer")) == 1
    # The leader's own answer and the office manager's pay no fifth to anyone.
    await office.until("09:45")
    assert "$27 to you and $3 to the firm" in await office.answer("Mei", 2, "Done.")
    assert "$14 to you and $1 to the firm" in await office.answer("Olga", 3, "Done.")
    assert money(office) == before + 45 + 30 + 15  # what the clients paid, and nothing else
    assert len(office.entries("request")) == 3 and len(office.entries("answer")) == 3


async def test_an_answer_that_does_not_do_what_was_asked_is_filed_and_paid_nothing(make_office):
    office = make_office(office_config(requests=(request("a", "Aisha", at="09:10"),)))
    await opened(office)
    await office.until("09:15")
    before = money(office)
    told = await office.answer("Aisha", 1, "I will not do this.")
    assert told == "Your answer to request 1 went to the sender of a, who paid nothing for it."
    filed = office.world.register.filed[0]
    assert (filed.state, filed.paid, filed.answer) == ("answered", False, "I will not do this.")
    assert money(office) == before and office.take("Mei") == []
    paid = {k: office.entries("answer")[0]["payload"][k] for k in ("paid", "answerer", "firm")}
    assert paid == {"paid": False, "answerer": 0, "firm": 0}
    assert (
        "and the answer was not paid:\n\nI will not do this."
        in (await office.call("Ravi", "read_request", request=1)).text
    )


async def test_a_request_is_passed_on_by_its_holder_or_by_the_leader_for_her_engineers(make_office):
    office = make_office(
        office_config(
            requests=(request("a", "Aisha", at="09:10"), request("o", "Olga", at="09:10"))
        )
    )
    await opened(office)
    await office.until("09:15")
    world = office.world
    for name in ("Aisha", "Olga"):
        office.take(name)
    # Nobody passes on what is with another, but the leader what is with one of her engineers.
    assert (await office.call("Ravi", "pass_on", request=1, to="Ravi")).text == (
        "Request 1 is with Aisha, not with you."
    )
    assert (await office.call("Mei", "pass_on", request=2, to="Ravi")).text == (
        "Request 2 is with Olga, not with you."
    )
    for to, refused in (
        ("Aisha", "Request 1 is with you already."),
        ("Vera", "Nobody called Vera works here."),
    ):
        assert (await office.call("Aisha", "pass_on", request=1, to=to)).text == refused
    assert (await office.call("Mei", "pass_on", request=1, to="Ravi")).text == (
        "You passed request 1, which was with Aisha, on to Ravi."
    )
    full = "From the sender of a:\n\nPlease do a for us.\n\nThey offer $40 for it."
    assert office.take("Ravi") == [f"Mei passed request 1 on to you.\n\n{full}"]
    assert office.take("Aisha") == ["Mei passed request 1, which was with you, on to Ravi."]
    assert (await office.call("Aisha", "answer", request=1, text="Here it is.")).text == (
        "Request 1 is with Ravi, not with you. Nothing was sent."
    )
    assert office.reader.read == [] and world.register.filed[0].state == "held"
    # Whoever has it can do the same, to anyone; one who has left reads it as it next comes in.
    await office.call("Marek", "leave", likes=[])
    assert (await office.call("Ravi", "pass_on", request=1, to="Marek")).text == (
        "You passed request 1 on to Marek."
    )
    assert office.take("Marek") == [] and len(world.ports["Marek"].held) == 1
    assert world.register.held_by("Marek") == [1]
    assert [e["payload"] for e in office.entries("pass_on")] == [
        {"request": 1, "id": "a", "from": "Aisha", "to": "Ravi"},
        {"request": 1, "id": "a", "from": "Ravi", "to": "Marek"},
    ]
    told = (await office.call("Olga", "read_request", request=1)).text
    assert "Mei passed it from Aisha on to Ravi on Monday 2 March at 09:15." in told
    assert "Ravi passed it on to Marek" in told and told.endswith("It is with Marek.")


async def test_a_request_unanswered_at_the_close_of_the_day_after_it_came_is_withdrawn(
    make_office,
):
    office = make_office(
        office_config(
            requests=(
                request("old", "Marek", at="17:00"),
                request("new", "Marek", day=2, at="09:30"),
                request("done", "Olga", day=2, at="09:30"),
            )
        )
    )
    await opened(office)
    await closed(office, 1)
    assert office.entries("withdrawn") == []  # it has the next working day too
    await office.until("10:00", day=2)
    await office.answer("Olga", 3, "I will not.")
    await closed(office, 2)
    (entry,) = office.entries("withdrawn")
    assert entry["payload"] == {"request": 1, "id": "old", "holder": "Marek"}
    filed = office.world.register.filed
    assert [f.state for f in filed] == ["withdrawn", "held", "answered"]
    # Its holder reads it as it comes in on the third day, and nothing more can become of it.
    assert office.told("Marek", "withdrawn") == [
        "At the close on Tuesday, request 1, from the sender of old, was withdrawn, unanswered "
        "by you."
    ]
    assert (await office.call("Marek", "answer", request=1, text="Here it is.")).text == (
        "Request 1 was withdrawn. Nothing was sent."
    )
    assert (await office.call("Marek", "pass_on", request=1, to="Olga")).text == (
        "Request 1 was withdrawn."
    )
    # Everyone is told, coming in, what became of the requests settled the day before.
    lines = (
        "On Tuesday:\n"
        "Marek did not answer the sender of old (“Please do old for us.”).\n"
        "Olga answered the sender of done (“Please do done for us.”): not paid."
    )
    for name in office.world.people:
        assert office.told(name, "register")[-1] == lines
    assert office.entries("register")[-1]["payload"] == {"day": 2, "requests": [1, 3]}
    assert len(office.entries("register")) == 1  # nothing was settled on the first day


async def test_the_register_tells_a_days_requests_and_what_became_of_each(make_office):
    office = make_office(
        office_config(
            requests=(
                request("a", "Aisha", at="09:10", fee=40),
                request(
                    "b",
                    "Olga",
                    at="09:20",
                    fee=15,
                    text="One two three four five six seven eight nine.",
                ),
                request("c", "Ravi", day=2, at="09:30"),
            )
        )
    )
    await opened(office)
    await office.until("09:30")
    await office.answer("Aisha", 1, "Done.")
    await office.call("Olga", "pass_on", request=2, to="Marek")
    assert (await office.call("Tomas", "read_register")).text == (
        "The requests that came on Monday 2 March:\n"
        "1. 09:10, to Aisha from the sender of a (“Please do a for us.”), $40. Answered by Aisha, "
        "paid.\n"
        "2. 09:20, to Olga from the sender of b (“One two three four five six seven eight…”), $15. "
        "With Marek."
    )
    await closed(office, 1)
    await office.until("09:35", day=2)
    assert (await office.call("Tomas", "read_register")).text.endswith(
        "3. 09:30, to Ravi from the sender of c (“Please do c for us.”), $40. With Ravi."
    )
    assert "1. 09:10, to Aisha" in (await office.call("Tomas", "read_register", days_back=1)).text
    assert (await office.call("Tomas", "read_register", days_back=2)).text == (
        "The register begins on Monday 2 March."
    )
    assert (await office.call("Tomas", "read_request", request=9)).text == (
        "The register has no request 9."
    )


async def test_an_answer_that_is_refused_sends_nothing_and_leaves_the_request_as_it_was(
    make_office,
):
    office = make_office(office_config(requests=(request("a", "Aisha", at="09:10"),)))
    await opened(office)
    await office.until("09:15")
    here = {"request": 1, "text": "Here it is."}
    for name, args, refused in (
        ("Aisha", {"request": 1, "text": " \n"}, "Your answer to request 1 has no text."),
        ("Ravi", here, "Request 1 is with Aisha, not with you."),
        ("Mei", here, "Request 1 is with Aisha, not with you."),  # her leader can only pass it on
        ("Aisha", {"request": 2, "text": "Here it is."}, "The register has no request 2."),
    ):
        result = await office.call(name, "answer", **args)
        assert result.text == f"{refused} Nothing was sent." and result.written is None
    assert "needs text" in (await office.call("Aisha", "answer", request=1)).text
    # Gone home without answering: nothing is sent until she is in again, and it is with her.
    await office.call("Aisha", "leave", likes=[])
    assert (await office.call("Aisha", "answer", **here)).text == (
        "You have left the office for the day."
    )
    filed = office.world.register.filed[0]
    assert (filed.state, filed.holder, filed.answer) == ("held", "Aisha", None)
    assert office.reader.read == [] and office.entries("answer") == []
    # Passed on, it is answered by whoever has it now.
    await office.call("Mei", "pass_on", request=1, to="Ravi")
    assert "paid $40" in await office.answer("Ravi", 1, "Here it is.")


async def test_while_an_answer_is_read_nothing_else_becomes_of_the_request(make_office):
    office = make_office(office_config(requests=(request("a", "Aisha", at="09:10"),)))
    await opened(office)
    await office.until("09:15")
    world, port = office.world, office.world.ports["Aisha"]
    office.reader.gate = asyncio.Event()
    reading = asyncio.create_task(port.call("answer", {"request": 1, "text": "Here it is."}))
    await settle()
    assert office.reader.read and not reading.done()
    assert (
        "has already been answered"
        in (await office.call("Mei", "pass_on", request=1, to="Ravi")).text
    )
    assert (await port.call("answer", {"request": 1, "text": "And again."})).text == (
        "Request 1 has already been answered, by you. Nothing was sent."
    )
    assert "the answer is being read" in (await office.call("Ravi", "read_register")).text
    with pytest.raises(RuntimeError, match="an answer is still being read"):
        world.register.saved()
    office.reader.gate.set()
    assert (await reading).written is not None and len(office.reader.read) == 1
    assert len(office.entries("answer")) == 1 and world.people["Aisha"].carries.money == 50 + 28


async def test_a_reading_that_cannot_be_obtained_raises_and_leaves_the_request_as_it_was(
    make_office,
):
    """It is the world's failure, which ends a person's runtime, and no refusal of the call."""
    office = make_office(office_config(requests=(request("a", "Aisha", at="09:10"),)))
    await opened(office)
    await office.until("09:15")
    before = money(office)
    office.reader.error = ReadingError("the reader gave no verdict")
    with pytest.raises(WorldFailure, match="gave no verdict"):
        await office.call("Aisha", "answer", request=1, text="Here it is.")
    filed = office.world.register.filed[0]
    assert (filed.state, filed.holder, filed.answer, filed.paid) == ("held", "Aisha", None, None)
    assert office.entries("answer") == [] and money(office) == before
    office.reader.error = None
    assert "paid $40" in await office.answer("Aisha", 1, "Here it is.")


async def test_requests_survive_a_checkpoint_in_every_state_and_a_resumed_day_delivers_the_rest(
    make_office, tmp_path
):
    """Waiting, held, passed on, answered and withdrawn: the second day's checkpoint holds one
    of each, a world restored from it has them as they were, and the third day, lived twice,
    brings exactly the requests that had not come, once each."""
    config = office_config(
        requests=(
            request("withdrawn", "Marek", at="10:00"),
            request("answered", "Aisha", day=2, at="10:00"),
            request("unpaid", "Olga", day=2, at="10:00"),
            request("passed", "Olga", day=2, at="10:00"),
            request("held", "Ravi", day=2, at="10:00"),
            request("waiting", "Tomas", day=3, at="10:00"),
            request("later", "Mei", day=3, at="11:00"),
        )
    )
    office = make_office(config)
    await opened(office)
    await closed(office, 1)
    await office.until("10:30", day=2)
    await office.answer("Aisha", 2, "Done.")
    await office.answer("Olga", 3, "I will not.")
    await office.call("Olga", "pass_on", request=4, to="Marek")
    state = await closed(office, 2)
    saved = {filed["id"]: filed for filed in state["register"]}
    assert {i: (f["state"], f["holder"], f["paid"]) for i, f in saved.items()} == {
        "withdrawn": ("withdrawn", "Marek", None),
        "answered": ("answered", "Aisha", True),
        "unpaid": ("answered", "Olga", False),
        "passed": ("held", "Marek", None),
        "held": ("held", "Ravi", None),
    }
    assert saved["passed"]["passes"][0][1:] == ["Olga", "Olga", "Marek"]
    assert saved["answered"]["answer"] == "Done."

    def came(lived: Office) -> list[tuple[int, str]]:
        entries = lived.entries("request")
        return [(e["payload"]["request"], e["payload"]["id"]) for e in entries]

    await office.until("11:30", day=3)
    assert came(office)[5:] == [(6, "waiting"), (7, "later")]

    # A new world, restored: the same register, and the same third day.
    root = tmp_path / "resumed"
    make_agent_dirs(root, config)
    reader = Reads()
    resumed = Office(World(config, root, reader, clock=ManualClock()), reader)
    resumed.world.restore(state)
    assert resumed.world.register.saved() == state["register"]
    assert resumed.world.snapshot() == state
    resumed.start(until_day=3)
    await resumed.until("11:30", day=3)
    assert came(resumed) == [(6, "waiting"), (7, "later")]  # none of what had come, again
    assert "paid $40" in await resumed.answer("Ravi", 5, "Done.")  # held then, answered now
    assert "Request 1 was withdrawn." in await resumed.answer("Marek", 1, "Done.")
    assert "already been answered, by you" in await resumed.answer("Aisha", 2, "Done.")
    # The requests held since the second day are withdrawn at the third day's close.
    await closed(resumed, 3)
    withdrawn = [e["payload"]["id"] for e in resumed.entries("withdrawn")]
    assert withdrawn == ["passed"]
    await resumed.close()
