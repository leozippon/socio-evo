"""Reading an experiment's configuration from YAML, where one file may overlay another.

A file that names `base:` (a path relative to the file) is read as an overlay on that base:
mappings are merged key by key, recursively, and every other value (a list, a scalar, null)
replaces the base's. Bases may chain. The arms of the design (`configs/arms/`) and the smoke
office overlay the office (`configs/office.yaml`) through the office that learns
(`configs/learning.yaml`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from infrastructure.config import PROJECT_ROOT, ConfigError, describe_validation_error
from simulation.config import ExperimentConfig

__all__ = ["PROJECT_ROOT", "ExperimentConfig", "load_experiment", "overlay", "read"]


def load_experiment(path: Path) -> ExperimentConfig:
    """The configuration in `path`, over its bases; errors name the file and the key paths."""
    try:
        return ExperimentConfig.model_validate(read(path))
    except ValidationError as error:
        raise ConfigError(f"{path}: {describe_validation_error(error)}") from error


def read(path: Path) -> dict[str, Any]:
    """What `path` holds over its bases, as written: not yet validated."""
    return _read(path.resolve(), ())


def overlay(base: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    """`top` over `base`: mappings merged recursively, anything else replaced."""
    merged = dict(base)
    for key, value in top.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = overlay(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read(path: Path, chain: tuple[Path, ...]) -> dict[str, Any]:
    if path in chain:
        raise ConfigError(f"{path}: its bases lead back to it")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ConfigError(f"{path}: invalid YAML: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: not a mapping")
    base = data.pop("base", None)
    if base is None:
        return data
    return overlay(_read((path.parent / base).resolve(), (*chain, path)), data)
