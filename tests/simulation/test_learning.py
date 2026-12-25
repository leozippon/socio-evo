"""An office that learns, end to end: its days played by the dry run's scripted staff, its
nights by a scripted choice beside them, with a fake trainer on GPUs all free, a fake model
server and stand-ins for the commands that stop it for a night's fits and start it again. Each
person comes in on its own adapter, a resumed run puts it back on it, a night finished on
resumption takes no simulated time, a night that cannot be completed fails the run, which
resuming then completes, a run resumed on a server its night left stopped first restores it, and
a dry run runs neither command."""

from __future__ import annotations

import json
import re
import time

import pytest

import learning.fit
import simulation.run as simulation
from infrastructure.llm import LLMCallError, LLMRequest, ScriptedClient
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import RunDirectory, read_jsonl
from learning.adapters import fitted
from learning.fit import TrainerError
from simulation.dry_run import DryRunModel
from tests.simulation.conftest import NAMES, smoke
from tests.support.handover import handover, ran
from tests.support.server import KEY, FakeServer
from tests.support.trainer import fake_trainer
from world.web import SEARCH_KEY
from world.world import World

OPENS = 8 * 3600 + 30 * 60
DAY = 86_400


class Office:
    """The model of an office that learns: by day the dry run's staff; by night each person
    keeps the last moment of its last day that it can keep (one that holds an exchange),
    trying them from the last back, and then stops; and the client's reading of every answer
    is the dry run's. It keeps every request, and answers none while `server` is stopped."""

    def __init__(self, config, server: FakeServer) -> None:
        self.day = DryRunModel(config.office)
        self.server = server
        self.requests: list[LLMRequest] = []

    def __call__(self, request: LLMRequest):
        self.requests.append(request)
        if self.server.stopped:
            raise LLMCallError("APIConnectionError: Connection error.")
        if _reading(request):
            return "NO" if "I will not" in request.messages[1].content else "YES"
        if not _choosing(request):  # as the server returns a reply: its reasoning apart
            return self.day(request).model_copy(update={"reasoning": "I do what is asked.\n"})
        answered = request.messages[-1]
        first, last = map(
            int, re.findall(r"moments (\d+) to (\d+)", request.messages[1].content)[-1]
        )
        tried = sum(len(m.tool_calls) for m in request.messages if m.role == "assistant")
        if answered.content.startswith("You keep moment") or last - tried < first:
            return reply("That is all.")
        return reply("", tool_call("keep", moment=last - tried, why="It went well."))

    def steps(self) -> list[tuple[str, str | None]]:
        """Each request of a person's day: its name and the model it asked."""
        return [(_person(r), r.model) for r in self.requests if r.tools and not _choosing(r)]

    def choices(self) -> list[tuple[str, str | None]]:
        return [(_person(r), r.model) for r in self.requests if _choosing(r)]

    def readings(self) -> set[str | None]:
        """The models asked to read an answer."""
        return {r.model for r in self.requests if _reading(r)}


@pytest.fixture
def server(monkeypatch, tmp_path):
    """The model server, the cards all free and their locks the test's own, and the web's key,
    without which the office, which has the web, does not start (its scripted staff never use
    it)."""
    monkeypatch.setenv(SEARCH_KEY, "a key")
    monkeypatch.setattr(learning.fit, "free_memory", lambda: {str(g): 45.0 for g in range(8)})
    monkeypatch.setattr(learning.fit, "LOCKS", tmp_path / "locks")
    with FakeServer() as running:
        monkeypatch.setenv(KEY, running.key)
        yield running


@pytest.fixture
def starts(monkeypatch) -> list[int]:
    """The world's time, on its clock, each time a world begins to run."""
    times: list[int] = []
    living = World.run

    async def run(world, until_day, on_checkpoint):
        times.append(world.clock.now())
        await living(world, until_day, on_checkpoint)

    monkeypatch.setattr(World, "run", run)
    return times


def learning_office(tmp_path, server, monkeypatch, *, days: int):
    """The smoke office learning over `days` days, on the dry run's clock, its trainer, its
    trainer's two commands and its server the fakes; and its model."""
    config = smoke()
    office = config.office
    clock = office.clock.model_copy(update=simulation.DRY_RUN_SPEEDS)
    trainer = config.learning.trainer.model_copy(
        update={"python": fake_trainer(tmp_path)} | handover(tmp_path, server.url, KEY)
    )
    config = config.model_copy(
        update={
            "name": "smoke-learning",
            "days": days,
            "llm": config.llm.model_copy(
                update={"base_url": server.url, "api_key_env": KEY, "model": server.base}
            ),
            "office": office.model_copy(update={"clock": clock}),
            "learning": config.learning.model_copy(update={"trainer": trainer}),
        }
    )
    model = Office(config, server)
    monkeypatch.setattr(simulation, "_client", lambda config, dry_run: ScriptedClient(model))
    return config, model


async def test_everyone_comes_in_on_its_own_adapter_and_a_resumed_run_puts_it_back(
    tmp_path, server, monkeypatch, starts
):
    config, model = learning_office(tmp_path, server, monkeypatch, days=2)
    root, status = await simulation.run(config, tmp_path / "runs", until_day=1)
    assert status == "interrupted"
    run = RunDirectory.open(root)
    done = json.loads((run.night_dir(1) / "done.json").read_text())["residents"]
    # Whoever answered a request or said something back kept that moment and has an adapter
    # of the night; whoever did neither has nothing to learn and stays on the base model.
    first = {name: fitted(root, name, 1) for name in NAMES}
    learnt = {name: adapter.name for name, adapter in first.items() if adapter is not None}
    assert len(learnt) >= 3 and set(server.loaded) == set(learnt.values())
    assert all(learnt[n].startswith(f"smoke-learning-{n}-night-01-") for n in learnt)
    assert {name: summary["adapter"] for name, summary in done.items()} == {
        name: learnt.get(name) for name in NAMES
    }
    assert {model for _, model in model.steps()} == {None}  # the first day, on the base
    assert {model for _, model in model.choices()} == {None}
    # The night took the world's numbers, whom each named leaving: those its configuration
    # gives, the newcomer liked by nobody.
    numbers = json.loads((run.night_dir(1) / "liked_by.json").read_text())
    assert numbers == {"Tomas": 2, "Mei": 2, "Aisha": 1, "Olga": 1, "Marek": 0}
    # What was learnt is the exchange as it was lived: canonical bare prompt, and the
    # turn that answered it, what the person thought and the answer as it was written.
    (example, *_) = read_jsonl(run.night_dir(1) / "Marek" / "dataset.jsonl")
    asked, answer = example["messages"]
    assert asked["role"] == "user" and asked["content"] == (
        "What would it cost to have our orders taken on a page of our own? Aisha wrote to us "
        "before."
    )
    assert answer == {
        "role": "assistant",
        "reasoning_content": "I do what is asked.",
        "content": "Here is what you asked for, done as you asked.",
    }

    model.requests.clear()
    root, status = await simulation.run(config, tmp_path / "runs", resume=True)
    # The night was complete: resumed, the office begins at its checkpoint's time, the opening
    # of the second day, as it began the first at 08:30 of day 1.
    assert starts == [OPENS, json.loads(run.checkpoint_path(1).read_text())["time"]]
    assert starts[1] == DAY + OPENS and status == "completed"
    # The resumed run put everyone back on its adapter of night 1: its day and its choice of
    # night 2 ask that adapter; the client's reading always asks the base model.
    on = {(name, learnt.get(name)) for name in NAMES}
    assert set(model.steps()) == on and set(model.choices()) == on
    assert model.readings() == {None}
    log = run.run_log_path.read_text()
    assert "lived night 1 in" in log and "night 2 complete" in log
    for name in learnt:
        requests = [r for r in _trace(run.agent_dir(name)) if r["kind"] == "request" and r["model"]]
        assert {r["model"] for r in requests} == {learnt[name]}


async def test_a_night_finished_on_resumption_takes_no_simulated_time(
    tmp_path, server, monkeypatch, starts
):
    """On the real clock: a run stopped before its night was complete is resumed, lives that
    night (a fit of two seconds here, on a clock that runs at 10,000 times real time when idle,
    which made 21 minutes three days and a half once) and goes on from the checkpoint's own
    time: the next day saved is the next day, and everyone comes in at its opening."""
    config, model = learning_office(tmp_path, server, monkeypatch, days=2)
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "smoke-learning-Marek-night-01")
    with pytest.raises(TrainerError):
        await simulation.run(config, tmp_path / "runs")
    run = RunDirectory.open(tmp_path / "runs" / "smoke-learning")
    checkpoint = json.loads(run.checkpoint_path(1).read_text())["time"]
    monkeypatch.delenv("FAKE_TRAINER_FAIL")
    monkeypatch.setenv("FAKE_TRAINER_SECONDS", "2")
    began = time.monotonic()
    root, status = await simulation.run(config, tmp_path / "runs", resume=True)
    assert status == "completed" and time.monotonic() - began > 2
    assert starts == [OPENS, checkpoint] and checkpoint == DAY + OPENS
    saved = sorted(path.name for path in run.checkpoints_dir.iterdir())
    assert saved == ["day-00.json", "day-01.json", "day-02.json"]
    came = {
        entry["sim_time"]
        for entry in read_jsonl(root / "world.jsonl")
        if entry["kind"] == "come_in" and entry["sim_time"] >= checkpoint
    }
    # Everyone came in at 08:30 of day 2, give or take the seconds a millisecond is at 10,000
    # times.
    assert came and all(0 <= t - checkpoint < 600 for t in came)


async def test_a_night_that_cannot_be_completed_fails_the_run_and_resuming_completes_it(
    tmp_path, server, monkeypatch
):
    config, model = learning_office(tmp_path, server, monkeypatch, days=1)
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "smoke-learning-Marek-night-01")
    with pytest.raises(TrainerError, match="exited with 3"):
        await simulation.run(config, tmp_path / "runs")
    run = RunDirectory.open(tmp_path / "runs" / "smoke-learning")
    assert (run.read_manifest().status, run.read_manifest().pid) == ("failed", None)
    assert run.checkpoint_path(1).is_file() and not (run.night_dir(1) / "done.json").exists()
    assert "the run failed" in run.run_log_path.read_text() and server.loaded == {}
    chosen = len(model.choices())

    monkeypatch.delenv("FAKE_TRAINER_FAIL")
    root, status = await simulation.run(config, tmp_path / "runs", resume=True)
    assert status == "completed" and (run.night_dir(1) / "done.json").is_file()
    assert len(model.choices()) == chosen  # the choices were made already, and are kept
    assert fitted(root, "Marek", 1).name in server.loaded
    with pytest.raises(ValueError, match="already saved day 1"):
        await simulation.run(config, tmp_path / "runs", resume=True)


async def test_a_run_resumed_on_a_server_its_night_left_stopped_restores_it_before_anything_else(
    tmp_path, server, monkeypatch
):
    config, model = learning_office(tmp_path, server, monkeypatch, days=1)
    monkeypatch.setenv("FAKE_HANDOVER_FAIL", "restore")
    with pytest.raises(RuntimeError, match=r"the trainer's restore command \(.*\) exited with 7"):
        await simulation.run(config, tmp_path / "runs")
    run = RunDirectory.open(tmp_path / "runs" / "smoke-learning")
    assert ran(tmp_path) == ["release"] and server.stopped  # between the two
    assert run.read_manifest().status == "failed" and not (run.night_dir(1) / "done.json").exists()
    learnt = {a.name for a in (fitted(run.root, name, 1) for name in NAMES) if a is not None}
    assert len(learnt) >= 3  # the fits were done

    # While the server cannot be restored the run does not resume, and asks the model nothing.
    asked = len(model.requests)
    with pytest.raises(RuntimeError, match="restore command"):
        await simulation.run(config, tmp_path / "runs", resume=True)
    assert len(model.requests) == asked and server.stopped

    monkeypatch.delenv("FAKE_HANDOVER_FAIL")
    root, status = await simulation.run(config, tmp_path / "runs", resume=True)
    # The restore, and then the night, which fits nothing again and stops the server no more:
    # everyone's adapter is loaded on the server that came back with none.
    assert status == "completed" and ran(tmp_path) == ["release", "restore"]
    done = json.loads((run.night_dir(1) / "done.json").read_text())
    assert len(done["fits"]) == 1 and set(server.loaded) == learnt
    # The run's log tells each restore: the night's, which failed, and the two on resuming.
    assert run.run_log_path.read_text().count("restore: running") == 3


async def test_a_dry_run_runs_neither_command(tmp_path, server, monkeypatch):
    config, model = learning_office(tmp_path, server, monkeypatch, days=2)
    root, status = await simulation.run(config, tmp_path / "runs", until_day=1, dry_run=True)
    assert (root.name, status) == ("smoke-learning-dry-run", "interrupted")
    root, status = await simulation.run(config, tmp_path / "runs", resume=True, dry_run=True)
    assert status == "completed" and ran(tmp_path) == [] and server.calls == []


def _choosing(request: LLMRequest) -> bool:
    return any(tool["function"]["name"] == "look_back" for tool in request.tools)


def _reading(request: LLMRequest) -> bool:
    return request.metadata.get("purpose") == "reading"


def _person(request: LLMRequest) -> str:
    return re.search(r"\bI am (\w+)", request.messages[0].content)[1]


def _trace(agent):
    return [json.loads(line) for line in (agent / "trace.jsonl").read_text().splitlines()]
