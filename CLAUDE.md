# Elero Centero: instructions for Claude

A Home Assistant custom integration (Python), not one of the Mac apps: it doesn’t use JTKit. The general way of working in JTKit’s CLAUDE.md still applies.

## What it is

Elero roller shutters on an Elero Centero Home hub (a rebranded Mediola gateway) as covers in Home Assistant, over the hub’s local HTTP API. It replaced Jordy’s old mediola2mqtt add-on (switched over on 19 Dec 2026; his fork is archived).

## How to work on it

- Jordy is not a programmer: explain changes in plain language, in small steps, and wait for his go before starting a planned feature.
- After merging into main, push main to origin straight away (keep GitHub in sync).
- Docs move with code, in the same commit: README (what it does, changes to your system, network use, where data is stored) and `services.yaml` with the `services` texts in `strings.json` and `translations/en.json` (keep those two files identical; `translations/nl.json` is Flemish Dutch, no anglicisms).
- Wording: concise and professional, American spelling, curly apostrophes in prose (doesn’t, can’t).

## Layout

- `custom_components/elero_centero/`
  - `model.py`: the hub’s answers (`{XC_SUC}…`, `{"XC_ERR":…}`), the Elero status codes and `Shutter`. No Home Assistant imports.
  - `api.py`: `GetStates`, `SendSC` (type `ER`) and `doAction` over `http://<hub>/command`. No Home Assistant imports.
  - `coordinator.py`: reads every 15 minutes while idle (option, 1–60), 1.5 seconds after a command, every 10 seconds while a shutter moves, every 30 seconds after the assumed end position until the hub reports it (up to 6 minutes); the assumed end position. Movement times use the monotonic clock, not the hub’s `ts`. On the first read after a restart or reload, a shutter still reported as moving counts as a finished movement (no read burst). A read failure falls back to the idle pace. After a stop, a lingering moving report means stopped part way. Each command sets a target (open, closed, part way for the shadow position) used for the assumed end position; it’s dropped when the hub reports a non-moving state or a new hub timestamp while still moving (a command from elsewhere). Shadow targets are kept in `.storage/elero_centero.<entry id>` (with the hub timestamp) so a restart keeps them. A read that was on its way when a command was sent doesn’t change that shutter.
  - `__init__.py` (the `run_action` service), `config_flow.py` (connect, names, re-authentication, reconfigure, options, including which shutters have a shadow position), `cover.py`, `button.py` (Shadow position, only for those shutters; the entity ID follows Home Assistant’s language at creation, e.g. `button.schuifdeur_schaduwpositie`), `entity.py`, `diagnostics.py`, `icons.json`, and `brand/` (the icon, shown from Home Assistant 2026.3).
- `tests/`: the client and parsing against a local fake hub, without Home Assistant.
- `tests_ha/`: the integration inside Home Assistant (`pytest-homeassistant-custom-component`) with an in-memory fake hub.
- `docs/icon.svg` is the icon’s source; `docs/icon.png` (1024) and `brand/icon.png` (256), `brand/icon@2x.png` (512) are rendered from it (`rsvg-convert`).

## Verified hub behavior (2026-12-19, against Jordy’s Elero Centero Home)

- Every request needs `XC_USER` and `XC_PASS` as query parameters; without them the hub answers `{"XC_ERR":{"code":"000007","msg":"access denied"}}` with HTTP 200.
- `GetStates` answers `{XC_SUC}[…]`: `ER` entries are shutters (`adr`, `sid`, `state`, `ts`), `EVENT` entries are skipped. `adr` and `sid` differ; commands use `adr`.
- `state` is `10` plus the Elero status code: `01` top, `02` bottom, `0A` moving up, `0B` moving down and `0D` stopped (right after a stop command) were seen. `ts.m` is a Unix time in hex: the hub’s last update for that shutter, usually the last command.
- The hub shows `0A`/`0B` right after a command, but reports the end position late: from 15 seconds to about 3 minutes, and sometimes not within 6 minutes (Schuifdeur, going down). Hence the assumed end position (90 seconds by default).
- `SendSC&type=ER&data=<adr><cmd>`: `01` up, `00` down, `02` stop, `0B` shadow (intermediate) position, verified on Schuifdeur. The Centero app’s stored actions use `08` up, `09` down and `88` up as well. 03/04 are short steps for venetian blinds (per an ioBroker forum post), not positions. The code for the air (ventilation) position is unknown: no stored action uses it, and none of Jordy’s shutters has one saved.
- Positions are saved in the motor with an Elero remote (DOWN + STOP for shadow, UP + STOP for air); the hub and the Centero app can only call them up. Shadow positions: Schuifdeur and Zijkant (both confirmed; hub action 16 = `010B` is Zijkant’s); Vooraan and Keuken none.
- `XC_FNC=GetAll` returns the hub’s groups, timers (TASK), stored actions (ACTION, `code` = address + command) and IR events. Jordy’s hub timers exist (05:15, 22:00, …) but all groups are inactive (Dec 2026). The answer can hold hub settings: never commit it.
- The hub sends no UDP status messages to port 1902, so there is no push: polling only.
- After a shadow command the hub reports `0B`/`0A` and then `03` (intermediate) within 20–30 seconds (Schuifdeur and Zijkant, 19 Dec 2026). The cover then reads “open” with `elero_status: intermediate`; Home Assistant has no partly-open state.
- Not verified yet: whether a shutter moved with the remote shows up in `GetStates`, and the code for the ventilation (air) position.
- Reconfigure keeps the entry’s unique ID (the first address), so entity and device IDs never change with the IP address.

## Rules

- **Go easy on the hub.** It’s a small device: Jordy chose a 15-minute idle read and 10 seconds while a shutter moves (Dec 2026). Don’t poll faster; only the shutters he moves from Home Assistant, Apple Home or, in emergencies, the Centero app need to show up.
- **Never type Jordy’s hub password.** He runs requests that need it himself.
- **Live tests only on the back shutters** (addresses 03 and 04), never the front or side ones (01 and 02), and always back to how they were.
- **No real identifiers in the repo.** No password, IP address or MAC of Jordy’s hub in code, tests, docs or commit messages; tests use 192.0.2.x.
- **Don’t change what Apple Home shows.** Jordy’s HomeKit Bridge shares only the entities he picks; don’t add this integration’s covers to it unless he asks.
- No new third-party dependencies (the manifest has no requirements; `aiohttp` comes with Home Assistant) without asking Jordy.

## Testing

```sh
pip install pytest-homeassistant-custom-component
pytest                                                                                      # tests_ha
pytest -c /dev/null --rootdir . -p no:homeassistant -p no:socket -o asyncio_mode=auto tests # tests
```

If every `tests_ha` test errors before it starts, a package is newer than Home Assistant’s own version list allows: run the second install line from `validate.yml`.

GitHub Actions runs both, plus HACS validation and hassfest (`.github/workflows/validate.yml`).

## Releasing

1. Bump `version` in `manifest.json`.
2. Add the version’s entry to CHANGELOG.md (`## X.Y.Z — YYYY-MM-DD`, end-user bullets).
3. Update the README if what it says changed.
4. After Jordy approves the notes, tag `vX.Y.Z` and create the GitHub release with the notes. HACS offers the latest releases. Release notes are for the end user: professional and concise, saying what changed for them, and never mentioning tests, reviews, AI tools or how a problem was found.
