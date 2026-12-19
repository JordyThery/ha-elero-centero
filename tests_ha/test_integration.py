"""The integration inside Home Assistant."""

from datetime import timedelta

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.elero_centero.const import CONF_ASSUME_AFTER, CONF_NAMES, CONF_SCAN_INTERVAL, DOMAIN
from custom_components.elero_centero.diagnostics import async_get_config_entry_diagnostics

from .conftest import HOST, PASSWORD

DATA = {CONF_HOST: HOST, CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}
NAMES = {"01": "Side", "02": "Front", "03": "Sliding door", "04": "Kitchen"}


async def setup_entry(hass: HomeAssistant, options=None) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=HOST,
        data=DATA,
        options=options if options is not None else {CONF_NAMES: NAMES, CONF_SCAN_INTERVAL: 15, CONF_ASSUME_AFTER: 90},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow(hass: HomeAssistant, hub):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: f" {HOST} ", CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "names"
    assert result["description_placeholders"] == {"count": "4"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"shutter_01": "Side", "shutter_03": " Sliding door "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    assert result["options"] == {
        CONF_NAMES: {"01": "Side", "03": "Sliding door"},
        CONF_SCAN_INTERVAL: 15,
        CONF_ASSUME_AFTER: 90,
    }
    await hass.async_block_till_done()
    assert hass.states.get("cover.side").state == "open"
    assert hass.states.get("cover.sliding_door").state == "closed"
    assert hass.states.get("cover.shutter_02") is not None


@pytest.mark.parametrize(
    ("problem", "error"),
    [("password", "invalid_auth"), ("down", "cannot_connect"), ("empty", "no_shutters")],
)
async def test_config_flow_errors(hass: HomeAssistant, hub, problem, error):
    if problem == "password":
        hub.password = "other"
    elif problem == "down":
        hub.down = True
    else:
        hub.states.clear()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_same_hub_twice(hass: HomeAssistant, hub):
    await setup_entry(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_devices(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    devices = dr.async_get(hass)
    hub_device = devices.async_get_device(identifiers={(DOMAIN, HOST)})
    assert hub_device.name == "Elero Centero Home"
    side = devices.async_get_device(identifiers={(DOMAIN, f"{HOST}_01")})
    assert side.name == "Side"
    entity = er.async_get(hass).async_get("cover.side")
    assert entity.unique_id == f"{HOST}_01"
    assert entity.config_entry_id == entry.entry_id


async def test_open_close_stop(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    assert hub.commands == [("close", "04")]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.kitchen").state == "closing"

    await hass.services.async_call("cover", "stop_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    await hass.services.async_call("cover", "open_cover", {"entity_id": "cover.sliding_door"}, blocking=True)
    assert hub.commands[1:] == [("stop", "04"), ("open", "03")]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.kitchen").state == "open"  # stopped part way: not closed
    assert hass.states.get("cover.sliding_door").state == "opening"


async def test_assumed_end_position(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get("cover.kitchen")
    assert state.state == "closing"
    assert state.attributes["elero_status"] == "moving_down"
    assert not state.attributes.get("assumed_state")

    # the hub keeps saying "moving down": after 90 seconds it counts as closed
    for _ in range(20):
        freezer.tick(timedelta(seconds=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    state = hass.states.get("cover.kitchen")
    assert state.state == "closed"
    assert state.attributes["assumed_state"] is True

    # then the hub reports the real end position
    hub.set("04", 0x02)
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get("cover.kitchen")
    assert state.state == "closed"
    assert not state.attributes.get("assumed_state")
    assert state.attributes["elero_status"] == "bottom"


async def test_polling_pace(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert coordinator.update_interval == timedelta(minutes=15)

    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert coordinator.update_interval == timedelta(seconds=10)  # moving

    freezer.tick(timedelta(seconds=100))
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(seconds=30)  # assumed closed, waiting for the hub

    freezer.tick(timedelta(seconds=300))
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(minutes=15)  # gave up waiting: back to the idle pace

    hub.set("04", 0x02)
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(minutes=15)
    assert hass.states.get("cover.kitchen").state == "closed"


async def test_number_of_reads(hass: HomeAssistant, hub, freezer):
    """The hub is a small device: count every read over time, idle and after a command."""
    await setup_entry(hass)

    async def run(seconds: int) -> int:
        before = hub.reads
        for _ in range(seconds):
            freezer.tick(timedelta(seconds=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
        return hub.reads - before

    assert await run(30 * 60) == 2  # idle: every 15 minutes

    await hass.services.async_call(
        "cover", "close_cover", {"entity_id": ["cover.kitchen", "cover.sliding_door"]}, blocking=True
    )
    # two shutters at once: one read after the commands, every 10 s up to 90 s, every 30 s up to 6 minutes
    reads = await run(7 * 60)
    assert 15 <= reads <= 20, reads
    assert await run(30 * 60) == 2  # idle again, though the hub still says "moving down"


async def test_movement_seen_in_a_read(hass: HomeAssistant, hub, freezer):
    """A shutter moved from the Centero app counts from the read that first sees it moving, not the hub's clock."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hub.set("02", 0x0A)
    hub.updated["02"] = 0  # the hub's clock is far off
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(seconds=10)
    assert hass.states.get("cover.front").state == "opening"
    freezer.tick(timedelta(seconds=95))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("cover.front")
    assert state.state == "open"
    assert state.attributes["assumed_state"] is True


async def test_hub_unreachable_then_back(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass)
    hub.down = True
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.side").state == "unavailable"
    hub.down = False
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.side").state == "open"


async def test_command_fails_when_hub_is_down(hass: HomeAssistant, hub):
    await setup_entry(hass)
    hub.down = True
    with pytest.raises(HomeAssistantError, match="can't reach the hub"):
        await hass.services.async_call("cover", "open_cover", {"entity_id": "cover.front"}, blocking=True)
    assert hub.commands == []


async def test_setup_retries_when_hub_is_down(hass: HomeAssistant, hub):
    hub.down = True
    entry = MockConfigEntry(domain=DOMAIN, unique_id=HOST, data=DATA, options={})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_wrong_password_starts_reauth(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(hass)
    hub.password = "changed"
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]

    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "changed"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "changed"


async def test_reconfigure_keeps_password_and_follows_new_address(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.11", CONF_USERNAME: "user", CONF_PASSWORD: ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_HOST: "192.0.2.11", CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}
    assert entry.unique_id == "192.0.2.11"


async def test_options(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "shutter_01": "Side window",
            "shutter_02": "Front",
            "shutter_03": "",
            "shutter_04": "Kitchen",
            CONF_SCAN_INTERVAL: 5,
            CONF_ASSUME_AFTER: 60,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {
        CONF_NAMES: {"01": "Side window", "02": "Front", "04": "Kitchen"},
        CONF_SCAN_INTERVAL: 5,
        CONF_ASSUME_AFTER: 60,
    }
    assert entry.runtime_data.update_interval == timedelta(minutes=5)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"{HOST}_01")})
    assert device.name == "Side window"
    assert hass.states.get("cover.side").state == "open"  # the entity ID stays


async def test_run_action(hass: HomeAssistant, hub):
    await setup_entry(hass)
    await hass.services.async_call(DOMAIN, "run_action", {"action_id": "05"}, blocking=True)
    assert hub.commands == [("action", "05")]


async def test_run_action_without_hub(hass: HomeAssistant, hub):
    assert await async_setup_component(hass, DOMAIN, {})
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "run_action", {"action_id": "05"}, blocking=True)


async def test_new_shutter_appears(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass)
    hub.set("05", 0x01)
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.shutter_05").state == "open"


async def test_diagnostics_hide_connection(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert PASSWORD not in str(diag)
    assert HOST not in str(diag["entry"])
    assert diag["shutters"]["03"]["movement"] == "closed"


async def test_unload(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
