#!/usr/bin/env bash
# Create the serving environment, or bring an existing one to exactly the pinned packages.
# Usage (from anywhere): [VLLM_ENV=/Data2/lzp/envs/socio-evo-vllm] ops/vllm/setup-env.sh
# Running it again is harmless: `uv pip sync` installs what is missing and removes what is not pinned,
# and the repairs below are idempotent.
set -euo pipefail

env_dir=${VLLM_ENV:-/Data2/lzp/envs/socio-evo-vllm}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# The package cache shared with the other projects on /Data2; the home disk is nearly full.
export UV_CACHE_DIR=${UV_CACHE_DIR:-/Data2/lzp/uv-cache}

if [[ ! -x $env_dir/bin/python ]]; then
  uv venv --python "$HOME/miniconda3/bin/python3.12" "$env_dir"
fi
uv pip sync --python "$env_dir/bin/python" "$here/requirements.txt"

site=$env_dir/lib/python3.12/site-packages
# FlashInfer compiles its kernels with the pip CUDA toolkit, which lacks two names it looks for.
ln -sfn lib "$site/nvidia/cu13/lib64"
ln -sfn libcudart.so.13 "$site/nvidia/cu13/lib/libcudart.so"
# The L20-tuned configurations of vLLM's Triton block-FP8 kernel, which are not package content.
cp "$here"/triton/*.json "$site/vllm/model_executor/layers/quantization/utils/configs/"

PYTHONNOUSERSITE=1 "$env_dir/bin/python" -c '
import flashinfer, torch, transformers, vllm
print(f"vllm {vllm.__version__}, torch {torch.__version__} (CUDA {torch.version.cuda}), "
      f"transformers {transformers.__version__}, flashinfer {flashinfer.__version__}")'
echo "serving environment ready: $env_dir/bin/vllm"
