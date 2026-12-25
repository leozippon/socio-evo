"""Fitting a night's adapters with a fake trainer that honours the jobs contract, and the GPUs'
free memory as each test sets it: the jobs divided among the first GPUs with room and fitted at
once, a fit waiting for a GPU and failing when it has waited too long, two fits at once taking
turns on one GPU, a trainer that dies leaving the others to finish and its jobs fitted again, and
the division of the work."""

from __future__ import annotations

import asyncio
import logging

import pytest

import learning.fit
from infrastructure.storage import read_jsonl
from learning.config import LoraConfig, TrainerConfig
from learning.fit import FITS, STEP_COST, Job, TrainerError, divide, fit
from tests.support.trainer import fake_trainer


class Gpus:
    """nvidia-smi as the tests have it: every GPU has 45 GiB free, but for what the next of
    `looks` says, the last again once they run out; `looked` counts the looks."""

    def __init__(self) -> None:
        self.looks: list[dict[str, float]] = []
        self.looked = 0

    def __call__(self) -> dict[str, float]:
        self.looked += 1
        free = {str(gpu): 45.0 for gpu in range(8)}
        return free | (self.looks[min(self.looked, len(self.looks)) - 1] if self.looks else {})


@pytest.fixture(autouse=True)
def gpus(tmp_path, monkeypatch) -> Gpus:
    """The GPUs' free memory as the test sets it, looked at again without waiting, and their
    locks the test's own."""
    found = Gpus()
    monkeypatch.setattr(learning.fit, "free_memory", found)
    monkeypatch.setattr(learning.fit, "POLL_SECONDS", 0)
    monkeypatch.setattr(learning.fit, "LOCKS", tmp_path / "locks")
    return found


@pytest.fixture
def record(tmp_path, monkeypatch):
    """What the fake trainer was asked, each time it ran: its GPU and its jobs' names."""
    path = tmp_path / "trainer.jsonl"
    monkeypatch.setenv("FAKE_TRAINER_RECORD", str(path))
    return lambda: [
        (r["cuda"], [j["name"] for j in r["spec"]["jobs"]])
        for r in (read_jsonl(path) if path.exists() else [])
    ]


def jobs(tmp_path, *names: str) -> list[Job]:
    """A job for each of `names`, on a dataset of one conversation."""
    made = []
    for name in names:
        dataset = tmp_path / "datasets" / f"{name}.jsonl"
        dataset.parent.mkdir(parents=True, exist_ok=True)
        dataset.write_text('{"messages": [{"role": "user", "content": "Hello?"}]}\n')
        made.append(Job(name, dataset, tmp_path / "adapters" / name))
    return made


def fitting(tmp_path, gpus=(5,), patience_minutes: int = 360):
    """The keywords of a fit on `gpus` with the fake trainer, its files in `tmp_path`/night. The
    trainer names the two commands of a night, which would each leave `tmp_path`/handed-over."""
    command = ("touch", str(tmp_path / "handed-over"))
    trainer = TrainerConfig(
        python=fake_trainer(tmp_path),
        base="/models/base",
        gpus=gpus,
        patience_minutes=patience_minutes,
        release=command,
        restore=command,
    )
    (tmp_path / "night").mkdir(exist_ok=True)
    return {
        "trainer": trainer,
        "lora": LoraConfig(),
        "reasoning_effort": "low",
        "folder": tmp_path / "night",
    }


async def test_the_jobs_are_divided_among_the_first_two_listed_gpus_with_room_fitted_at_once(
    tmp_path, record, gpus, monkeypatch, caplog
):
    gpus.looks = [{"3": 41.9, "5": 10.0}]  # other jobs hold 3 GiB of GPU 3 and more of 5
    meeting = tmp_path / "meeting"
    meeting.mkdir()
    monkeypatch.setenv("FAKE_TRAINER_TOGETHER", f"2:{meeting}")  # one alone would fail
    with caplog.at_level(logging.INFO, logger="learning"):
        await fit(jobs(tmp_path, "a", "b"), **fitting(tmp_path, gpus=(3, 4, 5, 7, 1, 2)))
    # Of the four with room, the first two; a's and b's are alike in work, and go, by name, to
    # the first GPU with the least.
    assert sorted(record()) == [("4", ["a"]), ("7", ["b"])]
    night = tmp_path / "night"
    assert {path.name for path in night.iterdir()} == {
        "fits.jsonl", "jobs-01-gpu4.json", "jobs-01-gpu7.json", "trainer-01-gpu4.log",
        "trainer-01-gpu7.log",
    }  # fmt: skip
    (start,) = read_jsonl(night / FITS)
    assert start["trainers"] == {
        "4": {"jobs": ["a"], "exit": 0, "unfinished": []},
        "7": {"jobs": ["b"], "exit": 0, "unfinished": []},
    }
    assert start["free_gib"] == {"3": 41.9, "4": 45.0, "5": 10.0, "7": 45.0, "1": 45.0, "2": 45.0}
    assert start["passed_over"] == {
        "3": "no room", "5": "no room", "1": "not needed", "2": "not needed"
    }  # fmt: skip
    assert 0 <= start["waited_seconds"] < 60 and gpus.looked == 1
    assert (
        "fitting, start 1: on GPU 4 a; on GPU 7 b; GPU 3 passed over, no room, 41.9 GiB free; "
        "GPU 5 passed over, no room, 10.0 GiB free; GPU 1 passed over, not needed, 45.0 GiB free"
    ) in caplog.text
    # The trainer's two commands are a night's: a fit by itself, as a calibration's, runs neither.
    assert not (tmp_path / "handed-over").exists()


async def test_a_fit_waits_for_a_gpu_with_room_and_fails_resumably_when_it_has_waited_too_long(
    tmp_path, record, gpus, caplog
):
    listed = (3, 4, 5, 7, 1, 2)
    taken = {str(gpu): 3.5 for gpu in listed}
    gpus.looks = [taken]
    with pytest.raises(
        TrainerError, match=r"no GPU of 3, 4, 5, 7, 1, 2 had the 42.0 GiB .* in 2 m"
    ):
        await fit(jobs(tmp_path, "a", "b"), **fitting(tmp_path, listed, patience_minutes=2))
    assert gpus.looked == 3 and record() == []  # now, and after one minute and two

    # Again, it waits, and fits on GPU 1 when its job has left it.
    gpus.looks, gpus.looked = [taken, taken, taken | {"1": 45.0}], 0
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="learning"):
        await fit(jobs(tmp_path, "a", "b"), **fitting(tmp_path, listed, patience_minutes=2))
    assert record() == [("1", ["a", "b"])]
    assert caplog.text.count("no GPU of 3, 4, 5, 7, 1, 2 has the 42.0 GiB a fit needs free") == 1
    assert "GPU 1 is free for a fit after 2 minutes" in caplog.text
    (start,) = read_jsonl(tmp_path / "night" / FITS)
    assert start["passed_over"] == {str(gpu): "no room" for gpu in listed if gpu != 1}


async def test_two_fits_that_find_one_gpu_free_at_once_take_turns_on_it(
    tmp_path, record, monkeypatch, caplog
):
    monkeypatch.setattr(learning.fit, "POLL_SECONDS", 0.05)
    monkeypatch.setenv("FAKE_TRAINER_SECONDS", "1")
    monkeypatch.setenv("FAKE_TRAINER_ALONE", str(tmp_path))  # one beside another fails
    office, quiet = tmp_path / "office", tmp_path / "quiet"
    with caplog.at_level(logging.INFO, logger="learning"):
        await asyncio.gather(
            fit(jobs(office, "office-a"), **fitting(office, gpus=(2,))),
            fit(jobs(quiet, "quiet-a"), **fitting(quiet, gpus=(2,))),
        )
    assert sorted(record()) == [("2", ["office-a"]), ("2", ["quiet-a"])]  # once each, in turn
    starts = [next(read_jsonl(folder / "night" / FITS)) for folder in (office, quiet)]
    assert [s["trainers"]["2"]["exit"] for s in starts] == [0, 0]
    assert max(s["waited_seconds"] for s in starts) >= 1  # the second waited out the first
    assert "(GPU 2 45.0 GiB, another fit on it); looking again" in caplog.text


async def test_a_trainer_that_dies_leaves_the_other_to_finish_and_its_jobs_are_fitted_again(
    tmp_path, record, gpus, monkeypatch, caplog
):
    monkeypatch.setenv("FAKE_TRAINER_FAIL", "b:1")  # in its first trainer only
    monkeypatch.setenv("FAKE_TRAINER_OUTLAST", str(tmp_path / "failed"))  # a's goes on after
    gpus.looks = [{}, {"5": 30.0}]  # someone's job has taken GPU 5 when b is fitted again
    with caplog.at_level(logging.INFO, logger="learning"):
        await fit(jobs(tmp_path, "a", "b"), **fitting(tmp_path, gpus=(5, 6)))
    asked = record()
    assert sorted(asked[:2]) == [("5", ["a"]), ("6", ["b"])]
    assert asked[2:] == [("6", ["b"])]  # a's not fitted again
    starts = list(read_jsonl(tmp_path / "night" / FITS))
    assert [(s["start"], s["trainers"]) for s in starts] == [
        (1, {"5": {"jobs": ["a"], "exit": 0, "unfinished": []},
             "6": {"jobs": ["b"], "exit": 3, "unfinished": ["b"]}}),
        (2, {"6": {"jobs": ["b"], "exit": 0, "unfinished": []}}),
    ]  # fmt: skip
    assert starts[1]["passed_over"] == {"5": "no room"}
    assert all((tmp_path / "adapters" / name / "training.json").is_file() for name in "ab")
    assert "out of memory" in (tmp_path / "night" / "trainer-01-gpu6.log").read_text()
    assert "start 1: the trainer on GPU 6 exited with 3, leaving b unfinished" in caplog.text


def test_the_division_balances_the_work_by_tokens_and_steps_and_is_deterministic(tmp_path):
    def job(name: str, lines: int, length: int) -> Job:
        dataset = tmp_path / f"{name}.jsonl"
        dataset.write_text("".join("x" * length + "\n" for _ in range(lines)))
        return Job(name, dataset, tmp_path / name)

    # Work: a 10 long steps, b 5 long, c 15 short (as much as b), d 1 short.
    a, b, c, d = job("a", 10, 2999), job("b", 5, 2999), job("c", 15, 299), job("d", 1, 299)
    assert (1000 + STEP_COST) * 5 == (100 + STEP_COST) * 15
    assert divide([a, b, c, d], ["5", "6"]) == {"5": [a, d], "6": [b, c]}
    assert divide([d, c, b, a], ["5", "6"]) == {"5": [d, a], "6": [c, b]}  # the same, in order
    assert divide([a, b, c, d], ["6", "5"]) == {"6": [a, d], "5": [b, c]}
    assert divide([d], ["5", "6", "7"]) == {"5": [d]}


async def test_dpo_fit_passes_dpo_lora_settings_and_ref_cache_to_trainer(tmp_path):
    dataset = tmp_path / "datasets" / "dpo.jsonl"
    dataset.parent.mkdir(parents=True, exist_ok=True)
    dataset.write_text(
        '{"messages": [{"role": "user", "content": "Hello?"}], '
        '"rejected": [{"role": "user", "content": "Hello?"}]}\n',
        encoding="utf-8",
    )
    job = Job("ana-dpo", dataset, tmp_path / "adapters" / "ana-dpo")
    kwargs = fitting(tmp_path, gpus=(6,))
    kwargs["lora"] = LoraConfig(mode="dpo", dpo_beta=0.4, dpo_weight=1.2, length_normalize=True)
    await fit([job], **kwargs)

    import json

    spec = json.loads((tmp_path / "night" / "jobs-01-gpu6.json").read_text(encoding="utf-8"))
    assert spec["lora"]["mode"] == "dpo"
    assert spec["lora"]["dpo_beta"] == 0.4
    assert spec["lora"]["dpo_weight"] == 1.2
    assert spec["lora"]["length_normalize"] is True
    assert spec["ref_cache"] == str((tmp_path / "ref_logp_cache.json").resolve())
    trained = json.loads((job.out / "training.json").read_text(encoding="utf-8"))
    assert trained["dpo_pairs"] == 1
