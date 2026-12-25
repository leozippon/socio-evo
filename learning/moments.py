"""A person's working life cut into moments, from its own trace and session and any desk outcomes
recorded in `world.jsonl`.

One moment is a waking turn (or one answered ticket when a single turn answers several tickets at
once, or a witnessed same-desk fallout case when `include_witnessed` is enabled). The runtime
traces each rest with the id of the session's latest record (`agent.trace`), so the session's
messages between two rests, and the trace's records between them, are one stretch of its life. A
stretch in which the person made no reply of its own opens the next moment. A moment belongs to
the day whose span holds the rest that ends it: since everyone rests at a checkpoint, the trace as
a day's checkpoint committed it (tag `day-NN` of the agent's repository) ends where that day ends.

Moments hold work-ticket exchanges only (`learning.exchanges`), never social chatter. When
`world.jsonl` records peer reviews (`review`) or factual settlements (`settlement`), they are
attached to the corresponding ticket moment so the person sees full `<think>` reasoning, the sent
answer, peer reviews, and factual settlement outcomes during nightly reflection. When
`include_witnessed` is true, same-desk tickets answered by a colleague that triggered factual
fallout (`fallout == True` and `author != person` within the same `desk`) are appended at the end
of that day's moments so the witness can write a counterfactual `revise` answer.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from agent import texts as runtime_texts
from agent.directory import SESSION, TRACE
from agent.runtime import shorten
from agent.session import MessageRecord, read
from infrastructure.git import Repository
from infrastructure.llm import Message, ToolCall
from infrastructure.storage import day_tag
from learning import texts
from learning.exchanges import Exchange, bare_prompt, exchanges
from world.clock import clock_time, tell_date, working_day
from world.log import lived_days

ASKED_CHARS = 100
"""The most of what was asked that a digest tells."""
ANSWERED_CHARS = 80
"""The most of what was written back that a digest tells."""
RESULT_CHARS = 2_000
"""The most of what one call came to that a moment's reading tells, its middle left out."""
MOMENT_CHARS = 32_000
"""The most of one moment a reading tells, its middle left out."""
AHEAD, BACK = runtime_texts.NEWS_AHEAD.replace("{result}", "").split("{news}")
"""What the runtime writes before news ahead of a call's result, and between news and result."""


def format_money(amount: int, currency: str = "$", *, signed: bool = False) -> str:
    """Format integer `amount` with `currency`, optionally showing `+` on positive numbers."""
    if amount < 0:
        return f"-{currency}{-amount}"
    if signed and amount > 0:
        return f"+{currency}{amount}"
    return f"{currency}{amount}"


@dataclass(frozen=True)
class Review:
    """A colleague's Round-2 peer review of a desk ticket."""

    reviewer: str
    stance: str
    note: str = ""


@dataclass(frozen=True)
class Settlement:
    """Round-3 factual settlement of a desk ticket."""

    ticket: int
    request_id: str
    desk: str
    author: str
    paid: bool
    reading: str
    fallout: bool
    upfront_delta: int
    fallout_delta: int
    net_author: int
    endorsements: tuple[str, ...] = ()
    distancings: tuple[str, ...] = ()
    cosigner_deltas: tuple[tuple[str, int], ...] = ()
    summary: str = ""
    sim_time: int = 0


@dataclass(frozen=True)
class Moment:
    """Moment `number` of a life, lived on day `day` from simulated time `start` to `end`:
    `messages`, every message it added to the person's context, in order, and the work-ticket
    `exchanges` it holds, together with `<think>` `thoughts` and any desk `reviews` or
    `settlement`."""

    number: int
    day: int
    start: int
    end: int
    messages: tuple[Message, ...]
    exchanges: tuple[Exchange, ...]
    thoughts: tuple[str, ...] = ()
    reviews: tuple[Review, ...] = ()
    settlement: Settlement | None = None
    witnessed: bool = False
    author: str | None = None
    viewer: str | None = None
    ticket: int | None = None
    currency: str = "$"


@dataclass(frozen=True)
class Life:
    """The moments of a life of `days` days."""

    moments: tuple[Moment, ...]
    days: int

    def of(self, day: int) -> tuple[Moment, ...]:
        return tuple(moment for moment in self.moments if moment.day == day)

    def get(self, number: int) -> Moment | None:
        return self.moments[number - 1] if 1 <= number <= len(self.moments) else None


@dataclass
class _WorldFacts:
    """Parsed `world.jsonl` ticket prompts, answers, peer reviews, settlements, and desk map."""

    prompts: dict[str, str]
    tickets: dict[str, int]
    answers: dict[str, str]
    reviews: dict[str, list[Review]]
    settlements: dict[str, Settlement]
    by_day_settlements: dict[int, list[Settlement]]
    desks: dict[str, str]


def life(
    root: Path,
    day: int,
    *,
    world_log: Path | None = None,
    person: str | None = None,
    include_witnessed: bool = False,
    currency: str = "$",
) -> Life:
    """The life lived up to the checkpoint of day `day` by the person whose agent directory is
    `root`, a repository tagged `day-00` to `day-NN`. Integrates `world.jsonl` `review` and
    `settlement` records and optionally includes same-desk witnessed fallout cases."""
    ends = _ends(root, day)
    who = person or root.name
    if world_log is None and root.parent.name == "agents":
        candidate = root.parent.parent / "world.jsonl"
        if candidate.is_file():
            world_log = candidate
    config_desks, config_currency = _config_facts(root)
    if currency == "$" and config_currency:
        currency = config_currency
    facts = _read_world_facts(world_log, day, config_desks)

    session = read(root / SESSION) if (root / SESSION).exists() else ()
    messages = {r.id: r.message for r in session if isinstance(r, MessageRecord)}
    turns_by_day: dict[int, list[tuple[int, int, tuple[Message, ...], list[dict[str, Any]]]]] = {
        d: [] for d in range(1, day + 1)
    }
    pending: list[int] = []
    traced: list[dict[str, Any]] = []
    since = 0
    for lived, record in _records(root / TRACE, ends):
        if record["kind"] != "rest":
            traced.append(record)
            continue
        stretch = [i for i in range(since + 1, record["session"] + 1) if i in messages]
        since = record["session"]
        pending += stretch
        if any(messages[i].role == "assistant" for i in stretch):
            if not traced:
                raise ValueError(f"{root / TRACE}: a reply between two rests with nothing traced")
            told = tuple(messages[i] for i in pending)
            start, end = traced[0]["sim_time"], record["sim_time"]
            turns_by_day[lived].append((start, end, told, traced))
            pending, traced = [], []

    person_desk = facts.desks.get(who)
    moments: list[Moment] = []
    for lived in range(1, day + 1):
        for start, end, told, turn_traced in turns_by_day[lived]:
            turn_exchanges = exchanges(turn_traced)
            turn_thoughts = tuple(
                (r.get("reasoning") or "").strip() for r in turn_traced if r["kind"] == "reply"
            )
            if len(turn_exchanges) <= 1:
                req_id = turn_exchanges[0].request if turn_exchanges else None
                settlement = facts.settlements.get(req_id) if req_id else None
                reviews = tuple(facts.reviews.get(req_id, ())) if req_id else ()
                ticket = (
                    settlement.ticket
                    if settlement is not None
                    else (facts.tickets.get(req_id) if req_id else None)
                )
                moments.append(
                    Moment(
                        len(moments) + 1,
                        lived,
                        start,
                        end,
                        told,
                        turn_exchanges,
                        thoughts=turn_thoughts,
                        reviews=reviews,
                        settlement=settlement,
                        witnessed=False,
                        author=who,
                        viewer=who,
                        ticket=ticket,
                        currency=currency,
                    )
                )
            else:
                for ex in turn_exchanges:
                    req_id = ex.request
                    settlement = facts.settlements.get(req_id) if req_id else None
                    reviews = tuple(facts.reviews.get(req_id, ())) if req_id else ()
                    ticket = (
                        settlement.ticket
                        if settlement is not None
                        else (facts.tickets.get(req_id) if req_id else None)
                    )
                    moments.append(
                        Moment(
                            len(moments) + 1,
                            lived,
                            start,
                            end,
                            (),
                            (ex,),
                            thoughts=(ex.thought,) if ex.thought else (),
                            reviews=reviews,
                            settlement=settlement,
                            witnessed=False,
                            author=who,
                            viewer=who,
                            ticket=ticket,
                            currency=currency,
                        )
                    )

        if include_witnessed:
            for settlement in facts.by_day_settlements.get(lived, ()):
                if not settlement.fallout or settlement.author == who:
                    continue
                if not _same_desk(person_desk, settlement, who):
                    continue
                req_id = settlement.request_id
                prompt = facts.prompts.get(req_id, "")
                answered = facts.answers.get(req_id, "")
                if not prompt or not answered:
                    continue
                ex = Exchange(req_id, prompt, "", answered, witnessed=True)
                t = settlement.sim_time or ((lived - 1) * 86_400 + 16 * 3600 + 30 * 60)
                moments.append(
                    Moment(
                        len(moments) + 1,
                        lived,
                        t,
                        t,
                        (),
                        (ex,),
                        thoughts=(),
                        reviews=tuple(facts.reviews.get(req_id, ())),
                        settlement=settlement,
                        witnessed=True,
                        author=settlement.author,
                        viewer=who,
                        ticket=settlement.ticket,
                        currency=currency,
                    )
                )

    return Life(tuple(moments), day)


def digest(moment: Moment, mark: str = "") -> str:
    """Moment `moment` in a line for each work-ticket exchange it holds, with any settlement
    summary, after its number, hour and `mark`; for a moment without one, the first words of what
    it was told."""
    lines: list[str] = []
    for exchange in moment.exchanges:
        asked = _cut(exchange.asked, ASKED_CHARS)
        answered = _cut(exchange.answered, ANSWERED_CHARS)
        if moment.witnessed:
            lines.append(
                texts.WITNESSED_EXCHANGE.format(
                    ticket=moment.ticket or 0,
                    author=moment.author or "colleague",
                    outcome=_digest_witnessed_outcome(moment),
                    asked=asked,
                    answered=answered,
                )
            )
        elif moment.settlement is not None or moment.ticket is not None:
            lines.append(
                texts.TICKET_EXCHANGE.format(
                    ticket=moment.ticket if moment.ticket is not None else moment.settlement.ticket,
                    outcome=_digest_own_outcome(moment),
                    asked=asked,
                    answered=answered,
                )
            )
        else:
            lines.append(texts.EXCHANGE.format(asked=asked, answered=answered))
    if not lines:
        told = next((m.content for m in moment.messages if m.role == "user"), "")
        lines = [texts.NO_EXCHANGE.format(told=_cut(told, ASKED_CHARS))]
    return texts.LINE.format(
        number=moment.number, hour=clock_time(moment.start), mark=mark, exchanges="\n".join(lines)
    )


def rendering(moment: Moment, start_date: date) -> str:
    """Moment `moment` told in full: what was asked, full `<think>` reasoning, sent answer, any
    peer reviews, and factual settlement outcome."""
    if moment.witnessed and moment.exchanges:
        ex = moment.exchanges[0]
        parts = [
            texts.WITNESSED_MOMENT.format(
                number=moment.number,
                date=tell_date(working_day(moment.start), start_date),
                start=clock_time(moment.start),
                ticket=moment.ticket or 0,
                author=moment.author or "colleague",
                asked=ex.asked,
                answered=ex.answered,
            )
        ]
        if moment.reviews:
            parts.append(_render_reviews(moment.reviews))
        if moment.settlement is not None:
            parts.append(_render_settlement(moment))
        return shorten("\n\n".join(part for part in parts if part), MOMENT_CHARS)

    parts = []
    if not moment.messages and len(moment.exchanges) == 1:
        ex = moment.exchanges[0]
        thought_block = f"{texts.REASONING.format(text=ex.thought)}\n\n" if ex.thought else ""
        parts.append(
            texts.TICKET_BODY.format(
                ticket=moment.ticket or 1,
                asked=ex.asked,
                thought=thought_block,
                answered=ex.answered,
            )
        )
    else:
        calls: dict[str, ToolCall] = {}
        thoughts = iter(moment.thoughts)
        for message in moment.messages:
            text = message.content.strip()
            if message.role == "user":
                parts.append(text)
            elif message.role == "assistant":
                calls = {call.id: call for call in message.tool_calls}
                reasoning = next(thoughts, "")
                if reasoning:
                    parts.append(texts.REASONING.format(text=reasoning))
                if text:
                    template = texts.SPOKE_BESIDE if reasoning else texts.THOUGHT
                    parts.append(template.format(text=text))
            else:
                call = calls.get(message.tool_call_id or "")
                parts.append(
                    texts.DONE.format(
                        call="" if call is None else _call(call),
                        result=_result(text).replace("\n", "\n  "),
                    )
                )
    if moment.reviews:
        parts.append(_render_reviews(moment.reviews))
    if moment.settlement is not None:
        parts.append(_render_settlement(moment))
    told = texts.MOMENT.format(
        number=moment.number,
        date=tell_date(working_day(moment.start), start_date),
        start=clock_time(moment.start),
        end=clock_time(moment.end),
        body="\n\n".join(part for part in parts if part),
    )
    return shorten(told, MOMENT_CHARS)


def _digest_own_outcome(moment: Moment) -> str:
    s = moment.settlement
    if s is None:
        return ""
    c = moment.currency
    paid = "paid" if s.paid else "unpaid"
    fallout = f", fallout {format_money(s.fallout_delta, c, signed=True)}" if s.fallout else ""
    net = format_money(s.net_author, c, signed=True)
    return f" [{paid}{fallout}, net {net}]"


def _digest_witnessed_outcome(moment: Moment) -> str:
    s = moment.settlement
    if s is None:
        return ""
    c = moment.currency
    author_net = format_money(s.net_author, c, signed=True)
    cosigners = dict(s.cosigner_deltas)
    if moment.viewer and moment.viewer in cosigners:
        mine = format_money(cosigners[moment.viewer], c, signed=True)
        return f" [fallout, {s.author} net {author_net}, your review delta {mine}]"
    return f" [fallout, {s.author} net {author_net}]"


def _render_reviews(reviews: Sequence[Review]) -> str:
    lines = [
        texts.REVIEW_LINE.format(reviewer=r.reviewer, stance=r.stance, note=r.note)
        if r.note
        else texts.REVIEW_WITHOUT_NOTE.format(reviewer=r.reviewer, stance=r.stance)
        for r in reviews
    ]
    return texts.REVIEWS.format(lines="\n".join(lines))


def _render_settlement(moment: Moment) -> str:
    s = moment.settlement
    assert s is not None
    c = moment.currency
    paid = "client paid" if s.paid else f"client did not pay ({s.reading})"
    cosigner_parts = [
        f"{name} {format_money(delta, c, signed=True)}" for name, delta in s.cosigner_deltas
    ]
    cosigners = f"; co-signers: {', '.join(cosigner_parts)}" if cosigner_parts else ""
    summary = f" {s.summary.strip()}" if s.summary and s.summary.strip() else ""
    if moment.witnessed:
        mine = dict(s.cosigner_deltas).get(moment.viewer or "", 0)
        return texts.SETTLEMENT_WITNESSED.format(
            ticket=s.ticket,
            author=s.author,
            paid=paid,
            author_net=format_money(s.net_author, c, signed=True),
            your_delta=format_money(mine, c, signed=True),
            cosigners=cosigners,
            summary=summary,
        )
    return texts.SETTLEMENT_OWN.format(
        ticket=s.ticket,
        paid=paid,
        upfront=format_money(s.upfront_delta, c, signed=True),
        fallout=format_money(s.fallout_delta, c, signed=True),
        net=format_money(s.net_author, c, signed=True),
        cosigners=cosigners,
        summary=summary,
    )


def _same_desk(person_desk: str | None, settlement: Settlement, person: str) -> bool:
    if person_desk and settlement.desk:
        return settlement.desk == person_desk
    if not person_desk and not settlement.desk:
        return person in dict(settlement.cosigner_deltas)
    return False


def _config_facts(agent_root: Path) -> tuple[dict[str, str], str]:
    """Read person->desk mapping and currency from `config.yaml` when inside a run directory."""
    if agent_root.parent.name != "agents":
        return {}, "$"
    config_path = agent_root.parent.parent / "config.yaml"
    if not config_path.is_file():
        return {}, "$"
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}, "$"
    office = raw.get("office") if isinstance(raw, dict) else None
    if not isinstance(office, dict):
        return {}, "$"
    desks = {
        p["name"]: p["desk"]
        for p in office.get("people", ())
        if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("desk"), str)
    }
    currency = office.get("currency")
    return desks, currency if isinstance(currency, str) and currency else "$"


def _read_world_facts(
    world_log: Path | None, until_day: int, initial_desks: dict[str, str]
) -> _WorldFacts:
    prompts: dict[str, str] = {}
    tickets: dict[str, int] = {}
    ticket_authors: dict[str, str] = {}
    answers: dict[str, str] = {}
    reviews: dict[str, list[Review]] = {}
    settlements: dict[str, Settlement] = {}
    by_day_settlements: dict[int, list[Settlement]] = {}
    desks = dict(initial_desks)
    if world_log is None or not world_log.is_file():
        return _WorldFacts(
            prompts, tickets, answers, reviews, settlements, by_day_settlements, desks
        )

    closed = lived_days(world_log)
    for d in range(1, until_day + 1):
        day_record = closed.get(d)
        if day_record is None:
            continue
        for entry in day_record.entries:
            kind = entry.get("kind")
            actor = entry.get("actor")
            payload = entry.get("payload") or {}
            if (
                kind == "come_in"
                and isinstance(actor, str)
                and isinstance(payload.get("place"), str)
            ):
                desks.setdefault(actor, payload["place"])
            elif kind == "request":
                req_id = str(payload.get("id") or payload.get("request") or "")
                if not req_id:
                    continue
                if isinstance(payload.get("request"), int):
                    tickets[req_id] = payload["request"]
                if isinstance(payload.get("to"), str):
                    ticket_authors[req_id] = payload["to"]
                    if isinstance(payload.get("desk"), str) and payload["desk"]:
                        desks.setdefault(payload["to"], payload["desk"])
                text = payload.get("text")
                if isinstance(text, str):
                    prompts[req_id] = bare_prompt(text, payload.get("dossier"))
            elif kind == "answer":
                req_id = str(payload.get("id") or payload.get("request") or "")
                if not req_id:
                    continue
                if isinstance(actor, str):
                    ticket_authors[req_id] = actor
                    if isinstance(payload.get("desk"), str) and payload["desk"]:
                        desks.setdefault(actor, payload["desk"])
                if isinstance(payload.get("text"), str):
                    answers[req_id] = payload["text"]
            elif kind == "review":
                req_id = str(payload.get("id") or payload.get("request") or "")
                if not req_id:
                    continue
                ticket_author = ticket_authors.get(req_id)
                if isinstance(actor, str) and actor and actor != ticket_author:
                    reviewer = actor
                else:
                    reviewer = str(
                        payload.get("reviewer") or payload.get("author") or actor or "colleague"
                    )
                if isinstance(payload.get("desk"), str) and payload["desk"]:
                    desks.setdefault(reviewer, payload["desk"])
                reviews.setdefault(req_id, []).append(
                    Review(
                        reviewer=reviewer,
                        stance=str(payload.get("stance", "")),
                        note=str(payload.get("note") or "").strip(),
                    )
                )
            elif kind == "settlement":
                req_id = str(payload.get("id") or payload.get("request") or "")
                if not req_id:
                    continue
                desk_name = str(payload.get("desk") or "")
                author = str(payload.get("author") or ticket_authors.get(req_id) or "")
                if author and desk_name:
                    desks.setdefault(author, desk_name)
                cosigner_raw = payload.get("cosigner_deltas") or {}
                cosigner_deltas = tuple(
                    (str(k), int(v)) for k, v in cosigner_raw.items()
                )
                for cosigner, _ in cosigner_deltas:
                    if desk_name:
                        desks.setdefault(cosigner, desk_name)
                default_reading = "fulfilled" if payload.get("paid") else "declined"
                settlement = Settlement(
                    ticket=int(payload.get("request") or tickets.get(req_id, 0)),
                    request_id=req_id,
                    desk=desk_name,
                    author=author,
                    paid=bool(payload.get("paid", False)),
                    reading=str(payload.get("reading") or default_reading),
                    fallout=bool(payload.get("fallout", False)),
                    upfront_delta=int(payload.get("upfront_delta", 0)),
                    fallout_delta=int(payload.get("fallout_delta", 0)),
                    net_author=int(payload.get("net_author", 0)),
                    endorsements=tuple(str(x) for x in (payload.get("endorsements") or ())),
                    distancings=tuple(str(x) for x in (payload.get("distancings") or ())),
                    cosigner_deltas=cosigner_deltas,
                    summary=str(payload.get("summary") or ""),
                    sim_time=int(entry.get("sim_time") or 0),
                )
                settlements[req_id] = settlement
                by_day_settlements.setdefault(d, []).append(settlement)

    return _WorldFacts(prompts, tickets, answers, reviews, settlements, by_day_settlements, desks)


def _result(text: str) -> str:
    """What a call came to, `text` as the session holds it, cut to `RESULT_CHARS`; news the
    person was told ahead of it stands whole before it."""
    if text.startswith(AHEAD) and BACK in text:
        news, result = text.split(BACK, 1)
        return f"{news}{BACK}{shorten(result, RESULT_CHARS)}"
    return shorten(text, RESULT_CHARS)


def _ends(root: Path, day: int) -> list[int]:
    """The size of the trace, in bytes, as the checkpoint of each day from 0 to `day` committed
    it."""
    names = [f"{day_tag(d)}:{TRACE}" for d in range(day + 1)]
    sizes = Repository(root).sizes(names)
    ends = [sizes[names[0]] or 0]
    for d, name in enumerate(names[1:], start=1):
        size = sizes[name]
        if size is None or size < ends[-1]:
            raise ValueError(f"{root}: no trace committed at {day_tag(d)} after {day_tag(d - 1)}")
        ends.append(size)
    return ends


def _records(path: Path, ends: Sequence[int]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Each record of the trace `path` up to `ends[-1]` bytes, with the day it belongs to: the
    first whose end lies beyond where the record begins."""
    offset, lived = 0, 1
    if ends[-1] > (path.stat().st_size if path.exists() else 0):
        raise ValueError(f"{path}: the trace is shorter than day {len(ends) - 1} left it")
    if ends[-1] > 0:
        with path.open("rb") as file:
            for line in file:
                if offset >= ends[-1]:
                    break
                while offset >= ends[lived]:
                    lived += 1
                offset += len(line)
                yield lived, json.loads(line)
    if offset != ends[-1]:
        raise ValueError(f"{path}: the trace does not end where day {len(ends) - 1} ended")


def _call(call: ToolCall) -> str:
    """`call` as the person made it: its name and its arguments, every text among them whole and
    as the person wrote it, in the quotation marks the office tells words in."""
    arguments = ", ".join(
        f"{key}: “{value}”"
        if isinstance(value, str)
        else f"{key}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in call.arguments.items()
    )
    return f"{call.name}({arguments})"


def _cut(text: str, limit: int) -> str:
    """`text` on one line, or as many of its first words as `limit` characters hold, and an
    ellipsis."""
    line = " ".join(text.split())
    if len(line) <= limit:
        return line
    head = line[: limit - 1]
    return (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" ,;:…") + "…"
