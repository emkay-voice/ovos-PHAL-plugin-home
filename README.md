# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-PHAL-plugin-home/main/icon.png' card_color='#000000' width='50' height='50' style='vertical-align:bottom'/> ovos-PHAL-plugin-home

One home for OpenVoiceOS – lights, heat, blinds, sensors, scenes and events from IKEA DIRIGERA, Philips Hue, Shelly, Home Assistant and any other hub, behind one contract on the OVOS bus. Everything stays in the house.

Made for [Emkay](https://emkay.ai), but it's a plain OVOS PHAL plugin that any OpenVoiceOS can use.

> The manager works with the [demo house](https://github.com/emkay-voice/ovos-home-plugin-demo), [IKEA DIRIGERA](https://github.com/emkay-voice/ovos-home-plugin-dirigera), [Philips Hue](https://github.com/emkay-voice/ovos-home-plugin-hue), [Shelly](https://github.com/emkay-voice/ovos-home-plugin-shelly) and [Home Assistant](https://github.com/emkay-voice/ovos-home-plugin-homeassistant). The brands are tested against data from real hubs; reports from your own are very welcome. The contract is **[SPEC.md](https://github.com/emkay-voice/ovos-PHAL-plugin-home/blob/main/SPEC.md)** – ideas are welcome in [the issues](https://github.com/emkay-voice/emkay-home/issues/34).

## How it fits together

```
 skill ─┐                                   ┌─ ovos-home-plugin-demo
 panel ─┼── ovos.home.* ── ovos-PHAL-plugin-home ── brand API ──┼─ ovos-home-plugin-dirigera
 GUI   ─┤                       (this)                          ├─ ovos-home-plugin-hue
 HiveMind satellites ─┘                                          └─ ovos-home-plugin-homeassistant …
```

- **This plugin is the manager.** It loads the installed brands, merges what they see into one home – rooms with the same name become one room, with your own names and aliases on top – and speaks `ovos.home.*` on the bus.
- **Each brand is its own small plugin and repo**, `ovos-home-plugin-<brand>`, found through the entry point group `opm.home` and built on an existing library for that brand.
- **Home Assistant is just one more brand.**
- **It's not a new Home Assistant.** No dashboards, history or automations in here – automations you make yourself as a skill in Emkay Blocks. Whoever wants more uses Home Assistant.

## What it can do

- **Find what you mean**: `ovos.home.find` matches "the lamp over the table", "køkkenet" or "standerlampen" against names and aliases, counts the room the OVOS device stands in first, and gives the candidates back instead of guessing when two are close.
- **Set things**: `ovos.home.set` on devices, rooms or the whole house, with absolute or relative values ("turn it down") – kept inside what each device can do.
- **Scenes** from the brands: `ovos.home.scene.activate`.
- **Live changes** (`ovos.home.changed`) and **events** (`ovos.home.event`) – leaks and smoke are always said everywhere, everything else only when turned on, and never on a device set to stay quiet.
- **Pairing, rooms, names and aliases** for the control panel.

All messages, fields and units are in [SPEC.md](https://github.com/emkay-voice/ovos-PHAL-plugin-home/blob/main/SPEC.md).

## In the control panel

With [ovos-control-panel](https://github.com/OpenVoiceOS/ovos-control-panel) the plugin brings a page, **Home**, described in `controlpanel.json` and drawn by the panel (no code of the plugin runs in the panel):

- every device, by room, with its state and an on/off button; rename it to what you call it
- move a device to another room, and make new rooms for devices that come without one
- where each OVOS device stands, and whether it says what happens in the house
- which events are said out loud (water and smoke always are)
- the brands, and pairing with a hub ("press the button on the hub now")
- **Connect a brand**: for a hub that needs an address, a user or a key (openHAB with a token, Homey Pro, Hubitat, a Zigbee2MQTT broker, LK IHC…) – choose the brand, fill in what it says it needs, and it connects. No JSON to edit.

The page speaks every Emkay language: Catalan, Danish, Dutch, English, French, Galician, German, Italian, Portuguese (Portugal and Brazil), Spanish, Basque, Swedish and Norwegian Bokmål.

## Install

```
pip install ovos-PHAL-plugin-home ovos-home-plugin-demo
```

and in mycroft.conf:

```json
"PHAL": {
  "ovos-PHAL-plugin-home": {
    "brands": {
      "demo": {"enabled": true, "language": "en"}
    }
  }
}
```

Your own names, rooms, the keys brands get when paired and what is filled in on **Connect a brand** are kept in `~/.local/share/ovos-PHAL-plugin-home/`, readable only by the user OVOS runs as – never in mycroft.conf.

## Writing a brand

```python
from ovos_phal_plugin_home import HomeBrand, BrandHome, Room, Device, Result

class MyBrand(HomeBrand):
    name = "mine"
    display_name = "My hub"

    async def get_home(self):
        return BrandHome(rooms=[Room("1", "Kitchen")],
                         devices=[Device("a", "Ceiling lamp", "light",
                                         {"on_off": {}, "brightness": {}},
                                         {"on": False, "brightness": 100}, room="1")])

    async def set(self, changes, transition_ms=None):
        ...  # {"a": {"on": True, "brightness": 40}} – absolute, already checked
        return [Result(i) for i in changes]
```

```toml
[project.entry-points."opm.home"]
mine = "ovos_home_plugin_mine:MyBrand"
```

A brand that needs the user to tell it where its hub is, or a key, says which fields of the page's form **Connect a brand** it uses – an address, a user and a key – and reads them back with `self.setting()`, which also finds them in its settings in mycroft.conf:

```python
class MyBrand(HomeBrand):
    settings = {"address": "host", "key": "api_key"}

    @property
    def paired(self):
        return bool(self.setting("host") and self.setting("api_key"))
```

The demo house is a complete example. Part 3 of the spec has the rest.

## Who may do what (HiveMind)

The bus reaches HiveMind satellites. Allow per client:

- **read** – `ovos.home.get`, `ovos.home.find`, `ovos.home.device.get`, `ovos.home.room.get`, `ovos.home.changed`, `ovos.home.event`, `ovos.home.updated`
- **control** – `ovos.home.set`, `ovos.home.scene.activate`
- **admin** – `ovos.home.brand.*`, `ovos.home.*.update` – only the house itself (the control panel), never satellites.

## Thanks

One IoT framework for OVOS isn't a new idea: Mycroft's Common IoT Framework and OpenVoiceOS' unfinished [ovos-PHAL-plugin-commonIOT](https://github.com/OVOSHatchery/ovos-PHAL-plugin-commonIOT) were here first.

## Questions and ideas

Ask, share an idea or show what you made in [Smart home](https://github.com/orgs/emkay-voice/discussions/categories/smart-home) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-PHAL-plugin-home/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
