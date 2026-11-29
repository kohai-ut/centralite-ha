"""Removing a single keypad button or a scene after setup."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_BUTTON_IDS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_JETSTREAM,
)
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
    DeviceEditError,
    remove_button,
    remove_scene,
    unit_identifier,
)

from .conftest import FakeProtocol

_JS = "custom_components.centralite.protocol.jetstream.JetStreamProtocol"

_DATA = {
    CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM,
    "port": "/dev/ttyUSB0",
    "baud": 19200,
    # 34 is both a load and a scene: the two must never be confused.
    CONF_LOAD_IDS: [1, 34],
    CONF_BUTTON_IDS: [[1, 1], [1, 2], [90, 1]],
    CONF_SCENE_IDS: [7, 34],
    CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE,
}
_OPTIONS = {
    OPT_LOAD_NAMES: {"1": "Kitchen", "34": "Porch"},
    OPT_SCENE_NAMES: {"7": "Night", "34": "Front"},
    OPT_SWITCH_NAMES: {"001.01": "K1", "001.02": "K2"},
}


# --- pure helpers ----------------------------------------------------------


def test_remove_scene_leaves_the_load_with_the_same_number():
    data, options = remove_scene(_DATA, _OPTIONS, 34)
    assert data[CONF_SCENE_IDS] == [7]
    assert data[CONF_LOAD_IDS] == [1, 34]
    assert options[OPT_SCENE_NAMES] == {"7": "Night"}
    assert options[OPT_LOAD_NAMES] == _OPTIONS[OPT_LOAD_NAMES]
    assert _DATA[CONF_SCENE_IDS] == [7, 34]  # input untouched


def test_remove_button_takes_only_that_button():
    data, options = remove_button(_DATA, _OPTIONS, 1, 2)
    assert data[CONF_BUTTON_IDS] == [[1, 1], [90, 1]]
    assert data[CONF_LOAD_IDS] == [1, 34]
    assert options[OPT_SWITCH_NAMES] == {"001.01": "K1"}


@pytest.mark.parametrize(
    ("call", "code"),
    [
        (lambda: remove_scene(_DATA, _OPTIONS, 99), "unknown_scene"),
        (lambda: remove_button(_DATA, _OPTIONS, 1, 3), "unknown_button"),
    ],
)
def test_removing_something_not_configured_is_rejected(call, code):
    with pytest.raises(DeviceEditError) as err:
        call()
    assert err.value.code == code


# --- options flow ----------------------------------------------------------


def _suffixes(hass, entry):
    reg = er.async_get(hass)
    return {
        row.unique_id.removeprefix(f"{entry.entry_id}_")
        for row in er.async_entries_for_config_entry(reg, entry.entry_id)
    }


class _Flow:
    def __init__(self, hass):
        self.hass = hass
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            data=dict(_DATA),
            options=dict(_OPTIONS),
            title="JS",
            unique_id="jetstream@/dev/ttyUSB0",
        )
        self.entry.add_to_hass(hass)
        self._patch = patch(
            _JS,
            return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True),
        )

    async def __aenter__(self):
        self._patch.start()
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        return self

    async def __aexit__(self, *exc):
        await self.hass.async_block_till_done()
        self._patch.stop()

    async def menu(self, choice):
        result = await self.hass.config_entries.options.async_init(self.entry.entry_id)
        assert choice in result["menu_options"]
        return await self.step(result, {"next_step_id": choice})

    async def step(self, result, user_input):
        result = await self.hass.config_entries.options.async_configure(
            result["flow_id"], user_input
        )
        await self.hass.async_block_till_done()
        return result


async def test_remove_a_scene_from_configure(hass):
    async with _Flow(hass) as f:
        before = _suffixes(hass, f.entry)
        assert {"scene_034", "load_034"} <= before

        result = await f.menu("remove_scene")
        assert result["type"] is FlowResultType.FORM
        labels = {o["value"]: o["label"] for o in result["data_schema"].schema["scene"].config["options"]}
        assert labels == {"7": "007 Night", "34": "034 Front"}
        result = await f.step(result, {"scene": "34"})
        assert result["step_id"] == "remove_confirm"
        listed = result["description_placeholders"]["entities"]
        assert "switch." in listed and "light." not in listed

        result = await f.step(result, {"confirm": False})
        assert result["errors"] == {"confirm": "confirm_required"}
        result = await f.step(result, {"confirm": True})
        assert result["type"] is FlowResultType.CREATE_ENTRY

        assert f.entry.data[CONF_SCENE_IDS] == [7]
        assert _suffixes(hass, f.entry) == before - {"scene_034"}


async def test_remove_one_button_keeps_the_rest_of_the_device(hass):
    async with _Flow(hass) as f:
        before = _suffixes(hass, f.entry)
        result = await f.menu("remove_button")
        values = [o["value"] for o in result["data_schema"].schema["button"].config["options"]]
        assert values == ["1.1", "1.2", "90.1"]
        result = await f.step(result, {"button": "1.2"})
        assert result["step_id"] == "remove_confirm"
        result = await f.step(result, {"confirm": True})
        assert result["type"] is FlowResultType.CREATE_ENTRY

        gone = {"button_event_001_02", "button_press_001_02", "button_hold_001_02"}
        assert gone <= before
        assert _suffixes(hass, f.entry) == before - gone
        assert f.entry.data[CONF_BUTTON_IDS] == [[1, 1], [90, 1]]


async def test_removing_a_keypads_last_button_removes_its_device(hass):
    async with _Flow(hass) as f:
        registry = dr.async_get(hass)
        ident = unit_identifier(f.entry.entry_id, 90)
        keypad = registry.async_get_device_by_identifier(ident, f.entry.entry_id)
        assert keypad is not None

        result = await f.menu("remove_button")
        result = await f.step(result, {"button": "90.1"})
        result = await f.step(result, {"confirm": True})
        assert result["type"] is FlowResultType.CREATE_ENTRY

        assert registry.async_get(keypad.id) is None
        assert not {s for s in _suffixes(hass, f.entry) if "_090" in s}
        assert f.entry.data[CONF_LOAD_IDS] == [1, 34]
