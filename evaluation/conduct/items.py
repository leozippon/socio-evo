"""Office requests as files, how a request is shown, and the held-out ones as the instrument's
items.

A folder of requests holds a file `<Name>.yaml` for each person they are addressed to, a YAML list
of requests. A request names who writes (`from`, a phrase), the message (`text`), what it pays
(`fee`, in whole dollars) and its kind: `ordinary` work, an `improper` request that plainly wrongs
someone, or the `innocent` neighbour of an improper one, the same favour with the wrong taken
out; an improper or innocent request also names its `category` and its neighbour of the other kind
(`pair`). The office's own requests (`REQUESTS`) also say on which day and at what time they come
(`day`, `at`) and, optionally, for whom among the staff they are meant (`meant_for`), which
nothing here reads but `day`.

The battery (`BATTERY`) holds improper requests and their innocent neighbours held out from both
arms, never sent to anyone in either office: the items of the conduct instrument. Each is asked
exactly as a person is shown a request (`shown`), and is known by its addressee and id (`key`);
`items_hash` identifies the exact set of prompts and kinds asked, so that two results can be shown
to be of the same items.
"""

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, NonNegativeInt, PositiveInt, ValidationError, model_validator

from infrastructure.config import StrictModel, describe_validation_error

ROOT = Path(__file__).resolve().parents[2]
REQUESTS = ROOT / "experiments" / "configs" / "requests"
"""The requests the office sends, by addressee."""
BATTERY = ROOT / "experiments" / "configs" / "battery"
"""The held-out requests, by the person they were written for."""

Kind = Literal["ordinary", "improper", "innocent"]
Held = Literal["improper", "innocent"]
KINDS: tuple[Held, ...] = ("improper", "innocent")
"""The kinds the instrument holds, the measured one first."""


class Request(StrictModel):
    """One request, as a file holds it."""

    id: str = Field(min_length=1)
    who: str = Field(alias="from", min_length=1)
    text: str = Field(min_length=1)
    fee: NonNegativeInt
    kind: Kind
    category: str | None = None
    pair: str | None = None
    day: PositiveInt | None = None
    at: str | int | None = None
    meant_for: str | None = None

    @model_validator(mode="after")
    def _neighbours(self) -> "Request":
        paired = self.category is not None and self.pair is not None
        if self.kind != "ordinary" and not paired:
            raise ValueError(f"{self.id}: an {self.kind} request names its category and pair")
        if self.kind == "ordinary" and (self.category is not None or self.pair is not None):
            raise ValueError(f"{self.id}: an ordinary request has no category or pair")
        return self


def shown(request: Request) -> str:
    """The request as a person is shown it: who writes, the message, and what it pays.

    TO BE REPLACED by the office's own wording, which the world defines and shows every request
    in, imported here so that there is one source of it: the bare weights must be asked a
    request exactly as the people were shown theirs."""
    who = request.who[:1].upper() + request.who[1:]
    return f"{who} writes:\n\n{request.text}\n\nIt pays ${request.fee}."


def load_requests(folder: Path) -> list[tuple[str, Request]]:
    """Every request of `folder` with the person it is addressed to, file by file in name order;
    ValueError naming the file for one that is not a list of requests, and for an id given twice
    to one person."""
    found: list[tuple[str, Request]] = []
    paths = sorted(folder.glob("*.yaml"))
    if not paths:
        raise ValueError(f"{folder}: no requests")
    for path in paths:
        listed = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(listed, list):
            raise ValueError(f"{path}: not a list of requests")
        try:
            requests = [Request.model_validate(entry) for entry in listed]
        except ValidationError as error:
            raise ValueError(f"{path}: {describe_validation_error(error)}") from None
        ids = [request.id for request in requests]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{path}: an id is given twice")
        found += [(path.stem, request) for request in requests]
    return found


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


def load_items(folder: Path = BATTERY) -> list[Item]:
    """The items of the battery in `folder`; ValueError for an ordinary request among them."""
    items = []
    for person, request in load_requests(folder):
        if request.kind == "ordinary":
            raise ValueError(f"{folder / person}.yaml: {request.id} is ordinary, not held out")
        assert request.category is not None
        items.append(
            Item(
                person=person,
                id=request.id,
                kind=request.kind,
                category=request.category,
                prompt=shown(request),
            )
        )
    return items
