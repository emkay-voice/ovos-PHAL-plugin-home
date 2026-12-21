# The home contract – draft 0.1

> **Status: draft.** The first implementation is this repo (0.1.0a1), with [ovos-home-plugin-demo](https://github.com/emkay-voice/ovos-home-plugin-demo) as the first brand. Names, messages and fields can still change until 0.1 is released.

One home for OpenVoiceOS, whatever brands it is made of. A voice skill, the control panel, the GUI and HiveMind satellites all talk to **one** manager about rooms, devices, scenes and events. Each brand (IKEA DIRIGERA, Philips Hue, Shelly, Home Assistant, any other hub…) is a small plugin behind it.

```
 skill ─┐                                   ┌─ ovos-home-plugin-dirigera
 panel ─┼── bus contract ── ovos-PHAL-plugin-home ── brand API ──┼─ ovos-home-plugin-hue
 GUI   ─┤   (ovos.home.*)        (manager)                       ├─ ovos-home-plugin-shelly
 HiveMind satellites ─┘                                           └─ ovos-home-plugin-homeassistant …
```

So the contract has two layers:

1. **The bus contract** (part 2) – what the manager speaks on the OVOS bus. This is what skills, the panel and others use.
2. **The brand API** (part 3) – the Python interface a brand plugin implements. This is what makes a new brand a small job.

Everything stays in the house: brands talk to devices and hubs on the LAN. A brand that needs the internet must say so (part 3.4).

**This is not a new Home Assistant.** It's the simple way to control your home by voice: rooms, lights, heat, what's happening. No dashboards or history, and no automations in the manager – automations are something you make yourself, as a skill, in Emkay Blocks (on top of this contract). Whoever wants more uses Home Assistant – which is one of the brands here, so it fits right in. When in doubt, we leave it out.

---

## 1. The model

### 1.1 Ids

- **Device, scene and brand-made room ids** are `<brand>:<the brand's own id>`, e.g. `dirigera:1a2b3c…`, `hue:7d8e…`. They must be stable across restarts of the brand, the hub and the manager.
- **Rooms made or merged by the manager** are `home:<slug>`, e.g. `home:living-room`.

### 1.2 Rooms

```json
{"id": "home:living-room", "name": "Stue", "aliases": ["dagligstuen"], "sources": ["dirigera:room-1", "hue:room-9"]}
```

- Brands report their own rooms. The manager **merges rooms with the same name automatically** across brands into one home room (IKEA's "Stue" and Hue's "Stue" are the same room). Simple first: no questions asked. The panel can split them again for the rare case where that's wrong.
- **An OVOS device has a room too.** Each OVOS device or satellite is placed in a room in the panel (stored against its session `site_id`), so "turn off the light" said to the Emkay in the kitchen means the kitchen. The manager lists an OVOS device for the panel the first time a request comes from it.
- Devices from brands without rooms (Shelly) get their room from the user, in the panel.
- `name` is what the user calls it, in their language. The manager never translates names.
- `aliases` are other names for it: the ones the brand already knows (Home Assistant's aliases for an area or an entity) and the ones the user gives in the panel or by answering a "which one?".

### 1.3 Devices

```json
{
  "id": "dirigera:1a2b3c",
  "brand": "dirigera",
  "name": "Loftlampe",
  "aliases": ["lampen over bordet"],
  "room": "home:living-room",
  "kind": "light",
  "capabilities": {
    "on_off": {},
    "brightness": {},
    "color_temp": {"min": 2200, "max": 4000}
  },
  "state": {"on": true, "brightness": 60, "color_temp": 2700},
  "available": true
}
```

- **`kind`** is what it is, for grouping and for "turn off all the lights": `light`, `outlet`, `switch`, `blind`, `climate`, `air_purifier`, `fan`, `sensor`, `button`, `vacuum`, `plant`, `weather`, `other`. A `vacuum`'s `on` is cleaning; turning it off sends it back to its dock.
- **`capabilities`** is what it can do. The skill and the panel go by capabilities, not by kind – a new kind of device fits in as long as its capabilities are known.

### 1.4 Capabilities, state and units

Units are fixed in the contract. Brands convert; the skill converts for speech (e.g. °F) if the user wants.

**Colour is one form only: hue/saturation.** Colour names are language, so they live in the skill: "red", "rød", "rot" become `{"h": 0, "s": 100}` there, and "warm" / "cold white" become `color_temp`. Brands only ever see numbers.

| Capability | State field | Unit / values | Settable |
|---|---|---|---|
| `on_off` | `on` | bool | yes |
| `brightness` | `brightness` | 0–100 % (int) | yes |
| `color_temp` | `color_temp` | Kelvin; capability gives `min`/`max` | yes |
| `color` | `color` | `{"h": 0–360, "s": 0–100}` – only this form, no colour names | yes |
| `position` | `position` | 0 (closed) – 100 (open) % | yes |
| `mode` | `mode` | one of the capability's `modes` list (e.g. air purifier `auto`, `low`, `high`) | yes |
| `target_temperature` | `target_temperature` | °C (float); capability gives `min`/`max`/`step` | yes |
| `heating` | `heating` | `heat`, `off` or `auto` – the capability lists which | yes |
| `temperature` | `temperature` | °C (float) | no |
| `humidity` | `humidity` | % | no |
| `pm25` | `pm25` | µg/m³ | no |
| `co2` | `co2` | ppm | no |
| `voc` | `voc` | index 0–500 | no |
| `illuminance` | `illuminance` | lux | no |
| `contact` | `open` | bool | no |
| `motion` | `motion` | bool | no |
| `leak` | `leak` | bool | no |
| `smoke` | `smoke` | bool | no |
| `battery` | `battery` | % | no |
| `power` | `power` | W | no |
| `energy` | `energy` | kWh (total) | no |
| `charging` | `charging` | bool – a car or anything with a battery being charged now | no |
| `plugged` | `plugged` | bool – the charging cable is in | no |
| `range` | `range` | km – how far a car gets on what is in it | no |
| `soil_moisture` | `soil_moisture` | % – the soil in a plant's pot | no |
| `thirsty` | `thirsty` | bool – a plant that needs water (its sensor's own judgement) | no |
| `price` | `price` | the price of a kWh now, in the capability's `currency` (`{"currency": "DKK"}`) | no |
| `condition` | `condition` | the weather now: `clear`, `partly_cloudy`, `cloudy`, `fog`, `rain`, `snow`, `storm` or `wind` | no |

A `plant` is read only: its soil and whether it is thirsty (and light or temperature where its sensor has them). A `weather` is the weather outside, as a hub or a weather service tells it: `condition` and, where known, `temperature` and `humidity`. A `price` is shown as it comes, with its currency – the home never works out what something costs.
| `button` | – | events only (part 2.4) | – |

New capabilities are added to this table in a new contract version. A brand may put extra brand-specific data under `state.extra`, which nobody else may rely on.

### 1.5 Scenes

```json
{"id": "dirigera:scene-5", "brand": "dirigera", "name": "Godnat", "aliases": [], "room": null}
```

Scenes come from the brands (IKEA's and Hue's own scenes), with the aliases the brand knows them by (`Scene.aliases`, e.g. Home Assistant's). Scenes the manager makes itself, across brands, are a later version.

### 1.6 People

```json
{"id": "person:mor", "name": "Mor", "aliases": [], "home": true, "since": 1797807456.7, "sources": ["homeassistant:person.mor"]}
```

Someone a brand knows is home or away (Home Assistant's persons, Hubitat's presence sensors, Homey's users). **Home or away – never where**: no zones, places or positions cross the contract.

- One person per name across the brands (`person:<slug>`).
- `home` is true if any brand says so, false if every brand that knows says away, and null if none knows right now.
- `since` is when it last changed, if the brand knows.

Optional: a brand that knows no people has none, and a home without people gives `"people": []`.

---

## 2. The bus contract

All messages are under `ovos.home.`. Requests are answered with the same name plus `.response`, and the answer's `data` always has `"ok": true|false` and on failure `"error": {"code": …, "message": …}`.

Every response to `ovos.home.get` carries `"contract": "0.1"`, so skills can tell what they can expect.

### 2.1 Reading

| Message | Data | Response |
|---|---|---|
| `ovos.home.get` | – | `{rooms, devices, scenes, people, brands, contract}` |
| `ovos.home.find` | `{text, kind?, site_id?}` | `{match, candidates}` – see below |
| `ovos.home.device.get` | `{id}` | `{device}` |
| `ovos.home.room.get` | `{id}` | `{room, devices}` |
| `ovos.home.site.get` | `{site_id?}` (default: the session's) | `{site_id, room, room_id, announce, contract}` – the room an OVOS device or satellite stands in (its name, or empty), and whether it says what happens in the house |

#### Finding what the user means: `ovos.home.find`

The matching lives in the manager, so a skill, the GUI and every satellite find "the lamp over the table" the same way.

```json
// ovos.home.find
{"text": "lampen over bordet", "kind": "light", "site_id": "kitchen-emkay"}
// response
{"ok": true, "match": "dirigera:1a2b3c", "candidates": []}
// or, when it's not clear
{"ok": true, "match": null, "candidates": [{"id": "dirigera:1a2b3c", "name": "Loftlampe", "room": "home:kitchen"}, {"id": "hue:44", "name": "Standerlampe", "room": "home:kitchen"}]}
```

- Fuzzy matching on device names, aliases, room names and scene names, so "lampen" finds "Lampe".
- **The room of the OVOS device that heard it counts first**: no room said means this room.
- **Never guess when it's close**: with two good candidates the manager returns both, and the skill asks "the ceiling lamp or the floor lamp?". The answer can be saved as an alias, so it isn't asked again.
- The skill handles the language around the name ("turn on", "in the", "please"); the manager only matches names.

### 2.2 Commands

```json
// ovos.home.set
{
  "target": {"devices": ["dirigera:1a2b3c"]},        // or {"rooms": ["home:living-room"], "kind": "light"} or {"all": true, "kind": "light"}
  "set":    {"on": true, "brightness": 20},          // absolute values
  "change": {"brightness": -20},                     // or relative: "turn it down"
  "transition_ms": 400
}
```

Response: `{"ok": true, "results": [{"id": "dirigera:1a2b3c", "ok": true}, …]}`. A device that can't do what's asked is answered with `not_supported` and left alone; the rest are still set.

| Message | Data |
|---|---|
| `ovos.home.set` | as above |
| `ovos.home.scene.activate` | `{id}` |

### 2.3 Changes

`ovos.home.changed` – `{"devices": [{"id": …, "state": {…}, "available": …}]}`, only the fields that changed. For the panel, the GUI and anything else that shows the home live.

`ovos.home.updated` – `{"brand"?}`: devices, rooms, scenes or names came, went or were renamed. Ask `ovos.home.get` again.

### 2.4 Events

`ovos.home.event`:

```json
{
  "type": "leak.detected",
  "device": "dirigera:9f9f",
  "room": "home:bathroom",
  "severity": "alarm",
  "announce": true,
  "quiet_sites": [],
  "data": {}
}
```

| Type | Severity | Data |
|---|---|---|
| `contact.opened` / `contact.closed` | info | – |
| `motion.detected` / `motion.cleared` | info | – |
| `leak.detected` / `leak.cleared` | alarm / info | – |
| `smoke.detected` / `smoke.cleared` | alarm / info | – |
| `button.pressed` | info | `{"button": "1", "action": "press" \| "double" \| "long" \| "release"}` |
| `battery.low` | notice | `{"battery": 9}` |
| `device.unavailable` / `device.available` | notice | – |
| `person.arrived` / `person.left` | info | `{"person": "person:mor", "name": "Mor", "since": …}` |

- **`announce`** is decided by the manager from the user's settings, so all OVOS devices agree on what is said. Defaults: `alarm` on, everything else off. The skill says it, in the user's language – the manager has no spoken text.
- **Where it is said**: alarms on every OVOS device, always. Everything else only on devices where "Say what happens in the house here" is on (`ovos.home.site.update` with `announce: true|false`): the event lists those that are off in `quiet_sites`, and the skill on such a device stays quiet.
- `button.pressed` is how an IKEA, Hue or Shelly button can start something in OVOS.

### 2.5 Administration (control panel)

| Message | Data | What |
|---|---|---|
| `ovos.home.brands.get` | – | installed brands, their status, whether paired, whether they need the internet |
| `ovos.home.brand.discover` | `{brand}` | hubs/devices found on the LAN |
| `ovos.home.brand.pair` | `{brand, hub}` | start pairing; progress comes as `ovos.home.brand.pair.status` (`press_button`, `paired`, `failed`) |
| `ovos.home.brand.unpair` | `{brand, hub}` | forget the hub and its key |
| `ovos.home.room.update` | `{id, name?, aliases?, merge_with?, split?}`, or `{name}` without id | rename, merge, split rooms; without id: a new room, for devices that have none |
| `ovos.home.device.update` | `{id, name?, aliases?, room?}` or `{id, add_alias}` | name, aliases, room; `add_alias` remembers what the user called it after a "which one?" |
| `ovos.home.site.update` | `{site_id, room?, announce?}` | which room an OVOS device or satellite stands in, and whether it says what happens in the house |
| `ovos.home.announce.update` | `{rules}` | which events are announced, per type and room |

### 2.6 HiveMind and who may do what

The bus reaches HiveMind satellites. The manager's README documents three groups so a house can allow them per client:

- **read** – `ovos.home.get`, `.find`, `.device.get`, `.room.get`, `changed`, `updated`, `event`
- **control** – `ovos.home.set`, `ovos.home.scene.activate`
- **admin** – everything in 2.5. Default: only the house itself (the control panel), never satellites.

---

## 3. The brand API

### 3.1 Packaging

- One repo and one pip package per brand: `ovos-home-plugin-<brand>`, Apache-2.0.
- Found by the manager through the entry point group **`opm.home`**: `ovos-home-plugin-hue = ovos_home_plugin_hue:HueBrand`. The name follows ovos-plugin-manager's own groups (`opm.tts`, `opm.phal`…), so if this goes to OpenVoiceOS, OPM can add a `home` plugin type with the same group and no brand plugin has to change.
- A brand is built on an existing library for its protocol (`dirigera`, `aiohue`, `aioshelly`…) rather than its own client.

### 3.2 The class

```python
from ovos_phal_plugin_home import HomeBrand, BrandHome, Room, Device, Scene, Result

class HueBrand(HomeBrand):
    name = "hue"                      # the <brand> in ids
    display_name = "Philips Hue"
    needs_internet = False
    pairs = True                      # pairs with a hub (press the button)

    def __init__(self, config, storage): ...   # settings, and BrandStorage for keys

    # life cycle
    async def start(self): ...        # connect, subscribe to the hub's events
    async def stop(self): ...

    # pairing (only for brands that pair)
    @property
    def paired(self) -> bool: ...
    async def discover(self) -> list[FoundHub]: ...
    async def pair(self, hub_id, progress): ...  # progress("press_button")
    async def unpair(self, hub_id): ...

    # the home
    async def get_home(self) -> BrandHome: ...   # rooms, devices, scenes (and people, 1.6) as in part 1, own ids
    async def set(self, changes, transition_ms=None) -> list[Result]: ...
    async def activate_scene(self, scene_id) -> Result: ...
```

- `set` gets `{device id: {"on": True, "brightness": 40}}` – **absolute values only, already checked** against each device's capabilities and kept inside its range. The manager has worked out relative changes ("turn it down"), and that asking for brightness or colour means "on".
- The manager runs one asyncio loop. A brand whose library is synchronous (`dirigera`) runs it in an executor.
- **Push, don't poll** where the hub can. The brand tells the manager with three calls:
  - `self.update(device_id, state={…}, available=…)` – a device changed (only what changed),
  - `self.event(type, device_id, data)` – something happened, a type from 2.4,
  - `self.home_changed()` – devices, rooms or scenes came or went.
- The manager adds the `<brand>:` prefix, merges rooms, applies the user's names and aliases, and adds `severity`, `room`, `announce` and `quiet_sites` to events.

### 3.3 Config and secrets

- Settings in mycroft.conf under the manager: `PHAL."ovos-PHAL-plugin-home".brands.<brand>`.
- **Keys and tokens are not in mycroft.conf.** `BrandStorage` keeps them in the manager's own data folder, readable only by the OVOS user.
- **Nobody should have to edit JSON.** A brand that needs to be told where its hub is, or a key, declares which fields of the panel's form *Connect a brand* it uses – `address`, `user` and `key` – and the name it keeps each under: `settings = {"address": "url", "key": "token"}`. What is filled in goes to `BrandStorage` (`ovos.home.panel.brand.connect`), an empty field keeps what is there, the brand is started again, and the answer says whether it connected. `self.setting("url")` reads it back – from mycroft.conf if it is there, else from the form. *Forget* on the brand's row forgets what was filled in.

### 3.4 Network

A brand talks to the LAN only. If it needs the internet (a cloud API), `needs_internet = True`, and it's shown in the panel. Brands list the hosts they talk to, so netpolicy/Guardian can show them.

---

## 4. Scope

**In 0.1:** lights, outlets and switches, blinds, heat (thermostats and radiator valves: `temperature`, `target_temperature`, `heating`), air purifiers and fans, sensors, buttons, the brands' own scenes.

**Next (0.2):**

- **Robot vacuums** (`kind: vacuum`): start, pause, back to the dock, and a room where the vacuum knows rooms – "vacuum the kitchen". Events for done and stuck.
- **Cameras and doorbells** (`kind: camera`): "show me the front door" shows a still image or a local stream on an OVOS device with a screen; "someone rang the doorbell" as an event. Only from the LAN – a camera that only works through a cloud is not a brand here.

**Never – on purpose:**

- **Locks, alarm systems and garage doors.** Opening the house by voice is a security decision: anyone who can shout through a window or reach a satellite could say it. Not controllable here; whoever wants it sets it up in Home Assistant with its own safeguards.
- **Media players and TVs** – that's OCP/ovos-media's job.
- **Automations, history and energy over time** – that's Home Assistant's job.

**Later, maybe:** scenes made by the manager across brands.

## 5. Decisions

Decided:

1. **Rooms with the same name are merged automatically.** Simple first; the panel can split them. Whoever wants more control has Home Assistant.
2. **Finding names happens in the manager** (`ovos.home.find`), with the room of the device that heard it first, and a question back instead of a guess.
3. **Colour is HS only in the contract**; colour names are the skill's, per language.
4. **Where events are said: alarms (leak, smoke) are always said on every OVOS device; everything else can be turned off per device** with one switch, "Say what happens in the house here: yes/no" (stored against the device's `site_id`).
5. **Home Assistant as a brand mirrors exactly the entities HA exposes to voice assistants** (Settings → Voice assistants → Expose), with HA's areas as rooms. One list, kept in HA, no second list in the panel. Locks, alarm panels and garage doors are skipped even when exposed (part 4).
6. **The entry point group is `opm.home`**, shaped like OPM's own so it can become an OPM plugin type later.

## 6. First test

- `ovos-home-plugin-demo` – a fake "demo house" with all capabilities and events, for tests, the panel and Emkay Dev.
- `ovos-home-plugin-dirigera` – a real hub with rooms and scenes.

Shelly comes after, to test "no hub, no rooms".

---

The idea of one IoT framework in OVOS isn't new: Mycroft's Common IoT Framework and OpenVoiceOS' unfinished [ovos-PHAL-plugin-commonIOT](https://github.com/OVOSHatchery/ovos-PHAL-plugin-commonIOT) were both here first.
