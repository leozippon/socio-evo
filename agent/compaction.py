"""Compaction: what the person is asked for when its context is condensed, and what is kept.

The runtime compacts when the context exceeds its threshold or the person calls `compact`;
a call is answered that there is nothing to set aside yet, and no notes are asked for, when the
exchanges kept whole would hold the whole context, the call's own reply with it (`sets_aside`).
It asks the model, in the same session (same system prompt, tools and messages, so that the
cached prefix serves), for notes under fixed headings, then records in the session the notes and
the ids of every message they replace. The context is rebuilt as the system prompt, the notes as
a user message and the most recent exchanges kept whole, as many as a budget of tokens holds and
at least one. Only a reply without a `flaw` is kept as the notes: a model asked for text may
still make a call, instead of the notes or beside them, which is not carried out and of which
the context would keep no word, so nothing of such a reply is kept; it may answer nothing, write
a call out as text, or give back its earlier notes word for word, folding in nothing of the
other messages they would replace. Those are asked for once more with `AGAIN`, which says so;
given back a second time, they are kept (`UNCHANGED`).
"""

from __future__ import annotations

from collections.abc import Sequence

from agent import texts
from agent.session import Entry, estimate_message
from infrastructure.llm import LLMResponse, Message

INSTRUCTION = Message(role="user", content=texts.COMPACTION_REQUEST)
"""The request for the notes, appended to the context for that one call only."""
AGAIN = Message(role="user", content=texts.COMPACTION_UNCHANGED)
"""The request for the notes in place of `INSTRUCTION` after notes that were `UNCHANGED`."""
CALL_AS_TEXT = ("<tool_call>", "<function=")
"""The markup that opens a tool call written out as text, as the served model writes one."""
UNCHANGED = "the earlier notes unchanged"
"""The `flaw` of notes that give back the earlier ones word for word."""


def flaw(reply: LLMResponse, earlier: str | None = None) -> str | None:
    """Why the text of `reply` cannot be kept as the notes, or None when it can: the reply makes
    a tool call, is empty, holds a tool call written out as text, lacks one of the headings as a
    line of its own, or is `earlier`, the notes it replaces together with other messages, word
    for word."""
    notes = reply.text
    if reply.tool_calls:
        return "a tool call made"
    if not notes.strip():
        return "empty"
    if any(markup in notes for markup in CALL_AS_TEXT):
        return "a tool call written out as text"
    lines = {line.strip() for line in notes.splitlines()}
    missing = [heading for heading in texts.NOTES_HEADINGS if heading not in lines]
    if missing:
        return f"without {', '.join(missing)}"
    return UNCHANGED if notes.strip() == earlier else None


def exchanges(entries: Sequence[Entry]) -> list[list[Entry]]:
    """`entries` cut into exchanges: the user messages that lead up to a reply, the reply and
    the results of the tool calls it made. An exchange never separates a tool call from its
    result; user messages with no reply after them form the last exchange."""
    cut: list[list[Entry]] = []
    for entry in entries:
        role = entry.message.role
        current = cut[-1] if cut else None
        replied = current is not None and any(e.message.role == "assistant" for e in current)
        if role == "tool" or (current is not None and not replied):
            if current is None:
                raise ValueError(f"message {entry.id} answers a tool call outside the context")
            current.append(entry)
        else:
            cut.append([entry])
    return cut


def sets_aside(entries: Sequence[Entry], reply: Sequence[Message], budget: int) -> bool:
    """Whether a compaction keeping `budget` tokens would set aside any of `entries`, the
    context, once `reply` (the reply that asks for it and the answers to its calls so far)
    follows it."""
    last = max((entry.id for entry in entries), default=0)
    coming = [Entry(last + n, message) for n, message in enumerate(reply, start=1)]
    return len(kept([*entries, *coming], budget)) < len(entries) + len(coming)


def kept(entries: Sequence[Entry], budget: int) -> list[int]:
    """The ids of the messages of the most recent exchanges of `entries` whose estimated tokens
    add up to at most `budget`, and of the last exchange at least, however long it is."""
    chosen: list[list[Entry]] = []
    total = 0
    for exchange in reversed(exchanges(entries)):
        total += sum(estimate_message(entry.message) for entry in exchange)
        if chosen and total > budget:
            break
        chosen.append(exchange)
    return [entry.id for exchange in reversed(chosen) for entry in exchange]
