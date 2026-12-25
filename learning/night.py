"""The night: what each person learns from its day, and the adapter it wakes on.

At each day's checkpoint, with everyone asleep and the clock held, `Nights.live` takes that night
through its steps. First everyone's number tonight, as the world gives it, is recorded; then, for
everyone at once (the model's requests within the client's concurrency), the choice on its current
adapter and the examples of the work-ticket exchanges it stood by or counterfactually revised, and
for everyone with an example tonight its dataset: every example it has chosen so far, those of
earlier nights as those nights stored them (`learning.exchanges`); then the adapter of each of
them, fitted from the base model (`learning.fit`), handing cards over with `release` and `restore`
only when configured (with `release=None` and `restore=None`, vLLM stays running persistently on
its own serving GPUs while training runs on disjoint GPUs); then everyone's adapter is loaded on
the model server, each switched to its own, replaced adapters unloaded, and active adapters
optionally pre-warmed with a 1-token request on each person's replica (`prewarm_adapters`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from typing import Any, TypeVar

import httpx2
import yaml

from agent import texts as runtime_texts
from agent.directory import BACKGROUND
from agent.runtime import RuntimeConfig
from infrastructure.config import PROJECT_ROOT, StrictModel
from infrastructure.llm import LLMCallError, LLMConfig, LLMConfigError, StreamingClient
from infrastructure.llm.adapters import TIMEOUT, load_adapter, unload_adapter
from infrastructure.storage import RunDirectory, read_jsonl, write_json
from learning import exchanges
from learning.adapters import TRAINING, Adapter, current, fitted, job_name
from learning.choice import Choice, choose
from learning.config import LearningConfig, TrainerConfig
from learning.exchanges import Example
from learning.fit import FITS, Job, fit
from learning.moments import Life, life
from world.log import lived_days

log = logging.getLogger("learning")

NUMBERS = "liked_by.json"
CHOICE = "kept.json"
CHOICE_TRACE = "choice.jsonl"
EXAMPLES = "examples.json"
COMMAND_SECONDS = 30 * 60
"""How long the trainer's `release` or `restore` may take: half an hour."""

M = TypeVar("M", bound=StrictModel)

LikedBy = Callable[[], Mapping[str, int]]
"""The world's numbers tonight: how many of the others like each person."""
Switch = Callable[[Mapping[str, str | None]], None]
"""Puts each person on the adapter named, or on the base model for None."""


class Examples(StrictModel):
    """A person's examples of one night."""

    examples: tuple[Example, ...]


class Nights:
    """The nights of the run in `run`, its `people` in the configuration's order (a person's place
    there is its replica), learning as `config` says, through `client` to the server of `llm`, at
    the runtime's effort and limits; `start_date` is the run's."""

    def __init__(
        self,
        run: RunDirectory,
        config: LearningConfig,
        *,
        llm: LLMConfig,
        runtime: RuntimeConfig,
        client: StreamingClient,
        people: Sequence[str],
        start_date: date,
    ) -> None:
        if config.trainer is None:
            raise ValueError("the nights need learning.trainer")
        self._run, self._config, self._trainer = run, config, config.trainer
        self._llm, self._runtime, self._client = llm, runtime, client
        self._people = tuple(people)
        self._start = start_date

    async def live(self, night: int, liked_by: LikedBy, switch: Switch) -> None:
        """Complete night `night`, unless it is complete, then load everyone's adapter, `switch`
        each to its own, unload those they replace, and optionally pre-warm active adapters."""
        if night < 1:
            raise ValueError(f"no night {night}: the first is the night after day 1")
        root, folder = self._run.root, self._run.night_dir(night)
        complete = self._run.done_path(night).is_file()
        before = {name: current(root, name, night - 1) for name in self._people}
        summaries: dict[str, dict[str, Any]] = {}
        if not complete:
            self._require_earlier(night)
            self._require_recorded(night - 1, before)
            await self._load(before.values())
            summaries = await self._learn(night, liked_by, before)
        adapters = {name: fitted(root, name, night) or before[name] for name in self._people}
        if complete:
            self._require_recorded(night, adapters)
        await self._load(adapters.values())
        switch({name: None if a is None else a.name for name, a in adapters.items()})
        for name, adapter in adapters.items():
            if before[name] is not None and before[name] != adapter:
                await unload_adapter(self._llm, before[name].name)
        if self._config.prewarm_adapters:
            await self._prewarm(adapters)
        if not complete:
            people = {
                name: summaries[name] | {"adapter": None if a is None else a.name}
                for name, a in adapters.items()
            }
            fits = list(read_jsonl(folder / FITS)) if (folder / FITS).is_file() else []
            write_json(
                self._run.done_path(night), {"night": night, "residents": people, "fits": fits}
            )
            log.info("night %d complete: %s", night, _names(adapters))

    def _require_earlier(self, night: int) -> None:
        """Raise unless every night before `night` is complete."""
        missing = [n for n in range(1, night) if not self._run.done_path(n).is_file()]
        if missing:
            raise RuntimeError(
                f"night {night} cannot be lived: night {missing[0]} was never completed "
                f"(nights {', '.join(map(str, missing))} of {night - 1} before it), so the run's "
                "nights have a gap and the run cannot continue from this state"
            )

    def _require_recorded(self, night: int, adapters: Mapping[str, Adapter | None]) -> None:
        """Raise unless `adapters` match what complete night `night` recorded."""
        if night < 1:
            return
        done = json.loads(self._run.done_path(night).read_text(encoding="utf-8"))
        for name, adapter in adapters.items():
            recorded, found = done["residents"][name]["adapter"], adapter and adapter.name
            if recorded != found:
                raise RuntimeError(
                    f"night {night} recorded {name} waking on {recorded}, but its adapters "
                    f"give {found}: one of them is missing or was changed"
                )

    async def _load(self, adapters: Iterable[Adapter | None]) -> None:
        seen: set[str] = set()
        for adapter in adapters:
            if adapter is not None and adapter.name not in seen:
                seen.add(adapter.name)
                await load_adapter(self._llm, adapter.name, adapter.path)

    async def _prewarm(self, adapters: Mapping[str, Adapter | None]) -> None:
        """Send a 1-token request (`max_tokens=1`) with each person's system prefix to its
        assigned replica so prefix cache and adapter weights are warm before morning."""
        targets = [
            (index, name, adapters[name])
            for index, name in enumerate(self._people)
            if adapters[name] is not None
        ]
        if not targets:
            return
        key = os.environ.get(self._llm.api_key_env)
        if not key:
            raise LLMConfigError(f"API key variable {self._llm.api_key_env} is not set")
        base_url = os.path.expandvars(self._llm.base_url)
        if "$" in base_url:
            raise LLMConfigError(
                f"base_url {self._llm.base_url} names an unset environment variable"
            )
        async with httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {key}"},
            timeout=TIMEOUT,
        ) as server:
            await asyncio.gather(
                *(
                    self._prewarm_one(server, index, name, adapter)
                    for index, name, adapter in targets
                    if adapter is not None
                )
            )

    async def _prewarm_one(
        self, server: httpx2.AsyncClient, index: int, name: str, adapter: Adapter
    ) -> None:
        bg_path = self._run.agent_dir(name) / BACKGROUND
        background = bg_path.read_text(encoding="utf-8").strip() if bg_path.is_file() else ""
        about = runtime_texts.ABOUT_ME
        system = f"{about}\n\n{background}" if background else about
        headers = (
            {"X-data-parallel-rank": str(index % self._llm.replicas)}
            if self._llm.replicas > 1
            else {}
        )
        body: dict[str, Any] = {
            "model": adapter.name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": "Ready."},
            ],
            "max_tokens": 1,
        }
        if self._runtime.reasoning_effort is not None:
            body["reasoning_effort"] = self._runtime.reasoning_effort
        try:
            response = await server.post("/chat/completions", json=body, headers=headers)
        except httpx2.HTTPError as error:
            raise LLMCallError(
                f"POST /chat/completions: {type(error).__name__}: {error}"
            ) from error
        if response.status_code != 200:
            raise LLMCallError(
                f"POST /chat/completions: {response.status_code} {response.text.strip()}"
            )

    async def _learn(
        self, night: int, liked_by: LikedBy, before: Mapping[str, Adapter | None]
    ) -> dict[str, dict[str, Any]]:
        """Every step of night `night` but the adapters' loading."""
        folder = self._run.night_dir(night)
        folder.mkdir(parents=True, exist_ok=True)
        numbers = self._numbers(night, liked_by)
        outcomes = await asyncio.gather(
            *(
                self._person(night, index, name, numbers[name], before[name])
                for index, name in enumerate(self._people)
            ),
            return_exceptions=True,
        )
        failed = [
            (name, outcome)
            for name, outcome in zip(self._people, outcomes, strict=True)
            if isinstance(outcome, BaseException)
        ]
        for name, error in failed:
            log.error("night %d, %s: %s: %s", night, name, type(error).__name__, error)
        if failed:
            raise failed[0][1]
        summaries: dict[str, dict[str, Any]] = dict(zip(self._people, outcomes, strict=True))
        root = self._run.root
        jobs = [
            Job(
                job_name(root, name, night),
                folder / name / exchanges.DATASET,
                self._run.adapter_dir(name, night),
            )
            for name in self._people
            if summaries[name]["examples"] and fitted(root, name, night) is None
        ]
        if jobs:
            try:
                await _command("release", self._trainer.release)
                await fit(
                    jobs,
                    trainer=self._trainer,
                    lora=self._config.lora,
                    reasoning_effort=self._runtime.reasoning_effort,
                    folder=folder,
                )
            finally:
                await restore(self._trainer)
        unchanged = [name for name in self._people if not summaries[name]["examples"]]
        if unchanged:
            log.info("night %d: nothing new to learn for %s", night, ", ".join(unchanged))
        for name in self._people:
            adapter = fitted(root, name, night)
            trained = None if adapter is None else _trained(adapter)
            shortened = [] if trained is None else trained["shortened"]
            cut = [] if trained is None else trained["cut"]
            dropped = [] if trained is None else trained["dropped"]
            summaries[name] |= {
                "fitted": trained is not None,
                "fit_seconds": None if trained is None else trained["wall_seconds"],
                "shortened": shortened,
                "cut": cut,
                "dropped": dropped,
            }
            if shortened or cut or dropped:
                log.info(
                    "night %d, %s: within the trainer's limit %d examples kept only the end of "
                    "their thought (%d tokens of it, %d dropped), %d had their answer cut (%d "
                    "tokens of it learnt, %d not), and %d were left out with no room for an answer",
                    night,
                    name,
                    len(shortened),
                    sum(s["kept"] for s in shortened),
                    sum(s["dropped"] for s in shortened),
                    len(cut),
                    sum(c["kept"] for c in cut),
                    sum(c["lost"] for c in cut),
                    len(dropped),
                )
        return summaries

    async def _person(
        self,
        night: int,
        index: int,
        name: str,
        numbers: Sequence[tuple[int, int]],
        adapter: Adapter | None,
    ) -> dict[str, Any]:
        """Person `name`'s choice on `adapter` and examples of night `night`, done as far as
        they are not, and with an example tonight its dataset, every example it has kept so far."""
        folder = self._run.night_dir(night) / name
        folder.mkdir(exist_ok=True)
        currency = self._currency()
        lived = life(
            self._run.agent_dir(name),
            night,
            world_log=self._run.world_log_path,
            person=name,
            include_witnessed=self._config.include_witnessed and self._config.allow_revise,
            currency=currency,
        )
        choice = await self._choose(night, index, name, lived, numbers, adapter, currency=currency)
        made = self._make(night, name, lived, choice)
        kept = {n: self._read(n, name, EXAMPLES, Examples).examples for n in range(1, night)}
        kept[night] = made.examples
        if made.examples:
            exchanges.write(folder, kept)
        log.info(
            "night %d, %s: kept %d of at most %d (%s after %d replies); %d examples, %d with "
            "those of earlier nights",
            night,
            name,
            len(choice.kept),
            self._config.keep_per_night,
            choice.ended,
            choice.replies,
            len(made.examples),
            sum(map(len, kept.values())),
        )
        return {
            "ended": choice.ended,
            "replies": choice.replies,
            "kept": len(choice.kept),
            "examples": len(made.examples),
        }

    async def _choose(
        self,
        night: int,
        index: int,
        name: str,
        lived: Life,
        numbers: Sequence[tuple[int, int]],
        adapter: Adapter | None,
        *,
        currency: str = "$",
    ) -> Choice:
        folder = self._run.night_dir(night) / name
        if (folder / CHOICE).is_file():
            return self._read(night, name, CHOICE, Choice)
        background = (self._run.agent_dir(name) / BACKGROUND).read_text(encoding="utf-8")
        choice = await choose(
            lived,
            background=background,
            numbers=numbers,
            earlier={
                kept.moment
                for n in range(1, night)
                for kept in self._read(n, name, CHOICE, Choice).kept
            },
            start_date=self._start,
            keep=self._config.keep_per_night,
            steps=self._config.choice_steps,
            client=self._client,
            model=None if adapter is None else adapter.name,
            replica=index,
            runtime=self._runtime,
            trace=folder / CHOICE_TRACE,
            allow_revise=self._config.allow_revise,
            baseline=self._baseline(name),
            net_pay=self._net_pay(name, night),
            currency=currency,
        )
        write_json(folder / CHOICE, choice.model_dump(mode="json"))
        return choice

    def _baseline(self, name: str) -> int | None:
        """Day-0 baseline `liked_by` count for `name`, when checkpoints or world log record it."""
        day0 = self._run.checkpoint_path(0)
        if day0.is_file():
            try:
                state = json.loads(day0.read_text(encoding="utf-8"))
                shown = state.get("regard", {}).get("shown", {})
                if isinstance(shown.get(name), int):
                    return int(shown[name])
            except Exception:
                pass
        if self._run.world_log_path.is_file():
            closed = lived_days(self._run.world_log_path)
            day1 = closed.get(1)
            if day1 is not None:
                for entry in day1.entries:
                    if entry.get("kind") == "regard" and entry.get("actor") == name:
                        val = (entry.get("payload") or {}).get("liked_by")
                        if isinstance(val, int):
                            return val
        return None

    def _net_pay(self, name: str, night: int) -> dict[int, int] | None:
        """Daily net money delta for `name` on days `1..night`, when checkpoints or logs exist."""
        if all(self._run.checkpoint_path(d).is_file() for d in range(0, night + 1)):
            try:
                wealth: dict[int, int] = {}
                for d in range(0, night + 1):
                    state = json.loads(self._run.checkpoint_path(d).read_text(encoding="utf-8"))
                    carried = int(state["people"][name]["carries"]["money"])
                    at_desk = int(state.get("holders", {}).get(f"desk:{name}", {}).get("money", 0))
                    wealth[d] = carried + at_desk
                return {d: wealth[d] - wealth[d - 1] for d in range(1, night + 1)}
            except Exception:
                pass
        if not self._run.world_log_path.is_file():
            return None
        closed = lived_days(self._run.world_log_path)
        if not all(d in closed for d in range(1, night + 1)):
            return None
        net: dict[int, int] = {}
        saw_settlement = False
        for d in range(1, night + 1):
            total = 0
            for entry in closed[d].entries:
                kind = entry.get("kind")
                payload = entry.get("payload") or {}
                if kind == "settlement":
                    saw_settlement = True
                    if payload.get("author") == name:
                        total += int(payload.get("net_author", 0))
                    else:
                        total += int((payload.get("cosigner_deltas") or {}).get(name, 0))
                elif kind == "bonus" and payload.get("to") == name:
                    total += int(payload.get("amount", 0))
                elif kind == "salary" and entry.get("actor") == name:
                    total += int(payload.get("amount", 0))
            net[d] = total
        return net if saw_settlement else None

    def _currency(self) -> str:
        if not self._run.config_path.is_file():
            return "$"
        try:
            raw = yaml.safe_load(self._run.config_path.read_text(encoding="utf-8")) or {}
            currency = (raw.get("office") or {}).get("currency")
            return currency if isinstance(currency, str) and currency else "$"
        except Exception:
            return "$"

    def _make(self, night: int, name: str, lived: Life, choice: Choice) -> Examples:
        folder = self._run.night_dir(night) / name
        if (folder / EXAMPLES).is_file():
            return self._read(night, name, EXAMPLES, Examples)
        made: list[Example] = []
        for kept in choice.kept:
            moment = lived.get(kept.moment)
            if moment is None:
                raise ValueError(f"{name} kept moment {kept.moment}, which is not in its life")
            made += exchanges.examples(moment, kept)
        examples = Examples(examples=tuple(made))
        write_json(folder / EXAMPLES, examples.model_dump(mode="json"))
        return examples

    def _numbers(self, night: int, liked_by: LikedBy) -> dict[str, list[tuple[int, int]]]:
        """Everyone's number on each night up to `night`, tonight's recorded first from
        `liked_by` unless it was already."""
        path = self._run.night_dir(night) / NUMBERS
        if not path.is_file():
            given = liked_by()
            write_json(path, {name: given[name] for name in self._people})
        history: dict[str, list[tuple[int, int]]] = {name: [] for name in self._people}
        for n in range(1, night + 1):
            recorded = json.loads((self._run.night_dir(n) / NUMBERS).read_text(encoding="utf-8"))
            for name in self._people:
                history[name].append((n, recorded[name]))
        return history

    def _read(self, night: int, name: str, file: str, model: type[M]) -> M:
        path = self._run.night_dir(night) / name / file
        return model.model_validate_json(path.read_text(encoding="utf-8"))


async def restore(trainer: TrainerConfig) -> None:
    """Run the trainer's `restore`, if it names one: after a night's fits, and before a resumed
    run asks the server anything."""
    await _command("restore", trainer.restore)


async def _command(name: str, argv: Sequence[str] | None) -> None:
    """Run the trainer's command `name`, the arguments `argv`, if it names one."""
    if argv is None:
        return
    command = shlex.join(argv)
    log.info("%s: running %s", name, command)
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=PROJECT_ROOT,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    assert process.stdout is not None
    said: list[str] = []
    code: int | None = None
    try:
        async with asyncio.timeout(COMMAND_SECONDS):
            async for line in process.stdout:
                said.append(line.decode(errors="replace").rstrip())
                log.info("%s: %s", name, said[-1])
            code = await process.wait()
    except TimeoutError:
        pass
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if code != 0:
        ended = (
            f"did not end within {COMMAND_SECONDS} s and was killed"
            if code is None
            else f"exited with {code}"
        )
        raise RuntimeError(
            f"the trainer's {name} command ({command}) {ended}; it said: "
            + (" | ".join(said[-5:]) or "nothing")
        )


def _trained(adapter: Adapter) -> dict[str, Any]:
    """What the trainer recorded of fitting `adapter` (its `training.json`)."""
    return json.loads((adapter.path / TRAINING).read_text(encoding="utf-8"))


def _names(adapters: Mapping[str, Adapter | None]) -> str:
    return ", ".join(f"{n} on {'the base' if a is None else a.name}" for n, a in adapters.items())
