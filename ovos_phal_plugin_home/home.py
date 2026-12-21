"""The home: what every brand sees, merged into one, with the user's own names.

Nothing here talks to a bus or a hub – it's the model and the rules (SPEC.md
parts 1 and 2), so it can be tested on its own.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Optional

from . import match
from .brand import CONTRACT, SETTABLE, BrandHome

#: events and how serious they are (SPEC.md 2.4); anything else is "info"
SEVERITY = {
    "leak.detected": "alarm",
    "smoke.detected": "alarm",
    "battery.low": "notice",
    "device.unavailable": "notice",
    "device.available": "notice",
}

#: state fields a relative change ("turn it down") can be given for
RELATIVE = {"brightness", "position", "target_temperature", "color_temp"}


def slug(name: str) -> str:
    return "-".join(match.words(name)) or "room"


def full(brand: str, native: str) -> str:
    return f"{brand}:{native}"


def split_id(full_id: str) -> tuple[str, str]:
    brand, _, native = full_id.partition(":")
    return brand, native


class HomeError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class Home:
    def __init__(self, folder: Optional[Path] = None):
        self.folder = Path(folder) if folder else None
        self.brands: dict[str, BrandHome] = {}
        self.overrides = self._load()
        self.rooms: dict[str, dict] = {}
        self.devices: dict[str, dict] = {}
        self.scenes: dict[str, dict] = {}
        self.people: dict[str, dict] = {}
        self.rebuild()

    # ---- the user's own changes, kept between restarts ----------------------

    def _load(self) -> dict:
        data: dict = {}
        if self.folder:
            try:
                data = json.loads((self.folder / "home.json").read_text())
            except (OSError, ValueError):
                data = {}
        for key in ("devices", "rooms", "room_map", "sites", "announce"):
            data.setdefault(key, {})
        return data

    def _save(self) -> None:
        if not self.folder:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "home.json"
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.overrides, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)

    # ---- what the brands report ---------------------------------------------

    def set_brand_home(self, brand: str, home: BrandHome) -> None:
        self.brands[brand] = copy.deepcopy(home)
        self.rebuild()

    def remove_brand(self, brand: str) -> None:
        if self.brands.pop(brand, None) is not None:
            self.rebuild()

    def apply_update(self, brand: str, update: dict) -> Optional[dict]:
        """A device changed; returns the change as it goes on the bus."""
        bh = self.brands.get(brand)
        if not bh:
            return None
        dev = next((d for d in bh.devices if d.id == update.get("id")), None)
        if dev is None:
            return None
        out: dict[str, Any] = {"id": full(brand, dev.id)}
        if update.get("state"):
            dev.state.update(update["state"])
            out["state"] = dict(update["state"])
        if "available" in update:
            dev.available = bool(update["available"])
            out["available"] = dev.available
        merged = self.devices.get(out["id"])
        if merged is not None:
            merged["state"] = copy.deepcopy(dev.state)
            merged["available"] = dev.available
        return out

    # ---- merging ------------------------------------------------------------

    def rebuild(self) -> None:
        ov = self.overrides
        rooms: dict[str, dict] = {}
        brand_room: dict[str, str] = {}   # "<brand>:<room>" -> home room id

        for brand, bh in sorted(self.brands.items()):
            for r in bh.rooms:
                fid = full(brand, r.id)
                hid = ov["room_map"].get(fid) or f"home:{slug(r.name)}"
                room = rooms.setdefault(hid, {"id": hid, "name": r.name, "aliases": [], "sources": [],
                                              "brand_aliases": []})
                room["sources"].append(fid)
                room["brand_aliases"] += list(getattr(r, "aliases", []))
                brand_room[fid] = hid

        for hid, o in ov["rooms"].items():
            if o.get("created") and hid not in rooms:
                rooms[hid] = {"id": hid, "name": o.get("name", hid), "aliases": [], "sources": []}
        for hid, room in rooms.items():
            o = ov["rooms"].get(hid, {})
            room["name"] = o.get("name") or room["name"]
            room["aliases"] = list(dict.fromkeys([*room.pop("brand_aliases", []), *o.get("aliases", [])]))

        devices: dict[str, dict] = {}
        scenes: dict[str, dict] = {}
        for brand, bh in sorted(self.brands.items()):
            for d in bh.devices:
                fid = full(brand, d.id)
                o = ov["devices"].get(fid, {})
                room = o.get("room")
                if room not in rooms:
                    room = brand_room.get(full(brand, d.room)) if d.room else None
                devices[fid] = {
                    "id": fid, "brand": brand,
                    "name": o.get("name") or d.name,
                    "aliases": list(dict.fromkeys([*getattr(d, "aliases", []), *o.get("aliases", [])])),
                    "room": room, "kind": d.kind,
                    "capabilities": copy.deepcopy(d.capabilities),
                    "state": copy.deepcopy(d.state),
                    "available": d.available,
                }
            for s in bh.scenes:
                fid = full(brand, s.id)
                scenes[fid] = {"id": fid, "brand": brand, "name": s.name,
                               "aliases": list(dict.fromkeys(getattr(s, "aliases", []) or [])),
                               "room": brand_room.get(full(brand, s.room)) if s.room else None}

        self.rooms, self.devices, self.scenes = rooms, devices, scenes
        self.people = self._merge_people()

    def _merge_people(self) -> dict:
        """The people the brands know, one per name: home if any brand says so,
        away if those that know all say so. Home or away - never where."""
        people: dict[str, dict] = {}
        for brand, bh in sorted(self.brands.items()):
            for p in getattr(bh, "people", None) or []:
                if not p.name:
                    continue
                pid = f"person:{slug(p.name)}"
                person = people.setdefault(pid, {"id": pid, "name": p.name, "aliases": [], "home": None,
                                                 "since": None, "sources": []})
                person["sources"].append(full(brand, p.id))
                person["aliases"] = list(dict.fromkeys([*person["aliases"], *(p.aliases or [])]))
                if p.home is None:
                    continue
                if person["home"] is None or (p.home and not person["home"]):
                    person["home"], person["since"] = bool(p.home), p.since
                elif bool(p.home) == person["home"] and p.since and (person["since"] or 0) < p.since:
                    person["since"] = p.since
        return people

    def people_moved(self, before: dict) -> list[tuple[str, dict]]:
        """Who came home or left since `before` (an earlier self.people)."""
        moved = []
        for pid, p in self.people.items():
            was = (before.get(pid) or {}).get("home")
            if was is not None and p["home"] is not None and was != p["home"]:
                moved.append(("person.arrived" if p["home"] else "person.left", p))
        return moved

    def as_dict(self) -> dict:
        return {
            "rooms": list(self.rooms.values()),
            "devices": list(self.devices.values()),
            "scenes": list(self.scenes.values()),
            "people": copy.deepcopy(list(self.people.values())),
            "sites": copy.deepcopy(self.overrides["sites"]),
            "contract": CONTRACT,
        }

    # ---- finding what the user means (SPEC.md 2.1) --------------------------

    def site_room(self, site_id: Optional[str]) -> Optional[str]:
        room = self.overrides["sites"].get(site_id or "", {}).get("room")
        return room if room in self.rooms else None

    def _names(self, thing: dict) -> list[str]:
        return [thing["name"], *thing.get("aliases", [])]

    def _search(self, q: list[str], kind: Optional[str], rooms: Optional[list[str]]):
        found: list[tuple[float, str, str]] = []
        for d in self.devices.values():
            if kind and d["kind"] != kind:
                continue
            if rooms and d["room"] not in rooms:
                continue
            s = match.score(q, self._names(d))
            if s >= match.THRESHOLD:
                found.append((s, d["id"], "device"))
        if not kind or kind == "scene":
            for sc in self.scenes.values():
                if rooms and sc["room"] not in rooms:
                    continue
                s = match.score(q, self._names(sc))
                if s >= match.THRESHOLD:
                    found.append((s, sc["id"], "scene"))
        return sorted(found, key=lambda f: -f[0])

    def find(self, text: str = "", kind: Optional[str] = None, site_id: Optional[str] = None) -> dict:
        q = match.words(text)
        here = self.site_room(site_id)

        said_rooms = [r["id"] for r in self.rooms.values() if q and match.mentioned(q, self._names(r))]
        # the whole thing may be a name that only looks like a room is in it
        # ("garagelys" is a lamp, not the garage)
        whole = self._search(q, kind, None) if said_rooms else []
        if whole and whole[0][0] >= 0.95:
            said_rooms = []
        if said_rooms:
            for rid in said_rooms:
                q = match.without(q, self._names(self.rooms[rid]))
        room_only = said_rooms or ([here] if here else [])

        def room_answer(rid):
            return {"ok": True, "match": rid, "type": "room", "candidates": []}

        if not q:
            if len(said_rooms) == 1 or (not said_rooms and here):
                return room_answer(room_only[0])
            return {"ok": True, "match": None, "type": None,
                    "candidates": [self._candidate(rid, "room") for rid in said_rooms]}

        found = self._search(q, kind, said_rooms or None)

        if not found:
            # "turn off the light": a kind and no name – the room it was said in
            if kind and (len(said_rooms) == 1 or (not said_rooms and here)):
                return room_answer(room_only[0])
            return {"ok": True, "match": None, "type": None, "candidates": []}

        if not said_rooms and here:
            local = [f for f in found if self._room_of(f[1], f[2]) == here]
            if local:
                found = local

        found.sort(key=lambda f: -f[0])
        best = found[0]
        # a name said exactly as it is ("varmen i bilen" is the button's alias)
        # beats one that only fits part of what was said ("bilen")
        exact = best[0] >= match.EXACT > found[1][0] if len(found) > 1 else False
        if len(found) == 1 or exact or best[0] - found[1][0] >= match.MARGIN:
            return {"ok": True, "match": best[1], "type": best[2], "candidates": []}
        close = [f for f in found if best[0] - f[0] < match.MARGIN][:5]
        return {"ok": True, "match": None, "type": None,
                "candidates": [self._candidate(f[1], f[2]) for f in close]}

    def _room_of(self, thing_id: str, type_: str) -> Optional[str]:
        table = self.devices if type_ == "device" else self.scenes
        return table.get(thing_id, {}).get("room")

    def _candidate(self, thing_id: str, type_: str) -> dict:
        if type_ == "room":
            return {"id": thing_id, "type": "room", "name": self.rooms[thing_id]["name"]}
        table = self.devices if type_ == "device" else self.scenes
        t = table[thing_id]
        return {"id": thing_id, "type": type_, "name": t["name"], "room": t["room"]}

    # ---- commands (SPEC.md 2.2) ---------------------------------------------

    def targets(self, target: dict) -> tuple[list[str], bool]:
        """(device ids, explicit) for a target; explicit = named one by one."""
        if not isinstance(target, dict):
            raise HomeError("bad_request", "target must be an object")
        kind = target.get("kind")
        if target.get("devices"):
            return list(target["devices"]), True
        if target.get("rooms"):
            rooms = set(target["rooms"])
            unknown = rooms - set(self.rooms)
            if unknown:
                raise HomeError("unknown_room", ", ".join(sorted(unknown)))
            ids = [d["id"] for d in self.devices.values() if d["room"] in rooms]
        elif target.get("all"):
            ids = list(self.devices)
        else:
            raise HomeError("bad_request", "target needs devices, rooms or all")
        if kind:
            ids = [i for i in ids if self.devices[i]["kind"] == kind]
        return ids, False

    def plan(self, target: dict, set_: Optional[dict] = None, change: Optional[dict] = None):
        """Work out what to ask each brand.

        Returns ({brand: {native id: values}}, [results already known]).
        """
        set_, change = dict(set_ or {}), dict(change or {})
        for key in list(set_) + list(change):
            if key not in SETTABLE:
                raise HomeError("bad_request", f"{key} can't be set")
        for key, val in change.items():
            if key not in RELATIVE or not isinstance(val, (int, float)):
                raise HomeError("bad_request", f"{key} can't be changed relatively")
        if not set_ and not change:
            raise HomeError("bad_request", "nothing to set")

        ids, explicit = self.targets(target)
        plan: dict[str, dict[str, dict]] = {}
        results: list[dict] = []
        for did in ids:
            d = self.devices.get(did)
            if d is None:
                results.append({"id": did, "ok": False, "error": "unknown_device"})
                continue
            values = self._values(d, set_, change)
            if values is None or not {SETTABLE[k] for k in values} <= set(d["capabilities"]):
                if explicit:
                    results.append({"id": did, "ok": False, "error": "not_supported"})
                continue
            if not d["available"]:
                results.append({"id": did, "ok": False, "error": "unavailable"})
                continue
            brand, native = split_id(did)
            plan.setdefault(brand, {})[native] = values
        return plan, results

    def _values(self, d: dict, set_: dict, change: dict) -> Optional[dict]:
        """Absolute values for one device, or None if it can't take them."""
        caps, state = d["capabilities"], d["state"]
        values = dict(set_)
        for key, delta in change.items():
            if key in values:
                continue
            current = state.get(key)
            if not isinstance(current, (int, float)):
                return None             # nothing to change from
            values[key] = current + delta
        for key, val in list(values.items()):
            cap = caps.get(SETTABLE.get(key, ""), {}) or {}
            if key == "brightness":
                if val <= 0:
                    values.pop(key)
                    values["on"] = False
                    continue
                values[key] = int(round(min(100, val)))
            elif key == "position":
                values[key] = int(round(max(0, min(100, val))))
            elif key in ("target_temperature", "color_temp"):
                lo, hi = cap.get("min"), cap.get("max")
                if lo is not None:
                    val = max(lo, val)
                if hi is not None:
                    val = min(hi, val)
                values[key] = round(val, 1) if key == "target_temperature" else int(round(val))
        # asking for light means asking for it to be on
        if ("brightness" in values or "color" in values or "color_temp" in values) \
                and "on" not in values and "on_off" in caps:
            values["on"] = True
        return values

    def scene(self, scene_id: str) -> tuple[str, str]:
        if scene_id not in self.scenes:
            raise HomeError("unknown_scene", scene_id)
        return split_id(scene_id)

    # ---- events (SPEC.md 2.4) -----------------------------------------------

    def enrich_event(self, brand: str, event: dict) -> dict:
        etype = str(event.get("type", ""))
        device = full(brand, event["device"]) if event.get("device") else None
        severity = SEVERITY.get(etype, "info")
        if severity == "alarm":
            announce, quiet = True, []
        else:
            announce = bool(self.overrides["announce"].get(etype, False))
            quiet = sorted(s for s, o in self.overrides["sites"].items() if o.get("announce") is False)
        return {
            "type": etype,
            "device": device,
            "room": self.devices.get(device or "", {}).get("room"),
            "severity": severity,
            "announce": announce,
            "quiet_sites": quiet if announce else [],
            "data": dict(event.get("data") or {}),
        }

    # ---- the control panel (SPEC.md 2.5) ------------------------------------

    def update_room(self, room_id: Optional[str], name: Optional[str] = None,
                    aliases: Optional[list] = None, merge_with: Optional[str] = None,
                    split: bool = False) -> str:
        ov = self.overrides
        if room_id is None:                         # a new room, for devices without one
            if not name:
                raise HomeError("bad_request", "a new room needs a name")
            room_id = f"home:{slug(name)}"
            if room_id in self.rooms:
                raise HomeError("exists", room_id)
            ov["rooms"][room_id] = {"created": True, "name": name}
        elif room_id not in self.rooms:
            raise HomeError("unknown_room", room_id)
        o = ov["rooms"].setdefault(room_id, {})
        if name:
            o["name"] = name
        if aliases is not None:
            o["aliases"] = [a for a in aliases if a]
        sources = self.rooms.get(room_id, {}).get("sources", [])
        if merge_with:
            if merge_with not in self.rooms:
                raise HomeError("unknown_room", merge_with)
            for src in sources:
                ov["room_map"][src] = merge_with
            for dev in ov["devices"].values():
                if dev.get("room") == room_id:
                    dev["room"] = merge_with
        if split:
            for src in sources[1:]:
                ov["room_map"][src] = f"{room_id}-{split_id(src)[0]}"
        self._save()
        self.rebuild()
        return room_id

    def update_device(self, device_id: str, name: Optional[str] = None,
                      aliases: Optional[list] = None, room: Optional[str] = "") -> None:
        if device_id not in self.devices:
            raise HomeError("unknown_device", device_id)
        o = self.overrides["devices"].setdefault(device_id, {})
        if name:
            o["name"] = name
        if aliases is not None:
            o["aliases"] = [a for a in aliases if a]
        if room != "":
            if room is not None and room not in self.rooms:
                raise HomeError("unknown_room", room)
            o["room"] = room
        self._save()
        self.rebuild()

    def add_alias(self, device_id: str, alias: str) -> None:
        """Remember what the user called it, so the question isn't asked again."""
        if device_id not in self.devices:
            raise HomeError("unknown_device", device_id)
        current = self.overrides["devices"].get(device_id, {}).get("aliases", [])
        if alias and alias not in self.devices[device_id]["aliases"]:
            self.update_device(device_id, aliases=[*current, alias])

    def update_site(self, site_id: str, room: Optional[str] = "", announce: Optional[bool] = None) -> None:
        if not site_id:
            raise HomeError("bad_request", "site_id missing")
        o = self.overrides["sites"].setdefault(site_id, {})
        if room != "":
            if room is not None and room not in self.rooms:
                raise HomeError("unknown_room", room)
            o["room"] = room
        if announce is not None:
            o["announce"] = bool(announce)
        self._save()

    def saw_site(self, site_id: Optional[str]) -> bool:
        """An OVOS device spoke to the home: list it for the panel."""
        if not site_id or site_id == "unknown" or site_id in self.overrides["sites"]:
            return False
        self.overrides["sites"][site_id] = {}
        self._save()
        return True

    def update_announce(self, rules: dict) -> None:
        if not isinstance(rules, dict):
            raise HomeError("bad_request", "rules must be {event type: true|false}")
        for etype, on in rules.items():
            if SEVERITY.get(etype) == "alarm":
                continue                            # alarms are always said
            self.overrides["announce"][etype] = bool(on)
        self._save()
