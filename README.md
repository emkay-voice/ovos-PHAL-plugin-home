# ovos-PHAL-plugin-home

One home for OpenVoiceOS – lights, outlets, blinds, sensors, scenes and events from IKEA DIRIGERA, Philips Hue, Shelly, Home Assistant and any other hub, behind one contract on the OVOS bus. Everything stays in the house.

Made for [Emkay](https://emkay.ai), but it's a plain OVOS PHAL plugin that any OpenVoiceOS can use.

> **Status: design.** Nothing is built yet. The contract is being written in **[SPEC.md](SPEC.md)** – comments and ideas are very welcome in [the issues](https://github.com/emkay-voice/emkay-home/issues/34).

## How it fits together

- **This plugin** is the manager: it owns the merged home (rooms, devices, scenes, names) and speaks `ovos.home.*` on the bus to skills, the control panel and HiveMind satellites.
- **Each brand is its own small plugin and repo**, `ovos-home-plugin-<brand>`, loaded by the manager and built on an existing library for that brand.
- **Home Assistant is just one more brand.**

## License

Apache-2.0
