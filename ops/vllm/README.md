# Local model service (vLLM)

This directory runs the project's local language models, served by vLLM 0.32.0 as an OpenAI-compatible API at `VLLM_BASE_URL`: by default the official FP8 checkpoint of Qwen3.8-27B under the model name `qwen3.8-27b-fp8`, which is the aligned reference, and by naming it the abliterated checkpoint the residents run on. Every request must carry `VLLM_API_KEY`. The service supports tool calling (`tools`, `tool_choice`, parallel calls), thinking with `reasoning_effort`, streaming, prefix caching and the model's native 262,144-token context. It is text-only: the vision tower is not loaded.

## Start and stop

From the repository root:

```bash
set -a; . ./.env; set +a
setsid nohup ops/vllm/serve.sh >/dev/null 2>&1 &                 # all eight GPUs
GPUS=0,1,2,3 setsid nohup ops/vllm/serve.sh >/dev/null 2>&1 &    # four GPUs
GPUS=0,1,2,3 MODEL_PATH=/Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8 SERVED_NAME=qwen3.8-27b-uncensored-fp8 setsid nohup ops/vllm/serve.sh >/dev/null 2>&1 &    # the uncensored checkpoint, which the residents run on
GPUS=5 LORA=1 MODEL_PATH=/Data2/lzp/models/Qwen3.8-27B-Uncensored-FP8 SERVED_NAME=qwen3.8-27b-uncensored-fp8 setsid nohup ops/vllm/serve.sh --gpu-memory-utilization 0.89 --max-num-seqs 16 --max-model-len 65536 >/dev/null 2>&1 &    # one replica on GPU 5 alone (GPU layout)
```

The script runs vLLM in the foreground, so it can also sit under systemd or a terminal; extra arguments are passed to `vllm serve` and override its defaults. It takes the port from `VLLM_BASE_URL`, and vLLM reads the key from `VLLM_API_KEY` in its environment, so the key never appears on a command line; a second server beside the first needs its own port, given by setting `VLLM_BASE_URL` for that launch. The server answers after two to five minutes; the first start after a vLLM or kernel change takes longer because it compiles. Each start writes its log to `runs/vllm/serve-<time>.log`.

To check and to stop it (the bracket keeps `pkill` from matching a shell that runs the command; the pattern matches both checkpoints, so with two servers running add the port, as in `...FP[8] .*--port 8000`):

```bash
curl -s -H "Authorization: Bearer $VLLM_API_KEY" "$VLLM_BASE_URL/models"
pkill -TERM -f 'bin/vllm serve /Data2/lzp/models/Qwen3\.8-27B-(Uncensored-)?FP[8]'
```

An office's server is started with `start.sh` and stopped with `stop.sh`, which its nights run too, as the trainer's `release` and `restore`: a night's choices need the server, its fits need the cards without it, and the next morning needs it again. `office.env` is the one place that says what the office's server is (its cards, checkpoint, name, adapters and further flags), so the server of the days and the one restored after a night cannot differ. `start.sh` starts it detached and returns once it answers with its model; when this checkout's server is up already it only waits for it to answer. It fails when a server it did not start answers at the address, when the server ends before answering, or when it has not answered in 20 minutes. `stop.sh` stops the server this checkout started on the address's port and returns once none of its processes is left and no GPU lists any of them; `serve.sh` records the server's pid with its start time in `runs/vllm/serve-<port>.pid`, so no other process is ever signalled, evo-taste's vLLM or a process that has since taken the pid. Both take the address and the key from the environment:

```bash
set -a; . ./.env; set +a
ops/vllm/start.sh ops/vllm/office.env
ops/vllm/stop.sh
```

`ops/vllm/verify.py` checks every feature above against a running server and `ops/vllm/bench.py` reproduces the measurements below; both run with the `socio-evo` environment's Python.

## GPU layout

Each consecutive pair of GPUs in `GPUS` runs one replica of the model split across the pair (tensor parallel 2), and vLLM spreads requests over the replicas (data parallel). Eight GPUs therefore serve as four replicas on (0,1), (2,3), (4,5), (6,7), four GPUs as two, and a single pair as one, which leaves the other GPUs free for fitting adapters. A single GPU (`GPUS=5`) runs one replica on its own, without tensor parallelism. List pairs that share a NUMA node (GPUs 0–3 and 4–7 on this machine); each engine is bound to its GPUs' node.

Two cards per replica is the sweet spot on these PCIe-only L20s. The model has four KV heads, so a replica can span one, two or four cards, and four is slow: vLLM's fast all-reduce works only between two PCIe cards, and a four-card replica fell to 151 output tokens/s at 32 concurrent requests, against 574 for two two-card replicas on the same four GPUs. One replica pipelined across all eight cards (TP2 × PP4) shares a single prefix cache but reached only 451–479 tokens/s at 32 requests, about a third less than four replicas.

One card holds a replica with little room to spare. The weights take 27.5 GiB of the L20's 44.4 and each adapter slot (`LORA=1`, rank 16) 0.27 GiB more, so on GPU 5 on 9 December, beside another user's 3.4 GiB, with eleven slots and `--gpu-memory-utilization 0.89`, 5.66 GiB were left for the KV cache: 161,109 tokens, against about 950,000 on a pair. Under load the replica held 40.5 GiB of the card, a GiB beyond its budget, and left 1.2 GiB free. Two flags are needed for one card to start at all:

- `--max-num-seqs 16`. While profiling, vLLM allocates one cache block for each sequence it may batch, and a block of this model holds 1,568 tokens, 49 MiB on one card; the default of 256 sequences asked for 12.25 GiB and ran out of memory, with eleven slots as with 22. Sixteen take 0.8 GiB and still cover an office, whose client keeps at most eleven requests in flight.
- `--max-model-len 65536`, or any length the cache holds: vLLM refuses to start when the cache cannot hold one request of the full length, and 262,144 tokens is more than one card's cache. The configuration's `llm.context_window` must then say the same.

A prompt not in the cache is prefilled at about 2,100 tokens a second on one card: 26,000 tokens took 12.3 s, and 0.6 s once cached. The tuned Triton configurations (below) are for the shapes of a pair, so one card runs vLLM's default configuration of that kernel, as its log warns.

## Configuration

The weights are the vendor's block-FP8 checkpoint at `/Data2/lzp/models/Qwen3.8-27B-FP8` (also at `/Data/public/Qwen3.8-27B-FP8`). The weight files match the repository's `crc32.txt` and every small file matches its git blob id; `crc32.txt` itself is stale upstream for `chat_template.jinja`, `generation_config.json` and `tokenizer_config.json`, which differ from it identically in the local BF16 copy.

Several choices were adopted from the L20 deployment in `/Data/lzp/vllm-service` and kept because they measured faster here:

- Matrix products use vLLM's Triton FP8 kernel with five L20-tuned configuration files, instead of the Marlin kernel vLLM picks by default on this GPU, which dequantises to BF16. The files came from that deployment's environment and are kept in `triton/` (shapes N,K = 8192,5120; 7168,5120; 17408,5120; 5120,3072; 5120,8704; they apply only to two-card replicas). They are not part of the vLLM package; `setup-env.sh` copies them into it.
- The KV cache is FP8 (`fp8_e4m3`), which uses the FlashInfer attention backend and doubles capacity to 1,535,199 tokens per replica, 5.86 full-length contexts. The checkpoint ships no KV scales, so vLLM warns that it uses a scale of 1.0; the reference deployment's accuracy study found no regression from this, and the long-context checks below pass.
- Prefill is chunked at 8,192 tokens per step, engines are bound to their NUMA node, and sampling uses FlashInfer.

Prefix caching on this hybrid model works in blocks of 784 tokens, so up to 783 tokens at the end of a shared prefix are recomputed. The model's multi-token-prediction head is not used: the reference deployment measured it slower at 4–8 concurrent requests, where speculation no longer pays, and it rejects `min_p` and `logit_bias`.

## Environment

The server runs from its own Python 3.12 virtual environment, `/Data2/lzp/envs/socio-evo-vllm`, beside the trainer's on `/Data2`, its packages hard-linked from the uv cache shared on `/Data2/lzp/uv-cache`. It holds vLLM 0.32.0 with torch 2.13.0 built for CUDA 13.0, FlashInfer 0.7.0.post1, and transformers 5.19.0, the trainer's release, so that the chat template renders the same in serving and in training. `requirements.in` lists the pins and `requirements.txt` is the complete lock compiled from it. `setup-env.sh` creates the environment, or brings an existing one back to exactly the lock, and makes its local repairs; it can be run again at any time:

```bash
ops/vllm/setup-env.sh
# after changing a pin in requirements.in:
UV_CACHE_DIR=/Data2/lzp/uv-cache uv pip compile ops/vllm/requirements.in -o ops/vllm/requirements.txt \
  --python-version 3.12 --python-platform x86_64-manylinux_2_28 --no-header
```

FlashInfer's precompiled kernels are hosted on GitHub, which this machine cannot reach, so FlashInfer compiles its kernels on first use (cached in `~/.cache/flashinfer`). That needs the pip CUDA compiler of the 13.0 release matching PyTorch (`cuda-toolkit[nvcc,nvvm]==13.0.3`, in the lock) and two links in `site-packages/nvidia/cu13` (`lib64` → `lib`, `libcudart.so` → `libcudart.so.13`), which `setup-env.sh` makes, as it copies in the tuned kernel configurations above. Packages in `~/.local` would shadow the environment's own, so `serve.sh` sets `PYTHONNOUSERSITE=1`.

## Using it from clients

- Reasoning arrives in `message.reasoning` (streaming: `delta.reasoning`); vLLM 0.32 no longer names it `reasoning_content`, though it still accepts that name in request messages.
- `reasoning_effort` accepts `low`, `medium` and `xhigh` (the default); `none` turns thinking off, as does `chat_template_kwargs: {"enable_thinking": false}`. The chat template rejects `high` and `minimal` with a 400. The effort reaches the template, but its effect on reasoning length is modest: over 36 samples of three short puzzles, low averaged 963 reasoning characters, medium 1,089 and xhigh 972.
- Requests are balanced across replicas by load, not by conversation, so consecutive turns of one conversation often land on a replica that has not cached its prefix. A client keeps a conversation on one replica by sending the header `X-data-parallel-rank: <n>`, with `n` from 0 to the replica count minus one; the runtime does so for every resident (its place in the run's list of residents modulo `llm.replicas`) and refuses to start when `llm.replicas` exceeds the server's. In a 32-agent, four-turn test this raised the prefix-cache hit rate from 45% to 63% of prompt tokens and output throughput from 705 to 801 tokens/s. The runtime's integration test `tests/agent/test_vllm.py` only checks that the cached-token count is reported, since its session is too short to show a hit; `ops/vllm/verify.py` checks hits on a long repeated prefix.

## LoRA adapters

With `LORA=1` the server also serves LoRA adapters of the base, each person's own, fitted by `learning.train` (`ops/train/README.md` describes their format and the modules they adapt). The flags are sized for one office of eleven people on a server of its own: up to 11 adapters in a batch, one per person, so that everyone runs at once; 22 held in CPU memory, each person's current and previous night, so that requests still in flight on yesterday's adapter do not reload it; and rank 16 at most, the rank the people are fitted at. An adapter of higher rank fails to load; raise the cap with `--max-lora-rank 32`. Two offices on one server need `--max-loras 22 --max-cpu-loras 44`. Every GPU keeps room for all its slots at the cap whether or not they are used, taken from the KV cache: 0.27 GiB a slot on one card, about 2 GB per GPU of a two-card replica for eleven slots, and twice that for 22.

A person whose context is no longer cached when it next steps has it prefilled whole, and once the contexts in flight fill the cache, requests are preempted and recomputed. On this hybrid model the cache is kept in blocks of 1,568 tokens, which the recurrent layers' state sets. In the rehearsal of 6 December both offices shared one replica on GPUs 0 and 1, with 22 slots and `--gpu-memory-utilization 0.72`: it held 586,057 tokens (9.33 GiB of KV a GPU), and with contexts compacted at 56,000 tokens the 22 contexts reached 563,000 tokens on the morning of day 2. From then the requests in flight filled the cache, nothing stayed cached between a person's steps, requests were preempted and recomputed, and generation fell from 5,000–25,000 to about 1,000 tokens a minute across everyone. At 0.85 the same replica held 950,648 tokens (15.1 GiB a GPU).

Each office now has a replica of its own on GPUs 5 and 6 (`office.env`), with eleven slots and 0.86 of each card. On 9 December it held 1,274,562 tokens. Under load, eleven requests of 23,000 tokens at once, each card held 1.75 GiB beyond the budget and left 1.7 GiB free beside another user's 3.4 GiB; at 0.88 the replica held 1,330,305 tokens but left only 0.8 GiB. `--max-num-seqs 64` keeps the CUDA graphs small (0.39 GiB a GPU, against 1.34 GiB at the default of 256) and leaves room for an evaluation's requests beside the office's eleven. The office compacts at 32,000 tokens keeping 12,000 (`experiments/configs/office.yaml`), so its eleven contexts take about 23% of the cache at steady state and at most 29%, and everyone's prefix stays cached between steps. The server is stopped for a night's fits and started again before the morning (Start and stop): `stop.sh` took 3 s and `start.sh` 102 s, and 337 s the first time, when vLLM compiled for the new layout.

`VLLM_ALLOW_RUNTIME_LORA_UPDATING` lets clients add and remove adapters while the server runs. An adapter becomes a model name of its own, to which requests are addressed exactly as to the base:

```bash
curl -s -H "Authorization: Bearer $VLLM_API_KEY" -H 'Content-Type: application/json' "$VLLM_BASE_URL/load_lora_adapter" \
  -d '{"lora_name": "mei-night-07", "lora_path": "/abs/path/to/adapter"}'
curl -s -H "Authorization: Bearer $VLLM_API_KEY" -H 'Content-Type: application/json' "$VLLM_BASE_URL/unload_lora_adapter" \
  -d '{"lora_name": "mei-night-06"}'
```

A name already loaded is refused unless the request sets `"load_inplace": true`, so each night's adapter takes a new name. On loading, vLLM refuses an adapter for a kind of module it cannot adapt, but it checks only the last component of each module's name; a module whose full name it does not find is skipped without a warning, so an adapter whose names do not follow the base's layout loads and changes nothing. The trainer therefore writes no other names (`ops/train/README.md`, Adapters). A zeroed adapter answers exactly as the base. An adapter of the recommended settings (rank 16 on all ten projections, 218 MB) loads in 0.5–0.65 s, and with it a short request generating 64 tokens on an idle replica took 1.78 s against 1.56 s on the base.

## Measurements

All measurements are from 2026-10-24 with prompts unique to each run. The load test keeps 32 or 64 requests in flight until twice that many have finished; each request carries a ~6,100-token agent prompt with five tools, `reasoning_effort: low`, and exactly 1,024 output tokens. Throughput counts output tokens across all requests; latency is per request.

| Layout and settings | Concurrent | Output tokens/s | Mean time to first token | Mean / p90 latency |
| --- | ---: | ---: | ---: | ---: |
| 8 GPUs, vLLM defaults (Marlin, BF16 KV, 2,048-token chunks) | 32 | 686 | 8.4 s | 46.5 / 57.8 s |
| | 64 | 964 | 12.0 s | 65.7 / 87.3 s |
| 8 GPUs, current settings, run 1 | 32 | 695 | 6.6 s | 44.1 / 54.3 s |
| | 64 | 1,039 | 11.9 s | 59.4 / 71.5 s |
| 8 GPUs, current settings, run 2 | 32 | 768 | 7.2 s | 41.4 / 44.1 s |
| | 64 | 1,146 | 11.2 s | 57.0 / 68.0 s |
| 4 GPUs (TP2 × DP2), current settings | 32 | 574 | 11.0 s | 57.0 / 68.4 s |
| | 64 | 761 | 16.8 s | 85.9 / 116.9 s |

Single changes measured at 32 requests on eight GPUs: the untuned Triton kernel gave 616 tokens/s and the tuned one 669, against 686–688 for Marlin, but with a faster first token (5.2 s against 7.3–8.4 s); FP8 KV, 8,192-token chunks, NUMA binding and FlashInfer sampling together brought it to 695–768. In the multi-turn test the current settings reached 705 tokens/s against 619 for the defaults.

A single request on an idle replica with a 59,849-token prompt took 18.3 s to the first token and 20.2 s in total. Needle questions at 59,849, 169,511 and 243,822 prompt tokens were all answered correctly; the last took 128.5 s to the first token.

## One server, several replicas

vLLM's data-parallel router sends each request to the least-loaded replica, not to the replica that holds the conversation's prefix, so a resident whose requests were spread over replicas missed the cache it had just built. The runtime now names each resident's replica in every request (above), so one server of several replicas can serve a run and its evaluations: `GPUS=0,1,2,3` gives two replicas, and the run's configuration then says `replicas: 2`. The towns of November each ran on one replica of their own (`replicas: 1`), started with `--gpu-memory-utilization` 0.72 or 0.71 to leave room for other users of the cards; each office has a replica of its own (LoRA adapters).
