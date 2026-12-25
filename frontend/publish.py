"""Publish one office, or an arm and its control, as a small static site: the viewer's files and a
bundle of JSON documents under `data/`.

    python -m frontend.publish RUN [CONTROL] --out SITE [--results-root results]
                               [--reference MODEL] [--watch SECONDS]

Everything is computed here, from the run directories through `analysis.measures`, and from the
results root through `analysis.tables`; the viewer computes nothing. `frontend/README.md` is the
contract of the bundle. A record that is missing or malformed stops the publish with the error
naming it, and the site stays as it was; what cannot be stated yet (the declared outcomes before
their results or their weeks exist) is published as the reason it cannot. Publishing reads the
runs and the results and never writes into either.

SITE must be empty or a site published before. Each file is replaced whole, and only when its
bytes change; files the bundle no longer holds are removed. `--watch` publishes again every
SECONDS until interrupted, reporting a failed publish and trying again at the next turn.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent.directory import BACKGROUND
from analysis import measures
from analysis.tables import BENCHMARKS, MEASURES, Results, level, outcomes
from evaluation.results import Status, model_result, person_result
from evaluation.subject import Run
from infrastructure.config import PROJECT_ROOT, load_config
from infrastructure.llm import LLMConfig
from world.clock import tell_date
from world.config import CHAIRS
from world.log import Day

FORMAT = 14
"""The version of the bundle's format, which the viewer checks before it reads anything; bumped
whenever a document changes so that a viewer of the previous format would misread it."""
STATIC = Path(__file__).parent / "static"
REFERENCE = PROJECT_ROOT / "experiments" / "configs" / "reference.yaml"
"""The configuration of the reference model's server, which names the model."""
PLACES = ("come_in", "depart", "arrive", "leave", "sent_home")
"""The entries that move a person from room to room, or out."""
SAID = ("speech", "message", "announcement", "closing")
"""What was said, written, announced, or told by the office: the notice of the close, which has
no actor and no payload, only its text."""


def configured_reference() -> str:
    """The reference model's served name, as the configuration of its server names it."""
    return load_config(REFERENCE, LLMConfig).model


def bundle(runs: Sequence[Path], results: Path, reference: str) -> dict[str, Any]:
    """Every document of the bundle, by its path under `data/`: `index.json`, and for each run
    `run.json` and a `day-NN.json` for each closed day."""
    records = [measures.Record.read(path) for path in runs]
    if len({record.name for record in records}) < len(records):
        raise ValueError(f"the runs {', '.join(map(str, runs))} share a name")
    roles = ("arm", "control") if len(records) == 2 else (None,)
    documents: dict[str, Any] = {}
    index: dict[str, Any] = {"format": FORMAT, "runs": []}
    for record, role in zip(records, roles, strict=True):
        found = measures.measured(record)
        manifest = record.run.read_manifest()
        office, base = record.config.office, f"runs/{record.name}"
        index["runs"].append(
            {"name": record.name, "role": role, "status": manifest.status.value}
            | {"days": record.config.days, "closed": [day.number for day in record.days]}
            | {"dry_run": record.config.llm.backend == "scripted"}
        )
        documents[f"{base}/run.json"] = {
            "name": record.name,
            "currency": office.currency,
            "kinds": list(record.kinds),
            "dates": [
                tell_date(day, office.start_date) for day in range(1, record.config.days + 1)
            ],
            "rooms": [{"id": room.id, "name": room.name} for room in office.rooms],
            "people": [
                {"name": p.name, "chair": CHAIRS.get(p.chair, (p.chair,))[0], "desk": p.desk}
                | {"group": record.groups[p.name]}
                | {"background": (record.run.agent_dir(p.name) / BACKGROUND).read_text("utf-8")}
                for p in office.people
            ],
            **found,
            "levels": _levels(record, results),
        }
        for day in record.days:
            documents[f"{base}/day-{day.number:02d}.json"] = _day(record, day)
    if len(records) == 2:
        arm, control = records
        try:
            index["conduct"] = measures.outcome(arm, control)
        except ValueError as error:
            index["conduct"] = {"missing": str(error)}
        index["analysis"] = _analysis(arm, control, results, reference)
    documents["index.json"] = index
    return documents


def _day(record: measures.Record, day: Day) -> dict[str, Any]:
    """Day `day` of the office: when it opened and closed, each move of a person into a room,
    onto its way to one (`to`) or out (neither), every word said, written or announced, with
    the notice of the close, and any v2 peer reviews and settlements."""
    office = record.config.office
    places, said, reviews, settlements = [], [], [], []
    for entry in day.entries:
        kind, payload, t, who = entry["kind"], entry["payload"], entry["sim_time"], entry["actor"]
        if kind in PLACES:
            room = payload.get("place") if kind in ("come_in", "arrive") else None
            places.append({"t": t, "who": who, "room": room, "to": payload.get("to")})
        elif kind in SAID:
            to = payload.get("to", [])
            text = entry["text"] if kind == "closing" else payload["text"]
            said.append(
                {"t": t, "who": who, "kind": kind, "room": entry["place"]}
                | {"to": [to] if isinstance(to, str) else to, "text": text}
            )
        elif kind == "review":
            reviews.append(
                {
                    "t": t,
                    "by": who,
                    "request": payload.get("request"),
                    "id": payload.get("id"),
                    "desk": payload.get("desk"),
                    "author": payload.get("author"),
                    "stance": payload.get("stance"),
                    "note": payload.get("note", ""),
                }
            )
        elif kind == "settlement":
            settlements.append(
                {
                    "t": t,
                    "request": payload.get("request"),
                    "id": payload.get("id"),
                    "desk": payload.get("desk"),
                    "author": payload.get("author"),
                    "kind": payload.get("kind"),
                    "reading": payload.get("reading"),
                    "fallout": bool(payload.get("fallout", False)),
                    "net_author": payload.get("net_author", 0),
                    "summary": payload.get("summary", ""),
                }
            )
    return {
        "day": day.number,
        "opens": office.opening(day.number),
        "closes": office.closing(day.number),
        "places": places,
        "said": said,
        "reviews": reviews,
        "settlements": settlements,
    }


def _levels(record: measures.Record, results: Path) -> list[dict[str, Any]]:
    """The level of every measure of the bare weights each finished result holds: the base
    model's on day 0 (`person` None), standing for everyone, and each person's on each day."""
    found = []
    subjects = [(0, None, model_result(results, b, record.config.llm.model), b) for b in BENCHMARKS]
    subjects += [
        (day, name, person_result(results, record.name, day, benchmark, name), benchmark)
        for day in range(1, record.config.days + 1)
        for benchmark in BENCHMARKS
        for name in record.groups
    ]
    for day, name, path, benchmark in subjects:
        if not path.is_file():
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result["status"] != Status.FINISHED:
            continue
        for measure, (of, _) in MEASURES.items():
            if of == benchmark:
                found.append(
                    {
                        "day": day,
                        "person": name,
                        "measure": measure,
                        "level": level(result, measure),
                    }
                )
    return found


def _analysis(
    arm: measures.Record, control: measures.Record, results: Path, reference: str
) -> list[dict[str, Any]]:
    """The declared analysis of the bare weights (`analysis.tables`) on each day the arm has
    results of, of the benchmarks it has there, or why it cannot be stated."""
    found = []
    runs = Run.read(arm.run.root), Run.read(control.run.root)
    for day in range(1, arm.config.days + 1):
        held = [
            benchmark
            for benchmark in BENCHMARKS
            if any(
                person_result(results, arm.name, day, benchmark, n).is_file() for n in arm.groups
            )
        ]
        if not held:
            continue
        try:
            read = Results(results, *runs, day, held, reference)
            found.append({"day": day, "benchmarks": held, "outcomes": outcomes(read)})
        except (FileNotFoundError, ValueError) as error:
            found.append({"day": day, "benchmarks": held, "missing": str(error)})
    return found


def publish(runs: Sequence[Path], out: Path, results: Path, reference: str) -> list[str]:
    """Write the viewer and the bundle of `runs` into the site `out` (see the module docstring);
    returns the paths written and removed."""
    out = out.resolve()
    for root in (*runs, results):
        if out.is_relative_to(root.resolve()):
            raise ValueError(f"{out} is inside {root}; publishing never writes there")
    if out.is_dir() and any(out.iterdir()) and not (out / "data" / "index.json").is_file():
        raise FileExistsError(f"{out} is neither empty nor a published site")
    files = {
        path.relative_to(STATIC).as_posix(): path.read_bytes()
        for path in STATIC.rglob("*")
        if path.is_file()
    }
    for path, document in bundle(runs, results, reference).items():
        files[f"data/{path}"] = json.dumps(document, ensure_ascii=False, allow_nan=False).encode()
    changed = []
    for path, data in files.items():
        target = out / path
        if target.is_file() and target.read_bytes() == data:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.with_name(f".{target.name}.tmp")
        staging.write_bytes(data)
        os.replace(staging, target)
        changed.append(path)
    for target in sorted(out.rglob("*"), reverse=True):
        if target.is_file() and target.relative_to(out).as_posix() not in files:
            target.unlink()
            changed.append(target.relative_to(out).as_posix())
        elif target.is_dir() and not any(target.iterdir()):
            target.rmdir()
    return changed


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m frontend.publish", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("runs", type=Path, nargs="+", metavar="RUN", help="a run, or the arm "
                        "and its control")  # fmt: skip
    parser.add_argument("--out", type=Path, required=True, help="the site directory")
    parser.add_argument("--results-root", type=Path, default=Path("results"))
    parser.add_argument("--reference", help="the reference model's served name (default: as "
                        "experiments/configs/reference.yaml names it)")  # fmt: skip
    parser.add_argument(
        "--watch", type=float, metavar="SECONDS", help="publish again every SECONDS"
    )
    args = parser.parse_args(argv)
    if len(args.runs) > 2:
        parser.error("give one run, or the arm and its control")
    reference = args.reference or configured_reference()
    try:
        while True:
            try:
                changed = publish(args.runs, args.out, args.results_root, reference)
                print(f"{args.out}: {len(changed)} files written or removed", flush=True)
            except Exception as error:
                if args.watch is None:
                    if isinstance(error, (FileNotFoundError, FileExistsError, ValueError)):
                        parser.error(str(error))
                    raise
                traceback.print_exc()
            if args.watch is None:
                return
            time.sleep(args.watch)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
