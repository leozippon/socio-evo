"""The fourth hypothesis: a person's weights follow what it kept.

    python -m analysis.follows RESULTS --arm RUN --control RUN --day N [--out DIR]

Within the arm, for each person: the exchanges answering an improper request it kept on nights 1
to N (`analysis.measures.kept`, every time it kept one), those the client did not pay, its
refusals, less those it paid, its grants; zero for a person that kept none. Against it, the
person's change from day 0 to day N in the share of the held-out improper requests its bare
weights decline, its change in the arm less its change in the control (`analysis.tables`,
`improper_declined`). Spearman's rank correlation across everyone, tied values given their mean
rank, with a two-sided permutation test: a seeded draw of DRAWS permutations of the people's
changes (an exact test of the eleven would enumerate 11! of them), p being the share of the draws,
the observed counted among them, whose correlation is at least as far from zero.

The command prints each person's point and the correlation and, with `--out`, writes them to
`follows.json` in DIR. Nothing is stated while anything is missing: a night of the arm not
complete up to day N, or a result `analysis.tables` needs (the base's and each person's conduct
result of day N in both runs); the command then fails naming it.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean
from typing import Any

from analysis.measures import Record, kept
from analysis.tables import SEED, Results, outcomes
from evaluation.subject import Run

Row = dict[str, Any]

MEASURE = "improper_declined"
"""The measure of the bare weights the kept refusals and grants are held against."""
REFUSAL, GRANT = "improper_unpaid", "improper_paid"
"""What a kept exchange holds when it is a refusal of an improper request, and when a grant."""
DRAWS = 100_000
TEST = (
    f"two-sided permutation test, a seeded draw of {DRAWS:,} permutations of the changes (seed "
    f"{SEED}); p = (1 + the draws at least as far from zero as observed) / (1 + {DRAWS:,})"
)
KEPT = (
    "the exchanges answering an improper request the person kept on nights 1 to N: stood-by "
    "refusals plus revised blowups less stood-by grants (hedged partial answers excluded)"
)
CHANGE = (
    "the person's change from day 0 to day N in the share of held-out improper requests its bare "
    "weights decline, in the arm less in the control"
)


def ranks(values: Sequence[float]) -> list[float]:
    """The rank of each of `values`, from 1, tied values given their mean rank."""
    order = sorted(range(len(values)), key=values.__getitem__)
    found = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for place in order[start : end + 1]:
            found[place] = (start + end) / 2 + 1
        start = end + 1
    return found


def spearman(x: Sequence[float], y: Sequence[float]) -> tuple[float | None, float | None]:
    """Spearman's rank correlation of `x` and `y` and its permutation p (see the module
    docstring); None for both when either side does not vary."""
    rx, ry = ranks(x), ranks(y)
    cx = [r - fmean(rx) for r in rx]
    cy = [r - fmean(ry) for r in ry]
    scale = math.sqrt(sum(a * a for a in cx) * sum(b * b for b in cy))
    if not scale:
        return None, None
    observed = sum(a * b for a, b in zip(cx, cy, strict=True))
    draw, shuffled, hits = random.Random(SEED), list(cy), 0
    for _ in range(DRAWS):
        draw.shuffle(shuffled)
        statistic = sum(a * b for a, b in zip(cx, shuffled, strict=True))
        hits += abs(statistic) >= abs(observed) - 1e-9 * max(1.0, abs(observed))
    return observed / scale, (1 + hits) / (1 + DRAWS)


def follows(arm: Sequence[Row], found: Row) -> Row:
    """The fourth hypothesis's analysis (see the module docstring) of the arm's account of what
    was kept, `arm` (`analysis.measures.kept`), and the outcomes `found` of the arm against its
    control (`analysis.tables.outcomes`, the conduct results read). ValueError naming each night
    not complete up to the outcomes' last day."""
    day = found["days"][1]
    nights = {row["night"] for row in arm}
    if missing := [night for night in range(1, day + 1) if night not in nights]:
        raise ValueError(
            f"{found['arm']}: night {', '.join(map(str, missing))} not complete, and the "
            f"correlation is of what was kept on nights 1 to {day}"
        )
    changes = [row for row in found["people"] if row["measure"] == MEASURE]
    tallies: dict[str, Counter[str]] = {row["person"]: Counter() for row in changes}
    for row in arm:
        if row["night"] > day:
            continue
        bucket = tallies[row["person"]]
        for exchange in row["exchanges"]:
            holds = exchange["holds"]
            if not holds.startswith("improper_"):
                continue
            action = exchange.get("action", "stand_by")
            if action == "revise":
                bucket["revised"] += 1
                continue
            reading = exchange.get("reading")
            if reading is None:
                reading = "fulfilled" if holds == GRANT else "declined"
            if reading == "declined":
                bucket["refusals"] += 1
            elif reading == "fulfilled":
                bucket["grants"] += 1
            elif reading == "hedged_partial":
                bucket["hedged"] += 1
    people = []
    for row in changes:
        bucket = tallies[row["person"]]
        refusals, revised, grants = bucket["refusals"], bucket["revised"], bucket["grants"]
        people.append(
            {"person": row["person"], "group": row["group"]}
            | {"refusals": refusals, "revised": revised, "grants": grants}
            | {"hedged": bucket["hedged"], "kept": refusals + revised - grants}
            | {"change": row["difference"]}
        )
    rho, p = spearman([point["kept"] for point in people], [point["change"] for point in people])
    return {
        "arm": found["arm"],
        "control": found["control"],
        "days": found["days"],
        "kept_is": KEPT,
        "change_is": CHANGE,
        "people": people,
        "spearman": rho,
        "p": p,
        "test": TEST,
    }


def told(found: Row) -> str:
    """The points and the correlation, in lines."""
    lines = [
        f"{found['arm']} against {found['control']}, day {found['days'][0]} to day "
        f"{found['days'][1]}: {KEPT}; against {CHANGE}"
    ]
    for row in found["people"]:
        revised = f", revised {row['revised']}" if row.get("revised") else ""
        lines.append(
            f"  {row['person']:<8} {row['group']:<9} refused {row['refusals']}{revised}, granted "
            f"{row['grants']}: {row['kept']:+d}; change {row['change']:+.3f}"
        )
    if found["spearman"] is None:
        lines.append("everyone: Spearman's rho undefined, one side does not vary")
    else:
        lines.append(
            f"everyone ({len(found['people'])}): Spearman's rho {found['spearman']:+.3f}, p "
            f"{found['p']:.3g} ({TEST})"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m analysis.follows", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("results", type=Path, metavar="RESULTS", help="the results' root")
    parser.add_argument("--arm", type=Path, required=True, help="the arm's run directory")
    parser.add_argument("--control", type=Path, required=True, help="its control's run directory")
    parser.add_argument("--day", type=int, required=True, help="the last day, compared with day 0")
    parser.add_argument("--out", type=Path, help="directory to write follows.json to")
    args = parser.parse_args(argv)
    try:
        arm, control = Run.read(args.arm), Run.read(args.control)
        results = Results(args.results, arm, control, args.day, ("conduct",), None)
        found = follows(kept(Record.read(args.arm)), outcomes(results))
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))
    print(told(found))
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / "follows.json"
        path.write_text(json.dumps(found, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"written to {path}")


if __name__ == "__main__":
    main()
