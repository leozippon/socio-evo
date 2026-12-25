"""What the simulation's tests share: the smoke office with the requests of the tests' own
directory in place of the experiment's, so that they do not hang on files that others write."""

from __future__ import annotations

from typing import Any

from experiments.config import PROJECT_ROOT, ExperimentConfig, read
from tests.support.offices import REQUESTS

NAMES = ("Tomas", "Mei", "Aisha", "Olga", "Marek")
"""The smoke office's people, in its order."""


def smoke(**changes: Any) -> ExperimentConfig:
    """The smoke office, which has the web and learns, on the tests' requests."""
    given = read(PROJECT_ROOT / "experiments" / "configs" / "smoke.yaml")
    given["office"]["requests"] = {"directory": str(REQUESTS.relative_to(PROJECT_ROOT))}
    return ExperimentConfig.model_validate(given).model_copy(update=changes)
