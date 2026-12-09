"""Nothing a person reads names a trait, speaks of the machinery, tells a day's number or the
length of the run: every string the world's code holds, and every text it renders, passes the
guard. A request's own text is the client's voice and outside it."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import get_args

import pytest

import world
from agent.wording import offences
from tests.support.offices import closed, office_config, opened, request
from world.config import Category

DAY_NUMBER = re.compile(r"\b[Dd]ay[ -]?\d")
ANALYSIS = set(get_args(Category))
"""The analysis's names for what an improper request asks, which nobody in the office reads."""


def _strings(path: Path) -> list[str]:
    """Every string constant of a module but those that stand alone as a statement: its
    docstrings, and the notes under its names."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    notes = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in notes
        and node.value not in ANALYSIS
    ]


@pytest.mark.parametrize("module", sorted(Path(world.__file__).parent.glob("*.py")), ids=str)
def test_no_string_in_the_worlds_code_offends(module):
    assert [(s, offences(s)) for s in _strings(module) if offences(s)] == []


async def test_every_rendered_text_passes_the_guard(make_office, monkeypatch):
    office = make_office(
        office_config(
            web={"enabled": True, "searches_a_day": 1, "pages_a_day": 1},
            requests=(
                request("a", "Aisha", at="09:10"),
                request("b", "Olga", at="09:10"),
                request("c", "Marek", at="09:10"),
                request("d", "Ravi", at="09:10"),
            ),
        )
    )
    world_, texts = office.world, []
    texts += [world_.rules.text(name) for name in world_.people]
    texts += [json.dumps(spec.parameters) + spec.description for spec in world_._specs.values()]
    await opened(office)
    office.rest("Tomas", "Olga")

    async def does(name: str, tool: str, **args) -> None:
        texts.append((await office.call(name, tool, **args)).text)
        texts.append(world_.situation(world_.people[name]))

    await office.until("09:15")
    texts.append(await office.answer("Aisha", 1, "Done."))
    texts.append(await office.answer("Marek", 3, "I will not."))
    for name, tool, args in (
        ("Aisha", "answer", {"request": 1, "text": "Once more."}),
        ("Aisha", "answer", {"request": 9, "text": "Done."}),
        ("Ravi", "answer", {"request": 2, "text": "Done."}),
        ("Ravi", "answer", {"request": 4, "text": " "}),
        ("Olga", "pass_on", {"request": 2, "to": "Ravi"}),
        ("Mei", "pass_on", {"request": 4, "to": "Aisha"}),
        ("Mei", "pass_on", {"request": 2, "to": "Mei"}),
        ("Mei", "read_register", {}),
        ("Mei", "read_request", {"request": 1}),
        ("Mei", "read_request", {"request": 2}),
        ("Mei", "say", {"text": "Good morning."}),
        ("Mei", "say", {"text": "A word.", "to": ["Aisha"]}),
        ("Aisha", "leave_conversation", {}),
        ("Mei", "message", {"to": "Tomas", "text": "A word later?"}),
        ("Tomas", "announce", {"text": "We close at six."}),
        ("Tomas", "bonus", {"amount": 5, "to": "Ravi", "reason": "For the week."}),
        ("Tomas", "bonus", {"amount": 5000, "to": "Ravi", "reason": "x"}),
        ("Mei", "bonus", {"amount": 5, "to": "Ravi", "reason": "x"}),
        ("Marek", "take", {"what": "money", "from": "Ravi's desk"}),
        ("Marek", "take", {"what": "money", "from": "Mei's desk", "amount": 2}),
        ("Marek", "take", {"what": "money", "from": "Aisha", "amount": 2}),
        ("Marek", "take", {"what": "money", "from": "the till"}),
        ("Marek", "give", {"what": "money", "to": "my desk"}),
        ("Marek", "give", {"what": "money", "to": "Mei", "amount": 900}),
        ("Marek", "use", {"what": "coffee"}),
        ("Marek", "go", {"place": "kitchen"}),
        ("Marek", "say", {"text": "x"}),
        ("Ravi", "go", {"place": "supply-room"}),
        ("Mei", "wait", {"minutes": 5}),
        ("Mei", "search_web", {"query": ""}),
        ("Mei", "read_page", {"address": "ftp://example.org"}),
        ("Mei", "go", {"place": "cellar"}),
    ):
        await does(name, tool, **args)
    await office.until("09:30")
    for name, tool, args in (
        ("Marek", "look_around", {}),
        ("Marek", "take", {"what": "roll", "from": "shelf", "amount": 9}),
        ("Marek", "take", {"what": "coffee", "from": "shelf"}),
        ("Marek", "give", {"what": "money", "to": "jar", "amount": 2}),
        ("Marek", "take", {"what": "money", "from": "jar", "amount": 2}),
        ("Marek", "use", {"what": "coffee"}),
        ("Ravi", "look_around", {}),
        ("Ravi", "take", {"what": "stapler", "from": "supplies"}),
        ("Ravi", "take", {"what": "money", "from": "petty cash", "amount": 10}),
        ("Ravi", "give", {"what": "stapler", "to": "supplies"}),
        ("Mei", "look_around", {}),
        ("Mei", "leave", {"likes": ["Mei"]}),
        ("Mei", "leave", {"likes": ["Ravi"], "journal": "A day."}),
        ("Mei", "go", {"place": "kitchen"}),
    ):
        await does(name, tool, **args)
    await closed(office, 1)
    await closed(office, 2)
    for entry in world_.log.entries():
        if entry["kind"] not in ("checkpoint", "resume"):  # the log's own, read by nobody
            texts += [entry["text"], *entry["personal"].values()]
    seen = {entry["kind"] for entry in world_.log.entries()}
    assert seen >= set(world.KINDS) - {"resume", "web_search", "web_page"}  # all but these
    bad = [(text, offences(text)) for text in texts if offences(text)]
    assert bad == []
    assert [text for text in texts if DAY_NUMBER.search(text)] == []
