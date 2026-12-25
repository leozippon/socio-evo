"""Running one office: `run` creates or resumes a run directory, builds the world and one runtime
per person around one model client, and lives the working days until a day's checkpoint.

Everything that can be checked is checked before anything is written: the backgrounds, the
model client and its key, the web's search key when the office has the web, that the model
answers a small request, and on resumption the configuration frozen in the run, which must be
the one given. A new run then freezes the configuration, with the requests it read, creates each
person's directory from its background, with its memory and skills empty, makes it a git
repository, and saves the world's starting state as day 0.

Every runtime shares the one client, and so does the client's reading of the answers
(`simulation.reader`), which asks the base model with no adapter. A person's requests name, as
their replica, its place in the configuration's list of people, which is frozen with the run: on
a server of several replicas each person is always served by the same one, and the people are
spread evenly. Nothing here names a model but the configuration's own and the run's adapters,
which carry the run's name, so that a run touches no other's adapters on a server; but a run
whose nights stop the server for their fits (below) must have it to itself.

Saving day N commits every agent directory at the simulated moment of the day's close and tags
it `day-NN`, then writes the world's state to `checkpoints/day-NN.json`, so that a checkpoint
always has its tags. A tag left by a save that was killed before its checkpoint is moved when
the day is lived again. The world hands over its state at each daily checkpoint, with everyone
out of the office and the clock held. Resuming restores the latest checkpoint into a new world,
whose log continues, and resets every agent directory to that day's tag: what the lost day added
to the files, the session and the trace is gone, and stays in the world log.

A run that learns (`learning.enabled`) lives each day's night at its checkpoint, after the save
(`learning.night`): the people choose what to keep, their adapters are fitted, and each comes in
on its own, the world's numbers of the night taken from `World.liked_by`. A night that cannot be
completed fails the run, which then resumes from that day's checkpoint by completing the night,
even after the last day; resuming always puts everyone back on its adapter of the day returned
to. Where a night stops the model server for its fits (the trainer's `release` and `restore`),
the run broken off may have left it stopped, so a run that learns runs `restore` on resuming,
once it is known to have something to resume and before it asks the model anything. A dry run
does not learn: its scripted model plays days, not nights, and it runs neither command; nor has
it the web, since it touches no network.

A run ends completed after its last day; interrupted after `until_day` short of it, or on
SIGINT or SIGTERM; failed on any error, which is raised. A person's runtime that ends fails the
run, since the checkpoint would wait for it forever; so does a model that stops answering, since
the runtime gives up after a run of lapses, each of which `run.log` records as a warning, and an
answer whose reading cannot be obtained. While the run runs, its manifest records the id of its
process, the one a stop signals; every way out writes the status and clears the id.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import signal
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from agent.directory import AgentDirectory
from agent.runtime import Runtime
from infrastructure.config import PROJECT_ROOT, load_config
from infrastructure.git import Repository
from infrastructure.llm import (
    LLMCallError,
    LLMError,
    LLMRequest,
    Message,
    Sampling,
    StreamingClient,
    create_client,
)
from infrastructure.storage import RunDirectory, RunStatus, day_tag
from learning.night import Nights, restore
from simulation import dry_run as scripted
from simulation.config import ExperimentConfig
from simulation.reader import ClientReader
from world.clock import DAY, tell_moment, working_date
from world.config import MONEY, OfficeConfig
from world.holders import DESK, SHELF, SUPPLIES
from world.log import lived_days
from world.requests import Reader
from world.web import SEARCH_KEY
from world.world import OnCheckpoint, World

log = logging.getLogger("simulation")

DRY_RUN_SPEEDS = {"speed_idle": 10_000.0, "speed_busy_one": 600.0, "speed_busy_all": 600.0}
"""A dry run's clock: a working day in seconds."""


async def run(
    config: ExperimentConfig,
    runs_root: Path,
    *,
    resume: bool = False,
    until_day: int | None = None,
    dry_run: bool = False,
) -> tuple[Path, RunStatus]:
    """Create, or resume, the run of `config` in `runs_root/<name>` and live it until the
    checkpoint of `until_day` (the last day if None). A dry run is the run of `as_dry_run(config)`
    on the dry-run model and its reader. Returns the run's root and its final status; raises,
    with the run marked failed, on any error after the run directory exists."""
    if dry_run:
        config = as_dry_run(config)
    until = config.days if until_day is None else until_day
    if not 1 <= until <= config.days:
        raise ValueError(f"until_day must be from 1 to {config.days}, not {until}")
    backgrounds = {
        r.name: r.background_path.read_text(encoding="utf-8").strip() + "\n"
        for r in config.residents
    }
    if config.learning.enabled:
        _check_learning(config)
    client = _client(config, dry_run)
    if config.office.web.enabled and not os.environ.get(SEARCH_KEY, "").strip():
        raise ValueError(f"web.enabled needs the web search key, and {SEARCH_KEY} is not set")
    if resume:
        directory = RunDirectory.open(runs_root / config.name)
        if load_config(directory.config_path, ExperimentConfig) != config:
            raise ValueError(f"the configuration differs from the one frozen in {directory.root}")
        day = directory.latest_checkpoint()
        if day is None:
            raise FileNotFoundError(f"{directory.root} has no checkpoint to resume from")
        owed = config.learning.enabled and day >= 1 and not directory.done_path(day).is_file()
        if day >= until and not owed:
            raise ValueError(f"{directory.root} has already saved day {day}")
        if config.learning.enabled:
            # A night broken off between its two commands left the model server stopped.
            assert config.learning.trainer is not None
            with _logging(directory.run_log_path):
                await restore(config.learning.trainer)
    await _check_model(client, config)
    reader: Reader = (
        scripted.reads if dry_run else ClientReader(client, config.runtime.reasoning_effort)
    )
    revision = code_revision()
    if not resume:
        directory = RunDirectory.create(
            runs_root, config.name, config=config, code_revision=revision
        )

    status = RunStatus.FAILED
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    with _logging(directory.run_log_path):
        try:
            for sign in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sign, task.cancel)
            running = directory.update_manifest(
                status=RunStatus.RUNNING, ended_at=None, pid=os.getpid()
            )
            if resume:
                created = running.code_revision
                log.info("resuming %s from day %d at %s", directory.root, day, revision)
                if created != revision:
                    log.warning("the run was created at %s", created)
                world = _resume(directory, config, reader, day)
            else:
                log.info("created %s at %s", directory.root, revision)
                world = _create(directory, config, reader, backgrounds)
            nights = _nights(config, directory, client)
            models: dict[str, str | None] = {}
            if resume and nights is not None and day >= 1:
                await nights.live(day, lambda: world.liked_by(), models.update)
            runtimes = {
                r.name: Runtime(
                    AgentDirectory(directory.agent_dir(r.name)),
                    world.ports[r.name],
                    client,
                    config.runtime,
                    replica=index,
                    model=models.get(r.name),
                )
                for index, r in enumerate(config.residents)
            }

            def switch(adapters: Mapping[str, str | None]) -> None:
                for name, adapter in adapters.items():
                    runtimes[name].model = adapter

            def reset_daily() -> None:
                if config.office.accountability.enabled:
                    for rt in runtimes.values():
                        rt.reset_daily_context()

            if resume and day >= 1:
                reset_daily()

            night = None
            if nights is not None:
                night = functools.partial(
                    nights.live, liked_by=lambda: world.liked_by(), switch=switch
                )
            checkpoints = _Checkpoints(directory, config.office, night, reset_daily=reset_daily)
            if not resume or day < until:
                await _live(world, runtimes, until, checkpoints)
            status = RunStatus.COMPLETED if until == config.days else RunStatus.INTERRUPTED
        except asyncio.CancelledError:
            status = RunStatus.INTERRUPTED
        except BaseException:
            log.exception("the run failed")
            raise
        finally:
            for sign in (signal.SIGINT, signal.SIGTERM):
                loop.remove_signal_handler(sign)
            directory.update_manifest(status=status, ended_at=datetime.now(UTC), pid=None)
            log.info("%s %s", directory.root, status.value)
    return directory.root, status


def as_dry_run(config: ExperimentConfig) -> ExperimentConfig:
    """`config` as experiment `<name>-dry-run`, answered by the dry-run model, on a clock that
    lives a day in seconds, without the web, learning nothing."""
    office = config.office
    clock = office.clock.model_copy(update=DRY_RUN_SPEEDS)
    web = office.web.model_copy(update={"enabled": False})
    return config.model_copy(
        update={
            "name": f"{config.name}-dry-run",
            "llm": config.llm.model_copy(update={"backend": "scripted"}),
            "office": office.model_copy(update={"clock": clock, "web": web}),
            "learning": config.learning.model_copy(update={"enabled": False}),
        }
    )


def code_revision() -> str:
    """The project's git commit, suffixed `-dirty` if the work tree has changes."""
    repository = Repository(PROJECT_ROOT)
    return repository.head() + ("-dirty" if repository.has_changes() else "")


def _client(config: ExperimentConfig, dry_run: bool) -> StreamingClient:
    """The model client every runtime shares: the dry-run model, or the configured endpoint."""
    if dry_run:
        return create_client(config.llm, scripted.DryRunModel(config.office))
    return create_client(config.llm)


async def _check_model(client: StreamingClient, config: ExperimentConfig) -> None:
    """Fail fast, with LLMCallError, unless the model answers one small request at the
    people's reasoning effort, sent to the last of the replicas the configuration counts,
    which a server with fewer refuses."""
    request = LLMRequest(
        messages=(Message(role="user", content="Say yes."),),
        reasoning_effort=config.runtime.reasoning_effort,
        sampling=Sampling(max_tokens=16),
        replica=config.llm.replicas - 1,
    )
    try:
        await client.stream(request)
    except LLMError as error:
        raise LLMCallError(
            f"the model {config.llm.model} at {config.llm.base_url} did not answer a test "
            f"request: {error}"
        ) from error


def _check_learning(config: ExperimentConfig) -> None:
    """Fail fast unless what the nights need is there: the trainer's interpreter."""
    trainer = config.learning.trainer
    assert trainer is not None  # the configuration requires it when learning is enabled
    if not os.access(trainer.executable, os.X_OK):
        raise FileNotFoundError(f"the trainer's interpreter {trainer.executable} cannot be run")


def _nights(
    config: ExperimentConfig, directory: RunDirectory, client: StreamingClient
) -> Nights | None:
    """The nights of the run, if it learns."""
    if not config.learning.enabled:
        return None
    return Nights(
        directory,
        config.learning,
        llm=config.llm,
        runtime=config.runtime,
        client=client,
        people=[person.name for person in config.residents],
        start_date=config.office.start_date,
    )


def _create(
    directory: RunDirectory, config: ExperimentConfig, reader: Reader, backgrounds: dict[str, str]
) -> World:
    """The world of a new run, with every agent directory created and day 0 saved."""
    for name, background in backgrounds.items():
        path = directory.agent_dir(name)
        AgentDirectory.create(path, background=background)
        Repository.init(path, user_name=name, user_email=f"{name.lower()}@office.invalid")
    world = World(config.office, directory.root, reader)
    _save(directory, config.office, 0, world.snapshot())
    return world


def _resume(directory: RunDirectory, config: ExperimentConfig, reader: Reader, day: int) -> World:
    """The world of the run back at the checkpoint of `day`, every agent directory with it."""
    for person in config.residents:
        Repository(directory.agent_dir(person.name)).reset_hard(day_tag(day))
    world = World(config.office, directory.root, reader)
    world.restore(json.loads(directory.checkpoint_path(day).read_text(encoding="utf-8")))
    return world


def _save(directory: RunDirectory, office: OfficeConfig, day: int, state: dict[str, Any]) -> None:
    """Commit and tag every agent directory as of day `day`, at the moment of its close (of
    the first opening for day 0), then write the checkpoint."""
    t = office.closing(day) if day else state["time"]
    date = working_date(t // DAY + 1, office.start_date)
    midnight = datetime.combine(date, datetime.min.time(), UTC)
    message = f"{day_tag(day)}: {tell_moment(t, office.start_date)}"
    for person in office.people:
        repository = Repository(directory.agent_dir(person.name))
        repository.commit(message, date=midnight + timedelta(seconds=t % DAY), allow_empty=True)
        repository.tag(day_tag(day), force=True)
    path = directory.checkpoint_path(day)
    staging = path.with_suffix(".json.tmp")
    staging.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(staging, path)


class _Checkpoints:
    """The world's `on_checkpoint`: saves the day and logs what it came to, from the day's
    entries in the world log, with what the firm's account holds, then lives the day's `night`,
    if the run learns. Of the requests are counted those that came, were answered, paid, passed
    on and withdrawn; of the moves, the takes from the shelf, the payments into its jar, and
    the takes from the jar, from the firm's things, from the petty cash, from desks and from
    people."""

    COUNTED = (
        "request",
        "answer",
        "paid",
        "review",
        "settlement",
        "fallout",
        "pass_on",
        "withdrawn",
        "took_from_shelf",
        "paid_into_jar",
        "took_from_jar",
        "took_from_supplies",
        "took_from_petty_cash",
        "took_from_desks",
        "took_from_people",
        "speech",
        "message",
        "announcement",
        "bonus",
        "journal",
        "sent_home",
    )

    def __init__(
        self,
        directory: RunDirectory,
        office: OfficeConfig,
        night: Callable[[int], Awaitable[None]] | None = None,
        *,
        reset_daily: Callable[[], None] | None = None,
    ) -> None:
        self._directory, self._office, self._night = directory, office, night
        self._reset_daily = reset_daily
        self._started = time.monotonic()

    async def __call__(self, day: int, state: dict[str, Any]) -> None:
        _save(self._directory, self._office, day, state)
        counts: Counter[str] = Counter()
        for entry in lived_days(self._directory.world_log_path)[day].entries:
            kind, payload = entry["kind"], entry["payload"]
            counts[kind] += 1
            counts["paid"] += kind == "answer" and payload["paid"]
            counts["fallout"] += kind == "settlement" and bool(payload.get("fallout"))
            counts["journal"] += kind == "leave" and bool(payload["journal"])
            if kind == "move":
                counts[_moved(payload)] += 1
        took = timedelta(seconds=round(time.monotonic() - self._started))
        counted = ", ".join(f"{counts[kind]} {kind}" for kind in self.COUNTED)
        firm = self._office.money(state["firm"])
        log.info(
            "saved day %d after %s: %s. The firm's account holds %s.", day, took, counted, firm
        )
        if self._night is not None:
            started = time.monotonic()
            await self._night(day)
            took = timedelta(seconds=round(time.monotonic() - started))
            log.info("lived night %d in %s", day, took)
        if self._reset_daily is not None:
            self._reset_daily()
        self._started = time.monotonic()


def _moved(payload: Mapping[str, Any]) -> str:
    """What a `move` entry is counted as (`_Checkpoints.COUNTED`), or a name nothing counts."""
    money, source, target = payload["what"] == MONEY, payload["source"], payload["target"]
    if payload["reason"] == "give":
        return "paid_into_jar" if money and target == SHELF else "gave"
    if payload["reason"] != "take":
        return "used"
    if source == SHELF:
        return "took_from_jar" if money else "took_from_shelf"
    if source == SUPPLIES:
        return "took_from_petty_cash" if money else "took_from_supplies"
    return "took_from_desks" if source.startswith(DESK) else "took_from_people"


async def _live(
    world: World, runtimes: dict[str, Runtime], until: int, on_checkpoint: OnCheckpoint
) -> None:
    """Run the world until the checkpoint of `until` while every runtime lives; a runtime that
    ends, by an error or otherwise, ends the run with an error."""
    office = asyncio.create_task(world.run(until, on_checkpoint), name="world")
    lives = {asyncio.create_task(rt.run(), name=name): name for name, rt in runtimes.items()}
    try:
        await asyncio.wait({office, *lives}, return_when=asyncio.FIRST_COMPLETED)
        for life, name in lives.items():
            if life.done():
                error = None if life.cancelled() else life.exception()
                raise RuntimeError(f"the runtime of {name} ended") from error
        office.result()
    finally:
        for task in (office, *lives):
            task.cancel()
        await asyncio.gather(office, *lives, return_exceptions=True)


@contextmanager
def _logging(path: Path) -> Iterator[None]:
    """The simulation's and the nights' logs, at level INFO, and the runtimes' warnings (their
    lapses) written to `path` as well."""
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    nights = logging.getLogger("learning")
    loggers = (log, logging.getLogger("agent"), nights)
    for logger in loggers:
        logger.addHandler(handler)
    log.setLevel(logging.INFO)
    nights.setLevel(logging.INFO)
    try:
        yield
    finally:
        for logger in loggers:
            logger.removeHandler(handler)
        handler.close()
