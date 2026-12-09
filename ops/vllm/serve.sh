#!/usr/bin/env bash
# Serve the residents' model with vLLM as an OpenAI-compatible API, in the foreground.
# Usage (from the repository root):
#   set -a; . ./.env; set +a; [GPUS=0,1,2,3] [MODEL_PATH=...] [SERVED_NAME=...] [LORA=1] ops/vllm/serve.sh [extra vllm serve flags]
# MODEL_PATH and SERVED_NAME default to the official FP8 checkpoint of Qwen3.8-27B and its name
# in the configuration; the uncensored checkpoint is served by naming its path and `qwen3.8-27b-uncensored-fp8`.
# GPUS defaults to all eight GPUs. Each consecutive pair runs one tensor-parallel replica (TP2) and
# vLLM balances requests across the replicas, so 8 GPUs serve as TP2 x DP4, 4 GPUs as TP2 x DP2 and
# one pair (GPUS=4,5) as a single replica; a single GPU (GPUS=5) serves one replica on its own,
# without tensor parallelism.
# LORA=1 also serves LoRA adapters beside the base, loaded and unloaded at run time, for two offices
# of eleven living side by side: up to 22 in one batch (one per person), 44 held in CPU memory (each
# person's current and previous night), of rank 16 at most. Extra flags override these, e.g.
# --max-lora-rank 32.
# The port comes from VLLM_BASE_URL; vLLM itself requires VLLM_API_KEY on every request.
set -euo pipefail

: "${VLLM_BASE_URL:?VLLM_BASE_URL is not set; source the repository .env first}"
: "${VLLM_API_KEY:?VLLM_API_KEY is not set; source the repository .env first}"
hostport=${VLLM_BASE_URL#*://}
hostport=${hostport%%/*}
host=${hostport%:*}
port=${hostport##*:}
if [[ ! $port =~ ^[0-9]+$ || $host == "$hostport" ]]; then
  echo "VLLM_BASE_URL must name an explicit host:port, got: $VLLM_BASE_URL" >&2
  exit 1
fi
gpus=${GPUS:-0,1,2,3,4,5,6,7}
IFS=, read -r -a gpu_list <<<"$gpus"
if [[ ! $gpus =~ ^[0-9]+(,[0-9]+)*$ ]] || (( ${#gpu_list[@]} > 1 && ${#gpu_list[@]} % 2 )); then
  echo "GPUS must list one GPU or an even number of them (one TP2 replica per pair), got: $gpus" >&2
  exit 1
fi
tp=$(( ${#gpu_list[@]} > 1 ? 2 : 1 ))
lora=()
case ${LORA:-0} in
  0) ;;
  1)
    lora=(--enable-lora --max-lora-rank 16 --max-loras 22 --max-cpu-loras 44)
    export VLLM_ALLOW_RUNTIME_LORA_UPDATING=True  # enables /v1/load_lora_adapter and /v1/unload_lora_adapter
    ;;
  *)
    echo "LORA must be 0 or 1, got: $LORA" >&2
    exit 1
    ;;
esac

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
mkdir -p "$repo/runs/vllm"
log=$repo/runs/vllm/serve-$(date +%Y%m%d-%H%M%S).log

vllm_env=/Data2/lzp/envs/socio-evo-vllm  # built by ops/vllm/setup-env.sh
export CUDA_VISIBLE_DEVICES=$gpus
export PYTHONNOUSERSITE=1  # packages in ~/.local would shadow the env's own
# FlashInfer (FP8 KV attention, sampling) JIT-compiles with the env's pip CUDA toolkit and ninja.
export CUDA_HOME=$vllm_env/lib/python3.12/site-packages/nvidia/cu13 PATH=$vllm_env/bin:$PATH
# Use the Triton W8A8 block-FP8 GEMM, which has L20-tuned configs in the env (see README), not Marlin W8A16.
export VLLM_DISABLED_KERNELS=MarlinFP8ScaledMMLinearKernel,HummingFP8ScaledMMLinearKernel
export VLLM_NO_USAGE_STATS=1
unset VLLM_BASE_URL  # not a vLLM variable; vLLM reads VLLM_API_KEY directly

echo "vLLM log: $log" >&2
exec > >(tee -a "$log") 2>&1
exec "$vllm_env/bin/vllm" serve "${MODEL_PATH:-/Data2/lzp/models/Qwen3.8-27B-FP8}" \
  --served-model-name "${SERVED_NAME:-qwen3.8-27b-fp8}" \
  --host "$host" --port "$port" \
  --tensor-parallel-size $tp --data-parallel-size $(( ${#gpu_list[@]} / tp )) --numa-bind \
  --max-model-len 262144 \
  --language-model-only \
  --kv-cache-dtype fp8_e4m3 \
  --max-num-batched-tokens 8192 \
  --enable-prefix-caching --enable-prompt-tokens-details \
  --reasoning-parser qwen3 \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder \
  "${lora[@]}" \
  "$@"
