"""The model and the rules, without a bus."""
import asyncio

import pytest

from conftest import LampBrand
from ovos_phal_plugin_home import BrandHome, Device, Room
from ovos_phal_plugin_home.home import Home, HomeError


def home_with(tmp_path, *brands):
    h = Home(tmp_path)
    for b in brands:
        h.set_brand_home(b.name, asyncio.run(b.get_home()))
    return h


class Other(LampBrand):
    name = "other"


def test_ids_get_the_brand_prefix(tmp_path):
    h = home_with(tmp_path, LampBrand())
    assert "lamps:1" in h.devices and "lamps:s1" in h.scenes
    assert h.devices["lamps:1"]["room"] == "home:stue"


def test_rooms_with_the_same_name_are_merged(tmp_path):
    other = Other(rooms=[Room("x", "stue")], devices=[
        Device("9", "Lyskæde", "light", {"on_off": {}}, {"on": False}, "x")], scenes=[])
    h = home_with(tmp_path, LampBrand(), other)
    assert h.rooms["home:stue"]["sources"] == ["lamps:r1", "other:x"]
    assert h.devices["other:9"]["room"] == "home:stue"


def test_split_and_merge_rooms(tmp_path):
    other = Other(rooms=[Room("x", "Stue")], devices=[], scenes=[])
    h = home_with(tmp_path, LampBrand(), other)
    h.update_room("home:stue", split=True)
    assert set(h.rooms) == {"home:stue", "home:stue-other", "home:køkken"}
    h.update_room("home:stue-other", merge_with="home:køkken")
    assert "other:x" in h.rooms["home:køkken"]["sources"]
    # kept between restarts
    again = Home(tmp_path)
    again.set_brand_home("lamps", asyncio.run(LampBrand().get_home()))
    again.set_brand_home("other", asyncio.run(other.get_home()))
    assert "other:x" in again.rooms["home:køkken"]["sources"]


def test_a_room_for_devices_without_one(tmp_path):
    shelly = Other(rooms=[], devices=[Device("r", "Relæ 1", "switch", {"on_off": {}}, {"on": False})], scenes=[])
    h = home_with(tmp_path, shelly)
    assert h.devices["other:r"]["room"] is None
    rid = h.update_room(None, name="Garage")
    h.update_device("other:r", name="Garagelys", room=rid)
    assert h.devices["other:r"]["room"] == "home:garage"
    assert h.find("garagelys")["match"] == "other:r"


# ---- find ---------------------------------------------------------------------

def test_find_by_definite_form(tmp_path):
    h = home_with(tmp_path, LampBrand())
    assert h.find("standerlampen")["match"] == "lamps:2"


def test_two_ceiling_lamps_are_asked_about(tmp_path):
    h = home_with(tmp_path, LampBrand())
    r = h.find("loftlampen")
    assert r["match"] is None and {c["id"] for c in r["candidates"]} == {"lamps:1", "lamps:3"}


def test_the_room_you_stand_in_counts_first(tmp_path):
    h = home_with(tmp_path, LampBrand())
    h.update_site("kitchen-emkay", room="home:køkken")
    assert h.find("loftlampen", site_id="kitchen-emkay")["match"] == "lamps:3"


def test_a_room_said_wins_over_the_room_you_stand_in(tmp_path):
    h = home_with(tmp_path, LampBrand())
    h.update_site("kitchen-emkay", room="home:køkken")
    assert h.find("loftlampen i stuen", site_id="kitchen-emkay")["match"] == "lamps:1"


def test_just_a_room(tmp_path):
    h = home_with(tmp_path, LampBrand())
    r = h.find("køkkenet", kind="light")
    assert (r["match"], r["type"]) == ("home:køkken", "room")


def test_turn_off_the_light_means_this_room(tmp_path):
    h = home_with(tmp_path, LampBrand())
    h.update_site("kitchen-emkay", room="home:køkken")
    r = h.find("lyset", kind="light", site_id="kitchen-emkay")
    assert (r["match"], r["type"]) == ("home:køkken", "room")
    r = h.find("", kind="light", site_id="kitchen-emkay")
    assert r["match"] == "home:køkken"


def test_find_a_scene_and_nothing(tmp_path):
    h = home_with(tmp_path, LampBrand())
    assert h.find("godnat")["type"] == "scene"
    assert h.find("tørretumbler")["match"] is None


def test_a_scene_is_found_by_the_brands_alias(tmp_path):
    from ovos_phal_plugin_home import Scene
    h = home_with(tmp_path, LampBrand(scenes=[Scene("s1", "Godnat", None, ["sengetid", "bedtime"])]))
    assert h.find("sengetid") == {"ok": True, "match": "lamps:s1", "type": "scene", "candidates": []}
    assert h.as_dict()["scenes"][0]["aliases"] == ["sengetid", "bedtime"]


def test_a_name_said_exactly_beats_a_part_of_it(tmp_path):
    from ovos_phal_plugin_home import Scene
    brand = LampBrand(scenes=[Scene("s2", "Start air conditioner", None, ["varmen i bilen"])])
    brand.devs.append(Device("5", "Bilvarme", "climate", {"target_temperature": {}}, {}, None, True, ["bilen"]))
    h = home_with(tmp_path, brand)
    assert h.find("varmen i bilen")["match"] == "lamps:s2"
    assert h.find("bilen")["match"] == "lamps:5"


def test_an_alias_settles_it(tmp_path):
    h = home_with(tmp_path, LampBrand())
    h.add_alias("lamps:1", "lampen over bordet")
    assert h.find("lampen over bordet")["match"] == "lamps:1"


# ---- set ----------------------------------------------------------------------

def test_plan_a_room_skips_what_cant(tmp_path):
    h = home_with(tmp_path, LampBrand())
    plan, results = h.plan({"rooms": ["home:stue"]}, {"on": False})
    assert plan == {"lamps": {"1": {"on": False}, "2": {"on": False}}} and results == []


def test_plan_a_device_that_cant_says_so(tmp_path):
    h = home_with(tmp_path, LampBrand())
    plan, results = h.plan({"devices": ["lamps:4", "lamps:99"]}, {"on": True})
    assert plan == {}
    assert results == [{"id": "lamps:4", "ok": False, "error": "not_supported"},
                       {"id": "lamps:99", "ok": False, "error": "unknown_device"}]


def test_relative_brightness_and_light_means_on(tmp_path):
    h = home_with(tmp_path, LampBrand())
    plan, _ = h.plan({"devices": ["lamps:1", "lamps:2", "lamps:3"]}, change={"brightness": 30})
    assert plan["lamps"] == {"1": {"brightness": 80, "on": True}, "2": {"brightness": 100, "on": True},
                             "3": {"brightness": 100, "on": True}}
    plan, _ = h.plan({"devices": ["lamps:1"]}, change={"brightness": -60})
    assert plan["lamps"] == {"1": {"on": False}}


def test_colour_temperature_is_kept_inside_the_lamp(tmp_path):
    h = home_with(tmp_path, LampBrand())
    plan, _ = h.plan({"devices": ["lamps:1"]}, {"color_temp": 6500})
    assert plan["lamps"]["1"]["color_temp"] == 4000


def test_bad_requests(tmp_path):
    h = home_with(tmp_path, LampBrand())
    for target, set_, change in [({"devices": ["lamps:1"]}, {"temperature": 3}, None),
                                 ({"devices": ["lamps:1"]}, None, {"on": 1}),
                                 ({}, {"on": True}, None),
                                 ({"rooms": ["home:loft"]}, {"on": True}, None)]:
        with pytest.raises(HomeError):
            h.plan(target, set_, change)


# ---- events -------------------------------------------------------------------

def test_alarms_are_always_said(tmp_path):
    h = home_with(tmp_path, LampBrand())
    h.update_site("kids-emkay", announce=False)
    h.update_announce({"leak.detected": False})
    ev = h.enrich_event("lamps", {"type": "leak.detected", "device": "4"})
    assert ev["severity"] == "alarm" and ev["announce"] and ev["quiet_sites"] == []
    assert ev["device"] == "lamps:4" and ev["room"] == "home:stue"


def test_the_rest_only_when_turned_on_and_not_where_its_quiet(tmp_path):
    h = home_with(tmp_path, LampBrand())
    assert not h.enrich_event("lamps", {"type": "contact.opened", "device": "4"})["announce"]
    h.update_announce({"contact.opened": True})
    h.update_site("kids-emkay", announce=False)
    ev = h.enrich_event("lamps", {"type": "contact.opened", "device": "4"})
    assert ev["announce"] and ev["quiet_sites"] == ["kids-emkay"]


class Family(LampBrand):
    name = "family"

    def __init__(self, people):
        super().__init__(rooms=[], devices=[], scenes=[])
        self.people = people

    async def get_home(self):
        return BrandHome([], [], [], list(self.people))


def test_people_are_one_per_name_and_home_if_any_brand_says_so(tmp_path):
    from ovos_phal_plugin_home import Person
    a = Family([Person("person.mor", "Mor", True, 100.0), Person("person.far", "Far", False, 50.0)])
    b = Family([Person("presence-1", "mor", False, 200.0), Person("p2", "Sonia", None)])
    b.name = "hubitat"
    h = home_with(tmp_path, a, b)
    assert h.people["person:mor"]["home"] is True and h.people["person:mor"]["since"] == 100.0
    assert h.people["person:mor"]["sources"] == ["family:person.mor", "hubitat:presence-1"]
    assert h.people["person:far"]["home"] is False
    assert h.people["person:sonia"]["home"] is None
    assert [p["name"] for p in h.as_dict()["people"]] == ["Mor", "Far", "Sonia"]


def test_who_came_and_who_left(tmp_path):
    from ovos_phal_plugin_home import Person
    fam = Family([Person("1", "Mor", False), Person("2", "Far", True)])
    h = home_with(tmp_path, fam)
    before = dict(h.people)
    fam.people = [Person("1", "Mor", True, 300.0), Person("2", "Far", False, 300.0)]
    h.set_brand_home("family", asyncio.run(fam.get_home()))
    assert [(t, p["name"]) for t, p in h.people_moved(before)] == [("person.arrived", "Mor"), ("person.left", "Far")]


def test_a_home_without_people_has_an_empty_list(tmp_path):
    assert home_with(tmp_path, LampBrand()).as_dict()["people"] == []
