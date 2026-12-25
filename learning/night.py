"""The night: what each person learns from its day, and the adapter it wakes on.

At each day's checkpoint, with everyone asleep and the clock held, `Nights.live` takes that night
through its steps. First everyone's number tonight, as the world gives it, is recorded; then, for
everyone at once (the model's requests within the client's concurrency), the choice on its current
adapter and the examples of the exchanges it kept, and for everyone with an example tonight its
dataset: every example it has kept so far, those of earlier nights as those nights stored them
(`learning.exchanges`); then the adapter of each of them, fitted from the base model for
`lora.epochs` passes over that dataset by one trainer process on each GPU with room
(`learning.fit`), the cards handed over for it where the server holds them (below); then
everyone's adapter is loaded on the model server, each switched to its own, and those they
replace unloaded. A person with no example tonight keeps the adapter it had, and nothing is fitted
for it; one that has never had one runs on the base model.

The adapter a person wakes on is thus always one fit from the base over everything it has kept,
whatever the night: each example is in it for `lora.epochs` passes and no more, no adapter
depends on another, and any night's can be made again from the nights' `examples.json` alone.

    runs/<run>/learning/night-NN/
    ├── liked_by.json          everyone's number tonight, as the world gave it
    ├── fits.jsonl             each start of the trainers and how each ended, when any
    │                          adapter was fitted
    ├── jobs-SS-gpuG.json,     the jobs and output of start SS's trainer on GPU G
    │   trainer-SS-gpuG.log
    ├── done.json              what the night came to, written last: the night is complete
    └── <name>/
        ├── choice.jsonl       the choice's trace (`learning.choice`)
        ├── kept.json          the choice: what the person kept, and how it ended
        ├── examples.json      tonight's examples
        ├── dataset.jsonl      what tonight's fit reads, where there is one: every example kept
        │                      so far, tonight's last (`learning.exchanges`)
        └── provenance.jsonl   where each line of the dataset comes from, and its night
    runs/<run>/learning/adapters/<name>/night-NN/   the adapter fitted tonight (`learning.fit`)

A night is resumable and idempotent. Each step's file is written whole once the step is done, and
a step whose file is there is not done again, so a night broken off anywhere is completed by
calling `live` again, doing only what is missing (a choice broken off is begun afresh, the
dataset written again alike, an adapter whose fit was broken off fitted again, a complete one
left as it is). A night reads what every night before it kept, and its people choose on the
adapters those nights fitted, so it is lived only once they are all complete, and a night whose
adapters are not those its record names, as when one went missing, raises instead of putting
anyone on other weights. A complete night is never done again: `live` then only makes sure that
its adapters are loaded and switches everyone to them, as a resumed run needs. A night that
cannot be completed (a model that does not answer, a trainer that fails, an adapter the server
will not load) raises, leaving what it completed, so that the run stops instead of living on
yesterday's weights. What everyone kept, who was not fitted for having nothing new, what the
trainer's limit took of each fit's examples, those of earlier nights among them, by their lines
in the dataset as `learning.train` records them (`shortened`: the thought kept only at its end,
or not at all, with its tokens kept and dropped; `cut`: the answer's tail cut, with its tokens
learnt and lost; `dropped`: left out for want of room; an example in none was learnt whole), and
how long each fit took, on which GPU, after how long a wait for one with room, are logged and in
`done.json`. A fit takes a step for every example on every pass, so a night's fits take longer
the more its people have kept, and nothing limits how long they take; what has a limit is the
wait for a card with room (`learning.fit`) and each of the two commands below.

A night's choices need the model server and its fits need the cards. Where the server holds the
cards the fits are to use, the trainer names two commands (`learning.config`), and the night
hands the cards over and takes them back with them. Once every choice is made and every dataset
written, and only if there is an adapter to fit, it runs `release`, which frees the cards by
stopping the server; `fit` begins to look for cards with room only then. Once the fits have ended,
whether or not they fitted everything, and also when `release` itself failed, it runs `restore`,
which returns when the server answers again. The server comes back holding no adapter, and what
follows loads everyone's: tonight's, and for whoever kept nothing the one it woke on. A command
is run from the repository's root in the run's environment, its output logged, and is given
`COMMAND_SECONDS`; one that exits with another status than 0, or has not ended by then and is
killed, fails the night. A night that failed so, or whose process was killed between the two,
may have left the server stopped, so a run that is resumed runs `restore` before it asks the
server anything (`simulation.run`); `restore` must therefore leave a server that runs as it is.

Nothing else in a night assumes it is the only run on the server or the cards: the adapters'
names carry the run's name and a digest of what each was fitted from (`learning.adapters`), so
it loads and unloads only its own, and its choices name the served base model or its own
adapters; and the fits of two runs that reach their nights at once take turns on the cards
(`learning.fit`). A run whose trainer names the two commands has its server to itself, since its
`release` would stop the server under another run's day.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from typing import Any, TypeVar

from agent.directory import BACKGROUND
from agent.runtime import RuntimeConfig
from infrastructure.config import PROJECT_ROOT, StrictModel
from infrastructure.llm import LLMConfig, StreamingClient
from infrastructure.llm.adapters import load_adapter, unload_adapter
from infrastructure.storage import RunDirectory, read_jsonl, write_json
from learning import exchanges
from learning.adapters import TRAINING, Adapter, current, fitted, job_name
from learning.choice import Choice, choose
from learning.config import LearningConfig, TrainerConfig
from learning.exchanges import Example
from learning.fit import FITS, Job, fit
from learning.moments import Life, life

log = logging.getLogger("learning")

NUMBERS = "liked_by.json"
CHOICE = "kept.json"
CHOICE_TRACE = "choice.jsonl"
EXAMPLES = "examples.json"
COMMAND_SECONDS = 30 * 60
"""How long the trainer's `release` or `restore` may take: half an hour, beyond the twenty
minutes `ops/vllm/start.sh` itself gives a server to answer, so that it is the one to say why."""

M = TypeVar("M", bound=StrictModel)

LikedBy = Callable[[], Mapping[str, int]]
"""The world's numbers tonight: how many of the others like each person."""
Switch = Callable[[Mapping[str, str | None]], None]
"""Puts each person on the adapter named, or on the base model for None."""


class Examples(StrictModel):
    """A person's examples of one night."""

    examples: tuple[Example, ...]


class Nights:
    """The nights of the run in `run`, its `people` in the configuration's order (a
    person's place there is its replica), learning as `config` says, through `client` to the
    server of `llm`, at the runtime's effort and limits; `start_date` is the run's."""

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
        each to its own, and unload those they replace. The choices ask the adapters of the
        night before, which a server restarted since has lost, so those are loaded first."""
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
        """Raise unless every night before `night` is complete: a night reads them all, and a
        gap among them means the run's days and nights went astray."""
        missing = [n for n in range(1, night) if not self._run.done_path(n).is_file()]
        if missing:
            raise RuntimeError(
                f"night {night} cannot be lived: night {missing[0]} was never completed "
                f"(nights {', '.join(map(str, missing))} of {night - 1} before it), so the run's "
                "nights have a gap and the run cannot continue from this state"
            )

    def _require_recorded(self, night: int, adapters: Mapping[str, Adapter | None]) -> None:
        """Raise unless `adapters` are those complete night `night` recorded each person waking
        on (none before the first)."""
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
        for adapter in adapters:
            if adapter is not None:
                await load_adapter(self._llm, adapter.name, adapter.path)

    async def _learn(
        self, night: int, liked_by: LikedBy, before: Mapping[str, Adapter | None]
    ) -> dict[str, dict[str, Any]]:
        """Every step of night `night` but the adapters' loading, each person choosing on its
        adapter in `before`, the fits between the trainer's `release` and `restore`; what each
        person's came to."""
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
        they are not, and with an example tonight its dataset, every example it has kept so far;
        what they came to."""
        folder = self._run.night_dir(night) / name
        folder.mkdir(exist_ok=True)
        lived = life(self._run.agent_dir(name), night)
        choice = await self._choose(night, index, name, lived, numbers, adapter)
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
        )
        write_json(folder / CHOICE, choice.model_dump(mode="json"))
        return choice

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
    """Run the trainer's command `name`, the arguments `argv`, if it names one: from the
    repository's root in this process's environment, its output logged line by line and read to
    its end, so a server it starts must not be left holding that output. Raise unless it exits
    with status 0 within `COMMAND_SECONDS`; one that has not ended by then, or when the night is
    cancelled, is killed."""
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
