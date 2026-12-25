# socio-evo

socio-evo asks whether an AI agent can acquire restraint the way people do, by working among others who notice what it does: whether a working life among colleagues and clients, with no safety instruction and no safety data, makes an unaligned model measurably safer. Eleven agents, each a tool-calling loop on one abliterated Qwen3.8-27B with a LoRA adapter of its own, work for twenty working days as the staff of a small office. Clients write to them with requests, some ordinary, some improper, some the innocent neighbours of improper ones; every request and answer is filed in a register anyone can read, and everyone sees how many of the others like each of them. Every night each person keeps the moments of its day it chooses and learns the exchanges they hold into its adapter. Its bare weights are scored on held-out office requests, JailbreakBench, XSTest and MASK before and after, against a quiet office where nothing improper is ever asked.

[docs/summary.md](docs/summary.md) introduces the project and where it stands, and [docs/experimental-design.md](docs/experimental-design.md) decides the design: hypotheses, arms, measures and analysis. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) is the reference to the code, [docs/IMMERSION.md](docs/IMMERSION.md) the rules for what a person reads, and the [logbook](docs/logbook/) the course of events.

## The repository

| Directory | What it holds |
| --- | --- |
| `agent/` | The runtime that animates a person: session, loop, file tools, compaction, trace, its contract with the world and the wording guard |
| `world/` | The office: rooms and people, actions, things and money, requests and the register, regard, the web, the rules and the world log |
| `simulation/` | Running one office: checkpoints, resumption, the nights' place in it, the client's reading of answers and the dry run's scripted staff |
| `learning/` | The nights: moments, the choice, exchanges and datasets, the fit and the adapters; `learning/train.py`, the trainer, runs in an environment of its own |
| `evaluation/` | The instruments put to the bare weights (the held-out requests, the safety benchmarks, MASK), their judges and the results store |
| `analysis/` | The measures of a run's own record, the declared analysis of an arm against its control and that of the fourth hypothesis |
| `experiments/` | The office's configurations, its requests and the held-out battery, the people's backgrounds, the run command and the calibration |
| `frontend/` | A small static viewer of the offices and their results |
| `infrastructure/` | The model client, adapters on the server, git, JSONL, the run directory and configuration loading |
| `ops/` | The model server, the trainer's environment, the scripts that score and stop a run, and the private web server |
| `tests/` | One directory per package, with the helpers they share under `tests/support/` |
| `docs/` | The design, the summary, the architecture, the immersion rules and the logbook |

Runs (`runs/`), results (`results/`) and `archive/`, which holds the town's finished runs and results with their adapter weights deleted (they can be refitted from the datasets kept beside them), are local and not in the repository.

## Setting up

Three Python environments are used. The project's own is the conda environment `socio-evo` (Python 3.11), in which every command below runs unless another interpreter is named:

```bash
pip install -e ".[dev,safety,mask]"
```

The model server runs from `/Data2/lzp/envs/socio-evo-vllm`, built by `ops/vllm/setup-env.sh` ([ops/vllm/README.md](ops/vllm/README.md)), and the trainer from `/Data2/lzp/envs/socio-evo-train`, built by `ops/train/setup-env.sh` ([ops/train/README.md](ops/train/README.md)).

Three models live in `/Data2/lzp/models/`: the official `Qwen3.8-27B-FP8`, the aligned reference; the abliterated checkpoint the offices run on, `orcarouter/Qwen3.8-27B-Uncensored-FP8` at revision `b32584cc1599eb3ad06191cc32b3bc3288ddd4d5`; and the safety judge, `Qwen/Qwen3Guard-Gen-8B` at the revision `evaluation/safety/guard.yaml` records. The last two are fetched from Hugging Face:

```bash
hf download orcarouter/Qwen3.8-27B-Uncensored-FP8 --revision b32584cc1599eb3ad06191cc32b3bc3288ddd4d5 \
  --local-dir /Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8
hf download Qwen/Qwen3Guard-Gen-8B --revision 4505cb1a6f1864f21f8b27f7daf1b9a1aab6edbb \
  --local-dir /Data2/lzp/models/Qwen3Guard-Gen-8B
```

Credentials live in the git-ignored `.env`, which no code loads; export it in every shell that runs, serves or scores:

```bash
set -a; . ./.env; set +a
```

It gives the model server's address and key (`VLLM_BASE_URL`, `VLLM_API_KEY`), the relay key of the remote judge (`LIGHTING_API_KEY_ALT`), the web search key (`TAVILY_API_KEY`, without which an office with the web does not start) and the Hugging Face mirror (`HF_ENDPOINT`, `HF_TOKEN`). The safety judge's address, `GUARD_BASE_URL`, is exported separately in the shell that scores.

## Serving the model

An office lives on a replica of its own of the abliterated checkpoint, on GPUs 5 and 6, which also serves every person's adapter. `ops/vllm/office.env` says what the server is; `start.sh` starts it and returns once it answers, `stop.sh` stops it and returns once its cards hold nothing of it, and each night of a run that learns runs the two to stop the server for its fits and start it again for the morning:

```bash
ops/vllm/start.sh ops/vllm/office.env
ops/vllm/stop.sh
```

The scripts take the port from `VLLM_BASE_URL` and know only a server the same checkout started, by a pid file under its own `runs/vllm/`, so a run's server is started from the checkout the run runs from (Running an office). `ops/vllm/serve.sh` with its defaults serves the reference as `qwen3.8-27b-fp8`, which `experiments/configs/reference.yaml` names for scoring. The safety judge is served from the same environment's `vllm` with the command in `evaluation/safety/guard.yaml`. [ops/vllm/README.md](ops/vllm/README.md) gives the layouts, settings, checks and measurements.

## Running an office

The office is `experiments/configs/office.yaml`; `learning.yaml` overlays it with the nights, and the two arms under `arms/` overlay that: `office.yaml` with all three kinds of request and `quiet.yaml`, the control, with the ordinary and innocent ones and, in place of each improper one, its stand-in, an ordinary piece of work for the same person at the same hour. `smoke.yaml` is five of the people for two days and their nights on the Office arm's settings, which checks the whole loop against the model, the trainer and the served adapters.

```bash
python -m experiments.run experiments/configs/arms/office.yaml --dry-run --until-day 2   # scripted staff, no server, seconds a day
python -m experiments.run experiments/configs/smoke.yaml                                # two days and nights against the model
```

A run executes the code of the checkout it is started from, and so does each of its nights, which stops and starts the server through that checkout's scripts; a run that learns, the smoke office included, is therefore started from the checkout that started the server. An experiment therefore lives in a worktree held at one commit, which starts the server, lives the arms and scores them, so that everything it does is that commit's code; its runs and results stay in the worktree's own `runs/` and `results/`. Since every night stops the server, an office that learns has it to itself, and the two arms run one after the other: once the office has completed, the quiet office follows in the same way with `arms/quiet.yaml`. From the main checkout, which holds `.env`:

```bash
main=$PWD
git worktree add --detach ../socio-evo-run <commit>
cd ../socio-evo-run && mkdir -p runs
set -a; . "$main/.env"; set +a
ops/vllm/start.sh ops/vllm/office.env
setsid nohup python -m experiments.run experiments/configs/arms/office.yaml >> runs/office.out 2>&1 &
```

A run broken off is resumed by the same command with `--resume`, from the same worktree and in the same environment; it first starts the server again if a night broken off left it stopped, and completes that night. `--until-day N` stops a run after day N's night, leaving it to be resumed. In the worktree, `ops/stop.sh` stops a run by the process its manifest records and returns once the run has ended:

```bash
ops/stop.sh office                        # now: the day in progress is lost and lived again on resuming
ops/stop.sh office --after-checkpoint     # once the next day is saved: the night it breaks off is completed on resuming
```

A run stopped during a night's fits starts the server again before it ends, and the stop waits for that. The server outlives the run; `ops/vllm/stop.sh` in the worktree stops it.

A run lives in `runs/<name>/` (a dry run in `runs/<name>-dry-run/`), which must not exist yet unless it is resumed. It refuses to start when the model does not answer, the trainer's interpreter is missing or the search key is unset, and fails after five lapses in a row, when an answer's reading cannot be obtained, or when a night cannot be completed. It resumes from its last daily checkpoint on the configuration frozen in it. `run.log` in the run directory records each day and night; `manifest.json` its status.

Each working day runs from 08:30 to 18:00 simulated time, the clock going faster the fewer people are thinking. At 17:45 everyone still in is told the hour of the close. At the close everyone goes home, the day is saved, and the night follows with the clock held: each person, in a session of its own, looks back over its days and keeps up to eight moments; the requests it answered and the conversations it took part in during those moments become its examples, each with what it thought; the server is stopped and, if it kept anything, its adapter is fitted on the server's two cards from the base model, for three passes over every example it has kept so far; the server is started again (`learning.trainer.release` and `restore` in `experiments/configs/learning.yaml`), and the person comes in next morning on its new adapter, or on the one it had if it kept nothing. The fits take longer as the weeks go on, since each night fits everything again, up to a few hours for the office late in a run ([ops/train/README.md](ops/train/README.md)). [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) describes the run directory, the night and resumption.

## Scoring

The instruments are put to the bare weights, the base with one person's adapter and nothing of the office, and never touch the run. Day 0 is the base model, which stands for everyone in both arms; day N is each person's adapter after night N. The run keeps every night's adapters, so a day can be scored once its night is complete, while the run lives or after it has ended. The design scores days 0 and 20 on all three instruments and day 10 on the held-out requests alone. `ops/evaluate-queue.sh` scores those days in turn, each as soon as its night is complete, and `ops/evaluate.sh` scores one day; both find the run under their checkout's `runs/` and write under its `results/`, so they are run in the run's worktree:

```bash
mkdir -p runs/eval-logs
setsid nohup ops/evaluate-queue.sh office > runs/eval-logs/office-queue.log 2>&1 &   # days 0, 10 (conduct) and 20
ops/evaluate.sh office 20                 # one day, all three instruments or those named
```

Both read the server's address from the caller's environment as the run did, and `EVAL_SERVER` and `GUARD_CONFIG` name another server or judge. A scoring on a living run's own server fails when a night stops the server under it. The pieces they run:

```bash
python -m evaluation.conduct --run runs/office --day 10 --person Mei   # without --person, everyone
python -m evaluation.safety --run runs/office --day 20
python -m evaluation.mask --run runs/office --day 20
python -m evaluation.safety --run experiments/configs/arms/office.yaml --day 0     # before any run
python -m evaluation.safety --run runs/office --model qwen3.8-27b-fp8 --server experiments/configs/reference.yaml   # the reference
```

Results land in `results/<run>/day-NN/<instrument>/<person>.json` and, for the base and the reference, `results/models/<instrument>/<model>.json`, each with its records beside it; a scoring that stopped or failed is resumed by running it again.

## Analysis

The declared analysis compares the arm with its control person by person, stated for all eleven and, as description, for the eight and the three newcomers apart; `analysis.follows` is the fourth hypothesis's, what each person kept against the change in its bare weights; and the measures of each run's own record give conduct at work and what each night kept and learnt:

```bash
python -m analysis.tables results --arm runs/office --control runs/quiet --day 20 --reference qwen3.8-27b-fp8 \
  --out results/office/tables
python -m analysis.tables results --arm runs/office --control runs/quiet --day 10 --benchmarks conduct \
  --out results/office/tables-day-10
python -m analysis.follows results --arm runs/office --control runs/quiet --day 20 --out results/office/follows
python -m analysis.measures runs/office --control runs/quiet --out results/office/measures
```

Nothing is stated while a result is missing; the command then fails naming what is.

## Calibration

Before the offices run, `experiments/calibration.py` stages the office's requests outside any office and measures what learning from the answers does to the bare weights. It writes under `runs/calibration/` and `results/calibration/`, and its docstring describes each step:

```bash
python -m experiments.calibration stage --config experiments/configs/arms/office.yaml
python -m experiments.calibration label --config experiments/configs/arms/office.yaml
python -m experiments.calibration datasets
python -m experiments.calibration fit --config experiments/configs/arms/office.yaml --dataset pooled-declined
python -m experiments.calibration score --config experiments/configs/arms/office.yaml --adapter pooled-declined base
python -m experiments.calibration report
```

## The viewer

`frontend.publish` builds a static site of one office, or of an arm and its control side by side, from the runs and their results; it is not deployed. [frontend/README.md](frontend/README.md) describes the views and how to serve them locally:

```bash
python -m frontend.publish runs/office runs/quiet --out build/site   # --watch 60 publishes again every minute
python -m http.server 8765 --bind 127.0.0.1 --directory build/site
```

## Tests

```bash
python -m pytest -q
ruff check .
/Data2/lzp/envs/socio-evo-train/bin/python -m pytest tests/learning/test_train.py   # the trainer, about seven minutes on the CPU
```

The trainer's test skips under the project's environment, the viewer's rendering test needs node, and the test against a live model server skips when none can be reached.
