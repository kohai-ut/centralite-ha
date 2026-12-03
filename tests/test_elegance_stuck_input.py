"""A stuck Elegance input: pressed for a minute with no release.

Elegance keypad buttons are known to stick. The panel sends one press report
and nothing more until the button frees, so the only sign is time passing.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.centralite.const import (
    CONF_LOAD_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    INPUT_STUCK_SECONDS,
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


def _entry(hass, *, per_load: bool = True):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [55],
        CONF_SWITCH_IDS: [46, 99],
    }
    if per_load:
        data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={OPT_SWITCH_NAMES: {"46": "Office - Recessed SW"}},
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


def _sensor(hass, entry):
    return er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_stuck_input"
    )


def _issue(hass, entry):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"stuck_input_{entry.entry_id}")


async def _pass(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_sensor_exists_on_the_per_load_layout_only(hass):
    old = _entry(hass, per_load=False)
    await _setup(hass, old)
    assert _sensor(hass, old) is None


async def test_sensor_is_a_diagnostic_problem_sensor_and_starts_off(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    row = er.async_get(hass).async_get(_sensor(hass, entry))
    assert row.entity_category == "diagnostic"
    state = hass.states.get(row.entity_id)
    assert state.state == "off"
    assert state.attributes["device_class"] == "problem"
    assert state.attributes["inputs"] == []
    assert _issue(hass, entry) is None


async def test_a_normal_press_and_release_raises_nothing(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await _pass(hass, 45)  # a long hold, well inside the limit
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="release"))
    await _pass(hass, INPUT_STUCK_SECONDS + 5)
    assert hass.states.get(_sensor(hass, entry)).state == "off"
    assert _issue(hass, entry) is None


async def test_a_press_with_no_release_is_reported_then_clears_on_release(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await _pass(hass, INPUT_STUCK_SECONDS + 1)

    state = hass.states.get(_sensor(hass, entry))
    assert state.state == "on"
    assert state.attributes["inputs"] == ["B22 (46) Office - Recessed SW"]
    issue = _issue(hass, entry)
    assert issue is not None
    assert issue.translation_key == "stuck_input"
    assert "B22 (46) Office - Recessed SW" in issue.translation_placeholders["inputs"]
    assert issue.is_fixable is False

    proto.switch_cb(SwitchEvent(idx=46, button=0, action="release"))
    await hass.async_block_till_done()
    assert hass.states.get(_sensor(hass, entry)).state == "off"
    assert _issue(hass, entry) is None


async def test_two_stuck_inputs_are_both_named_and_clear_one_at_a_time(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    proto.switch_cb(SwitchEvent(idx=99, button=0, action="press"))
    await _pass(hass, INPUT_STUCK_SECONDS + 1)
    assert hass.states.get(_sensor(hass, entry)).attributes["inputs"] == [
        "B22 (46) Office - Recessed SW",
        "E3 (99)",
    ]
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="release"))
    await hass.async_block_till_done()
    state = hass.states.get(_sensor(hass, entry))
    assert state.state == "on"
    assert state.attributes["inputs"] == ["E3 (99)"]
    assert "B22" not in _issue(hass, entry).translation_placeholders["inputs"]


async def test_a_tap_from_home_assistant_is_never_reported_as_stuck(hass):
    """Its echo is not a wall press, even if the release echo goes missing."""
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    await hass.services.async_call(
        "button",
        "press",
        {
            "entity_id": er.async_get(hass).async_get_entity_id(
                "button", DOMAIN, f"{entry.entry_id}_input_tap_046"
            )
        },
        blocking=True,
    )
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await _pass(hass, INPUT_STUCK_SECONDS + 1)
    assert hass.states.get(_sensor(hass, entry)).state == "off"


async def test_a_lost_connection_clears_it(hass):
    """A release may have been missed while the link was down."""
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await _pass(hass, INPUT_STUCK_SECONDS + 1)
    assert _issue(hass, entry) is not None
    proto.disconnect_cb(OSError("gone"))
    await hass.async_block_till_done()
    assert _issue(hass, entry) is None


async def test_unload_cancels_the_timer_and_clears_the_notice(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.switch_cb(SwitchEvent(idx=46, button=0, action="press"))
    await _pass(hass, INPUT_STUCK_SECONDS + 1)
    proto.switch_cb(SwitchEvent(idx=99, button=0, action="press"))  # timer armed
    assert _issue(hass, entry) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, entry) is None
    # A lingering timer would fail the test at teardown.
