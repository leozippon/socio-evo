"""The world tests' fixture: offices of `tests.support.offices` on a manual clock, closed after
the test."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.offices import Office, Reads, make_agent_dirs, office_config
from world.clock import ManualClock
from world.config import OfficeConfig
from world.world import World


@pytest.fixture
async def make_office(tmp_path):
    offices: list[Office] = []

    def make(config: OfficeConfig | None = None, root: Path = tmp_path) -> Office:
        config = config or office_config()
        make_agent_dirs(root, config)
        reader = Reads()
        office = Office(World(config, root, reader, clock=ManualClock()), reader)
        offices.append(office)
        return office

    yield make
    for office in offices:
        await office.close()
