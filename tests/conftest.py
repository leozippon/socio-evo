"""What every test shares: none runs a file of this repository as a night's `release` or
`restore`. The experiment's own configuration names there the scripts that stop and start the
real model server (`experiments/configs/learning.yaml`), relative to the repository's root, and a
test that lived a night on that configuration would otherwise run them, against the real server
when the shell holds its address. Here a night's commands are run from an empty directory
instead, where those are not found and the night fails; the nights' tests name stand-ins by
absolute paths (`tests.support.handover`).

The trainer's environment, in which `tests/learning/test_train.py` runs, has not the packages the
nights import, and so can live no night; there is nothing to keep from it."""

from __future__ import annotations

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True, scope="session")
def no_command_of_the_repository(tmp_path_factory) -> Iterator[None]:
    try:
        import learning.night as night
    except ModuleNotFoundError:  # the trainer's environment
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(night, "PROJECT_ROOT", tmp_path_factory.mktemp("no-repository"))
        yield
