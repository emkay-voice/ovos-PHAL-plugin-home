"""The page "Home" in ovos-control-panel, described in controlpanel.json: the
file, its strings in every language, and the manager's answers to it."""
import json
import re
from pathlib import Path

import pytest
from ovos_bus_client.message import Message

import ovos_phal_plugin_home as h
from conftest import LampBrand
from test_plugin import ask, manager

ROOT = Path(h.__file__).parent
TEXT = (ROOT / "controlpanel.json").read_text(encoding="utf-8")
PAGE = json.loads(TEXT)
LANGS = {"ca-ES", "da-DK", "de-DE", "en-US", "es-ES", "eu-ES", "fr-FR", "gl-ES", "it-IT", "nb-NO",
         "nl-NL", "pt-BR", "pt-PT", "sv-SE"}


def test_the_page_names_files_that_exist_and_its_own_messages():
    assert PAGE["controlpanel"] == 1 and PAGE["id"] == "home"
    assert (ROOT / PAGE["icon"]).is_file()
    sent = set(re.findall(r'"(?:query|send)": "([^"]+)"', TEXT))
    assert sent and all(s.startswith(PAGE["bus"]) for s in sent)


def test_every_message_the_page_sends_is_answered(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    sent = set(re.findall(r'"(?:query|send)": "([^"]+)"', TEXT))
    assert sent <= set(bus.handlers), sent - set(bus.handlers)
    p.shutdown()


def test_the_page_speaks_every_language():
    files = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))
             for p in (ROOT / "locale").glob("*/controlpanel.json")}
    assert set(files) == LANGS
    keys = set(files["en-US"])
    for lang, table in files.items():
        assert set(table) == keys, lang
        assert all(text.strip() for text in table.values()), lang
        assert "{devices}" in table["home.room.meta"], lang
        assert "{announce@home.say}" in table["home.site.meta"], lang
    used = set(re.findall(r'"(home\.[\w.]+)"', TEXT)) | {"home.err.nohub"}
    prefixes = set(re.findall(r"@(home\.[\w.]+)\}", TEXT + " ".join(files["en-US"].values())))
    assert used <= keys
    assert all(k in used or any(k.startswith(p + ".") for p in prefixes) for k in keys)


def test_the_panel_reads_it():
    described = pytest.importorskip("ovos_webui.described")
    page, refs = described.check(PAGE, "ovos-PHAL-plugin-home")
    assert page["blocks"][2]["type"] == "list"
    assert not refs["b2.a0"]["privileged"], "switching a lamp is what the voice may do too"


def test_rows(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    devices = ask(bus, "ovos.home.panel.devices")["items"]
    lamp = next(d for d in devices if d["id"] == "lamps:2")
    assert (lamp["name"], lamp["room"], lamp["power"], lamp["toggle"]) == ("Standerlampe", "Stue", "on", True)
    assert lamp["summary"] == "80 %"
    thermo = next(d for d in devices if d["id"] == "lamps:4")
    assert thermo["summary"] == "21.5 °C" and not thermo["toggle"]
    rooms = ask(bus, "ovos.home.panel.rooms")["items"]
    assert [(r["name"], r["devices"]) for r in rooms] == [("Køkken", 1), ("Stue", 3)]
    status = ask(bus, "ovos.home.panel.status")
    assert (status["devices"], status["rooms"], status["problems"]) == (4, 2, [])
    p.shutdown()


def test_toggle_rename_move_and_a_new_room(bus, tmp_path):
    p, brand = manager(bus, tmp_path)
    assert ask(bus, "ovos.home.panel.toggle", {"id": "lamps:1"})["ok"]
    assert brand.calls[-1][1] == {"1": {"on": True}}
    assert ask(bus, "ovos.home.panel.device.rename", {"id": "lamps:1", "name": "Spisebordslampe"})["ok"]
    assert ask(bus, "ovos.home.panel.room.add", {"name": "Have"})["id"] == "home:have"
    assert ask(bus, "ovos.home.panel.device.room", {"device": "lamps:1", "room": "home:have"})["ok"]
    dev = ask(bus, "ovos.home.device.get", {"id": "lamps:1"})["device"]
    assert (dev["name"], dev["room"]) == ("Spisebordslampe", "home:have")
    options = ask(bus, "ovos.home.panel.options.rooms")["items"]
    assert options[0] == {"value": "", "label": "–"} and {"value": "home:have", "label": "Have"} in options
    p.shutdown()


def test_sites_are_seen_and_placed(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    bus.emit(Message("ovos.home.find", {"text": "loftlampen"}, {"session": {"site_id": "kitchen-emkay"}}))
    assert ask(bus, "ovos.home.panel.options.sites")["items"] == [{"value": "kitchen-emkay", "label": "kitchen-emkay"}]
    assert ask(bus, "ovos.home.panel.site.set", {"site": "kitchen-emkay", "room": "home:køkken",
                                                 "announce": False})["ok"]
    site, = ask(bus, "ovos.home.panel.sites")["items"]
    assert (site["room"], site["announce"]) == ("Køkken", "off")
    r = ask(bus, "ovos.home.find", {"text": "loftlampen", "site_id": "kitchen-emkay"})
    assert r["match"] == "lamps:3"
    p.shutdown()


def test_what_to_say(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    assert not any(ask(bus, "ovos.home.panel.announce.get").values())
    assert ask(bus, "ovos.home.panel.announce.set", {"contact_opened": True, "motion_detected": False})["ok"]
    got = ask(bus, "ovos.home.panel.announce.get")
    assert got["contact_opened"] and not got["motion_detected"]
    p.shutdown()


def test_pairing_without_a_hub_says_so(bus, tmp_path):
    p, _ = manager(bus, tmp_path)
    r = ask(bus, "ovos.home.panel.pair", {"id": "lamps"})
    assert r["error"] == "home.err.nohub"
    p.shutdown()
