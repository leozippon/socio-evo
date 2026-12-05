"""The trace: one JSON line per thing the runtime does, with simulated and real time.

Kinds and their fields:

- `prompt`: `text`, the system prompt, whenever it is assembled anew;
- `request`: `purpose` (`step` or `compaction`), `messages` (the session ids of the messages
  after the system prompt; a compaction request adds its instruction after them), `tools` (the
  names declared), `reasoning_effort`, `max_tokens`, `attempt` (the request's number among those
  made for one reply, retries after a model error or a cut-off counting on);
- `reply`: the response in full (text, reasoning, tool calls, finish reason, whether cut off,
  usage, latency), with `purpose`;
- `tool_call`: `id`, `name`, `arguments`, and `unreadable` when the arguments could not be read;
- `tool_result`: `id`, `name`, `text` in full, `ends_turn`, and `error` when carrying the call
  out raised;
- `percept`: the percept's `text`, `percept_kind`, `event_id`, `percept_sim_time`,
  `percept_real_time`;
- `overflow`: `purpose` and `error`, when the server refused a request because its context does
  not fit the model's window;
- `compaction`: `id` (the session record), `replaced`, `kept`, `summary`, and `unchanged`,
  whether the summary is the earlier notes word for word though other messages went with them,
  kept after the request for them was made once more;
- `lapse`: `purpose` and `errors`, when a request found no usable reply;
- `written`: a reply in writing that a tool result asked for and the world took
  (`agent.port.ToolResult.awaits`), the exchange whole: `request`, the world's name for what was
  answered; `asked`, what the resident was shown of it; `text`, the reply as written; and
  `result`, what the resident was then told;
- `unsent`: such a reply that the world did not take: `request`, `text` and `result`;
- `rest`: `session`, the id of the session's latest record, each time the runtime begins to wait
  for the world: what lies between two rests in the trace, and between their ids in the session,
  is one stretch of the resident's life (`learning.moments`).

`request` also names the `model` asked, the resident's adapter, or null for the served base model,
and `quiet`, those of the tools it declares that say nothing to anyone and do nothing in the world
(`ToolSpec.acts` false).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from infrastructure.storage import append_jsonl

Kind = Literal[
    "prompt",
    "request",
    "reply",
    "tool_call",
    "tool_result",
    "percept",
    "overflow",
    "compaction",
    "lapse",
    "written",
    "unsent",
    "rest",
]


class Trace:
    """The trace at `path`; `sim_time` gives the simulated time of each record."""

    def __init__(self, path: Path, sim_time: Callable[[], int]) -> None:
        self._path = path
        self._sim_time = sim_time

    def write(self, kind: Kind, **fields: Any) -> None:
        append_jsonl(
            self._path,
            {"kind": kind, "sim_time": self._sim_time(), "real_time": time.time(), **fields},
        )
