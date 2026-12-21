"""What the control panel's page "Home" asks (controlpanel.json).

The page is data in controlpanel.json, drawn by ovos-control-panel; these are
the answers it reads, shaped as its lists and forms want them: flat rows
with text, never ids for a person to read. Everything here goes through the
same Home as the rest of the contract.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .brand import SETTING_FIELDS

LOCALE = Path(__file__).parent / "locale"

#: the events the user can have said out loud (alarms are always said)
ANNOUNCE = {
    "contact_opened": "contact.opened",
    "motion_detected": "motion.detected",
    "button_pressed": "button.pressed",
    "battery_low": "battery.low",
    "device_unavailable": "device.unavailable",
}

UNITS = [
    ("brightness", "{} %"), ("position", "{} %"), ("temperature", "{} °C"),
    ("target_temperature", "→ {} °C"), ("humidity", "{} %"), ("pm25", "{} µg/m³"),
    ("co2", "{} ppm"), ("power", "{} W"), ("battery", "🔋 {} %"), ("range", "{} km"),
    ("soil_moisture", "🪴 {} %"), ("price", "{} /kWh"),
]


def _num(v):
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def summary(device: dict) -> str:
    """The state in numbers and units – the same in every language."""
    state = device.get("state", {})
    parts = []
    for key, fmt in UNITS:
        v = state.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if key == "brightness" and state.get("on") is False:
                continue
            parts.append(fmt.format(_num(round(v, 1))))
    return " · ".join(parts)


def words(device: dict) -> dict:
    """The state that needs words, as values for the page's labels."""
    s, caps = device.get("state", {}), device.get("capabilities", {})
    out = {"power": "", "open": "", "alarm": "", "mode": ""}
    if "on_off" in caps and isinstance(s.get("on"), bool):
        out["power"] = "on" if s["on"] else "off"
    if "contact" in caps and isinstance(s.get("open"), bool):
        out["open"] = "open" if s["open"] else "closed"
    if s.get("leak") is True:
        out["alarm"] = "leak"
    elif s.get("smoke") is True:
        out["alarm"] = "smoke"
    elif s.get("motion") is True:
        out["alarm"] = "motion"
    if "heating" in caps and s.get("heating") in ("heat", "off", "auto"):
        out["mode"] = s["heating"]
    if not device.get("available", True):
        out["power"] = "gone"
    return out


@lru_cache(maxsize=None)
def page_words(lang: str) -> dict:
    """The page's strings in a language (the closest there is), for answers that are text."""
    lang = (lang or "en-US").replace("_", "-").lower()
    folders = {p.name.lower(): p for p in LOCALE.iterdir() if p.is_dir()}
    folder = folders.get(lang) or next((p for n, p in folders.items() if n.split("-")[0] == lang.split("-")[0]),
                                       folders["en-us"])
    words = json.loads((folders["en-us"] / "controlpanel.json").read_text(encoding="utf-8"))
    words.update(json.loads((folder / "controlpanel.json").read_text(encoding="utf-8")))
    return words


def house_lang() -> str:
    try:
        from ovos_config import Configuration
        return Configuration().get("lang") or "en-US"
    except Exception:  # noqa: BLE001 - no ovos-config
        return "en-US"


class Panel:
    """The page's answers, from the manager's home and brands."""

    def __init__(self, plugin):
        self.plugin = plugin

    @property
    def home(self):
        return self.plugin.home

    def _room_name(self, room_id: Optional[str]) -> str:
        room = self.home.rooms.get(room_id or "")
        return room["name"] if room else ""

    def status(self) -> dict:
        brands = self.plugin._brands_list()
        return {
            "brands": len(brands),
            "devices": len(self.home.devices),
            "rooms": len(self.home.rooms),
            # a brand not set up is one for equipment the house doesn't have, not a problem
            "problems": [b["display_name"] for b in brands if b["status"] == "error"],
            "empty": not brands,
        }

    def brands(self) -> dict:
        # what the house is connected to first, then the rest to choose from
        rank = {"ok": 0, "error": 1, "starting": 2}
        items = []
        for b in sorted(self.plugin._brands_list(),
                        key=lambda b: (rank.get(b["status"], 3), b["display_name"].casefold())):
            items.append({
                "id": b["name"], "name": b["display_name"], "status": b["status"],
                "can_pair": b["pairs"] and not b["paired"],
                "can_unpair": b["paired"] and (b["pairs"] or bool(b["settings"])),
                # "In the house: <hosts>" only when there are hosts to say
                "net": "internet" if b["needs_internet"] else "lan" if b["hosts"] else "",
                "hosts": ", ".join(b["hosts"]),
            })
        return {"items": items}

    def devices(self) -> dict:
        items = []
        for d in sorted(self.home.devices.values(),
                        key=lambda d: (self._room_name(d["room"]).casefold() or "~", d["name"].casefold())):
            items.append({
                "id": d["id"], "name": d["name"], "room": self._room_name(d["room"]) or "–",
                "kind": d["kind"], "summary": summary(d), **words(d),
                "toggle": "on_off" in d["capabilities"] and d["available"],
                "aliases": ", ".join(d["aliases"]),
            })
        return {"items": items}

    def rooms(self) -> dict:
        count: dict[str, int] = {}
        for d in self.home.devices.values():
            count[d["room"]] = count.get(d["room"], 0) + 1
        items = [{"id": r["id"], "name": r["name"], "devices": count.get(r["id"], 0),
                  "aliases": ", ".join(r["aliases"])}
                 for r in sorted(self.home.rooms.values(), key=lambda r: r["name"].casefold())]
        return {"items": items}

    def sites(self) -> dict:
        items = []
        for site, o in sorted(self.home.overrides["sites"].items()):
            items.append({"id": site, "room": self._room_name(o.get("room")) or "–",
                          "announce": "off" if o.get("announce") is False else "on"})
        return {"items": items}

    def options(self, what: str) -> dict:
        if what == "devices":
            return {"items": [{"value": d["id"], "label": f'{d["name"]} ({self._room_name(d["room"]) or "–"})'}
                              for d in self.devices_sorted()]}
        if what == "rooms":
            return {"items": [{"value": "", "label": "–"}]
                    + [{"value": r["id"], "label": r["name"]} for r in
                       sorted(self.home.rooms.values(), key=lambda r: r["name"].casefold())]}
        if what == "brands":
            # the brands set up on this form, each with what it needs filled in
            words = page_words(house_lang())
            items = []
            for b in self.plugin.brands.values():
                if not b.settings:
                    continue
                need = ", ".join(words[f"home.connect.need.{f}"] for f in SETTING_FIELDS if f in b.settings)
                items.append({"value": b.name, "label": f"{b.display_name or b.name} ({need})"})
            return {"items": sorted(items, key=lambda i: i["label"].casefold())}
        if what == "sites":
            return {"items": [{"value": s, "label": s} for s in sorted(self.home.overrides["sites"])]}
        return {"items": []}

    def devices_sorted(self):
        return sorted(self.home.devices.values(), key=lambda d: d["name"].casefold())

    def announce(self) -> dict:
        rules = self.home.overrides["announce"]
        return {field: bool(rules.get(etype, False)) for field, etype in ANNOUNCE.items()}

    def set_announce(self, data: dict) -> None:
        self.home.update_announce({etype: bool(data.get(field)) for field, etype in ANNOUNCE.items()
                                   if field in data})
