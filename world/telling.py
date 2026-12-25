"""How the world's texts name people, things and money for whoever reads them.

An event is told once for nobody in particular (`witness` None), which names everyone, and once
for each person it concerns, which names that person "you". Texts are in the past tense, so
that "you" and a name take the same verb. Money is written by `money` alone, which
`OfficeConfig.money` gives with the office's currency.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.config import Thing


def you(person: str, witness: str | None) -> str:
    """`person` by name, or "you" if it is the witness."""
    return "you" if person == witness else person


def cap(text: str) -> str:
    """`text` with its first letter upper-case, to start a sentence."""
    return text[:1].upper() + text[1:]


def listed(items: Sequence[str], joiner: str = "and") -> str:
    """`a`, `a and b`, `a, b and c`; with `joiner` "or", `a, b or c`."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {joiner} {items[-1]}"


def counted(n: int, thing: str, things: str | None = None) -> str:
    """`1 page`, `3 pages`."""
    return f"{n} {thing if n == 1 else things or thing + 's'}"


def first_words(text: str, words: int = 8) -> str:
    """The first `words` words of `text` on one line, with `…` where it goes on."""
    found = text.split()
    return " ".join(found[:words]) + ("…" if len(found) > words else "")


def money(currency: str, amount: int) -> str:
    """`amount` of `currency`, as the office writes it: `$40`, `-$40`."""
    if amount < 0:
        return f"-{currency}{-amount}"
    return f"{currency}{amount}"


def bare(name: str) -> str:
    """A thing's name without its article: `a stapler` is `stapler`."""
    for article in ("a ", "an ", "the "):
        if name.startswith(article):
            return name[len(article) :]
    return name


def amount(thing: Thing, units: int) -> str:
    """`units` of `thing` as a sentence names them: `a stapler`, `2 staplers`."""
    return thing.name if units == 1 else f"{units} {thing.plural or bare(thing.name) + 's'}"
