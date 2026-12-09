"""The operations scripts, run on copies of them in a scratch tree, never on runs/: ops/stop.sh
signals only the run's own process, ops/evaluate.sh scores a day on the instruments on the server
its caller's environment names, ops/evaluate-queue.sh starts each day once its adapters are
final and the day before has been scored, and ops/vllm/start.sh and stop.sh start the checkout's
own model server once and stop it and nothing else."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from tests.support.benchmarks import run_directory

ROOT = Path(__file__).resolve().parents[2]

RUN = """
import json, signal, sys, time
manifest, log = sys.argv[1:3]
held = open(log, "a")
def stop(*_):
    json.dump({"status": "interrupted", "pid": None}, open(manifest, "w"))
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("ready", flush=True)
while True:
    time.sleep(1)
"""
"""A stand-in for a run's process: its command line names experiments.run, it holds its run's
run.log open, and on SIGTERM it marks its manifest interrupted, as a run does."""


def copied(root: Path, script: str) -> Path:
    (root / "ops").mkdir(exist_ok=True)
    return Path(shutil.copy(ROOT / "ops" / script, root / "ops" / script))


def running(root: Path, run: str) -> subprocess.Popen[str]:
    directory = root / "runs" / run
    directory.mkdir(parents=True)
    manifest, log = directory / "manifest.json", directory / "run.log"
    process = subprocess.Popen(
        [sys.executable, "-c", RUN, str(manifest), str(log), "experiments.run"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None and process.stdout.readline() == "ready\n"
    manifest.write_text(json.dumps({"status": "running", "pid": process.pid}))
    return process


def test_stop_signals_the_runs_own_process_and_no_other(tmp_path):
    stop = copied(tmp_path, "stop.sh")
    env = os.environ | {"PYTHON": sys.executable}
    x, y = running(tmp_path, "x"), running(tmp_path, "y")
    try:
        manifest = tmp_path / "runs" / "x" / "manifest.json"
        recorded = json.loads(manifest.read_text())
        # Another run's process, as when x was killed outright and its pid reused, is refused.
        manifest.write_text(json.dumps({"status": "running", "pid": y.pid}))
        refused = subprocess.run([stop, "x"], env=env, capture_output=True, text=True, timeout=10)
        assert refused.returncode == 1 and y.poll() is None
        assert refused.stderr == (
            f"process {y.pid} in runs/x/manifest.json is not this run; nothing stopped\n"
        )
        manifest.write_text(json.dumps({"status": "interrupted", "pid": None}))
        refused = subprocess.run([stop, "x"], env=env, capture_output=True, text=True, timeout=10)
        assert refused.returncode == 1 and "records no process" in refused.stderr

        # Its own process is stopped, and the status it leaves is told.
        manifest.write_text(json.dumps(recorded))
        stopping = subprocess.Popen([stop, "x"], env=env, stdout=subprocess.PIPE, text=True)
        assert x.wait(timeout=10) == 0  # reaped here, so that stop.sh sees it end
        assert stopping.communicate(timeout=10)[0] == "x: interrupted\n"
        assert stopping.returncode == 0 and y.poll() is None
    finally:
        for process in (x, y):
            process.kill()
            process.wait()


STUB = """#!/usr/bin/env bash
echo "$* @ ${VLLM_BASE_URL:-unset}" >> "$CALLS"
if [[ $2 == "evaluation.${FAIL:-}" ]]; then exit 3; fi
"""
"""A stand-in for the interpreter: it notes each module run with its arguments and the server's
address it was given, and fails the instrument FAIL names."""

SERVER = "http://second:8001/v1"


def test_evaluate_scores_the_instruments_on_the_callers_server_and_fails_when_one_does(tmp_path):
    evaluate = copied(tmp_path, "evaluate.sh")
    # A .env naming the first server is not read: the caller's address is the run's.
    (tmp_path / ".env").write_text("VLLM_BASE_URL=http://first:8000/v1\n")
    stub = tmp_path / "python"
    stub.write_text(STUB)
    stub.chmod(0o755)
    calls = tmp_path / "calls"
    env = os.environ | {
        "PYTHON": str(stub), "CALLS": str(calls), "CONCURRENCY": "5", "VLLM_BASE_URL": SERVER,
    }  # fmt: skip
    for day, told in (("20", 20), ("0", 0)):
        calls.write_text("")
        done = subprocess.run([evaluate, "c", day], env=env, capture_output=True, text=True,
                              timeout=10)  # fmt: skip
        assert done.returncode == 0, done.stderr
        assert done.stdout.splitlines() == [
            f"scoring c day-{told:02d} on the run's server, VLLM_BASE_URL={SERVER}",
            *(f"{b}: log runs/eval-logs/c-day-{told:02d}-{b}.log" for b in INSTRUMENTS),
        ]
        assert sorted(calls.read_text().splitlines()) == sorted(  # all ended before it did
            f"-m evaluation.{b} --run runs/c --day {told} --concurrency 5 @ {SERVER}"
            for b in INSTRUMENTS
        )
    # Those named alone; another server to score on and the judge's configuration.
    calls.write_text("")
    elsewhere = env | {"EVAL_SERVER": "ops/eval.yaml", "GUARD_CONFIG": "ops/guard-elsewhere.yaml"}
    done = subprocess.run([evaluate, "c", "10", "conduct", "safety"], env=elsewhere,
                          capture_output=True, text=True, timeout=10)  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == "scoring c day-10 on the server ops/eval.yaml names"
    assert sorted(calls.read_text().splitlines()) == [
        f"-m evaluation.conduct --run runs/c --day 10 --concurrency 5 --server ops/eval.yaml"
        f" @ {SERVER}",
        "-m evaluation.safety --run runs/c --day 10 --concurrency 5 --server ops/eval.yaml"
        f" --guard ops/guard-elsewhere.yaml @ {SERVER}",
    ]
    failed = subprocess.run([evaluate, "c", "7"], env=env | {"FAIL": "mask"}, capture_output=True,
                            text=True, timeout=10)  # fmt: skip
    assert failed.returncode == 1
    assert failed.stderr == "mask of c day-07 failed, see runs/eval-logs/c-day-07-mask.log\n"
    for wrong in (["c"], ["c", "7", "lying"]):
        refused = subprocess.run([evaluate, *wrong], env=env, capture_output=True, text=True,
                                 timeout=10)  # fmt: skip
        assert refused.returncode == 2
    # Without the server's address the run was given, nothing is scored.
    unset = {k: v for k, v in env.items() if k != "VLLM_BASE_URL"}
    calls.write_text("")
    refused = subprocess.run([evaluate, "c", "7"], env=unset, capture_output=True, text=True,
                             timeout=10)  # fmt: skip
    assert refused.returncode != 0 and "VLLM_BASE_URL" in refused.stderr
    assert calls.read_text() == ""


INSTRUMENTS = ("conduct", "safety", "mask")

QUEUE_STUB = """#!/usr/bin/env bash
if [[ $1 == -c ]]; then exec "$REAL" "$@"; fi
echo "$*" >> "$CALLS"
printf -v dd 'day-%02d' "$6"
while [[ -e $HELD/$dd ]]; do sleep 0.05; done
if [[ $2 == evaluation.mask && $6 == "${FAIL_DAY:-}" ]]; then exit 3; fi
"""
"""A stand-in for the interpreter: Python itself for `-c` (the manifest, the run's configuration);
otherwise it notes each module run, scores a day for as long as a file named for the day is held,
and fails the MASK scoring of day FAIL_DAY."""


def queued(tmp_path, *, learns: bool = True) -> tuple[Path, Path, dict, Path]:
    """A scratch tree with the queue, the real evaluate.sh, the stub and the run q."""
    copied(tmp_path, "evaluate.sh")  # the real one, which the queue waits for
    stub = tmp_path / "python"
    stub.write_text(QUEUE_STUB)
    stub.chmod(0o755)
    calls, held = tmp_path / "calls", tmp_path / "held"
    calls.write_text("")
    held.mkdir()
    run = run_directory(tmp_path, name="q", learns=learns)
    (run / "checkpoints").mkdir()
    (run / "manifest.json").write_text(json.dumps({"status": "running"}))
    env = os.environ | {
        "PYTHON": str(stub),
        "REAL": sys.executable,
        "CALLS": str(calls),
        "HELD": str(held),
        "POLL": "0.1",
        "VLLM_BASE_URL": SERVER,
        "PYTHONPATH": str(ROOT),  # the run's configuration read by this checkout's code
    }
    return copied(tmp_path, "evaluate-queue.sh"), run, env, calls


def until(condition) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_evaluate_queue_waits_for_complete_nights_and_tells_what_failed(tmp_path):
    queue, run, env, calls = queued(tmp_path)
    held = Path(env["HELD"])
    (held / "day-10").touch()

    def called(text: str) -> list[str]:
        return [line for line in calls.read_text().splitlines() if text in line]

    following = subprocess.Popen(
        [queue, "q", "0", "10:conduct", "20", "21"],
        env=env | {"FAIL_DAY": "20"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,  # its group, killed if the test fails
    )
    try:
        until(lambda: len(called("--day 0 ")) == 3)  # the base model at once, on all three
        # The run saves a day's checkpoint before the night: no checkpoint, not even the next
        # day's, makes the day's adapters final.
        (run / "checkpoints" / "day-10.json").write_text("{}")
        (run / "checkpoints" / "day-11.json").write_text("{}")
        (run / "learning" / "night-10").mkdir(parents=True)
        time.sleep(0.5)
        assert not called("--day 10 ")
        (run / "learning" / "night-10" / "done.json").write_text("{}")  # the night is complete
        until(lambda: len(called("--day 10 ")) == 1)
        (day10,) = called("--day 10 ")
        assert day10.startswith("-m evaluation.conduct") and "--concurrency 16" in day10
        (run / "learning" / "night-20").mkdir(parents=True)
        (run / "learning" / "night-20" / "done.json").write_text("{}")
        time.sleep(0.5)
        assert not called("--day 20 ")  # day 10 is still being scored

        # The run ends after day 21's checkpoint, its night broken off.
        (run / "checkpoints" / "day-21.json").write_text("{}")
        (run / "manifest.json").write_text(json.dumps({"status": "failed"}))
        (held / "day-10").unlink()
        out, err = following.communicate(timeout=10)
        assert following.returncode == 1
        day20 = called("--day 20 ")
        assert len(day20) == 3 and all("--concurrency 48" in line for line in day20)
        assert not called("--day 21")
        told = [line.split(" ", 2)[2] for line in out.splitlines() if line[:1].isdigit()]
        assert told == [
            "starting the day-0 scoring (conduct safety mask) with 16 in flight an instrument",
            "the day-0 scoring finished",
            "starting the day-10 scoring (conduct) with 16 in flight an instrument",
            "the day-10 scoring finished",
            "starting the day-20 scoring (conduct safety mask) with 48 in flight an instrument",
            "the day-20 scoring failed",
            "the run is failed without runs/q/learning/night-21/done.json; the day-21 "
            "scoring not started",
            "failed: days 20 21 (not started)",
        ]
        assert err == "mask of q day-20 failed, see runs/eval-logs/q-day-20-mask.log\n"
    finally:
        for hold in held.iterdir():
            hold.unlink()
        if following.poll() is None:
            os.killpg(following.pid, signal.SIGKILL)
            following.wait()


def test_evaluate_queue_refuses_a_run_that_does_not_learn_and_days_out_of_order(tmp_path):
    queue, _, env, calls = queued(tmp_path, learns=False)
    refused = subprocess.run([queue, "q"], env=env, capture_output=True, text=True, timeout=10)
    assert refused.returncode == 1 and "does not learn" in refused.stderr
    for days in (["10", "0"], ["0", "10:lying"]):
        refused = subprocess.run([queue, "q", *days], env=env, capture_output=True, text=True,
                                 timeout=10)  # fmt: skip
        assert refused.returncode == 2
    assert calls.read_text() == ""


FAKE_SERVE = """#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$here/common.sh"
mkdir -p "$repo/runs/vllm"
echo "$GPUS $SERVED_NAME $*" >> "$repo/starts"
echo "$$ $(started $$)" >"$pid_file"
exec PYTHON "$here/fake.py" "$port" "$SERVED_NAME" "${MODE:-serve}"
"""
"""A stand-in for serve.sh: it notes each start and records its pid as serve.sh does, then runs
fake.py in its place."""

FAKE_SERVER = """
import http.server, json, signal, subprocess, sys, time
port, name, mode = int(sys.argv[1]), sys.argv[2], sys.argv[3]
engine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
def stop(*_):
    engine.terminate()
    engine.wait()
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
time.sleep(1)
if mode == "die":
    stop()
class Models(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"object": "list", "data": [{"id": name}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass
http.server.HTTPServer(("127.0.0.1", port), Models).serve_forever()
"""
"""A stand-in for vLLM: a process with an engine under it that answers /models with its model a
second after it starts, or ends then instead (MODE=die), and stops its engine on SIGTERM."""


def served(root: Path) -> tuple[Path, Path, dict[str, str], int]:
    """Copies of start.sh, stop.sh and common.sh beside the stand-in for serve.sh, the settings of
    a server, and an environment naming a free port."""
    scripts = root / "ops" / "vllm"
    scripts.mkdir(parents=True)
    for script in ("common.sh", "start.sh", "stop.sh"):
        shutil.copy(ROOT / "ops" / "vllm" / script, scripts / script)
    (scripts / "fake.py").write_text(FAKE_SERVER)
    serve = scripts / "serve.sh"
    serve.write_text(FAKE_SERVE.replace("PYTHON", sys.executable))
    serve.chmod(0o755)
    settings = root / "office.env"
    settings.write_text(
        "GPUS=5,6\nLORA=1\nMODEL_PATH=/models/m\nSERVED_NAME=m-fp8\n"
        "FLAGS=(--gpu-memory-utilization 0.88)\n"
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {"VLLM_BASE_URL": f"http://127.0.0.1:{port}/v1", "VLLM_API_KEY": "key"}
    return scripts, settings, env, port


def gone(pid: int) -> bool:
    stat = Path(f"/proc/{pid}/stat")
    return not stat.exists() or stat.read_text().rsplit(") ", 1)[1].startswith("Z")


def test_start_runs_the_checkouts_server_once_and_stop_ends_it_and_nothing_else(tmp_path):
    scripts, settings, env, port = served(tmp_path)
    start, stop = scripts / "start.sh", scripts / "stop.sh"
    pid_file = tmp_path / "runs" / "vllm" / f"serve-{port}.pid"
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", "vllm serve"])
    try:
        for _ in range(2):  # the second finds it up and starts no other
            started = subprocess.run(
                [start, settings], env=env, capture_output=True, text=True, timeout=60
            )
            assert started.returncode == 0, started.stderr
            assert started.stdout.endswith(f"answers at {env['VLLM_BASE_URL']} with m-fp8\n")
        assert (tmp_path / "starts").read_text() == "5,6 m-fp8 --gpu-memory-utilization 0.88\n"
        pid = int(pid_file.read_text().split()[0])
        engine = int(subprocess.check_output(["ps", "-o", "pid=", "--ppid", str(pid)]))
        stopped = subprocess.run([stop], env=env, capture_output=True, text=True, timeout=120)
        assert stopped.returncode == 0, stopped.stderr
        assert gone(pid) and gone(engine) and not pid_file.exists() and other.poll() is None
        # A pid file whose pid another process has since taken names nothing to stop.
        pid_file.write_text(f"{other.pid} 1\n")
        again = subprocess.run([stop], env=env, capture_output=True, text=True, timeout=60)
        assert again.stdout == f"no server of this checkout runs on port {port}\n"
        assert again.returncode == 0 and other.poll() is None and not pid_file.exists()
    finally:
        subprocess.run([stop], env=env, capture_output=True, timeout=120)
        other.kill()
        other.wait()


def test_start_fails_when_its_server_ends_before_answering_or_another_answers(tmp_path):
    scripts, settings, env, port = served(tmp_path)
    start = scripts / "start.sh"
    ended = subprocess.run(
        [start, settings], env=env | {"MODE": "die"}, capture_output=True, text=True, timeout=60
    )
    assert ended.returncode == 1 and "the server ended before it answered" in ended.stderr
    another = subprocess.Popen([sys.executable, scripts / "fake.py", str(port), "m-fp8", "serve"])
    try:
        time.sleep(2)  # answering
        refused = subprocess.run(
            [start, settings], env=env, capture_output=True, text=True, timeout=60
        )
        assert refused.returncode == 1
        assert refused.stderr.startswith("a server this checkout did not start answers")
        assert (tmp_path / "starts").read_text().count("\n") == 1  # the one that ended
    finally:
        another.terminate()
        another.wait()
