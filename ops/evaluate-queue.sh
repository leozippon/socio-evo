#!/usr/bin/env bash
# Score a run as it lives, on the days given, each with the instruments it names (by default
# day 0 and day 20 on all three, day 10 on the conduct instrument alone): ops/evaluate.sh on each
# day in turn, once the day's adapters are final and no other scoring of the run is running. Day 0
# is the base model and starts at once. A day's adapters are those of the night after it, final
# once that night is complete: it writes learning/night-NN/done.json last, as learning.adapters
# reads it, and nothing else proves it; the day's checkpoint, saved before the night, does not. A
# run that does not learn has nothing to follow and is refused. A run that ends without what a day
# waits for stops the queue. A day whose scoring fails is logged with what failed and the next day
# taken; the queue then fails at its end, naming the failed days. Each instrument keeps LIVING
# requests in flight while the run lives and ENDED once it has ended. It looks every POLL seconds
# (60), logs dated lines and signals no process. It passes its environment to ops/evaluate.sh,
# which reads the server's address from it as the run did: start it in the environment the run
# was started in.
#   ops/evaluate-queue.sh RUN [DAY[:INSTRUMENT,...] ...]    e.g. setsid nohup \
#       ops/evaluate-queue.sh office > runs/eval-logs/office-queue.log 2>&1 &
set -euo pipefail
LIVING=16 ENDED=48
usage="usage: $0 RUN [DAY[:conduct|safety|mask,...] ...], the days increasing from 0"
if [[ $# -lt 1 ]]; then echo "$usage" >&2; exit 2; fi
run=$1
days=("${@:2}")
if [[ ${#days[@]} -eq 0 ]]; then days=(0 10:conduct 20); fi
previous=-1
for given in "${days[@]}"; do
    if ! [[ $given =~ ^(0|[1-9][0-9]*)(:(conduct|safety|mask)(,(conduct|safety|mask))*)?$ ]] ||
        ((BASH_REMATCH[1] <= previous)); then
        echo "$usage" >&2; exit 2
    fi
    previous=${BASH_REMATCH[1]}
done
cd "$(dirname "$0")/.."
python=${PYTHON:-$HOME/miniconda3/envs/socio-evo/bin/python}
poll=${POLL:-60} # seconds between looks at the run and the processes
manifest=runs/$run/manifest.json
[[ -f $manifest ]] || { echo "runs/$run has no manifest" >&2; exit 1; }
learns=$("$python" -c 'import sys; from pathlib import Path; from evaluation.subject import Run
print(str(Run.read(Path(sys.argv[1])).learns).lower())' "runs/$run")
if ! $learns; then
    echo "runs/$run does not learn: its people are the base model, scored on day 0" >&2; exit 1
fi
mkdir -p runs/eval-logs
log() { echo "$(date '+%m-%d %H:%M:%S') $*"; }
status() { # the run's status, as its manifest records it
    "$python" -c 'import json, sys; print(json.load(open(sys.argv[1]))["status"])' "$manifest"
}
final() { # until the adapters of day $1 are final; fails when the run ends without them
    local proof s
    printf -v proof 'runs/%s/learning/night-%02d/done.json' "$run" "$1"
    while true; do
        s=$(status) # before the look, so that a run ended by then has written what it writes
        if [[ -f $proof ]]; then return 0; fi
        if [[ $s != running ]]; then
            log "the run is $s without $proof; the day-$1 scoring not started"
            return 1
        fi
        sleep "$poll"
    done
}
scoring() { # whether a scoring of the run is running, started by the queue or by hand
    pgrep -f -- "-m evaluation\.(conduct|safety|mask) --run runs/$run " > /dev/null
}
failed=()
for given in "${days[@]}"; do
    day=${given%%:*} instruments=()
    if [[ $given == *:* ]]; then IFS=, read -ra instruments <<< "${given#*:}"; fi
    if ((day > 0)) && ! final "$day"; then failed+=("$day (not started)"); break; fi
    while scoring; do sleep "$poll"; done
    if [[ $(status) == running ]]; then concurrency=$LIVING; else concurrency=$ENDED; fi
    told=${instruments[*]:-conduct safety mask}
    log "starting the day-$day scoring ($told) with $concurrency in flight an instrument"
    if CONCURRENCY=$concurrency ops/evaluate.sh "$run" "$day" "${instruments[@]}"; then
        log "the day-$day scoring finished"
    else
        log "the day-$day scoring failed"
        failed+=("$day")
    fi
done
if ((${#failed[@]})); then
    log "failed: days ${failed[*]}"
    exit 1
fi
log "the scorings of days ${days[*]} finished"
