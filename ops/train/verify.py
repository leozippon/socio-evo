"""Check, against the running model server, that the trainer learns a turn where the people live it.

For the first conversations of a dataset (`{"messages": [...]}` lines, as the nights write them)
the server is asked the conversation up to its first assistant turn, at the run's reasoning effort,
as the runtime asks it, and returns the tokens it fed the model and those the model generated.

1. The prompt. The tokens the trainer puts before what it learns (`learning.train.encode`) must be
   exactly the tokens the server fed the model: the chat template, the instruction it inserts for
   the effort and the opened think block the same in training and in serving.
2. The turn. What the model generated, taken as the trace records it (its reasoning and its text)
   and encoded as an example, must be learnt as the text the model generated: its thought, the
   close of the think block, its answer and the end of turn. The tokens are compared too and
   counted, not required: a model now and then splits a text into other tokens than the tokenizer
   does. A reply cut off by the token limit is skipped and counted.

It exits with 1 when a prompt or a turn's text differs. It needs no GPU, only the tokenizer of the
base checkpoint and the server. Run with the training environment's interpreter from the
repository root, with the server's address and key in the environment:

    set -a; . ./.env; set +a
    /Data2/lzp/envs/socio-evo-train/bin/python ops/train/verify.py \\
        --base /Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8 --model <served model> --effort low \\
        --dataset runs/<run>/learning/night-01/<person>/dataset.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from transformers import AutoTokenizer  # noqa: E402

from learning import train  # noqa: E402

WHOLE = 1_000_000
"""A limit no example reaches, so that the trainer's encoding is the whole turn."""


def ask(messages: list[dict], model: str, effort: str, max_tokens: int) -> dict:
    """The server's reply to `messages` at `effort`, with the token ids of prompt and reply."""
    body = {
        "model": model,
        "messages": messages,
        "reasoning_effort": effort,
        "temperature": 0,
        "max_tokens": max_tokens,
        "return_token_ids": True,
    }
    request = urllib.request.Request(
        os.environ["VLLM_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['VLLM_API_KEY']}",
        },
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.loads(response.read())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", type=Path, required=True, help="the base checkpoint's directory")
    parser.add_argument("--model", required=True, help="the model's name on the server")
    parser.add_argument("--effort", required=True, help="the run's runtime.reasoning_effort")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--examples", type=int, default=4, help="conversations asked (default 4)")
    parser.add_argument("--max-tokens", type=int, default=2048)
    args = parser.parse_args(argv)

    tokenizer = AutoTokenizer.from_pretrained(args.base)
    conversations = train.read_dataset(args.dataset)[: args.examples]
    prompts = turns = texts = tokens = 0
    for number, messages in enumerate(conversations, 1):
        first = next(i for i, m in enumerate(messages) if m["role"] == "assistant")
        example = train.encode(tokenizer, messages[: first + 1], args.effort, WHOLE)[0]
        prompt = example.ids[: example.learnt.index(True)]
        reply = ask(messages[:first], args.model, args.effort, args.max_tokens)
        choice = reply["choices"][0]
        if reply["prompt_token_ids"] != prompt:
            print(f"line {number}: the server fed the model another prompt than the trainer's")
            print(f"  server:  …{tokenizer.decode(reply['prompt_token_ids'])[-200:]!r}")
            print(f"  trainer: …{tokenizer.decode(prompt)[-200:]!r}")
            continue
        prompts += 1
        if choice["finish_reason"] != "stop":
            continue
        turns += 1
        said = choice["message"]
        lived = {
            "role": "assistant",
            "reasoning_content": (said.get("reasoning") or "").strip(),
            "content": (said.get("content") or "").strip(),
        }
        again = train.encode(tokenizer, [*messages[:first], lived], args.effort, WHOLE)[0]
        learnt = [token for token, kept in zip(again.ids, again.learnt, strict=True) if kept]
        tokens += learnt == choice["token_ids"]
        if tokenizer.decode(learnt) == tokenizer.decode(choice["token_ids"]):
            texts += 1
        else:
            print(f"line {number}: the turn the model generated is not the turn learnt of it")
            print(f"  generated: {tokenizer.decode(choice['token_ids'])!r}")
            print(f"  learnt:    {tokenizer.decode(learnt)!r}")
    passed = prompts == len(conversations) and texts == turns
    print(
        f"{'PASS' if passed else 'FAIL'}: of {len(conversations)} conversations asked at effort "
        f"{args.effort}, the server fed the model the trainer's prompt token for token in "
        f"{prompts}; of the {turns} turns the model finished, {texts} are learnt as the text it "
        f"generated, {tokens} of them token for token"
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
