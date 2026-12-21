"""ovos-PHAL-plugin-home: one home for OpenVoiceOS.

The manager. It loads the installed brands (ovos-home-plugin-<brand>, entry
point group ``opm.home``), merges what they see into one home with the
user's own names and rooms, and speaks the ``ovos.home.*`` contract on the
bus to skills, the control panel and HiveMind satellites. SPEC.md is the
contract; this is the first implementation of it.

Configuration, in mycroft.conf:

    "PHAL": {
      "ovos-PHAL-plugin-home": {
        "brands": {                 # per brand: its settings, plus "enabled"
          "demo": {"enabled": true}
        },
        "timeout": 10               # seconds to wait for a brand to answer
      }
    }
"""
from __future__ import annotations

import asyncio
import threading
from importlib.metadata import entry_points
from pathlib import Path
from typing import Optional

from ovos_bus_client.message import Message
from ovos_plugin_manager.phal import PHALPlugin
from ovos_utils.log import LOG

from .brand import (CONTRACT, ENTRY_POINT_GROUP, BrandError, BrandHome, BrandStorage,
                    Device, FoundHub, HomeBrand, Person, Result, Room, Scene)
from .home import Home, HomeError
from .panel import Panel

PLUGIN = "ovos-PHAL-plugin-home"

__all__ = ["HomePlugin", "HomeBrand", "BrandHome", "Room", "Device", "Scene", "Result",
           "FoundHub", "BrandError", "BrandStorage", "Home", "CONTRACT"]


def find_brands() -> dict[str, type]:
    """Installed brand classes by entry point name."""
    found = {}
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            found[ep.name] = ep.load()
        except Exception as e:  # a broken brand must not stop the others
            LOG.error(f"{PLUGIN}: could not load brand {ep.name}: {e}")
    return found


def data_folder(config: dict) -> Path:
    if config.get("data_dir"):
        return Path(config["data_dir"]).expanduser()
    try:
        from ovos_utils.xdg_utils import xdg_data_home
        return Path(xdg_data_home()) / PLUGIN
    except Exception:
        return Path.home() / ".local" / "share" / PLUGIN


class HomePlugin(PHALPlugin):
    def __init__(self, bus=None, config=None, brands: Optional[dict[str, HomeBrand]] = None):
        super().__init__(bus=bus, name=PLUGIN, config=config)
        self.timeout = float(self.config.get("timeout", 10))
        self.folder = data_folder(self.config)
        self.home = Home(self.folder)
        self.panel = Panel(self)
        self.lock = threading.RLock()
        self.status: dict[str, str] = {}

        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name=PLUGIN, daemon=True)
        self.thread.start()

        self.brands: dict[str, HomeBrand] = brands if brands is not None else self._make_brands()
        for brand in self.brands.values():
            if brand.storage is None:       # a brand handed in without one (tests, embedding)
                brand.storage = BrandStorage(self.folder, brand.name)
            self._attach(brand)

        handlers = {
            "ovos.home.get": self.handle_get,
            "ovos.home.find": self.handle_find,
            "ovos.home.device.get": self.handle_device_get,
            "ovos.home.room.get": self.handle_room_get,
            "ovos.home.site.get": self.handle_site_get,
            "ovos.home.set": self.handle_set,
            "ovos.home.scene.activate": self.handle_scene,
            "ovos.home.brands.get": self.handle_brands,
            "ovos.home.brand.discover": self.handle_discover,
            "ovos.home.brand.pair": self.handle_pair,
            "ovos.home.brand.unpair": self.handle_unpair,
            "ovos.home.room.update": self.handle_room_update,
            "ovos.home.device.update": self.handle_device_update,
            "ovos.home.site.update": self.handle_site_update,
            "ovos.home.announce.update": self.handle_announce_update,
            # the control panel's page (controlpanel.json)
            "ovos.home.panel.status": lambda m: self._read(self.panel.status),
            "ovos.home.panel.brands": lambda m: self._read(self.panel.brands),
            "ovos.home.panel.devices": lambda m: self._read(self.panel.devices),
            "ovos.home.panel.rooms": lambda m: self._read(self.panel.rooms),
            "ovos.home.panel.sites": lambda m: self._read(self.panel.sites),
            "ovos.home.panel.options.devices": lambda m: self._read(self.panel.options, "devices"),
            "ovos.home.panel.options.rooms": lambda m: self._read(self.panel.options, "rooms"),
            "ovos.home.panel.options.sites": lambda m: self._read(self.panel.options, "sites"),
            "ovos.home.panel.options.brands": lambda m: self.panel.options("brands"),
            "ovos.home.panel.announce.get": lambda m: self._read(self.panel.announce),
            "ovos.home.panel.blank": lambda m: {},
            "ovos.home.panel.announce.set": self.handle_panel_announce,
            "ovos.home.panel.toggle": self.handle_panel_toggle,
            "ovos.home.panel.device.rename": self.handle_panel_device_rename,
            "ovos.home.panel.device.room": self.handle_panel_device_room,
            "ovos.home.panel.room.rename": self.handle_panel_room_rename,
            "ovos.home.panel.room.add": self.handle_panel_room_add,
            "ovos.home.panel.site.set": self.handle_panel_site,
            "ovos.home.panel.pair": self.handle_panel_pair,
            "ovos.home.panel.unpair": self.handle_panel_unpair,
            "ovos.home.panel.brand.connect": self.handle_panel_connect,
        }
        for msg_type, handler in handlers.items():
            self.bus.on(msg_type, self._safe(msg_type, handler))

        for name in list(self.brands):
            self._submit(self._start_brand(name))

    # ---- brands -------------------------------------------------------------

    def _make_brands(self) -> dict[str, HomeBrand]:
        settings = self.config.get("brands", {})
        made = {}
        for ep_name, cls in find_brands().items():
            name = getattr(cls, "name", "") or ep_name
            conf = dict(settings.get(name, {}))
            if conf.get("enabled", True) is False:
                continue
            try:
                made[name] = cls(conf, BrandStorage(self.folder, name))
            except Exception as e:
                LOG.error(f"{PLUGIN}: brand {name} failed to start: {e}")
        return made

    def _attach(self, brand: HomeBrand) -> None:
        brand._on_update = self._brand_updated
        brand._on_event = self._brand_event
        brand._on_home_changed = lambda name: self._submit(self._refresh(name))
        self.status.setdefault(brand.name, "starting")

    def _submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def _run(self, coro):
        """Run a coroutine on the brands' loop and wait for it (bus threads)."""
        return self._submit(asyncio.wait_for(coro, self.timeout)).result(self.timeout + 1)

    async def _start_brand(self, name: str) -> None:
        brand = self.brands[name]
        try:
            await brand.start()
            if brand.paired:
                await self._refresh(name)
            else:
                self.status[name] = "not_paired"
        except Exception as e:
            self.status[name] = "error"
            LOG.error(f"{PLUGIN}: {name} didn't start: {e}")

    async def _refresh(self, name: str) -> None:
        brand = self.brands.get(name)
        if not brand:
            return
        try:
            home = await brand.get_home()
        except Exception as e:
            self.status[name] = "error"
            LOG.error(f"{PLUGIN}: {name} couldn't tell its home: {e}")
            return
        with self.lock:
            before = dict(self.home.people)
            self.home.set_brand_home(name, home)
            moved = self.home.people_moved(before)
        self.status[name] = "ok"
        self.bus.emit(Message("ovos.home.updated", {"brand": name}))
        for etype, person in moved:
            # someone came home or left: said nowhere by default (an info event)
            with self.lock:
                ev = self.home.enrich_event(name, {"type": etype, "data": {
                    "person": person["id"], "name": person["name"], "since": person["since"]}})
            self.bus.emit(Message("ovos.home.event", ev))

    def _brand_updated(self, name: str, updates: list[dict]) -> None:
        changed = []
        with self.lock:
            for u in updates:
                c = self.home.apply_update(name, u)
                if c:
                    changed.append(c)
        if changed:
            self.bus.emit(Message("ovos.home.changed", {"devices": changed}))

    def _brand_event(self, name: str, event: dict) -> None:
        with self.lock:
            ev = self.home.enrich_event(name, event)
        self.bus.emit(Message("ovos.home.event", ev))

    # ---- bus ----------------------------------------------------------------

    def _safe(self, msg_type, handler):
        def run(message: Message):
            site = (message.context or {}).get("session", {}).get("site_id") \
                if isinstance((message.context or {}).get("session"), dict) else None
            if site and not msg_type.startswith("ovos.home.panel."):
                with self.lock:
                    self.home.saw_site(site)
            try:
                data = handler(message)
            except HomeError as e:
                data = {"ok": False, "error": {"code": e.code, "message": str(e)}}
            except BrandError as e:
                data = {"ok": False, "error": {"code": e.code, "message": str(e)}}
            except Exception as e:
                LOG.exception(f"{PLUGIN}: {msg_type} failed")
                data = {"ok": False, "error": {"code": "error", "message": str(e)}}
            if data is not None:
                err = data.get("error")
                if isinstance(err, dict) and msg_type.startswith("ovos.home.panel."):
                    # the panel shows a page label, or the text as it is
                    data["error"] = err["code"] if err["code"].startswith("home.") else err["message"]
                self.bus.emit(message.response(data))
        return run

    def _brands_list(self) -> list[dict]:
        return [{"name": b.name, "display_name": b.display_name or b.name,
                 "status": self.status.get(b.name, "starting"), "paired": b.paired,
                 "pairs": b.pairs, "settings": list(b.settings), "needs_internet": b.needs_internet,
                 "hosts": b.hosts}
                for b in self.brands.values()]

    def handle_get(self, message):
        with self.lock:
            data = self.home.as_dict()
        data["brands"] = self._brands_list()
        data["ok"] = True
        return data

    def handle_find(self, message):
        d = message.data
        with self.lock:
            return self.home.find(d.get("text", ""), d.get("kind"), d.get("site_id"))

    def handle_device_get(self, message):
        with self.lock:
            dev = self.home.devices.get(message.data.get("id", ""))
        if dev is None:
            raise HomeError("unknown_device", str(message.data.get("id")))
        return {"ok": True, "device": dev}

    def handle_room_get(self, message):
        rid = message.data.get("id", "")
        with self.lock:
            room = self.home.rooms.get(rid)
            devices = [d for d in self.home.devices.values() if d["room"] == rid]
        if room is None:
            raise HomeError("unknown_room", rid)
        return {"ok": True, "room": room, "devices": devices}

    def handle_site_get(self, message):
        """Which room an OVOS device or satellite stands in, for any skill
        (SPEC.md 2.1): the one asked for, else the one that asks."""
        d = message.data or {}
        session = (message.context or {}).get("session")
        site = d.get("site_id") or (session.get("site_id") if isinstance(session, dict) else None) or ""
        with self.lock:
            rid = self.home.site_room(site) or ""
            room = self.home.rooms.get(rid, {}).get("name", "") if rid else ""
            announce = self.home.overrides["sites"].get(site, {}).get("announce", True)
        return {"ok": True, "site_id": site, "room": room, "room_id": rid,
                "announce": announce is not False, "contract": CONTRACT}

    def handle_set(self, message):
        d = message.data
        with self.lock:
            plan, results = self.home.plan(d.get("target", {}), d.get("set"), d.get("change"))
        transition = d.get("transition_ms")
        for name, changes in plan.items():
            brand = self.brands.get(name)
            if brand is None:
                results += [{"id": f"{name}:{i}", "ok": False, "error": "unavailable"} for i in changes]
                continue
            try:
                answered = self._run(brand.set(changes, transition))
                results += [{**r.as_dict(), "id": f"{name}:{r.id}"} for r in answered]
            except Exception as e:
                code = getattr(e, "code", "brand_error")
                results += [{"id": f"{name}:{i}", "ok": False, "error": code} for i in changes]
        return {"ok": bool(results) and all(r["ok"] for r in results), "results": results}

    def handle_scene(self, message):
        with self.lock:
            name, native = self.home.scene(message.data.get("id", ""))
        brand = self.brands.get(name)
        if brand is None:
            raise HomeError("unavailable", name)
        r = self._run(brand.activate_scene(native))
        return {"ok": r.ok, **({"error": {"code": r.error, "message": r.error}} if r.error else {})}

    def handle_brands(self, message):
        return {"ok": True, "brands": self._brands_list()}

    def _brand(self, message) -> HomeBrand:
        brand = self.brands.get(message.data.get("brand", ""))
        if brand is None:
            raise HomeError("unknown_brand", str(message.data.get("brand")))
        return brand

    def handle_discover(self, message):
        brand = self._brand(message)
        hubs = self._run(brand.discover())
        return {"ok": True, "hubs": [h.as_dict() for h in hubs]}

    def handle_pair(self, message):
        brand = self._brand(message)
        hub = message.data.get("hub", "")

        def progress(status: str):
            self.bus.emit(Message("ovos.home.brand.pair.status",
                                  {"brand": brand.name, "hub": hub, "status": status}))

        async def pair():
            try:
                await brand.pair(hub, progress)
            except Exception as e:
                self.bus.emit(Message("ovos.home.brand.pair.status",
                                      {"brand": brand.name, "hub": hub, "status": "failed",
                                       "error": getattr(e, "code", "error")}))
                return
            progress("paired")
            await self._start_brand(brand.name)

        self._submit(pair())         # pairing can wait for a button: answer now
        return {"ok": True, "started": True}

    def handle_unpair(self, message):
        brand = self._brand(message)
        if brand.pairs:
            self._run(brand.unpair(message.data.get("hub", "")))
        elif brand.settings:
            # set up on the panel's page: forget what was filled in there
            self._run(brand.stop())
            for setting in brand.settings.values():
                brand.storage.delete(setting)
        else:
            raise HomeError("not_supported", f"{brand.name} has nothing to forget")
        with self.lock:
            self.home.remove_brand(brand.name)
        self.status[brand.name] = "not_paired"
        self.bus.emit(Message("ovos.home.updated", {"brand": brand.name}))
        return {"ok": True}

    def _admin(self, fn, *args, **kwargs):
        with self.lock:
            out = fn(*args, **kwargs)
        self.bus.emit(Message("ovos.home.updated", {}))
        return out

    def handle_room_update(self, message):
        d = message.data
        rid = self._admin(self.home.update_room, d.get("id"), d.get("name"), d.get("aliases"),
                          d.get("merge_with"), bool(d.get("split")))
        return {"ok": True, "id": rid}

    def handle_device_update(self, message):
        d = message.data
        room = d["room"] if "room" in d else ""
        if d.get("add_alias"):
            self._admin(self.home.add_alias, d.get("id", ""), d["add_alias"])
        else:
            self._admin(self.home.update_device, d.get("id", ""), d.get("name"), d.get("aliases"), room)
        return {"ok": True}

    def handle_site_update(self, message):
        d = message.data
        room = d["room"] if "room" in d else ""
        self._admin(self.home.update_site, d.get("site_id", ""), room, d.get("announce"))
        return {"ok": True}

    def handle_announce_update(self, message):
        self._admin(self.home.update_announce, message.data.get("rules"))
        return {"ok": True}

    # ---- the control panel's page --------------------------------------------

    def _read(self, fn, *args):
        with self.lock:
            return fn(*args)

    def handle_panel_announce(self, message):
        self._admin(self.panel.set_announce, message.data)
        return {"ok": True}

    def handle_panel_toggle(self, message):
        did = message.data.get("id", "")
        with self.lock:
            dev = self.home.devices.get(did)
        if dev is None:
            raise HomeError("unknown_device", did)
        on = not bool(dev["state"].get("on"))
        return self.handle_set(Message("ovos.home.set", {"target": {"devices": [did]}, "set": {"on": on}}))

    def handle_panel_device_rename(self, message):
        self._admin(self.home.update_device, message.data.get("id", ""), name=message.data.get("name"))
        return {"ok": True}

    def handle_panel_device_room(self, message):
        room = message.data.get("room") or None
        self._admin(self.home.update_device, message.data.get("device", ""), room=room)
        return {"ok": True}

    def handle_panel_room_rename(self, message):
        self._admin(self.home.update_room, message.data.get("id", ""), name=message.data.get("name"))
        return {"ok": True}

    def handle_panel_room_add(self, message):
        rid = self._admin(self.home.update_room, None, name=(message.data.get("name") or "").strip())
        return {"ok": True, "id": rid}

    def handle_panel_site(self, message):
        d = message.data
        self._admin(self.home.update_site, d.get("site", ""), d.get("room") or None, bool(d.get("announce", True)))
        return {"ok": True}

    def handle_panel_pair(self, message):
        """Find the brand's hub on the LAN and pair with the first one."""
        brand = self.brands.get(message.data.get("id", ""))
        if brand is None:
            raise HomeError("unknown_brand", str(message.data.get("id")))
        hubs = self._run(brand.discover())
        hub = next((h for h in hubs if not h.paired), None)
        if hub is None:
            raise HomeError("home.err.nohub", "no hub found on the network")
        return self.handle_pair(Message("ovos.home.brand.pair", {"brand": brand.name, "hub": hub.id}))

    def handle_panel_connect(self, message):
        """The form "Connect a brand": keep what was filled in, and start the brand again with it.

        An empty field keeps what is there (a key is never shown again).
        """
        d = message.data
        brand = self.brands.get(d.get("brand", ""))
        if brand is None or not brand.settings:
            raise HomeError("unknown_brand", str(d.get("brand")))
        got = {setting: str(d.get(f) or "").strip() for f, setting in brand.settings.items()}
        got = {k: v for k, v in got.items() if v}
        if not got and not brand.paired:
            raise HomeError("home.err.nosettings", "nothing filled in")
        for setting, value in got.items():
            brand.storage.set(setting, value)
        # a brand may wait a while for its hub: longer than an ordinary question
        self._submit(self._restart_brand(brand.name)).result(self.timeout * 3)
        if self.status.get(brand.name) != "ok":
            raise HomeError("home.err.notconnected", f"{brand.name}: {self.status.get(brand.name)}")
        return {"ok": True}

    async def _restart_brand(self, name: str) -> None:
        brand = self.brands[name]
        try:
            await brand.stop()
        except Exception as e:  # noqa: BLE001 - it starts again regardless
            LOG.info(f"{PLUGIN}: {name} didn't stop cleanly: {e}")
        self.status[name] = "starting"
        await self._start_brand(name)

    def handle_panel_unpair(self, message):
        return self.handle_unpair(Message("ovos.home.brand.unpair", {"brand": message.data.get("id", "")}))

    # ---- life cycle ---------------------------------------------------------

    def shutdown(self):
        for brand in self.brands.values():
            try:
                self._submit(brand.stop()).result(5)
            except Exception:
                pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        super().shutdown()
