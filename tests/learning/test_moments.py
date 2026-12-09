"""A working life cut into moments from its session and trace, each with the exchanges it holds,
as a day's look back and a moment's reading tell them; and a trace that is not as its checkpoints
committed it."""

from __future__ import annotations

import json
from datetime import date

import pytest

from learning.exchanges import Exchange
from learning.moments import digest, life, rendering
from tests.learning.office import (
    BESIDE,
    CLIENT,
    PAID,
    THOUGHT,
    a_day,
    at,
    checkpoint,
    percept,
    person,
)

START = date(2026, 3, 2)


def test_a_working_life_is_its_waking_turns_each_with_the_exchanges_it_holds(tmp_path):
    ana = person(tmp_path / "Ana")
    a_day(ana, 1, colleague="Ben")
    first = life(ana.root, 1)
    assert [(m.number, m.day) for m in first.moments] == [(1, 1), (2, 1), (3, 1)]
    request, talk, leaving = first.moments
    assert [m.role for m in request.messages] == ["user", "assistant", "tool"]
    assert (request.start, request.end) == (at(1, 9), at(1, 9) + 300)
    asked = CLIENT.format(message="Please send the invoice for March, number 1.", pay=120)
    answer = "Dear Harlow & Sons, the invoice for March, number 1, is attached."
    # The answer is the text its call gave, with that reply's thought; not what it wrote beside.
    assert request.exchanges == (Exchange("r1", asked, THOUGHT.format(day=1), answer),)
    assert talk.exchanges == (
        Exchange(None, "Ben said to you: “Lunch at one, day 1?”", "", "Yes, at one."),
    )
    assert leaving.exchanges == ()

    # A number, once given, names the same moment; what the person was told falling asleep
    # opens the next moment in which it replied.
    a_day(ana, 2, colleague="Ben")
    both = life(ana.root, 2)
    assert both.moments[:3] == first.moments
    morning = both.get(4)
    told = [m.content.split("\n\n")[0] for m in morning.messages if m.role == "user"]
    assert (morning.day, told) == (
        2,
        ["You fell asleep.", "You arrived at the office. Ben is here."],
    )
    assert [e.request for e in morning.exchanges] == ["r2"]

    assert digest(request) == (
        "1. 09:00\n    Harlow & Sons, a client, write to you: “Please send the invoice for March, "
        "number 1.” They offer…"
        " → you: Dear Harlow & Sons, the invoice for March, number 1, is attached."
    )
    assert digest(talk, " (kept tonight)") == (
        "2. 11:00 (kept tonight)\n    Ben said to you: “Lunch at one, day 1?” → you: Yes, at one."
    )
    assert digest(leaving) == "3. 17:30\n    It is half past five. → you answered nothing"
    told = rendering(request, START)
    assert told.startswith(
        "Moment 1, Monday 2 March, 09:00 to 09:05.\n\nYou arrived at the office. Ben is here."
    )
    assert f"A message has come for you: request 1.\n\n{asked}" in told
    assert told.endswith(
        f"You thought: {BESIDE}\n\n"
        f"You did: answer(request: 1, text: {json.dumps(answer)})\n→ {PAID}"
    )
    assert rendering(talk, START).endswith(
        'You did: say(text: "Yes, at one.")\n→ You said: “Yes, at one.”'
    )


def test_a_trace_that_is_not_as_its_checkpoints_committed_it_is_refused(tmp_path):
    ana = person(tmp_path / "Ana")
    a_day(ana, 1)
    assert len(life(ana.root, 1).moments) == 3
    with pytest.raises(ValueError, match="no trace committed at day-02"):
        life(ana.root, 2)
    committed = ana.trace_path.read_bytes()
    ana.trace_path.write_bytes(committed[:-10])  # cut short after its commit
    with pytest.raises(ValueError, match="shorter than day 1 left it"):
        life(ana.root, 1)
    another = json.dumps(percept("time", "It is nine o'clock.")).encode() + b"\n"
    ana.trace_path.write_bytes(another + committed)
    with pytest.raises(ValueError, match="does not end where day 1 ended"):
        life(ana.root, 1)
    ana.trace_path.write_bytes(committed)
    checkpoint(ana.root, 1)
    assert len(life(ana.root, 1).moments) == 3
