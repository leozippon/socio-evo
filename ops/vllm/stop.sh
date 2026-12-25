#!/usr/bin/env bash
# Stop the server this checkout runs on VLLM_BASE_URL's port, the one its pid file names, and
# return once none of its processes is left and no GPU lists any of them, so that its cards hold
# nothing of it: the trainer's `release` before a night's fits. It signals nothing else: another
# vLLM on the machine, or a pid since taken by another process, is told apart by its start time
# (common.sh). The server is asked to stop with SIGTERM, as vLLM expects; whatever of it is left
# after a minute is killed, and the script fails if anything remains half a minute later. With no
# server of this checkout running it has nothing to do and succeeds.
#   set -a; . ./.env; set +a; ops/vllm/stop.sh
set -euo pipefail
(( $# == 0 )) || { echo "usage: $0" >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$here/common.sh"  # port, pid_file, started, ours

if ! ours; then
  rm -f "$pid_file"
  echo "no server of this checkout runs on port $port"
  exit 0
fi
# The server and every process under it (the engine and its workers), each by its start time.
declare -A start=()
queue=("$pid")
while (( ${#queue[@]} )); do
  p=${queue[0]}
  queue=("${queue[@]:1}")
  s=$(started "$p")
  [[ -z $s ]] || start[$p]=$s
  queue+=($(ps -o pid= --ppid "$p" || true))
done
left() {
  local p
  for p in "${!start[@]}"; do
    [[ $(started "$p") != "${start[$p]}" ]] || echo "$p"
  done
}

echo "stopping the server on port $port (pid $pid), ${#start[@]} processes in all"
kill -TERM "$pid"
for (( waited = 0; ; waited += 2 )); do
  remaining=$(left)
  [[ -n $remaining ]] || break
  if (( waited == 60 )); then
    echo "killing what is left of it: $(echo $remaining)" >&2
    kill -KILL $remaining 2>/dev/null || true
  fi
  (( waited < 90 )) || { echo "still running after 90 s: $(echo $remaining)" >&2; exit 1; }
  sleep 2
done
# The driver frees a process's memory as it ends; wait until no GPU lists any of them.
for (( waited = 0; ; waited += 2 )); do
  listed=$(nvidia-smi --query-compute-apps=pid --format=csv,noheader | tr -d ' ')
  held=$(grep -xF -f <(printf '%s\n' "${!start[@]}") <<<"$listed" || true)
  [[ -n $held ]] || break
  (( waited < 30 )) || { echo "a GPU still lists $(echo $held) after 30 s" >&2; exit 1; }
  sleep 2
done
rm -f "$pid_file"
echo "the server on port $port has stopped and its cards hold nothing of it"
