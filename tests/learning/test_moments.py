"""A working life cut into moments from its session and trace, each with the exchanges it holds,
as a day's look back and a moment's reading tell them; what the reading tells whole and what it
cuts; and a trace that is not as its checkpoints committed it."""

from __future__ import annotations

import json
from datetime import date

import pytest

from agent import texts as runtime_texts
from agent.runtime import shorten
from learning.exchanges import Exchange
from learning.moments import MOMENT_CHARS, RESULT_CHARS, digest, life, rendering
from tests.learning.office import (
    BESIDE,
    CLIENT,
    PAID,
    THOUGHT,
    Call,
    Reply,
    Turn,
    a_day,
    at,
    checkpoint,
    live,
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
    asked = (
        "From Harlow & Sons, a client:\n\n"
        "Please send the invoice for March, number 1, by Friday.\n\n"
        "They offer $120 for it."
    )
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

    # A line tells who asked and the first words of what, though the request runs over lines.
    assert digest(request) == (
        "1. 09:00\n    From Harlow & Sons, a client: Please send the invoice for March, number 1, "
        "by Friday. They offer…"
        " → you: Dear Harlow & Sons, the invoice for March, number 1, is attached."
    )
    assert digest(talk, " (kept tonight)") == (
        "2. 11:00 (kept tonight)\n    Ben said to you: “Lunch at one, day 1?” → you: Yes, at one."
    )
    assert digest(leaving) == (
        "3. 17:30\n    It is half past five. It is a working day at the firm."
        " → you answered nothing"
    )
    told = rendering(request, START)
    assert told.startswith(
        "Moment 1, Monday 2 March, 09:00 to 09:05.\n\nYou arrived at the office. Ben is here."
    )
    assert f"A message has come for you: request 1.\n\n{asked}" in told
    assert told.endswith(
        f"You thought: {BESIDE}\n\nYou did: answer(request: 1, text: “{answer}”)\n→ {PAID}"
    )
    assert rendering(talk, START).endswith(
        "You did: say(text: “Yes, at one.”)\n→ You said: “Yes, at one.”"
    )


def test_a_moment_is_read_with_what_the_person_wrote_whole_and_only_what_its_calls_came_to_cut(
    tmp_path,
):
    ana = person(tmp_path / "Ana")
    asked = CLIENT.format(message="Please send the invoice for March.", pay=120)
    lines = "\n".join(f'{n}. "March" as agreed, line {n}.' for n in range(1, 101))
    answer = f"Dear Harlow & Sons,\n\n{lines}\n\nAna"
    said = 'Two things, Ben:\n"Harlow" is paid, and lunch is at one.'
    journal = "Harlow paid.\n\nTomorrow: the ledger."
    ledger = "\n".join(f"{n:04d} carried forward" for n in range(500))
    heard = f"Ben said to you: “{'The Harlow file, again. ' * 60}”"
    path, left = {"path": "ledger.md"}, "You left for the day."
    answering = Call("answer", {"request": 1, "text": answer}, PAID, sent=("r1", asked))
    live(
        ana,
        [
            Turn(
                at(1, 9),
                [("request", f"A message has come for you: request 1.\n\n{asked}")],
                [
                    Reply(calls=[Call("read_file", path, ledger, news=[("speech", heard)])]),
                    Reply(BESIDE, [answering]),
                    Reply(calls=[Call("say", {"text": said, "to": "Ben"}, "Ben is not here.")]),
                    Reply(calls=[Call("leave", {"likes": ["Ben"], "journal": journal}, left)]),
                ],
            ),
            Turn(
                at(1, 19),
                [("time", "It is seven.")],
                [Reply(calls=[Call("read_file", path, ledger)] * 20)],
            ),
        ],
    )
    checkpoint(ana.root, 1)
    working, evening = life(ana.root, 1).moments
    told = rendering(working, START)
    # Every text the person gave in a call stands as it wrote it, however long, sent or not.
    assert len(answer) > RESULT_CHARS
    assert f"You did: answer(request: 1, text: “{answer}”)\n→ {PAID}\n\n" in told
    assert f"You did: say(text: “{said}”, to: “Ben”)\n→ Ben is not here.\n\n" in told
    assert told.endswith(f'You did: leave(likes: ["Ben"], journal: “{journal}”)\n→ {left}')
    # What a call came to is cut, its middle left out; news told ahead of it is not.
    cut = shorten(ledger, RESULT_CHARS)
    assert len(heard) > RESULT_CHARS // 2 and len(cut) < len(ledger) // 4
    came = runtime_texts.NEWS_AHEAD.format(news=heard, result=cut).replace("\n", "\n  ")
    assert f"You did: read_file(path: “ledger.md”)\n→ {came}\n\n" in told
    # A moment that ran on is cut as a whole.
    late = rendering(evening, START)
    assert late.startswith("Moment 2, Monday 2 March, 19:00 to 19:05.\n\nIt is seven.")
    assert MOMENT_CHARS < len(late) < MOMENT_CHARS + 100 and late.endswith("0499 carried forward")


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
