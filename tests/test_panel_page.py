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
    # the errors the manager answers, and the words of the brands' choices, are read in Python
    answered = {"home.err.nohub", "home.err.notconnected", "home.err.nosettings"} | {
        f"home.connect.need.{f}" for f in h.brand.SETTING_FIELDS}
    used = set(re.findall(r'"(home\.[\w.]+)"', TEXT)) | answered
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


class HubBrand(h.HomeBrand):
    """A brand that is set up on the form: an address and a key."""
    name = "hub"
    display_name = "Some Hub"
    settings = {"address": "host", "key": "token"}

    def __init__(self, config=None, storage=None):
        super().__init__(config, storage)
        self.starts = []

    @property
    def paired(self):
        return bool(self.setting("host") and self.setting("token"))

    async def start(self):
        self.starts.append((self.setting("host"), self.setting("token")))
        if self.paired and self.setting("token") != "right":
            raise h.BrandError("refused", "wrong key")

    async def get_home(self):
        return h.BrandHome([h.Room("r", "Stue")], [h.Device("1", "Lampe", "light", {"on_off": {}}, {"on": True}, "r")])


def test_connecting_a_brand_on_the_page(bus, tmp_path):
    p = h.HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"hub": HubBrand(), "lamps": LampBrand()})
    from test_plugin import wait_for
    assert wait_for(lambda: p.status.get("hub") == "not_paired" and p.status.get("lamps") == "ok")
    brand = p.brands["hub"]
    # a brand for equipment the house doesn't have is not a problem
    assert ask(bus, "ovos.home.panel.status")["problems"] == []
    # only brands with settings are offered, with what they need
    assert ask(bus, "ovos.home.panel.options.brands")["items"] == [{"value": "hub", "label": "Some Hub (address, key)"}]
    rows = ask(bus, "ovos.home.panel.brands")["items"]
    # connected first; nothing to say about where a brand that isn't set up talks to
    assert [b["id"] for b in rows] == ["lamps", "hub"]
    row = rows[1]
    assert not row["can_pair"] and not row["can_unpair"] and row["net"] == ""
    assert ask(bus, "ovos.home.panel.brand.connect", {"brand": "hub"})["error"] == "home.err.nosettings"
    r = ask(bus, "ovos.home.panel.brand.connect", {"brand": "hub", "address": "10.0.0.5", "key": "wrong"})
    assert r["error"] == "home.err.notconnected" and p.status["hub"] == "error"
    assert ask(bus, "ovos.home.panel.status")["problems"] == ["Some Hub"]
    # an empty key keeps the one there; the user field isn't the brand's and is left alone
    r = ask(bus, "ovos.home.panel.brand.connect", {"brand": "hub", "address": "", "user": "x", "key": "right"})
    assert r["ok"] and p.status["hub"] == "ok" and brand.starts[-1] == ("10.0.0.5", "right")
    assert "lamps:1" in {d["id"] for d in ask(bus, "ovos.home.get")["devices"]}
    assert "hub:1" in {d["id"] for d in ask(bus, "ovos.home.get")["devices"]}
    # kept in the brand's storage, readable only by the house – never in mycroft.conf
    assert brand.storage.load() == {"host": "10.0.0.5", "token": "right"}
    assert oct(brand.storage.path.stat().st_mode & 0o777) == "0o600"
    row = next(b for b in ask(bus, "ovos.home.panel.brands")["items"] if b["id"] == "hub")
    assert row["can_unpair"]
    assert ask(bus, "ovos.home.panel.unpair", {"id": "hub"})["ok"]
    assert brand.storage.load() == {} and p.status["hub"] == "not_paired"
    assert "hub:1" not in {d["id"] for d in ask(bus, "ovos.home.get")["devices"]}
    p.shutdown()
