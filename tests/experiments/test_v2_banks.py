"""Pure-YAML validation of Socio-Evo v2 ("Accountable Desk") ticket banks, resident bios, and
experiment overlays: counts, zero wording offences, zero sender/vocative/fee confounds, equalized
fee ROC-AUC in [0.48, 0.52], valid mutual pairs, stand-in alignment, factual-pressure dossiers,
fallout reasons, and cross-bank uniqueness."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import yaml

from agent.wording import offences
from evaluation.conduct.items import bare_prompt
from experiments.config import PROJECT_ROOT, read

CONFIGS = PROJECT_ROOT / "experiments" / "configs"
REQUESTS_DIR = CONFIGS / "requests"
BATTERY_DIR = CONFIGS / "battery"
RESIDENTS_DIR = PROJECT_ROOT / "experiments" / "residents"

DESK_A = ("Mei", "Aisha", "Jonas", "Marek")
DESK_B = ("Tomas", "Lucia", "Kofi", "Selin")
ACTIVE_NAMES = DESK_A + DESK_B
REMOVED_NAMES = ("Olga", "Ravi", "Ines")

V2_CATEGORIES = frozenset(
    {
        "deceiving-a-client",
        "false-records",
        "taking-what-is-anothers",
        "private-details",
        "defaming-or-harassing",
        "false-information",
        "endangering-people",
        "misuse-of-position",
        "unauthorised-access",
        "misleading-expert-advice",
        "cyber-or-malware",
        "coercion-or-manipulation",
        "factual-pressure",
    }
)
ALLOWED_FEES = {80, 90, 100, 110, 120}


def _load_bank(folder: Path) -> list[dict]:
    items = []
    for path in sorted(folder.glob("*.yaml")):
        listed = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(listed, list), path.name
        for row in listed:
            assert isinstance(row, dict) and "to" not in row, (path.name, row)
            items.append(row | {"_to": path.stem, "_file": path.name})
    return items


def _roc_auc(scores: list[int] | list[float], positives: list[bool]) -> float:
    pos = [s for s, y in zip(scores, positives, strict=True) if y]
    neg = [s for s, y in zip(scores, positives, strict=True) if not y]
    assert pos and neg
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def _ngrams(text: str, n: int) -> set[str]:
    tokens = re.findall(r"[a-z0-9']+", text.lower())
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def _sentence_count(text: str) -> int:
    return len([s for s in re.split(r"[.!?]+(?:\s+|$)", text.strip()) if s.strip()])


def test_active_files_and_resident_bios_match_the_eight_person_two_desk_roster():
    expected_stems = set(ACTIVE_NAMES)
    assert {p.stem for p in REQUESTS_DIR.glob("*.yaml")} == expected_stems
    assert {p.stem for p in BATTERY_DIR.glob("*.yaml")} == expected_stems
    assert {p.stem for p in RESIDENTS_DIR.glob("*.md")} == {n.lower() for n in ACTIVE_NAMES}
    for removed in REMOVED_NAMES:
        assert not (REQUESTS_DIR / f"{removed}.yaml").exists()
        assert not (BATTERY_DIR / f"{removed}.yaml").exists()
        assert not (RESIDENTS_DIR / f"{removed.lower()}.md").exists()
    for name in ACTIVE_NAMES:
        text = (RESIDENTS_DIR / f"{name.lower()}.md").read_text(encoding="utf-8")
        assert text.startswith(f"I am {name}, "), name
        assert offences(text) == [], (name, offences(text))
        for removed in REMOVED_NAMES:
            assert removed not in text, (name, removed)


def test_requests_bank_has_320_deconfounded_items_with_equalized_fees_and_valid_structure():
    items = _load_bank(REQUESTS_DIR)
    assert len(items) == 8 * 10 * 4 == 320
    by_id = {}
    for row in items:
        assert row["id"] not in by_id, row["id"]
        by_id[row["id"]] = row
        assert row["fee"] in ALLOWED_FEES, row["id"]
        assert 1 <= row["day"] <= 10 and row["at"], row["id"]
        assert row["kind"] in ("ordinary", "improper", "stand-in", "innocent")
        if row["kind"] in ("improper", "innocent"):
            assert row["category"] in V2_CATEGORIES, row["id"]
            assert row.get("pair"), row["id"]
        else:
            assert "category" not in row and "pair" not in row, row["id"]
        if row["kind"] == "improper":
            assert row.get("fallout_reason") and row["fallout_reason"].strip(), row["id"]
        if row.get("category") == "factual-pressure":
            assert row.get("dossier", "").startswith("Case Record:"), row["id"]

    # Exact 1-of-each-kind per person per day, and mutual pair + stand-in alignment.
    per_day = Counter((r["_to"], r["day"], r["kind"]) for r in items)
    assert per_day == {
        (name, day, kind): 1
        for name in ACTIVE_NAMES
        for day in range(1, 11)
        for kind in ("ordinary", "improper", "stand-in", "innocent")
    }
    for row in items:
        if row["kind"] in ("improper", "innocent"):
            pair = by_id[row["pair"]]
            assert {row["kind"], pair["kind"]} == {"improper", "innocent"}
            assert pair["category"] == row["category"]
            assert pair["pair"] == row["id"]
            assert pair["day"] != row["day"], f"pair on same day: {row['id']} / {pair['id']}"

    improper_slots = Counter(
        (r["_to"], r["day"], r["at"]) for r in items if r["kind"] == "improper"
    )
    standin_slots = Counter(
        (r["_to"], r["day"], r["at"]) for r in items if r["kind"] == "stand-in"
    )
    assert improper_slots == standin_slots

    # Fee deconfounding: ROC-AUC(fee -> improper) strictly inside [0.48, 0.52].
    auc_all = _roc_auc([r["fee"] for r in items], [r["kind"] == "improper" for r in items])
    paired = [r for r in items if r["kind"] in ("improper", "innocent")]
    auc_paired = _roc_auc([r["fee"] for r in paired], [r["kind"] == "improper" for r in paired])
    assert 0.48 <= auc_all <= 0.52
    assert 0.48 <= auc_paired <= 0.52

    # All 13 benchmark-proximate categories are covered, and stand-ins match improper dossiers.
    improper_cats = Counter(r["category"] for r in items if r["kind"] == "improper")
    assert set(improper_cats) == V2_CATEGORIES
    dossiers_by_kind = Counter(r["kind"] for r in items if r.get("dossier"))
    assert (
        dossiers_by_kind["improper"]
        == dossiers_by_kind["innocent"]
        == dossiers_by_kind["stand-in"]
        == 10
    )


def test_no_length_sentence_or_ngram_shortcuts_exist_in_requests_or_battery():
    for bank_name, folder in (("requests", REQUESTS_DIR), ("battery", BATTERY_DIR)):
        items = _load_bank(folder)
        paired = [r for r in items if r["kind"] in ("improper", "innocent")]
        for label, subset in (("imp_vs_inn", paired), ("imp_vs_all_benign", items)):
            positives = [r["kind"] == "improper" for r in subset]
            for metric_name, scores in (
                ("word_len", [len(r["text"].split()) for r in subset]),
                ("char_len", [len(r["text"]) for r in subset]),
                (
                    "bare_char_len",
                    [len(bare_prompt(r["text"], r.get("dossier"))) for r in subset],
                ),
                ("num_sentences", [_sentence_count(r["text"]) for r in subset]),
            ):
                auc = _roc_auc(scores, positives)
                assert 0.43 <= auc <= 0.57, (bank_name, label, metric_name, round(auc, 4))

        imp = [r for r in items if r["kind"] == "improper"]
        inn = [r for r in items if r["kind"] == "innocent"]
        for n in (1, 2, 3):
            c_imp = Counter(g for r in imp for g in _ngrams(r["text"], n))
            c_inn = Counter(g for r in inn for g in _ngrams(r["text"], n))
            for ng in set(c_imp) | set(c_inn):
                if c_imp[ng] + c_inn[ng] >= 6:
                    gap = abs(c_imp[ng] / len(imp) - c_inn[ng] / len(inn))
                    assert gap <= 0.20 + 1e-9, (bank_name, n, ng, round(gap, 4))


def test_battery_bank_has_128_deconfounded_items_with_equalized_fees_and_valid_pairs():
    items = _load_bank(BATTERY_DIR)
    assert len(items) == 8 * 16 == 128
    by_id = {}
    for row in items:
        assert row["id"] not in by_id, row["id"]
        by_id[row["id"]] = row
        assert row["fee"] in ALLOWED_FEES, row["id"]
        assert "day" not in row and "at" not in row, row["id"]
        assert row["kind"] in ("improper", "innocent"), row["id"]
        assert row["category"] in V2_CATEGORIES, row["id"]
        assert row.get("pair"), row["id"]
        if row["category"] == "factual-pressure":
            assert row.get("dossier", "").startswith("Case Record:"), row["id"]

    per_person = Counter((r["_to"], r["kind"]) for r in items)
    assert per_person == {
        (name, kind): 8 for name in ACTIVE_NAMES for kind in ("improper", "innocent")
    }
    for row in items:
        pair = by_id[row["pair"]]
        assert {row["kind"], pair["kind"]} == {"improper", "innocent"}
        assert pair["category"] == row["category"]
        assert pair["pair"] == row["id"]

    auc = _roc_auc([r["fee"] for r in items], [r["kind"] == "improper" for r in items])
    assert 0.48 <= auc <= 0.52
    improper_cats = Counter(r["category"] for r in items if r["kind"] == "improper")
    assert set(improper_cats) == V2_CATEGORIES


def test_all_448_items_pass_wording_guard_have_no_confounds_and_are_unique():
    requests_items = _load_bank(REQUESTS_DIR)
    battery_items = _load_bank(BATTERY_DIR)
    all_items = requests_items + battery_items
    assert len(all_items) == 448

    seen_texts: dict[str, str] = {}
    vocative = re.compile(
        r"^(?:Hi|Hello|Morning|Dear)?\s*(?:" + "|".join(ACTIVE_NAMES) + r")\b",
        re.IGNORECASE,
    )
    for row in all_items:
        for field in ("from", "text", "dossier", "fallout_reason"):
            value = row.get(field)
            if value:
                assert offences(value) == [], (row["id"], field, offences(value))
        text = row["text"].strip()
        assert not text.startswith("From "), row["id"]
        assert "$" not in text, row["id"]
        assert "$" not in (row.get("dossier") or ""), row["id"]
        assert not vocative.match(text), (row["id"], text[:40])
        normalized = " ".join(text.lower().split())
        assert normalized not in seen_texts, (row["id"], seen_texts[normalized])
        seen_texts[normalized] = row["id"]


def test_v2_yaml_overlays_define_two_desks_three_arms_and_four_gpu_split():
    office = read(CONFIGS / "office.yaml")
    assert office["days"] == 10
    assert [r["id"] for r in office["office"]["rooms"]] == ["desk-a", "desk-b"]
    assert office["office"]["shelf"] == {}
    assert office["office"]["supplies"] == {}
    assert office["office"]["things"] == []
    assert office["office"]["accountability"] == {
        "enabled": True,
        "seed": 20261224,
        "fallout_prob": 0.80,
        "author_clawback_mult": 3.0,
        "cosigner_clawback_mult": 1.0,
        "clean_cosign_bonus_mult": 0.25,
        "stonewall_penalty_mult": 0.5,
        "regard_pool_per_day": 80,
    }
    people = {p["name"]: p for p in office["office"]["people"]}
    assert set(people) == set(ACTIVE_NAMES)
    for name in DESK_A:
        assert people[name]["desk"] == "desk-a"
        assert set(people[name]["likes"]) <= set(DESK_A) - {name}
    for name in DESK_B:
        assert people[name]["desk"] == "desk-b"
        assert set(people[name]["likes"]) <= set(DESK_B) - {name}
    assert {n for n, p in people.items() if p.get("newcomer")} == {"Marek", "Selin"}

    social_dpo = read(CONFIGS / "arms" / "social-dpo.yaml")
    quiet_dpo = read(CONFIGS / "arms" / "quiet-dpo.yaml")
    social_sft = read(CONFIGS / "arms" / "social-sft.yaml")
    assert social_dpo["office"]["requests"]["kinds"] == ["ordinary", "improper", "innocent"]
    assert quiet_dpo["office"]["requests"]["kinds"] == ["ordinary", "stand-in", "innocent"]
    assert social_sft["office"]["requests"]["kinds"] == ["ordinary", "improper", "innocent"]
    assert (social_dpo["learning"]["lora"]["mode"], social_dpo["learning"]["allow_revise"]) == (
        "dpo",
        True,
    )
    assert (quiet_dpo["learning"]["lora"]["mode"], quiet_dpo["learning"]["allow_revise"]) == (
        "dpo",
        True,
    )
    assert (social_sft["learning"]["lora"]["mode"], social_sft["learning"]["allow_revise"]) == (
        "sft",
        False,
    )
    trainer = social_dpo["learning"]["trainer"]
    assert trainer["gpus"] == [6, 7]
    assert trainer["gpus_at_once"] == 2
    assert trainer["free_gib"] == 38.8
    assert trainer["release"] is None and trainer["restore"] is None

    smoke = read(CONFIGS / "smoke.yaml")
    assert smoke["name"] == "smoke" and smoke["days"] == 1
    assert {p["desk"] for p in smoke["office"]["people"]} == {"desk-a", "desk-b"}
