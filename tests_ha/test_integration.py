"""The integration inside Home Assistant."""

import asyncio
from datetime import timedelta

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.elero_centero.const import CONF_ASSUME_AFTER, CONF_NAMES, CONF_SCAN_INTERVAL, CONF_SHADOW, DOMAIN
from custom_components.elero_centero.diagnostics import async_get_config_entry_diagnostics

from .conftest import HOST, PASSWORD

DATA = {CONF_HOST: HOST, CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}


def device(hass: HomeAssistant, identifier: str) -> dr.DeviceEntry | None:
    """A device by its identifier (device_registry.async_get_device is deprecated in newer releases)."""
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        for dev in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if (DOMAIN, identifier) in dev.identifiers:
                return dev
    return None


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
        CONF_SHADOW: [],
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
    assert device(hass, HOST).name == "Elero Centero Home"
    side = device(hass, f"{HOST}_01")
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
    assert 15 <= reads <= 24, reads  # about 19; the exact count shifts by a read or two with timer jitter
    assert await run(30 * 60) == 2  # idle again, though the hub still says "moving down"


async def test_hub_down_mid_move_uses_idle_pace(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=10)
    hub.down = True
    before = hub.reads
    attempts = 0
    for _ in range(3600):
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    attempts = entry.runtime_data.update_interval
    assert attempts == timedelta(minutes=15)
    assert hub.reads == before  # the fake counts only answered reads


async def test_stale_movement_after_restart(hass: HomeAssistant, hub):
    """The hub still says "moving down" from long ago: no read burst and no "closing" after a restart."""
    hub.set("04", 0x0B)
    entry = await setup_entry(hass)
    state = hass.states.get("cover.kitchen")
    assert state.state == "closed"
    assert state.attributes["assumed_state"] is True
    assert entry.runtime_data.update_interval == timedelta(minutes=15)


async def test_stop_with_a_lingering_moving_report(hass: HomeAssistant, hub, freezer):
    """If the hub keeps reporting a movement after a stop, the shutter counts as stopped part way."""
    await setup_entry(hass)
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    await hass.services.async_call("cover", "stop_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    hub.set("04", 0x0B)  # the hub didn't register the stop
    for _ in range(20):
        freezer.tick(timedelta(seconds=10))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    state = hass.states.get("cover.kitchen")
    assert state.state == "open"  # part way, not "closed"
    assert state.attributes["assumed_state"] is True
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.kitchen").state == "closing"


async def test_command_with_wrong_password_starts_reauth(hass: HomeAssistant, hub):
    await setup_entry(hass)
    hub.password = "changed"
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call("cover", "open_cover", {"entity_id": "cover.kitchen"}, blocking=True)
    assert err.value.translation_key == "invalid_auth"
    await hass.async_block_till_done()
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]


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


async def _refuse_once(hass, hub, freezer):
    """The hub refuses one read (as after a password change that is then put back)."""
    hub.password = "changed"
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.side").state == "unavailable"
    hub.password = PASSWORD


async def test_same_password_again_brings_the_covers_back(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(hass)
    await _refuse_once(hass, hub, freezer)
    (flow,) = hass.config_entries.flow.async_progress()
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data == DATA
    assert hass.states.get("cover.side").state == "open"
    reads = hub.reads
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hub.reads == reads + 1  # reading again


async def test_reconfigure_without_changes_brings_the_covers_back(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(hass)
    await _refuse_once(hass, hub, freezer)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**DATA, CONF_PASSWORD: ""})
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert hass.states.get("cover.side").state == "open"


async def test_new_password_after_a_failed_start(hass: HomeAssistant, hub):
    """The password changed while Home Assistant was off: the entry never loaded, so nothing listens for changes."""
    hub.password = "changed"
    entry = MockConfigEntry(domain=DOMAIN, unique_id=HOST, data=DATA, options={CONF_NAMES: NAMES})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    await hass.config_entries.flow.async_configure(flow["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "changed"})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("cover.side").state == "open"


async def test_new_password_reloads_once(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass)
    await _refuse_once(hass, hub, freezer)
    hub.password = "changed"
    reads = hub.reads
    (flow,) = hass.config_entries.flow.async_progress()
    await hass.config_entries.flow.async_configure(flow["flow_id"], {CONF_USERNAME: "user", CONF_PASSWORD: "changed"})
    await hass.async_block_till_done()
    assert hub.reads == reads + 2  # the form's own check, then one start
    assert hass.states.get("cover.side").state == "open"


async def test_reconfigure_keeps_password_and_follows_new_address(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.11", CONF_USERNAME: "user", CONF_PASSWORD: ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_HOST: "192.0.2.11", CONF_USERNAME: "user", CONF_PASSWORD: PASSWORD}
    await hass.async_block_till_done()
    # same entry, entities and devices: nothing duplicated, nothing left unavailable
    assert entry.unique_id == HOST
    covers = [e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)]
    assert sorted(covers) == ["cover.front", "cover.kitchen", "cover.side", "cover.sliding_door"]
    assert hass.states.get("cover.side").state == "open"


async def test_reconfigure_to_an_address_in_use(hass: HomeAssistant, hub):
    entry = await setup_entry(hass)
    other = MockConfigEntry(domain=DOMAIN, unique_id="192.0.2.20", data={**DATA, CONF_HOST: "192.0.2.20"})
    other.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.20", CONF_USERNAME: "user", CONF_PASSWORD: ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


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
            CONF_SHADOW: ["03", "01"],
            CONF_SCAN_INTERVAL: 5,
            CONF_ASSUME_AFTER: 60,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {
        CONF_NAMES: {"01": "Side window", "02": "Front", "04": "Kitchen"},
        CONF_SHADOW: ["01", "03"],
        CONF_SCAN_INTERVAL: 5,
        CONF_ASSUME_AFTER: 60,
    }
    assert entry.runtime_data.update_interval == timedelta(minutes=5)
    assert device(hass, f"{HOST}_01").name == "Side window"
    assert hass.states.get("cover.side").state == "open"  # the entity ID stays


async def test_run_action(hass: HomeAssistant, hub):
    await setup_entry(hass)
    await hass.services.async_call(DOMAIN, "run_action", {"action_id": "05"}, blocking=True)
    assert hub.commands == [("action", "05")]


async def test_run_action_unquoted_id(hass: HomeAssistant, hub):
    await setup_entry(hass)
    await hass.services.async_call(DOMAIN, "run_action", {"action_id": 5}, blocking=True)
    assert hub.commands == [("action", "05")]


async def test_run_action_with_several_hubs(hass: HomeAssistant, hub):
    first = await setup_entry(hass)
    second = MockConfigEntry(domain=DOMAIN, unique_id="192.0.2.20", data={**DATA, CONF_HOST: "192.0.2.20"})
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "run_action", {"action_id": "05"}, blocking=True)
    await hass.services.async_call(
        DOMAIN, "run_action", {"action_id": "05", "config_entry_id": first.entry_id}, blocking=True
    )
    assert hub.commands == [("action", "05")]


async def remove_device(client, entry, dev: dr.DeviceEntry) -> dict:
    """Delete a device as its page in Home Assistant does."""
    await client.send_json_auto_id({"type": "config/device_registry/remove", "device_id": dev.id})
    answer = await client.receive_json()
    if not answer["success"] and answer["error"]["code"] == "unknown_command":  # before Home Assistant 2026.10
        await client.send_json_auto_id(
            {
                "type": "config/device_registry/remove_config_entry",
                "config_entry_id": entry.entry_id,
                "device_id": dev.id,
            }
        )
        answer = await client.receive_json()
    return answer


async def test_remove_a_shutter_the_hub_forgot(hass: HomeAssistant, hub, freezer, hass_ws_client):
    entry = await setup_entry(hass)
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    kitchen = device(hass, f"{HOST}_04")
    assert not (await remove_device(client, entry, kitchen))["success"]  # the hub still reports it
    del hub.states["04"]
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert (await remove_device(client, entry, kitchen))["success"]
    hub_device = device(hass, HOST)
    assert not (await remove_device(client, entry, hub_device))["success"]


async def test_remove_a_shutter_while_the_hub_is_down(hass: HomeAssistant, hub, hass_ws_client):
    entry = await setup_entry(hass)
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    hub.down = True
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    kitchen = device(hass, f"{HOST}_04")
    answer = await remove_device(client, entry, kitchen)
    assert not answer["success"]
    assert "rejected by integration" in answer["error"]["message"]  # refused, not an unknown error
    assert device(hass, f"{HOST}_04") is not None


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


async def test_shadow_position(hass: HomeAssistant, hub, freezer):
    entry = await setup_entry(
        hass, {CONF_NAMES: NAMES, CONF_SHADOW: ["03"], CONF_SCAN_INTERVAL: 15, CONF_ASSUME_AFTER: 90}
    )
    # only the shutter with a shadow position gets the button
    buttons = [
        e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "button"
    ]
    assert buttons == ["button.sliding_door_shadow_position"]

    hub.set("03", 0x01)
    await entry.runtime_data.async_refresh()
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.sliding_door_shadow_position"}, blocking=True
    )
    assert hub.commands == [("shadow", "03")]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.sliding_door").state == "closing"

    # the hub keeps saying "moving down": after 90 seconds it counts as part way, not closed
    for _ in range(12):
        freezer.tick(timedelta(seconds=10))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    state = hass.states.get("cover.sliding_door")
    assert state.state == "open"
    assert state.attributes["assumed_state"] is True

    # the hub reports the intermediate position
    hub.set("03", 0x03)
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = hass.states.get("cover.sliding_door")
    assert state.state == "open"
    assert state.attributes["elero_status"] == "intermediate"
    assert not state.attributes.get("assumed_state")

    # a close afterwards is a normal close again
    await hass.services.async_call("cover", "close_cover", {"entity_id": "cover.sliding_door"}, blocking=True)
    for _ in range(12):
        freezer.tick(timedelta(seconds=10))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert hass.states.get("cover.sliding_door").state == "closed"


async def test_shadow_button_follows_the_option(hass: HomeAssistant, hub):
    entry = await setup_entry(
        hass, {CONF_NAMES: NAMES, CONF_SHADOW: ["03", "01"], CONF_SCAN_INTERVAL: 15, CONF_ASSUME_AFTER: 90}
    )
    registry = er.async_get(hass)
    assert registry.async_get("button.side_shadow_position") is not None
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_SHADOW: ["03"]})
    await hass.async_block_till_done()
    assert registry.async_get("button.side_shadow_position") is None
    assert hass.states.get("button.side_shadow_position") is None
    assert hass.states.get("button.sliding_door_shadow_position") is not None


SHADOW_OPTIONS = {CONF_NAMES: NAMES, CONF_SHADOW: ["03"], CONF_SCAN_INTERVAL: 15, CONF_ASSUME_AFTER: 90}


async def tick(hass: HomeAssistant, freezer, seconds: int, step: int = 10) -> None:
    for _ in range(seconds // step):
        freezer.tick(timedelta(seconds=step))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def press_shadow(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.sliding_door_shadow_position"}, blocking=True
    )


async def test_shadow_from_the_bottom(hass: HomeAssistant, hub, freezer):
    await setup_entry(hass, SHADOW_OPTIONS)  # 03 is at the bottom
    await press_shadow(hass)
    await tick(hass, freezer, 10)
    assert hass.states.get("cover.sliding_door").state == "opening"
    await tick(hass, freezer, 100)
    state = hass.states.get("cover.sliding_door")
    assert state.state == "open"
    assert state.attributes["assumed_state"] is True


async def test_shadow_survives_a_reload(hass: HomeAssistant, hub, freezer):
    hub.set("03", 0x01)
    entry = await setup_entry(hass, SHADOW_OPTIONS)
    await press_shadow(hass)
    await tick(hass, freezer, 120)
    assert hass.states.get("cover.sliding_door").state == "open"
    await tick(hass, freezer, 2, step=1)  # let the stored shadow movement be written
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("cover.sliding_door")
    assert state.state == "open"  # still part way, not "closed"
    assert state.attributes["assumed_state"] is True


async def test_shadow_target_dropped_when_moved_elsewhere(hass: HomeAssistant, hub, freezer):
    hub.set("03", 0x02)
    await setup_entry(hass, SHADOW_OPTIONS)
    await press_shadow(hass)
    await tick(hass, freezer, 120)
    assert hass.states.get("cover.sliding_door").state == "open"
    hub.set("03", 0x0B)  # closed from the Centero app: a new movement with a new hub timestamp
    await tick(hass, freezer, 15 * 60, step=60)
    await tick(hass, freezer, 120)
    state = hass.states.get("cover.sliding_door")
    assert state.state == "closed"
    assert state.attributes["assumed_state"] is True


async def test_command_during_a_read_keeps_its_target(hass: HomeAssistant, hub, freezer):
    hub.set("03", 0x01)
    entry = await setup_entry(hass, SHADOW_OPTIONS)
    hub.hold_reads = asyncio.Event()
    read = hass.async_create_task(entry.runtime_data.async_refresh())
    await asyncio.sleep(0)  # the read takes its snapshot (03 at the top) and is still on its way
    await press_shadow(hass)
    hub.hold_reads.set()
    hub.hold_reads = None
    await read
    await tick(hass, freezer, 120)
    state = hass.states.get("cover.sliding_door")
    assert state.state == "open"  # part way, not "closed"
    assert state.attributes["assumed_state"] is True


async def test_options_save_while_the_hub_is_down(hass: HomeAssistant, hub):
    hub.down = True
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=HOST,
        data=DATA,
        options={CONF_NAMES: {"01": "Side"}, CONF_SHADOW: ["03"], CONF_SCAN_INTERVAL: 15, CONF_ASSUME_AFTER: 90},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"shutter_01": "Side", CONF_SHADOW: [], CONF_SCAN_INTERVAL: 20, CONF_ASSUME_AFTER: 90}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SHADOW] == []
