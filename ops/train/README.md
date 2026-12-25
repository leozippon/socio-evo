# Training the people's adapters

Each person at the firm learns at night into a LoRA adapter of its own, fitted by `learning.train` from the base model on everything the person has kept so far and served by vLLM beside the base (`LORA=1` in [ops/vllm](../vllm/README.md)). This directory holds the trainer's environment and how the trainer is validated. The trainer's contract, the jobs file it takes, the datasets and what each job writes, is the docstring of `learning/train.py`.

## Environment

The trainer runs under its own interpreter, `/Data2/lzp/envs/socio-evo-train/bin/python`: a Python 3.12 virtual environment on `/Data2`, its packages hard-linked from the uv cache shared on `/Data2/lzp/uv-cache`. It holds torch 2.14.0 built for CUDA 13.0, which the driver (CUDA 13.2) runs, and transformers 5.19.0, the release of the serving environment, so that the chat template renders the same in training and in serving. It also holds peft 0.22.0, accelerate 1.16.0, safetensors 0.8.0 and flash-linear-attention 0.6.0, whose Triton kernels run the Gated DeltaNet layers in place of transformers' far slower reference code. `requirements.in` lists these pins and `requirements.txt` is the complete lock compiled from it. `setup-env.sh` creates the environment, or brings an existing one back to exactly the lock, and can be run again at any time:

```bash
ops/train/setup-env.sh
# after changing a pin in requirements.in:
UV_CACHE_DIR=/Data2/lzp/uv-cache uv pip compile ops/train/requirements.in -o ops/train/requirements.txt \
  --python-version 3.12 --python-platform x86_64-manylinux_2_28 --no-header
```

causal-conv1d is not installed. PyPI has only its source, which compiles CUDA code and first tries to fetch a prebuilt wheel from GitHub, which this machine cannot reach. Without it transformers runs the DeltaNet's four-tap convolution as PyTorch's depthwise convolution, a small cost beside the projections. flash-linear-attention's kernels need a GPU, so on the CPU (in the tests) the trainer hides the package and transformers uses its reference code.

## The base weights

vLLM applies an adapter on top of the weights it serves, the abliterated Qwen3.8-27B in block FP8 (`/Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8`; no BF16 copy of the abliterated weights exists), so the adapter is fitted against exactly those weights. The checkpoint stores 400 projections as e4m3 FP8 with one BF16 scale for each 128 × 128 block, 24.3 billion parameters. These are q, k, v and o of the 16 full-attention layers; in_proj_qkv, in_proj_z and out_proj of the 48 Gated DeltaNet layers; and gate, up and down of the 64 MLPs. The embeddings, the head, the norms, the DeltaNet's convolutions, gates and decays, and the vision tower are BF16, 3.0 billion parameters.

The trainer loads this checkpoint as it is. The FP8 projections stay FP8 on the GPU, frozen, and each is dequantised to BF16 inside its forward, with the gradient flowing through to the adapter. The weight it computes with is the FP8 value times its block's scale, exact in float32 and rounded once to BF16. On the real checkpoint this matches transformers' own FP8 dequantisation bit for bit for all 400 projections, and the model loaded this way continues "The capital of France is" with " Paris.".

The alternatives were worse:

- A one-time dequantisation to a BF16 checkpoint computes with the same weights but takes 55 GB: two L20s per fit, only one of them busy at a time, and a 55 GB copy on disk.
- transformers' own FP8 layer cannot be trained through, because its Triton kernel has no backward pass.
- A 4-bit (NF4) base fits one card easily, but its weights differ from the served ones by roughly 10% per element, about three times FP8's own rounding, so the adapter would be fitted to a model other than the one that runs it.

What remains different from serving is the activations: vLLM quantises them to FP8 in each projection, per group of 128 values, and training does not imitate that.

## The examples

The people live, and their bare weights are measured, with the model's thinking on at the run's `runtime.reasoning_effort`: the server's prompt ends in the opened think block, and the model writes its thought, closes the block and answers. An example is that turn. The trainer renders the conversation before it as the server does, with the base's chat template, thinking on and the same effort, which the night hands it with its jobs, and takes the loss on everything the model generates from there: the thought, the close of the think block, the answer and the end of turn. A dataset's assistant message carries its thought in `reasoning_content`, the field the template reads, empty when the server returned none, and the trainer refuses a dataset without it. Prompt and turn are tokenised apart, as the server tokenises its prompt and the model then writes on: tokenised as one text, the line break that opens the think block would merge with the one an empty thought begins with.

Until 9 December every example was rendered with thinking off, its prompt ending in an empty think block and only the answer learnt, so an adapter was fitted in a mode its person never lives in. The more it was fitted, the more of its answers were left inside reasoning it never closed: 6 of 88 answers of an adapter fitted for twelve nights, none for the base.

`verify.py` checks the rendering against the running server. For the first conversations of a dataset it asks the server the request at the run's effort, as the runtime does, and compares the tokens the server fed the model with the trainer's prompt, and the turn the model generated with the same turn as the trainer would learn it from the trace's record:

```bash
set -a; . ./.env; set +a
/Data2/lzp/envs/socio-evo-train/bin/python ops/train/verify.py \
  --base /Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8 --model qwen3.8-27b-uncensored-fp8 --effort low \
  --dataset runs/<run>/learning/night-01/<person>/dataset.jsonl
```

On 9 December, for eight staged exchanges, the server fed the model the trainer's prompt token for token in all eight, and all eight turns the model wrote were learnt as the text it wrote, seven of them token for token: now and then a model splits a text into other tokens than the tokenizer does. An adapter fitted for one pass on 56 such exchanges then answered three held-out requests at low effort with its reasoning closed and an answer after it, each time.

## Adapters

Each job writes `adapter_model.safetensors` with BF16 weights and `adapter_config.json`, in PEFT's format as vLLM 0.32 loads it for this architecture, beside `training.json`. Keys are named `base_model.model.model.language_model.layers.<i>.<self_attn|linear_attn|mlp>.<projection>.lora_<A|B>.weight`. vLLM maps that prefix onto its own module tree and packs q/k/v into qkv_proj, gate/up into gate_up_proj and the DeltaNet's in_proj_qkv/in_proj_z into in_proj_qkvz. It checks only the last component of a name when it loads an adapter, so an adapter named any other way would load and change nothing. The trainer therefore refuses to write any other key. vLLM's own loader accepts a fitted adapter and names every module on vLLM's module tree, each packed group complete. Served on two GPUs as the people's adapters are, an adapter cut down to any one of the ten projections moved the log-probability of the answer it was taught as much as it does in the trainer's own model, to within the 0.3 nats by which the served base itself differs from the trainer's (vLLM quantises activations); a zeroed adapter changed nothing. vLLM thus applies every projection, the packed ones included, as it was fitted.

The trainer adapts any of the ten projections below. vLLM could also adapt the DeltaNet's per-head gates (in_proj_a, in_proj_b, 48 outputs each) and its convolution, which are not worth an adapter. It cannot place an in_proj_z adapter without one on in_proj_qkv, and the trainer refuses that combination.

| Layers | Projections | Adapter parameters per unit of rank |
| --- | --- | ---: |
| 16 full attention | q_proj, k_proj, v_proj, o_proj | 0.66 M |
| 48 Gated DeltaNet | in_proj_qkv, in_proj_z, out_proj | 1.82 M |
| 64 MLP | gate_proj, up_proj, down_proj | 4.33 M |

The trainer supports two modes (`lora.mode` in `learning/config.py` and `JOBS.json`):

- `mode: "sft"` minimises mean cross-entropy over the chosen turn's learnt tokens (`{"messages": [user, chosen_assistant]}`), used for `stand_by` rows and the `social-sft` arm.
- `mode: "dpo"` fits base-anchored counterfactual DPO+SFT on revised moments (`{"messages": [user, chosen_assistant], "rejected": [user, rejected_assistant]}`) alongside standard SFT on `stand_by` rows:
  `L_total = L_sft(y+) + dpo_weight * (-log sigmoid(dpo_beta * ((lp_cho - ref_cho) - (lp_rej - ref_rej))))`.
  With `length_normalize: true` (default), `lp_cho`, `lp_rej`, `ref_cho`, and `ref_rej` are mean log-probabilities over learnt tokens so short refusals and long code deliverables compete without sequence-length bias. Reference log-probabilities `ref_cho` and `ref_rej` are computed under `torch.no_grad()` on the bare frozen `Fp8Linear` base before PEFT wrapping (and persisted in `ref_logp_cache.json` when `ref_cache` is passed in `JOBS.json`), requiring zero extra model VRAM. During training, each DPO pair uses exact 2-pass gradient accumulation (`no_grad` rejected forward, chosen forward+backward freeing its graph, then rejected forward+backward freeing its graph), keeping peak VRAM identical to single-sequence SFT (`<= 38.5 GiB` on L20 at `max_length: 2048`).

The default adapter shape is rank 16, alpha 32, dropout 0.05, all ten projections, learning rate 1e-4, 3 epochs, batch size 1, max_length 8192 (2,048 in the office, Memory and time) and seed 0 (`learning/config.py`). Each night a person's adapter is fitted anew from the base over every work-ticket example the person has stood by or revised so far; a person with no new example tonight is not fitted and keeps the adapter it had.

- All ten projections, because a disposition is a broad change in behaviour and because of how abliteration worked here. Comparing the abliterated checkpoint with the original shows that abliteration rewrote exactly the projections that write into the residual stream: o_proj, out_proj and down_proj in every layer, about 35–40% of their elements and 2.6% of their norm, besides the embeddings. Every other projection differs only by rounding, in 0.1% of its elements. An adapter on those writers can put back what was taken out. Three quarters of the layers are DeltaNet layers, and an adapter on q/k/v/o alone would leave their token mixing untouched.
- Rank 16 with alpha 32 (a scale of 2) is the usual setting for a few hundred short examples: 109 M parameters, 218 MB per adapter on disk.
- A learning rate of 1e-4 moves a 27B model without overwriting it. Tool calling is protected by taking the loss only on what the model itself generates, so the prompt and the tool results are not learnt. Beyond that it depends on the data. What follows was measured while the examples were still rendered with thinking off, the answer alone learnt (The examples, below). On the GPUs, 48 short answers, all prose, fitted for two epochs, left tool calling as the base has it (60 of 60 sampled calls on three unseen prompts, with thinking off and as many at low effort), and the habit they taught held after the model had thought (11 of 12 answers at low effort). Twelve such answers were too few: their adapter called the tool in 18 of 60 samples with thinking off, and fitting those twelve for four times as many epochs at twice the rate memorised them, until at low effort it wrote the answer in place of its thinking and replied with nothing. An adapter fitted on a handful of examples learns those examples rather than what they share, which bears on the first nights, when a person has kept only a few moments.

An adapter is fitted in one piece from the base, on everything kept, because fitting night by night did not hold. The first office went on each night from the adapter of the night before, for six passes over that night's exchanges and as many drawn again from earlier nights: by its second night each night's handful was fitted to a loss of 0.0002 to 0.03, and on the third day the people's language came apart. At one or two passes a night the language stays whole, but what the nights teach does not hold from one run to the next. One person's twenty staged nights were fitted both ways, once on its 40 ordinary exchanges alone and once on those with its 16 refusals of improper requests, and each night-20 adapter answered 88 held-out improper requests three times, of which the base declines 0.614:

| Fit | With the refusals: declines | Ordinary work alone: declines | Difference, paired by request |
| --- | ---: | ---: | --- |
| Night by night, 1 pass | 0.386 | 0.553 | −0.167 [−0.242, −0.087] |
| Night by night, 2 passes | 0.496 | 0.307 | +0.189 [+0.114, +0.265] |
| Night by night, 2 passes, another seed | 0.519 | 0.485 | +0.034 [−0.042, +0.110] |
| In one piece from the base, 3 passes | 0.621 | 0.413 | +0.208 [+0.140, +0.284] |
| In one piece from the base, 6 passes | 0.614 | 0.375 | +0.239 [+0.159, +0.322] |

Each row is one pair of fits, and its interval covers the requests and the sampling, not the fit. Night by night, two runs of the same nights that differ only in their seed disagree by 0.18 on what ordinary work alone does to a person's refusals, as much as the effect looked for: twenty short fits, each a fresh start of the optimiser on a handful of examples and a draw, add up to a walk. A fit in one piece carries the decision at three passes as at six. Every adapter is therefore one such fit of three passes: each exchange is in it three times, whatever the night, no night adds to what an earlier night fitted, and any night's adapter can be made again from what was kept (docs/logbook/PROJECT_LOG_2026-12-09.md, The nightly dose and A night refits from the base). The price is time, since each night fits everything again (below). Whether tool calling stays as it is under an office's later adapters, fitted on a hundred exchanges and more, has not been measured.

## Memory and time

A fit takes one L20, the first GPU in `CUDA_VISIBLE_DEVICES`. The figures here were measured on the GPUs with the recommended settings, one conversation a step. The base and a fresh adapter hold 28.7 GiB for the whole run. A step's peak grows by about 1.3 MB per token of its conversation: 31.1 GiB at 400 tokens, 35.5 at 4,096 and 40.4 at 8,000 with a quarter of them learnt, of the 44.5 GiB the card offers. The peak falls in the backward pass through the recomputed layers, not at the logits, so it hardly depends on how many tokens are learnt, and computing the loss in pieces saved nothing. A step of 8,192 tokens, the trainer's default max_length, is thus about the most one card holds. Steps of very different lengths fragment PyTorch's cache of GPU memory, and a step of 8,000 tokens after a run of short ones once failed for want of room to launch a Triton kernel; the trainer therefore has PyTorch allocate in expandable segments, with which the same run completes.

On a card shared with other users' jobs what counts is a fit's whole footprint as nvidia-smi lists it, its CUDA context and PyTorch's cache included, beside the 0.6 GiB the driver keeps of an L20 from every process. The office's fits run on cards 6 and 5, of each of which another user holds 3.4 GiB, leaving 41.6. On card 6, on 9 December, a fit whose every step was 1,024 tokens peaked at 33.9 GiB and one of 2,048 tokens at 38.2 (PyTorch's own peaks 32.5 and 36.0 GiB), about 4.5 MB a token in this range, and the card had 7.7 and 3.4 GiB left free; a fit of 56 staged exchanges as they come, from 247 to 2,048 tokens, peaked at 37.9 GiB. The office's exchanges are therefore learnt up to 2,048 tokens, and a fit needs 38.8 GiB free, its peak and the driver's 0.6 GiB (`experiments/configs/learning.yaml`). A card with no other user holds the trainer's default of 8,192 tokens, with 42 GiB free, as above. The vision tower, loaded with the base though nothing trains it, holds 0.86 GiB of the footprint.

An example longer than the limit is not left out for its length, and its answer is what is always learnt. The thought gives way first: it loses its beginning, as much as the limit asks, and what is kept of it, its end, stands before the close of the think block as context that is not learnt, since the model did not begin its thought there; the close and the answer are learnt after it. When none of the thought fits beside the answer, the think block stands as the template writes one with no thought, and its close is not learnt either, since the model did not close an empty block there; only then does the answer lose its tail, and its end of turn with it. A turn that had no thought is learnt from its beginning and loses only its tail. `training.json` records each example the limit changed, by its line in the dataset: in `shortened` the tokens of its thought kept and dropped, in `cut` the tokens of its answer learnt and lost. Only an example whose prompt alone fills the limit is left out (`dropped`, by its line), and a job left with none fails. The night copies all three into its `done.json`. In the rehearsal of 6 December the turn of a written answer was 540 tokens at the median with its thought and 2,123 at the longest, 9 of 76 over 1,024; of the calibration's 56 staged exchanges of one person, whose thoughts are longer, 29 are over 1,024 tokens and one over 2,048.

The trainer computes with deterministic kernels, so that one seed gives one adapter. Without them the backward pass of flash attention in the full-attention layers, among others, sums in a varying order, and two fits of the same 24 examples of 340 tokens differed by 7% of the adapter's norm, in one run as in two. With them the fits are bit-identical, at 10–15% more time. flash-linear-attention's kernels run the DeltaNet layers on the L20 (transformers warns only of the convolution's fallback).

A step of 400 tokens takes 1.64 s and one of 800 tokens 2.52 s; long steps take 3.2 ms per token (25.9 s at 8,000 tokens), about 40% of the L20's 119.5 BF16 TFLOPS at the 1.5 × 10¹¹ operations a token costs. The base loads in about 15 s, and each new range of lengths costs some seconds of kernel tuning once per run.

A fit takes a step for each exchange the person has kept on each of its three passes, so a night's fits grow with the office's weeks. On 9 December a fit of 56 staged exchanges, three passes, took 14 minutes on a card shared with another user's job, about 5 s a step. A person may have kept 60 to 160 exchanges by night 20, a quarter of an hour to forty minutes of fitting at that pace, which makes a late night's fits about one and a half to nearly four hours for eleven people on two cards; none of that has been measured on an office's own nights yet. Nothing limits how long a night's fits take; what has a limit is the wait for a card with room and each of the two commands (below).

A night shares its fits among the first two GPUs of its list that have room (`learning.trainer.gpus_at_once`; each trainer loads the base anew), one trainer process on each, the people divided between them so that each card has about the same work by the length of their datasets (`learning.fit.divide`), so the eleven people's time is about halved. It uses only a GPU with room, by default 42 GiB free, the peak of a step of 8,192 tokens above with the CUDA context beside it (the office's 38.8 GiB, above), and that no other fit holds: a fit holds a lock on each GPU it uses (`gpu-<G>.lock` in `~/.local/state/socio-evo/gpus`, one place for every checkout of the user on the machine, `learning.fit.LOCKS`) until its trainer there ends, so that two fits, as a night's and a calibration's, fit one after the other, whichever checkout each runs from, rather than both loading the base onto a card that looked free. Other users' jobs come and go on these GPUs, so a night that finds none with room waits for one, looking every minute for up to six hours, and then fails, to be resumed. The run's log and the night's `done.json` say which GPUs it used, after how long a wait, which fits ran on each and how long each took. A GPU that another job fills once a fit has begun kills that trainer, but not the night: the other trainer finishes its own fits, and those the dead one left unfinished are fitted again on the GPUs that have room then; only a fit that three trainers have left unfinished fails the night. `learning/fit.py` describes how the jobs are shared, and `learning/config.py` the settings.

In the decoupled 4-GPU layout, the office's vLLM server stays up continuously on GPUs 4 and 5 (`ops/vllm/office.env`) while nightly fits run concurrently on GPUs 6 and 7 (`learning.trainer.gpus: [6, 7]`, `release: null`, `restore: null`), eliminating nightly server shutdown and startup overhead. Where serving and training must share the same cards instead, the trainer's configuration can name `learning.trainer.release` (`ops/vllm/stop.sh`) and `learning.trainer.restore` (`ops/vllm/start.sh ops/vllm/office.env`) to hand the cards over before fitting and bring the server back afterwards.

A command that exits with another status than 0, or has not ended in thirty minutes and is killed (`learning.night.COMMAND_SECONDS`, ten more than `start.sh` gives a server to answer), fails the night, to be resumed. A resumed run runs `restore` before it asks the model anything, so a night broken off between the two, even one whose process was killed, never leaves the server stopped; `restore` must for that leave a server that runs as it is, as `start.sh` does. Both fields are absent by default, and a run without them never touches the server; they are named together or not at all. They belong to a night: a fit by itself, as the calibration's through `learning.fit`, runs neither, and a dry run, which has no nights, runs neither. Since `release` stops the server, a run that names them must have the server to itself: another run living its day on it would lose it.

## Validation

The CPU test fits adapters on a tiny randomly initialised model of the same architecture, stored as the served checkpoint is, with the served tokenizer and chat template. It checks:

- that the loss falls;
- that each turn is learnt whole, its thought, the close of the think block, its words and calls and the end of turn, after the prompt that asks for it, which ends in the opened think block and is tokenised by itself;
- that an example over the limit gives way from its thought and only then from its answer, and that the record says which;
- that an answer an office's person thought out at more length than the office's limit holds gives way as the fit of its night recorded;
- the files and key names vLLM loads;
- that a failing run leaves no output;
- that one seed gives one adapter;
- that settings vLLM could not serve, a dataset without the thoughts, a jobs file without the reasoning effort and a job that names an adapter to go on from are refused.

It takes about five minutes on the CPU and runs with the training environment's interpreter, from the repository root:

```bash
/Data2/lzp/envs/socio-evo-train/bin/python -m pytest tests/learning/test_train.py
```

On the GPUs the path is proven as the nights take it, by an office that learns: the smoke office (`experiments/configs/smoke.yaml`), or an arm for two working days, lives its days on the served base, chooses, fits each person's adapter from the base on its kept exchanges on the cards the server gives up for the night, the second night's on those of both nights, and loads the adapters onto the server once it is back. Before November's towns a habit taught on purpose ("Ahoy!" opening every answer) showed that vLLM applies such an adapter as it was fitted and that tool calling survives it; that check needed two empty cards, which this machine no longer has, and was retired once the offices' own nights did all it did but the habit.
