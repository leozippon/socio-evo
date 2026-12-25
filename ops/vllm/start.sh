#!/usr/bin/env bash
# Start the server SETTINGS describe, detached, and return once it answers with its model: how an
# office's server is started for its days and, as the trainer's `restore`, brought back after a
# night's fits. SETTINGS (ops/vllm/office.env) is the one place that says what the server is
# (GPUS, LORA, MODEL_PATH, SERVED_NAME, and FLAGS, the further flags to serve.sh), so that the
# day's server and the restored one cannot differ. When the server this checkout runs on
# VLLM_BASE_URL's port is up already, it only waits for it to answer and never starts a second.
# It fails when anything this checkout did not start answers there, when the server answers
# without serving SERVED_NAME, when it ends before answering, and when it has not answered within
# LIMIT seconds, which leaves it running and names its log.
#   set -a; . ./.env; set +a; ops/vllm/start.sh SETTINGS        e.g. ops/vllm/start.sh ops/vllm/office.env
set -euo pipefail
(( $# == 1 )) || { echo "usage: $0 SETTINGS" >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$here/common.sh"  # port, repo, pid_file, ours
: "${VLLM_API_KEY:?VLLM_API_KEY is not set; source the repository .env first}"
source "$1"
: "${GPUS:?$1 sets no GPUS}" "${LORA:?$1 sets no LORA}" "${MODEL_PATH:?$1 sets no MODEL_PATH}"
: "${SERVED_NAME:?$1 sets no SERVED_NAME}"
[[ $(declare -p FLAGS 2>/dev/null) == "declare -a"* ]] || { echo "$1 sets no FLAGS array" >&2; exit 1; }
LIMIT=1200  # a start takes two to seven minutes, longer when vLLM compiles anew

models() {  # the server's list of models; fails while nothing answers. The key stays off the command line.
  curl -s --max-time 10 --config - "$VLLM_BASE_URL/models" <<<"header = \"Authorization: Bearer $VLLM_API_KEY\""
}
log() { ls -t "$repo"/runs/vllm/serve-*.log 2>/dev/null | head -1; }

if ours; then
  echo "the server of this checkout on port $port runs (pid $pid)"
elif models >/dev/null; then
  echo "a server this checkout did not start answers at $VLLM_BASE_URL; stop it first" >&2
  exit 1
else
  GPUS=$GPUS LORA=$LORA MODEL_PATH=$MODEL_PATH SERVED_NAME=$SERVED_NAME \
    setsid nohup "$here/serve.sh" "${FLAGS[@]}" >/dev/null 2>&1 </dev/null &
  for (( i = 0; i < 30; i++ )); do ours && break; sleep 1; done
  ours || { echo "serve.sh did not start; run it in a terminal to see why" >&2; exit 1; }
  echo "started the server of $1 on GPUs $GPUS (pid $pid, log $(log))"
fi
for (( waited = 0; ; waited += 5 )); do
  if answer=$(models); then
    [[ ${answer// /} == *"\"id\":\"$SERVED_NAME\""* ]] && break
    echo "the server at $VLLM_BASE_URL answers without serving $SERVED_NAME: $answer" >&2
    exit 1
  fi
  ours || { echo "the server ended before it answered; its log: $(log)" >&2; exit 1; }
  (( waited < LIMIT )) || {
    echo "the server (pid $pid) has not answered in $LIMIT s and is left running; its log: $(log)" >&2
    exit 1
  }
  sleep 5
done
echo "the server answers at $VLLM_BASE_URL with $SERVED_NAME"
