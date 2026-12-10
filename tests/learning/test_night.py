"""The night end to end on working days written by hand, with the scripted model, the fake
trainer, a fake model server and every GPU free: each person from its choice to its own adapter,
every night's fitted from the base on everything the person has kept so far, and nobody's who
kept nothing that night; a night broken off completed doing only what is missing and fitting
nothing twice; a night whose adapters are not those recorded refused; two runs on one server, or
a run made again, each served its own adapters; and a night whose server holds the cards handing
them over for its fits and taking them back, with stand-ins for the two commands."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from datetime import date

import pytest
from pydantic import ValidationError

import learning.fit
import learning.night
from agent.directory import AgentDirectory
from agent.runtime import RuntimeConfig
from infrastructure.llm import LLMCallError, LLMConfig, LLMRequest, ScriptedClient
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import RunDirectory, read_jsonl
from learning.adapters import TRAINING, adapter_for, fitted
from learning.config import LearningConfig, TrainerConfig
from learning.fit import TrainerError
from learning.night import Nights, restore
from tests.learning.office import THOUGHT, a_day, person
from tests.support.handover import handover, ran
from tests.support.server import KEY, FakeServer
from tests.support.trainer import fake_trainer

START = date(2026, 3, 2)


class Model:
    """The scripted model of the nights: each person's choice from its own list of replies, the
    person known by the name its account of itself gives. As the server does, it refuses a
    request for an adapter `server` has not loaded, and every request while `server` is
    stopped."""

    def __init__(self, server: FakeServer) -> None:
        self.server = server
        self.plans: dict[str, list] = {}
        self.requests: list[LLMRequest] = []
        self.client = ScriptedClient(self._answer)

    def choices(self, name: str) -> list[LLMRequest]:
        return [r for r in self.requests if _person(r) == name]

    def _answer(self, request: LLMRequest):
        self.requests.append(request)
        if self.server.stopped:
            raise LLMCallError("APIConnectionError: Connection error.")
        if request.model is not None and request.model not in self.server.loaded:
            raise LLMCallError(f"NotFoundError: The model `{request.model}` does not exist.")
        planned = self.plans[_person(request)].pop(0)
        if isinstance(planned, BaseException):
            raise planned
        return planned


@pytest.fixture
def server(monkeypatch):
    with FakeServer() as running:
        monkeypatch.setenv(KEY, running.key)
        yield running


@pytest.fixture
def record(tmp_path, monkeypatch):
    """What the fake trainer was asked, each time it ran."""
    path = tmp_path / "trainer.jsonl"
    monkeypatch.setenv("FAKE_TRAINER_RECORD", str(path))
    return lambda: list(read_jsonl(path)) if path.exists() else []


@pytest.fixture(autouse=True)
def gpus(tmp_path, monkeypatch):
    monkeypatch.setattr(learning.fit, "free_memory", lambda: {str(g): 45.0 for g in range(8)})
    monkeypatch.setattr(learning.fit, "LOCKS", tmp_path / "locks")


def office(tmp_path, name: str = "office") -> RunDirectory:
    """The run `name` of Ana and Ben, its first working day done."""
    run = RunDirectory.create(tmp_path / "runs", name, config=LearningConfig(), code_revision="t")
    for someone in ("Ana", "Ben"):
        person(run.agent_dir(someone), background=f"I am {someone}, and I work at the firm.")
    work(run, 1)
    return run


def work(run: RunDirectory, day: int) -> None:
    a_day(AgentDirectory(run.agent_dir("Ana")), day, colleague="Ben")
    a_day(AgentDirectory(run.agent_dir("Ben")), day, colleague="Ana")


def nights(run, server, tmp_path, model, **trainer) -> Nights:
    """The nights of `run`, fitting on card 5 unless `trainer` says otherwise."""
    trainer = TrainerConfig(
        python=fake_trainer(tmp_path), base="/models/base", **{"gpus": (5,)} | trainer
    )
    return Nights(
        run,
        LearningConfig(enabled=True, keep_per_night=2, trainer=trainer),
        llm=LLMConfig(base_url=server.url, api_key_env=KEY, model="served", replicas=2),
        runtime=RuntimeConfig(model_attempts=1, reasoning_effort="low"),
        client=model.client,
        people=("Ana", "Ben"),
        start_date=START,
    )


def keeps(*moments: int, why: str | None = None):
    calls = [tool_call("keep", moment=m, **({"why": why} if why else {})) for m in moments]
    return [reply("", *calls), reply("That is all.")] if moments else [reply("Not tonight.")]


def served(run, name, night) -> str:
    """The name on the server of the adapter fitted for `name` on `night`."""
    return fitted(run.root, name, night).name


def read(run, night, name, file):
    return json.loads((run.night_dir(night) / name / file).read_text())


def lines(run, night, name, file):
    return list(read_jsonl(run.night_dir(night) / name / file))


def jobs(record) -> list[list[dict]]:
    return [r["spec"]["jobs"] for r in record()]


async def test_each_night_fits_whoever_kept_something_from_the_base_on_all_it_has_kept_so_far(
    tmp_path, server, record
):
    run, model = office(tmp_path), Model(server)
    night = nights(run, server, tmp_path, model)
    model.plans = {"Ana": keeps(1, 2, why="Ben was there."), "Ben": keeps(2)}
    switched: list[dict] = []
    await night.live(1, lambda: {"Ana": 2, "Ben": 0, "Cy": 9}, switched.append)

    assert json.loads((run.night_dir(1) / "liked_by.json").read_text()) == {"Ana": 2, "Ben": 0}
    assert read(run, 1, "Ana", "kept.json") == {
        "ended": "done", "replies": 2,
        "kept": [{"moment": 1, "day": 1, "why": "Ben was there."},
                 {"moment": 2, "day": 1, "why": "Ben was there."}],
    }  # fmt: skip
    made = read(run, 1, "Ana", "examples.json")
    assert [(e["moment"], e["request"]) for e in made["examples"]] == [(1, "r1"), (2, None)]
    assert made["examples"][0]["messages"][1]["reasoning_content"] == THOUGHT.format(day=1)
    assert made["examples"][1]["messages"] == [
        {"role": "user", "content": "Ben said to you: “Lunch at one, day 1?”"},
        {"role": "assistant", "reasoning_content": "", "content": "Yes, at one."},
    ]
    assert lines(run, 1, "Ana", "dataset.jsonl") == [
        {"messages": e["messages"]} for e in made["examples"]
    ]
    assert lines(run, 1, "Ana", "provenance.jsonl") == [
        {"moment": 1, "day": 1, "request": "r1", "night": 1, "why": "Ben was there."},
        {"moment": 2, "day": 1, "request": None, "night": 1, "why": "Ben was there."},
    ]
    (first,) = jobs(record)
    adapter = {name: run.adapter_dir(name, 1).resolve() for name in ("Ana", "Ben")}
    assert first == [
        {"name": f"office-{name}-night-01", "out": str(adapter[name]),
         "dataset": str((run.night_dir(1) / name / "dataset.jsonl").resolve())}
        for name in ("Ana", "Ben")
    ]  # a name, an output and a dataset: a job has nothing to go on from  # fmt: skip
    # The examples are rendered at the effort the people are asked at: the run's, and no other.
    assert [r["spec"]["reasoning_effort"] for r in record()] == ["low"]
    ana_1, ben_1 = served(run, "Ana", 1), served(run, "Ben", 1)
    assert re.fullmatch(r"office-Ana-night-01-[0-9a-f]{8}", ana_1)
    assert switched == [{"Ana": ana_1, "Ben": ben_1}]
    done = json.loads((run.night_dir(1) / "done.json").read_text())
    trained = json.loads((adapter["Ana"] / "training.json").read_text())
    assert done["residents"]["Ana"] == {
        "ended": "done", "replies": 2, "kept": 2, "examples": 2, "fitted": True,
        "fit_seconds": trained["wall_seconds"], "shortened": [], "cut": [], "dropped": [],
        "adapter": ana_1,
    }  # fmt: skip
    assert [r.model for r in model.choices("Ana")] == [None, None]  # the base, the first night

    work(run, 2)
    model.plans = {"Ana": keeps(4), "Ben": keeps()}
    await night.live(2, lambda: {"Ana": 3, "Ben": 1}, switched.append)

    assert {r.model for r in model.choices("Ana")[2:]} == {ana_1}  # she chooses on last night's
    # Her dataset is everything she has kept, night 1's as that night stored it and then
    # tonight's, and the job that fits it names no adapter: it is fitted from the base.
    kept = [e for n in (1, 2) for e in read(run, n, "Ana", "examples.json")["examples"]]
    assert lines(run, 2, "Ana", "dataset.jsonl") == [{"messages": e["messages"]} for e in kept]
    provenance = lines(run, 2, "Ana", "provenance.jsonl")
    assert [(p["night"], p["moment"]) for p in provenance] == [(1, 1), (1, 2), (2, 4)]
    assert jobs(record)[1] == [  # Ana's alone
        {"name": "office-Ana-night-02", "out": str(run.adapter_dir("Ana", 2).resolve()),
         "dataset": str((run.night_dir(2) / "Ana" / "dataset.jsonl").resolve())}
    ]  # fmt: skip
    ana_2 = served(run, "Ana", 2)
    # Ben kept nothing: no dataset, no fit, and he wakes on the adapter he had.
    assert not (run.night_dir(2) / "Ben" / "dataset.jsonl").exists()
    assert switched[-1] == {"Ana": ana_2, "Ben": ben_1}
    assert set(server.loaded) == {ana_2, ben_1}  # Ana's of night 1 let go
    ben = json.loads((run.night_dir(2) / "done.json").read_text())["residents"]["Ben"]
    assert (ben["examples"], ben["fitted"], ben["adapter"]) == (0, False, ben_1)
    assert adapter_for(run.root, "Ana", 1) == adapter["Ana"]
    assert adapter_for(run.root, "Ana", 2) == run.adapter_dir("Ana", 2).resolve()
    assert adapter_for(run.root, "Ben", 2) == adapter["Ben"]

    # A night later Ben keeps again: his dataset is what he kept on nights 1 and 3.
    work(run, 3)
    model.plans = {"Ana": keeps(), "Ben": keeps(7)}
    await night.live(3, lambda: {"Ana": 3, "Ben": 2}, switched.append)
    provenance = lines(run, 3, "Ben", "provenance.jsonl")
    assert [(p["night"], p["moment"]) for p in provenance] == [(1, 2), (3, 7)]
    assert [[j["name"] for j in js] for js in jobs(record)[2:]] == [["office-Ben-night-03"]]
    assert switched[-1] == {"Ana": ana_2, "Ben": served(run, "Ben", 3)}


async def test_a_night_broken_off_is_completed_doing_only_what_is_missing_and_fits_nothing_twice(
    tmp_path, server, record, monkeypatch
):
    run, model = office(tmp_path), Model(server)
    night = nights(run, server, tmp_path, model)
    model.plans = {"Ana": keeps(1, 2), "Ben": keeps(2)}
    await night.live(1, lambda: {"Ana": 1, "Ben": 1}, dict)
    first = {name: served(run, name, 1) for name in ("Ana", "Ben")}
    work(run, 2)

    switched: list[dict] = []
    model.plans = {"Ana": keeps(4), "Ben": [LLMCallError("down")]}
    with pytest.raises(LLMCallError, match="down"):  # Ben's choice could not be made
        await night.live(2, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    written = (run.night_dir(2) / "Ana" / "dataset.jsonl").read_bytes()
    assert not (run.night_dir(2) / "Ben" / "kept.json").exists() and len(record()) == 1

    asked = len(model.requests)
    model.plans = {"Ben": keeps(5)}
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "office-Ben-night-02")
    with pytest.raises(  # the first trainer fitted Ana's; Ben's failed in it and two more
        TrainerError, match=r"office-Ben-night-02 was not fitted by 3 trainers"
    ):
        await night.live(2, lambda: {"Ana": 5, "Ben": 5}, switched.append)
    assert [_person(r) for r in model.requests[asked:]] == ["Ben", "Ben"]
    assert (run.night_dir(2) / "Ana" / "dataset.jsonl").read_bytes() == written  # alike
    assert [[j["name"] for j in js] for js in jobs(record)[1:]] == [
        ["office-Ana-night-02", "office-Ben-night-02"], ["office-Ben-night-02"],
        ["office-Ben-night-02"],
    ]  # fmt: skip
    assert switched == [] and not (run.night_dir(2) / "done.json").exists()
    assert adapter_for(run.root, "Ana", 2) == adapter_for(run.root, "Ana", 1)  # not complete

    monkeypatch.delenv("FAKE_TRAINER_FAIL")
    asked = len(model.requests)
    await night.live(2, lambda: {"Ana": 9, "Ben": 9}, switched.append)
    assert len(model.requests) == asked  # nothing asked again
    (again,) = jobs(record)[4:]  # Ben's alone: Ana's of tonight is complete, and not fitted twice
    assert [j["name"] for j in again] == ["office-Ben-night-02"]
    done = json.loads((run.night_dir(2) / "done.json").read_text())
    assert [s["start"] for s in done["fits"]] == [1, 2, 3, 4]
    names = {name: served(run, name, 2) for name in ("Ana", "Ben")}
    assert switched == [names] and set(server.loaded) == set(names.values())
    assert json.loads((run.night_dir(2) / "liked_by.json").read_text()) == {"Ana": 1, "Ben": 1}
    assert {name: served(run, name, 1) for name in ("Ana", "Ben")} == first

    # A complete night is never done again: it only puts everyone back on its adapters, as a run
    # resumed after it needs, loading what the server has lost.
    server.loaded.clear()
    await night.live(2, lambda: pytest.fail("the numbers asked again"), switched.append)
    assert len(model.requests) == asked and len(jobs(record)) == 5
    assert switched[-1] == names and set(server.loaded) == set(names.values())

    # An adapter gone, nobody is put on another as if it were not.
    shutil.move(run.adapter_dir("Ana", 2), tmp_path / "set-aside")
    message = r"night 2 recorded Ana waking on office-Ana-night-02-\w+, but its adapters give "
    with pytest.raises(RuntimeError, match=message + r"office-Ana-night-01-\w+"):
        await night.live(2, lambda: {}, switched.append)
    work(run, 3)
    with pytest.raises(RuntimeError, match=message):
        await night.live(3, lambda: pytest.fail("the numbers asked"), switched.append)
    assert len(model.requests) == asked and len(jobs(record)) == 5


async def test_a_night_after_a_gap_in_the_nights_stops_the_run_naming_the_missing_night(
    tmp_path, server, record
):
    run, model = office(tmp_path), Model(server)
    work(run, 2)
    with pytest.raises(RuntimeError, match=r"night 2 cannot be lived: night 1 was never completed"):
        await nights(run, server, tmp_path, model).live(2, lambda: {"Ana": 1, "Ben": 1}, dict)
    assert model.requests == [] and not run.night_dir(2).exists()  # nothing was begun


async def test_two_runs_on_one_server_each_load_ask_and_let_go_only_their_own_adapters(
    tmp_path, server, record
):
    model = Model(server)
    runs = {name: office(tmp_path, name) for name in ("office", "quiet")}
    for run in runs.values():
        model.plans = {"Ana": keeps(1), "Ben": keeps(2)}
        await nights(run, server, tmp_path, model).live(1, lambda: {"Ana": 1, "Ben": 1}, dict)
    quiet = {served(runs["quiet"], name, 1) for name in ("Ana", "Ben")}
    office_1 = {name: served(runs["office"], name, 1) for name in ("Ana", "Ben")}
    assert all(n.startswith("quiet-") for n in quiet) and set(server.loaded) == quiet | set(
        office_1.values()
    )

    work(runs["office"], 2)
    model.plans = {"Ana": keeps(4), "Ben": keeps(5)}
    asked = len(model.requests)
    switched: list[dict] = []
    await nights(runs["office"], server, tmp_path, model).live(
        2, lambda: {"Ana": 1, "Ben": 1}, switched.append
    )
    assert {r.model for r in model.requests[asked:]} == set(office_1.values())
    office_2 = {name: served(runs["office"], name, 2) for name in ("Ana", "Ben")}
    assert switched == [office_2] and set(server.loaded) == quiet | set(office_2.values())


async def test_a_run_made_again_under_its_name_is_served_its_own_adapters_not_the_old(
    tmp_path, server, record
):
    run, model = office(tmp_path), Model(server)
    model.plans = {"Ana": keeps(1), "Ben": keeps()}
    await nights(run, server, tmp_path, model).live(1, lambda: {"Ana": 1, "Ben": 1}, dict)
    old = fitted(run.root, "Ana", 1)

    shutil.rmtree(run.root)  # made again in its place, while the server keeps what it loaded
    run = office(tmp_path)
    model.plans = {"Ana": keeps(1, 2), "Ben": keeps()}
    switched: list[dict] = []
    await nights(run, server, tmp_path, model).live(
        1, lambda: {"Ana": 1, "Ben": 1}, switched.append
    )
    new = fitted(run.root, "Ana", 1)
    assert new.path == old.path and new.name != old.name
    assert server.loaded == {old.name: str(old.path), new.name: str(new.path)}
    assert switched == [{"Ana": new.name, "Ben": None}]

    # The name is of all the adapter was fitted from: fitted on the same exchanges rendered at
    # another reasoning effort, it would be another adapter.
    training = new.path / TRAINING
    record = json.loads(training.read_text())
    training.write_text(json.dumps(record | {"reasoning_effort": "medium"}))
    assert fitted(run.root, "Ana", 1).name != new.name


async def test_a_night_hands_the_cards_over_for_its_fits_and_loads_everyone_on_the_server_restored(
    tmp_path, server, record, monkeypatch
):
    """The server holds both cards: they have room only while it is stopped, and a fit that
    finds none fails at once. The model answers only while the server runs."""
    monkeypatch.setattr(
        learning.fit, "free_memory", lambda: dict.fromkeys("56", 45.0 if server.stopped else 5.0)
    )
    run, model = office(tmp_path), Model(server)
    commands = handover(tmp_path, server.url, KEY)
    night = nights(run, server, tmp_path, model, gpus=(6, 5), patience_minutes=0, **commands)

    def since_release() -> list[str]:
        """What the server was asked from its last stop on, without the listings and probes."""
        paths = [path for _, path, _, _ in server.calls]
        last = len(paths) - 1 - paths[::-1].index("/stop")
        return [path for path in paths[last:] if not path.endswith(("/models", "/completions"))]

    model.plans = {"Ana": keeps(1, 2), "Ben": keeps(2)}
    await night.live(1, lambda: {"Ana": 1, "Ben": 1}, dict)
    # The choices, the release, the fits on both cards at once, the restore, and both loaded.
    assert ran(tmp_path) == ["release", "restore"] and not server.stopped
    assert sorted(r["cuda"] for r in record()) == ["5", "6"]
    assert since_release() == ["/stop", "/start", *["/v1/load_lora_adapter"] * 2]
    ana_1, ben_1 = served(run, "Ana", 1), served(run, "Ben", 1)
    assert set(server.loaded) == {ana_1, ben_1}

    # Ben keeps nothing: the server comes back without his adapter, and he is loaded on it again.
    work(run, 2)
    model.plans = {"Ana": keeps(4), "Ben": keeps()}
    switched: list[dict] = []
    await night.live(2, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    assert ran(tmp_path) == ["release", "restore"] * 2 and len(record()) == 3
    assert since_release() == ["/stop", "/start", *["/v1/load_lora_adapter"] * 2]
    ana_2 = served(run, "Ana", 2)
    assert switched == [{"Ana": ana_2, "Ben": ben_1}] and set(server.loaded) == {ana_2, ben_1}

    # Nobody keeps anything: nothing is fitted, and the server is left running.
    work(run, 3)
    model.plans = {"Ana": keeps(), "Ben": keeps()}
    await night.live(3, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    assert ran(tmp_path) == ["release", "restore"] * 2 and len(record()) == 3
    assert switched[-1] == {"Ana": ana_2, "Ben": ben_1} and set(server.loaded) == {ana_2, ben_1}


async def test_a_command_that_fails_or_does_not_end_fails_the_night_and_restore_follows_any_release(
    tmp_path, server, record, monkeypatch
):
    run, model = office(tmp_path), Model(server)
    trainer = handover(tmp_path, server.url, KEY)
    night = nights(run, server, tmp_path, model, **trainer)
    model.plans = {"Ana": keeps(1), "Ben": keeps(2)}
    switched: list[dict] = []

    async def live() -> None:
        await night.live(1, lambda: {"Ana": 1, "Ben": 1}, switched.append)

    # The release fails: nothing is fitted, and the server is made sure of before the night fails.
    monkeypatch.setenv("FAKE_HANDOVER_FAIL", "release")
    failed = r"the trainer's release command \(.*handover.py release .*\) exited with 7; it said: "
    with pytest.raises(RuntimeError, match=failed + "the server would not stop"):
        await live()
    assert ran(tmp_path) == ["restore"] and record() == [] and not server.stopped

    # It does not end: it is killed when its time is up, and the night fails then.
    with monkeypatch.context() as patch:
        patch.setenv("FAKE_HANDOVER_HANG", "release")
        patch.setattr(learning.night, "COMMAND_SECONDS", 2)
        began = time.monotonic()
        with pytest.raises(RuntimeError, match=r"release command \(.*\) did not end within 2 s"):
            await live()
        assert time.monotonic() - began < 30 and ran(tmp_path) == ["restore"] * 2

    # A fit fails: the server is restored all the same.
    monkeypatch.delenv("FAKE_HANDOVER_FAIL")
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "office-Ben-night-01")
    with pytest.raises(TrainerError, match="office-Ben-night-01 was not fitted by 3 trainers"):
        await live()
    assert ran(tmp_path)[2:] == ["release", "restore"] and not server.stopped

    # The restore fails once Ben's is fitted too: the night fails with the server stopped, and
    # lived again so it fails, since nobody's adapter can be loaded.
    monkeypatch.delenv("FAKE_TRAINER_FAIL")
    monkeypatch.setenv("FAKE_HANDOVER_FAIL", "restore")
    with pytest.raises(RuntimeError, match=r"restore command \(.*\) exited with 7; it said: the"):
        await live()
    assert ran(tmp_path)[4:] == ["release"] and server.stopped
    assert fitted(run.root, "Ben", 1) is not None and len(record()) == 4
    monkeypatch.delenv("FAKE_HANDOVER_FAIL")
    with pytest.raises(LLMCallError, match="503"):
        await live()
    assert switched == [] and not (run.night_dir(1) / "done.json").exists()

    # As a resumed run does: the restore first, then the night, which has nothing left to fit and
    # stops the server no more.
    await restore(TrainerConfig(python=fake_trainer(tmp_path), base="b", gpus=(5,), **trainer))
    await live()
    assert ran(tmp_path)[4:] == ["release", "restore"] and len(record()) == 4
    names = {name: served(run, name, 1) for name in ("Ana", "Ben")}
    assert switched == [names] and set(server.loaded) == set(names.values())


async def test_a_night_stopped_during_its_fits_restores_the_server_before_it_ends(
    tmp_path, server, record, monkeypatch
):
    run, model = office(tmp_path), Model(server)
    night = nights(run, server, tmp_path, model, **handover(tmp_path, server.url, KEY))
    model.plans = {"Ana": keeps(1), "Ben": keeps(2)}
    monkeypatch.setenv("FAKE_TRAINER_SECONDS", "60")
    living = asyncio.create_task(night.live(1, lambda: {"Ana": 1, "Ben": 1}, dict))
    while not record():  # the trainer has begun, on the cards released
        await asyncio.sleep(0.05)
    living.cancel()  # as a run that is stopped cancels its night
    with pytest.raises(asyncio.CancelledError):
        await living
    assert ran(tmp_path) == ["release", "restore"] and not server.stopped
    assert not (run.night_dir(1) / "done.json").exists()


def test_the_two_commands_are_named_together_or_not_at_all():
    with pytest.raises(ValidationError, match="named together or not at all"):
        TrainerConfig(python="/usr/bin/python3", base="/models/base", gpus=(5,), release=("true",))
    with pytest.raises(ValidationError, match="restore"):
        TrainerConfig(python="/usr/bin/python3", base="b", gpus=(5,), release=("true",), restore=())


def _person(request: LLMRequest) -> str:
    return re.search(r"\bI am (\w+)", request.messages[0].content)[1]
