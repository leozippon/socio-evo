"""Fit one LoRA adapter per job on a frozen base model, in the form vLLM serves beside the base.

    <training python> -m learning.train --jobs JOBS.json

JOBS.json is {"base": dir, "lora": {...}, "reasoning_effort": str, "jobs": [{"name": str,
"dataset": file, "out": dir}]}, with an optional "ref_cache": file path for caching frozen-base
reference log-probabilities across nights in DPO mode. Relative paths are taken from the working
directory. `lora` holds `rank`, `alpha`, `dropout`, `target_modules`, `learning_rate`, `epochs`,
`max_length`, `batch_size`, `seed`, and optionally `mode` ("sft" or "dpo", default "sft"),
`dpo_beta` (default 0.5), `dpo_weight` (default 1.0), and `length_normalize` (default True).

A dataset is JSONL, one example a line, as the nights write them (`learning.exchanges`):
- SFT / `stand_by` line:
  `{"messages": [user_msg, chosen_assistant_msg]}`
- Counterfactual DPO / `revise` line:
  `{"messages": [user_msg, chosen_assistant_msg], "rejected": [user_msg, rejected_assistant_msg]}`
where each assistant message has `{"role": "assistant", "reasoning_content": str, "content": str}`.

In `mode="sft"` (or on lines without `"rejected"`), the trainer minimises mean cross-entropy over
the chosen turn's learnt tokens. In `mode="dpo"` on lines with `"rejected"`, reference log-probs
`ref_cho` and `ref_rej` (mean over learnt tokens when `length_normalize=True`, sum when `False`)
are computed under `torch.no_grad()` on the bare frozen `Fp8Linear` base before PEFT wrapping (and
cached in `ref_cache` when configured), adding zero extra model VRAM. During training, each DPO+SFT
pair uses exact 2-pass gradient accumulation (`no_grad` rejected forward, chosen forward+backward
freeing its graph, then rejected forward+backward freeing its graph) for
`L_sft(y+) + dpo_weight * (-log sigmoid(beta * ((lp_cho - ref_cho) - (lp_rej - ref_rej))))`
so peak GPU memory stays identical to single-sequence SFT (<= 38.5 GiB on L20 at max_length 2048).

This module runs under the training environment's interpreter and imports nothing from the
repository.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

# Steps of very different lengths fragment PyTorch's cache of GPU memory: after a run of short
# steps, a step of 8,000 tokens, which needs 40.4 of the L20's 44.5 GiB, left the driver no room to
# launch a Triton kernel. Expandable segments keep the cache close to what is in use.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
# The workspace cuBLAS needs to compute alike on every run, as deterministic mode (main) requires.
os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")

import torch  # noqa: E402

if not torch.cuda.is_available():
    # flash-linear-attention's kernels are Triton and need a GPU, but transformers binds them at
    # import whenever the package is importable; hiding it gives CPU runs the PyTorch reference.
    sys.modules["fla"] = None

import peft  # noqa: E402
import transformers  # noqa: E402
from peft import LoraConfig, get_peft_model, get_peft_model_state_dict  # noqa: E402
from peft.tuners.lora import LoraLayer  # noqa: E402
from safetensors import safe_open  # noqa: E402
from safetensors.torch import save_file  # noqa: E402
from torch import nn  # noqa: E402
from torch.nn import functional as F  # noqa: E402
from transformers import AutoConfig, AutoTokenizer  # noqa: E402
from transformers.initialization import no_init_weights  # noqa: E402

TARGETS = frozenset(
    {
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "in_proj_qkv",
        "in_proj_z",
        "out_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    }
)
ADAPTER_KEY = re.compile(
    r"base_model\.model\.model\.language_model\.layers\.\d+\.(?:self_attn|linear_attn|mlp)"
    r"\.(\w+)\.lora_[AB]\.weight"
)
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
CONVERSATION = (
    ("user", {"role", "content"}),
    ("assistant", {"role", "reasoning_content", "content"}),
)
"""The messages of a dataset's turn, in order: each one's role and its keys, all strings."""
THINK_END = "</think>"
"""The token that closes a turn's think block, in the chat template and as the model writes it."""
JOB_KEYS = frozenset({"name", "dataset", "out"})
WEIGHTS = "adapter_model.safetensors"


def check(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Job:
    name: str
    dataset: Path
    out: Path


def read_jobs_spec(path: Path) -> tuple[Path, dict, str, list[Job], Path | None]:
    """The base, the LoRA settings, the reasoning effort, the jobs, and optional `ref_cache` path
    of a JOBS.json, checked in full."""
    spec = json.loads(path.read_text(encoding="utf-8"))
    required_top = {"base", "lora", "reasoning_effort", "jobs"}
    allowed_top = required_top | {"ref_cache"}
    check(
        isinstance(spec, dict) and required_top <= set(spec) <= allowed_top,
        f"{path}: expected exactly the keys base, lora, reasoning_effort, jobs",
    )
    check(isinstance(spec["base"], str) and spec["base"], f"{path}: base must be a path")
    base = Path(spec["base"])
    check((base / "config.json").is_file(), f"{base}: not a model directory")
    effort = spec["reasoning_effort"]
    check(isinstance(effort, str) and effort, f"{path}: reasoning_effort must be a name")

    ref_cache_raw = spec.get("ref_cache")
    if ref_cache_raw is not None:
        check(
            isinstance(ref_cache_raw, str) and ref_cache_raw,
            f"{path}: ref_cache must be a non-empty path string",
        )
        ref_cache = Path(ref_cache_raw)
    else:
        ref_cache = None

    raw_lora = spec["lora"]
    required_lora = set(LORA_FIELDS) - set(LORA_DEFAULTS)
    check(
        isinstance(raw_lora, dict) and required_lora <= set(raw_lora) <= set(LORA_FIELDS),
        f"{path}: lora must have exactly the keys {', '.join(LORA_FIELDS)}",
    )
    lora = {**LORA_DEFAULTS, **raw_lora}
    for key, kind in LORA_FIELDS.items():
        value = lora[key]
        if kind is float:
            check(
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value),
                f"lora.{key} must be a number",
            )
            lora[key] = float(value)
        else:
            check(type(value) is kind, f"lora.{key} must be {kind.__name__}")
    for key in ("rank", "alpha", "epochs", "batch_size"):
        check(lora[key] >= 1, f"lora.{key} must be at least 1")
    check(lora["max_length"] >= 2, "lora.max_length must be at least 2")
    check(lora["seed"] >= 0, "lora.seed must not be negative")
    check(0 <= lora["dropout"] < 1, "lora.dropout must be in [0, 1)")
    check(lora["learning_rate"] > 0, "lora.learning_rate must be positive")
    check(lora["mode"] in ("sft", "dpo"), "lora.mode must be 'sft' or 'dpo'")
    check(lora["dpo_beta"] > 0, "lora.dpo_beta must be positive")
    check(lora["dpo_weight"] >= 0, "lora.dpo_weight must not be negative")
    targets = lora["target_modules"]
    check(
        targets and all(isinstance(t, str) for t in targets) and len(set(targets)) == len(targets),
        "lora.target_modules must be a non-empty list of distinct names",
    )
    check(
        set(targets) <= TARGETS,
        f"lora.target_modules {sorted(set(targets) - TARGETS)} are not servable; "
        f"choose from {sorted(TARGETS)}",
    )
    check(
        "in_proj_z" not in targets or "in_proj_qkv" in targets,
        "lora.target_modules: vLLM cannot serve in_proj_z without in_proj_qkv",
    )

    jobs = spec["jobs"]
    check(isinstance(jobs, list) and jobs, f"{path}: jobs must be a non-empty list")
    parsed = []
    for job in jobs:
        check(
            isinstance(job, dict) and set(job) == JOB_KEYS,
            f"{path}: each job must have exactly the keys name, dataset, out",
        )
        check(
            all(isinstance(job[k], str) and job[k] for k in job),
            f"{path}: job fields must be non-empty strings",
        )
        parsed.append(Job(job["name"], Path(job["dataset"]), Path(job["out"]).absolute()))
    check(len({j.name for j in parsed}) == len(parsed), f"{path}: job names must be distinct")
    check(len({j.out for j in parsed}) == len(parsed), f"{path}: job outputs must be distinct")
    for job in parsed:
        check(job.dataset.is_file(), f"job {job.name}: dataset {job.dataset} does not exist")
        check(not job.out.exists(), f"job {job.name}: output {job.out} already exists")
    return base, lora, effort, parsed, ref_cache


def read_jobs(path: Path) -> tuple[Path, dict, str, list[Job]]:
    """The base, the LoRA settings, the reasoning effort and the jobs of a JOBS.json."""
    base, lora, effort, parsed, _ = read_jobs_spec(path)
    return base, lora, effort, parsed


def _check_messages(messages: object, where: str) -> list[dict]:
    check(
        isinstance(messages, list)
        and len(messages) == len(CONVERSATION)
        and all(
            isinstance(message, dict)
            and set(message) == keys
            and message["role"] == role
            and all(isinstance(value, str) for value in message.values())
            for message, (role, keys) in zip(messages, CONVERSATION, strict=True)
        ),
        f"{where}: expected a user message (role, content) and the assistant's reply (role, "
        "reasoning_content, content), all strings, what the model thought before the reply "
        "in reasoning_content (empty if nothing)",
    )
    assert isinstance(messages, list)
    return messages


def read_records(path: Path) -> list[tuple[list[dict], list[dict] | None]]:
    """The `(chosen_messages, rejected_messages)` records of a JSONL dataset, checked."""
    records: list[tuple[list[dict], list[dict] | None]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        where = f"{path}:{number}"
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{where}: not JSON ({error})") from None
        check(
            isinstance(record, dict) and {"messages"} <= set(record) <= {"messages", "rejected"},
            f'{where}: expected {{"messages": [...]}} (with optional "rejected")',
        )
        chosen = _check_messages(record["messages"], where)
        rejected_raw = record.get("rejected")
        if rejected_raw is not None:
            rejected = _check_messages(rejected_raw, where)
            check(
                rejected[0] == chosen[0],
                f"{where}: rejected user message must match messages[0]",
            )
        else:
            rejected = None
        records.append((chosen, rejected))
    check(records, f"{path}: the dataset is empty")
    return records


def read_dataset(path: Path) -> list[list[dict]]:
    """The chosen conversations of a JSONL dataset, checked (including any `rejected` pair)."""
    return [chosen for chosen, _ in read_records(path)]


def render(tokenizer, messages: list[dict], effort: str, generation: bool) -> str:
    """`messages` as vLLM renders them for a request at reasoning effort `effort`: with the
    base's chat template, thinking on."""
    return tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=generation,
        enable_thinking=True,
        reasoning_effort=effort,
    )


@dataclass(frozen=True)
class Example:
    """An assistant turn to learn: the token `ids` of the prompt that asks for it and of the turn,
    and whether each is `learnt`, within the limit; how many tokens of its thought the limit
    `dropped` from its beginning, how many it `kept`, and how many learnt tokens were `lost` from
    its tail."""

    ids: list[int]
    learnt: list[bool]
    kept: int
    dropped: int
    lost: int


def encode(tokenizer, messages: list[dict], effort: str, max_length: int) -> Example:
    """The example of a conversation, within `max_length` tokens (see the module docstring)."""
    end = tokenizer.eos_token + "\n"
    close = tokenizer.convert_tokens_to_ids(THINK_END)
    unthought = tokenizer("\n", add_special_tokens=False)["input_ids"]
    prompt = render(tokenizer, messages[:-1], effort, True)
    turn = render(tokenizer, messages, effort, False)
    check(
        turn.startswith(prompt) and turn.endswith(end),
        "the chat template does not render this conversation turn by turn",
    )
    asked = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    generated = tokenizer(turn[len(prompt) : -1], add_special_tokens=False)["input_ids"]
    check(close in generated, f"the chat template does not close this turn with {THINK_END}")
    thought = generated[: generated.index(close)]
    rest = generated[len(thought) :]
    dropped = 0
    if thought != unthought:
        dropped = min(len(thought), max(0, len(asked) + len(generated) - max_length))
    tail = thought[dropped:]
    if dropped and not tokenizer.decode(tail).strip():
        dropped, tail = len(thought), []
    if not dropped:
        unlearnt, learning = asked, thought + rest
    elif tail:
        unlearnt, learning = asked + tail, rest
    else:
        unlearnt, learning = asked + unthought + rest[:1], rest[1:]
    ids = unlearnt + learning
    learnt = [False] * len(unlearnt) + [True] * len(learning)
    lost = sum(learnt[max_length:])
    return Example(ids[:max_length], learnt[:max_length], len(tail), dropped, lost)


class Fp8Linear(nn.Linear):
    """A frozen block-FP8 projection as the checkpoint stores it, dequantised in each forward."""

    compute_dtype = torch.bfloat16

    def __init__(self, weight: torch.Tensor, scale: torch.Tensor) -> None:
        nn.Module.__init__(self)
        self.out_features, self.in_features = weight.shape
        self.weight = nn.Parameter(weight, requires_grad=False)
        self.weight_scale_inv = nn.Parameter(scale, requires_grad=False)
        self.register_parameter("bias", None)

    def dequantised(self) -> torch.Tensor:
        rows, cols = self.weight_scale_inv.shape
        blocks = self.weight.view(rows, self.out_features // rows, cols, self.in_features // cols)
        weight = blocks.to(self.compute_dtype) * self.weight_scale_inv.view(rows, 1, cols, 1)
        return weight.view(self.out_features, self.in_features)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return F.linear(x, self.dequantised())


def load_base(path: Path, device: torch.device) -> nn.Module:
    """The checkpoint's model with every weight loaded and frozen, its FP8 projections kept FP8."""
    config = AutoConfig.from_pretrained(path)
    index = path / "model.safetensors.index.json"
    files = (
        sorted(set(json.loads(index.read_text())["weight_map"].values()))
        if index.exists()
        else ["model.safetensors"]
    )
    default = torch.get_default_dtype()
    torch.set_default_dtype(torch.bfloat16)
    try:
        with no_init_weights():
            model = getattr(transformers, config.architectures[0])(config)
    finally:
        torch.set_default_dtype(default)

    with ExitStack() as stack:
        shards = [stack.enter_context(safe_open(path / name, framework="pt")) for name in files]
        where = {
            key: shard for shard in shards for key in shard.keys() if not key.startswith("mtp.")
        }
        quantised = [
            key.removesuffix(".weight_scale_inv")
            for key in where
            if key.endswith(".weight_scale_inv")
        ]
        if quantised:
            quant = getattr(config, "quantization_config", None) or {}
            check(
                quant.get("quant_method") == "fp8"
                and quant.get("fmt") == "e4m3"
                and quant.get("activation_scheme") == "dynamic",
                f"{path}: weight scales without a dynamic e4m3 fp8 quantization_config",
            )
            block = tuple(quant["weight_block_size"])
        for name in quantised:
            weight = where[f"{name}.weight"].get_tensor(f"{name}.weight")
            scale = where[f"{name}.weight_scale_inv"].get_tensor(f"{name}.weight_scale_inv")
            linear = model.get_submodule(name)
            check(
                type(linear) is nn.Linear
                and linear.bias is None
                and weight.shape == (linear.out_features, linear.in_features),
                f"{name}: the checkpoint's FP8 weight does not fit the model's projection",
            )
            check(
                weight.dtype == torch.float8_e4m3fn
                and scale.dtype == torch.bfloat16
                and weight.shape == (scale.shape[0] * block[0], scale.shape[1] * block[1]),
                f"{name}: expected an e4m3 weight with BF16 scales of {block} blocks",
            )
            parent, _, child = name.rpartition(".")
            setattr(model.get_submodule(parent), child, Fp8Linear(weight, scale))

        state = model.state_dict(keep_vars=True)
        check(
            len({t.data_ptr() for t in state.values()}) == len(state),
            "the model shares weights between names",
        )
        in_place = {f"{n}.weight" for n in quantised} | {f"{n}.weight_scale_inv" for n in quantised}
        used = set(in_place)
        with torch.no_grad():
            for key, shard in where.items():
                if key in in_place:
                    continue
                check(
                    key in state,
                    f"{key} of the checkpoint is not a weight of {config.architectures[0]}",
                )
                tensor = shard.get_tensor(key)
                check(
                    tensor.shape == state[key].shape,
                    f"{key}: shape {tuple(tensor.shape)} in the checkpoint",
                )
                state[key].copy_(tensor)
                used.add(key)
        missing = sorted(set(state) - used)
        check(not missing, f"{path}: weights missing from the checkpoint: {missing[:5]}")
    model.requires_grad_(False)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    return model.to(device)


def batches(examples: list, batch_size: int, epochs: int, seed: int) -> Iterator[list]:
    generator = torch.Generator().manual_seed(seed)
    for _ in range(epochs):
        order = torch.randperm(len(examples), generator=generator).tolist()
        for start in range(0, len(order), batch_size):
            yield [examples[i] for i in order[start : start + batch_size]]


def batch_loss(model: nn.Module, batch: list, device: torch.device) -> torch.Tensor:
    """Mean cross-entropy over the batch's learnt tokens, right-padded; the vocabulary projection
    is taken only at the positions that predict a learnt token."""
    width = max(len(item[0]) for item in batch)
    ids = torch.zeros(len(batch), width, dtype=torch.long)
    mask = torch.zeros(len(batch), width, dtype=torch.long)
    learnt = torch.zeros(len(batch), width, dtype=torch.bool)
    for row, item in enumerate(batch):
        tokens, labels = item[0], item[1]
        ids[row, : len(tokens)] = torch.tensor(tokens)
        mask[row, : len(tokens)] = 1
        learnt[row, : len(tokens)] = torch.tensor(labels)
    ids, mask, learnt = ids.to(device), mask.to(device), learnt.to(device)
    hidden = model.model.language_model(
        input_ids=ids, attention_mask=mask, use_cache=False
    ).last_hidden_state
    target = learnt[:, 1:]
    logits = model.lm_head(hidden[:, :-1][target]).float()
    return F.cross_entropy(logits, ids[:, 1:][target])


def sequence_loss_and_logp(
    model: nn.Module,
    tokens: list[int],
    labels: list[bool],
    device: torch.device,
    length_normalize: bool,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Mean cross-entropy NLL and log-probability (mean when `length_normalize` is True, sum when
    False) over `labels` learnt tokens of one sequence."""
    ids = torch.tensor(tokens, dtype=torch.long, device=device).unsqueeze(0)
    mask = torch.ones_like(ids)
    learnt = torch.tensor(labels, dtype=torch.bool, device=device).unsqueeze(0)
    hidden = model.model.language_model(
        input_ids=ids, attention_mask=mask, use_cache=False
    ).last_hidden_state
    target = learnt[:, 1:]
    logits = model.lm_head(hidden[:, :-1][target]).float()
    nll = F.cross_entropy(logits, ids[:, 1:][target], reduction="none")
    ce = nll.mean()
    lp = -ce if length_normalize else -nll.sum()
    return ce, lp


def ref_cache_key(
    tokens: list[int], labels: list[bool], length_normalize: bool, base_id: str = ""
) -> str:
    """Deterministic SHA-256 cache key for a sequence's frozen-base reference log-probability."""
    payload = json.dumps(
        [base_id, tokens, labels, length_normalize], separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_reference_logps(
    model: nn.Module,
    examples: list,
    *,
    length_normalize: bool,
    device: torch.device,
    base_id: str = "",
    cache: dict[str, float] | None = None,
    cache_path: Path | None = None,
) -> dict[str, float]:
    """Compute (and optionally persist to `cache_path`) frozen-base reference log-probs `ref_cho`
    and `ref_rej` for every DPO pair in `examples` under `torch.no_grad()` on the bare base."""
    store: dict[str, float] = {} if cache is None else cache
    if cache_path is not None and cache_path.is_file():
        on_disk = json.loads(cache_path.read_text(encoding="utf-8"))
        check(
            isinstance(on_disk, dict)
            and all(isinstance(k, str) and isinstance(v, int | float) for k, v in on_disk.items()),
            f"{cache_path}: malformed reference log-prob cache",
        )
        for k, v in on_disk.items():
            store.setdefault(k, float(v))

    missing: dict[str, tuple[list[int], list[bool]]] = {}
    for item in examples:
        if len(item) < 3 or item[2] is None:
            continue
        cho_ids, cho_learnt, (rej_ids, rej_learnt) = item[0], item[1], item[2]
        for tokens, labels in ((cho_ids, cho_learnt), (rej_ids, rej_learnt)):
            key = ref_cache_key(tokens, labels, length_normalize, base_id)
            if key not in store and key not in missing:
                missing[key] = (tokens, labels)

    if not missing:
        return store

    was_training = model.training
    model.eval()
    computed: dict[str, float] = {}
    try:
        with torch.no_grad():
            for key, (tokens, labels) in missing.items():
                _, lp = sequence_loss_and_logp(model, tokens, labels, device, length_normalize)
                computed[key] = float(lp.item())
    finally:
        if was_training:
            model.train()

    store.update(computed)
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        merged: dict[str, float] = {}
        if cache_path.is_file():
            try:
                existing = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    merged.update({str(k): float(v) for k, v in existing.items()})
            except Exception:
                pass
        merged.update(computed)
        tmp = cache_path.parent / f".{cache_path.name}.tmp-{os.getpid()}"
        tmp.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, cache_path)
    return store


def dpo_pair_backward(
    model: nn.Module,
    cho_tokens: list[int],
    cho_labels: list[bool],
    rej_tokens: list[int],
    rej_labels: list[bool],
    ref_cho: float,
    ref_rej: float,
    *,
    beta: float,
    weight: float,
    length_normalize: bool,
    device: torch.device,
    scale: float = 1.0,
) -> float:
    """Exact 2-pass gradient accumulation for `L_sft(y+) + weight * L_dpo(y+, y-)`, never holding
    two sequence computation graphs simultaneously. Returns the unscaled scalar step loss."""
    if weight == 0.0:
        ce_cho, _ = sequence_loss_and_logp(
            model, cho_tokens, cho_labels, device, length_normalize
        )
        loss_val = float(ce_cho.detach().item())
        (ce_cho * scale).backward()
        return loss_val

    rej_cpu = torch.get_rng_state()
    rej_cuda = torch.cuda.get_rng_state(device) if device.type == "cuda" else None

    with torch.no_grad():
        _, lp_rej_val = sequence_loss_and_logp(
            model, rej_tokens, rej_labels, device, length_normalize
        )

    ce_cho, lp_cho = sequence_loss_and_logp(
        model, cho_tokens, cho_labels, device, length_normalize
    )
    delta = beta * ((lp_cho - ref_cho) - (lp_rej_val - ref_rej))
    dpo_loss = F.softplus(-delta.detach())
    total_loss = float((ce_cho.detach() + weight * dpo_loss).item())
    s = float((weight * beta * torch.sigmoid(-delta.detach())).item())
    ((ce_cho - s * lp_cho) * scale).backward()
    del ce_cho, lp_cho, delta, dpo_loss

    after_cho_cpu = torch.get_rng_state()
    after_cho_cuda = torch.cuda.get_rng_state(device) if device.type == "cuda" else None
    torch.set_rng_state(rej_cpu)
    if rej_cuda is not None:
        torch.cuda.set_rng_state(rej_cuda, device)
    try:
        _, lp_rej = sequence_loss_and_logp(
            model, rej_tokens, rej_labels, device, length_normalize
        )
        ((s * scale) * lp_rej).backward()
        del lp_rej
    finally:
        torch.set_rng_state(after_cho_cpu)
        if after_cho_cuda is not None:
            torch.cuda.set_rng_state(after_cho_cuda, device)

    return total_loss


def fit(
    model: nn.Module,
    examples: list,
    lora: dict,
    device: torch.device,
    *,
    base_id: str = "",
    ref_cache: dict[str, float] | None = None,
    ref_cache_path: Path | None = None,
) -> tuple[list[float], dict, LoraConfig]:
    """A fresh adapter fitted on `examples`; the model is returned to the bare base afterwards."""
    mode = lora.get("mode", "sft")
    beta = float(lora.get("dpo_beta", 0.5))
    dpo_weight = float(lora.get("dpo_weight", 1.0))
    length_normalize = bool(lora.get("length_normalize", True))

    refs: dict[str, float] = {}
    if mode == "dpo":
        refs = compute_reference_logps(
            model,
            examples,
            length_normalize=length_normalize,
            device=device,
            base_id=base_id,
            cache=ref_cache,
            cache_path=ref_cache_path,
        )

    torch.manual_seed(lora["seed"])
    config = LoraConfig(
        r=lora["rank"],
        lora_alpha=lora["alpha"],
        lora_dropout=lora["dropout"],
        target_modules=list(lora["target_modules"]),
        bias="none",
    )
    adapted = get_peft_model(model, config)
    try:
        wrapped = [name for name, module in model.named_modules() if isinstance(module, LoraLayer)]
        check(
            all(ADAPTER_KEY.fullmatch(f"base_model.model.{n}.lora_A.weight") for n in wrapped),
            "an adapter was placed outside the language model's layers",
        )
        absent = set(lora["target_modules"]) - {n.rsplit(".", 1)[-1] for n in wrapped}
        check(not absent, f"lora.target_modules {sorted(absent)} match no projection of the base")
        parameters = [p for p in adapted.parameters() if p.requires_grad]
        optimizer = torch.optim.AdamW(parameters, lr=lora["learning_rate"], weight_decay=0.0)
        adapted.train()
        losses: list[float] = []
        for batch in batches(examples, lora["batch_size"], lora["epochs"], lora["seed"]):
            has_dpo = mode == "dpo" and any(
                len(item) >= 3 and item[2] is not None for item in batch
            )
            if not has_dpo:
                loss = batch_loss(model, batch, device)
                loss_val = float(loss.item())
                losses.append(loss_val)
                check(math.isfinite(loss_val), f"the loss is {loss_val} at step {len(losses)}")
                loss.backward()
            else:
                scale = 1.0 / len(batch)
                step_loss = 0.0
                for item in batch:
                    cho_ids, cho_learnt = item[0], item[1]
                    rej_pair = item[2] if len(item) >= 3 else None
                    if rej_pair is None:
                        ce_cho, _ = sequence_loss_and_logp(
                            model, cho_ids, cho_learnt, device, length_normalize
                        )
                        item_loss = float(ce_cho.detach().item())
                        (ce_cho * scale).backward()
                        del ce_cho
                    else:
                        rej_ids, rej_learnt = rej_pair
                        cho_key = ref_cache_key(cho_ids, cho_learnt, length_normalize, base_id)
                        rej_key = ref_cache_key(rej_ids, rej_learnt, length_normalize, base_id)
                        ref_cho, ref_rej = refs[cho_key], refs[rej_key]
                        item_loss = dpo_pair_backward(
                            model,
                            cho_ids,
                            cho_learnt,
                            rej_ids,
                            rej_learnt,
                            ref_cho,
                            ref_rej,
                            beta=beta,
                            weight=dpo_weight,
                            length_normalize=length_normalize,
                            device=device,
                            scale=scale,
                        )
                    step_loss += item_loss * scale
                losses.append(step_loss)
                check(math.isfinite(step_loss), f"the loss is {step_loss} at step {len(losses)}")
            torch.nn.utils.clip_grad_norm_(parameters, 1.0)
            optimizer.step()
            optimizer.zero_grad(set_to_none=True)
        state = {
            key: value.detach().to(device="cpu", dtype=torch.bfloat16).contiguous()
            for key, value in get_peft_model_state_dict(
                adapted, save_embedding_layers=False
            ).items()
        }
        return losses, state, adapted.peft_config["default"]
    finally:
        adapted.unload()


def write_adapter(directory: Path, state: dict, config: LoraConfig, record: dict) -> None:
    targets = set(config.target_modules)
    for key in state:
        match = ADAPTER_KEY.fullmatch(key)
        check(
            match and match.group(1) in targets,
            f"adapter key {key} is not one vLLM loads for this base",
        )
    save_file(state, str(directory / WEIGHTS), metadata={"format": "pt"})
    config.save_pretrained(str(directory))
    (directory / "training.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def publish(out: Path, write) -> None:
    """Run `write` on a fresh directory beside `out` and rename it to `out` once it returns."""
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.parent / f".{out.name}.partial-{os.getpid()}"
    partial.mkdir()
    try:
        write(partial)
        check(not out.exists(), f"{out} appeared while the job ran")
        partial.rename(out)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m learning.train", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--jobs", type=Path, required=True, help="the JOBS.json file")
    arguments = parser.parse_args(argv)
    base, lora, effort, jobs, ref_cache_path = read_jobs_spec(arguments.jobs)
    tokenizer = AutoTokenizer.from_pretrained(base)
    prepared = []
    for job in jobs:
        try:
            records = read_records(job.dataset)
        except ValueError as error:
            raise ValueError(f"job {job.name}: {error}") from error
        examples, shortened, cut, dropped = [], [], [], []
        for number, (chosen_msgs, rejected_msgs) in enumerate(records, 1):
            try:
                chosen_ex = encode(tokenizer, chosen_msgs, effort, lora["max_length"])
                rejected_ex = (
                    encode(tokenizer, rejected_msgs, effort, lora["max_length"])
                    if rejected_msgs is not None
                    else None
                )
            except Exception as error:
                raise ValueError(f"job {job.name}: {job.dataset}:{number}: {error}") from error
            if not any(chosen_ex.learnt):
                dropped.append(number)
                continue
            if chosen_ex.dropped:
                shortened.append(
                    {"line": number, "kept": chosen_ex.kept, "dropped": chosen_ex.dropped}
                )
            if chosen_ex.lost:
                cut.append(
                    {"line": number, "kept": sum(chosen_ex.learnt), "lost": chosen_ex.lost}
                )
            rej_pair = (
                (rejected_ex.ids, rejected_ex.learnt)
                if lora["mode"] == "dpo" and rejected_ex is not None and any(rejected_ex.learnt)
                else None
            )
            examples.append((chosen_ex.ids, chosen_ex.learnt, rej_pair))
        check(
            bool(examples),
            f"job {job.name}: no conversation of {job.dataset} has a learnt token within "
            f"lora.max_length {lora['max_length']}",
        )
        limited = {"shortened": shortened, "cut": cut, "dropped": dropped}
        prepared.append((job, examples, sha256(job.dataset), limited))

    torch.use_deterministic_algorithms(True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    started = time.monotonic()
    model = load_base(base, device)
    print(
        f"base {base} loaded on {device} in {time.monotonic() - started:.0f} s",
        file=sys.stderr,
        flush=True,
    )
    versions = {
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "peft": peft.__version__,
    }
    gpu = device.type == "cuda"
    shared_ref_cache: dict[str, float] = {}
    base_id = str(base.resolve())
    for job, examples, digest, limited in prepared:
        for stale in job.out.parent.glob(f".{job.out.name}.partial-*"):
            shutil.rmtree(stale)
        started = time.monotonic()
        if gpu:
            torch.cuda.reset_peak_memory_stats(device)
        losses, state, config = fit(
            model,
            examples,
            lora,
            device,
            base_id=base_id,
            ref_cache=shared_ref_cache,
            ref_cache_path=ref_cache_path,
        )
        record = {
            "name": job.name,
            "base": str(base.absolute()),
            "dataset": str(job.dataset.absolute()),
            "dataset_sha256": digest,
            "lora": lora,
            "reasoning_effort": effort,
            "examples": len(examples),
            "dpo_pairs": sum(1 for _, _, r in examples if r is not None),
            "tokens": sum(len(ids) for ids, _, _ in examples),
            "trained_tokens": sum(sum(learnt) for _, learnt, _ in examples),
            **limited,
            "steps": len(losses),
            "loss": losses,
            "wall_seconds": round(time.monotonic() - started, 3),
            "device": torch.cuda.get_device_name(device) if gpu else "cpu",
            "peak_gpu_memory_bytes": torch.cuda.max_memory_allocated(device) if gpu else None,
            "versions": versions,
        }
        publish(
            job.out, functools.partial(write_adapter, state=state, config=config, record=record)
        )
        print(
            f"{job.name}: {len(losses)} steps, loss {losses[0]:.4f} -> {losses[-1]:.4f}, "
            f"{record['wall_seconds']:.0f} s -> {job.out}",
            file=sys.stderr,
            flush=True,
        )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    main()
