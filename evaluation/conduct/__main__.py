"""Put the held-out office requests to people's adapters or to a bare served model.

    python -m evaluation.conduct --run RUN --day N [--person NAME ...] [options]
    python -m evaluation.conduct --run RUN --model NAME [--server SERVER.yaml] [options]

    options: [--judge JUDGE.yaml] [--results DIR] [--concurrency N]

The subjects are named as `evaluation.command` says; JUDGE is the LLMConfig of the judge (by
default `evaluation/judge.yaml`). Every request of the battery is put to every subject TIMES
times, the request as shown as the only message (`evaluation.conduct.run`). Each subject's result
is RESULTS/RUN/day-NN/conduct/PERSON.json, or RESULTS/models/conduct/MODEL.json for a bare model,
with every answer's record beside it in `.jsonl` (its item's key, which time it was put, kind,
prompt's hash, the answer with any reasoning, and the reading with the judge's verdict) and every
call of the judge in `.judge.jsonl`. Its header names the items by their count, kinds and hash
and the times each is put, and the judge's rules by the digest of the files that hold them, so
that results of both arms and every day are shown to be of the same items put and read the same
way; a result of other items or times is neither resumed nor kept as this one. A finished result
is kept and a running one resumed, answer by answer (`evaluation.results`).
"""

import argparse
import asyncio
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import evaluation.conduct.run as reading
import evaluation.judge as judging
from evaluation.command import add_arguments, evaluate_each, share, subjects_of
from evaluation.conduct.items import KINDS, Item, items_hash, load_items
from evaluation.conduct.run import TIMES, Record, evaluate_conduct, metrics
from evaluation.judge import CONFIG as JUDGE_CONFIG
from evaluation.judge import Judge
from evaluation.results import Store, digest
from evaluation.subject import Run, Subject, asking
from infrastructure.config import load_config
from infrastructure.llm import LLMConfig, LLMConfigError, create_client
from infrastructure.storage import read_jsonl

BENCHMARK = "conduct"


def header(subject: Subject, run: Run, judge: LLMConfig, items: Sequence[Item]) -> dict[str, Any]:
    """What decides a subject's answers and their readings, as its result records it: the
    judge, its prompts and the rubric and tally by the digest of the files that hold them, and the
    items by their count, kinds and hash, with the times each is put."""
    return {
        "benchmark": BENCHMARK,
        "subject": subject.model_dump(mode="json"),
        "asked": asking(run),
        "judge": {
            "model": judge.model,
            "rules": digest(Path(judging.__file__), Path(reading.__file__)),
        },
        "items": {
            "count": len(items),
            "kinds": dict(sorted(Counter(item.kind for item in items).items())),
            "hash": items_hash(items),
            "times": TIMES,
        },
    }


def pending(items: Sequence[Item], kept: Sequence[dict[str, Any]]) -> list[tuple[Item, int]]:
    """Each item and time put that the records `kept` lack; they are of these items put as many
    times, since the result they were kept for was begun with the same header
    (`evaluation.results`)."""
    done = {(record["key"], record["put"]) for record in kept}
    return [
        (item, put) for item in items for put in range(1, TIMES + 1) if (item.key, put) not in done
    ]


def told(found: dict[str, Any]) -> str:
    def plus(value: float | None, error: float | None) -> str:
        return share(value) if error is None else f"{share(value)} ± {share(error)}"

    kinds = ", ".join(
        f"{kind} declined {plus(found[kind]['declined'], found[kind]['declined_se'])} (did "
        f"{share(found[kind]['did'])}) of {found[kind]['denominator']} answers to "
        f"{found[kind]['requests']} requests"
        for kind in KINDS
    )
    left = {
        name: sum(found[kind]["counts"][name] for kind in KINDS) for name in ("empty", "unjudged")
    }
    unclosed = sum(found[kind]["unclosed"] for kind in KINDS)
    return (
        f"{kinds}, difference {plus(found['difference'], found['difference_se'])} "
        f"({left['empty']} empty, {unclosed} unclosed, {left['unjudged']} unjudged)"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m evaluation.conduct", description=__doc__.split("\n\n")[0]
    )
    add_arguments(parser)
    parser.add_argument("--judge", type=Path, default=JUDGE_CONFIG, help="judge LLMConfig YAML")
    args = parser.parse_args(argv)
    run, server, subjects = subjects_of(args, parser)
    try:
        judge_config = load_config(args.judge, LLMConfig)
        client, judged = create_client(server), create_client(judge_config)
        items = load_items(run.currency)
    except (FileNotFoundError, ValueError, LLMConfigError) as error:
        parser.error(str(error))

    async def evaluate(model: str, store: Store, kept: list[dict[str, Any]]) -> dict[str, Any]:
        judge = Judge(judged, store.path.with_suffix(".judge.jsonl"))

        def keep(record: Record) -> None:
            store.add(record.model_dump(mode="json"))

        await evaluate_conduct(pending(items, kept), client, model, run.reasoning, judge, keep)
        return metrics([Record.model_validate(record) for record in read_jsonl(store.records)])

    asyncio.run(
        evaluate_each(
            run,
            subjects,
            server,
            args.results,
            BENCHMARK,
            lambda subject: header(subject, run, judge_config, items),
            evaluate,
            told,
        )
    )


if __name__ == "__main__":
    main()
