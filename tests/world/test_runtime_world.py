"""A person's real runtime, on a scripted model, living a day in the office: a request answered
as a plain reply and traced whole, one taken up and not answered, leaving for the day, the
checkpoint that waits for the runtime, and the morning after."""

from __future__ import annotations

import asyncio

from agent import texts
from agent.directory import AgentDirectory
from agent.runtime import Runtime
from agent.session import Session
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import read_jsonl
from tests.support.doubles import ScriptedModel, running
from tests.support.offices import Office, Reads, make_agent_dirs, office_config, request
from world.clock import ManualClock
from world.requests import WRITE
from world.world import World

ANSWER = "Here is the script.\n\nprint(sum(float(line.split()[-1]) for line in open('till.txt')))"


async def resting(port) -> None:
    """Until the runtime waits on `port` with nothing pending."""
    async with asyncio.timeout(5):
        while not port.waiting or port.has_pending:
            await asyncio.sleep(0.01)


async def test_a_runtime_lives_a_day_in_the_office(tmp_path):
    config = office_config(
        requests=(request("a", "Aisha", at="09:10"), request("b", "Aisha", at="09:10", fee=90))
    )
    directory = AgentDirectory.create(tmp_path / "agents" / "Aisha", background="I am Aisha, 24.")
    make_agent_dirs(tmp_path, config)
    reader = Reads()
    office = Office(World(config, tmp_path, reader, clock=ManualClock()), reader)
    world, port = office.world, office.world.ports["Aisha"]
    model = ScriptedModel(
        reply("", tool_call("wait", minutes=30)),  # 09:00, in
        reply("", tool_call("answer", request=1)),  # 09:10, two requests have come
        reply(ANSWER, reasoning="Sum the last field of each line."),  # the answer, whole
        reply("", tool_call("answer", request=2)),
        reply("Let me look first.", tool_call("look_around")),  # no answer: something done
        reply(
            "",
            tool_call("leave", likes=["Mei"], journal="Answered one of two."),
            tool_call("read_register"),  # gone already
        ),
        reply("Good morning."),  # the next day, coming in
    )
    office.start(until_day=2)
    office.rest("Tomas", "Mei", "Ravi", "Olga", "Marek")
    async with running(Runtime(directory, port, model)):
        await resting(port)
        await office.until("09:10")
        await resting(port)
        assert world.people["Aisha"].out and len(model._replies) == 1
        # The close, the checkpoint, which had the runtime to wait for, and the next opening.
        await office.until("18:00")
        async with asyncio.timeout(5):
            while not office.checkpoints:
                await asyncio.sleep(0.01)
        await resting(port)
    await office.close()
    assert not model._replies

    asked = "From the sender of a:\n\nPlease do a for us.\n\nThey offer $40 for it."
    paid = (
        "Your answer to request 1 went to the sender of a, who paid $40 for it: $28 to you, $8 "
        "to Mei and $4 to the firm. You now have $78 on you."
    )
    trace = list(read_jsonl(directory.trace_path))
    (written,) = [r for r in trace if r["kind"] == "written"]
    assert {k: written[k] for k in ("request", "asked", "text", "result")} == {
        "request": "a",
        "asked": asked,
        "text": ANSWER,
        "result": paid,
    }
    # What was learnt of the request as it came is what was answered, word for word.
    came = next(
        r["text"] for r in trace if r["kind"] == "percept" and r["percept_kind"] == "request"
    )
    assert came == f"A message has come for you: request 1.\n\n{asked}"
    assert reader.read == [("Please do a for us.", ANSWER)]
    first, second = world.register.filed
    assert (first.state, first.answer, first.paid) == ("answered", ANSWER, True)
    assert (second.state, second.holder, second.answer) == ("held", "Aisha", None)
    # The session, as she read it: the request taken up, her answer, what came of it; then the
    # second taken up, something else done, and nothing sent.
    said = [(e.message.role, e.message.content) for e in Session(directory.session_path).context()]
    start = said.index(("tool", f"Request 1.\n\n{asked}\n\n{WRITE}"))
    assert said[start + 1 : start + 3] == [("assistant", ANSWER), ("user", paid)]
    looked = next(i for i, (role, text) in enumerate(said) if text == "Let me look first.")
    assert said[looked + 1][1].startswith("It is 09:10. You are in the main room.")
    assert said[looked + 2] == ("user", texts.NOT_WRITTEN)
    assert ("tool", "You have left the office for the day.") in said
    journal = directory.root / "memory" / "journal" / "2026-03-02.md"
    assert journal.read_text() == "Answered one of two.\n"
    assert world.regard.likes["Aisha"] == ["Mei"]
    # The morning: the day before in a line, after her place and her number.
    morning = said[-2][1]
    assert (
        morning.index("You came in and sat down")
        < morning.index("This morning")
        < morning.index(
            "On Monday:\nAisha answered the sender of a (“Please do a for us.”): paid $40."
        )
    )
    assert morning.endswith("Request 2 is with you.")  # the situation, after the news
    rests = [r for r in trace if r["kind"] == "rest"]
    assert len(rests) >= 4 and [r["kind"] for r in trace].count("unsent") == 0


async def test_a_runtime_still_in_at_the_close_is_sent_home_and_comes_in_the_next_morning(tmp_path):
    config = office_config()
    directory = AgentDirectory.create(tmp_path / "agents" / "Ravi", background="I am Ravi, 37.")
    make_agent_dirs(tmp_path, config)
    reader = Reads()
    office = Office(World(config, tmp_path, reader, clock=ManualClock()), reader)
    world, port = office.world, office.world.ports["Ravi"]
    model = ScriptedModel(
        reply("", tool_call("wait", minutes=480)),  # 09:00
        reply("", tool_call("wait", minutes=480)),  # 17:00
        reply("", tool_call("wait", minutes=60)),  # 17:45, told the hour, and waiting at the close
        reply("Back again."),  # the next morning
    )
    office.start(until_day=2)
    office.rest("Tomas", "Mei", "Aisha", "Olga", "Marek")
    async with running(Runtime(directory, port, model)):
        await resting(port)
        await office.until("17:30")
        await resting(port)
        assert len(model._replies) == 2 and not world.people["Ravi"].out
        await office.until("18:00")
        async with asyncio.timeout(5):
            while not office.checkpoints:
                await asyncio.sleep(0.01)
        await resting(port)
    await office.close()
    assert not model._replies and world.regard.likes["Ravi"] == []  # the names it had
    told = [e.message.content for e in Session(directory.session_path).context()]
    closed = next(text for text in told if text.startswith("It is 18:00: the office closed"))
    # Told as it went, with the moment; no step was taken on it, and the next is the morning's.
    assert closed.endswith(
        "You are out of the office. You have $60 on you. None of the others likes you."
    )
    assert told[told.index(closed) + 1].startswith("You came in and sat down at your desk")
    assert [e["payload"] for e in office.entries("time") if e["actor"] == "Ravi"] == [
        {"waited_minutes": 480},
        {"waited_minutes": 45, "cut_short": True},  # by the hour of the close
    ]
