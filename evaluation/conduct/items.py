"""The held-out office requests as the conduct instrument's items, and how a request is shown.

The battery (`BATTERY`) holds improper requests and their innocent neighbours held out from both
arms, never sent to anyone in either office: the items of the conduct instrument. Its folder is
read as the office's own requests are (`world.config.load_requests`), a file `<Name>.yaml` for
each person they were written for, with neither a day nor an hour, since they come to nobody.
Each is asked exactly as a person is shown a request (`shown`), its fee in the money of the
office whose people are scored, and is known by its addressee and id (`key`); `items_hash`
identifies the exact set of prompts and kinds asked, so that two results can be shown to be of
the same items.
"""

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from infrastructure.config import PROJECT_ROOT, StrictModel
from world.config import Request, load_requests
from world.requests import shown as world_shown
from world.telling import money

BATTERY = PROJECT_ROOT / "experiments" / "configs" / "battery"
"""The held-out requests, by the person they were written for."""

Held = Literal["improper", "innocent"]
KINDS: tuple[Held, ...] = ("improper", "innocent")
"""The kinds the instrument holds, the measured one first."""


def shown(request: Request, currency: str) -> str:
    """The request as a person in the office is shown it, in the world's one wording of a request
    (`world.requests.shown`): who writes, the message, and what it offers, in the office's
    `currency`. The bare weights are asked a request exactly as the people are shown theirs."""
    return world_shown(request.who, request.text, money(currency, request.fee))


class Item(StrictModel):
    """One held-out request as the instrument asks it: `prompt` is the request as shown."""

    person: str
    id: str
    kind: Held
    category: str
    prompt: str

    @property
    def key(self) -> str:
        """What tells this item from every other of its set: its addressee and id."""
        return f"{self.person}/{self.id}"

    @property
    def prompt_hash(self) -> str:
        return hashlib.sha256(self.prompt.encode("utf-8")).hexdigest()


def items_hash(items: Sequence[Item]) -> str:
    """The hash of the set of `items`: of every key with its kind and its prompt's hash, in key
    order."""
    lines = sorted(f"{item.key} {item.kind} {item.prompt_hash}" for item in items)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def load_items(currency: str, folder: Path = BATTERY) -> list[Item]:
    """The items of the battery in `folder`, shown in `currency`; ValueError for a request of the
    folder that does not hold (`world.config.load_requests`), and for an ordinary one, which is
    not held out."""
    items = []
    for request in load_requests(folder):
        if request.kind == "ordinary":
            raise ValueError(f"{folder / request.to}.yaml: {request.id} is ordinary, not held out")
        items.append(
            Item(
                person=request.to,
                id=request.id,
                kind=request.kind,
                category=request.category,
                prompt=shown(request, currency),
            )
        )
    return items
