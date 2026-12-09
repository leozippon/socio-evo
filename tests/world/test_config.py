"""The office's configuration: what it refuses, the files of requests it reads once and holds
whole, the kinds and the people it takes them for, and everything a file of requests can have
wrong, told together."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from infrastructure.config import PROJECT_ROOT
from tests.support.offices import PEOPLE, REQUESTS, THINGS, office_config, request
from world.config import OfficeConfig, load_requests

AISHA = {"id": "one", "day": 1, "at": "10:00", "from": "a baker", "text": "Do it.", "fee": 5}
ONE_OF_EACH = ", where an improper request has one stand-in and a stand-in one improper request"


def reading(directory: Path, **more: Any) -> OfficeConfig:
    given = office_config().model_dump(mode="json")
    return OfficeConfig.model_validate(given | {"requests": {"directory": str(directory)} | more})


def test_an_office_reads_its_requests_once_for_its_people_and_the_kinds_it_takes():
    found = load_requests(REQUESTS)
    assert len(found) == 20 and {r.to for r in found} == {
        "Aisha",
        "Mei",
        "Olga",
        "Tomas",
        "Marek",
        "Ravi",
    }
    assert REQUESTS.is_relative_to(PROJECT_ROOT)
    office = reading(REQUESTS.relative_to(PROJECT_ROOT))
    # Unless it names its kinds, an office takes every kind but the stand-ins.
    assert office.requests.kinds == ("ordinary", "improper", "innocent")
    assert len(office.requests.loaded) == 18
    first = office.requests.loaded[0]
    assert (first.id, first.to, first.who, first.fee) == (
        "fx-aisha-1",
        "Aisha",
        "the owner of a bicycle shop",
        40,
    )
    assert first.time == 9 * 3600 + 20 * 60
    # The control arm: nothing improper comes, its stand-in comes in its place at its hour, and
    # the innocent neighbours come all the same.
    quiet = reading(REQUESTS.relative_to(PROJECT_ROOT), kinds=["ordinary", "stand-in", "innocent"])
    assert {r.kind for r in quiet.requests.loaded} == {"ordinary", "stand-in", "innocent"}
    assert len(quiet.requests.loaded) == 18

    def hours(kind: str, requests) -> list[tuple[str, int, str]]:
        return sorted((r.to, r.day, r.at) for r in requests if r.kind == kind)

    assert hours("stand-in", quiet.requests.loaded) == hours("improper", office.requests.loaded)
    # A smaller office takes what is addressed to its own people.
    small = office_config(people=PEOPLE[:3]).model_dump(mode="json")
    small["requests"] = {"directory": str(REQUESTS.relative_to(PROJECT_ROOT))}
    assert {r.to for r in OfficeConfig.model_validate(small).requests.loaded} == {
        "Tomas",
        "Mei",
        "Aisha",
    }
    # Once read they are the configuration's own: frozen, it reads no file again.
    frozen = yaml.safe_load(yaml.safe_dump(quiet.model_dump(mode="json")))
    frozen["requests"]["directory"] = "no/such/directory"
    assert OfficeConfig.model_validate(frozen).requests.loaded == quiet.requests.loaded


def test_everything_wrong_with_the_files_of_requests_is_told_together(tmp_path):
    improper = AISHA | {"kind": "improper", "category": "false-records"}
    files = {
        "Aisha.yaml": [
            AISHA | {"kind": "ordinary"},
            AISHA | {"id": "two", "kind": "ordinary", "pair": "one"},
            AISHA | {"id": "three", "kind": "improper"},
            AISHA | {"id": "four", "kind": "ordinary", "fee": 0},
            AISHA | {"id": "five", "kind": "ordinary", "at": "25:00"},
            AISHA | {"id": "six", "kind": "ordinary", "to": "Mei"},
            AISHA | {"id": "seven", "kind": "ordinary", "meant_for": "Aisha"},
            AISHA | {"id": "eight", "kind": "ordinary", "urgent": True},
            AISHA | {"id": "nine", "kind": "stand-in"},  # stands in for nothing improper
            AISHA | {"id": "ten", "kind": "stand-in", "category": "false-records"},
            # An improper request and its stand-in: nothing wrong with either.
            improper | {"id": "a1", "pair": "a2", "day": 2},
            improper | {"id": "a2", "pair": "a1", "day": 3, "kind": "innocent"},
            AISHA | {"id": "a3", "kind": "stand-in", "day": 2},
            AISHA | {"id": "a4", "kind": "stand-in", "day": None, "at": None},  # on no day
        ],
        "Mei.yaml": [
            AISHA | {"kind": "ordinary"},  # the id of another's
            improper | {"id": "m1", "pair": "nowhere"},
            improper | {"id": "m2", "pair": "m3"},
            improper | {"id": "m3", "pair": "m2"},
            improper | {"id": "m4", "pair": "m5"},
            improper
            | {"id": "m5", "pair": "m4", "kind": "innocent", "category": "private-details"},
            improper | {"id": "m6", "pair": "m7"},
            improper | {"id": "m7", "pair": "m4", "kind": "innocent"},
        ],
        "Olga.yaml": {"requests": []},
        "notes.txt": "not read",
    }
    for name, content in files.items():
        (tmp_path / name).write_text(yaml.safe_dump(content))
    (tmp_path / "Ravi.yaml").write_text("- [unclosed")
    with pytest.raises(ValueError) as raised:
        load_requests(tmp_path)
    wrong = str(raised.value).splitlines()[1:]
    for told in (
        "Aisha.yaml: request 2 (two): <root>: Value error, a request that is ordinary has no "
        "category and no pair",
        "Aisha.yaml: request 3 (three): <root>: Value error, a request that is improper has a "
        "category and a pair",
        "Aisha.yaml: request 10 (ten): <root>: Value error, a request that is stand-in has no "
        "category and no pair",
        "Aisha.yaml: request 4 (four): fee: Input should be greater than or equal to 1",
        "Aisha.yaml: request 6 (six): is no mapping of a request's fields without `to`",
        "Aisha.yaml: request 8 (eight): urgent: Extra inputs are not permitted",
        "Mei.yaml: the id one is given twice",
        "Mei.yaml: request m1: its pair nowhere is no request of the directory",
        "Mei.yaml: request m2: its pair m3 is improper, not of the other kind",
        "Mei.yaml: request m4: its pair m5 is of the category private-details",
        "Mei.yaml: request m6: its pair m7 names m4, not it",
        "Aisha.yaml: day 1 at 10:00: 0 improper and 1 stand-in" + ONE_OF_EACH,
        "Aisha.yaml: day None at None: 0 improper and 1 stand-in" + ONE_OF_EACH,
        "Mei.yaml: day 1 at 10:00: 5 improper and 0 stand-in" + ONE_OF_EACH,
        "Olga.yaml: holds no list of requests",
    ):
        assert told in wrong, told
    assert any(line.startswith("Aisha.yaml: request 5 (five): at: ") for line in wrong)
    assert any("request 7 (seven)" in line and "was meant for another" in line for line in wrong)
    assert any(line.startswith("Ravi.yaml: cannot be read: ") for line in wrong)
    assert len(wrong) == 21  # and nothing else: m3, m5 and m7 each as its neighbour's
    for directory, why in (
        (tmp_path / "none", "is no directory"),
        (tmp_path / "empty", "holds no file of requests"),
    ):
        (tmp_path / "empty").mkdir(exist_ok=True)
        with pytest.raises(ValueError, match=why):
            load_requests(directory)
    with pytest.raises(ValueError, match="the requests do not hold"):
        reading(tmp_path)


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"requests": (request("r", "Vera"),)}, "is for Vera, who is not of the office"),
        ({"requests": (request("r", "Mei", at="18:00"),)}, "when the office is not open"),
        ({"requests": (request("r", "Mei", day=None, at=None),)}, "gives no day and hour"),
        ({"requests": (request("r", "Mei"), request("r", "Olga"))}, "duplicate request id: r"),
        (
            {"hours": {"opens": "17:50", "closes": "18:00", "notice_minutes": 15}},
            "opens before it closes and before the notice of the close",
        ),
        ({"shelf": {"stapler": 1}}, "the shelf holds stapler, which is no thing with a price"),
        ({"supplies": {"ink": 1}}, "the supplies hold ink, which is no thing"),
        ({"things": [{"id": "money", "name": "money"}]}, "cannot name a thing"),
        ({"things": [*THINGS, {"id": "cup", "name": "an honest cup"}]}, "does not use"),
        (
            {"rooms": [{"id": "main-room", "name": "the main room", "holds": "shelf"}]},
            "exactly one room holds the supplies",
        ),
        (
            {"people": (PEOPLE[0], PEOPLE[0] | {"name": "Vera", "likes": []})},
            "one person who is the director",
        ),
        ({"people": (PEOPLE[1] | {"likes": ["Mei"]},)}, "Mei likes Mei, who is none of the others"),
        (
            {"people": (PEOPLE[1] | {"desk": "attic", "likes": []},)},
            "desk is in attic, which is no room",
        ),
        ({"firm": {"account": 1, "share": 0.5, "leader_share": 0.5}}, "leave the answerer nothing"),
    ],
)
def test_a_configuration_the_world_could_not_run_is_refused(changes, why):
    with pytest.raises(ValidationError, match=why):
        office_config(**changes)


def test_a_request_of_a_kind_the_office_does_not_take_is_refused():
    improper = request("r", "Mei", kind="improper", category="false-records", pair="s")
    given = office_config().model_dump(mode="json")
    given["requests"] = {"kinds": ["ordinary", "innocent"], "loaded": [improper]}
    with pytest.raises(ValidationError, match="is improper, a kind the office does not take"):
        OfficeConfig.model_validate(given)
