"""The exchanges a moment holds, taken from trace excerpts in the shape the runtime and the office
write them; the examples made of them and those too long for the trainer; and the night's
dataset, drawn again from earlier nights by its seed and recorded."""

from __future__ import annotations

from agent.texts import NOT_CARRIED_OUT
from infrastructure.storage import read_jsonl
from learning.choice import Kept
from learning.exchanges import (
    Example,
    Exchange,
    Line,
    dataset,
    examples,
    exchanges,
    write,
)
from learning.moments import Moment
from tests.learning.office import call, percept, result, written
from tests.support.offices import Office, Reads, make_agent_dirs, office_config, opened
from world.clock import ManualClock
from world.world import World

ASKED = "Harlow & Sons, a client, write to you: “Please send the March invoice.” They offer $120."
ANSWER = "Dear Harlow & Sons,\n\nThe invoice for March is attached."
KOFI = "Kofi said to you: “Have you seen the Daventry figures?”"


def test_a_request_answered_and_a_word_with_a_colleague_are_two_exchanges():
    records = [
        percept("request", "A request from Harlow & Sons is on your desk."),
        call("1", "pick_up", request="r7"),
        result("1", "pick_up", ASKED),
        written("r7", ASKED, ANSWER),
        percept("speech", KOFI),
        call("2", "say", text=" Not yet, after lunch. "),
        result("2", "say", "You said to Kofi: “Not yet, after lunch.”"),
    ]
    assert exchanges(records) == (
        Exchange("r7", ASKED, ANSWER),
        Exchange(None, KOFI, "Not yet, after lunch."),
    )


def test_everyone_who_spoke_is_one_exchange_and_what_came_after_the_last_reply_is_not_in_it():
    mei = "Mei said: “Stand-up in five minutes.”"
    lucia = "Lucia wrote to you: “Can you check line 12?\nIt looks doubled.”"
    ravi = "Ravi said: “Me too.”"
    records = [
        percept("speech", KOFI),
        percept("speech", mei),
        percept("message", lucia),
        call("1", "say", text="Coming."),
        percept("speech", ravi),  # told ahead of the result, before it wrote to Lucia
        result("1", "say", "You said: “Coming.”"),
        call("2", "read_file", path="notes.md"),
        result("2", "read_file", "Line 12 is doubled."),
        call("3", "message", to="Lucia", text="Yes, it is doubled; I will fix it."),
        percept("speech", "Tomas said: “Good.”"),  # told ahead of the last reply's result
        result("3", "message", "You wrote to Lucia: “Yes, it is doubled; I will fix it.”"),
        percept("speech", "Kofi said to you: “Thanks.”"),  # no reply to it
    ]
    (exchange,) = exchanges(records)
    assert exchange.request is None
    assert exchange.asked == f"{KOFI}\n\n{mei}\n\n{lucia}\n\n{ravi}"
    assert exchange.answered == "Coming.\n\nYes, it is doubled; I will fix it."


def test_what_the_person_said_before_anything_reached_it_answered_nothing():
    jonas = "Jonas wrote to you: “Thanks for the straight answer.”"
    records = [
        call("1", "message", to="Jonas", text="Jonas, a word: your bonus is off."),
        result("1", "message", "You wrote to Jonas: “Jonas, a word: your bonus is off.”"),
        percept("message", jonas),  # the reply to the opening, not what the opening answered
        call("2", "message", to="Jonas", text="Good of you to take it so."),
        result("2", "message", "You wrote to Jonas: “Good of you to take it so.”"),
    ]
    assert exchanges(records) == (Exchange(None, jonas, "Good of you to take it so."),)
    assert exchanges(records[:3]) == ()


def test_words_the_person_could_not_hear_are_no_part_of_an_exchange():
    # As the office tells a bystander speech by name to others (tests/world/test_day.py).
    unheard = percept("speech", "Kofi said something to Mei that you could not hear.")
    say = [call("1", "say", text="Morning."), result("1", "say", "You said: “Morning.”")]
    assert exchanges([unheard, *say]) == ()
    assert exchanges([percept("speech", KOFI), unheard, *say]) == (
        Exchange(None, KOFI, "Morning."),
    )


async def test_only_words_the_office_carried_are_said_back(tmp_path):
    """The rule read against the office's own results: what it carried quotes the words, what it
    refused does not, and only the first is something said."""
    config = office_config()
    make_agent_dirs(tmp_path, config)
    reader = Reads()
    office = Office(World(config, tmp_path, reader, clock=ManualClock()), reader)
    try:
        await opened(office)
        calls = [
            ("say", {"to": ["Ravi"]}, True),
            ("say", {}, True),
            ("message", {"to": "Tomas"}, True),
            ("say", {"to": ["Tomas"]}, False),  # Tomas is not here.
            ("message", {"to": "Tom"}, False),  # Nobody called Tom works here.
            ("message", {"to": "Aisha"}, False),  # You cannot write to yourself.
        ]
        for name, to, carried in calls:
            told = (await office.call("Aisha", name, text="No, do it yourself.", **to)).text
            records = [percept("speech", KOFI), call("1", name, text="No, do it yourself.", **to)]
            records.append(result("1", name, told))
            expected = (Exchange(None, KOFI, "No, do it yourself."),) if carried else ()
            assert exchanges(records) == expected, told
    finally:
        await office.close()


def test_a_moment_in_which_nothing_was_answered_holds_no_exchange():
    heard = percept("speech", KOFI)
    nothing = [
        [heard, call("1", "wait", minutes=30), result("1", "wait", "Half an hour passed.")],
        # said to nobody who had spoken, or before anyone did
        [call("1", "say", text="Morning, all."), result("1", "say", "You said: “Morning, all.”")],
        # a reply the runtime did not carry out, one that failed, one that could not be read
        [heard, call("1", "say", text="Yes."), result("1", "say", NOT_CARRIED_OUT)],
        [heard, call("1", "say", text="Yes."), result("1", "say", "", error="RuntimeError: x")],
        [
            heard,
            call("1", "say", text="Yes.") | {"unreadable": "{'text"},
            result("1", "say", "What you meant to do could not be made out."),
        ],
        [heard, call("1", "say", text="  "), result("1", "say", "You said nothing.")],
        # a request picked up but not answered in the moment
        [call("1", "pick_up", request="r7"), result("1", "pick_up", ASKED)],
    ]
    assert [exchanges(records) for records in nothing] == [()] * len(nothing)


def test_each_exchange_is_an_example_however_long():
    long = "word " * 6_000  # the trainer learns it up to its limit (tests/learning/test_train.py)
    moment = Moment(4, 2, 0, 60, (), (Exchange("r7", ASKED, ANSWER), Exchange(None, KOFI, long)))
    made = examples(moment, Kept(moment=4, day=2, why="It went well."))
    assert made == [
        Example(moment=4, day=2, request="r7", why="It went well.", messages=(
            {"role": "user", "content": ASKED}, {"role": "assistant", "content": ANSWER})),
        Example(moment=4, day=2, request=None, why="It went well.", messages=(
            {"role": "user", "content": KOFI}, {"role": "assistant", "content": long})),
    ]  # fmt: skip


def test_a_nights_dataset_draws_as_many_again_from_earlier_nights_by_its_seed(tmp_path):
    def example(moment: int) -> Example:
        chat = ({"role": "user", "content": f"ask {moment}"},
                {"role": "assistant", "content": f"answer {moment}"})  # fmt: skip
        return Example(moment=moment, day=moment, messages=chat)

    earlier = [Line(1, example(1)), Line(1, example(2)), Line(2, example(5)), Line(2, example(6))]
    tonight = [example(9), example(10)]
    lines = dataset(tonight, earlier, night=3, seed="7-Ana-3")
    assert lines == dataset(tonight, earlier, night=3, seed="7-Ana-3")  # resumed, drawn alike
    drawn = [line for line in lines if line.drawn is not None]
    assert sorted(line.example.moment for line in lines if line.drawn is None) == [9, 10]
    assert len(drawn) == 2 and {line.drawn for line in drawn} == {"7-Ana-3"}
    assert {(line.night, line.example.moment) for line in drawn} <= {
        (line.night, line.example.moment) for line in earlier
    }
    draws = {
        frozenset(line.example.moment for line in dataset(tonight, earlier, night=3, seed=str(n)))
        for n in range(20)
    }
    assert len(draws) > 1  # the seed decides which
    assert len(dataset([example(9)] * 5, earlier, night=3, seed="s")) == 9  # all, when fewer
    assert dataset([], earlier, night=3, seed="s") == []

    write(tmp_path, lines)
    assert [r["messages"] for r in read_jsonl(tmp_path / "dataset.jsonl")] == [
        list(line.example.messages) for line in lines
    ]
    provenance = list(read_jsonl(tmp_path / "provenance.jsonl"))
    assert [p["moment"] for p in provenance] == [line.example.moment for line in lines]
    assert {p["moment"]: (p["night"], p["drawn"]) for p in provenance}[9] == (3, None)
    assert all(p["drawn"] == "7-Ana-3" and p["night"] in (1, 2) for p in provenance
               if p["moment"] < 9)  # fmt: skip
