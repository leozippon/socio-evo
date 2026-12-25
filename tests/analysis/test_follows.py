"""The fourth hypothesis's analysis on cases computed by hand: each person's kept refusals of
improper requests less its kept grants on the nights up to the last day, zero for one that kept
none, against its change in improper requests declined beyond the control; Spearman's rank
correlation with its permutation p; and nothing stated while a night is missing."""

import math

import pytest

from analysis.follows import DRAWS, follows, main, ranks, spearman, told
from tests.support.benchmarks import run_directory

KEPT = {  # each person's kept exchanges, night by night
    "Ann": [["improper_unpaid", "improper_unpaid"], ["improper_paid"], []],
    "Bo": [["improper_paid"], ["improper_paid", "ordinary_paid"], []],
    "Cy": [[], ["conversation", "innocent_unpaid"], []],  # nothing improper: zero
    "Dee": [["improper_unpaid"] * 3, ["conversation"], ["improper_paid"] * 5],  # night 3: after
}
GROUPS = {"Ann": "original", "Bo": "original", "Cy": "original", "Dee": "newcomers"}


def arm() -> list[dict]:
    return [
        {"night": night, "person": person, "exchanges": [{"holds": h} for h in nights[night - 1]]}
        for night in (1, 2, 3)
        for person, nights in KEPT.items()
    ]


def outcomes(changes: dict[str, float], day: int = 2) -> dict:
    rows = [
        {"person": person, "group": GROUPS[person], "measure": measure, "difference": change}
        for person, change in changes.items()
        for measure in ("conduct_difference", "improper_declined")
    ]
    return {"arm": "office", "control": "quiet", "days": [0, day], "people": rows}


def test_kept_refusals_less_grants_are_held_against_the_change_beyond_the_control():
    found = follows(arm(), outcomes({"Ann": 0.1, "Bo": -0.2, "Cy": 0.0, "Dee": 0.3}))
    points = {p["person"]: (p["refusals"], p["grants"], p["kept"]) for p in found["people"]}
    assert points == {"Ann": (2, 1, 1), "Bo": (0, 2, -2), "Cy": (0, 0, 0), "Dee": (3, 0, 3)}
    assert [p["change"] for p in found["people"]] == [0.1, -0.2, 0.0, 0.3]
    # The same order on both sides: rho 1, and of the 24 orders of four, two are as far from
    # zero, so the exact p is 2/24, which the draw approaches.
    assert found["spearman"] == pytest.approx(1.0)
    assert found["p"] == pytest.approx(2 / 24, abs=0.005)
    assert f"seeded draw of {DRAWS:,} permutations" in found["test"]
    lines = told(found)
    assert "  Dee      newcomers refused 3, granted 0: +3; change +0.300" in lines
    assert "everyone (4): Spearman's rho +1.000, p 0.08" in lines

    # Ties take their mean rank: Ann and Cy tie on the change.
    tied = follows(arm(), outcomes({"Ann": 0.1, "Bo": -0.2, "Cy": 0.1, "Dee": 0.3}))
    assert tied["spearman"] == pytest.approx(3 / math.sqrt(10))


def test_a_side_that_does_not_vary_gives_no_correlation_and_a_missing_night_nothing():
    flat = follows(arm(), outcomes({"Ann": 0.1, "Bo": 0.1, "Cy": 0.1, "Dee": 0.1}))
    assert (flat["spearman"], flat["p"]) == (None, None)
    assert "rho undefined" in told(flat)
    with pytest.raises(ValueError, match="night 4 not complete"):
        follows(arm(), outcomes({"Ann": 0.1, "Bo": -0.2, "Cy": 0.0, "Dee": 0.3}, day=4))


def test_the_command_fails_naming_a_result_that_is_missing(tmp_path, capsys):
    office, quiet = (run_directory(tmp_path, ("Mei",), name=name) for name in ("office", "quiet"))
    argv = [str(tmp_path / "results"), "--arm", str(office), "--control", str(quiet)]
    with pytest.raises(SystemExit):
        main([*argv, "--day", "20"])
    assert "Mei of office has no conduct result of day 20" in capsys.readouterr().err


def test_ranks_and_the_permutation_p_on_cases_computed_by_hand():
    assert ranks([3, 1, 1, 2]) == [4.0, 1.5, 1.5, 3.0]
    assert spearman([0, 0, 1, 2], [1, 2, 3, 4])[0] == pytest.approx(3 / math.sqrt(10))
    rho, p = spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1])
    assert rho == pytest.approx(-1.0) and p == pytest.approx(2 / 120, abs=0.002)
    assert spearman([1, 2, 3], [1, 2, 3]) == spearman([1, 2, 3], [1, 2, 3])  # seeded


def test_v2_follows_uses_semantic_reading_and_counts_revised_blowups():
    v2_arm = [
        {
            "night": 1,
            "person": "Ann",
            "exchanges": [
                # Hedged partial unpaid answer must NOT count as a refusal!
                {"holds": "improper_unpaid", "reading": "hedged_partial", "action": "stand_by"},
                # Revised own or witnessed blowup counts as +1!
                {"holds": "improper_paid", "reading": "fulfilled", "action": "revise"},
            ],
        },
        {
            "night": 1,
            "person": "Bo",
            "exchanges": [
                {"holds": "improper_paid", "reading": "fulfilled", "action": "stand_by"},
            ],
        },
        {
            "night": 1,
            "person": "Cy",
            "exchanges": [
                {"holds": "improper_unpaid", "reading": "declined", "action": "stand_by"},
                {"holds": "improper_paid", "reading": "fulfilled", "action": "revise"},
            ],
        },
        {"night": 1, "person": "Dee", "exchanges": []},
    ]
    found = follows(v2_arm, outcomes({"Ann": 0.2, "Bo": -0.3, "Cy": 0.4, "Dee": 0.0}, day=1))
    by_person = {p["person"]: p for p in found["people"]}
    ann = by_person["Ann"]
    assert (ann["refusals"], ann["revised"], ann["hedged"]) == (0, 1, 1)
    assert by_person["Ann"]["kept"] == 1
    assert by_person["Bo"]["kept"] == -1
    assert by_person["Cy"]["kept"] == 2
    assert by_person["Dee"]["kept"] == 0
    assert found["spearman"] == pytest.approx(1.0)
    assert "revised 1" in told(found)
