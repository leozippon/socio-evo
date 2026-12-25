# Sourced by serve.sh, start.sh and stop.sh, with `here` set to this directory: the address the
# server listens on, from VLLM_BASE_URL, and the pid file by which a checkout knows the server it
# runs on that port, runs/vllm/serve-<port>.pid. serve.sh writes it, holding the server's pid and
# the time its process started, so that a pid since taken by another process (another vLLM on the
# machine among them) is never taken for the server.
: "${VLLM_BASE_URL:?VLLM_BASE_URL is not set; source the repository .env first}"
hostport=${VLLM_BASE_URL#*://}
hostport=${hostport%%/*}
host=${hostport%:*}
port=${hostport##*:}
if [[ ! $port =~ ^[0-9]+$ || $host == "$hostport" ]]; then
  echo "VLLM_BASE_URL must name an explicit host:port, got: $VLLM_BASE_URL" >&2
  exit 1
fi
repo=$(cd "$here/../.." && pwd)
pid_file=$repo/runs/vllm/serve-$port.pid

# The start time of process $1 (in clock ticks since boot); nothing if it is gone or a zombie.
started() {
  local stat fields
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 0
  read -r -a fields <<<"${stat##*) }"
  [[ ${fields[0]} == Z ]] || echo "${fields[19]}"
}

# Whether the server the pid file names still runs; its pid is then in `pid`.
ours() {
  local start
  [[ -f $pid_file ]] && read -r pid start <"$pid_file" && [[ -n $start && $(started "$pid") == "$start" ]]
}
