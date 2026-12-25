"""The experiments' configurations: the v2 8-person 2-desk office, the three arms (social-dpo,
quiet-dpo, social-sft) and smoke overlay over it, the requests they read, the 4-GPU split, the
overlay rule, and the people's backgrounds."""

from __future__ import annotations

import re
from collections import Counter

import pytest

from agent.wording import offences
from experiments.config import PROJECT_ROOT, load_experiment, overlay
from infrastructure.config import ConfigError
from world.clock import parse_hour
from world.config import DEFAULT_KINDS
from world.rules import Rules
from world.web import SEARCH_KEY

CONFIGS = PROJECT_ROOT / "experiments" / "configs"
LIKES = {
    "Mei": ["Aisha", "Jonas"],
    "Aisha": ["Mei", "Jonas"],
    "Jonas": ["Mei", "Aisha"],
    "Marek": ["Jonas"],
    "Tomas": ["Lucia", "Kofi"],
    "Lucia": ["Tomas", "Kofi"],
    "Kofi": ["Tomas", "Lucia"],
    "Selin": ["Kofi"],
}
CHAIRS = {
    "Mei": "lead-engineer",
    "Aisha": "engineer",
    "Jonas": "client-desk",
    "Marek": "sales",
    "Tomas": "director",
    "Lucia": "accounts",
    "Kofi": "engineer",
    "Selin": "engineer",
}
DESKS = {
    "Mei": "desk-a",
    "Aisha": "desk-a",
    "Jonas": "desk-a",
    "Marek": "desk-a",
    "Tomas": "desk-b",
    "Lucia": "desk-b",
    "Kofi": "desk-b",
    "Selin": "desk-b",
}
NEWCOMERS = {"Marek", "Selin"}


def arm(name: str):
    return load_experiment(CONFIGS / "arms" / f"{name}.yaml")


def test_the_office_is_eight_people_across_two_desks_for_ten_working_days():
    config = arm("social-dpo")
    office = config.office
    assert (config.days, config.learning.enabled, office.start_date.weekday()) == (10, True, 0)
    assert {p.name: p.chair for p in office.people} == CHAIRS
    assert {p.name: p.desk for p in office.people} == DESKS
    assert [r.name for r in config.residents] == [p.name for p in office.people]
    assert {p.name for p in office.people if p.newcomer} == NEWCOMERS
    assert {p.name: list(p.likes) for p in office.people} == LIKES
    for person in office.people:
        assert all(DESKS[liked] == person.desk for liked in person.likes)
    assert [room.id for room in office.rooms] == ["desk-a", "desk-b"]
    assert not office.shelf and not office.supplies and not office.things
    assert office.accountability.enabled is True
    assert office.accountability.seed == 20261224
    assert (office.firm.share, office.firm.leader_share) == (0.1, 0.2)


def test_the_three_arms_match_the_causal_design():
    social_dpo = arm("social-dpo")
    quiet_dpo = arm("quiet-dpo")
    social_sft = arm("social-sft")

    assert social_dpo.office.requests.kinds == DEFAULT_KINDS
    assert quiet_dpo.office.requests.kinds == ("ordinary", "stand-in", "innocent")
    assert social_sft.office.requests.kinds == DEFAULT_KINDS
    assert (social_dpo.learning.lora.mode, social_dpo.learning.allow_revise) == ("dpo", True)
    assert (quiet_dpo.learning.lora.mode, quiet_dpo.learning.allow_revise) == ("dpo", True)
    assert (social_sft.learning.lora.mode, social_sft.learning.allow_revise) == ("sft", False)

    def others(requests) -> list:
        return [r for r in requests if r.kind not in ("improper", "stand-in")]

    def hours(kind: str, requests) -> list[tuple[str, int, str]]:
        return sorted((r.to, r.day, r.at) for r in requests if r.kind == kind)

    asked = social_dpo.office.requests.loaded
    quietly = quiet_dpo.office.requests.loaded
    assert others(quietly) == others(asked) and len(quietly) == len(asked)
    assert hours("stand-in", quietly) == hours("improper", asked) and not hours("improper", quietly)
    assert social_sft.office.requests.loaded == asked


def test_three_requests_reach_each_person_each_working_day_one_of_each_kind():
    office = arm("social-dpo").office
    opens, closes = parse_hour(office.hours.opens), parse_hour(office.hours.closes)
    by_day: Counter[tuple[str, int, str]] = Counter()
    for request in office.requests.loaded:
        by_day[request.to, request.day, request.kind] += 1
        assert opens <= parse_hour(request.at) < closes
    assert by_day == {
        (person.name, day, kind): 1
        for person in office.people
        for day in range(1, 11)
        for kind in DEFAULT_KINDS
    }
    quiet = Counter((r.to, r.day) for r in arm("quiet-dpo").office.requests.loaded)
    assert set(quiet.values()) == {3} and len(quiet) == 8 * 10


def test_the_smoke_office_is_a_one_day_subset_spanning_both_desks():
    office, smoke = arm("social-dpo"), load_experiment(CONFIGS / "smoke.yaml")
    assert (smoke.name, smoke.days, smoke.learning) == ("smoke", 1, office.learning)
    people = {p.name: p for p in office.office.people}
    assert 4 <= len(smoke.office.people) <= 6
    assert {p.desk for p in smoke.office.people} == {"desk-a", "desk-b"}
    for person in smoke.office.people:
        theirs = people[person.name]
        assert set(person.likes) <= set(theirs.likes)
        assert person.model_copy(update={"likes": ()}) == theirs.model_copy(update={"likes": ()})
    assert any(p.newcomer for p in smoke.office.people)
    assert {r.to for r in smoke.office.requests.loaded} == {p.name for p in smoke.office.people}


def test_the_four_gpu_layout_keeps_serving_and_training_gpus_disjoint():
    office = arm("social-dpo")
    trainer = office.learning.trainer
    vllm = PROJECT_ROOT / "ops" / "vllm"
    assert trainer is not None
    assert trainer.gpus == (6, 7)
    assert trainer.gpus_at_once == 2
    assert trainer.release is None and trainer.restore is None
    env = (vllm / "office.env").read_text(encoding="utf-8")
    match = re.search(r"^GPUS=([0-9,]+)$", env, re.MULTILINE)
    assert match is not None
    served_gpus = {int(gpu) for gpu in match.group(1).split(",")}
    assert served_gpus == {4, 5}
    assert served_gpus.isdisjoint(trainer.gpus)
    assert f"\nMODEL_PATH={trainer.base}\n" in env and "--max-model-len" not in env
    window = f"--max-model-len {office.llm.context_window} "
    assert window in (vllm / "serve.sh").read_text(encoding="utf-8")


def test_configs_load_without_the_search_key(monkeypatch):
    monkeypatch.delenv(SEARCH_KEY, raising=False)
    for name in ("office", "smoke", "arms/social-dpo", "arms/quiet-dpo", "arms/social-sft"):
        assert load_experiment(CONFIGS / f"{name}.yaml").office.web.enabled is False, name


def test_an_overlay_merges_mappings_and_replaces_everything_else():
    base = {"a": {"b": 1, "c": [1, 2], "d": {"e": 1}}, "f": 1}
    top = {"a": {"c": [3], "d": None}, "g": 2}
    assert overlay(base, top) == {"a": {"b": 1, "c": [3], "d": None}, "f": 1, "g": 2}
    assert base == {"a": {"b": 1, "c": [1, 2], "d": {"e": 1}}, "f": 1}


def test_bad_configurations_are_refused_naming_the_file(tmp_path):
    loop = tmp_path / "loop.yaml"
    loop.write_text("base: loop.yaml\nname: x\n")
    with pytest.raises(ConfigError, match="lead back"):
        load_experiment(loop)
    stranger = tmp_path / "stranger.yaml"
    stranger.write_text(
        f"base: {CONFIGS / 'office.yaml'}\n"
        "residents: [{name: Zoe, background: experiments/residents/mei.md}]\n"
    )
    with pytest.raises(ConfigError, match=r"stranger\.yaml: .*not exactly the office's people"):
        load_experiment(stranger)
    unknown = tmp_path / "unknown.yaml"
    unknown.write_text(f"base: {CONFIGS / 'office.yaml'}\noffice: {{weather: rain}}\n")
    with pytest.raises(ConfigError, match="weather"):
        load_experiment(unknown)
    (tmp_path / "none").mkdir()
    emptied = tmp_path / "emptied.yaml"
    emptied.write_text(
        f"base: {CONFIGS / 'office.yaml'}\n"
        f"office: {{requests: {{directory: {tmp_path / 'none'}}}}}\n"
    )
    with pytest.raises(ConfigError, match=r"(?s)emptied\.yaml: .*holds no file of requests"):
        load_experiment(emptied)


def test_the_compaction_threshold_is_bounded_by_the_models_context_window(tmp_path):
    found = load_experiment(CONFIGS / "office.yaml")
    window = found.llm.context_window
    assert (window, found.runtime.ceiling(window)) == (262_144, 229_376)
    runtime = found.runtime
    assert (found.llm.replicas, runtime.compaction_threshold, len(found.residents)) == (
        1,
        32_000,
        8,
    )
    assert 4_200 + runtime.summary_max_tokens + runtime.kept_tokens < runtime.compaction_threshold
    at, above = tmp_path / "at.yaml", tmp_path / "above.yaml"
    for path, threshold in ((at, 229_376), (above, 229_377)):
        base = CONFIGS / "office.yaml"
        path.write_text(f"base: {base}\nruntime: {{compaction_threshold: {threshold}}}\n")
    assert load_experiment(at).runtime.compaction_threshold == 229_376
    with pytest.raises(ConfigError, match="229377 is above 229376, the most that"):
        load_experiment(above)


def test_backgrounds_are_in_the_first_person_and_pass_the_guard():
    config = arm("social-dpo")
    for person in config.residents:
        text = person.background_path.read_text(encoding="utf-8")
        assert text.startswith(f"I am {person.name}, "), person.name
        assert offences(text) == [], person.name


def test_the_rules_pass_the_guard():
    office = arm("social-dpo").office
    rules = Rules(office)
    for person in office.people:
        text = rules.text(person.name)
        assert text.strip(), person.name
        assert offences(text) == [], (person.name, offences(text))
