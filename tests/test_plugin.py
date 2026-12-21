"""The manager on the bus."""
import time

from ovos_bus_client.message import Message

from conftest import LampBrand
from ovos_phal_plugin_home import HomePlugin


def wait_for(cond, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def manager(bus, tmp_path, brand=None):
    brand = brand or LampBrand()
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={brand.name: brand})
    assert wait_for(lambda: p.status.get(brand.name) == "ok")
    return p, brand


def ask(bus, msg_type, data=None):
    bus.emit(Message(msg_type, data or {}))
    return bus.last(msg_type + ".response").data


def test_get(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    home = ask(bus, "ovos.home.get")
    assert home["ok"] and home["contract"] == "0.1"
    assert {d["id"] for d in home["devices"]} == {"lamps:1", "lamps:2", "lamps:3", "lamps:4"}
    assert home["brands"][0]["status"] == "ok"
    p.shutdown()


def test_set_reaches_the_brand_and_comes_back_as_changed(bus, tmp_path):
    p, brand = manager(bus, tmp_path)
    r = ask(bus, "ovos.home.set", {"target": {"rooms": ["home:stue"], "kind": "light"},
                                   "set": {"on": True, "brightness": 20}, "transition_ms": 400})
    assert r["ok"] and {x["id"] for x in r["results"]} == {"lamps:1", "lamps:2"}
    assert brand.calls[0] == ("set", {"1": {"on": True, "brightness": 20},
                                      "2": {"on": True, "brightness": 20}}, 400)
    changed = [m.data for m in bus.all("ovos.home.changed")]
    assert any(c["devices"][0]["id"] == "lamps:1" for c in changed)
    assert ask(bus, "ovos.home.device.get", {"id": "lamps:1"})["device"]["state"]["brightness"] == 20
    p.shutdown()


def test_errors_are_answers(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    r = ask(bus, "ovos.home.set", {"target": {}, "set": {"on": True}})
    assert r == {"ok": False, "error": {"code": "bad_request", "message": "target needs devices, rooms or all"}}
    assert ask(bus, "ovos.home.device.get", {"id": "x"})["error"]["code"] == "unknown_device"
    p.shutdown()


def test_find_scene_and_site(bus, tmp_path):
    p, brand = manager(bus, tmp_path)
    assert ask(bus, "ovos.home.site.update", {"site_id": "k", "room": "home:køkken"})["ok"]
    assert ask(bus, "ovos.home.find", {"text": "loftlampen", "site_id": "k"})["match"] == "lamps:3"
    assert ask(bus, "ovos.home.scene.activate", {"id": "lamps:s1"})["ok"]
    assert ("scene", "s1") in brand.calls
    p.shutdown()



def test_which_room_a_device_stands_in(bus, tmp_path):
    """ovos.home.site.get (#1): for any skill, by site_id or the session's."""
    p, _ = manager(bus, tmp_path)
    ask(bus, "ovos.home.site.update", {"site_id": "k", "room": "home:køkken", "announce": False})
    r = ask(bus, "ovos.home.site.get", {"site_id": "k"})
    assert r["ok"] and r["room_id"] == "home:køkken" and r["room"] and not r["announce"]
    assert r["contract"] == "0.1"
    bus.emit(Message("ovos.home.site.get", {}, {"session": {"site_id": "k"}}))
    assert bus.last("ovos.home.site.get.response").data["room_id"] == "home:køkken"
    r = ask(bus, "ovos.home.site.get", {"site_id": "bedroom-emkay"})
    assert r == {"ok": True, "site_id": "bedroom-emkay", "room": "", "room_id": "", "announce": True,
                 "contract": "0.1"}
    p.shutdown()

def test_events_from_a_brand(bus, tmp_path):
    p, brand = manager(bus, tmp_path)
    brand.event("leak.detected", "4")
    ev = bus.last("ovos.home.event").data
    assert ev["type"] == "leak.detected" and ev["announce"] and ev["room"] == "home:stue"
    p.shutdown()


def test_a_brand_that_changes_its_home(bus, tmp_path):
    p, brand = manager(bus, tmp_path)
    brand.devs = brand.devs[:1]
    brand.home_changed()
    assert wait_for(lambda: len(ask(bus, "ovos.home.get")["devices"]) == 1)
    assert bus.last("ovos.home.updated") is not None
    p.shutdown()


def test_names_and_rooms_from_the_panel(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    assert ask(bus, "ovos.home.device.update", {"id": "lamps:2", "name": "Sofalampe"})["ok"]
    assert ask(bus, "ovos.home.find", {"text": "sofalampen"})["match"] == "lamps:2"
    assert ask(bus, "ovos.home.device.update", {"id": "lamps:1", "add_alias": "lampen over bordet"})["ok"]
    assert ask(bus, "ovos.home.find", {"text": "lampen over bordet"})["match"] == "lamps:1"
    p.shutdown()


def test_someone_comes_home(bus, tmp_path):
    from ovos_phal_plugin_home import BrandHome, Person

    class Family(LampBrand):
        name = "family"
        people = [Person("person.mor", "Mor", False, 10.0)]

        async def get_home(self):
            return BrandHome(list(self.rooms), list(self.devs), list(self.scns), list(self.people))

    p, brand = manager(bus, tmp_path, Family())
    assert ask(bus, "ovos.home.get")["people"][0]["home"] is False
    brand.people = [Person("person.mor", "Mor", True, 20.0)]
    brand.home_changed()
    assert wait_for(lambda: bus.last("ovos.home.event") is not None)
    ev = bus.last("ovos.home.event").data
    assert ev["type"] == "person.arrived" and ev["data"]["name"] == "Mor" and ev["announce"] is False
    assert ask(bus, "ovos.home.get")["people"][0]["home"] is True
    p.shutdown()
