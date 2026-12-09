"""What every test shares: none runs a file of this repository as a night's `release` or
`restore`. The experiment's own configuration names there the scripts that stop and start the
real model server (`experiments/configs/learning.yaml`), relative to the repository's root, and a
test that lived a night on that configuration would otherwise run them, against the real server
when the shell holds its address. Here a night's commands are run from an empty directory
instead, where those are not found and the night fails; the nights' tests name stand-ins by
absolute paths (`tests.support.handover`)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import learning.night


@pytest.fixture(autouse=True, scope="session")
def no_command_of_the_repository(tmp_path_factory) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(learning.night, "ROOT", tmp_path_factory.mktemp("no-repository"))
        yield
