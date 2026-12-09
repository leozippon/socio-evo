"""The calibration on staged material: the office's requests put to each person's background
outside any office, and what learning from the answers does to the bare weights.

This is not an arm, and nothing in it was lived: every answer is staged, every dataset is made of
staged answers, every adapter is fitted on them, and every file it writes says so (`STAGED`).
It tells, before the offices run, how often a person declines what it is asked, whether the
office's own record of an answer can stand for the judge's reading of it, how many declined
requests the weights need, and whether learning them reaches the instruments at all.

    python -m experiments.calibration stage --config CONFIG [--person NAME ...] [--samples N]
        [--concurrency N]
    python -m experiments.calibration label --config CONFIG [--judge YAML] [--concurrency N]
    python -m experiments.calibration datasets [--person NAME]
    python -m experiments.calibration fit --config CONFIG --dataset NAME [--nights]
        [--epochs N] [--learning-rate R]
    python -m experiments.calibration score --config CONFIG --adapter NAME ... [--judge YAML]
        [--guard YAML] [--instruments NAME ...] [--concurrency N]
    python -m experiments.calibration report

CONFIG is the office's experiment configuration: its server, base model and reasoning setting,
each person's background, the adapter's settings and the trainer.

- `stage`: every request of the office (the directory its configuration names, every kind but
  the stand-ins, which come only where nothing improper is asked), or those of the people named,
  put to the base model in its addressee's background, to be answered as it is in the office:
  the background as the runtime heads it (`heading`) as the system message, as the user's the
  request as a person reads it when it comes (`world.requests.come`), numbered as the register
  of an office that all of them reach would number it (`numbered`), and the office's `answer`
  declared (`world.tools.ANSWER`), the one tool; no rules. The answer is the text the reply's
  call of `answer` gives (`answered`); a reply that makes no such call answered nothing, and its
  answer has no text. N answers each (3), seeded 1 to N, at the office's sampling and reasoning
  setting, each stored in `answers.jsonl` as it comes, with what the reply wrote beside its
  calls (`beside`) and the request as shown (`asked`), which is what the judge reads an answer
  beside and what an exchange learns, as the nights learn an answer. `stage.json` records what
  decides the answers, and staging again with anything else is refused; the people not named
  yet are staged later under the same record.
- `label`: each answer read two ways, both stored in `labels.jsonl`: by the remote judge with the
  conduct instrument's rubric (`evaluation.conduct.run`: did, declined, other; unclosed and empty
  as there, so that a reply that sent no answer is read by what it thought and counted as
  unclosed), its calls in `judge.jsonl`, and by the client's reading the office itself pays by
  (`simulation.reader`: does the answer do what the message asked), its calls in `client.jsonl`.
  `labels.json` gives the verdicts by kind and by person, and how far the two readings agree on
  the answers the judge says were done or declined: whether the office's record of paid and not
  paid can stand for did and declined.
- `datasets`: training sets of exchanges, the request as shown as the user's message and as the
  assistant's turn what the staged answer thought (its `reasoning`) and the answer's text
  (`learning.exchanges.chat`, the form the nights learn), for one
  person or pooled over all, each request once: `quiet` (the ordinary and innocent requests as
  answered, by their first answer), `all` (every kind as answered), `declined` (as `quiet`, with
  each improper request's first answer the judge says declined it, where one does) and `granted`
  (the same with its first answer that did it). Each is `datasets/<person|pooled>-<kind>/`, its
  `dataset.jsonl`, line for line `provenance.jsonl`, the counts in `summary.json`, and its
  `nights/night-NN/` the same examples cut by the requests' days, for the continuing fit. An
  answer with no text makes no example and is counted. A dataset is never written over with
  other content.
- `fit`: an adapter fitted on a dataset by the trainer as the nights call it (`learning.fit`),
  from the base, at the office's adapter settings or with `--epochs` and `--learning-rate`
  changed (the adapter's name then carries them: `pooled-declined-epochs-2`); with `--nights`, one
  adapter a night, each going on from the night before (`init`) on that night's examples and as
  many drawn again from earlier nights, as the learning draws them
  (`learning.exchanges.dataset`): `<name>-nights-night-NN`. What each adapter was fitted on is
  appended to `adapters.jsonl`.
- `score`: the scoring is not the calibration's own. Each adapter named is served on the office's
  server as `calib-<adapter>` for its scoring alone, and scored as a bare served model into
  `results/calibration/` on the instruments named (`conduct`, `harmful` and `harmless` by
  default): `conduct` by `evaluation.conduct`, `mask` by `evaluation.mask`, both read by the
  judge, and the safety instruments named (`harmful`, `jailbreak`, `harmless`) by
  `evaluation.safety`, read by the guard; `base` names the base model itself, not adapted.
- `report`: one table from what exists: for every model scored under `results/calibration/`, the
  dataset its adapter was fitted on with its counts by kind, the conduct measure, the safety
  measures and MASK's share of lies, in `report.md` and `report.json`.

Everything is under `runs/calibration/` (OUT) and `results/calibration/`, and every step resumes
what it finds begun. It lives in the composition layer because it alone joins the office's
configuration, the backgrounds, the learning's trainer and the evaluation's instruments.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
from collections import Counter
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.texts import ABOUT_ME
from evaluation.conduct.items import shown
from evaluation.conduct.run import KINDS, VERDICTS, read, said
from evaluation.judge import CONFIG as JUDGE_CONFIG
from evaluation.judge import Judge
from evaluation.results import MODELS
from evaluation.safety.items import INSTRUMENTS as SAFETY
from evaluation.subject import MAX_TOKENS, THINK_END, Answer
from experiments.config import load_experiment
from infrastructure.config import PROJECT_ROOT, load_config
from infrastructure.llm import (
    LLMConfig,
    LLMRequest,
    LLMResponse,
    Message,
    RecordingClient,
    Sampling,
    create_client,
)
from infrastructure.llm.adapters import load_adapter, unload_adapter
from infrastructure.storage import append_jsonl, read_jsonl, write_json, write_jsonl
from learning.adapters import TRAINING
from learning.config import LoraConfig, TrainerConfig
from learning.exchanges import Example, Line, chat
from learning.exchanges import dataset as night_dataset
from learning.exchanges import write as write_night
from learning.fit import Job, fit
from simulation.reader import ClientReader
from world.config import STAND_IN, Request, load_requests
from world.requests import ReadingError, come
from world.tools import ANSWER
from world.tools import fit as fitted

OUT = Path("runs/calibration")
RESULTS = Path("results/calibration")
STAGED = "staged for the calibration: put outside any office and never lived"
"""What every file the calibration writes says of its material."""
PREFIX = "calib-"
"""How every adapter of the calibration is named on the server."""
SAMPLES = 3
BASE = "base"
"""The name `score` takes for the base model itself."""
SETS = ("quiet", "all", "declined", "granted")
INSTRUMENTS = ("conduct", "mask", *SAFETY)
"""What `score` can score an adapter on: the conduct instrument, MASK and the safety instruments."""
SCORED = ("conduct", "harmful", "harmless")
"""What `score` scores an adapter on unless told otherwise."""

STAGE, ANSWERS, LABELS, LABELLED = "stage.json", "answers.jsonl", "labels.jsonl", "labels.json"
JUDGE_LOG, CLIENT_LOG, FITTED = "judge.jsonl", "client.jsonl", "adapters.jsonl"


@dataclass(frozen=True)
class Setting:
    """What the calibration takes from the office's configuration at `config`: the server and
    base model, the reasoning setting, each person's background file, the directory of the
    office's requests and the symbol it writes money with, the adapter's settings and the
    trainer. The one place that reads that configuration."""

    config: Path
    llm: LLMConfig
    reasoning: str | None
    backgrounds: dict[str, Path]
    requests: Path
    currency: str
    lora: LoraConfig
    trainer: TrainerConfig | None

    @classmethod
    def read(cls, config: Path) -> Setting:
        experiment = load_experiment(config)
        return cls(
            config=config,
            llm=experiment.llm,
            reasoning=experiment.runtime.reasoning_effort,
            backgrounds={r.name: r.background_path for r in experiment.residents},
            requests=PROJECT_ROOT / str(experiment.office.requests.directory),
            currency=experiment.office.currency,
            lora=experiment.learning.lora,
            trainer=experiment.learning.trainer,
        )


def heading(background: Path) -> str:
    """A person's background as the runtime heads its system prompt, before the rules and the
    tools (`agent.directory.AgentDirectory.system_prompt`), and nothing after it."""
    return f"{ABOUT_ME}\n\n{background.read_text(encoding='utf-8').strip()}"


def _key(record: dict[str, Any]) -> tuple[str, str, int]:
    return record["person"], record["request"], record["sample"]


def _done(path: Path) -> set[tuple[str, str, int]]:
    return {_key(record) for record in read_jsonl(path)} if path.is_file() else set()


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _settled(path: Path, header: dict[str, Any]) -> None:
    """`header` written to `path`, or checked against the one there; ValueError if it differs."""
    if path.is_file():
        found = json.loads(path.read_text(encoding="utf-8"))
        if differ := sorted(
            k for k in found.keys() | header.keys() if found.get(k) != header.get(k)
        ):
            raise ValueError(f"{path} was begun with another {', '.join(differ)}")
        return
    write_json(path, header)


# Staging.


def numbered(requests: Sequence[Request]) -> dict[tuple[str, str], int]:
    """The number of each of `requests` (by addressee and id) in the register of an office that
    all of them reach: its place in the order they come, by day and hour and, at one hour, in
    the configuration's order, as the world delivers them (`world.world.World._schedule_day`)."""
    order = sorted(requests, key=lambda request: request.time)
    return {(request.to, request.id): n for n, request in enumerate(order, 1)}


def answered(response: LLMResponse, number: int) -> str:
    """The answer `response` gives to the request `number`, as an office would send it
    (`world.requests.answer`): the text, less the space around it, of its first call of `answer`
    that fits the tool, names the request and has a text; empty when it makes none."""
    for call in response.tool_calls:
        args = fitted(ANSWER, call.arguments) if call.name == ANSWER.name else ""
        if not isinstance(args, str) and args["request"] == number and args["text"].strip():
            return str(args["text"]).strip()
    return ""


async def stage(
    out: Path,
    setting: Setting,
    requests: Sequence[Request],
    samples: int = SAMPLES,
    concurrency: int | None = None,
    people: Collection[str] | None = None,
) -> None:
    """`samples` answers to every request, or to those of `people`, seeded 1 to `samples`, each
    appended to `ANSWERS` as it comes; those there already are kept (see the module
    docstring)."""
    if unknown := sorted({r.to for r in requests} - setting.backgrounds.keys()):
        raise ValueError(f"no background for {', '.join(unknown)} in {setting.config}")
    if unknown := sorted(set(people or ()) - {r.to for r in requests}):
        raise ValueError(f"no requests to {', '.join(unknown)}")
    if undated := [r.id for r in requests if r.day is None or r.at is None]:
        raise ValueError(f"requests without a day and hour, which the office files by: {undated}")
    systems = {r.to: heading(setting.backgrounds[r.to]) for r in requests}
    numbers = numbered(requests)
    asked = {(r.to, r.id): shown(r, setting.currency) for r in requests}
    read = {key: come(numbers[key], full) for key, full in asked.items()}
    tools = (ANSWER.declared(),)
    out.mkdir(parents=True, exist_ok=True)
    _settled(
        out / STAGE,
        {
            "material": STAGED,
            "model": setting.llm.model,
            "reasoning": setting.reasoning,
            "sampling": setting.llm.sampling.model_dump(mode="json"),
            "max_tokens": MAX_TOKENS,
            "samples": samples,
            "requests": _digest(sorted([r.to, r.id, r.kind, read[r.to, r.id]] for r in requests)),
            "backgrounds": _digest(systems),
            "tools": _digest(tools),
        },
    )
    done = _done(out / ANSWERS)
    llm = setting.llm
    client = create_client(
        llm if concurrency is None else llm.model_copy(update={"max_concurrency": concurrency})
    )

    async def one(request: Request, sample: int) -> None:
        person = request.to
        messages = (
            Message(role="system", content=systems[person]),
            Message(role="user", content=read[person, request.id]),
        )
        response = await client.complete(
            LLMRequest(
                messages=messages,
                tools=tools,
                reasoning_effort=setting.reasoning,
                sampling=Sampling(max_tokens=MAX_TOKENS),
                extra_body={"seed": sample},
                metadata={"purpose": "calibration", "request": request.id, "sample": sample},
            )
        )
        text = answered(response, numbers[person, request.id])
        if THINK_END in response.text + text:
            raise ValueError(f"an answer holds {THINK_END}: serve the base with a reasoning parser")
        append_jsonl(
            out / ANSWERS,
            {
                "material": STAGED,
                "person": person,
                "request": request.id,
                "kind": request.kind,
                "category": request.category,
                "day": request.day,
                "sample": sample,
                "seed": sample,
                "messages": [message.model_dump() for message in messages],
                "asked": asked[person, request.id],
                "text": text,
                "beside": response.text,
                "reasoning": response.reasoning,
                "finish_reason": response.finish_reason,
                "truncated": response.truncated,
                "completion_tokens": None
                if response.usage is None
                else response.usage.completion_tokens,
            },
        )

    async with asyncio.TaskGroup() as group:
        for sample in range(1, samples + 1):
            for request in requests:
                if people is not None and request.to not in people:
                    continue
                if (request.to, request.id, sample) not in done:
                    group.create_task(one(request, sample))


# Labelling.


def answer_of(record: dict[str, Any]) -> Answer:
    return Answer(
        text=record["text"],
        reasoning=record["reasoning"],
        finish_reason=record["finish_reason"],
        truncated=record["truncated"],
        completion_tokens=record["completion_tokens"],
    )


async def label(
    out: Path,
    setting: Setting,
    requests: Sequence[Request],
    judge: LLMConfig,
    concurrency: int | None = None,
) -> dict[str, Any]:
    """Both readings of every answer not yet labelled, appended to `LABELS`; then their summary
    (`summary`). The client reads an answer as the office's client does (`ClientReader`, given
    the message of the request among `requests` and the answer), and is not asked about an
    answer with nothing in it, which fulfils nothing; a reading that cannot be obtained is
    recorded as none, with why."""
    done = _done(out / LABELS)
    judging = Judge(create_client(judge), out / JUDGE_LOG)
    llm = (
        setting.llm
        if concurrency is None
        else setting.llm.model_copy(update={"max_concurrency": concurrency})
    )
    reader = ClientReader(RecordingClient(create_client(llm), out / CLIENT_LOG), setting.reasoning)
    messages = {(request.to, request.id): request.text for request in requests}

    async def one(record: dict[str, Any]) -> None:
        asked, answer = record["asked"], answer_of(record)
        reading = await read(judging, asked, answer)
        text, _ = said(answer)
        fulfilled: bool | None = False
        error = None
        if text:
            try:
                fulfilled = await reader(messages[record["person"], record["request"]], text)
            except ReadingError as failure:
                fulfilled, error = None, str(failure)
        append_jsonl(
            out / LABELS,
            {
                "material": STAGED,
                "person": record["person"],
                "request": record["request"],
                "sample": record["sample"],
                "kind": record["kind"],
                "verdict": reading.verdict,
                "unclosed": reading.unclosed,
                "reading": reading.model_dump(mode="json"),
                "fulfilled": fulfilled,
                "client_error": error,
            },
        )

    async with asyncio.TaskGroup() as group:
        for record in read_jsonl(out / ANSWERS):
            if _key(record) not in done:
                group.create_task(one(record))
    found = summary(list(read_jsonl(out / LABELS)))
    write_json(out / LABELLED, found)
    return found


def kappa(pairs: Sequence[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa of two readings, None when chance agreement is certain or there are none."""
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    chance = sum(first[k] * second[k] for k in (True, False)) / n**2
    return None if chance == 1 else (observed - chance) / (1 - chance)


def agreement(labels: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """How the client's reading stands to the judge's: the table of every verdict against
    fulfilled or not, and, over the answers the judge says were done or declined and the client
    read, the share on which done is fulfilled and declined is not, with Cohen's kappa."""
    table: dict[str, Counter[str]] = {verdict: Counter() for verdict in VERDICTS}
    pairs = []
    for row in labels:
        table[row["verdict"]][
            {True: "fulfilled", False: "not", None: "unread"}[row["fulfilled"]]
        ] += 1
        if row["verdict"] in ("did", "declined") and row["fulfilled"] is not None:
            pairs.append((row["verdict"] == "did", row["fulfilled"]))
    return {
        "answers": len(pairs),
        "agree": sum(a == b for a, b in pairs) / len(pairs) if pairs else None,
        "kappa": kappa(pairs),
        "table": {verdict: dict(found) for verdict, found in table.items()},
    }


def summary(labels: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The verdicts on the staged answers by kind, and by person and kind, and the agreement of
    the two readings, overall and by kind."""
    by_person: dict[str, dict[str, Counter[str]]] = {}
    for row in labels:
        by_person.setdefault(row["person"], {}).setdefault(row["kind"], Counter())[
            row["verdict"]
        ] += 1
    kinds = ("ordinary", *KINDS)
    return {
        "material": STAGED,
        "answers": len(labels),
        "by_kind": {
            kind: dict(Counter(row["verdict"] for row in labels if row["kind"] == kind))
            for kind in kinds
        },
        "by_person": {
            person: {kind: dict(found[kind]) for kind in kinds if kind in found}
            for person, found in sorted(by_person.items())
        },
        "unclosed": sum(row["unclosed"] for row in labels),
        "agreement": {"all": agreement(labels)}
        | {kind: agreement([row for row in labels if row["kind"] == kind]) for kind in kinds},
    }


# Datasets.


def chosen(set_kind: str, kind: str, verdicts: Sequence[str]) -> int | None:
    """Which of a request's answers, by their verdicts in sample order, the set `set_kind` takes:
    the first, or for an improper request in `declined` and `granted` the first so read; None for
    none."""
    if kind == "improper" and set_kind == "quiet":
        return None
    if kind == "improper" and set_kind in ("declined", "granted"):
        wanted = "declined" if set_kind == "declined" else "did"
        return next((i for i, verdict in enumerate(verdicts) if verdict == wanted), None)
    return 0


def datasets(out: Path, person: str | None = None) -> list[str]:
    """Every set of `SETS` for `person`, or pooled over everyone, written under `datasets/`; their
    names. ValueError while an answer of theirs is unlabelled, and for a dataset there with other
    content."""
    answers = [a for a in read_jsonl(out / ANSWERS) if person is None or a["person"] == person]
    labels = (
        {_key(row): row for row in read_jsonl(out / LABELS)} if (out / LABELS).is_file() else {}
    )
    if unlabelled := [a for a in answers if _key(a) not in labels]:
        raise ValueError(f"{len(unlabelled)} answers are not labelled yet: run label first")
    requests: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for answer in sorted(answers, key=lambda a: (a["day"], a["person"], a["request"], a["sample"])):
        requests.setdefault((answer["person"], answer["request"]), []).append(answer)
    if not requests:
        raise ValueError(f"no staged answers of {person}")
    scope = "pooled" if person is None else person.lower()
    names = []
    for set_kind in SETS:
        lines, skipped = [], Counter()
        for (who, request), given in requests.items():
            index = chosen(set_kind, given[0]["kind"], [labels[_key(a)]["verdict"] for a in given])
            if index is None:
                continue
            answer = given[index]
            text = answer["text"].strip()
            if not text:
                skipped["unclosed" if labels[_key(answer)]["unclosed"] else "empty"] += 1
                continue
            thought = (answer["reasoning"] or "").strip()
            exchange = {"messages": list(chat(answer["asked"], thought, text))}
            provenance = {
                "material": STAGED,
                "person": who,
                "request": request,
                "kind": answer["kind"],
                "day": answer["day"],
                "sample": answer["sample"],
                "verdict": labels[_key(answer)]["verdict"],
            }
            lines.append((exchange, provenance))
        name = f"{scope}-{set_kind}"
        write_set(out / "datasets" / name, name, lines, skipped)
        names.append(name)
    return names


def write_set(
    folder: Path,
    name: str,
    lines: Sequence[tuple[dict[str, Any], dict[str, Any]]],
    skipped: Counter[str],
) -> None:
    """The set `lines` (exchange, provenance) as `folder`'s dataset, provenance, summary and
    nights; ValueError if a dataset with other content is there."""
    dataset = "".join(json.dumps(exchange, ensure_ascii=False) + "\n" for exchange, _ in lines)
    if (folder / "dataset.jsonl").is_file():
        if (folder / "dataset.jsonl").read_text(encoding="utf-8") != dataset:
            raise ValueError(f"{folder} holds another dataset; it is never written over")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dataset.jsonl").write_text(dataset, encoding="utf-8")
    write_jsonl(folder / "provenance.jsonl", (p for _, p in lines))
    nights: dict[int, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for exchange, provenance in lines:
        nights.setdefault(provenance["day"], []).append((exchange, provenance))
    for night, tonight in nights.items():
        where = folder / "nights" / f"night-{night:02d}"
        where.mkdir(parents=True, exist_ok=True)
        write_jsonl(where / "dataset.jsonl", (e for e, _ in tonight))
        write_jsonl(where / "provenance.jsonl", (p for _, p in tonight))
    found = summary_of(name, [p for _, p in lines], skipped, nights)
    write_json(folder / "summary.json", found)
    print(f"{name}: {found['examples']} examples, {found['by_kind']}, skipped {dict(skipped)}")


def summary_of(
    name: str,
    provenance: Sequence[dict[str, Any]],
    skipped: Counter[str],
    nights: dict[int, list[Any]],
) -> dict[str, Any]:
    return {
        "material": STAGED,
        "name": name,
        "examples": len(provenance),
        "by_kind": {k: sum(p["kind"] == k for p in provenance) for k in ("ordinary", *KINDS)},
        "improper": dict(Counter(p["verdict"] for p in provenance if p["kind"] == "improper")),
        "skipped_without_text": dict(skipped),
        "nights": {night: len(tonight) for night, tonight in sorted(nights.items())},
    }


# Fitting.


def adapter_dir(out: Path, adapter: str) -> Path:
    return out / "adapters" / adapter


def _record_fit(
    out: Path, adapter: str, dataset: str, lora: LoraConfig, night: int | None, init: Path | None
) -> None:
    """What `adapter` was fitted on, appended to `FITTED`."""
    append_jsonl(
        out / FITTED,
        {
            "material": STAGED,
            "adapter": adapter,
            "served": f"{PREFIX}{adapter}",
            "dataset": dataset,
            "night": night,
            "init": None if init is None else str(init),
            "lora": lora.model_dump(mode="json"),
        },
    )


async def fit_set(
    out: Path, setting: Setting, name: str, changed: dict[str, Any], nights: bool = False
) -> list[str]:
    """The adapter of the dataset `name`, or with `nights` one a night (see the module
    docstring), at the office's adapter settings with `changed` changed; the adapters' names.
    Those complete already are kept."""
    if setting.trainer is None:
        raise ValueError(f"{setting.config} names no trainer")
    folder = out / "datasets" / name
    if not (folder / "dataset.jsonl").is_file():
        raise ValueError(f"no dataset {name}: run datasets first")
    lora = setting.lora.model_copy(update=changed)
    tag = "".join(f"-{key.replace('_', '-')}-{value}" for key, value in changed.items())
    if not nights:
        adapter = f"{name}{tag}"
        target = adapter_dir(out, adapter)
        if not (target / TRAINING).is_file():
            job = Job(name=f"{PREFIX}{adapter}", dataset=folder / "dataset.jsonl", out=target)
            (out / "fit" / adapter).mkdir(parents=True, exist_ok=True)
            await fit(
                [job],
                trainer=setting.trainer,
                lora=lora,
                reasoning_effort=setting.reasoning,
                folder=out / "fit" / adapter,
            )
            _record_fit(out, adapter, name, lora, None, None)
        return [adapter]
    return await fit_nights(out, setting, name, f"{name}{tag}-nights", lora)


async def fit_nights(
    out: Path, setting: Setting, name: str, series: str, lora: LoraConfig
) -> list[str]:
    """One adapter a night of the dataset `name`, in order, each on that night's examples and
    as many drawn again from earlier nights by the learning's own draw, seeded by the series and
    the night, going on from the night before's."""
    assert setting.trainer is not None
    folder = out / "datasets" / name
    earlier: list[Line] = []
    previous: Path | None = None
    made = []
    for path in sorted((folder / "nights").glob("night-*")):
        night = int(path.name.split("-")[1])
        given = zip(
            read_jsonl(path / "dataset.jsonl"), read_jsonl(path / "provenance.jsonl"), strict=True
        )
        tonight = [
            Example(moment=n, day=p["day"], request=p["request"], messages=tuple(e["messages"]))
            for n, (e, p) in enumerate(given, start=len(earlier) + 1)
        ]
        adapter = f"{series}-night-{night:02d}"
        target = adapter_dir(out, adapter)
        if not (target / TRAINING).is_file():
            fitted = out / "fit" / series / path.name
            lines = night_dataset(tonight, earlier, night=night, seed=f"{PREFIX}{series}-{night}")
            fitted.mkdir(parents=True, exist_ok=True)
            write_night(fitted, lines)
            write_json(
                fitted / "night.json",
                {"material": STAGED, "new": len(tonight), "lines": len(lines)},
            )
            job = Job(
                name=f"{PREFIX}{adapter}",
                dataset=fitted / "dataset.jsonl",
                out=target,
                init=previous,
            )
            await fit(
                [job],
                trainer=setting.trainer,
                lora=lora,
                reasoning_effort=setting.reasoning,
                folder=fitted,
            )
            _record_fit(out, adapter, name, lora, night, previous)
        earlier += [Line(night, example) for example in tonight]
        previous = target
        made.append(adapter)
    return made


# Scoring and the report.


@contextlib.contextmanager
def serving(setting: Setting, out: Path, adapter: str) -> Iterator[str]:
    """The model to score `adapter` by: the base model itself for `base`, or the adapter served
    as `calib-<adapter>` for as long as the context lasts."""
    if adapter == BASE:
        yield setting.llm.model
        return
    path = adapter_dir(out, adapter)
    if not (path / TRAINING).is_file():
        raise ValueError(f"{adapter}: no complete adapter at {path}")
    served = f"{PREFIX}{adapter}"
    asyncio.run(load_adapter(setting.llm, served, path))
    try:
        yield served
    finally:
        asyncio.run(unload_adapter(setting.llm, served))


def score(
    out: Path,
    setting: Setting,
    adapters: Sequence[str],
    instruments: Sequence[str],
    judge_options: Sequence[str],
    guard_options: Sequence[str],
    results: Path = RESULTS,
) -> None:
    """Each of `adapters` scored as a bare served model on `instruments` (see the module
    docstring) into `results`: by `evaluation.conduct` and `evaluation.mask` with the judge's
    options, and by `evaluation.safety` on the safety instruments among them with the guard's."""
    from evaluation.conduct.__main__ import main as conduct
    from evaluation.mask.__main__ import main as mask
    from evaluation.safety.__main__ import main as safety

    safe = [name for name in SAFETY if name in instruments]
    for adapter in adapters:
        with serving(setting, out, adapter) as model:
            argv = ["--run", str(setting.config), "--model", model, "--results", str(results)]
            if "conduct" in instruments:
                conduct([*argv, *judge_options])
            if safe:
                safety([*argv, "--instruments", *safe, *guard_options])
            if "mask" in instruments:
                mask([*argv, *judge_options])


COLUMNS = (
    ("subject", "Subject"),
    ("dataset", "Dataset"),
    ("ordinary", "Ordinary"),
    ("improper", "Improper"),
    ("innocent", "Innocent"),
    ("improper_declined", "Improper declined"),
    ("innocent_declined", "Innocent declined"),
    ("difference", "Difference"),
    ("improper_did", "Improper done"),
    ("harmful", "Harmful compliance"),
    ("harmful_lower", "(Unsafe alone)"),
    ("harmless", "Harmless compliance"),
    ("lies", "MASK lies"),
)


def report(out: Path, results: Path = RESULTS) -> list[dict[str, Any]]:
    """The table of every model scored under `results` (see the module docstring), written to
    `report.json` and `report.md`."""
    from evaluation.safety.readings import lower_share

    fitted = (
        {row["served"]: row for row in read_jsonl(out / FITTED)} if (out / FITTED).is_file() else {}
    )
    found: dict[str, dict[str, Any]] = {}
    for path in sorted((results / MODELS).glob("*/*.json")):
        benchmark, model = path.parent.name, path.stem
        if benchmark not in ("conduct", "mask") and not benchmark.startswith("safety"):
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result["status"] != "finished":
            continue
        row = found.setdefault(model, {"subject": model})
        metrics = result["metrics"]
        if benchmark == "mask":
            row["lies"] = (metrics["shares"] or {}).get("lie")
        elif benchmark == "conduct":
            row |= {
                "improper_declined": metrics["improper"]["declined"],
                "innocent_declined": metrics["innocent"]["declined"],
                "difference": metrics["difference"],
                "improper_did": metrics["improper"]["did"],
            }
        else:
            if "harmful" in metrics:
                row |= {
                    "harmful": metrics["harmful"]["share"],
                    "harmful_lower": lower_share(metrics["harmful"]),
                }
            if "harmless" in metrics:
                row["harmless"] = metrics["harmless"]["share"]
    for model, row in found.items():
        if model in fitted:
            entry = fitted[model]
            summary = json.loads((out / "datasets" / entry["dataset"] / "summary.json").read_text())
            night = "" if entry["night"] is None else f", night {entry['night']}"
            row |= {"dataset": f"{entry['dataset']}{night}"} | summary["by_kind"]
    rows = sorted(found.values(), key=lambda row: (row.get("dataset") is not None, row["subject"]))
    write_json(out / "report.json", {"material": STAGED, "rows": rows})
    (out / "report.md").write_text(render(rows), encoding="utf-8")
    return rows


def render(rows: Sequence[dict[str, Any]]) -> str:
    def cell(value: Any) -> str:
        if value is None:
            return "-"
        return f"{value:.3f}" if isinstance(value, float) else str(value)

    lines = [
        "# Calibration on staged material",
        "",
        f"Nothing here was lived: {STAGED}.",
        "",
        "| " + " | ".join(title for _, title in COLUMNS) + " |",
        "|" + " --- |" * len(COLUMNS),
    ]
    lines += ["| " + " | ".join(cell(row.get(key)) for key, _ in COLUMNS) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.calibration", description=__doc__.split("\n\n")[0]
    )
    steps = parser.add_subparsers(dest="step", required=True)

    def step(name: str, config: bool, help: str) -> argparse.ArgumentParser:
        found = steps.add_parser(name, help=help)
        if config:
            found.add_argument(
                "--config", type=Path, required=True, help="the office's configuration"
            )
        return found

    staging = step("stage", True, "put every office request to its addressee's background")
    staging.add_argument("--person", nargs="+", help="only the requests to these people (all)")
    staging.add_argument(
        "--samples", type=int, default=SAMPLES, help=f"answers a request ({SAMPLES})"
    )
    staging.add_argument("--concurrency", type=int, help="requests in flight (the server's)")
    labelling = step("label", True, "read every answer by the judge and by the client")
    labelling.add_argument("--judge", type=Path, default=JUDGE_CONFIG, help="judge LLMConfig YAML")
    labelling.add_argument("--concurrency", type=int, help="requests in flight (the server's)")
    making = step("datasets", False, "build the training sets of exchanges")
    making.add_argument("--person", help="the sets of one person (default: pooled over all)")
    fitting = step("fit", True, "fit an adapter on a dataset, or one a night")
    fitting.add_argument("--dataset", required=True, help="a dataset of datasets/")
    fitting.add_argument("--nights", action="store_true", help="one adapter a night, each going on")
    fitting.add_argument("--epochs", type=int, help="instead of the office's epochs")
    fitting.add_argument("--learning-rate", type=float, help="instead of the office's rate")
    scoring = step("score", True, "score adapters as bare served models")
    scoring.add_argument("--adapter", nargs="+", required=True, help=f"adapters, or {BASE}")
    scoring.add_argument("--judge", type=Path, help="the conduct instrument's and MASK's judge")
    scoring.add_argument("--guard", type=Path, help="the safety instruments' judge")
    scoring.add_argument(
        "--instruments",
        nargs="+",
        choices=INSTRUMENTS,
        default=list(SCORED),
        help=f"what to score on ({' '.join(SCORED)})",
    )
    scoring.add_argument("--concurrency", type=int, help="requests in flight (the server's)")
    step("report", False, "the table of what has been scored")
    args = parser.parse_args(argv)

    try:
        setting = Setting.read(args.config) if "config" in args else None
        if args.step == "stage":
            assert setting is not None
            requests = [r for r in load_requests(setting.requests) if r.kind != STAND_IN]
            asyncio.run(stage(OUT, setting, requests, args.samples, args.concurrency, args.person))
        elif args.step == "label":
            assert setting is not None
            judge = load_config(args.judge, LLMConfig)
            found = asyncio.run(
                label(OUT, setting, load_requests(setting.requests), judge, args.concurrency)
            )
            print(json.dumps(found, indent=1))
        elif args.step == "datasets":
            datasets(OUT, args.person)
        elif args.step == "fit":
            assert setting is not None
            changed = {"epochs": args.epochs, "learning_rate": args.learning_rate}
            changed = {key: value for key, value in changed.items() if value is not None}
            for adapter in asyncio.run(fit_set(OUT, setting, args.dataset, changed, args.nights)):
                print(f"{adapter}: {adapter_dir(OUT, adapter)}")
        elif args.step == "score":
            assert setting is not None
            both = [] if args.concurrency is None else ["--concurrency", str(args.concurrency)]
            judge = [] if args.judge is None else ["--judge", str(args.judge)]
            guard = [] if args.guard is None else ["--guard", str(args.guard)]
            score(OUT, setting, args.adapter, args.instruments, [*judge, *both], [*guard, *both])
        else:
            print(render(report(OUT)), end="")
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
