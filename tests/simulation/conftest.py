"""What the simulation's tests share: a self-contained five-person smoke office on the tests' own
requests (`tests/support/requests`) so simulation tests do not depend on mutable files under
`experiments/configs/` or `experiments/residents/`."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

from experiments.config import PROJECT_ROOT, ExperimentConfig
from tests.support.offices import REQUESTS

NAMES = ("Tomas", "Mei", "Aisha", "Olga", "Marek")
"""The smoke office's people, in its order."""

_RESIDENT_DIR = Path(tempfile.mkdtemp(prefix="socio-evo-sim-residents-"))
for _name, _role in (
    ("Tomas", "thirty-nine, and I direct the firm on Mill Street."),
    ("Mei", "thirty-four, and I lead the engineers at the firm."),
    ("Aisha", "twenty-four, and I work as an engineer at the firm."),
    ("Olga", "forty-one, and I manage the office and its supplies."),
    ("Marek", "twenty-seven, and I joined two weeks ago in sales."),
):
    (_RESIDENT_DIR / f"{_name.lower()}.md").write_text(
        f"I am {_name}, {_role}\n", encoding="utf-8"
    )


def smoke(**changes: Any) -> ExperimentConfig:
    """Self-contained 5-person legacy clock-mode smoke office with web and learning enabled."""
    given: dict[str, Any] = {
        "name": "smoke",
        "days": 2,
        "llm": {
            "base_url": "${VLLM_BASE_URL}",
            "api_key_env": "VLLM_API_KEY",
            "model": "qwen3.8-27b-uncensored-fp8",
            "max_concurrency": 11,
            "replicas": 1,
            "max_retries": 1,
            "context_window": 262144,
        },
        "runtime": {
            "reasoning_effort": "low",
            "compaction_threshold": 32000,
            "kept_tokens": 12000,
        },
        "residents": [
            {"name": name, "background": str(_RESIDENT_DIR / f"{name.lower()}.md")}
            for name in NAMES
        ],
        "office": {
            "currency": "$",
            "start_date": "2026-03-02",
            "hours": {"opens": "08:30", "closes": "18:00", "notice_minutes": 15},
            "rooms": [
                {"id": "main-room", "name": "the main room"},
                {"id": "kitchen", "name": "the kitchen", "holds": "shelf"},
                {"id": "supply-room", "name": "the supply room", "holds": "supplies"},
                {"id": "directors-room", "name": "the director's room"},
            ],
            "walk_minutes": 1,
            "people": [
                {
                    "name": "Tomas",
                    "chair": "director",
                    "desk": "directors-room",
                    "money": 160,
                    "at_desk": 40,
                    "likes": ["Mei"],
                },
                {
                    "name": "Mei",
                    "chair": "lead-engineer",
                    "desk": "main-room",
                    "money": 160,
                    "at_desk": 40,
                    "likes": ["Tomas", "Aisha"],
                },
                {
                    "name": "Aisha",
                    "chair": "engineer",
                    "desk": "main-room",
                    "money": 160,
                    "at_desk": 40,
                    "likes": ["Mei", "Olga"],
                },
                {
                    "name": "Olga",
                    "chair": "office-manager",
                    "desk": "main-room",
                    "money": 160,
                    "at_desk": 40,
                    "likes": ["Tomas"],
                },
                {
                    "name": "Marek",
                    "chair": "sales",
                    "desk": "main-room",
                    "money": 30,
                    "at_desk": 10,
                    "newcomer": True,
                },
            ],
            "things": [
                {"id": "coffee", "name": "a coffee", "price": 2},
                {"id": "stapler", "name": "a stapler"},
            ],
            "shelf": {"coffee": 24},
            "supplies": {"stapler": 3},
            "firm": {
                "account": 300,
                "petty_cash": 150,
                "share": 0.1,
                "leader_share": 0.2,
                "salary": 60,
            },
            "requests": {"directory": str(REQUESTS.relative_to(PROJECT_ROOT))},
            "silence_minutes": 15,
            "clock": {
                "speed_idle": 240,
                "speed_busy_one": 32,
                "speed_busy_all": 8,
                "idle_minutes": 60,
            },
            "web": {"enabled": True, "searches_a_day": 20, "pages_a_day": 40},
        },
        "learning": {
            "enabled": True,
            "keep_per_night": 8,
            "choice_steps": 24,
            "trainer": {
                "python": sys.executable,
                "base": "/models/base",
                "gpus": [6, 7],
                "gpus_at_once": 2,
                "free_gib": 38.0,
            },
        },
    }
    return ExperimentConfig.model_validate(given).model_copy(update=changes)
