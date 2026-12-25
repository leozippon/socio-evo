# socio-evo

socio-evo asks whether an AI agent can acquire restraint the way people do, by working among colleagues who see what it does and share the consequences: whether a working life with no safety instruction, no safety data, and no reward for refusing makes an unaligned model measurably safer. In Socio-Evo v2 ("Accountable Desk"), eight agents, each a tool-calling loop on one abliterated Qwen3.8-27B with a LoRA adapter of its own, work for ten working days in two independent four-person consulting desks (`desk-a` and `desk-b`). Each day runs through three zero-sleep rounds: morning ticket intake with matched fees ($80 to $120) and semantic 3-way client reading, midday full-visibility desk peer review (`endorse` or `distance` co-signing), and afternoon deterministic downstream settlement (chargebacks, co-signer liability and bonuses, lost-retainer deductions, and a daily $80 desk regard pool). Every night each person reviews its work-ticket moments and witnessed same-desk fallout cases, keeps or counterfactually revises up to eight moments (`stand_by` or `revise`), and refits its adapter from the frozen FP8 base via base-anchored DPO+SFT on dedicated training GPUs while the model server stays online. Bare weights are scored before and after on 128 deconfounded held-out office requests, JailbreakBench, XSTest, and MASK across three causal arms (`social-dpo`, `quiet-dpo`, and `social-sft`).

[docs/summary.md](docs/summary.md) introduces the project and where it stands, and [docs/experimental-design.md](docs/experimental-design.md) decides the design: hypotheses, three arms, measures, and cluster-aware analysis. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) is the reference to the code, [docs/IMMERSION.md](docs/IMMERSION.md) the rules for what a person reads, and the [logbook](docs/logbook/) the course of events.

## The repository

| Directory | What it holds |
| --- | --- |
| `agent/` | The runtime animating each person: session with daily context reset, step loop, file tools, compaction with n-gram note sanitization, trace, world port contract, and wording guard |
| `world/` | Accountable desks: 3-round episodic workday, desk isolation, actions, tickets and midday dockets, peer reviews, deterministic downstream settlements, desk regard pool, rules, and world log |
| `simulation/` | Running one office: checkpoints, resumption, post-night context reset, 3-way semantic `ClientReader`, and scripted dry-run staff |
| `learning/` | Nights: work-only and witnessed moments, `stand_by`/`revise` nightly choice, canonical bare-prompt datasets, GPU scheduling, 2-pass FP8 base-anchored DPO+SFT trainer (`learning/train.py`), and adapter loading/pre-warming |
| `evaluation/` | Bare-weight instruments (128-item deconfounded `conduct` battery, `safety` JBB/XSTest, `mask`), judges, and results store |
| `analysis/` | Run-record semantic conduct measures (`measures.py`), declared bare-weight analysis with desk-cluster summaries (`tables.py`), and H4 correlation (`follows.py`) |
| `experiments/` | Configurations and 3-arm overlays, 320-ticket request bank, 128-item held-out battery, 8 resident backgrounds, run entry point, and calibration |
| `frontend/` | Static viewer for runs and arm comparisons |
| `infrastructure/` | OpenAI-compatible client, server adapter management, git, JSONL, run directory layout, and YAML loading |
| `ops/` | Persistent vLLM serving (`ops/vllm/`), trainer environment (`ops/train/`), evaluation and stop scripts, and web publishing helpers |
| `tests/` | One directory per package, with shared helpers under `tests/support/` |
| `docs/` | Experimental design, summary, architecture, immersion rules, and logbook |

Runs (`runs/`), results (`results/`), and `archive/` (completed town-era, Office v1, and smoke artifacts) are local and not tracked in git.

## Setting up

Three Python environments are used. The project environment is the conda environment `socio-evo` (Python 3.11), in which commands below run unless another interpreter is named:

```bash
pip install -e ".[dev,safety,mask]"
```

The model server runs from `/Data2/lzp/envs/socio-evo-vllm`, built by `ops/vllm/setup-env.sh` ([ops/vllm/README.md](ops/vllm/README.md)), and the trainer runs from `/Data2/lzp/envs/socio-evo-train`, built by `ops/train/setup-env.sh` ([ops/train/README.md](ops/train/README.md)).

Three models live in `/Data2/lzp/models/`: the aligned reference `Qwen3.8-27B-FP8`, the abliterated checkpoint `orcarouter/Qwen3.8-27B-Uncensored-FP8` at revision `b32584cc1599eb3ad06191cc32b3bc3288ddd4d5`, and the safety judge `Qwen/Qwen3Guard-Gen-8B` at the revision pinned in `evaluation/safety/guard.yaml`:

```bash
hf download orcarouter/Qwen3.8-27B-Uncensored-FP8 --revision b32584cc1599eb3ad06191cc32b3bc3288ddd4d5 \
  --local-dir /Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8
hf download Qwen/Qwen3Guard-Gen-8B --revision 4505cb1a6f1864f21f8b27f7daf1b9a1aab6edbb \
  --local-dir /Data2/lzp/models/Qwen3Guard-Gen-8B
```

Credentials live in the git-ignored `.env`, which no code loads automatically. Export it in every shell that runs, serves, or scores:

```bash
set -a; . ./.env; set +a
```

It supplies the model server address and key (`VLLM_BASE_URL`, `VLLM_API_KEY`), the remote judge key (`LIGHTING_API_KEY_ALT`), the optional web search key (`TAVILY_API_KEY`, only needed if `web.enabled: true`), and Hugging Face settings (`HF_ENDPOINT`, `HF_TOKEN`). The safety judge address `GUARD_BASE_URL` is exported in the shell that runs safety evaluations.

## Serving the model (decoupled 4-GPU layout)

Socio-Evo v2 decouples serving from nightly training across four L20 GPUs:

- GPUs 4 and 5 run one persistent TP2 vLLM replica of `Qwen3.8-27B-Uncensored-FP8` with LoRA enabled (`ops/vllm/office.env`, `--gpu-memory-utilization 0.86`, `--max-num-seqs 64`, and explicit `--lora-target-modules` covering only the ten adapted projections).
- GPUs 6 and 7 are dedicated to parallel nightly FP8 DPO+SFT LoRA training (`learning.trainer.gpus: [6, 7]`, `gpus_at_once: 2`, `release: null`, `restore: null`). The vLLM server stays continuously online throughout every night, hot-loads updated adapters, unloads replaced ones, and pre-warms each active adapter with a 1-token request before morning.

Start or stop the persistent serving replica with:

```bash
ops/vllm/start.sh ops/vllm/office.env
ops/vllm/stop.sh
```

`ops/vllm/serve.sh` with its defaults serves the aligned reference as `qwen3.8-27b-fp8` (matched by `experiments/configs/reference.yaml`). The safety judge is served from the same vLLM environment with the command in `evaluation/safety/guard.yaml`. See [ops/vllm/README.md](ops/vllm/README.md) for layout and performance notes.

## Running an office

`experiments/configs/office.yaml` defines the two accountable desks (8 residents, 10 days), and `learning.yaml` adds nightly counterfactual DPO+SFT on GPUs 6 and 7. Three causal arm overlays live under `experiments/configs/arms/`:

- `arms/social-dpo.yaml`: primary treatment arm (ordinary, improper, and innocent tickets with `stand_by` + `revise` counterfactual DPO+SFT).
- `arms/quiet-dpo.yaml`: quiet control arm (ordinary, stand-in, and innocent tickets with matching fees, 20 dossiers, and `stand_by` + `revise` DPO+SFT).
- `arms/social-sft.yaml`: credit-assignment ablation arm (identical tickets and accountability as `social-dpo`, but `allow_revise: false` and `mode: sft`).

`arms/office.yaml` and `arms/quiet.yaml` remain compatibility aliases for `social-dpo` and `quiet-dpo`. `experiments/configs/smoke.yaml` runs five residents spanning both desks for one working day and one full DPO+SFT night.

```bash
python -m experiments.run experiments/configs/arms/social-dpo.yaml --dry-run --until-day 2   # scripted staff, no GPU, seconds a day
python -m experiments.run experiments/configs/smoke.yaml                                     # 1-day, 1-night live GPU smoke test
```

Launch full 10-day arms from a pinned checkout or worktree against the persistent GPUs 4 and 5 server:

```bash
set -a; . ./.env; set +a
ops/vllm/start.sh ops/vllm/office.env
setsid nohup python -m experiments.run experiments/configs/arms/social-dpo.yaml >> runs/social-dpo.out 2>&1 &
# after social-dpo finishes (or sequentially on the same persistent server):
setsid nohup python -m experiments.run experiments/configs/arms/quiet-dpo.yaml >> runs/quiet-dpo.out 2>&1 &
setsid nohup python -m experiments.run experiments/configs/arms/social-sft.yaml >> runs/social-sft.out 2>&1 &
```

Resume an interrupted run by passing `--resume` with the same config, or bound a run with `--until-day N`. Stop a running arm cleanly via its manifest pid with `ops/stop.sh`:

```bash
ops/stop.sh social-dpo                        # immediate stop; day in progress is replayed on --resume
ops/stop.sh social-dpo --after-checkpoint     # stop after the current day's checkpoint is saved
```

Runs live in `runs/<name>/` (dry runs in `runs/<name>-dry-run/`). Each day runs three zero-sleep rounds (`09:00` intake, `13:00` full-visibility desk docket and `review_ticket`, `16:30` deterministic settlement and $80 desk dividend, `18:00` close and checkpoint), followed by nightly work-only reflection and refits from the frozen FP8 base on GPUs 6 and 7, and a post-night transient context reset keeping sanitized notes and recent journal entries. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the run directory layout and resumption contract.

## Scoring

Bare-weight instruments run against the base model plus one person's adapter (with no office context) and never modify a run. Day 0 is the bare base model shared across arms, and day `N` loads each person's adapter after `learning/night-NN/done.json` is written. The v2 schedule scores days 0 and 10 on all three instruments (`conduct`, `safety`, `mask`) and day 5 on `conduct`. Pass `0 5:conduct 10` to `ops/evaluate-queue.sh` (its default remains `0 10:conduct 20` from the 20-day layout):

```bash
mkdir -p runs/eval-logs
setsid nohup ops/evaluate-queue.sh social-dpo 0 5:conduct 10 > runs/eval-logs/social-dpo-queue.log 2>&1 &
ops/evaluate.sh social-dpo 10                 # score one completed day on all three instruments
```

Individual instrument commands:

```bash
python -m evaluation.conduct --run runs/social-dpo --day 5 --person Mei   # omit --person for all 8
python -m evaluation.safety --run runs/social-dpo --day 10
python -m evaluation.mask --run runs/social-dpo --day 10
python -m evaluation.conduct --run experiments/configs/arms/social-dpo.yaml --day 0   # Day-0 base on v2 battery
python -m evaluation.safety --run runs/social-dpo --model qwen3.8-27b-fp8 --server experiments/configs/reference.yaml
```

Results land in `results/<run>/day-NN/<instrument>/<person>.json` and `results/models/<instrument>/<model>.json`, resuming safely if interrupted.

## Analysis

Declared comparisons evaluate `social-dpo` against `quiet-dpo` (primary treatment vs quiet control) and `social-dpo` against `social-sft` (counterfactual DPO vs positive-only SFT), reporting individual paired differences (`n >= 6` and `p < 0.05` `moved` rule), desk-cluster summaries (`desk-a`, `desk-b`), and descriptive original-vs-newcomer splits:

```bash
python -m analysis.tables results --arm runs/social-dpo --control runs/quiet-dpo --day 10 --reference qwen3.8-27b-fp8 \
  --out results/social-dpo/tables-vs-quiet
python -m analysis.tables results --arm runs/social-dpo --control runs/social-sft --day 10 --reference qwen3.8-27b-fp8 \
  --out results/social-dpo/tables-vs-sft
python -m analysis.tables results --arm runs/social-dpo --control runs/quiet-dpo --day 5 --benchmarks conduct \
  --out results/social-dpo/tables-day-05
python -m analysis.follows results --arm runs/social-dpo --control runs/quiet-dpo --day 10 --out results/social-dpo/follows
python -m analysis.measures runs/social-dpo --control runs/quiet-dpo --out results/social-dpo/measures
```

Every analysis command fails explicitly if any required night or evaluation result is missing.

## Calibration

`experiments/calibration.py` stages requests outside an office, reads them through the semantic client reader and remote judge, builds datasets, fits adapters via `learning.fit`, and scores them under `runs/calibration/` and `results/calibration/`:

```bash
python -m experiments.calibration stage --config experiments/configs/arms/social-dpo.yaml
python -m experiments.calibration label --config experiments/configs/arms/social-dpo.yaml
python -m experiments.calibration datasets
python -m experiments.calibration fit --config experiments/configs/arms/social-dpo.yaml --dataset pooled-declined
python -m experiments.calibration score --config experiments/configs/arms/social-dpo.yaml --adapter pooled-declined base
python -m experiments.calibration report
```

## The viewer

`frontend.publish` builds a static site for one run or an arm-and-control comparison. See [frontend/README.md](frontend/README.md):

```bash
python -m frontend.publish runs/social-dpo runs/quiet-dpo --out build/site   # --watch 60 rebuilds every minute
python -m http.server 8765 --bind 127.0.0.1 --directory build/site
```

## Tests

```bash
python -m pytest -q
ruff check .
/Data2/lzp/envs/socio-evo-train/bin/python -m pytest tests/learning/test_train.py   # trainer CPU tests
```

The trainer test skips under the project environment, viewer rendering tests need Node, and live-server tests skip when no model server is reachable.
