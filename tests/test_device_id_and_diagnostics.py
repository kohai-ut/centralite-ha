"""Where a user can see which Device ID Home Assistant is using.

Two standard places: a diagnostic "Device ID" sensor on each JetStream unit's
device page, and the integration's downloadable diagnostics.
"""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant.const import EntityCategory
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_BUTTON_IDS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    SYSTEM_ELEGANCE,
    SYSTEM_JETSTREAM,
)
from custom_components.centralite.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
    unit_identifier,
)
from custom_components.centralite.protocol import LoadEvent

from .conftest import FakeProtocol

_JS = "custom_components.centralite.protocol.jetstream.JetStreamProtocol"
_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"


def _entry(hass, *, per_device=True):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [1, 65],
        CONF_BUTTON_IDS: [[65, 1], [90, 2]],
        CONF_SCENE_IDS: [7],
    }
    if per_device:
        data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={OPT_LOAD_NAMES: {"1": "Kitchen", "65": "Bedroom"}},
        title="JS",
        unique_id="jetstream@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass, entry, target=_JS, proto=None):
    proto = proto or FakeProtocol(supports_bulk=False, supports_scene_push=True)
    with patch(target, return_value=proto):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return proto


def _sensors(hass, entry):
    reg = er.async_get(hass)
    return {
        row.unique_id.removeprefix(f"{entry.entry_id}_"): row
        for row in er.async_entries_for_config_entry(reg, entry.entry_id)
        if row.domain == "sensor"
    }


async def test_each_unit_has_a_diagnostic_device_id_sensor(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    sensors = _sensors(hass, entry)
    assert set(sensors) == {"unit_id_001", "unit_id_065", "unit_id_090"}

    row = sensors["unit_id_065"]
    assert row.entity_category is EntityCategory.DIAGNOSTIC
    assert row.translation_key == "device_id"
    assert row.disabled_by is None
    unit = dr.async_get(hass).async_get_device_by_identifier(
        unit_identifier(entry.entry_id, 65), entry.entry_id
    )
    assert row.device_id == unit.id
    assert hass.states.get(row.entity_id).state == "65"


async def test_no_device_id_sensor_on_the_original_layout_or_elegance(hass):
    entry = _entry(hass, per_device=False)
    await _setup(hass, entry)
    assert _sensors(hass, entry) == {}

    elegance = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
            "port": "/dev/ttyUSB1",
            "baud": 19200,
            CONF_LOAD_IDS: [1],
            CONF_SWITCH_IDS: [5],
        },
        title="ELG",
        unique_id="elegance@/dev/ttyUSB1",
    )
    elegance.add_to_hass(hass)
    await _setup(hass, elegance, _ELG, FakeProtocol(bulk_loads={1: True}))
    assert _sensors(hass, elegance) == {}


async def test_entry_diagnostics_list_every_stored_id(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    proto.load_cb(LoadEvent(idx=65, level=40))
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, entry)
    json.dumps(diag)  # must be plain JSON
    assert diag["entry"]["data"][CONF_LOAD_IDS] == [1, 65]
    assert diag["entry"]["data"][CONF_BUTTON_IDS] == [[65, 1], [90, 2]]
    assert diag["entry"]["data"][CONF_SCENE_IDS] == [7]
    assert diag["entry"]["options"][OPT_LOAD_NAMES]["65"] == "Bedroom"
    assert diag["connected"] is True
    assert diag["state"]["loads"]["65"] == {"on": True, "level": 40}
    units = {u["device_id"]: u for u in diag["units"]}
    assert set(units) == {1, 65, 90}
    assert units[65]["name"] == "Bedroom"
    assert units[65]["has_load"] is True
    assert units[65]["buttons"] == [1]
    assert units[90]["has_load"] is False
    assert any(e.startswith("light.") for e in units[65]["entities"])


async def test_device_diagnostics_for_one_unit_and_for_the_bridge(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    registry = dr.async_get(hass)
    unit = registry.async_get_device_by_identifier(
        unit_identifier(entry.entry_id, 65), entry.entry_id
    )
    diag = await async_get_device_diagnostics(hass, entry, unit)
    json.dumps(diag)
    assert diag["unit"]["device_id"] == 65
    assert diag["unit"]["buttons"] == [1]

    bridge = registry.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    diag = await async_get_device_diagnostics(hass, entry, bridge)
    assert "units" in diag  # the bridge page gives the whole entry
