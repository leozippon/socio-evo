"""The configuration of one run: the model endpoint, the runtime's numbers, the office, its
people's backgrounds, the number of working days, the run's seed, and what the people learn at
night.

`llm.base_url` may name an environment variable as `${NAME}`; it is expanded when the client is
built, so that the frozen configuration does not depend on where the server runs.
`llm.context_window`, when it is given, bounds `runtime.compaction_threshold`
(`RuntimeConfig.ceiling`). `learning` is off unless it is enabled (`learning.config`). `seed` is
the run's one seed, which the nights draw by; the office itself draws nothing.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, PositiveInt, model_validator

from agent.runtime import GROWTH_MARGIN, RuntimeConfig
from infrastructure.config import StrictModel
from infrastructure.llm import LLMConfig
from learning.config import LearningConfig
from world.config import Name, OfficeConfig

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Resident(StrictModel):
    """One of the office's people as an agent: its name and its background file, relative to the
    project root (or absolute), written in the first person ("I am Mei, 34, ...")."""

    name: Name
    background: Path

    @property
    def background_path(self) -> Path:
        return PROJECT_ROOT / self.background


class ExperimentConfig(StrictModel):
    name: str = Field(pattern=r"^[\w.-]+$", description="the run directory's name")
    llm: LLMConfig
    runtime: RuntimeConfig
    office: OfficeConfig
    residents: tuple[Resident, ...] = Field(min_length=1)
    days: PositiveInt = Field(description="the working days the run lives")
    seed: int
    learning: LearningConfig = LearningConfig()

    @model_validator(mode="after")
    def _consistent(self) -> ExperimentConfig:
        names = [resident.name for resident in self.residents]
        office = [person.name for person in self.office.people]
        if len(set(names)) != len(names) or set(names) != set(office):
            raise ValueError(f"residents {names} are not exactly the office's people {office}")
        window, threshold = self.llm.context_window, self.runtime.compaction_threshold
        if window is not None and threshold > (ceiling := self.runtime.ceiling(window)):
            raise ValueError(
                f"runtime.compaction_threshold {threshold} is above {ceiling}, the most that "
                f"llm.context_window {window} allows: a context just past the threshold must "
                f"still hold a reply (runtime.reply_max_tokens), the notes "
                f"(runtime.summary_max_tokens) and a margin of {GROWTH_MARGIN} tokens"
            )
        return self
