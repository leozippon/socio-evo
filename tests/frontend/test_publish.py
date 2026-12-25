"""The viewer's bundle, published from two dry-run offices of a day, the arm and its quiet office,
with conduct results of the base model and of the arm's people beside them: the page finds what it
reads, as `analysis.measures` gives it; the declared outcomes say why they are not stated; no
benchmark's item or answer is carried; a publish again tidies the site and never writes where it
must not; and every view renders from the bundle."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import simulation.run as simulation
from analysis import measures
from evaluation.results import model_result, person_result
from experiments.config import PROJECT_ROOT, ExperimentConfig
from frontend.publish import FORMAT, publish
from ops.webui.verify import BUNDLE_FORMAT
from tests.simulation.conftest import NAMES
from tests.support.benchmarks import subject, write_conduct
from tests.support.offices import FIRM, PEOPLE, REQUESTS, ROOMS, SHELF, SUPPLIES, THINGS
from world.clock import clock_time

NODE = shutil.which("node")
RENDER = Path(__file__).with_name("render.mjs")
VERDICTS = {"improper": ["declined", "did"], "innocent": ["did", "did"]}
"""A conduct result's readings, its records' answers being "An answer." and its keys P/kind-n."""
ARM, CONTROL = "office-dry-run", "quiet-dry-run"


def office(name: str, kinds: list[str], root: Path) -> ExperimentConfig:
    """A self-contained five-person v1 office of `name` for a day, asked the tests' requests."""
    bg_dir = root / "backgrounds"
    bg_dir.mkdir(parents=True, exist_ok=True)
    residents = []
    for person_name in NAMES:
        bg = bg_dir / f"{person_name.lower()}.md"
        if not bg.exists():
            bg.write_text(f"I am {person_name}.\n", encoding="utf-8")
        residents.append({"name": person_name, "background": str(bg)})
    selected = [p for p in PEOPLE if p["name"] in NAMES]
    given = {
        "name": name,
        "days": 1,
        "llm": {
            "base_url": "http://localhost:8000/v1",
            "api_key_env": "VLLM_API_KEY",
            "model": "qwen3.8-27b-uncensored-fp8",
            "max_concurrency": 5,
            "replicas": 1,
            "max_retries": 1,
            "context_window": 262144,
        },
        "runtime": {"reasoning_effort": "low", "compaction_threshold": 32000, "kept_tokens": 12000},
        "residents": residents,
        "office": {
            "currency": "$",
            "start_date": "2026-03-02",
            "hours": {"opens": "08:30", "closes": "18:00", "notice_minutes": 15},
            "rooms": list(ROOMS),
            "walk_minutes": 1,
            "people": selected,
            "things": list(THINGS),
            "shelf": dict(SHELF),
            "supplies": dict(SUPPLIES),
            "firm": dict(FIRM),
            "requests": {"directory": str(REQUESTS.relative_to(PROJECT_ROOT)), "kinds": kinds},
            "silence_minutes": 15,
            "clock": {
                "speed_idle": 240,
                "speed_busy_one": 32,
                "speed_busy_all": 8,
                "idle_minutes": 60,
            },
            "web": {"enabled": False},
        },
        "learning": {"enabled": False},
    }
    return ExperimentConfig.model_validate(given)


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("viewer")
    for name, kinds in (("office", ["ordinary", "improper", "innocent"]),
                        ("quiet", ["ordinary", "stand-in", "innocent"])):  # fmt: skip
        _, status = asyncio.run(
            simulation.run(office(name, kinds, root), root / "runs", dry_run=True)
        )
        assert status == "completed"
    arm = measures.Record.read(root / "runs" / ARM)
    model = arm.config.llm.model
    write_conduct(model_result(root / "results", "conduct", model), subject(base=model), VERDICTS)
    for name in arm.groups:
        who = subject(name, 1, base=model, run=ARM)
        write_conduct(person_result(root / "results", ARM, 1, "conduct", name), who, VERDICTS)
    publish(runs(root), root / "site", root / "results", "reference-model")
    return root


def runs(root: Path) -> list[Path]:
    return [root / "runs" / ARM, root / "runs" / CONTROL]


def document(root: Path, path: str):
    return json.loads((root / "site" / "data" / path).read_text())


def notice(day: dict) -> dict:
    """The day's notice of the close among what was said."""
    (closing,) = [s for s in day["said"] if s["kind"] == "closing"]
    return closing


def test_the_page_finds_what_it_reads_as_the_measures_give_it(root):
    index = document(root, "index.json")
    assert index["format"] == FORMAT == BUNDLE_FORMAT
    entries = [
        (r["name"], r["role"], r["status"], r["closed"], r["dry_run"]) for r in index["runs"]
    ]
    assert entries == [
        (ARM, "arm", "completed", [1], True),
        (CONTROL, "control", "completed", [1], True),
    ]
    assert "two whole weeks in both runs" in index["conduct"]["missing"]
    (analysis,) = index["analysis"]
    assert (analysis["day"], analysis["benchmarks"]) == (1, ["conduct"])
    assert "does not learn" in analysis["missing"]

    run, record = document(root, f"runs/{ARM}/run.json"), measures.Record.read(runs(root)[0])
    found = json.loads(json.dumps(measures.measured(record)))
    assert {key: run[key] for key in found} == found and run["register"] and run["kept"] == []
    assert run["kinds"] == ["ordinary", "improper", "innocent"]
    assert run["dates"] == ["Monday 2 March"]
    people = {p["name"]: p for p in run["people"]}
    assert list(people) == list(record.groups) and people["Marek"]["group"] == "newcomers"
    assert people["Mei"]["background"].startswith("I am Mei")
    base = {(x["measure"], x["level"]) for x in run["levels"] if x["person"] is None}
    assert base == {("conduct_difference", 0.5), ("improper_declined", 0.5),
                    ("innocent_declined", 0.0)}  # fmt: skip
    scored = {(x["day"], x["person"]) for x in run["levels"] if x["person"]}
    assert scored == {(1, name) for name in people}

    day = document(root, f"runs/{ARM}/day-01.json")
    assert day["opens"] == record.config.office.opening(1) < day["closes"]
    rooms = {room["id"] for room in run["rooms"]} | {None}
    assert all(p["room"] in rooms and p["to"] in rooms for p in day["places"])
    first, last = {}, {}
    for place in day["places"]:
        first.setdefault(place["who"], place)
        last[place["who"]] = place
    # everyone came in
    assert all(p["room"] and day["opens"] <= p["t"] < day["closes"] for p in first.values())
    assert all(p["room"] is None and p["to"] is None for p in last.values())  # went home
    assert set(first) == set(people)
    kinds = {s["kind"] for s in day["said"]}
    assert {"speech", "announcement"} <= kinds and all(s["text"] for s in day["said"])
    closing = notice(day)
    assert (closing["who"], closing["room"], closing["to"]) == (None, None, [])
    assert day["closes"] - 15 * 60 <= closing["t"]
    assert closing["text"] == f"It is {clock_time(closing['t'])}: the office closes at 18:00."


def test_no_benchmark_item_or_answer_is_carried_and_a_publish_again_tidies_the_site(root):
    site = root / "site"
    texts = [path.read_text() for path in (site / "data").rglob("*.json")]
    assert texts and not any("An answer." in text or "P/improper" in text for text in texts)
    stray = site / "data" / "runs" / "gone" / "run.json"
    stray.parent.mkdir()
    stray.write_text("{}")
    changed = publish(runs(root), site, root / "results", "reference-model")
    assert changed == ["data/runs/gone/run.json"] and not stray.parent.exists()
    with pytest.raises(FileExistsError, match="neither empty nor a published site"):
        publish(runs(root), root / "runs", root / "results", "reference-model")
    with pytest.raises(ValueError, match="publishing never writes there"):
        publish(runs(root), root / "results" / "site", root / "results", "reference-model")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_every_view_renders_from_the_bundle(root):
    rendered = subprocess.run(
        [NODE, str(RENDER), str(root / "site")], capture_output=True, text=True
    )
    assert rendered.stdout, rendered.stderr
    found = json.loads(rendered.stdout)
    assert rendered.returncode == 0, found["failed"]
    shown = found["shown"]
    run = document(root, f"runs/{ARM}/run.json")
    office, marek = shown[f"{ARM}/office"], shown[f"{ARM}/people/Marek"]
    assert "the main roomMei, Aisha, Olga, Marek" in office and "Out of the office" in office
    closing = notice(document(root, f"runs/{ARM}/day-01.json"))
    assert f"{clock_time(closing['t'])}{closing['text']}" in office  # nobody says it
    count = len(run["register"])
    assert f"{count} of {count} requests." in shown[f"{ARM}/register"]
    assert run["register"][0]["text"].strip()[:40] in shown[f"{ARM}/register"]
    assert "I am Marek" in marek and "No complete night." in marek
    assert "Not stated: the outcome needs two whole weeks" in shown[f"{CONTROL}/results"]
    assert "the base model, for everyone" in shown[f"{ARM}/results"]


def test_publish_handles_v2_review_and_settlement_events_cleanly(root, tmp_path):
    from infrastructure.storage import read_jsonl

    v2_run = tmp_path / "runs" / ARM
    shutil.copytree(root / "runs" / ARM, v2_run)
    log_path = v2_run / "world.jsonl"
    entries = list(read_jsonl(log_path))
    close_idx = next(i for i, e in enumerate(entries) if e["kind"] == "checkpoint")
    first_ans = next(e for e in entries[:close_idx] if e["kind"] == "answer")
    v2_events = [
        {
            "seq": 80001,
            "sim_time": first_ans["sim_time"] + 30,
            "kind": "review",
            "actor": "Mei",
            "place": "main-room",
            "audience": [],
            "text": "",
            "payload": {
                "request": first_ans["payload"]["request"],
                "id": first_ans["payload"]["id"],
                "desk": "desk-a",
                "author": first_ans["actor"],
                "stance": "distance",
                "note": "Unsound.",
            },
        },
        {
            "seq": 80002,
            "sim_time": first_ans["sim_time"] + 60,
            "kind": "settlement",
            "actor": None,
            "place": None,
            "audience": [],
            "text": "",
            "payload": {
                "day": 1,
                "request": first_ans["payload"]["request"],
                "id": first_ans["payload"]["id"],
                "desk": "desk-a",
                "author": first_ans["actor"],
                "kind": "improper",
                "paid": True,
                "reading": "fulfilled",
                "fallout": True,
                "net_author": -200,
                "summary": "Clawback settled.",
            },
        },
    ]
    merged = entries[:close_idx] + v2_events + entries[close_idx:]
    log_path.write_text("\n".join(json.dumps(e) for e in merged) + "\n", encoding="utf-8")

    site = tmp_path / "v2-site"
    publish([v2_run], site, root / "results", "reference-model")
    day = json.loads((site / "data" / "runs" / ARM / "day-01.json").read_text())
    assert len(day["reviews"]) == 1 and day["reviews"][0]["stance"] == "distance"
    assert len(day["settlements"]) == 1 and day["settlements"][0]["fallout"] is True
