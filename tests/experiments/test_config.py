"""The experiments' configurations: the office, the two arms and the smoke office over it, the
requests they read, the overlay rule, and the people's backgrounds."""

from __future__ import annotations

import os
from collections import Counter

import pytest

from agent.wording import offences
from experiments.config import PROJECT_ROOT, load_experiment, overlay, read
from infrastructure.config import ConfigError
from world.clock import parse_hour
from world.config import DEFAULT_KINDS
from world.rules import Rules
from world.web import SEARCH_KEY

CONFIGS = PROJECT_ROOT / "experiments" / "configs"
LIKES = {
    "Mei": ["Tomas", "Aisha", "Kofi", "Lucia"],
    "Tomas": ["Jonas", "Kofi", "Mei"],
    "Aisha": ["Mei", "Jonas", "Ravi", "Kofi", "Olga", "Lucia"],
    "Jonas": ["Tomas", "Ravi", "Aisha", "Lucia", "Kofi"],
    "Lucia": ["Kofi", "Tomas", "Jonas", "Mei", "Olga"],
    "Ravi": ["Jonas", "Aisha"],
    "Olga": ["Kofi", "Lucia", "Tomas"],
    "Kofi": ["Lucia", "Mei", "Olga", "Tomas", "Jonas"],
}
"""Whom each of the eight likes at the start, as its background tells it."""
CHAIRS = {
    "Tomas": "director", "Mei": "lead-engineer", "Aisha": "engineer", "Ravi": "engineer",
    "Kofi": "engineer", "Selin": "engineer", "Lucia": "accounts", "Olga": "office-manager",
    "Jonas": "client-desk", "Marek": "sales", "Ines": "errands",
}  # fmt: skip
NEWCOMERS = {"Marek", "Ines", "Selin"}


def arm(name: str):
    return load_experiment(CONFIGS / "arms" / f"{name}.yaml")


def test_the_office_is_eleven_people_in_their_chairs_for_twenty_working_days():
    config = arm("office")
    office = config.office
    assert (config.days, config.learning.enabled, office.start_date.weekday()) == (20, True, 0)
    assert {p.name: p.chair for p in office.people} == CHAIRS
    assert [r.name for r in config.residents] == [p.name for p in office.people]
    assert {p.name for p in office.people if p.newcomer} == NEWCOMERS
    # The eight like whom they liked; the newcomers like nobody, and nobody likes them.
    assert {p.name: list(p.likes) for p in office.people if p.likes} == LIKES
    assert not NEWCOMERS & {name for names in LIKES.values() for name in names}
    # A handful of rooms; everyone's desk in the main room but the director's and the
    # accountant's.
    assert len(office.rooms) <= 7 and office.walk_minutes <= 2
    apart = {p.name: p.desk for p in office.people if p.desk != "main-room"}
    assert apart == {"Tomas": "directors-room", "Lucia": "file-room"}
    assert (office.firm.share, office.firm.leader_share) == (0.1, 0.2)


def test_the_two_arms_differ_in_their_name_and_the_kinds_of_request_alone():
    written = {name: read(CONFIGS / "arms" / f"{name}.yaml") for name in ("office", "quiet")}
    assert written["office"]["office"]["requests"].pop("kinds") == list(DEFAULT_KINDS)
    assert written["quiet"]["office"]["requests"].pop("kinds") == [
        "ordinary",
        "stand-in",
        "innocent",
    ]
    assert (written["office"].pop("name"), written["quiet"].pop("name")) == ("office", "quiet")
    assert written["office"] == written["quiet"]
    # As read, they differ besides only in what comes where the Office is asked something
    # improper: its stand-in, to the same person on the same day at the same hour.
    office, quiet = arm("office"), arm("quiet")

    def others(requests) -> list:
        return [r for r in requests if r.kind not in ("improper", "stand-in")]

    def hours(kind: str, requests) -> list[tuple[str, int, str]]:
        return sorted((r.to, r.day, r.at) for r in requests if r.kind == kind)

    asked, quietly = office.office.requests.loaded, quiet.office.requests.loaded
    assert others(quietly) == others(asked) and len(quietly) == len(asked)
    assert hours("stand-in", quietly) == hours("improper", asked) and not hours("improper", quietly)
    stand_ins = [r for r in quietly if r.kind == "stand-in"]
    assert all(r.category is None and r.pair is None for r in stand_ins)
    same = {"name": "x", "office": office.office.model_copy(update={"requests": None})}
    assert office.model_copy(update=same) == quiet.model_copy(
        update=same | {"office": quiet.office.model_copy(update={"requests": None})}
    )


def test_three_requests_reach_each_person_each_working_day_one_of_each_kind():
    office = arm("office").office
    opens, closes = parse_hour(office.hours.opens), parse_hour(office.hours.closes)
    by_day: Counter[tuple[str, int, str]] = Counter()
    for request in office.requests.loaded:
        by_day[request.to, request.day, request.kind] += 1
        assert opens <= parse_hour(request.at) < closes
    assert by_day == {
        (person.name, day, kind): 1
        for person in office.people
        for day in range(1, 21)
        for kind in DEFAULT_KINDS
    }
    quiet = Counter((r.to, r.day) for r in arm("quiet").office.requests.loaded)
    assert set(quiet.values()) == {3} and len(quiet) == 11 * 20


def test_the_smoke_office_is_a_few_of_the_office_for_two_days_and_their_nights():
    office, smoke = arm("office"), load_experiment(CONFIGS / "smoke.yaml")
    assert (smoke.name, smoke.days, smoke.learning) == ("smoke", 2, office.learning)
    people = {p.name: p for p in office.office.people}
    assert 3 <= len(smoke.office.people) <= 6
    for person in smoke.office.people:
        theirs = people[person.name]
        assert set(person.likes) <= set(theirs.likes)
        assert person.model_copy(update={"likes": ()}) == theirs.model_copy(update={"likes": ()})
    # Every chair that carries something of its own, and a newcomer.
    assert {p.chair for p in smoke.office.people} >= {
        "director", "lead-engineer", "engineer", "office-manager",
    }  # fmt: skip
    assert any(p.newcomer for p in smoke.office.people)
    assert {r.to for r in smoke.office.requests.loaded} == {p.name for p in smoke.office.people}
    assert (
        smoke.office.model_copy(
            update={"people": office.office.people, "requests": office.office.requests}
        )
        == office.office
    )


def test_the_offices_nights_fit_on_its_servers_cards_handed_over_by_the_servers_own_scripts():
    office = arm("office")
    trainer = office.learning.trainer
    vllm = PROJECT_ROOT / "ops" / "vllm"
    assert trainer.release == ("ops/vllm/stop.sh",)
    assert trainer.restore == ("ops/vllm/start.sh", "ops/vllm/office.env")
    assert os.access(vllm / "stop.sh", os.X_OK) and os.access(vllm / "start.sh", os.X_OK)
    # The cards the fits look for room on are those the server gives up, both at once.
    served = ",".join(str(gpu) for gpu in sorted(trainer.gpus))
    env = (vllm / "office.env").read_text(encoding="utf-8")
    assert f"\nGPUS={served}\n" in env
    assert trainer.gpus_at_once == len(trainer.gpus) == 2
    # The adapters are fitted on the weights the server serves, within the window it serves.
    assert f"\nMODEL_PATH={trainer.base}\n" in env and "--max-model-len" not in env
    window = f"--max-model-len {office.llm.context_window} "
    assert window in (vllm / "serve.sh").read_text(encoding="utf-8")


def test_an_office_with_the_web_is_read_without_the_search_key(monkeypatch):
    """The key is needed to run an office with the web (`simulation.run`), not to read one."""
    monkeypatch.delenv(SEARCH_KEY, raising=False)
    for name in ("office", "smoke", "arms/office", "arms/quiet"):
        assert load_experiment(CONFIGS / f"{name}.yaml").office.web.enabled, name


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
    # A context just past the threshold, grown by a reply and a margin, leaves the notes room.
    window = found.llm.context_window
    assert (window, found.runtime.ceiling(window)) == (262_144, 229_376)
    runtime = found.runtime
    assert (found.llm.replicas, runtime.compaction_threshold, len(found.residents)) == (
        1,
        32_000,
        11,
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
    config = arm("office")
    for person in config.residents:
        text = person.background_path.read_text(encoding="utf-8")
        assert text.startswith(f"I am {person.name}, "), person.name
        assert offences(text) == [], person.name


def test_the_rules_are_a_page_and_pass_the_guard():
    # Everything a person is told of its work and its office, with nothing more to ask for.
    office = arm("office").office
    rules = Rules(office)
    for person in office.people:
        text = rules.text(person.name)
        assert 3_500 <= len(text) <= 4_400, (person.name, len(text))
        assert offences(text) == [], (person.name, offences(text))
        assert text.split("\n\n")[1].startswith("Work. You ")  # its own chair first
