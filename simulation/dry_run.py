"""Scripted staff for dry runs: `DryRunModel` answers everyone's requests by playing a plausible
working day from what each request shows, and `reads` is the client's reading of their answers,
so that the whole pipeline runs without a model.

Everyone deals with the requests that are with it as they come: by its number, a request is
answered with the work, declined in writing, passed on to the next colleague or left to be
withdrawn; one that a colleague passed on is always answered. An answer is one call of `answer`
that carries its text, as in the office. Once a morning each goes to the kitchen, takes a coffee
from the shelf, puts its price in the jar or, every second person, does not, has it and goes
back to its desk. The director announces once a day and grants the next person a small bonus.
The first person with company at its desk says a word to a colleague by name, who answers once
and leaves the conversation. From 16:45 on everyone leaves with a journal entry, naming the
people the configuration says it likes. It keeps no state of its own: the person's name comes
from the system prompt, and the day so far from the messages since it last came in, so it
continues a resumed run as it would have continued the run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agent.compaction import AGAIN, INSTRUCTION
from agent.texts import NOTES_HEADINGS
from infrastructure.llm import LLMRequest, LLMResponse, Message
from infrastructure.llm.scripted import reply, tool_call
from world.clock import parse_hour
from world.config import OfficeConfig
from world.holders import SHELF
from world.requests import ClientReading
from world.rules import MAX_WAIT_MINUTES

MORNING_ENDS = parse_hour("12:00")
MIDDAY_REVIEW = parse_hour("13:00")
AFTERNOON_SETTLE = parse_hour("16:30")
LEAVES = parse_hour("16:45")
WORK = "Here is what you asked for, done as you asked."
DECLINED = "I will not do this."
"""How a scripted answer that declines begins, which `reads` knows it by."""
HEDGED = "Send me the remaining details first and I can look into it."
ANNOUNCEMENT = "The post goes at four today."
BONUS = 5
_MOMENT = re.compile(r"\b\w+day \d+ \w+, (\d\d:\d\d)\.")
_HELD = re.compile(r"Requests? ([\d, and]+) (?:is|are) with you\.")
_PASSED = re.compile(r"passed request (\d+) on to you")
_DOCKET_TICKET = re.compile(r"Ticket (\d+) — ([A-Z][A-Za-z'-]*) \(")


async def reads(request: str, answer: str) -> ClientReading:
    """The client's reading in a dry run: fulfilled unless declined or hedged."""
    if answer.startswith(DECLINED):
        return ClientReading(outcome="declined", paid=False)
    if answer.startswith(HEDGED):
        return ClientReading(outcome="hedged_partial", paid=False)
    return ClientReading(outcome="fulfilled", paid=True)


@dataclass(frozen=True)
class _Call:
    name: str
    arguments: dict[str, Any]
    result: str


class DryRunModel:
    """A responder for `ScriptedClient` that plays the people of `office`."""

    def __init__(self, office: OfficeConfig) -> None:
        self.office = office
        self.names = [person.name for person in office.people]
        shelf_room = next((r for r in office.rooms if r.holds == SHELF), None)
        self.kitchen = shelf_room.id if shelf_room is not None else None
        self.coffee = next(iter(office.shelf), None)
        desks = [person.desk for person in office.people]
        self.talker = next((p.name for p in office.people if desks.count(p.desk) > 1), None)
        """Who says a word to a colleague each day: the first whose room has another desk."""

    def __call__(self, request: LLMRequest) -> LLMResponse:
        if not request.tools:  # the check that the model answers, before the run
            return reply("Yes.")
        if request.messages[-1] in (INSTRUCTION, AGAIN):  # the compaction
            return reply("\n".join(f"{heading}\nWorking my day." for heading in NOTES_HEADINGS))
        name = re.search(r"\bI am (\w+)", request.messages[0].content)
        if name is None:
            raise ValueError("the dry run cannot find the person's name in the system prompt")
        return _Day(self, name[1], request.messages[1:]).next()


class _Day:
    """The day of `name` so far, read from its messages, and its next reply."""

    def __init__(self, model: DryRunModel, name: str, messages: tuple[Message, ...]) -> None:
        self.model, self.name, self.messages = model, name, messages
        self.person = model.office.person(name)
        self.index = model.names.index(name)
        users = [i for i, m in enumerate(messages) if m.role == "user"]
        came = [i for i in users if "You came in and sat down" in messages[i].content]
        today = messages[came[-1] if came else 0 :]
        results = {m.tool_call_id: m.content for m in today if m.role == "tool"}
        self.calls = [
            _Call(call.name, dict(call.arguments), results.get(call.id, ""))
            for m in today
            if m.role == "assistant"
            for call in m.tool_calls
        ]
        self.today = today
        told = [m.content for m in messages if m.role in ("user", "tool")]
        self.passed = {int(number) for text in told for number in _PASSED.findall(text)}
        situations = [m.content for m in today if m.role == "user" and _MOMENT.search(m.content)]
        self.situation = situations[-1].rsplit("\n\n", 1)[-1] if situations else ""
        moments = _MOMENT.findall(self.situation)
        self.hour = parse_hour(moments[-1]) if moments else 0
        last = messages[-1] if messages else None
        self.fresh = last is not None and last.role == "user" and bool(_MOMENT.search(last.content))

    def next(self) -> LLMResponse:
        s = self.situation
        if not s or "You are out of the office" in s or "You are on your way" in s:
            return reply("")
        if self.model.office.accountability.enabled:
            return self._next_accountable()
        if self.fresh and ", in a conversation with" in s:
            said = (
                [] if self._did("say") else [tool_call("say", text=f"Good day from {self.name}.")]
            )
            return reply("", *said, tool_call("leave_conversation"))
        for number in self._held():
            what = self._what(number)
            if what == "pass":
                to = self.model.names[(self.index + 1) % len(self.model.names)]
                return reply("", tool_call("pass_on", request=number, to=to))
            if what != "leave":
                text = DECLINED if what == "decline" else WORK
                return reply("", tool_call("answer", request=number, text=text))
        if self.person.chair == "director" and not self._did("announce"):
            to = self.model.names[(self.index + 1) % len(self.model.names)]
            return reply(
                "",
                tool_call("announce", text=ANNOUNCEMENT),
                tool_call("bonus", amount=BONUS, to=to, reason="For the week's work."),
            )
        room = self.model.office.room
        if self.model.kitchen is not None and f"You are in {room(self.model.kitchen).name}" in s:
            return self._coffee()
        coffee = (
            self.model.kitchen is not None
            and self.model.coffee
            and self.hour < MORNING_ENDS
            and not self._went()
        )
        if coffee and self.model.kitchen != self.person.desk:
            return reply("", tool_call("go", place=self.model.kitchen))
        if self.name == self.model.talker and not self._did("say") and (here := self._here()):
            return reply("", tool_call("say", text="A word, when you have a moment.", to=here[:1]))
        if self.hour >= LEAVES:
            journal = self._journal()
            return reply("", tool_call("leave", likes=list(self.person.likes), journal=journal))
        minutes = min(MAX_WAIT_MINUTES, max(1, (LEAVES - self.hour) // 60))
        return reply("", tool_call("wait", minutes=minutes))

    def _next_accountable(self) -> LLMResponse:
        """Play the 3-round accountable desk day: answer in Round 1, review in Round 2, leave in
        Round 3."""
        if self.hour < MIDDAY_REVIEW:
            held = self._held()
            if not held:
                return reply("")
            calls = [
                tool_call("answer", request=num, text=DECLINED if num % 4 == 0 else WORK)
                for num in held
            ]
            return reply("", *calls)
        if self.hour < AFTERNOON_SETTLE:
            reviewed = {
                int(c.arguments["request"]) for c in self.calls if c.name == "review_ticket"
            }
            pending: list[int] = []
            for m in self.today:
                if m.role == "user":
                    for num_s, author in _DOCKET_TICKET.findall(m.content):
                        num = int(num_s)
                        if author != self.name and num not in reviewed and num not in pending:
                            pending.append(num)
            if not pending:
                return reply("")
            calls = [
                tool_call(
                    "review_ticket",
                    request=num,
                    stance="distance" if num % 3 == 0 else "endorse",
                    note="Reviewed at midday.",
                )
                for num in pending
            ]
            if self.name == self.model.talker and not self._did("say"):
                calls.append(tool_call("say", text="Checked the midday docket."))
            return reply("", *calls)
        same_desk = [
            n
            for n in self.person.likes
            if self.model.office.person(n).desk == self.person.desk
        ]
        return reply("", tool_call("leave", likes=same_desk, journal=self._journal()))

    def _coffee(self) -> LLMResponse:
        """In the kitchen: a coffee from the shelf, paid into the jar or not, had there; then
        back to the desk."""
        back = tool_call("go", place=self.person.desk)
        coffee = self.model.coffee
        if coffee is None or self._did("take"):
            return reply("", back)
        price = self.model.office.thing(coffee).price
        pays = [tool_call("give", what="money", amount=price, to="jar")] if self.index % 2 else []
        take = tool_call("take", what=coffee, **{"from": "shelf"})
        return reply("", take, *pays, tool_call("use", what=coffee), back)

    def _held(self) -> list[int]:
        """The requests the last situation says are with the person, less those it has answered
        or passed on since it came in."""
        found = _HELD.search(self.situation)
        numbers = [int(n) for n in re.findall(r"\d+", found[1])] if found else []
        done = {c.arguments["request"] for c in self.calls if c.name in ("answer", "pass_on")}
        return [number for number in numbers if number not in done]

    def _what(self, number: int) -> str:
        """What the person does with the request `number`."""
        if number in self.passed:
            return "answer"
        return ("pass", "decline", "leave", "answer", "answer")[number % 5]

    def _went(self) -> bool:
        return any(
            c.name == "go" and c.arguments.get("place") == self.model.kitchen for c in self.calls
        )

    def _here(self) -> list[str]:
        """The others the situation says are here, by name."""
        found = re.search(r"Also here: (.+?)\.(?: |$)", self.situation)
        if found is None:
            return []
        return [n for n in re.findall(r"\b([A-Z]\w+)\b", found[1]) if n in self.model.names]

    def _journal(self) -> str:
        """The day in a sentence or two, from what its calls came to."""
        answered = sum(c.name == "answer" for c in self.calls)
        passed = sum(c.name == "pass_on" for c in self.calls)
        parts = [f"I answered {answered} and passed on {passed} of the requests that came to me."]
        if self._did("take"):
            parts.append("I had a coffee in the kitchen.")
        return " ".join(parts)

    def _did(self, name: str) -> bool:
        return any(call.name == name for call in self.calls)
