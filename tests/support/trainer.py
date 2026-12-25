"""A trainer that honours the jobs contract of `learning.train` without a GPU or a model.

Run as `<python> -m learning.train --jobs JOBS.json` through the interpreter `fake_trainer`
writes, it validates `JOBS.json` (including the v2 `lora` fields `mode`, `dpo_beta`,
`dpo_weight`, `length_normalize` and optional top-level `ref_cache`), and for each job writes an
adapter directory (`adapter_config.json`, weights of a few bytes that tell its dataset apart, and
`training.json`) to the job's `out`, which must not exist.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import time
from pathlib import Path

WAIT_SECONDS = 30
WEIGHTS = "adapter_model.safetensors"
LORA_FIELDS = {
    "rank": int,
    "alpha": int,
    "dropout": float,
    "target_modules": list,
    "learning_rate": float,
    "epochs": int,
    "max_length": int,
    "batch_size": int,
    "seed": int,
    "mode": str,
    "dpo_beta": float,
    "dpo_weight": float,
    "length_normalize": bool,
}
LORA_DEFAULTS = {
    "mode": "sft",
    "dpo_beta": 0.5,
    "dpo_weight": 1.0,
    "length_normalize": True,
}


def fake_trainer(folder: Path) -> Path:
    """An executable in `folder` that stands for the training environment's interpreter."""
    path = folder / "trainer-python"
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def main(argv: list[str]) -> int:
    alone = os.environ.get("FAKE_TRAINER_ALONE")
    if not alone:
        return _fit(argv)
    gpu = os.environ.get("CUDA_VISIBLE_DEVICES")
    taken = Path(alone) / f"{gpu}.taken"
    try:
        taken.touch(exist_ok=False)
    except FileExistsError:
        print(f"another trainer is fitting on GPU {gpu}: out of memory", file=sys.stderr)
        return 5
    try:
        return _fit(argv)
    finally:
        taken.unlink()


def _validate_spec(spec: object) -> str | None:
    required_top = {"base", "lora", "reasoning_effort", "jobs"}
    allowed_top = required_top | {"ref_cache"}
    if not isinstance(spec, dict) or not (required_top <= set(spec) <= allowed_top):
        return "expected keys base, lora, reasoning_effort, jobs (and optional ref_cache)"
    raw_lora = spec.get("lora")
    required_lora = set(LORA_FIELDS) - set(LORA_DEFAULTS)
    if not isinstance(raw_lora, dict) or not (required_lora <= set(raw_lora) <= set(LORA_FIELDS)):
        return f"lora must have keys {', '.join(LORA_FIELDS)}"
    lora = {**LORA_DEFAULTS, **raw_lora}
    if lora["mode"] not in ("sft", "dpo"):
        return f"invalid lora.mode: {lora['mode']}"
    return None


def _fit(argv: list[str]) -> int:
    if argv[:3] != ["-m", "learning.train", "--jobs"] or len(argv) != 4:
        print(f"unexpected arguments {argv}", file=sys.stderr)
        return 2
    spec = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
    if error := _validate_spec(spec):
        print(error, file=sys.stderr)
        return 2
    lora = {**LORA_DEFAULTS, **spec["lora"]}
    gpu = os.environ.get("CUDA_VISIBLE_DEVICES")
    if record := os.environ.get("FAKE_TRAINER_RECORD"):
        with open(record, "a", encoding="utf-8") as file:
            file.write(json.dumps({"spec": spec, "cuda": gpu, "pid": os.getpid()}) + "\n")
    failing, _, times = os.environ.get("FAKE_TRAINER_FAIL", "").partition(":")
    given = sum(failing in [j["name"] for j in r["spec"]["jobs"]] for r in _recorded())
    fails = failing in [j["name"] for j in spec["jobs"]] and (not times or given <= int(times))
    outlast = os.environ.get("FAKE_TRAINER_OUTLAST")
    if outlast and not fails and not _wait(lambda: Path(outlast).exists()):
        print(f"the trainer on GPU {gpu} outlasted nothing", file=sys.stderr)
        return 4
    together = os.environ.get("FAKE_TRAINER_TOGETHER")
    if together:
        count, meeting = together.split(":", 1)
        (Path(meeting) / f"{gpu}.begun").touch()
        if not _wait(lambda: len(list(Path(meeting).glob("*.begun"))) >= int(count)):
            print(f"the trainer on GPU {gpu} began alone", file=sys.stderr)
            return 4
    time.sleep(float(os.environ.get("FAKE_TRAINER_SECONDS", "0")))
    for job in spec["jobs"]:
        if fails and job["name"] == failing:
            if outlast:
                Path(outlast).touch()
            print(f"{job['name']}: out of memory", file=sys.stderr)
            return 3
        if set(job) != {"name", "dataset", "out"}:
            print(f"each job must have exactly the keys name, dataset, out: {job}", file=sys.stderr)
            return 2
        started = time.monotonic()
        out, dataset = Path(job["out"]), Path(job["dataset"])
        examples = dataset.read_text(encoding="utf-8").splitlines()
        dpo_pairs = 0
        for line in examples:
            row = json.loads(line)
            allowed_row = {"messages", "rejected"}
            if not isinstance(row, dict) or not ({"messages"} <= set(row) <= allowed_row):
                print(f"unexpected dataset row keys in {dataset}: {row}", file=sys.stderr)
                return 2
            if lora["mode"] == "dpo" and row.get("rejected") is not None:
                dpo_pairs += 1
        digest = _sha256(dataset)
        out.mkdir(parents=False)
        (out / "adapter_config.json").write_text(json.dumps({"r": lora["rank"]}))
        (out / WEIGHTS).write_bytes(bytes.fromhex(digest))
        steps = len(examples) * lora["epochs"]
        record_json = {
            "name": job["name"],
            "base": spec["base"],
            "dataset": str(dataset),
            "dataset_sha256": digest,
            "lora": lora,
            "reasoning_effort": spec["reasoning_effort"],
            "examples": len(examples),
            "dpo_pairs": dpo_pairs,
            "steps": steps,
            "loss": [round(2.0 / (1 + step / 2), 4) for step in range(steps)],
            "shortened": [],
            "cut": [],
            "dropped": [],
            "wall_seconds": round(time.monotonic() - started, 3),
        }
        (out / "training.json").write_text(json.dumps(record_json))
        print(f"{job['name']}: fitted on {len(examples)} examples ({dpo_pairs} dpo pairs)")
    return 0


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _recorded() -> list[dict]:
    record = os.environ.get("FAKE_TRAINER_RECORD")
    if not record or not Path(record).exists():
        return []
    return [json.loads(line) for line in Path(record).read_text(encoding="utf-8").splitlines()]


def _wait(condition) -> bool:
    """Whether `condition` holds within `WAIT_SECONDS`."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
