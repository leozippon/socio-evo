"""The configuration of the nights: how many moments a person may keep, and how its adapter is
fitted. With `enabled` false a run learns nothing, and the rest is unused.

The LoRA settings are those of ops/train/README.md: a small rank on every projection the server
can apply an adapter to (the full-attention, Gated DeltaNet and MLP projections, as
`learning.train` names them), a learning rate usual for LoRA, and `epochs` passes over every
example the person has kept so far, each night's adapter fitted from the base. An example, the
person's turn with its thought, is learnt up to `max_length` tokens: of a longer one the trainer
keeps only the end of the thought, unlearnt, and cuts the answer's tail only when the answer
alone is too long, recording both (`learning.train`); one example a step (`batch_size` 1) keeps
a step within what one GPU holds (`TrainerConfig.step_tokens`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import (
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

from infrastructure.config import StrictModel


class LoraConfig(StrictModel):
    """The adapter's shape and its fitting, as the trainer takes them (`learning.fit`)."""

    rank: PositiveInt = 16
    alpha: PositiveInt = 32
    dropout: float = Field(default=0.05, ge=0, lt=1)
    target_modules: tuple[str, ...] = Field(
        default=(
            *("q_proj", "k_proj", "v_proj", "o_proj"),
            *("in_proj_qkv", "in_proj_z", "out_proj"),
            *("gate_proj", "up_proj", "down_proj"),
        ),
        min_length=1,
    )
    learning_rate: PositiveFloat = 1e-4
    epochs: PositiveInt = 3
    max_length: PositiveInt = 8192
    batch_size: PositiveInt = 1
    seed: NonNegativeInt = 0
    mode: Literal["sft", "dpo"] = "sft"
    dpo_beta: PositiveFloat = 0.5
    dpo_weight: NonNegativeFloat = 1.0
    length_normalize: bool = True


class TrainerConfig(StrictModel):
    """The trainer: the interpreter of its environment (an absolute path, `~` allowed), the base
    model's weights as it loads them, and the GPUs a night's fit may use, as nvidia-smi numbers
    them, in order of preference: a night fits on the first `gpus_at_once` of them that have
    room and that no other fit holds, one trainer process on each (`learning.fit`), since each
    loads the 28 GiB base anew. The most tokens one step of a fit may hold, `batch_size` times
    `max_length` at the longest, is `step_tokens`: about 8,000 on one L20 (ops/train/README.md,
    Memory and time).

    A GPU has room when `free_gib` of it is free. That must cover a fit's peak at its longest
    step, `max_length` tokens, with the CUDA context and what else PyTorch's count leaves out:
    40.4 GiB at 8,000 tokens and about a GiB beside it, for the default `max_length` of 8,192.
    Of the 45 GiB nvidia-smi gives an L20, other jobs may then hold less than 3 GiB. While no
    GPU has room, a night waits for one, up to `patience_minutes`, and then fails, to be resumed:
    six hours, so that a night waits out another job that takes the GPUs for an evening, and a
    run whose GPUs stay taken stops within the day, saying why.

    Where the model server holds the GPUs the fits are to use, a night hands them over and takes
    them back with two commands, each a list of arguments that the night runs from the
    repository's root in the run's environment (`learning.night`): `release` frees the GPUs, by
    stopping the server, and `restore` returns once the server answers again. They are named
    together or not at all, and belong to a night: a fit by itself (`learning.fit`) runs
    neither."""

    python: Path
    base: str = Field(min_length=1)
    gpus: tuple[NonNegativeInt, ...] = Field(min_length=1)
    gpus_at_once: PositiveInt = 2
    step_tokens: PositiveInt = 8192
    free_gib: PositiveFloat = 42.0
    patience_minutes: NonNegativeInt = 360
    release: tuple[str, ...] | None = Field(default=None, min_length=1)
    restore: tuple[str, ...] | None = Field(default=None, min_length=1)

    @property
    def executable(self) -> Path:
        return self.python.expanduser()

    @model_validator(mode="after")
    def _together(self) -> TrainerConfig:
        if (self.release is None) != (self.restore is None):
            raise ValueError("trainer.release and trainer.restore are named together or not at all")
        return self

    @model_validator(mode="after")
    def _once_each(self) -> TrainerConfig:
        if len(set(self.gpus)) != len(self.gpus):
            raise ValueError(f"trainer.gpus {list(self.gpus)} names a GPU more than once")
        return self

    @model_validator(mode="after")
    def _absolute(self) -> TrainerConfig:
        if not self.executable.is_absolute():
            raise ValueError(f"trainer.python {self.python} is not an absolute path")
        return self


class LearningConfig(StrictModel):
    """Whether the people learn at night, at most `keep_per_night` moments a night within a
    choice of at most `choice_steps` replies; counterfactual revision, witnessed desk blowups,
    adapter prefix pre-warming, the adapter's settings and the trainer."""

    enabled: bool = False
    keep_per_night: PositiveInt = 8
    choice_steps: PositiveInt = 24
    allow_revise: bool = True
    include_witnessed: bool = True
    prewarm_adapters: bool = True
    lora: LoraConfig = LoraConfig()
    trainer: TrainerConfig | None = None

    @model_validator(mode="after")
    def _trainer(self) -> LearningConfig:
        if self.enabled and self.trainer is None:
            raise ValueError("learning.trainer is required when learning is enabled")
        lora, trainer = self.lora, self.trainer
        if trainer is not None and lora.batch_size * lora.max_length > trainer.step_tokens:
            raise ValueError(
                f"learning.lora.batch_size {lora.batch_size} times max_length {lora.max_length} "
                f"is more than the {trainer.step_tokens} tokens a step may hold "
                "(learning.trainer.step_tokens)"
            )
        return self
