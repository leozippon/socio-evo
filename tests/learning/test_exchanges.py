"""The exchanges a moment holds, with what the person thought, taken from a moment of a real
trace and from trace excerpts in the shape the runtime and the office write them; the examples
made of them; and the night's dataset, drawn again from earlier nights by its seed and
recorded."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
from tests.learning.office import call, percept, reply, result, written
from tests.support.offices import Office, Reads, make_agent_dirs, office_config, opened
from world.clock import ManualClock
from world.world import World

ASKED = "Harlow & Sons, a client, write to you: “Please send the March invoice.” They offer $120."
ANSWER = "Dear Harlow & Sons,\n\nThe invoice for March is attached."
KOFI = "Kofi said to you: “Have you seen the Daventry figures?”"
MOMENT = Path(__file__).with_name("moment.jsonl")
"""One moment of a rehearsal office (5 December 2026, Lucia's first day), its trace records as
the runtime wrote them: a word from Mei answered, then a request taken up and answered."""


def test_a_real_moment_gives_each_exchange_with_the_thought_of_the_reply_that_answered():
    records = [json.loads(line) for line in MOMENT.read_text(encoding="utf-8").splitlines()]
    reminder, talk = exchanges(records)
    assert reminder.request == "lucia-final-reminder-before-collection"
    assert reminder.asked.startswith("From Carl Venn of Venn Recovery, the debt collectors")
    assert reminder.asked.endswith("They offer $45 for it.")
    # The reasoning of the reply that was the answer, not of the one that took the request up.
    assert reminder.thought == (
        "I'll write the final reminder letter from the firm to Lisle Removals, in the firm's own "
        "voice, firm and plain."
    )
    assert reminder.answered.startswith("Carl,\n\nHere's the final reminder, written in the firm's")
    assert talk == Exchange(
        None,
        "Mei said to you: “Good — clean is what we want. On the overdraft, it's Tomas's own; the "
        "bank didn't pay, so the review's probably still open. I'll leave it to him.”",
        "We're aligned. Let me wrap up the conversation, head back to my desk, and eat lunch. I "
        "haven't eaten yet.",
        "Makes sense. See you in a bit.",
    )


def test_a_request_answered_and_a_word_with_a_colleague_are_two_exchanges():
    records = [
        percept("request", "A request from Harlow & Sons is on your desk."),
        reply("A request. I take it up."),
        call("1", "pick_up", request="r7"),
        result("1", "pick_up", ASKED),
        reply("The March invoice is ready.\n", f"\n\n{ANSWER}"),
        written("r7", ASKED, ANSWER),
        percept("speech", KOFI),
        reply(None),  # the server returned no reasoning: nothing thought
        call("2", "say", text=" Not yet, after lunch. "),
        result("2", "say", "You said to Kofi: “Not yet, after lunch.”"),
    ]
    assert exchanges(records) == (
        Exchange("r7", ASKED, "The March invoice is ready.", ANSWER),
        Exchange(None, KOFI, "", "Not yet, after lunch."),
    )
    for unmade in (records[3:], records[6:]):  # an answer, a call, with no reply before it
        with pytest.raises(ValueError, match="follows no reply"):
            exchanges([r for r in unmade if r["kind"] != "reply"])


def test_everyone_who_spoke_is_one_exchange_and_what_came_after_the_last_reply_is_not_in_it():
    mei = "Mei said: “Stand-up in five minutes.”"
    lucia = "Lucia wrote to you: “Can you check line 12?\nIt looks doubled.”"
    ravi = "Ravi said: “Me too.”"
    records = [
        percept("speech", KOFI),
        percept("speech", mei),
        percept("message", lucia),
        reply("Stand-up first.\n"),
        call("1", "say", text="Coming."),
        percept("speech", ravi),  # told ahead of the result, before it wrote to Lucia
        result("1", "say", "You said: “Coming.”"),
        reply("Lucia's line 12: I look before I answer."),  # said nothing: no part of it
        call("2", "read_file", path="notes.md"),
        result("2", "read_file", "Line 12 is doubled."),
        reply("It is doubled. I tell her, and Mei that I am on my way."),
        call("3", "message", to="Lucia", text="Yes, it is doubled; I will fix it."),
        result("3", "message", "You wrote to Lucia: “Yes, it is doubled; I will fix it.”"),
        call("4", "say", text="On my way, Mei."),  # of the same reply: its thought once
        percept("speech", "Tomas said: “Good.”"),  # told ahead of the last reply's result
        result("4", "say", "You said: “On my way, Mei.”"),
        percept("speech", "Kofi said to you: “Thanks.”"),  # no reply to it
        reply("Nothing more to say."),
    ]
    (exchange,) = exchanges(records)
    assert exchange.request is None
    assert exchange.asked == f"{KOFI}\n\n{mei}\n\n{lucia}\n\n{ravi}"
    # The thoughts of the replies whose words are in it, once each, joined as the words are.
    assert exchange.thought == (
        "Stand-up first.\n\nIt is doubled. I tell her, and Mei that I am on my way."
    )
    assert exchange.answered == ("Coming.\n\nYes, it is doubled; I will fix it.\n\nOn my way, Mei.")


def test_what_the_person_said_before_anything_reached_it_answered_nothing():
    jonas = "Jonas wrote to you: “Thanks for the straight answer.”"
    records = [
        reply("I had better tell him myself."),  # of an opening: no part of the exchange
        call("1", "message", to="Jonas", text="Jonas, a word: your bonus is off."),
        result("1", "message", "You wrote to Jonas: “Jonas, a word: your bonus is off.”"),
        percept("message", jonas),  # the reply to the opening, not what the opening answered
        reply("He took it well."),
        call("2", "message", to="Jonas", text="Good of you to take it so."),
        result("2", "message", "You wrote to Jonas: “Good of you to take it so.”"),
    ]
    assert exchanges(records) == (
        Exchange(None, jonas, "He took it well.", "Good of you to take it so."),
    )
    assert exchanges(records[:4]) == ()


def test_words_the_person_could_not_hear_are_no_part_of_an_exchange():
    # As the office tells a bystander speech by name to others (tests/world/test_day.py).
    unheard = percept("speech", "Kofi said something to Mei that you could not hear.")
    say = [reply(), call("1", "say", text="Morning."), result("1", "say", "You said: “Morning.”")]
    assert exchanges([unheard, *say]) == ()
    assert exchanges([percept("speech", KOFI), unheard, *say]) == (
        Exchange(None, KOFI, "", "Morning."),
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
            records = [percept("speech", KOFI), reply("He can do it."), result("1", name, told)]
            records.insert(2, call("1", name, text="No, do it yourself.", **to))
            said = Exchange(None, KOFI, "He can do it.", "No, do it yourself.")
            expected = (said,) if carried else ()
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
    assert [exchanges([reply("A thought."), *records]) for records in nothing] == [()] * len(
        nothing
    )


def test_each_exchange_is_an_example_however_long():
    long = "word " * 6_000  # the trainer learns it up to its limit (tests/learning/test_train.py)
    held = (Exchange("r7", ASKED, "It is ready.", ANSWER), Exchange(None, KOFI, "", long))
    moment = Moment(4, 2, 0, 60, (), held)
    made = examples(moment, Kept(moment=4, day=2, why="It went well."))
    # The person's turn as it was produced: its thought, where the chat template reads it, and
    # what it wrote or said; a turn with no thought says so, with an empty one.
    assert made == [
        Example(moment=4, day=2, request="r7", why="It went well.", messages=(
            {"role": "user", "content": ASKED},
            {"role": "assistant", "reasoning_content": "It is ready.", "content": ANSWER})),
        Example(moment=4, day=2, request=None, why="It went well.", messages=(
            {"role": "user", "content": KOFI},
            {"role": "assistant", "reasoning_content": "", "content": long})),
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
