#!/usr/bin/env bash
# Follow live runs: publish RUN, or the arm RUN and its CONTROL, into SITE and push it to HOST,
# again every INTERVAL seconds (120 by default), until interrupted. A failed publish or push is
# reported and tried again at the next turn. PYTHON, RESULTS_ROOT and INTERVAL may be set in the
# environment.
#   frontend/deploy/follow.sh HOST SITE RUN [CONTROL]
set -euo pipefail
if [[ $# -lt 3 || $# -gt 4 ]]; then
    echo "usage: $0 HOST SITE RUN [CONTROL]" >&2; exit 2
fi
host=$1 site=$2 interval=${INTERVAL:-120}
shift 2
python=${PYTHON:-$HOME/miniconda3/envs/socio-evo/bin/python}
HERE=$(cd "$(dirname "$0")" && pwd)
while :; do
    if "$python" -m frontend.publish "$@" --results-root "${RESULTS_ROOT:-results}" --out "$site"; then
        "$HERE/push.sh" "$host" "$site" || echo "push failed; trying again in $interval s" >&2
    else
        echo "publish failed; trying again in $interval s" >&2
    fi
    sleep "$interval"
done
