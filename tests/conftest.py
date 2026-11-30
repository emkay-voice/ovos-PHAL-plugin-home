"""The package is installed (pip install -e .)."""
import json
import threading

import pytest

from ovos_phal_plugin_home import BrandHome, Device, HomeBrand, Result, Room, Scene


class FakeBus:
    """Enough of a MessageBusClient: on/emit, and a record of what was emitted."""

    def __init__(self):
        self.handlers = {}
        self.emitted = []
        self.lock = threading.Lock()

    def on(self, msg_type, handler):
        self.handlers.setdefault(msg_type, []).append(handler)

    def remove(self, msg_type, handler):
        if handler in self.handlers.get(msg_type, []):
            self.handlers[msg_type].remove(handler)

    def once(self, msg_type, handler):
        self.on(msg_type, handler)

    def emit(self, message):
        json.dumps(message.data)                 # what goes on the bus must be JSON
        with self.lock:
            self.emitted.append(message)
        for h in list(self.handlers.get(message.msg_type, [])):
            h(message)

    def last(self, msg_type):
        with self.lock:
            return next((m for m in reversed(self.emitted) if m.msg_type == msg_type), None)

    def all(self, msg_type):
        with self.lock:
            return [m for m in self.emitted if m.msg_type == msg_type]


LIGHT = {"on_off": {}, "brightness": {}, "color_temp": {"min": 2200, "max": 4000}}


class LampBrand(HomeBrand):
    """A tiny brand for the tests: a few lamps, a sensor, a scene."""
    name = "lamps"
    display_name = "Lamps"

    def __init__(self, config=None, storage=None, rooms=None, devices=None, scenes=None):
        super().__init__(config, storage)
        self.rooms = rooms if rooms is not None else [Room("r1", "Stue"), Room("r2", "Køkken")]
        self.devs = devices if devices is not None else [
            Device("1", "Loftlampe", "light", dict(LIGHT), {"on": False, "brightness": 50, "color_temp": 2700}, "r1"),
            Device("2", "Standerlampe", "light", dict(LIGHT), {"on": True, "brightness": 80, "color_temp": 3000}, "r1"),
            Device("3", "Loftlampe", "light", dict(LIGHT), {"on": False, "brightness": 100, "color_temp": 2700}, "r2"),
            Device("4", "Termometer", "sensor", {"temperature": {}}, {"temperature": 21.5}, "r1"),
        ]
        self.scns = scenes if scenes is not None else [Scene("s1", "Godnat")]
        self.calls = []

    async def get_home(self):
        return BrandHome(list(self.rooms), list(self.devs), list(self.scns))

    async def set(self, changes, transition_ms=None):
        self.calls.append(("set", changes, transition_ms))
        out = []
        for did, values in changes.items():
            dev = next(d for d in self.devs if d.id == did)
            dev.state.update(values)
            self.update(did, values)
            out.append(Result(did))
        return out

    async def activate_scene(self, scene_id):
        self.calls.append(("scene", scene_id))
        return Result(scene_id)


@pytest.fixture
def bus():
    return FakeBus()
