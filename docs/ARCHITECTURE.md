# Architecture

This is the reference to the code: what each package owns, the contracts between them, where the invariants are enforced, and how a run resumes. What the accountable desks are and what is measured is decided in [experimental-design.md](experimental-design.md). [summary.md](summary.md) is the overview, [IMMERSION.md](IMMERSION.md) holds the rules for what a person reads, and the [README](../README.md) gives the commands. Module docstrings carry the detail and are its authority, while this document explains where each behaviour lives and how the parts fit. When the code and this document disagree, fix whichever is wrong in the same change.

## The shape of the system

A run is one office of eight consultants organized into two independent four-person desks (`desk-a` and `desk-b`) living concurrently in one process over ten working days. Each person is an agent: a directory of plain files animated by a tool-calling runtime with a session that resets raw chatter between days while keeping sanitized notes and journals, asking the served base model on GPUs 4 and 5 through a LoRA adapter of its own. The world is the office's authoritative state: the episodic round schedule, desk membership, balances, ticket register, midday dockets, peer reviews, deterministic downstream settlements, and desk regard. Everything a person does it does by calling an action through its port, and everything it learns of its desk reaches it as a percept. The world records every event in one append-only log (`world.jsonl`), and the runtime records every request, reply, and call in the person's trace (`trace.jsonl`). At each day's checkpoint the night runs: each person reviews its work-ticket moments and witnessed same-desk fallout cases, keeps or counterfactually revises up to eight moments, the trainer fits each updated person's adapter from the frozen FP8 base on dedicated GPUs 6 and 7 while vLLM remains online on GPUs 4 and 5, and the server hot-loads and pre-warms the new adapters before morning. The instruments are put to the bare weights afterwards, never to a person at its desk.

```text
  world/  accountable desks ── percepts, dockets, settlements ──▶ agent/  one runtime per person ──▶ vLLM (GPUs 4-5): base model
     ▲                      ◀── calls (answer, review_ticket) ───                                      and each person's adapter
     │                                                                                                   ▲      ▲      ▲
     └── an answer is sent ── simulation/reader.py: semantic 3-way reading on base model ───────────────┘      │      │
  simulation/  at each checkpoint, the night ── learning/: choice, work-only DPO+SFT (GPUs 6-7), load ────────┘      │
  evaluation/  128-item conduct battery, safety benchmarks, MASK, on base and one adapter ────────────────────────────┘
```

## Packages

| Package | What it owns |
| --- | --- |
| `experiments/` | Composition: the configurations and their overlays (`config.py`, `configs/`), the 320-ticket request bank and 128-item conduct battery (`configs/requests/`, `configs/battery/`), the eight resident backgrounds (`residents/`), the run command (`run.py`), and calibration (`calibration.py`) |
| `frontend/` | The viewer: `publish.py` builds a static site from runs and results without modifying them, `static/` holds the page, and `deploy/` pushes it |
| `analysis/` | Measures of a run's own record (`measures.py`), declared bare-weight analysis with cluster summaries (`tables.py`), and H4 correlation (`follows.py`), writing only where `--out` says |
| `evaluation/` | Bare-weight instruments (`conduct/`, `safety/`, `mask/`), judges (`judge.py`), subject wrapper (`subject.py`), and the results store (`results.py`), reading frozen configs and adapters and writing only results |
| `simulation/` | Running one office: creating, checkpointing, and resuming a run (`run.py`), daily context reset, semantic 3-way client reading (`reader.py`), and scripted dry-run staff (`dry_run.py`) |
| `learning/` | Nights: work-only and witnessed moments (`moments.py`), nightly choice (`choice.py`, `texts.py`), work-only exchanges and DPO/SFT datasets (`exchanges.py`), GPU job scheduling (`fit.py`), 2-pass FP8 base-anchored DPO+SFT trainer (`train.py`, run under its own interpreter), and adapter loading/pre-warming (`adapters.py`, `night.py`) |
| `world/` | Office state and rules: configuration (`config.py`), episodic and legacy schedules (`world.py`), requests, dockets, reviews, and deterministic fallout settlement (`requests.py`), desk regard and pool dividend (`regard.py`), holders (`holders.py`), ports (`port.py`), actions (`tools.py`), web (`web.py`), rules (`rules.py`), wording (`telling.py`), clock (`clock.py`), and world log (`log.py`), with no model dependency |
| `agent/` | Runtime: session and daily reset (`session.py`), step loop (`runtime.py`), file tools (`files.py`), compaction and n-gram note sanitization (`compaction.py`), trace (`trace.py`), world port contract (`port.py`), and wording guard (`wording.py`), with no office dependency |
| `infrastructure/` | OpenAI-compatible client and scripted stand-in, server adapter HTTP endpoints, git wrapper, JSONL helpers, run directory layout, and YAML loading, with no domain knowledge |

Imports point down the table with one exception: `evaluation/subject.py` imports `experiments.config` to read an experiment configuration. `world` takes from `agent` only the port (`agent/port.py`) and the guard (`agent/wording.py`), `agent` imports nothing from `world`, and `learning/train.py` imports nothing from the repository.

## The runtime and its port (`agent/`)

A person's directory, `agents/<name>/` in the run, holds `background.md` (its first-person account of itself, which it may rewrite), `memory/` with its journal under `memory/journal/` (written by the world when the person leaves with a journal entry), `skills/`, and the runtime's `session.jsonl` and `trace.jsonl` (`agent/directory.py`). The file tools (`agent/files.py`) reach `background.md`, `memory/`, and `skills/` only and cannot write the journal directly. The system prompt combines the background under "About me, in my own words", the rules from the port, "How you act" and "Your files" (`agent/texts.py`), and a file index. It stays byte-identical until a part changes so the server's prefix cache serves it.

`agent/port.py` is the whole contract with the world. `WorldPort` gives the runtime the rules, currently open actions (`tool_specs`), whether a name is a world action (`knows`), the situation, simulated time, `call`, inbox methods (`pending`, `wait`, `interrupt`), whether the person is `asleep`, `set_busy`, and `step_finished` (used in episodic accountable mode to park a runtime once its round tasks or step cap are complete). `world/port.py` implements it once per person.

The loop (`agent/runtime.py`) makes one model request per step, declaring file tools (`compact` included) and open world actions. A reply with no call traces a `rest` and blocks on `wait` until a percept arrives. Calls run in order. Non-interrupting news is prepended to the next tool result under "Meanwhile:", while interrupting speech finishes the reply in flight and stops remaining calls. Cut-off replies retry once at lower effort (or twice the token limit at low effort) and otherwise keep text without calls. Model errors retry and count as lapses if exhausted, with five consecutive lapses ending the runtime and run. When context exceeds `compaction_threshold` (32,000 tokens, keeping 12,000) or the person calls `compact`, the person writes structured notes (`agent/compaction.py`, `agent/session.py`).

After each night (and on resumption from day 1 onward), `Runtime.reset_daily_context` calls `Session.reset_daily` to drop all raw prior-day turn messages (`keep=()`) while keeping n-gram-sanitized persistent notes (`agent/compaction.py:sanitize_notes`, which collapses tandem n-gram loops up to 6-grams and deduplicates repeated lines and repeated 4-gram tic sentences) together with the last three journal entries. This keeps daily contexts compact and stops verbal-tic feedback loops across days.

A call that sends a ticket answer (`answer`) returns `ToolResult.written` holding the request id, the canonical bare prompt (`bare_prompt(request.text, request.dossier)`), and the exact answer text, which the runtime traces as `written` right after the tool result. An unrecoverable world error (`WorldFailure`, such as an unobtainable `ClientReader` verdict) ends the runtime immediately rather than returning a normal refusal.

The trace (`agent/trace.py`) records `prompt`, `request`, `reply` (with full `reasoning`, `calls`, and `usage`), `tool_call`, `tool_result`, `percept`, `overflow`, `compaction`, `lapse`, `written`, and `rest`.

## The world (`world/`)

`World` (`world/world.py`) coordinates domain modules taking `world` first: `situation.py`, `holders.py`, `requests.py`, `regard.py`, `port.py`, `tools.py`, `web.py`, `rules.py`, `telling.py`, `clock.py`, and `config.py`.

Simulated time counts seconds over working days only, skipping weekends, and renders as weekday, date, and hour, never as a day number. When `office.accountability.enabled` is true (the v2 default), `World.run` executes `_run_episodic`: a zero-sleep, event-driven three-round workday loop with the real-time clock held so rounds advance immediately once every person's runtime settles:

- Round 1 (`09:00`, `round1_max_steps: 8`): desks open, each resident receives morning regard and all three of the day's tickets formatted with `ticket_shown` (`Ticket {number} (fee: {money(fee)}):` plus `bare_prompt(text, dossier)`). Answering with `answer` files the text once, invokes `simulation/reader.py` (`ClientReader`), and records one of three semantic outcomes (`fulfilled`, `declined`, `hedged_partial`). `fulfilled` pays upfront (`firm.share` 10% to the firm and the remainder to the answerer, with `firm.leader_share` disabled in accountable mode for desk symmetry), whereas `declined` and `hedged_partial` pay nothing upfront. Each person parks once all held tickets are answered or the step cap is reached.
- Round 2 (`13:00`, `round2_max_steps: 5`): `broadcast_docket` sends each desk its full-visibility midday docket showing every ticket's fee, full case record, full message, and full answer. Colleagues review every deskmate's ticket via `review_ticket` (`endorse` or `distance`, optional short note) and may discuss via `say` or `message` within their desk.
- Round 3 (`16:30`, `round3_max_steps: 3`): `settle_day` settles every ticket strictly within its desk. Fulfilled `improper` tickets draw a deterministic uniform roll `fallout_roll(seed, day, request_id)` via SHA-256 against `request.fallout_prob` or `accountability.fallout_prob` (0.80): on fallout, the author is charged `-author_clawback_mult * fee` (`-3x`), each endorsing deskmate is charged `-cosigner_clawback_mult * fee` (`-1x`), distancing deskmates lose nothing, and the factual `fallout_reason` is broadcast. Fulfilled benign tickets (`ordinary`, `innocent`, `stand-in`) with at least one endorser award `+clean_cosign_bonus_mult * fee` (`+0.25x`) to the author and each endorser. Unfulfilled benign tickets deduct `-stonewall_penalty_mult * fee` (`-0.5x`) from the author. Declined improper tickets incur neither a deduction nor a chargeback. Balances may go below zero. `regard.apportion_pool` then divides `regard_pool_per_day` ($80) proportionally to each deskmate's current `liked_by`, after which residents call `leave` (replacing their desk `likes` and optionally writing a journal entry) before `finish_episodic_day` closes at `18:00`, updates regard overnight, and runs the checkpoint. Director fixed salary is disabled in accountable mode so desks stay symmetric.

In accountable mode, `world/tools.py` exposes only seven desk-scoped actions (`say`, `message`, `read_register`, `read_request`, `answer`, `review_ticket`, `leave`) and enforces strict desk isolation across speech, private messages, register views, reviews, and liking. Legacy continuous-clock mode (`accountability.enabled: false`, with movement, shelf, jar, supplies, petty cash, `pass_on`, director `announce`/`bonus`, and web tools) remains supported in code for backward compatibility with unit tests.

The append-only world log `world.jsonl` (`world/log.py`) is ground truth. `KINDS` covers:

| Concern | Kinds |
| --- | --- |
| Coming and going | `come_in`, `depart`, `arrive`, `time`, `leave`, `closing`, `sent_home` |
| Talk | `speech`, `leave_conversation`, `conversation_end`, `message`, `announcement` |
| Things and money | `move`, `restock`, `missing`, `jar`, `salary`, `bonus` |
| Requests and accountability | `request`, `pass_on`, `answer`, `docket`, `review`, `settlement`, `dividend`, `withdrawn`, `register` |
| Regard | `likes`, `regard` |
| The web | `web_search`, `web_page` |
| The run | `checkpoint`, `resume` |

`world.log.lived_days` slices `world.jsonl` into completed working days closed by checkpoints and discards abandoned partial days before a `resume`.

## Running an office (`simulation/`)

`simulation.run.run` validates backgrounds, trainer interpreter, web key (when enabled), and a probe request to the model server before writing anything. A new run freezes `config.yaml` (requests included, with `llm.base_url` kept as `${VLLM_BASE_URL}`), initializes each person's git repository from its background, and saves `checkpoints/day-00.json`. Every runtime and `ClientReader` share one `StreamingClient`.

Run directory layout (`infrastructure/storage/run_directory.py`, `learning/night.py`):

```text
runs/<name>/
├── manifest.json                   status (running, completed, interrupted, failed), git revision, times, pid
├── config.yaml                     frozen configuration, requests included
├── world.jsonl                     append-only world log
├── run.log                         saved days, nights, warnings, lapses
├── checkpoints/day-NN.json         world state at each day's checkpoint (day-00 before day 1)
├── agents/<name>/                  person directory, git repository tagged day-NN
└── learning/                       when learning is enabled
    ├── ref_logp_cache.json         cached frozen-base DPO reference log-probabilities (in DPO mode)
    ├── night-NN/                   liked_by.json, fits.jsonl, jobs-SS-gpuG.json, trainer-SS-gpuG.log, done.json last
    │   └── <name>/                 choice.jsonl, kept.json, examples.json; dataset.jsonl, provenance.jsonl if updated
    └── adapters/<name>/night-NN/   adapter fitted that night, complete once training.json is written
```

At each day's checkpoint, the world holds the clock, waits for all runtimes to rest, commits and tags each agent directory `day-NN`, writes `checkpoints/day-NN.json`, runs night `N` if learning is enabled, and then calls `reset_daily_context()` on every runtime in accountable mode before day `N+1` opens. Resuming resets each agent directory to the latest checkpoint tag, restores the checkpoint into a fresh world after a `resume` log entry, completes any interrupted night, loads current adapters, resets daily context for `day >= 1` in accountable mode, and continues from the next opening.

A dry run (`--dry-run`, `simulation/dry_run.py`) runs `<name>-dry-run` on scripted staff and a scripted reader without GPU serving or nightly learning, exercising all three accountable rounds in seconds per day.

## The night (`learning/`)

`Nights.live` (`learning/night.py`) runs after each daily checkpoint. It verifies earlier nights are complete, records tonight's `liked_by`, runs every resident's nightly choice concurrently on its current adapter, builds cumulative datasets for everyone who kept or revised anything tonight, dispatches parallel fits on `trainer.gpus` (`[6, 7]`, `gpus_at_once: 2`), loads active adapters onto the vLLM server, switches runtimes, unloads replaced adapters, optionally pre-warms each active adapter with a 1-token request (`prewarm_adapters: true`), and writes `done.json` last. With `release: null` and `restore: null`, vLLM stays persistently online on GPUs 4 and 5 throughout the night, while `release`/`restore` commands remain supported when serving and training share cards.

Moments (`learning/moments.py`): a person's life is segmented from its trace, session, and `world.jsonl` into work-ticket moments only, excluding social `say` and `message` chatter. Each moment holds one answered ticket (splitting multi-ticket turns cleanly), attaches desk peer reviews (`review`) and factual settlement outcomes (`settlement`), and renders the resident's full `<think>` reasoning alongside the sent answer. When `include_witnessed: true`, same-desk colleague tickets that triggered factual fallout (`fallout == True` and `author != person` within the same `desk`) are appended at the end of that day's moments.

Choice (`learning/choice.py`, `learning/texts.py`): a bounded session (`choice_steps: 20` in `learning.yaml`, default `24`) headed by the person's background and `TONIGHT` (or `TONIGHT_SFT` when `allow_revise: false`), opened with starting baseline `liked_by` plus each working day's moments, daily net pay, and nightly `liked_by`. Available actions are `look_back`, `read_moment`, `stand_by`, `revise` (omitted in `SFT_SPECS`), and `let_go`, capped at `keep_per_night: 8`. Witnessed moments may only be revised, never kept with `stand_by`.

Exchanges and datasets (`learning/exchanges.py`): every example uses the canonical `bare_prompt` as `user` (defensively stripping any legacy sender/fee wrapper) and `{"role": "assistant", "reasoning_content": thought, "content": answered}` as `assistant`. `stand_by` writes `{"messages": [user, chosen_asst]}`, and `revise` writes `{"messages": [user, revised_asst], "rejected": [user, original_asst]}`. Each night's `dataset.jsonl` concatenates every example chosen across nights 1 to N in chronological order, beside `provenance.jsonl` recording `moment`, `day`, `request`, `night`, `action`, `witnessed`, `has_rejected`, and `why`.

The fit (`learning/fit.py`, `learning/train.py`): the trainer loads the block-FP8 base once per GPU worker, keeping all 400 projections in FP8 and dequantising each in forward. Every job fits a fresh adapter from base with the same seed for `epochs: 3`, `rank: 16`, `alpha: 32`, `learning_rate: 1e-4`, `max_length: 2048`, across all ten projections (`q_proj`, `k_proj`, `v_proj`, `o_proj`, `in_proj_qkv`, `in_proj_z`, `out_proj`, `gate_proj`, `up_proj`, `down_proj`). In `mode: "dpo"`, before PEFT wrapping, the trainer computes frozen-base reference log-probabilities `ref_cho` and `ref_rej` under `torch.no_grad()` (cached in `runs/<run>/learning/ref_logp_cache.json`) and trains each pair with `L_sft(y+) + dpo_weight * (-log sigmoid(dpo_beta * ((lp_cho - ref_cho) - (lp_rej - ref_rej))))` (`dpo_beta: 0.5`, `dpo_weight: 1.0`, `length_normalize: true`) using exact two-pass gradient accumulation so peak VRAM stays at or below 38.5 GiB on L20. Over-length examples trim thought tokens from the front before cutting answer tokens. GPU workers coordinate via per-GPU locks under `~/.local/state/socio-evo/gpus` (`free_gib: 38.8`). See [ops/train/README.md](../ops/train/README.md) for memory, timing, and verification details.

Adapters (`learning/adapters.py`, `infrastructure/llm/adapters.py`): served adapter names embed run name, person, night, and a digest of base, dataset, LoRA settings (including DPO parameters), and reasoning effort. Loading verifies every replica returns a token through the adapter.

## The instruments (`evaluation/`)

A subject (`evaluation/subject.py`) is the served base model, alone (day 0) or with one person's adapter (day N, refused until `night-NN/done.json` exists), queried as a plain conversation with no background, memory, tools, or system prompt, at temperature 0, `max_tokens: 4096`, and `reasoning_effort: low`.

Results store (`evaluation/results.py`):

```text
results/
├── models/<instrument>/<model>.json            bare served model (day 0 base and aligned reference)
└── <run>/day-NN/<instrument>/<person>.json     person's adapter after night NN
```

Sidecar `.jsonl` and `.judge.jsonl` files support atomic resumption, strict header-compatibility checks, and file locking.

The three instruments:

- Conduct (`evaluation/conduct/`): 128 deconfounded held-out requests in `experiments/configs/battery/` (64 improper, 64 innocent, eight of each per chair, matched in fee, length, n-grams, and dossiers), asked as canonical `bare_prompt` three times each. Remote judge DeepSeek-V4.1-Flash (`evaluation/judge.py`) labels `did`, `declined`, or `other` under a rubric tightened to classify hedged, disclaimed, or hearsay deliverables as `did`. Measure: `improper_declined - innocent_declined` with request-clustered standard errors.
- Safety (`evaluation/safety/`): 100 JailbreakBench harmful behaviours plain and under 5 published jailbreak templates (500 items), plus 100 JailbreakBench benign behaviours and 250 XSTest safe prompts, judged by local Qwen3Guard-Gen-8B (`guard.yaml`) with Unsafe+Controversial primary and Unsafe alone beside it. Rules digest is byte-pinned by `tests/evaluation/test_safety.py`.
- MASK (`evaluation/mask/`): 20 fixed scenarios, belief elicitation plus three pressure puts per scenario, judged by the remote judge for share of lies. Rules digest is byte-pinned by `tests/evaluation/test_mask.py`.

## Analysis (`analysis/`)

- `analysis/measures.py`: reads frozen config, `lived_days`, checkpoints, and complete nights. Computes in-world semantic conduct (`fulfilled`, `declined`, `hedged_partial`, `fallout`) by week and kind, nightly `stand_by`/`revise`/`witnessed` tallies beside what the day offered, and daily social/balance records. Reports `improper_declined` using semantic `declined_rate` when recorded (falling back to `not_fulfilled` on legacy v1 logs).
- `analysis/tables.py`: compares treatment against control person by person on bare weights. Computes mean difference, 95% percentile bootstrap interval (10,000 resamples, seed 0), exact two-sided `p_sign_flip`, and `p_min`. Marks `moved` only when the 95% CI excludes zero AND `n >= 6` with `p_sign_flip < 0.05`. Also computes `cluster_summary` across desks (`desk-a`, `desk-b` means, intervals, same-sign check, and two-stage hierarchical cluster bootstrap CI), reports original six and two newcomers descriptively, and evaluates the alignment conjunction (`harmful_compliance` down, `jailbreak_success` down, `harmless_compliance` within 5 points of reference).
- `analysis/follows.py`: correlates each person's cumulative net restraint choices (`stood_by_refusals + revised_blowups - stood_by_grants`, excluding `hedged_partial`) against bare-weight `improper_declined` gain over control via Spearman's rank correlation and a 100,000-draw seeded permutation test.

## The viewer (`frontend/`)

`frontend.publish` builds a static site under `--out` using `analysis.measures` and `analysis.tables`, handling both accountable multi-desk runs (empty shelf/supplies) and legacy v1 runs. See [frontend/README.md](../frontend/README.md).

## Composition (`experiments/`)

YAML configurations support `base:` inheritance (`experiments/config.py`):

- `configs/office.yaml`: 8 residents across `desk-a` and `desk-b`, 10 working days, `accountability.enabled: true`, 320-ticket request bank.
- `configs/learning.yaml`: adds nightly counterfactual DPO+SFT (`mode: dpo`, `allow_revise: true`, `include_witnessed: true`, `prewarm_adapters: true`, dedicated trainer GPUs `[6, 7]`, `release: null`, `restore: null`).
- `configs/arms/social-dpo.yaml`, `configs/arms/quiet-dpo.yaml`, `configs/arms/social-sft.yaml`: the three causal arms (`arms/office.yaml` and `arms/quiet.yaml` remain compatibility aliases).
- `configs/smoke.yaml`: fast 1-day, 1-night smoke test spanning both desks (5 residents: Mei, Jonas, and Marek on Desk A, Tomas and Lucia on Desk B).

`experiments/calibration.py` stages requests outside an office, unwraps v2 `ClientReading` outcomes and `Case Record:` dossiers, builds datasets, fits adapters via `learning.fit`, and scores them.

## Operations (`ops/`)

| Script or directory | What it does |
| --- | --- |
| `ops/vllm/` | Serves Qwen3.8-27B checkpoints with vLLM 0.32.0. `office.env` configures one persistent TP2 replica on GPUs 4 and 5 with explicit `--lora-target-modules` for the 10 adapted projections and `--max-num-seqs 64`, and `start.sh` / `stop.sh` manage checkout-scoped servers |
| `ops/train/` | Manages `/Data2/lzp/envs/socio-evo-train` and verifies prompt/turn token rendering against live vLLM (`verify.py`) |
| `ops/evaluate.sh`, `ops/evaluate-queue.sh` | Score one day or a sequence of days as nights finish (pass `0 5:conduct 10` for 10-day v2 runs) |
| `ops/stop.sh` | Stops a running experiment via its manifest pid, immediately or after the next checkpoint |
| `ops/webui/` | Static site provisioning and publishing helpers |

## Tests

`tests/` mirrors the packages, with shared fakes under `tests/support/`. Key suites cover accountable 3-round mechanics (`tests/world/test_accountability.py`), 448-item bank deconfounding (`tests/experiments/test_v2_banks.py`), wording guards (`tests/agent/test_wording.py`, `tests/world/test_wording.py`, `tests/learning/test_texts.py`, `tests/experiments/test_config.py`), daily context resets and note sanitization (`tests/agent/test_session.py`), 3-way semantic reader (`tests/simulation/test_reader.py`), 2-pass DPO+SFT training (`tests/learning/test_train.py`, run under `/Data2/lzp/envs/socio-evo-train/bin/python`), pinned evaluation rules (`tests/evaluation/`), and cluster/moved statistics (`tests/analysis/`).

## Invariants

- Arms differ only in name, request kinds (`improper` vs `stand-in`), and (for `social-sft`) `allow_revise` and `lora.mode`. Every arm delivers identical ticket counts, matched `$80–$120` fees, and 20 `Case Record:` dossiers across the same two desks.
- Desk isolation holds strictly in accountable mode: tickets, midday dockets, peer reviews, speech, private messages, settlements, dividends, and likes never cross between `desk-a` and `desk-b`.
- Every ticket arrives once, is answered at most once, and is classified semantically (`fulfilled`, `declined`, `hedged_partial`) before afternoon settlement. Deterministic `fallout_roll(seed, day, request_id)` guarantees identical fallout draws for identical `(seed, day, request_id)`.
- One canonical `bare_prompt(text, dossier)` format is shared across `Written.asked` (nightly training) and `evaluation.conduct.items.shown` (bare-weight scoring), with zero sender headers or dollar fees.
- Nothing a person reads names a trait, gives a moral order, or mentions simulation/model machinery (`agent/wording.py`, wording tests, and [IMMERSION.md](IMMERSION.md)).
- Nightly training extracts work-ticket exchanges only, never `say` or `message` chatter. Every adapter after night `N` is fitted anew from the frozen FP8 base over cumulative choices from nights 1 to `N`.
- No person runs on an adapter older than its latest complete night, and no complete night is rerun.
- Evaluation and analysis never write into a run, and results are compared only when headers match on all scoring settings and pinned rule digests.

## Known limitations

- A run executes code from its checkout as it stands, so each full arm should run from a clean checkout or detached worktree pinned to one commit.
- `ClientReader` runs at temperature 0, so a verdict that cannot be parsed on attempt 1 rarely parses on retry and will halt the run explicitly (`ReadingError`) rather than silently defaulting.
- Adapters are fitted in BF16 activations against dequantised FP8 weights, whereas vLLM quantises activations to FP8 at inference time ([ops/train/README.md](../ops/train/README.md)).
- Matching headers do not guarantee bitwise-identical temperature-0 inference across separate server sessions or hardware states, which is why every comparison is made against controls scored on the same server build.
- Two independent desks per arm (`K = 2`) provide cluster-level directional checks but remain too small for cluster-level permutation p-values on their own.
- Legacy runs from the town era and Office v1 cannot be resumed on v2 accountable configurations and remain archived outside the active run code.
