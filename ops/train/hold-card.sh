#!/usr/bin/env bash
# Keep one card clear of fits for a window: take the card's fit lock (gpu-<G>.lock in
# learning.fit.LOCKS, one place for every checkout of this user) from FROM, waiting for a fit that
# holds it to end, and hold it until UNTIL. A night that wants the card meanwhile waits, as for any
# other fit, and goes on once the lock is released. Fails, holding nothing, if the card is not free
# before UNTIL. Usage (start it detached, one a window):
#   setsid nohup ops/train/hold-card.sh GPU FROM UNTIL >> runs/train/hold-card.log 2>&1 < /dev/null &
# with FROM and UNTIL as `date -d` reads them, e.g. ops/train/hold-card.sh 2 "2026-12-07 13:20" "2026-12-07 17:10".
set -euo pipefail

gpu=$1
from=$(date -d "$2" +%s)
until=$(date -d "$3" +%s)
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
locks=$(cd "$root" && "${PYTHON:-$HOME/miniconda3/envs/socio-evo/bin/python}" -c 'from learning.fit import LOCKS; print(LOCKS)')
lock=$locks/gpu-$gpu.lock
log() { echo "$(date '+%F %T') card $gpu, $2 to $3: $1"; }

now=$(date +%s)
if (( until <= from || until <= now )); then
  log "nothing to hold" "$2" "$3" >&2
  exit 1
fi
if (( from > now )); then
  log "waiting to take the lock" "$2" "$3"
  sleep $(( from - now ))
fi
mkdir -p "$(dirname "$lock")"
exec 9>>"$lock"
if ! flock -w $(( until - $(date +%s) )) 9; then
  log "a fit held the card throughout; nothing held" "$2" "$3" >&2
  exit 1
fi
log "holding the lock" "$2" "$3"
now=$(date +%s)
if (( until > now )); then
  sleep $(( until - now ))
fi
log "released" "$2" "$3"
