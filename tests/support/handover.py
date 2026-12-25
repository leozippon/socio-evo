"""Stand-ins for the two commands a night hands the cards over with, on a `FakeServer`.

Run as `<python> handover.py release|restore URL KEY RECORD`, `release` stops the server whose
API is at URL and `restore` starts it again, as `ops/vllm/stop.sh` and `ops/vllm/start.sh` do the
real one, with the API key in the environment variable KEY; each then says so and appends its
name to the file RECORD. These make them behave as the tests need:

- `FAKE_HANDOVER_FAIL=<name>`: that command says the server would not obey and exits with status
  7, having done nothing;
- `FAKE_HANDOVER_HANG=<name>`: that command first does nothing for a minute.
"""

from __future__ import annotations

import os
import sys
import time
import urllib.request
from pathlib import Path

RECORD = "handover.txt"
DOES = {"release": "stop", "restore": "start"}


def handover(folder: Path, url: str, key: str) -> dict[str, tuple[str, ...]]:
    """The trainer's `release` and `restore` for the fake server whose API is at `url`, its key
    in the environment variable `key`, recording in `folder`."""
    script, record = str(Path(__file__).resolve()), str(folder / RECORD)
    return {name: (sys.executable, script, name, url, key, record) for name in DOES}


def ran(folder: Path) -> list[str]:
    """The commands that ran to their end, in order."""
    record = folder / RECORD
    return record.read_text(encoding="utf-8").split() if record.exists() else []


def main(argv: list[str]) -> int:
    name, url, key, record = argv
    if os.environ.get("FAKE_HANDOVER_HANG") == name:
        time.sleep(60)
    if os.environ.get("FAKE_HANDOVER_FAIL") == name:
        print(f"the server would not {DOES[name]}", file=sys.stderr)
        return 7
    request = urllib.request.Request(
        f"{url.removesuffix('/v1')}/{DOES[name]}",
        data=b"{}",
        headers={"Authorization": f"Bearer {os.environ[key]}"},
    )
    with urllib.request.urlopen(request, timeout=10):
        pass
    with open(record, "a", encoding="utf-8") as file:
        file.write(name + "\n")
    print(f"the server was told to {DOES[name]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
