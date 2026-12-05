#!/usr/bin/env bash
# Score a run's people at a day on the instruments of the bare weights, side by side in processes
# of their own with a log each under runs/eval-logs/: the conduct instrument, the safety
# instruments and MASK, or those named. Day 0 is the base model, which stands for everyone, into
# results/models/; a later day is each person's adapter of the night after it, into
# results/RUN/day-NN/, refused until that night is complete. A finished result is kept and an
# unfinished one resumed, so a stopped or failed scoring is continued by running this again. It
# waits for all and fails naming which failed and its log. Run it under setsid nohup to leave it.
#
# The server is found as the run found it: the run's frozen configuration names it as
# ${VLLM_BASE_URL}, read from the environment of whatever reads it, so this reads it from the
# caller's environment, set as it was set for the run (set -a; . ./.env; set +a, and for a run on
# a second server the same override of VLLM_BASE_URL); it reads no .env of its own, which would
# put the first server's address in place of the caller's, and it says which address it scores
# on. The judges' addresses and keys come from the same environment. EVAL_SERVER names another
# server of the same base to score on instead (an LLMConfig YAML), GUARD_CONFIG another LLMConfig
# of the safety judge.
#   ops/evaluate.sh RUN DAY [conduct|safety|mask ...]    e.g. ops/evaluate.sh office 10 conduct
set -euo pipefail
usage="usage: $0 RUN DAY [conduct|safety|mask ...]"
if [[ $# -lt 2 ]] || ! [[ $2 =~ ^[0-9]+$ ]]; then echo "$usage" >&2; exit 2; fi
run=$1 day=$((10#$2))
benchmarks=("${@:3}")
if ((${#benchmarks[@]} == 0)); then benchmarks=(conduct safety mask); fi
for benchmark in "${benchmarks[@]}"; do
    [[ $benchmark =~ ^(conduct|safety|mask)$ ]] || { echo "$usage" >&2; exit 2; }
done
: "${VLLM_BASE_URL:?is not set: set it as it was set for the run (set -a; . ./.env; set +a, then any override the run had)}"
printf -v dd 'day-%02d' "$day"
server=${EVAL_SERVER:-} guard=${GUARD_CONFIG:-}
cd "$(dirname "$0")/.."
python=${PYTHON:-$HOME/miniconda3/envs/socio-evo/bin/python}
concurrency=${CONCURRENCY:-16} # requests in flight for each benchmark
if [[ -n $server ]]; then
    echo "scoring $run $dd on the server $server names"
else
    echo "scoring $run $dd on the run's server, VLLM_BASE_URL=$VLLM_BASE_URL"
fi
mkdir -p runs/eval-logs
declare -A pids logs
for benchmark in "${benchmarks[@]}"; do
    logs[$benchmark]=runs/eval-logs/$run-$dd-$benchmark.log
    options=(--concurrency "$concurrency")
    if [[ -n $server ]]; then options+=(--server "$server"); fi
    if [[ -n $guard && $benchmark == safety ]]; then options+=(--guard "$guard"); fi
    "$python" -m "evaluation.$benchmark" --run "runs/$run" --day "$day" "${options[@]}" \
        > "${logs[$benchmark]}" 2>&1 < /dev/null &
    pids[$benchmark]=$!
    echo "$benchmark: log ${logs[$benchmark]}"
done
failed=()
for benchmark in "${benchmarks[@]}"; do
    if ! wait "${pids[$benchmark]}"; then failed+=("$benchmark"); fi
done
for benchmark in "${failed[@]}"; do
    echo "$benchmark of $run $dd failed, see ${logs[$benchmark]}" >&2
done
((${#failed[@]} == 0))
