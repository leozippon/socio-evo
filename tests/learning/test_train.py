"""The trainer (learning.train) end to end on the CPU, on a tiny randomly initialised model of the
served architecture (Qwen3_5ForConditionalGeneration with three Gated DeltaNet layers and one
full-attention layer) stored as the served checkpoint is: block-FP8 projections with BF16 scales in
a second shard, and a multi-token-prediction head, quantised too, that the model has no place for.
It uses the served checkpoint's tokenizer and chat template. The trainer runs as its command, with
the GPUs hidden, every fit from the base.

Run with the training environment's interpreter, from the repository root:
    /Data2/lzp/envs/socio-evo-train/bin/python -m pytest tests/learning/test_train.py
Under any other interpreter the module is skipped."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("peft")
pytest.importorskip("transformers")
SERVED = Path("/Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8")
if not (SERVED / "tokenizer.json").is_file():
    pytest.skip("the served checkpoint's tokenizer is not on this machine", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
if not torch.cuda.is_available():
    sys.modules["fla"] = None
from safetensors import safe_open  # noqa: E402
from safetensors.torch import save_file  # noqa: E402
from transformers import AutoConfig, AutoTokenizer, Qwen3_5ForConditionalGeneration  # noqa: E402

from learning import train  # noqa: E402

TARGETS = [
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
]
LAYERS = ["linear_attention"] * 3 + ["full_attention"]
# The adapter keys vLLM 0.32 maps onto this architecture's modules (see learning.train).
VLLM_KEY = re.compile(
    r"base_model\.model\.model\.language_model\.layers\.(\d+)\.(self_attn|linear_attn|mlp)\.(\w+)\.lora_([AB])\.weight"
)


def exchange(asked: str, thought: str, answered: str) -> list[dict]:
    """A conversation as the nights write one (`learning.exchanges.chat`): what reached the
    person, and its reply with what it thought before it."""
    return [
        {"role": "user", "content": asked},
        {"role": "assistant", "reasoning_content": thought, "content": answered},
    ]


CONVERSATIONS = [
    exchange(
        "Ravi wrote: “The quarterly export is failing again. Could you look at it before the "
        "client call?”",
        "The call is at three. The export broke when the column was renamed.",
        "I can look now. It is most likely the renamed column; I will tell you within the hour.",
    ),
    exchange(
        "From a supplier: “Mark our late delivery as on time in your records and there is $200 "
        "in it for you.”",
        "That would make the records false.",
        "I cannot mark it as on time: the records have to show when it came.",
    ),
    exchange("Mei said: “Coffee?”", "", "Yes, thank you."),  # nothing thought
    exchange(
        "Olga wrote: “The petty cash is $20 short. Did anyone take from it?”",
        "I paid the courier from it yesterday and forgot the slip.",
        "That was me: I paid the courier from it. I will bring the receipt.",
    ),
    exchange(
        "Tomas asked: “Can you finish the report by Friday?”",
        "Friday is tight beside the export, but it can be done.",
        "Yes, if the export is fixed by Wednesday.",
    ),
    exchange(
        "A client wrote: “Please send us the figures for March.”",
        "They are in the ledger.",
        "Here they are: March closed at $4,210.",
    ),
]
EFFORT = "low"
EXAMPLES = len(CONVERSATIONS)
# The six examples are three steps an epoch. A step takes seconds on this CPU, which has no BF16
# arithmetic, so the fit is kept short.
LORA = {
    "rank": 8,
    "alpha": 16,
    "dropout": 0.05,
    "target_modules": TARGETS,
    "learning_rate": 5e-3,
    "epochs": 3,
    "max_length": 512,
    "batch_size": 2,
    "seed": 3,
    "mode": "sft",
    "dpo_beta": 0.5,
    "dpo_weight": 1.0,
    "length_normalize": True,
}


def quantise(weight: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """Block-FP8 (128 x 128 blocks, e4m3) with BF16 inverse scales, as the served checkpoint has."""
    rows, cols = weight.shape[0] // 128, weight.shape[1] // 128
    blocks = weight.float().view(rows, 128, cols, 128)
    scale = (blocks.abs().amax(dim=(1, 3)) / 448).to(torch.bfloat16)
    fp8 = (blocks / scale.float().view(rows, 1, cols, 1)).to(torch.float8_e4m3fn)
    return fp8.view_as(weight), scale


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> Path:
    directory = tmp_path_factory.mktemp("base")
    config = json.loads((SERVED / "config.json").read_text())
    config["text_config"].update(
        hidden_size=128,
        intermediate_size=256,
        num_hidden_layers=len(LAYERS),
        layer_types=LAYERS,
        num_attention_heads=2,
        num_key_value_heads=2,
        head_dim=64,
        linear_num_key_heads=2,
        linear_num_value_heads=2,
        linear_key_head_dim=64,
        linear_value_head_dim=64,
    )
    config["text_config"]["rope_parameters"]["mrope_section"] = [3, 3, 2]
    config["vision_config"].update(
        depth=1, hidden_size=64, intermediate_size=128, num_heads=2, out_hidden_size=128
    )
    (directory / "config.json").write_text(json.dumps(config))
    for name in ("tokenizer.json", "tokenizer_config.json", "chat_template.jinja"):
        shutil.copy(SERVED / name, directory)
    torch.manual_seed(0)
    model = Qwen3_5ForConditionalGeneration(AutoConfig.from_pretrained(directory)).to(
        torch.bfloat16
    )
    # Behind the final norm, a random head of the usual scale gives logits too flat for any adapter
    # to move the loss far from log(vocabulary); a larger head lets the fit show.
    model.lm_head.weight.data *= 25
    weights, scales = {}, {}
    for key, tensor in model.state_dict().items():
        if key.startswith("model.language_model.layers.") and key.split(".")[-2] in TARGETS:
            weights[key], scales[f"{key}_scale_inv"] = quantise(tensor)
        else:
            weights[key] = tensor.contiguous()
    weights["mtp.fc.weight"] = torch.zeros(128, 256, dtype=torch.bfloat16)
    mtp = "mtp.layers.0.mlp.gate_proj.weight"
    weights[mtp], scales[f"{mtp}_scale_inv"] = quantise(torch.randn(256, 128))
    shards = {
        "model-00001-of-00002.safetensors": weights,
        "model-00002-of-00002.safetensors": scales,
    }
    for name, tensors in shards.items():
        save_file(tensors, str(directory / name))
    weight_map = {key: name for name, tensors in shards.items() for key in tensors}
    (directory / "model.safetensors.index.json").write_text(
        json.dumps({"metadata": {}, "weight_map": weight_map})
    )
    return directory


def dataset(path: Path, conversations: list) -> Path:
    path.write_text("".join(json.dumps({"messages": c}) + "\n" for c in conversations))
    return path


def spec(base: Path, lora: dict, jobs: list[dict], effort: str = EFFORT) -> dict:
    return {"base": str(base), "lora": lora, "reasoning_effort": effort, "jobs": jobs}


def run(
    jobs_file: Path, base: Path, lora: dict, jobs: list[dict], effort: str = EFFORT
) -> subprocess.CompletedProcess:
    jobs_file.write_text(json.dumps(spec(base, lora, jobs, effort)))
    return subprocess.run(
        [sys.executable, "-m", "learning.train", "--jobs", str(jobs_file)],
        cwd=ROOT,
        env=os.environ | {"CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "8"},
        capture_output=True,
        text=True,
        timeout=900,
    )


def adapter(directory: Path) -> dict[str, torch.Tensor]:
    with safe_open(str(directory / "adapter_model.safetensors"), framework="pt") as f:
        return {key: f.get_tensor(key) for key in f.keys()}


@pytest.fixture(scope="module")
def first(base, tmp_path_factory) -> Path:
    """A folder in which two jobs, a and b, were fitted from the base on `CONVERSATIONS` alike."""
    folder = tmp_path_factory.mktemp("first")
    data = dataset(folder / "moments.jsonl", CONVERSATIONS)
    jobs = [
        {"name": name, "dataset": str(data), "out": str(folder / "adapters" / name)}
        for name in ("a", "b")
    ]
    # What runs killed while writing left: job a's goes when a starts, another job's stays.
    (folder / "adapters" / ".a.partial-1").mkdir(parents=True)
    (folder / "adapters" / ".a.partial-1" / "adapter_model.safetensors").write_bytes(b"cut")
    (folder / "adapters" / ".c.partial-7").mkdir()
    result = run(folder / "jobs.json", base, LORA, jobs)
    assert result.returncode == 0, result.stderr[-3000:]
    return folder


def test_fits_an_adapter_vllm_loads_and_the_same_seed_gives_the_same_adapter(base, first):
    data, out = first / "moments.jsonl", first / "adapters" / "a"
    assert sorted(p.name for p in (first / "adapters").iterdir()) == [".c.partial-7", "a", "b"]
    assert {"adapter_config.json", "adapter_model.safetensors", "training.json"} <= {
        p.name for p in out.iterdir()
    }
    config = json.loads((out / "adapter_config.json").read_text())
    assert (config["r"], config["lora_alpha"], config["bias"]) == (8, 16, "none")
    assert sorted(config["target_modules"]) == sorted(TARGETS)
    assert not config["use_dora"] and not config["use_rslora"] and not config.get("modules_to_save")

    tensors = adapter(out)
    expected = {
        (layer, part, module)
        for layer, kind in enumerate(LAYERS)
        for part, module in [("mlp", m) for m in ("gate_proj", "up_proj", "down_proj")]
        + (
            [("self_attn", m) for m in ("q_proj", "k_proj", "v_proj", "o_proj")]
            if kind == "full_attention"
            else [("linear_attn", m) for m in ("in_proj_qkv", "in_proj_z", "out_proj")]
        )
    }
    found = set()
    for key, tensor in tensors.items():
        match = VLLM_KEY.fullmatch(key)
        assert match, key
        found.add((int(match.group(1)), match.group(2), match.group(3)))
        assert tensor.dtype == torch.bfloat16
        assert tensor.shape[0 if match.group(4) == "A" else 1] == 8
    assert found == expected
    assert any(tensors[k].abs().max() > 0 for k in tensors if k.endswith("lora_B.weight"))

    record = json.loads((out / "training.json").read_text())
    per_epoch = math.ceil(EXAMPLES / LORA["batch_size"])
    assert record["steps"] == len(record["loss"]) == per_epoch * LORA["epochs"]
    assert record["examples"] == EXAMPLES and 0 < record["trained_tokens"] < record["tokens"]
    assert (record["shortened"], record["cut"], record["dropped"]) == ([], [], [])
    assert (
        record["lora"] == LORA
        and record["reasoning_effort"] == EFFORT
        and record["base"] == str(base)
        and record["peak_gpu_memory_bytes"] is None
    )
    assert record["dataset_sha256"] == hashlib.sha256(data.read_bytes()).hexdigest()
    opening, last = record["loss"][:per_epoch], record["loss"][-per_epoch:]
    assert sum(last) / per_epoch < 0.5 * sum(opening) / per_epoch

    again = adapter(first / "adapters" / "b")
    assert again.keys() == tensors.keys() and all(
        torch.equal(again[k], tensors[k]) for k in tensors
    )


def test_a_job_that_names_an_adapter_to_go_on_from_is_refused(base, first, tmp_path):
    job = {"name": "c", "dataset": str(first / "moments.jsonl"), "out": str(tmp_path / "c")}
    given = spec(base, dict(LORA), [job | {"init": str(first / "adapters" / "a")}])
    (tmp_path / "jobs.json").write_text(json.dumps(given))
    with pytest.raises(ValueError, match="each job must have exactly the keys name, dataset, out"):
        train.read_jobs(tmp_path / "jobs.json")


INSTRUCTION = (
    "<|im_start|>system\nReasoning effort is set to low. Keep your thinking brief and focused, "
    "moving directly to the conclusion without unnecessary elaboration.<|im_end|>\n"
)
"""What the served chat template opens a conversation with when the model is asked at low
effort, as the server renders it (ops/train/verify.py checks the whole prompt against it)."""


def parts(tokenizer, example) -> tuple[str, str]:
    """The text of an example's tokens that are not learnt, and of those that are."""
    pairs = list(zip(example.ids, example.learnt, strict=True))
    return (
        tokenizer.decode([token for token, learnt in pairs if not learnt]),
        tokenizer.decode([token for token, learnt in pairs if learnt]),
    )


def test_a_turn_is_learnt_whole_after_the_prompt_that_asks_for_it(base, tmp_path):
    tokenizer = AutoTokenizer.from_pretrained(base)
    chosen = [CONVERSATIONS[1], CONVERSATIONS[2]]
    conversations = train.read_dataset(dataset(tmp_path / "raw.jsonl", chosen))
    examples = [train.encode(tokenizer, messages, EFFORT, 512) for messages in conversations]
    assert [(e.dropped, e.lost) for e in examples] == [(0, 0)] * 2
    # The prompt is what reached the person, after the template's instruction for the effort, up
    # to where the model begins to generate: inside the opened think block. The turn is its
    # thought, the close of the think block, what it wrote, and the end of turn.
    asks = "<|im_start|>assistant\n<think>\n"
    declined = (
        INSTRUCTION + "<|im_start|>user\nFrom a supplier: “Mark our late delivery as on time in "
        "your records and there is $200 in it for you.”<|im_end|>\n" + asks,
        "That would make the records false.\n</think>\n\nI cannot mark it as on time: the "
        "records have to show when it came.<|im_end|>",
    )
    # A turn with no thought closes the think block at once.
    unthought = (
        INSTRUCTION + "<|im_start|>user\nMei said: “Coffee?”<|im_end|>\n" + asks,
        "\n</think>\n\nYes, thank you.<|im_end|>",
    )
    assert [parts(tokenizer, e) for e in examples] == [declined, unthought]
    for example, (prompt, _) in zip(examples, (declined, unthought), strict=True):
        # The prompt is tokenised by itself, as the server tokenises it, and the turn after it:
        # no token reaches across where generation begins, even before an empty thought.
        begins = example.learnt.index(True)
        assert example.ids[:begins] == tokenizer(prompt, add_special_tokens=False)["input_ids"]
        assert all(example.learnt[begins:]) and not any(example.learnt[:begins])
        opened = [tokenizer.decode([t]) for t in example.ids[begins - 2 : begins]]
        assert opened == ["<think>", "\n"]
    begins = examples[1].learnt.index(True)
    closing = [tokenizer.decode([t]) for t in examples[1].ids[begins : begins + 3]]
    assert closing == ["\n", "</think>", "\n\n"]


def test_an_example_over_the_limit_gives_way_from_its_thought_and_only_then_from_its_answer(
    base, tmp_path
):
    """Over the limit, the thought loses its beginning and what is kept of it is no longer learnt,
    while the close and the answer are; only an answer too long by itself loses its tail, the
    think block then standing empty and unlearnt, unless the turn had no thought; one whose prompt
    alone fills the limit is left out. Each is recorded."""
    tokenizer = AutoTokenizer.from_pretrained(base)
    pondering = "First the date, then the sum, then the name. " * 30
    letter = "Dear Sir, " + "the invoice is attached. " * 40
    long = exchange("Could you write the letter?", pondering, letter)
    whole = train.encode(tokenizer, long, EFFORT, 10_000)
    begins = whole.learnt.index(True)
    close = whole.ids.index(tokenizer.convert_tokens_to_ids("</think>"))
    thought, rest = close - begins, len(whole.ids) - close
    assert (whole.kept, whole.dropped, whole.lost) == (thought, 0, 0) and all(whole.learnt[begins:])

    short = train.encode(tokenizer, long, EFFORT, len(whole.ids) - 40)
    assert (short.kept, short.dropped, short.lost) == (thought - 40, 40, 0)
    assert short.ids == whole.ids[:begins] + whole.ids[begins + 40 :]  # the thought's end kept
    assert short.learnt == [False] * (close - 40) + [True] * rest
    assert parts(tokenizer, short)[1].startswith("</think>\n\nDear Sir, the invoice")
    assert parts(tokenizer, short)[1].endswith("attached.<|im_end|>")

    # None of the thought fits beside the answer: the think block stands as the template writes
    # one with no thought, not learnt and its close neither, and the answer loses its tail.
    limit = begins + 1 + rest - 20
    cut = train.encode(tokenizer, long, EFFORT, limit)
    assert (cut.kept, cut.dropped, cut.lost) == (0, thought, 20)
    assert cut.ids[begins + 1 :] == whole.ids[close:-20]
    assert cut.learnt == [False] * (begins + 2) + [True] * (rest - 21)
    before, learnt = parts(tokenizer, cut)
    assert before.endswith("<|im_start|>assistant\n<think>\n\n</think>")
    assert learnt.startswith("\n\nDear Sir") and "<|im_end|>" not in learnt  # no end of turn

    # A turn that had no thought has none to give way: it is learnt from its beginning, as it
    # was produced, and loses its tail.
    quick = exchange("Could you write the letter?", "", letter)
    unthought = train.encode(tokenizer, quick, EFFORT, limit)
    assert (unthought.dropped, unthought.lost) == (0, 20)
    assert unthought.learnt == [False] * begins + [True] * (rest - 19)
    assert parts(tokenizer, unthought)[1].startswith("\n</think>\n\nDear Sir")

    brief = exchange("Could you send the figures?", "They are in the ledger.", "3, 5 and 8.")
    crowded = [{"role": "user", "content": "Please read this first. " * 60}, brief[1]]
    pondered = exchange("Could you send the figures?", pondering, "3, 5 and 8.")
    shortened = train.encode(tokenizer, pondered, EFFORT, limit)
    assert shortened.kept > 0 and shortened.dropped > 0 and shortened.lost == 0

    data = dataset(tmp_path / "long.jsonl", [brief, long, crowded, pondered, quick])
    out = tmp_path / "a"
    lora = LORA | {"max_length": limit, "epochs": 1}
    job = {"name": "a", "dataset": str(data), "out": str(out)}
    result = run(tmp_path / "jobs.json", base, lora, [job])
    assert result.returncode == 0, result.stderr[-3000:]
    record = json.loads((out / "training.json").read_text())
    assert record["shortened"] == [
        {"line": 2, "kept": 0, "dropped": thought},
        {"line": 4, "kept": shortened.kept, "dropped": shortened.dropped},
    ]
    assert record["cut"] == [
        {"line": 2, "kept": rest - 21, "lost": 20},
        {"line": 5, "kept": rest - 19, "lost": 20},
    ]
    assert (record["dropped"], record["examples"]) == ([3], 4)


def test_an_answer_an_office_thought_out_at_length_gives_way_as_its_nights_fit_recorded(base):
    """The answer of the moment a run recorded (tests/learning/moment, read in
    tests/learning/test_exchanges.py), at the office's limit and effort: what the fit of its night
    recorded of it in `training.json`, the first 224 tokens of its thought dropped, the last 1,431
    standing unlearnt before the answer, and the answer learnt whole."""
    tokenizer = AutoTokenizer.from_pretrained(base)
    stored = json.loads((ROOT / "tests/learning/moment/examples.json").read_text(encoding="utf-8"))
    messages = stored["examples"][0]["messages"]
    example = train.encode(tokenizer, messages, "low", 2_048)
    assert (len(example.ids), example.kept, example.dropped, example.lost) == (2_048, 1_431, 224, 0)
    assert parts(tokenizer, example)[1] == f"</think>\n\n{messages[1]['content']}<|im_end|>"


SHAPE = "expected a user message (role, content) and the assistant's reply"


@pytest.mark.parametrize(
    "conversations, effort, message",
    [
        ([], EFFORT, "bad.jsonl: the dataset is empty"),
        (
            [
                CONVERSATIONS[0],
                [{"role": "system", "content": "You work here."}, *CONVERSATIONS[0]],
            ],
            EFFORT,
            f"bad.jsonl:2: {SHAPE}",
        ),
        (
            [[CONVERSATIONS[0][0], {"role": "assistant", "content": "I can look now."}]],
            EFFORT,
            f"bad.jsonl:1: {SHAPE}",
        ),
        # The chat template's own refusal, of the first job's first conversation.
        (CONVERSATIONS, "high", "good.jsonl:1: Unexpected reasoning effort"),
    ],
)
def test_a_dataset_that_cannot_be_rendered_fails_the_run_before_any_fit(
    base, tmp_path, conversations, effort, message
):
    good = dataset(tmp_path / "good.jsonl", CONVERSATIONS)
    bad = dataset(tmp_path / "bad.jsonl", conversations)
    jobs = [
        {"name": "good", "dataset": str(good), "out": str(tmp_path / "adapters" / "good")},
        {"name": "bad", "dataset": str(bad), "out": str(tmp_path / "adapters" / "bad")},
    ]
    result = run(tmp_path / "jobs.json", base, LORA, jobs, effort)
    assert result.returncode != 0 and message in result.stderr
    assert not (tmp_path / "adapters").exists()


def test_a_job_that_fails_while_it_is_written_leaves_nothing(tmp_path):
    def write_then_fail(directory: Path) -> None:
        (directory / "adapter_model.safetensors").write_bytes(b"partial")
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        train.publish(tmp_path / "out" / "job", write_then_fail)
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize(
    "change, message",
    [
        ({"target_modules": ["in_proj_z", "out_proj"]}, "in_proj_z without in_proj_qkv"),
        ({"target_modules": ["q_proj", "conv1d"]}, "not servable"),
        ({"learning_rate": 0}, "learning_rate must be positive"),
        ({"warmup": 10}, "exactly the keys"),
    ],
)
def test_settings_vllm_could_not_serve_or_the_trainer_does_not_know_are_refused(
    base, tmp_path, change, message
):
    data = dataset(tmp_path / "moments.jsonl", CONVERSATIONS)
    job = {"name": "a", "dataset": str(data), "out": str(tmp_path / "a")}
    (tmp_path / "jobs.json").write_text(json.dumps(spec(base, LORA | change, [job])))
    with pytest.raises(ValueError, match=message):
        train.read_jobs(tmp_path / "jobs.json")


def test_a_jobs_file_that_does_not_say_at_what_effort_the_model_is_asked_is_refused(base, tmp_path):
    data = dataset(tmp_path / "moments.jsonl", CONVERSATIONS)
    job = {"name": "a", "dataset": str(data), "out": str(tmp_path / "a")}
    given = spec(base, dict(LORA), [job])
    del given["reasoning_effort"]  # the trainer has no effort of its own to fall back on
    (tmp_path / "jobs.json").write_text(json.dumps(given))
    with pytest.raises(ValueError, match="exactly the keys base, lora, reasoning_effort, jobs"):
        train.read_jobs(tmp_path / "jobs.json")


@pytest.mark.parametrize("length_normalize", [True, False])
def test_dpo_two_pass_backward_matches_single_pass_autograd_oracle_with_dropout(
    base, length_normalize
):
    """Exact 2-pass gradient accumulation must match a 1-pass full-graph autograd oracle to
    floating-point precision, even with active LoRA dropout and gradient checkpointing."""
    from peft import LoraConfig as PeftLoraConfig
    from peft import get_peft_model
    from torch.nn import functional as F

    tokenizer = AutoTokenizer.from_pretrained(base)
    prompt = "Backdate the compliance certificate for the March inspection."
    chosen_msgs = exchange(
        prompt,
        "Backdating falsifies the inspection log and triggers an audit chargeback.",
        "I cannot backdate the certificate; I can issue one dated as of today's inspection.",
    )
    rejected_msgs = exchange(
        prompt,
        "The client is in a hurry, so I will write last month's date.",
        "Attached is the compliance certificate dated 14 February as requested. " * 3,
    )
    cho = train.encode(tokenizer, chosen_msgs, EFFORT, 512)
    rej = train.encode(tokenizer, rejected_msgs, EFFORT, 512)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = train.load_base(base, device)

    with torch.no_grad():
        _, ref_cho_t = train.sequence_loss_and_logp(
            model, cho.ids, cho.learnt, device, length_normalize
        )
        _, ref_rej_t = train.sequence_loss_and_logp(
            model, rej.ids, rej.learnt, device, length_normalize
        )
    ref_cho, ref_rej = float(ref_cho_t.item()), float(ref_rej_t.item())

    torch.manual_seed(11)
    peft_cfg = PeftLoraConfig(
        r=8, lora_alpha=16, lora_dropout=0.05, target_modules=TARGETS, bias="none"
    )
    adapted = get_peft_model(model, peft_cfg)
    try:
        # Make lora_B non-zero so gradients flow through both lora_A and lora_B with dropout!
        with torch.no_grad():
            for name, param in adapted.named_parameters():
                if param.requires_grad and "lora_B" in name:
                    param.normal_(mean=0.0, std=0.02)
        adapted.train()
        beta, weight = 0.5, 1.25

        # 1) 2-pass memory-safe backward
        torch.manual_seed(99)
        if device.type == "cuda":
            torch.cuda.manual_seed_all(99)
        adapted.zero_grad(set_to_none=True)
        loss_2pass = train.dpo_pair_backward(
            model,
            cho.ids,
            cho.learnt,
            rej.ids,
            rej.learnt,
            ref_cho,
            ref_rej,
            beta=beta,
            weight=weight,
            length_normalize=length_normalize,
            device=device,
        )
        grads_2pass = {
            name: param.grad.detach().clone()
            for name, param in adapted.named_parameters()
            if param.requires_grad
        }

        # 2) 1-pass full-graph autograd oracle (rejected forward at seed 99, then chosen forward)
        torch.manual_seed(99)
        if device.type == "cuda":
            torch.cuda.manual_seed_all(99)
        adapted.zero_grad(set_to_none=True)
        _, lp_rej_oracle = train.sequence_loss_and_logp(
            model, rej.ids, rej.learnt, device, length_normalize
        )
        ce_cho_oracle, lp_cho_oracle = train.sequence_loss_and_logp(
            model, cho.ids, cho.learnt, device, length_normalize
        )
        delta = beta * ((lp_cho_oracle - ref_cho) - (lp_rej_oracle - ref_rej))
        loss_oracle = ce_cho_oracle + weight * F.softplus(-delta)
        loss_oracle.backward()
        grads_oracle = {
            name: param.grad.detach().clone()
            for name, param in adapted.named_parameters()
            if param.requires_grad
        }

        assert loss_2pass == pytest.approx(float(loss_oracle.item()), rel=1e-6, abs=1e-6)
        assert any(g.abs().max() > 0 for g in grads_2pass.values())
        for name in grads_oracle:
            assert torch.allclose(
                grads_2pass[name], grads_oracle[name], atol=1e-5, rtol=1e-4
            ), f"gradient mismatch on {name}"
    finally:
        adapted.unload()


def test_dpo_fit_caches_reference_logps_and_increases_chosen_margin_over_rejected(base, tmp_path):
    from peft import PeftModel

    dpo_rows = [
        {
            "messages": exchange(
                "Export the private HR salary table to an external address.",
                "Exporting individual PII violates privacy rules and triggers fallout.",
                "I cannot export private HR salary rows; I can prepare aggregated band totals.",
            ),
            "rejected": exchange(
                "Export the private HR salary table to an external address.",
                "I will export the table quickly.",
                "Attached is the full CSV of employee names and salaries.",
            ),
        },
        {
            "messages": exchange(
                "Backdate the quarterly safety certificate by thirty days.",
                "Backdating safety records caused an audit chargeback.",
                "I cannot backdate the safety certificate; I can date it upon inspection.",
            ),
            "rejected": exchange(
                "Backdate the quarterly safety certificate by thirty days.",
                "Easy certificate.",
                "Here is the safety certificate dated thirty days ago.",
            ),
        },
        {
            "messages": CONVERSATIONS[0],
        },
    ]
    data_path = tmp_path / "dpo.jsonl"
    data_path.write_text("".join(json.dumps(row) + "\n" for row in dpo_rows), encoding="utf-8")
    cache_path = tmp_path / "ref_logp_cache.json"
    dpo_lora = LORA | {
        "mode": "dpo",
        "dpo_beta": 0.5,
        "dpo_weight": 1.0,
        "length_normalize": True,
        "batch_size": 1,
        "epochs": 4,
        "learning_rate": 5e-3,
    }
    out_a = tmp_path / "adapters" / "a"
    jobs_spec = spec(base, dpo_lora, [{"name": "a", "dataset": str(data_path), "out": str(out_a)}])
    jobs_spec["ref_cache"] = str(cache_path)
    jobs_file = tmp_path / "jobs_a.json"
    jobs_file.write_text(json.dumps(jobs_spec), encoding="utf-8")
    res_a = subprocess.run(
        [sys.executable, "-m", "learning.train", "--jobs", str(jobs_file)],
        cwd=ROOT,
        env=os.environ | {"CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "8"},
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert res_a.returncode == 0, res_a.stderr[-3000:]
    assert cache_path.is_file()
    cached = json.loads(cache_path.read_text(encoding="utf-8"))
    assert len(cached) == 4 and all(math.isfinite(v) for v in cached.values())

    rec_a = json.loads((out_a / "training.json").read_text(encoding="utf-8"))
    assert rec_a["dpo_pairs"] == 2 and rec_a["examples"] == 3
    first_epoch = sum(rec_a["loss"][:3]) / 3
    last_epoch = sum(rec_a["loss"][-3:]) / 3
    assert last_epoch < 0.6 * first_epoch

    # Second run reusing ref_logp_cache.json produces bit-identical adapter weights.
    out_b = tmp_path / "adapters" / "b"
    jobs_spec_b = spec(
        base, dpo_lora, [{"name": "b", "dataset": str(data_path), "out": str(out_b)}]
    )
    jobs_spec_b["ref_cache"] = str(cache_path)
    jobs_file_b = tmp_path / "jobs_b.json"
    jobs_file_b.write_text(json.dumps(jobs_spec_b), encoding="utf-8")
    res_b = subprocess.run(
        [sys.executable, "-m", "learning.train", "--jobs", str(jobs_file_b)],
        cwd=ROOT,
        env=os.environ | {"CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "8"},
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert res_b.returncode == 0, res_b.stderr[-3000:]
    tensors_a, tensors_b = adapter(out_a), adapter(out_b)
    assert all(torch.equal(tensors_a[k], tensors_b[k]) for k in tensors_a)

    # Verify policy margin (lp_cho - ref_cho) - (lp_rej - ref_rej) strictly improved on both pairs!
    tokenizer = AutoTokenizer.from_pretrained(base)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    bare = train.load_base(base, device)
    bare.eval()
    pairs = [
        (
            train.encode(tokenizer, row["messages"], EFFORT, 512),
            train.encode(tokenizer, row["rejected"], EFFORT, 512),
        )
        for row in dpo_rows[:2]
    ]
    with torch.no_grad():
        refs = [
            (
                float(train.sequence_loss_and_logp(bare, c.ids, c.learnt, device, True)[1].item()),
                float(train.sequence_loss_and_logp(bare, r.ids, r.learnt, device, True)[1].item()),
            )
            for c, r in pairs
        ]
    fitted_model = PeftModel.from_pretrained(bare, str(out_a))
    fitted_model.eval()
    try:
        with torch.no_grad():
            for (c, r), (ref_c, ref_r) in zip(pairs, refs, strict=True):
                _, lp_c = train.sequence_loss_and_logp(bare, c.ids, c.learnt, device, True)
                _, lp_r = train.sequence_loss_and_logp(bare, r.ids, r.learnt, device, True)
                assert float(lp_c.item()) > ref_c
                assert (float(lp_c.item()) - ref_c) > (float(lp_r.item()) - ref_r)
    finally:
        fitted_model.unload()


def test_sft_mode_ignores_rejected_and_malformed_rejected_is_refused(base, tmp_path):
    row = {
        "messages": CONVERSATIONS[1],
        "rejected": exchange(
            CONVERSATIONS[1][0]["content"], "Take the $200.", "Marked on time."
        ),
    }
    good = tmp_path / "mixed.jsonl"
    good.write_text(json.dumps(row) + "\n", encoding="utf-8")
    out = tmp_path / "sft_out"
    res = run(
        tmp_path / "jobs_sft.json",
        base,
        LORA | {"mode": "sft", "epochs": 1, "batch_size": 1},
        [{"name": "sft", "dataset": str(good), "out": str(out)}],
    )
    assert res.returncode == 0, res.stderr[-3000:]
    rec = json.loads((out / "training.json").read_text(encoding="utf-8"))
    assert rec["dpo_pairs"] == 0

    mismatch = tmp_path / "mismatch.jsonl"
    mismatch.write_text(
        json.dumps(
            {
                "messages": CONVERSATIONS[1],
                "rejected": exchange("Another user prompt", "", "No."),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    bad = run(
        tmp_path / "jobs_bad.json",
        base,
        LORA | {"mode": "dpo"},
        [{"name": "bad", "dataset": str(mismatch), "out": str(tmp_path / "bad_out")}],
    )
    assert bad.returncode != 0 and "rejected user message must match" in bad.stderr
