<p align="center">
  <img src="docs/icon.png" width="128" alt="Elero Centero icon">
</p>

# Elero Centero

*Your Elero roller shutters in Home Assistant, through the Elero Centero Home hub.*

[![Latest release](https://img.shields.io/github/v/release/JordyThery/ha-elero-centero?label=release)](https://github.com/JordyThery/ha-elero-centero/releases/latest)
[![HACS: custom repository](https://img.shields.io/badge/HACS-custom-orange)](https://hacs.xyz/docs/faq/custom_repositories)
![Home Assistant 2025.3+](https://img.shields.io/badge/Home%20Assistant-2025.3%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A Home Assistant integration for **Elero** roller shutters taught in to an **Elero Centero Home** hub. It talks to the hub directly on your local network: no cloud, no MQTT broker, no add-on.

## What it does

- **One cover per shutter**, each as its own device: open, close and stop, from Home Assistant, scripts, automations and Apple Home (through Home Assistant’s HomeKit Bridge).
- **The shutters’ real state.** The hub reports whether a shutter is at the top or bottom, moving up or down, or stopped in between.
- **Gentle on the hub.** While nothing moves, the hub is read every 15 minutes (adjustable). Right after a command, it’s read more often (every 10, then every 30 seconds) until the hub reports where the shutter stopped, for up to 6 minutes.
- **Assumed end position.** The hub can take a few minutes to hear that a shutter reached the top or bottom. After a set time of moving (90 seconds by default), the shutter shows as open or closed (or open, for the shadow position), marked as assumed, until the hub reports its real position.
- **New shutters appear by themselves** once you teach them in to the hub. A shutter you remove from the hub can be deleted from its device page.
- **Shadow position** (button): sends a shutter to the shadow position saved in its motor. Under **Configure**, choose which shutters have one; only those get the button. The position itself is saved with an Elero remote (hold DOWN until the position, then also press STOP); the hub and the Centero app can only call it up. On its way there, the shutter shows as opening or closing; once the end position is assumed, it shows as open (assumed), not closed.
- **Run a hub action** (`elero_centero.run_action`): runs an action stored on the hub, for example an intermediate position you set up in the Centero app. In YAML, put the ID in quotes (`action_id: "05"`).

Each cover has two attributes: `elero_status`, the hub’s last report (`top`, `bottom`, `moving_up`, `moving_down`, `stopped`, `intermediate`, `ventilation`, `blocked`, `overheated`, …), and `address`, the shutter’s address on the hub. When the hub reports `no_information`, `timeout`, `blocked`, or `overheated`, Home Assistant shows the cover’s closed state as unknown rather than assuming an end position.

## Requirements

- Home Assistant 2025.3 or later
- An Elero Centero Home hub on the same network as Home Assistant, with a fixed IP address
- Bidirectional **ProLine 2** (868 MHz) Elero motors or receivers — Centero Home doesn’t support older unidirectional ProLine devices
- The hub’s user name and password, as set in the Centero app

Other Mediola-based gateways answer the same way and may work, but only the Elero Centero Home is tested.

## Installation

With HACS: **HACS › ⋮ › Custom repositories**, add `https://github.com/JordyThery/ha-elero-centero` as an **Integration**, download **Elero Centero** and restart Home Assistant.

By hand: copy `custom_components/elero_centero` into the `custom_components` folder of your Home Assistant configuration and restart Home Assistant.

Then go to **Settings › Devices & services › Add integration › Elero Centero**, enter the hub’s IP address, user name and password, and name your shutters. The names, which shutters have a shadow position, how often the hub is read, and the time after which a movement counts as finished are in the integration’s **Configure** options. To change the IP address or password, choose **Reconfigure**.

## Changes to your system

The integration only reads the hub and sends open, close, stop or the shadow position to a shutter when you ask for it, plus a stored action when you call `run_action`. It never changes the hub’s settings, its timers or the shutters’ end positions.

## Network use

Only the hub, on your local network, over HTTP:

- A read every 15 minutes while nothing moves (1 to 60 minutes, under **Configure**). A shutter moved from the Centero app or the hub’s own timers shows up at the next read.
- After a command: a read every 10 seconds until the assumed end position, then every 30 seconds until the hub reports the end position, for up to 6 minutes. About 10 to 20 reads per movement, depending on how soon the hub reports it; shutters moving at the same time share the reads.
- One request per command.

The hub takes its user name and password in the address of each request: that’s how the hub works, and why it should stay on a network you trust. Errors and logs never show that address.

## Where data is stored

The hub’s IP address, user name and password in Home Assistant’s configuration entry, like any other integration’s sign-in. The shutter names, the shutters with a shadow position, the read interval and the assumed-end-position time in its options. A shadow movement in progress in Home Assistant’s `.storage`, so it still shows correctly after a restart; removing the integration deletes it.

## Development

```sh
pip install pytest-homeassistant-custom-component
pytest                                                                                      # the integration in Home Assistant
pytest -c /dev/null --rootdir . -p no:homeassistant -p no:socket -o asyncio_mode=auto tests # the hub client and state parsing
```

The tests make no network calls outside the computer: the hub is replaced by a local fake.

## Credits

What the hub’s answers mean was first worked out in [mediola2mqtt](https://github.com/andyboeh/mediola2mqtt) by Andreas Böhler.

## Support

If Elero Centero saves you time, you can [buy me a coffee](https://buymeacoffee.com/jordythery). ☕️

## Disclaimer

This integration is provided as-is, without warranty of any kind. Use it at your own risk. This is a personal project. It is not affiliated with or endorsed by my employer, Elero, Mediola or Home Assistant. Issues and pull requests are appreciated. Support is best-effort.

## License

[MIT](LICENSE)
