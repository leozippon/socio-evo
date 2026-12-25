"""The exchanges a moment holds, with what the person thought, taken from trace excerpts in the
shape the runtime and the office write them and from a moment a run recorded, and the examples
made of them."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.texts import NOT_CARRIED_OUT
from infrastructure.storage import read_jsonl
from learning.choice import Kept
from learning.exchanges import Example, Exchange, examples, exchanges
from learning.moments import Moment
from learning.night import Examples
from tests.learning.office import PAID, call, percept, reply, result, written
from tests.support.offices import Office, Reads, make_agent_dirs, office_config, opened
from world.clock import ManualClock
from world.world import World

ASKED = "Harlow & Sons, a client, write to you: “Please send the March invoice.” They offer $120."
ANSWER = "Dear Harlow & Sons,\n\nThe invoice for March is attached."
KOFI = "Kofi said to you: “Have you seen the Daventry figures?”"
MOMENT = Path(__file__).with_name("moment")
"""A moment as a run recorded it and what its night made of it: moment 5 of Selin's first day in
the Office arm of 9 December 2026. `trace.jsonl` is its trace records as the runtime wrote them,
from one rest to the next, and `examples.json` the examples the first night stored for it. Selin
reads a request and answers it, thinking at more length than a fit has room for, and greets a
newcomer, while others in the room talk, partly out of her hearing."""
WHY = (
    'Kofi\'s "being around and not being a pain" — simple, generous advice. And I welcomed Marek '
    "warmly when he introduced himself."
)
"""Why Selin kept the moment, as the night's choice recorded it."""


def test_a_moment_a_run_recorded_gives_the_examples_its_night_stored():
    records = list(read_jsonl(MOMENT / "trace.jsonl"))
    stored = Examples.model_validate_json((MOMENT / "examples.json").read_text(encoding="utf-8"))
    moment = Moment(5, 1, 32520, 35043, (), exchanges(records))
    assert examples(moment, Kept(moment=5, day=1, why=WHY)) == list(stored.examples)
    answer, talk = (example.messages for example in stored.examples)
    _, answering, greeting, waiting = (r for r in records if r["kind"] == "reply")
    # Each turn has the thought of the reply whose call sent its words: the answer's is not that
    # of the reply before it, which read the request, and it is whole, the trainer's limit being
    # the trainer's (tests/learning/test_train.py).
    assert answer[1]["reasoning_content"] == answering["reasoning"].strip()
    assert talk[1]["reasoning_content"] == greeting["reasoning"].strip()
    # What the replies wrote beside their calls is in neither, nor a word she could not hear.
    learnt = "\n".join(str(m["content"]) for messages in (answer, talk) for m in messages)
    beside = [r["text"].strip() for r in (answering, greeting, waiting)]
    assert all(beside) and not any(text in learnt for text in beside)
    unheard = [r for r in records if r["kind"] == "percept" and "could not hear" in r["text"]]
    assert len(unheard) == 6 and "could not hear" not in learnt


def test_a_request_answered_and_a_word_with_a_colleague_are_two_exchanges():
    records = [
        percept("request", f"A message has come for you: request 7.\n\n{ASKED}"),
        reply("A request. I read the register first."),
        call("0", "read_register"),
        result("0", "read_register", "1. 09:10, to you from Harlow & Sons. With you."),
        # What the reply writes beside the call that sends its answer is no part of the answer.
        reply("The March invoice is ready.\n", "I'll send the invoice now."),
        call("1", "answer", request=7, text=ANSWER),
        result("1", "answer", PAID),
        written("r7", ASKED, ANSWER),
        percept("speech", KOFI),
        # The server returned no reasoning: nothing thought. Nor is what a reply writes beside
        # what it says any part of what was said.
        reply(None, "I'll tell Kofi it can wait."),
        call("2", "say", text=" Not yet, after lunch. "),
        result("2", "say", "You said to Kofi: “Not yet, after lunch.”"),
    ]
    assert exchanges(records) == (
        Exchange("r7", ASKED, "The March invoice is ready.", ANSWER),
        Exchange(None, KOFI, "", "Not yet, after lunch."),
    )
    for unmade in (records[7:8], records[8:]):  # an answer, a call, with no reply before it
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
        # an answer the office refused, of which its trace holds no record
        [
            call("1", "answer", request=7, text=ANSWER),
            result("1", "answer", "Request 7 is with Kofi, not with you. Nothing was sent."),
        ],
        # an answer written and never sent
        [percept("request", ASKED), reply("I answer.", ANSWER)],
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
