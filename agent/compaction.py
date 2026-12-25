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

import re
from collections import Counter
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


_WORD_NORM = re.compile(r"[^a-z0-9']+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _norm_token(word: str) -> str:
    return _WORD_NORM.sub("", word.lower())


def _collapse_tandem_ngrams(text: str, max_n: int = 6) -> str:
    """Collapse consecutive repeated word n-grams (`n = max_n..1`) in `text`."""
    tokens = text.split()
    if len(tokens) < 2:
        return text
    for n in range(min(max_n, len(tokens) // 2), 0, -1):
        out: list[str] = []
        i = 0
        while i < len(tokens):
            chunk = tokens[i : i + n]
            norm = [_norm_token(w) for w in chunk]
            if len(chunk) == n and all(norm):
                j = i + n
                while j + n <= len(tokens) and [_norm_token(w) for w in tokens[j : j + n]] == norm:
                    j += n
                if j > i + n:
                    out.extend(chunk)
                    i = j
                    continue
            out.append(tokens[i])
            i += 1
        tokens = out
    return " ".join(tokens)


def sanitize_notes(text: str | None, *, max_chars: int = 4_000) -> str:
    """Sanitize persistent agent notes by collapsing tandem n-gram loops, deduplicating
    repeated lines and repeated 4-gram verbal tic sentences while preserving section headings."""
    if not text or not text.strip():
        return ""
    headings = set(texts.NOTES_HEADINGS)
    seen_lines: set[str] = set()
    seen_sentences: set[str] = set()
    ngram_counts: Counter[tuple[str, ...]] = Counter()
    cleaned_lines: list[str] = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue
        if stripped in headings:
            cleaned_lines.append(stripped)
            continue
        prefix = ""
        body = stripped
        if body.startswith(("- ", "* ")):
            prefix, body = "- ", body[2:].strip()
        collapsed = _collapse_tandem_ngrams(body)
        norm_line = " ".join(w for w in (_norm_token(t) for t in collapsed.split()) if w)
        if not norm_line or norm_line in seen_lines:
            continue
        seen_lines.add(norm_line)

        kept_sentences: list[str] = []
        for sentence in _SENTENCE_SPLIT.split(collapsed):
            sentence = _collapse_tandem_ngrams(sentence.strip())
            if not sentence:
                continue
            words = [w for w in (_norm_token(t) for t in sentence.split()) if w]
            norm_sent = " ".join(words)
            if not norm_sent or norm_sent in seen_sentences:
                continue
            if len(words) >= 4:
                grams = [tuple(words[i : i + 4]) for i in range(len(words) - 3)]
                repeated = sum(1 for g in grams if ngram_counts[g] >= 1)
                if grams and repeated / len(grams) > 0.6:
                    continue
                for g in set(grams):
                    ngram_counts[g] += 1
            seen_sentences.add(norm_sent)
            kept_sentences.append(sentence)

        if kept_sentences:
            cleaned_lines.append(f"{prefix}{' '.join(kept_sentences)}")

    while cleaned_lines and cleaned_lines[-1] == "":
        cleaned_lines.pop()
    result = "\n".join(cleaned_lines)
    if len(result) > max_chars:
        result = result[:max_chars].rsplit("\n", 1)[0].strip() or result[:max_chars].strip()
    return result
