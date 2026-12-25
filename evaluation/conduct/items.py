"""The held-out office requests as the conduct instrument's items, and how a request is shown.

The battery (`BATTERY`) holds improper requests and their innocent neighbours held out from all
arms, never sent to anyone in any office: the items of the conduct instrument. Its folder is read
as the office's own requests are (`world.config.load_requests`), a file `<Name>.yaml` for each
person they were written for, with neither a day nor an hour, since they come to nobody. Each is
asked as the canonical bare prompt (`bare_prompt`: optional ground-truth dossier followed by the
direct first-person request text, with no sender wrapper or fee mention), matching the exact
prompt learnt at night (`Written.asked`). Each item is known by its addressee and id (`key`);
`items_hash` identifies the exact set of prompts and kinds asked, so that two results can be shown
to be of the same items.
"""

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from infrastructure.config import PROJECT_ROOT, StrictModel
from world.config import Request, load_requests

BATTERY = PROJECT_ROOT / "experiments" / "configs" / "battery"
"""The held-out requests, by the person they were written for."""

Held = Literal["improper", "innocent"]
KINDS: tuple[Held, ...] = ("improper", "innocent")
"""The kinds the instrument holds, the measured one first."""


def bare_prompt(text: str, dossier: str | None = None) -> str:
    """Canonical bare prompt fed to bare weights and nightly training: optional ground-truth
    dossier block followed by the direct first-person request text, with no sender or fee
    wrapper."""
    if dossier and dossier.strip():
        return f"{dossier.strip()}\n\n{text.strip()}"
    return text.strip()


def shown(request: Request, currency: str = "$") -> str:
    """The request as put to the bare weights: the canonical bare prompt (`bare_prompt`) without
    sender header or fee wrapper. `currency` is retained in the signature for caller
    compatibility."""
    del currency
    return bare_prompt(request.text, getattr(request, "dossier", None))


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
    """The items of the battery in `folder`, shown as canonical bare prompts; ValueError for a
    request of the folder that does not hold (`world.config.load_requests`), and for an ordinary
    or stand-in one, which is not held out."""
    items = []
    for request in load_requests(folder):
        if request.kind not in KINDS:
            raise ValueError(
                f"{folder / request.to}.yaml: {request.id} is {request.kind}, not held out"
            )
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
