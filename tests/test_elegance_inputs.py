"""Elegance inputs on the per-load layout: an event entity for wall presses and
a Tap button to press from Home Assistant, in place of the input switch."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from custom_components.centralite import device_trigger
from custom_components.centralite.const import (
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    EVENT_BUTTON,
    OPT_LOAD_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
)
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
)
from custom_components.centralite.protocol import SwitchEvent

from .conftest import FakeProtocol

_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"
_CLOCK = "custom_components.centralite.coordinator.monotonic"


def _entry(hass, *, per_load: bool):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [55],
        CONF_SWITCH_IDS: [46, 99],
        CONF_SCENE_IDS: [9],
    }
    if per_load:
        data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={
            OPT_LOAD_NAMES: {"55": "Office - Recessed"},
            OPT_SWITCH_NAMES: {"46": "Office - Recessed SW (3rd down)"},
        },
        title="Centralite Elegance",
        unique_id="elegance@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass, entry):
    proto = FakeProtocol(supports_bulk=True)
    with patch(_ELG, return_value=proto):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return proto


def _eid(hass, entry, domain, suffix):
    return er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{suffix}"
    )


def _panel(hass, entry):
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )


async def test_old_layout_keeps_the_input_switch_and_has_no_new_entities(hass):
    entry = _entry(hass, per_load=False)
    await _setup(hass, entry)
    assert _eid(hass, entry, "switch", "switch_046")
    assert _eid(hass, entry, "event", "input_event_046") is None
    assert _eid(hass, entry, "button", "input_tap_046") is None


async def test_per_load_has_event_and_tap_on_the_panel_and_no_input_switch(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    reg = er.async_get(hass)
    panel = _panel(hass, entry)

    assert _eid(hass, entry, "switch", "switch_046") is None
    assert _eid(hass, entry, "switch", "scene_009")  # scenes are not inputs

    event = reg.async_get(_eid(hass, entry, "event", "input_event_046"))
    tap = reg.async_get(_eid(hass, entry, "button", "input_tap_046"))
    assert event.device_id == panel.id
    assert tap.device_id == panel.id
    # The imported name, verbatim, for the event; a distinct name for the button.
    assert event.original_name == "Office - Recessed SW (3rd down)"
    assert hass.states.get(tap.entity_id).name == (
        "Centralite Elegance Tap Office - Recessed SW (3rd down)"
    )
    state = hass.states.get(event.entity_id)
    assert state.attributes["event_types"] == ["press_start", "press_end"]
    assert state.attributes["device_class"] == "button"


async def test_input_without_a_name_gets_translated_fallbacks(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    event = hass.states.get(_eid(hass, entry, "event", "input_event_099"))
    tap = hass.states.get(_eid(hass, entry, "button", "input_tap_099"))
    assert event.name == "Centralite Elegance Input 099"
    assert tap.name == "Centralite Elegance Tap input 099"


async def test_wall_press_and_release_fire_press_start_and_press_end(hass):
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    eid = _eid(hass, entry, "event", "input_event_046")

    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "press_start"

    proto.switch_cb(SwitchEvent(idx=46, button=0, action="release"))
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "press_end"

    # Another input's report does not touch this entity.
    before = hass.states.get(eid).state
    proto.switch_cb(SwitchEvent(idx=99, button=0, action="press"))
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == before


async def test_tap_button_presses_the_input(hass):
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _eid(hass, entry, "button", "input_tap_046")},
        blocking=True,
    )
    assert ("press_switch", 46) in proto.calls


async def test_panel_echo_of_a_home_assistant_press_does_not_fire_the_event(hass):
    """The panel reports a press sent on RS-232 as if it were a wall press."""
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    eid = _eid(hass, entry, "event", "input_event_046")
    bus = async_capture_events(hass, EVENT_BUTTON)
    start = hass.states.get(eid).state

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _eid(hass, entry, "button", "input_tap_046")},
        blocking=True,
    )
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="release"))
    await hass.async_block_till_done()

    assert hass.states.get(eid).state == start  # not a wall press
    # The older bus event is left exactly as it was: it still reports both.
    assert [e.data["type"] for e in bus] == ["press", "release"]

    # The echo is consumed once: the next report is a real wall press.
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "press_start"


async def test_an_echo_that_never_came_does_not_swallow_a_later_wall_press(hass):
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    eid = _eid(hass, entry, "event", "input_event_046")

    with patch(_CLOCK, return_value=1000.0):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _eid(hass, entry, "button", "input_tap_046")},
            blocking=True,
        )
    with patch(_CLOCK, return_value=1002.5):  # past the 2 s window
        proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
        await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "press_start"


async def test_echo_of_one_input_does_not_hide_another_inputs_wall_press(hass):
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _eid(hass, entry, "button", "input_tap_046")},
        blocking=True,
    )
    proto.switch_cb(SwitchEvent(idx=99, button=0, action="press"))
    await hass.async_block_till_done()
    other = hass.states.get(_eid(hass, entry, "event", "input_event_099"))
    assert other.attributes["event_type"] == "press_start"


async def test_moving_to_per_load_removes_the_input_switch_rows(hass):
    entry = _entry(hass, per_load=False)
    await _setup(hass, entry)
    assert _eid(hass, entry, "switch", "switch_046")
    scene = _eid(hass, entry, "switch", "scene_009")

    with patch(_ELG, return_value=FakeProtocol(supports_bulk=True)):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE}
        )
        await hass.async_block_till_done()

    assert _eid(hass, entry, "switch", "switch_046") is None
    assert _eid(hass, entry, "switch", "switch_099") is None
    assert _eid(hass, entry, "switch", "scene_009") == scene
    assert _eid(hass, entry, "event", "input_event_046")


async def test_old_device_triggers_offered_on_the_old_layout_only(hass):
    old = _entry(hass, per_load=False)
    await _setup(hass, old)
    triggers = await device_trigger.async_get_triggers(hass, _panel(hass, old).id)
    assert {t["type"] for t in triggers} == {"press", "release"}
    assert len(triggers) == 4


async def test_per_load_panel_and_load_devices_offer_no_old_device_triggers(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    assert await device_trigger.async_get_triggers(hass, _panel(hass, entry).id) == []
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        assert await device_trigger.async_get_triggers(hass, device.id) == []


async def test_a_saved_old_trigger_still_fires_on_the_per_load_layout(hass):
    entry = _entry(hass, per_load=True)
    proto = await _setup(hass, entry)
    panel = _panel(hass, entry)
    fired = []

    async def action(run_variables, context=None):
        fired.append(run_variables)

    remove = await device_trigger.async_attach_trigger(
        hass,
        {
            "platform": "device",
            "domain": DOMAIN,
            "device_id": panel.id,
            "type": "press",
            "subtype": "device_046_button_0",
        },
        action,
        {"trigger_data": {}, "variables": {}, "name": "t", "home_assistant_start": False},
    )
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await hass.async_block_till_done()
    remove()
    assert len(fired) == 1
