"""The brand API: what an ovos-home-plugin-<brand> implements.

A brand is a small class, found by the manager through the entry point group
``opm.home``. It talks to one kind of hub or device on the LAN and reports
the home it sees in the shapes of the contract (SPEC.md, part 1), with its
own ids – the manager adds the ``<brand>:`` prefix.

    class DemoBrand(HomeBrand):
        name = "demo"
        display_name = "Demo house"

        async def get_home(self) -> BrandHome: ...
        async def set(self, changes, transition_ms=None) -> list[Result]: ...

Push, don't poll, where the hub can: call ``self.update(...)`` when a device
changes, ``self.event(...)`` when something happens, ``self.home_changed()``
when devices, rooms or scenes come or go. (``_on_update``, ``_on_event`` and
``_on_home_changed`` are the manager's: don't name methods of your own so.)
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

#: entry point group brands are found in
ENTRY_POINT_GROUP = "opm.home"

#: the version of the contract this package speaks
CONTRACT = "0.1"

#: kinds of device (SPEC.md 1.3)
KINDS = {"light", "outlet", "switch", "blind", "climate", "air_purifier", "fan",
         "sensor", "button", "vacuum", "plant", "weather", "other"}

#: settable state field -> the capability a device needs for it (SPEC.md 1.4)
SETTABLE = {
    "on": "on_off",
    "brightness": "brightness",
    "color_temp": "color_temp",
    "color": "color",
    "position": "position",
    "mode": "mode",
    "target_temperature": "target_temperature",
    "heating": "heating",
}

#: capabilities that are only read
READ_ONLY = {"temperature", "humidity", "pm25", "co2", "voc", "illuminance", "contact",
             "motion", "leak", "smoke", "battery", "power", "energy", "button",
             "charging", "plugged", "range", "soil_moisture", "thirsty", "price", "condition"}

CAPABILITIES = set(SETTABLE.values()) | READ_ONLY

#: the fields of the panel's form "Connect a brand" (SPEC.md 3.3)
SETTING_FIELDS = ("address", "user", "key")


@dataclass
class Room:
    id: str
    name: str
    aliases: list[str] = field(default_factory=list)


@dataclass
class Device:
    id: str
    name: str
    kind: str
    capabilities: dict[str, dict] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    room: Optional[str] = None          # the brand's own room id
    available: bool = True
    aliases: list[str] = field(default_factory=list)   # other names the brand knows it by


@dataclass
class Scene:
    id: str
    name: str
    room: Optional[str] = None
    aliases: list[str] = field(default_factory=list)   # other names the brand knows it by


@dataclass
class Person:
    """Someone the brand knows is home or away - nothing more: never where."""
    id: str
    name: str
    home: Optional[bool] = None          # None: the brand doesn't know now
    since: Optional[float] = None        # when it last changed (epoch seconds)
    aliases: list[str] = field(default_factory=list)


@dataclass
class BrandHome:
    rooms: list[Room] = field(default_factory=list)
    devices: list[Device] = field(default_factory=list)
    scenes: list[Scene] = field(default_factory=list)
    people: list[Person] = field(default_factory=list)


@dataclass
class Result:
    id: str
    ok: bool = True
    error: Optional[str] = None         # an error code: not_supported, unavailable, brand_error…

    def as_dict(self) -> dict:
        d = {"id": self.id, "ok": self.ok}
        if self.error:
            d["error"] = self.error
        return d


@dataclass
class FoundHub:
    id: str
    name: str
    host: str = ""
    paired: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


class BrandError(Exception):
    """Raised by a brand when the hub refuses or can't be reached."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class BrandStorage:
    """Where a brand keeps its keys and tokens – never in mycroft.conf.

    One JSON file per brand in the manager's data folder, readable only by
    the user OVOS runs as.
    """

    def __init__(self, folder: Path, brand: str):
        self.path = Path(folder) / "brands" / f"{brand}.json"

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, key: str, default=None):
        return self.load().get(key, default)

    def set(self, key: str, value) -> None:
        data = self.load()
        data[key] = value
        self.save(data)

    def delete(self, key: str) -> None:
        data = self.load()
        if data.pop(key, None) is not None:
            self.save(data)


class HomeBrand:
    """Base class for a brand. Override what the brand can do."""

    #: the <brand> in ids – short, lower case, no colon
    name: str = ""
    #: shown in the control panel
    display_name: str = ""
    #: True if the brand needs the internet (a cloud API) – shown in the panel
    needs_internet: bool = False
    #: True if the brand pairs with a hub (press a button, enter a code)
    pairs: bool = False
    #: what the user fills in on the panel's form "Connect a brand": its field
    #: (address, user, key – see SETTING_FIELDS) -> the brand's setting, e.g.
    #: {"address": "url", "key": "token"}. Kept in BrandStorage, never in
    #: mycroft.conf; read it with self.setting("url").
    settings: dict[str, str] = {}

    def __init__(self, config: Optional[dict] = None, storage: Optional[BrandStorage] = None):
        self.config = config or {}
        self.storage = storage
        self._on_update: Callable[[str, list[dict]], None] = lambda brand, updates: None
        self._on_event: Callable[[str, dict], None] = lambda brand, event: None
        self._on_home_changed: Callable[[str], None] = lambda brand: None

    def setting(self, name: str, default: Any = "") -> Any:
        """A setting: from mycroft.conf if it is there, else what was filled in on the panel's page."""
        value = self.config.get(name)
        if value in (None, "") and self.storage is not None:
            value = self.storage.get(name)
        return default if value in (None, "") else value

    # ---- what the brand tells the manager -------------------------------

    def update(self, device_id: str, state: Optional[dict] = None,
               available: Optional[bool] = None) -> None:
        """A device changed: only the state fields that changed."""
        u: dict[str, Any] = {"id": device_id}
        if state:
            u["state"] = state
        if available is not None:
            u["available"] = available
        self._on_update(self.name, [u])

    def event(self, type: str, device_id: Optional[str] = None, data: Optional[dict] = None) -> None:
        """Something happened – a type from SPEC.md 2.4."""
        self._on_event(self.name, {"type": type, "device": device_id, "data": data or {}})

    def home_changed(self) -> None:
        """Devices, rooms or scenes came or went: the manager asks get_home() again."""
        self._on_home_changed(self.name)

    # ---- what the manager asks the brand ----------------------------------

    async def start(self) -> None:
        """Connect and subscribe to the hub's events."""

    async def stop(self) -> None:
        """Disconnect."""

    @property
    def hosts(self) -> list[str]:
        """The hosts the brand talks to, for netpolicy/Guardian."""
        return []

    @property
    def paired(self) -> bool:
        """True when the brand has what it needs to talk to its hub."""
        return not self.pairs

    async def discover(self) -> list[FoundHub]:
        return []

    async def pair(self, hub_id: str, progress: Callable[[str], None]) -> None:
        """Pair with a hub; call progress("press_button") etc. on the way."""
        raise BrandError("not_supported", f"{self.name} doesn't pair")

    async def unpair(self, hub_id: str) -> None:
        raise BrandError("not_supported", f"{self.name} doesn't pair")

    async def get_home(self) -> BrandHome:
        raise NotImplementedError

    async def set(self, changes: dict[str, dict], transition_ms: Optional[int] = None) -> list[Result]:
        """Set state on devices: {device id: {"on": True, "brightness": 40}}.

        Values are absolute, checked against the device's capabilities and in
        the contract's units – the manager has already worked out relative
        changes ("turn it down") and what the device can do.
        """
        return [Result(i, False, "not_supported") for i in changes]

    async def activate_scene(self, scene_id: str) -> Result:
        return Result(scene_id, False, "not_supported")
