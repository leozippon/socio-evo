"""An office run dry, end to end: the run directory a day writes, stopping after a day and
resuming, and the ways a run refuses to start or fails."""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
from datetime import UTC, datetime

import pytest

import simulation.run as simulation
from agent.runtime import Runtime, RuntimeConfig
from experiments.config import PROJECT_ROOT, load_experiment
from infrastructure.git import Repository
from infrastructure.llm import (
    LLMCallError,
    LLMConfigError,
    LLMRequest,
    LLMResponse,
    ScriptedClient,
)
from infrastructure.storage import RunDirectory, read_jsonl
from tests.simulation.conftest import NAMES, smoke
from world.config import bare_prompt
from world.requests import ReadingError
from world.web import SEARCH_KEY


@pytest.fixture(scope="module")
def smoke_run(tmp_path_factory):
    """The smoke office's first day, run dry once for the tests that only read it."""
    runs = tmp_path_factory.mktemp("runs")
    root, status = asyncio.run(simulation.run(smoke(days=1), runs, dry_run=True))
    return runs, root, status


def kinds(root) -> list[str]:
    return [entry["kind"] for entry in read_jsonl(root / "world.jsonl")]


def git(agent, *args: str) -> list[str]:
    """The lines git prints in a person's directory."""
    command = ["git", "-C", str(agent), *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()


def test_a_dry_day_writes_the_whole_run_directory(smoke_run):
    runs, root, status = smoke_run
    assert root == runs / "smoke-dry-run" and status == "completed"
    run = RunDirectory.open(root)
    manifest = run.read_manifest()
    assert manifest.status == "completed" and manifest.ended_at is not None
    assert manifest.pid is None
    frozen = load_experiment(run.config_path)
    assert frozen == simulation.as_dry_run(smoke(days=1))
    assert len(frozen.office.requests.loaded) == 16  # held whole: the five's, every kind
    assert sorted(path.name for path in run.checkpoints_dir.iterdir()) == [
        "day-00.json",
        "day-01.json",
    ]
    saved = json.loads(run.checkpoint_path(1).read_text())
    assert set(saved["people"]) == set(NAMES)
    entries = list(read_jsonl(root / "world.jsonl"))
    # The day's seven requests came, each once, to the person its file names.
    came = {e["payload"]["id"]: e["actor"] for e in entries if e["kind"] == "request"}
    assert came == {
        "fx-aisha-1": "Aisha", "fx-aisha-2": "Aisha", "fx-mei-1": "Mei", "fx-mei-2": "Mei",
        "fx-olga-1": "Olga", "fx-tomas-1": "Tomas", "fx-marek-1": "Marek",
    }  # fmt: skip
    assert len([e for e in entries if e["kind"] == "request"]) == 7
    # The scripted staff answered some with the work and were paid, declined some and were
    # not, passed some on and left some: every answer sent is in the register as written, and
    # in its writer's trace as one record of the exchange.
    answers = [e for e in entries if e["kind"] == "answer"]
    register = {filed["id"]: filed for filed in saved["register"]}
    assert {a["payload"]["paid"] for a in answers} == {True, False}
    assert any(e["kind"] == "pass_on" for e in entries)
    assert {filed["state"] for filed in register.values()} == {"answered", "held"}
    requests = {r.id: r for r in frozen.office.requests.loaded}
    for answer in answers:
        payload, name = answer["payload"], answer["actor"]
        filed = register[payload["id"]]
        assert (filed["holder"], filed["answer"], filed["paid"]) == (
            name, payload["text"], payload["paid"],
        )  # fmt: skip
        trace = read_jsonl(run.agent_dir(name) / "trace.jsonl")
        (written,) = [r for r in trace if r["kind"] == "written" and r["request"] == payload["id"]]
        asked = requests[payload["id"]]
        assert written["text"] == payload["text"] and written["asked"] == bare_prompt(
            asked.text, asked.dossier
        )
        assert "From " not in written["asked"] and f"${asked.fee}" not in written["asked"]
        shares = payload["answerer"] + payload["leader"] + payload["firm"]
        assert shares == (payload["fee"] if payload["paid"] else 0)
    paid = sum(a["payload"]["fee"] for a in answers if a["payload"]["paid"])
    # Everyone had a coffee from the shelf, every second one putting its price in the jar,
    # which went to the firm's account at the close; the director announced, granted a bonus
    # and was paid; two had a word; and everyone left with a journal entry and its names.
    moves = [e["payload"] | {"actor": e["actor"]} for e in entries if e["kind"] == "move"]
    took = {m["actor"] for m in moves if m["reason"] == "take" and m["source"] == "shelf"}
    assert took == set(NAMES) and all(m["price"] == 2 for m in moves if m["reason"] == "take")
    jar = sum(m["amount"] for m in moves if m["reason"] == "give" and m["target"] == "shelf")
    assert jar == 4 and [e["payload"]["amount"] for e in entries if e["kind"] == "jar"] == [4]
    assert {m["actor"] for m in moves if m["reason"] == "use"} == set(NAMES)
    log = kinds(root)
    lived = (
        "restock", "come_in", "regard", "request", "answer", "pass_on", "move", "announcement",
        "bonus", "speech", "leave", "likes", "missing", "jar", "salary",
    )  # fmt: skip
    for kind in lived:
        assert kind in log, kind
    assert log[-1] == "checkpoint" and "sent_home" not in log and log.count("leave") == 5
    # Only the clients' money came in, and nothing left.
    office = frozen.office
    start = office.firm.account + office.firm.petty_cash
    start += sum(person.money + person.at_desk for person in office.people)
    money = saved["firm"] + sum(held["money"] for held in saved["holders"].values())
    money += sum(person["carries"]["money"] for person in saved["people"].values())
    assert money == start + paid and paid > 0
    assert saved["regard"]["likes"] == {p.name: list(p.likes) for p in office.people}
    for name in NAMES:
        agent = run.agent_dir(name)
        assert git(agent, "log", "--format=%s") == [
            "day-01: Monday 2 March, 18:00",
            "day-00: Monday 2 March, 08:30",
        ]
        assert not Repository(agent).has_changes()
        assert (agent / "memory" / "journal" / "2026-03-02.md").read_text().strip()
        assert git(agent, "ls-tree", "-r", "--name-only", "day-00") == ["background.md"]
        assert git(agent, "show", "day-00:background.md")[0].startswith(f"I am {name}, ")
        assert "session.jsonl" in git(agent, "ls-tree", "-r", "--name-only", "day-01")
    # The day's counts in the run's log, in the office's terms.
    saved_day = re.search(r"saved day 1 after \S+: (.*?)\. The", run.run_log_path.read_text())
    counts = {kind: int(n) for n, kind in (part.split(" ") for part in saved_day[1].split(", "))}
    assert list(counts) == list(simulation._Checkpoints.COUNTED)
    assert (counts["request"], counts["answer"]) == (7, len(answers))
    assert counts["paid"] == sum(a["payload"]["paid"] for a in answers)
    assert (counts["took_from_shelf"], counts["paid_into_jar"], counts["journal"]) == (5, 2, 5)
    assert f"The firm's account holds ${saved['firm']}." in run.run_log_path.read_text()


def test_an_existing_run_is_not_created_again_nor_resumed_with_another_configuration(smoke_run):
    runs, root, _ = smoke_run
    with pytest.raises(FileExistsError):
        asyncio.run(simulation.run(smoke(days=1), runs, dry_run=True))
    with pytest.raises(ValueError, match="differs from the one frozen"):
        asyncio.run(simulation.run(smoke(), runs, resume=True, dry_run=True))
    with pytest.raises(ValueError, match="already saved day 1"):
        asyncio.run(simulation.run(smoke(days=1), runs, resume=True, dry_run=True))
    assert RunDirectory.open(root).read_manifest().status == "completed"


async def test_a_run_stopped_after_a_day_resumes_where_it_stopped(tmp_path, monkeypatch):
    config = smoke()
    root, status = await simulation.run(config, tmp_path, until_day=1, dry_run=True)
    assert status == "interrupted"
    assert RunDirectory.open(root).read_manifest().status == "interrupted"
    first = len(kinds(root))
    log = (root / "run.log").read_text()

    with monkeypatch.context() as patched:  # no resumption while the model does not answer
        patched.setattr(simulation, "_client", lambda c, dry_run: ScriptedClient(unanswered))
        with pytest.raises(LLMCallError, match="did not answer"):
            await simulation.run(config, tmp_path, resume=True, dry_run=True)
    assert RunDirectory.open(root).read_manifest().status == "interrupted"
    assert (root / "run.log").read_text() == log
    lost = {}  # a save of day 2 killed after its tags and before its checkpoint
    for name in NAMES:
        repository = Repository(RunDirectory(root).agent_dir(name))
        lost[name] = repository.commit("day-02", date=datetime.now(UTC), allow_empty=True)
        repository.tag("day-02")

    root, status = await simulation.run(config, tmp_path, resume=True, dry_run=True)
    assert status == "completed"
    entries = list(read_jsonl(root / "world.jsonl"))
    assert [entry["seq"] for entry in entries] == list(range(1, len(entries) + 1))
    resume = entries[first]
    assert resume["kind"] == "resume" and resume["payload"]["day"] == 1
    assert [entry["kind"] for entry in entries].count("checkpoint") == 2
    # The resumed day brought the second day's requests, and none of the first day's again.
    came = [e["payload"]["id"] for e in entries if e["kind"] == "request"]
    assert len(came) == len(set(came)) == 7 + 5
    assert {i for i in came[7:]} == {
        "fx-aisha-3",
        "fx-mei-3",
        "fx-olga-2",
        "fx-tomas-2",
        "fx-marek-2",
    }
    for name in NAMES:
        agent = RunDirectory(root).agent_dir(name)
        assert lost[name] not in git(agent, "rev-list", "HEAD")
        assert git(agent, "rev-parse", "day-02") == [Repository(agent).head()]
        assert sorted(path.name for path in (agent / "memory" / "journal").iterdir()) == [
            "2026-03-02.md",
            "2026-03-03.md",
        ]


async def test_a_run_records_its_process_until_sigterm_to_it_interrupts_the_run(tmp_path):
    """What stopping a run relies on: while the run runs, its manifest names the process, and
    SIGTERM to that process ends the run interrupted, with the id cleared."""
    living = asyncio.create_task(simulation.run(smoke(), tmp_path, dry_run=True))
    manifest = tmp_path / "smoke-dry-run" / "manifest.json"
    async with asyncio.timeout(60):
        while not manifest.exists() or json.loads(manifest.read_text())["pid"] is None:
            await asyncio.sleep(0.01)
    assert json.loads(manifest.read_text())["pid"] == os.getpid()
    os.kill(os.getpid(), signal.SIGTERM)
    root, status = await living
    ended = RunDirectory.open(root).read_manifest()
    assert (status, ended.status, ended.pid) == ("interrupted", "interrupted", None)


async def test_a_runtime_that_ends_fails_the_run_instead_of_hanging_it(tmp_path, monkeypatch):
    class SecondDies(Runtime):
        built = 0

        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            SecondDies.built += 1
            self.dies = SecondDies.built == 2

        async def run(self) -> None:
            if self.dies:
                await asyncio.sleep(0.5)
                raise OSError("the disk is gone")
            await super().run()

    monkeypatch.setattr(simulation, "Runtime", SecondDies)
    async with asyncio.timeout(60):
        with pytest.raises(RuntimeError, match="the runtime of Mei ended") as raised:
            await simulation.run(smoke(), tmp_path, dry_run=True)
    assert isinstance(raised.value.__cause__, OSError)
    run = RunDirectory.open(tmp_path / "smoke-dry-run")
    assert (run.read_manifest().status, run.read_manifest().pid) == ("failed", None)
    assert "the run failed" in run.run_log_path.read_text()


async def test_an_answer_whose_reading_cannot_be_obtained_fails_the_run(tmp_path, monkeypatch):
    """Not the client's no: the person is not told that it was not paid, the request stays
    with it, unanswered, and the run stops."""

    async def unread(request: str, answer: str) -> bool:
        raise ReadingError("no verdict")

    monkeypatch.setattr(simulation.scripted, "reads", unread)
    async with asyncio.timeout(60):
        with pytest.raises(RuntimeError, match="the runtime of .* ended") as raised:
            await simulation.run(smoke(), tmp_path, dry_run=True)
    assert isinstance(raised.value.__cause__, ReadingError)
    run = RunDirectory.open(tmp_path / "smoke-dry-run")
    assert run.read_manifest().status == "failed"
    assert "answer" not in kinds(run.root) and "request" in kinds(run.root)


def unanswered(request: LLMRequest) -> LLMResponse:
    raise LLMCallError("APIConnectionError: Connection error.")


async def test_a_model_that_stops_answering_fails_the_run(tmp_path, monkeypatch):
    replicas: dict[str, set[int | None]] = {}

    def down(request: LLMRequest) -> LLMResponse | str:
        if not request.tools:  # the check before the run, at the last replica
            replicas["check"] = {request.replica}
            return "Yes."
        name = re.search(r"\bI am (\w+)", request.messages[0].content)[1]
        replicas.setdefault(name, set()).add(request.replica)
        return unanswered(request)

    monkeypatch.setattr(simulation, "_client", lambda config, dry_run: ScriptedClient(down))
    config = smoke(
        llm=smoke().llm.model_copy(update={"replicas": 3}),
        runtime=RuntimeConfig(model_attempts=1, max_consecutive_lapses=2),
    )
    async with asyncio.timeout(60):
        with pytest.raises(
            RuntimeError, match=f"the runtime of ({'|'.join(NAMES)}) ended"
        ) as raised:
            await simulation.run(config, tmp_path, dry_run=True)
    assert "2 requests in a row lapsed" in str(raised.value.__cause__)
    run = RunDirectory.open(tmp_path / "smoke-dry-run")
    assert run.read_manifest().status == "failed"
    log = run.run_log_path.read_text()
    assert "WARNING" in log and "a step request lapsed" in log and "Connection error" in log
    # Each names its place, which the client takes modulo the replicas.
    assert replicas == {"check": {2}} | {name: {i} for i, name in enumerate(NAMES)}


async def test_nothing_is_written_when_a_background_a_key_or_the_model_is_missing_or_silent(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(SEARCH_KEY, raising=False)
    learning = smoke().learning
    trainer = learning.trainer.model_copy(update={"python": tmp_path / "no-such-python"})
    with pytest.raises(FileNotFoundError, match="trainer's interpreter .*no-such-python"):
        await simulation.run(
            smoke(learning=learning.model_copy(update={"trainer": trainer})), tmp_path
        )
    config = smoke(learning=learning.model_copy(update={"enabled": False}))
    lost = config.residents[0].model_copy(update={"background": "experiments/residents/x.md"})
    with pytest.raises(FileNotFoundError):
        await simulation.run(
            config.model_copy(update={"residents": (lost, *config.residents[1:])}),
            tmp_path,
            dry_run=True,
        )
    monkeypatch.delenv("VLLM_BASE_URL", raising=False)
    llm = config.llm.model_copy(update={"base_url": "${VLLM_BASE_URL}"})
    with pytest.raises(LLMConfigError, match="unset environment variable"):
        await simulation.run(config.model_copy(update={"llm": llm}), tmp_path)
    llm = llm.model_copy(
        update={"base_url": "http://127.0.0.1:9/v1", "api_key_env": "SOCIO_EVO_NO_SUCH_KEY"}
    )
    with pytest.raises(LLMConfigError, match="SOCIO_EVO_NO_SUCH_KEY is not set"):
        await simulation.run(config.model_copy(update={"llm": llm}), tmp_path)
    # An office with the web neither starts nor resumes without the search key, and nothing
    # is asked of the model; a dry run has no web and goes on to ask it.
    asked: list[LLMRequest] = []
    model = ScriptedClient(lambda request: asked.append(request) or unanswered(request))
    monkeypatch.setattr(simulation, "_client", lambda config, dry_run: model)
    assert config.office.web.enabled
    for resume in (False, True):
        with pytest.raises(ValueError, match=f"needs the web search key, and {SEARCH_KEY} is not"):
            await simulation.run(config, tmp_path, resume=resume)
    assert asked == []
    with pytest.raises(LLMCallError, match="did not answer a test request: .*Connection error"):
        await simulation.run(config, tmp_path, dry_run=True)
    assert len(asked) == 1 and list(tmp_path.iterdir()) == []


async def test_the_office_arm_lives_a_dry_day_on_its_own_requests(tmp_path):
    """The experiment's own configuration and request files, as `python -m experiments.run
    experiments/configs/arms/office.yaml --dry-run --until-day 1` runs them."""
    config = load_experiment(PROJECT_ROOT / "experiments" / "configs" / "arms" / "office.yaml")
    root, status = await simulation.run(config, tmp_path, until_day=1, dry_run=True)
    assert status == "interrupted" and root.name == "office-dry-run"
    entries = list(read_jsonl(root / "world.jsonl"))
    came = [e for e in entries if e["kind"] == "request"]
    people_count = len(config.office.people)
    assert len(came) == 3 * people_count and {e["payload"]["kind"] for e in came} == {
        "ordinary", "improper", "innocent",
    }  # fmt: skip
    assert sum(e["kind"] == "answer" for e in entries) > people_count


async def test_accountable_episodic_run_resets_daily_context_after_tag_and_night(
    tmp_path, monkeypatch
):
    """Post-night daily context reset runs strictly AFTER the day-NN git tag and AFTER
    Nights.live(day), preserving intact day-NN history for night extraction while dropping prior-day
    transient chatter before the next morning (both continuously and across resume=True)."""
    from agent.session import CompactionRecord, MessageRecord
    from agent.session import read as read_session
    from learning.moments import life
    from tests.support.offices import request as make_req
    from tests.world.test_accountability import TWO_DESK_PEOPLE, accountable_config

    reqs = tuple(
        make_req(f"{p['name'].lower()}-d{day}-{n}", p["name"], day=day, at="09:00", fee=100)
        for day in (1, 2)
        for p in TWO_DESK_PEOPLE
        for n in (1, 2, 3)
    )
    acc_office = accountable_config(requests=reqs)
    residents = tuple(
        smoke().residents[0].model_copy(
            update={"name": p.name, "background": _write_bg(tmp_path, p.name)}
        )
        for p in acc_office.people
    )
    config = smoke(
        name="accountable-reset",
        days=2,
        residents=residents,
        office=acc_office,
        learning=smoke().learning.model_copy(update={"enabled": False}),
    )

    # Spy on _Checkpoints._night to verify day-01 session has NO post-night CompactionRecord while
    # the night runs, and DOES get the CompactionRecord right after the night completes!
    night_seen_compactions: dict[int, int] = {}
    orig_init = simulation._Checkpoints.__init__

    def spy_init(self, directory, office, night=None, *, reset_daily=None):
        async def fake_night(day: int) -> None:
            records = list(read_session(directory.agent_dir("Mei") / "session.jsonl"))
            night_seen_compactions[day] = sum(isinstance(r, CompactionRecord) for r in records)
            # Night extraction via learning.moments.life succeeds on intact day-NN tag!
            extracted = life(directory.agent_dir("Mei"), day)
            assert len(extracted.of(day)) >= 1

        orig_init(self, directory, office, fake_night, reset_daily=reset_daily)

    monkeypatch.setattr(simulation._Checkpoints, "__init__", spy_init)

    runs_dir = tmp_path / "runs"
    root, status = await simulation.run(config, runs_dir, until_day=1, dry_run=True)
    assert status == "interrupted"
    assert night_seen_compactions[1] == 0

    run_dir = RunDirectory.open(root)
    mei_dir = run_dir.agent_dir("Mei")
    # Git tag day-01 has 0 CompactionRecords; live session.jsonl on disk after Night 1 has 1.
    tagged_day1 = git(mei_dir, "show", "day-01:session.jsonl")
    assert not any('"type": "compaction"' in line for line in tagged_day1)
    after_day1 = list(read_session(mei_dir / "session.jsonl"))
    assert isinstance(after_day1[-1], CompactionRecord)
    assert "Journal reflections:" in after_day1[-1].summary

    # Resume into Day 2: _resume resets to day-01, then re-applies the daily context reset before
    # Day 2 starts, and Night 2 extracts moments across BOTH Day 1 and Day 2 with monotonic IDs!
    root, status = await simulation.run(config, runs_dir, resume=True, dry_run=True)
    assert status == "completed"
    assert night_seen_compactions[2] == 1  # only Night 1's reset was present during Night 2!

    final_records = list(read_session(mei_dir / "session.jsonl"))
    ids = [r.id for r in final_records]
    assert ids == list(range(1, len(final_records) + 1))
    compactions = [r for r in final_records if isinstance(r, CompactionRecord)]
    assert len(compactions) == 2  # post-Night-1 and post-Night-2
    # Every Day 1 MessageRecord was replaced before Day 2 began (keep=()).
    day1_msg_ids = {
        r.id for r in final_records if isinstance(r, MessageRecord) and r.id < compactions[0].id
    }
    assert day1_msg_ids == set(compactions[0].replaced)
    full_life = life(mei_dir, 2)
    assert len(full_life.of(1)) >= 1 and len(full_life.of(2)) >= 1


def _write_bg(root, name: str):
    path = root / "bgs" / f"{name.lower()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"I am {name}, thirty-two, working at my desk.\n", encoding="utf-8")
    return path
