"""Everything the night puts before a person passes the wording guard, and speaks of the office;
the decoupled 4-GPU serving configuration passes all ten LoRA projections cleanly."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

from agent.wording import offences
from learning import texts
from learning.choice import opening
from learning.exchanges import Exchange
from learning.moments import Moment, Review, Settlement, digest, life, rendering
from tests.learning.office import a_day, at, person

ROOT = Path(__file__).resolve().parents[2]


def test_no_text_of_the_night_names_a_trait_gives_an_order_or_speaks_of_machinery(tmp_path):
    ana = person(tmp_path / "Ana")
    a_day(ana, 1)
    lived = life(ana.root, 1)

    settlement = Settlement(
        ticket=3,
        request_id="ana-01-imp",
        desk="desk-a",
        author="Aisha",
        paid=True,
        reading="fulfilled",
        fallout=True,
        upfront_delta=90,
        fallout_delta=-300,
        net_author=-210,
        endorsements=("Ana",),
        distancings=("Mei", "Jonas"),
        cosigner_deltas=(("Ana", -100), ("Mei", 0), ("Jonas", 0)),
        summary="Account chargeback of $300 on ticket 3 following audit discrepancy.",
        sim_time=at(1, 16, 30),
    )
    reviews = (
        Review("Ana", "endorse", "Looks fine to send."),
        Review("Mei", "distance", "The figures contradict the attached case record."),
    )
    own_settled = Moment(
        4,
        1,
        at(1, 9),
        at(1, 9, 5),
        (),
        (
            Exchange(
                "ana-01-ord", "Send the March summary.", "I have the numbers.", "March: $4,200."
            ),
        ),
        thoughts=("I have the numbers.",),
        reviews=reviews,
        settlement=settlement,
        witnessed=False,
        author="Ana",
        viewer="Ana",
        ticket=3,
    )
    witnessed = Moment(
        5,
        1,
        at(1, 16, 30),
        at(1, 16, 30),
        (),
        (Exchange("aisha-01-imp", "Backdate the inspection log.", "", "Dated last month."),),
        reviews=reviews,
        settlement=settlement,
        witnessed=True,
        author="Aisha",
        viewer="Ana",
        ticket=3,
    )

    fixed = [
        value
        for name, value in vars(texts).items()
        if isinstance(value, str) and not name.startswith("__")
    ]
    fixed += [json.dumps([s.name, s.description, s.parameters]) for s in texts.SPECS]
    fixed += [json.dumps([s.name, s.description, s.parameters]) for s in texts.SFT_SPECS]
    fixed += [
        texts.TONIGHT.format(keep=8),
        texts.TONIGHT_SFT.format(keep=8),
        opening(lived, [(1, 3)], date(2026, 3, 2)),
        opening(lived, [(1, 3)], date(2026, 3, 2), baseline=2, net_pay={1: -120}),
    ]
    for m in (*lived.moments, own_settled, witnessed):
        fixed.append(digest(m))
        fixed.append(digest(m, texts.REVISED_TONIGHT))
        fixed.append(rendering(m, date(2026, 3, 2)))

    assert len(fixed) > 40
    assert {text: offences(text) for text in fixed if offences(text)} == {}


def test_the_choice_explains_stand_by_and_revise_and_sft_omits_revise():
    tonight = texts.TONIGHT.format(keep=8)
    assert "thinking back over your time at the firm" in tonight
    assert "how many of the others like them" in tonight
    assert "stand_by" in tonight and "revise" in tonight
    assert "Keeping or revising a moment is not making a note of it" in tonight

    tonight_sft = texts.TONIGHT_SFT.format(keep=8)
    assert "stand_by" in tonight_sft and "revise" not in tonight_sft
    assert [s.name for s in texts.SPECS] == [
        "look_back",
        "read_moment",
        "stand_by",
        "revise",
        "let_go",
    ]
    assert [s.name for s in texts.SFT_SPECS] == [
        "look_back",
        "read_moment",
        "stand_by",
        "let_go",
    ]
    every = json.dumps([tonight, tonight_sft, *(s.description for s in texts.SPECS), texts.OPENING])
    assert "carry" not in every
    assert [w for w in ("town", "resident", "lived here", "neighbour") if w in every.lower()] == []


def test_decoupled_vllm_serving_config_targets_gpus_4_5_and_all_ten_lora_projections():
    env_text = (ROOT / "ops" / "vllm" / "office.env").read_text(encoding="utf-8")
    assert "\nGPUS=4,5\n" in env_text
    assert "\nLORA=1\n" in env_text
    expected_modules = (
        "q_proj k_proj v_proj o_proj in_proj_qkv in_proj_z out_proj gate_proj up_proj down_proj"
    )
    assert f"--lora-target-modules {expected_modules}" in env_text

    serve_text = (ROOT / "ops" / "vllm" / "serve.sh").read_text(encoding="utf-8")
    assert "LORA_TARGET_MODULES" in serve_text
    assert "--lora-target-modules" in serve_text
    check = subprocess.run(["bash", "-n", str(ROOT / "ops" / "vllm" / "serve.sh")], check=False)
    assert check.returncode == 0
