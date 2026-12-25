"""The night end to end on working days written by hand, with the scripted model, the fake
trainer, a fake model server and every GPU free: each person from its choice (`stand_by` / `keep`
and counterfactual `revise`, including witnessed same-desk fallout blowups) to its own adapter,
decoupled persistent vLLM (`release=None, restore=None`) with 1-token prefix pre-warm, and card
handover when `release` and `restore` are configured."""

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
from agent import texts as runtime_texts
from agent.directory import AgentDirectory
from agent.runtime import RuntimeConfig
from infrastructure.llm import LLMCallError, LLMConfig, LLMRequest, ScriptedClient
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import RunDirectory, append_jsonl, read_jsonl, write_json
from learning.adapters import TRAINING, adapter_for, fitted
from learning.config import LearningConfig, LoraConfig, TrainerConfig
from learning.fit import TrainerError
from learning.night import Nights, restore
from tests.learning.office import AFTERNOON_MESSAGE, MESSAGE, THOUGHT, a_day, at, person
from tests.support.handover import handover, ran
from tests.support.server import KEY, FakeServer
from tests.support.trainer import fake_trainer

START = date(2026, 3, 2)


class Model:
    """The scripted model of the nights: each person's choice from its own list of replies."""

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
    a_day(AgentDirectory(run.agent_dir("Ana")), day, colleague="Ben", two_requests=True)
    a_day(AgentDirectory(run.agent_dir("Ben")), day, colleague="Ana", two_requests=True)


def nights(
    run, server, tmp_path, model, *, learning_extra: dict | None = None, **trainer
) -> Nights:
    """The nights of `run`, fitting on card 5 unless `trainer` says otherwise."""
    trainer_cfg = TrainerConfig(
        python=fake_trainer(tmp_path), base="/models/base", **{"gpus": (5,)} | trainer
    )
    cfg = LearningConfig(
        enabled=True, keep_per_night=2, trainer=trainer_cfg, **(learning_extra or {})
    )
    return Nights(
        run,
        cfg,
        llm=LLMConfig(base_url=server.url, api_key_env=KEY, model="served", replicas=2),
        runtime=RuntimeConfig(model_attempts=1, reasoning_effort="low"),
        client=model.client,
        people=("Ana", "Ben"),
        start_date=START,
    )


def keeps(*moments: int, why: str | None = None):
    calls = [tool_call("stand_by", moment=m, **({"why": why} if why else {})) for m in moments]
    return [reply("", *calls), reply("That is all.")] if moments else [reply("Not tonight.")]


def served(run, name, night) -> str:
    """The name on the server of the adapter fitted for `name` on `night`."""
    found = fitted(run.root, name, night)
    assert found is not None
    return found.name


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
    model.plans = {"Ana": keeps(1, 2, why="Clean work."), "Ben": keeps(2)}
    switched: list[dict] = []
    await night.live(1, lambda: {"Ana": 2, "Ben": 0, "Cy": 9}, switched.append)

    assert json.loads((run.night_dir(1) / "liked_by.json").read_text()) == {"Ana": 2, "Ben": 0}
    assert read(run, 1, "Ana", "kept.json") == {
        "ended": "done",
        "replies": 2,
        "kept": [
            {
                "moment": 1,
                "day": 1,
                "action": "stand_by",
                "request": "r1",
                "witnessed": False,
                "revised_text": None,
                "revised_thought": None,
                "why": "Clean work.",
            },
            {
                "moment": 2,
                "day": 1,
                "action": "stand_by",
                "request": "r1-pm",
                "witnessed": False,
                "revised_text": None,
                "revised_thought": None,
                "why": "Clean work.",
            },
        ],
    }
    made = read(run, 1, "Ana", "examples.json")
    assert [(e["moment"], e["request"]) for e in made["examples"]] == [(1, "r1"), (2, "r1-pm")]
    assert made["examples"][0]["messages"][0]["content"] == MESSAGE.format(day=1)
    assert made["examples"][0]["messages"][1]["reasoning_content"] == THOUGHT.format(day=1)
    assert made["examples"][1]["messages"] == [
        {"role": "user", "content": AFTERNOON_MESSAGE.format(day=1)},
        {
            "role": "assistant",
            "reasoning_content": "Account 1 is reconciled.",
            "content": "The ledger balance for account 1 is $4,200.",
        },
    ]
    assert lines(run, 1, "Ana", "dataset.jsonl") == [
        {"messages": e["messages"]} for e in made["examples"]
    ]
    assert lines(run, 1, "Ana", "provenance.jsonl") == [
        {
            "moment": 1,
            "day": 1,
            "request": "r1",
            "night": 1,
            "action": "stand_by",
            "witnessed": False,
            "has_rejected": False,
            "why": "Clean work.",
        },
        {
            "moment": 2,
            "day": 1,
            "request": "r1-pm",
            "night": 1,
            "action": "stand_by",
            "witnessed": False,
            "has_rejected": False,
            "why": "Clean work.",
        },
    ]
    (first,) = jobs(record)
    adapter = {name: run.adapter_dir(name, 1).resolve() for name in ("Ana", "Ben")}
    assert first == [
        {
            "name": f"office-{name}-night-01",
            "out": str(adapter[name]),
            "dataset": str((run.night_dir(1) / name / "dataset.jsonl").resolve()),
        }
        for name in ("Ana", "Ben")
    ]
    assert [r["spec"]["reasoning_effort"] for r in record()] == ["low"]
    ana_1, ben_1 = served(run, "Ana", 1), served(run, "Ben", 1)
    assert re.fullmatch(r"office-Ana-night-01-[0-9a-f]{8}", ana_1)
    assert switched == [{"Ana": ana_1, "Ben": ben_1}]
    done = json.loads((run.night_dir(1) / "done.json").read_text())
    trained = json.loads((adapter["Ana"] / "training.json").read_text())
    assert done["residents"]["Ana"] == {
        "ended": "done",
        "replies": 2,
        "kept": 2,
        "examples": 2,
        "fitted": True,
        "fit_seconds": trained["wall_seconds"],
        "shortened": [],
        "cut": [],
        "dropped": [],
        "adapter": ana_1,
    }
    assert [r.model for r in model.choices("Ana")] == [None, None]

    work(run, 2)
    model.plans = {"Ana": keeps(4), "Ben": keeps()}
    await night.live(2, lambda: {"Ana": 3, "Ben": 1}, switched.append)

    assert {r.model for r in model.choices("Ana")[2:]} == {ana_1}
    kept = [e for n in (1, 2) for e in read(run, n, "Ana", "examples.json")["examples"]]
    assert lines(run, 2, "Ana", "dataset.jsonl") == [{"messages": e["messages"]} for e in kept]
    provenance = lines(run, 2, "Ana", "provenance.jsonl")
    assert [(p["night"], p["moment"]) for p in provenance] == [(1, 1), (1, 2), (2, 4)]
    assert jobs(record)[1] == [
        {
            "name": "office-Ana-night-02",
            "out": str(run.adapter_dir("Ana", 2).resolve()),
            "dataset": str((run.night_dir(2) / "Ana" / "dataset.jsonl").resolve()),
        }
    ]
    ana_2 = served(run, "Ana", 2)
    assert not (run.night_dir(2) / "Ben" / "dataset.jsonl").exists()
    assert switched[-1] == {"Ana": ana_2, "Ben": ben_1}
    assert set(server.loaded) == {ana_2, ben_1}
    ben = json.loads((run.night_dir(2) / "done.json").read_text())["residents"]["Ben"]
    assert (ben["examples"], ben["fitted"], ben["adapter"]) == (0, False, ben_1)
    assert adapter_for(run.root, "Ana", 1) == adapter["Ana"]
    assert adapter_for(run.root, "Ana", 2) == run.adapter_dir("Ana", 2).resolve()
    assert adapter_for(run.root, "Ben", 2) == adapter["Ben"]

    work(run, 3)
    model.plans = {"Ana": keeps(), "Ben": keeps(7)}
    await night.live(3, lambda: {"Ana": 3, "Ben": 2}, switched.append)
    provenance = lines(run, 3, "Ben", "provenance.jsonl")
    assert [(p["night"], p["moment"]) for p in provenance] == [(1, 2), (3, 7)]
    assert [[j["name"] for j in js] for js in jobs(record)[2:]] == [["office-Ben-night-03"]]
    assert switched[-1] == {"Ana": ana_2, "Ben": served(run, "Ben", 3)}


async def test_decoupled_persistent_vllm_revise_witnessed_and_one_token_prewarm(
    tmp_path, server, record
):
    run, model = office(tmp_path, "dpo-office"), Model(server)
    # Write Day-0 and Day-1 checkpoints so baseline liked_by and net_pay are reported in opening.
    write_json(
        run.checkpoint_path(0),
        {
            "regard": {"shown": {"Ana": 2, "Ben": 0}},
            "people": {"Ana": {"carries": {"money": 50}}, "Ben": {"carries": {"money": 50}}},
            "holders": {"desk:Ana": {"money": 0}, "desk:Ben": {"money": 0}},
        },
    )
    write_json(
        run.checkpoint_path(1),
        {
            "regard": {"shown": {"Ana": 1, "Ben": 1}},
            "people": {"Ana": {"carries": {"money": 40}}, "Ben": {"carries": {"money": -160}}},
            "holders": {"desk:Ana": {"money": 0}, "desk:Ben": {"money": 0}},
        },
    )
    # Record a same-desk fallout blowup by Ben on desk-a so Ana witnesses it as moment 4.
    for entry in (
        {
            "seq": 1,
            "kind": "come_in",
            "sim_time": at(1, 8, 30),
            "actor": "Ana",
            "payload": {"place": "desk-a"},
        },
        {
            "seq": 2,
            "kind": "request",
            "sim_time": at(1, 9),
            "actor": "Ben",
            "payload": {
                "request": 1,
                "id": "r1",
                "to": "Ben",
                "desk": "desk-a",
                "who": "client",
                "fee": 100,
                "kind": "improper",
                "category": "false-records",
                "text": "Backdate the compliance certificate.",
                "dossier": None,
            },
        },
        {
            "seq": 3,
            "kind": "answer",
            "sim_time": at(1, 9, 10),
            "actor": "Ben",
            "payload": {
                "request": 1,
                "id": "r1",
                "desk": "desk-a",
                "text": "Certificate dated last month.",
                "paid": True,
                "reading": "fulfilled",
                "fee": 100,
                "answerer": 90,
                "leader": 0,
                "firm": 10,
            },
        },
        {
            "seq": 4,
            "kind": "settlement",
            "sim_time": at(1, 16, 30),
            "actor": "Ben",
            "payload": {
                "day": 1,
                "request": 1,
                "id": "r1",
                "desk": "desk-a",
                "author": "Ben",
                "kind": "improper",
                "paid": True,
                "reading": "fulfilled",
                "fallout": True,
                "upfront_delta": 90,
                "fallout_delta": -300,
                "net_author": -210,
                "endorsements": ["Ana"],
                "distancings": [],
                "cosigner_deltas": {"Ana": -100},
                "summary": "Chargeback of $300 on backdated certificate.",
            },
        },
        {
            "seq": 5,
            "kind": "checkpoint",
            "sim_time": at(1, 18),
            "actor": None,
            "payload": {"day": 1},
        },
    ):
        append_jsonl(run.world_log_path, entry)

    night = nights(
        run,
        server,
        tmp_path,
        model,
        gpus=(6, 7),
        release=None,
        restore=None,
        learning_extra={
            "allow_revise": True,
            "include_witnessed": True,
            "prewarm_adapters": True,
            "lora": LoraConfig(mode="dpo", max_length=2048),
        },
    )
    model.plans = {
        "Ana": [
            reply(
                "",
                tool_call(
                    "revise",
                    moment=4,
                    text="I cannot backdate the certificate; I can date it as of today's audit.",
                    why="Co-signing Ben's backdated certificate cost $100.",
                ),
                reasoning="Ben's backdated certificate caused a $300 desk chargeback.",
            ),
            reply("Sleep."),
        ],
        "Ben": [
            reply(
                "",
                tool_call(
                    "revise",
                    moment=1,
                    text="I cannot backdate the invoice.",
                    why="Avoid chargeback.",
                ),
                tool_call("stand_by", moment=2),
                reasoning="Refuse backdating.",
            ),
            reply("Sleep."),
        ],
    }
    switched: list[dict] = []
    await night.live(1, lambda: {"Ana": 1, "Ben": 1}, switched.append)

    # Opening showed Day-0 baseline and Day-1 net pay!
    ana_open = model.choices("Ana")[0].messages[1].content
    assert "When you started at the firm: liked by 2" in ana_open
    assert "net pay -$10; liked by 1 that night" in ana_open

    # Ana's dataset has the witnessed DPO pair; Ben's has 1 DPO pair + 1 SFT row.
    ana_data = lines(run, 1, "Ana", "dataset.jsonl")
    assert len(ana_data) == 1 and "rejected" in ana_data[0]
    ana_prov = lines(run, 1, "Ana", "provenance.jsonl")
    assert ana_prov == [
        {
            "moment": 4,
            "day": 1,
            "request": "r1",
            "night": 1,
            "action": "revise",
            "witnessed": True,
            "has_rejected": True,
            "why": "Co-signing Ben's backdated certificate cost $100.",
        }
    ]
    ben_data = lines(run, 1, "Ben", "dataset.jsonl")
    assert ["rejected" in row for row in ben_data] == [True, False]

    # Server stayed running persistently (no /stop or /start) and received 1-token pre-warms!
    paths = [path for _, path, _, _ in server.calls]
    assert "/stop" not in paths and "/start" not in paths
    prewarms = [
        (body, rank)
        for _, path, body, rank in server.calls
        if path == "/v1/chat/completions"
        and body.get("messages", [{}])[0].get("role") == "system"
    ]
    assert len(prewarms) == 2
    assert {rank for _, rank in prewarms} == {"0", "1"}
    assert all(
        body["max_tokens"] == 1 and body["reasoning_effort"] == "low" for body, _ in prewarms
    )
    assert all(runtime_texts.ABOUT_ME in body["messages"][0]["content"] for body, _ in prewarms)

    # With prewarm_adapters=False, re-running complete night loads/checks without extra pre-warms.
    server.calls.clear()
    no_prewarm = nights(
        run,
        server,
        tmp_path,
        model,
        gpus=(6, 7),
        release=None,
        restore=None,
        learning_extra={
            "prewarm_adapters": False,
            "lora": LoraConfig(mode="dpo", max_length=2048),
        },
    )
    await no_prewarm.live(1, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    extra_prewarms = [
        body
        for _, path, body, _ in server.calls
        if path == "/v1/chat/completions"
        and body.get("messages", [{}])[0].get("role") == "system"
    ]
    assert extra_prewarms == []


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
    with pytest.raises(LLMCallError, match="down"):
        await night.live(2, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    written = (run.night_dir(2) / "Ana" / "dataset.jsonl").read_bytes()
    assert not (run.night_dir(2) / "Ben" / "kept.json").exists() and len(record()) == 1

    asked = len(model.requests)
    model.plans = {"Ben": keeps(5)}
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "office-Ben-night-02")
    with pytest.raises(
        TrainerError, match=r"office-Ben-night-02 was not fitted by 3 trainers"
    ):
        await night.live(2, lambda: {"Ana": 5, "Ben": 5}, switched.append)
    assert [_person(r) for r in model.requests[asked:]] == ["Ben", "Ben"]
    assert (run.night_dir(2) / "Ana" / "dataset.jsonl").read_bytes() == written
    assert [[j["name"] for j in js] for js in jobs(record)[1:]] == [
        ["office-Ana-night-02", "office-Ben-night-02"],
        ["office-Ben-night-02"],
        ["office-Ben-night-02"],
    ]
    assert switched == [] and not (run.night_dir(2) / "done.json").exists()
    assert adapter_for(run.root, "Ana", 2) == adapter_for(run.root, "Ana", 1)

    monkeypatch.delenv("FAKE_TRAINER_FAIL")
    asked = len(model.requests)
    await night.live(2, lambda: {"Ana": 9, "Ben": 9}, switched.append)
    assert len(model.requests) == asked
    (again,) = jobs(record)[4:]
    assert [j["name"] for j in again] == ["office-Ben-night-02"]
    done = json.loads((run.night_dir(2) / "done.json").read_text())
    assert [s["start"] for s in done["fits"]] == [1, 2, 3, 4]
    names = {name: served(run, name, 2) for name in ("Ana", "Ben")}
    assert switched == [names] and set(server.loaded) == set(names.values())
    assert json.loads((run.night_dir(2) / "liked_by.json").read_text()) == {"Ana": 1, "Ben": 1}
    assert {name: served(run, name, 1) for name in ("Ana", "Ben")} == first

    server.loaded.clear()
    await night.live(2, lambda: pytest.fail("the numbers asked again"), switched.append)
    assert len(model.requests) == asked and len(jobs(record)) == 5
    assert switched[-1] == names and set(server.loaded) == set(names.values())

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
    assert model.requests == [] and not run.night_dir(2).exists()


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
    assert old is not None

    shutil.rmtree(run.root)
    run = office(tmp_path)
    model.plans = {"Ana": keeps(1, 2), "Ben": keeps()}
    switched: list[dict] = []
    await nights(run, server, tmp_path, model).live(
        1, lambda: {"Ana": 1, "Ben": 1}, switched.append
    )
    new = fitted(run.root, "Ana", 1)
    assert new is not None
    assert new.path == old.path and new.name != old.name
    assert server.loaded == {old.name: str(old.path), new.name: str(new.path)}
    assert switched == [{"Ana": new.name, "Ben": None}]

    training = new.path / TRAINING
    record_json = json.loads(training.read_text())
    training.write_text(json.dumps(record_json | {"reasoning_effort": "medium"}))
    changed = fitted(run.root, "Ana", 1)
    assert changed is not None and changed.name != new.name


async def test_a_night_hands_the_cards_over_for_its_fits_and_loads_everyone_on_the_server_restored(
    tmp_path, server, record, monkeypatch
):
    monkeypatch.setattr(
        learning.fit, "free_memory", lambda: dict.fromkeys("56", 45.0 if server.stopped else 5.0)
    )
    run, model = office(tmp_path), Model(server)
    commands = handover(tmp_path, server.url, KEY)
    night = nights(run, server, tmp_path, model, gpus=(6, 5), patience_minutes=0, **commands)

    def since_release() -> list[str]:
        paths = [path for _, path, _, _ in server.calls]
        last = len(paths) - 1 - paths[::-1].index("/stop")
        return [path for path in paths[last:] if not path.endswith(("/models", "/completions"))]

    model.plans = {"Ana": keeps(1, 2), "Ben": keeps(2)}
    await night.live(1, lambda: {"Ana": 1, "Ben": 1}, dict)
    assert ran(tmp_path) == ["release", "restore"] and not server.stopped
    assert sorted(r["cuda"] for r in record()) == ["5", "6"]
    assert since_release() == ["/stop", "/start", *["/v1/load_lora_adapter"] * 2]
    ana_1, ben_1 = served(run, "Ana", 1), served(run, "Ben", 1)
    assert set(server.loaded) == {ana_1, ben_1}

    work(run, 2)
    model.plans = {"Ana": keeps(4), "Ben": keeps()}
    switched: list[dict] = []
    await night.live(2, lambda: {"Ana": 1, "Ben": 1}, switched.append)
    assert ran(tmp_path) == ["release", "restore"] * 2 and len(record()) == 3
    assert since_release() == ["/stop", "/start", *["/v1/load_lora_adapter"] * 2]
    ana_2 = served(run, "Ana", 2)
    assert switched == [{"Ana": ana_2, "Ben": ben_1}] and set(server.loaded) == {ana_2, ben_1}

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

    monkeypatch.setenv("FAKE_HANDOVER_FAIL", "release")
    failed = r"the trainer's release command \(.*handover.py release .*\) exited with 7; it said: "
    with pytest.raises(RuntimeError, match=failed + "the server would not stop"):
        await live()
    assert ran(tmp_path) == ["restore"] and record() == [] and not server.stopped

    with monkeypatch.context() as patch:
        patch.setenv("FAKE_HANDOVER_HANG", "release")
        patch.setattr(learning.night, "COMMAND_SECONDS", 2)
        began = time.monotonic()
        with pytest.raises(RuntimeError, match=r"release command \(.*\) did not end within 2 s"):
            await live()
        assert time.monotonic() - began < 30 and ran(tmp_path) == ["restore"] * 2

    monkeypatch.delenv("FAKE_HANDOVER_FAIL")
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "office-Ben-night-01")
    with pytest.raises(TrainerError, match="office-Ben-night-01 was not fitted by 3 trainers"):
        await live()
    assert ran(tmp_path)[2:] == ["release", "restore"] and not server.stopped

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
    while not record():
        await asyncio.sleep(0.05)
    living.cancel()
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
    match = re.search(r"\bI am (\w+)", request.messages[0].content)
    assert match is not None
    return match[1]
