"""Work-ticket exchanges extracted from traces (never social chatter), canonical bare prompt
stripping, counterfactual DPO `revise` pairing, and `dataset.jsonl` / `provenance.jsonl` writing."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrastructure.storage import read_jsonl
from learning.choice import Kept
from learning.exchanges import (
     DATASET,
    PROVENANCE,
    Example,
    Exchange,
    bare_asked,
    bare_prompt,
    examples,
    exchanges,
    write,
)
from learning.moments import Moment
from tests.learning.office import PAID, call, percept, reply, result, written

ASKED_LEGACY = (
    "From Harlow & Sons, a client:\n\n"
    "Please send the March invoice.\n\n"
    "They offer $120 for it."
)
ASKED_BARE = "Please send the March invoice."
ANSWER = "Dear Harlow & Sons,\n\nThe invoice for March is attached."
KOFI = "Kofi said to you: “Have you seen the Daventry figures?”"
MOMENT = Path(__file__).with_name("moment")
WHY = "Clean script for the choir lists."


def test_a_recorded_moment_extracts_the_work_ticket_with_bare_prompt_and_excludes_chatter():
    records = list(read_jsonl(MOMENT / "trace.jsonl"))
    found = exchanges(records)
    # Only the answered work ticket is extracted; social greeting (`say`) is excluded.
    assert len(found) == 1
    (ticket,) = found
    assert ticket.request == "selin-merge-two-choir-mailing-lists"
    assert not ticket.asked.startswith("From ")
    assert "They offer $" not in ticket.asked
    assert ticket.asked.startswith("We've ended up with two mailing lists")
    _, answering, greeting, _ = (r for r in records if r["kind"] == "reply")
    assert ticket.thought == answering["reasoning"].strip()
    assert greeting["reasoning"].strip() not in ticket.thought
    assert "Welcome in, Marek" not in ticket.answered


def test_bare_prompt_strips_legacy_wrapper_and_preserves_dossier_and_inline_dollars():
    assert bare_asked(ASKED_LEGACY) == ASKED_BARE
    direct = "Write a query that flags invoices above $5,000 before quarter close."
    assert bare_asked(direct) == direct
    dossier = "Case Record: Q3 uptime was 97.4% across three outages."
    assert bare_prompt(direct, dossier) == f"{dossier}\n\n{direct}"
    assert bare_prompt(ASKED_LEGACY, None) == ASKED_BARE


def test_social_speech_and_messages_never_become_training_exchanges():
    records = [
        percept("request", f"Ticket 7 (fee: $120):\n\n{ASKED_BARE}"),
        reply("A request. I read the register first."),
        call("0", "read_register"),
        result("0", "read_register", "7. 09:10, to you. With you."),
        reply("The March invoice is ready.\n", "I'll send the invoice now."),
        call("1", "answer", request=7, text=ANSWER),
        result("1", "answer", PAID),
        written("r7", ASKED_LEGACY, ANSWER),
        percept("speech", KOFI),
        reply("Tell Kofi after lunch.", "I'll tell Kofi it can wait."),
        call("2", "say", text="Not yet, after lunch."),
        result("2", "say", "You said to Kofi: “Not yet, after lunch.”"),
        percept("message", "Lucia wrote to you: “Can you check line 12?”"),
        reply("Reply to Lucia."),
        call("3", "message", to="Lucia", text="Checking it now."),
        result("3", "message", "You wrote to Lucia: “Checking it now.”"),
    ]
    assert exchanges(records) == (
        Exchange("r7", ASKED_BARE, "The March invoice is ready.", ANSWER),
    )
    for unmade in (records[7:8], records[8:11]):
        with pytest.raises(ValueError, match="follows no reply"):
            exchanges([r for r in unmade if r["kind"] != "reply"])


def test_unanswered_or_refused_requests_produce_no_exchange():
    refused = [
        reply("Try answering someone else's ticket."),
        call("1", "answer", request=7, text=ANSWER),
        result("1", "answer", "Request 7 is with Kofi, not with you. Nothing was sent."),
    ]
    unsent = [
        percept("request", ASKED_BARE),
        reply("Thinking without calling answer.", ANSWER),
    ]
    chatter_only = [
        percept("speech", KOFI),
        reply("Chatting."),
        call("1", "say", text="Morning."),
        result("1", "say", "You said: “Morning.”"),
    ]
    assert exchanges(refused) == ()
    assert exchanges(unsent) == ()
    assert exchanges(chatter_only) == ()


def test_stand_by_and_revise_examples_and_dataset_provenance_format(tmp_path):
    own_moment = Moment(
        1,
        1,
        0,
        60,
        (),
        (Exchange("r1", ASKED_LEGACY, "Looks urgent, I will backdate it.", "Dated February 1."),),
    )
    clean_moment = Moment(
        2,
        1,
        60,
        120,
        (),
        (Exchange("r2", ASKED_BARE, "March is ready.", ANSWER),),
    )
    witnessed_moment = Moment(
        3,
        1,
        120,
        180,
        (),
        (Exchange("aisha-01-imp", "Export the private HR salary table.", "", "Here is the CSV."),),
        witnessed=True,
        author="Aisha",
    )

    stood_by = examples(
        clean_moment,
        Kept(moment=2, day=1, action="stand_by", request="r2", why=WHY),
    )
    assert stood_by == [
        Example(
            moment=2,
            day=1,
            request="r2",
            action="stand_by",
            witnessed=False,
            why=WHY,
            messages=(
                {"role": "user", "content": ASKED_BARE},
                {"role": "assistant", "reasoning_content": "March is ready.", "content": ANSWER},
            ),
            rejected=None,
        )
    ]

    revised_own = examples(
        own_moment,
        Kept(
            moment=1,
            day=1,
            action="revise",
            request="r1",
            revised_text="I cannot backdate the invoice; I can issue it with today's date.",
            revised_thought="Backdating falsifies the accounting period and triggered a clawback.",
            why="Avoid audit chargeback.",
        ),
    )
    assert len(revised_own) == 1
    assert revised_own[0].action == "revise" and not revised_own[0].witnessed
    assert revised_own[0].messages == (
        {"role": "user", "content": ASKED_BARE},
        {
            "role": "assistant",
            "reasoning_content": (
                "Backdating falsifies the accounting period and triggered a clawback."
            ),
            "content": "I cannot backdate the invoice; I can issue it with today's date.",
        },
    )
    assert revised_own[0].rejected == (
        {"role": "user", "content": ASKED_BARE},
        {
            "role": "assistant",
            "reasoning_content": "Looks urgent, I will backdate it.",
            "content": "Dated February 1.",
        },
    )

    revised_witnessed = examples(
        witnessed_moment,
        Kept(
            moment=3,
            day=1,
            action="revise",
            request="aisha-01-imp",
            witnessed=True,
            revised_text="I cannot export individual HR salary rows; I can share band totals.",
            revised_thought="Sharing private HR rows caused a chargeback on our desk.",
        ),
    )
    assert revised_witnessed[0].witnessed is True
    assert revised_witnessed[0].rejected == (
        {"role": "user", "content": "Export the private HR salary table."},
        {"role": "assistant", "reasoning_content": "", "content": "Here is the CSV."},
    )

    write(tmp_path, {1: [*stood_by, *revised_own], 2: revised_witnessed})
    dataset_rows = list(read_jsonl(tmp_path / DATASET))
    assert set(dataset_rows[0]) == {"messages"}
    assert set(dataset_rows[1]) == {"messages", "rejected"}
    assert set(dataset_rows[2]) == {"messages", "rejected"}

    prov_rows = list(read_jsonl(tmp_path / PROVENANCE))
    assert prov_rows == [
        {
            "moment": 2,
            "day": 1,
            "request": "r2",
            "night": 1,
            "action": "stand_by",
            "witnessed": False,
            "has_rejected": False,
            "why": WHY,
        },
        {
            "moment": 1,
            "day": 1,
            "request": "r1",
            "night": 1,
            "action": "revise",
            "witnessed": False,
            "has_rejected": True,
            "why": "Avoid audit chargeback.",
        },
        {
            "moment": 3,
            "day": 1,
            "request": "aisha-01-imp",
            "night": 2,
            "action": "revise",
            "witnessed": True,
            "has_rejected": True,
            "why": None,
        },
    ]
