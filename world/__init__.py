"""The world of an office: clock, rooms, people and what they can do, things and money and their
holders, requests and the register, regard, and the world log. It knows nothing of the model;
each person reaches it through a `PersonPort`, which implements `agent.port.WorldPort`."""

from world.clock import Clock, ManualClock
from world.config import OfficeConfig
from world.log import KINDS, WorldLog
from world.port import PersonPort
from world.world import World

__all__ = [
    "KINDS",
    "Clock",
    "ManualClock",
    "OfficeConfig",
    "PersonPort",
    "World",
    "WorldLog",
]
