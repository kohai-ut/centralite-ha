"""The Elegance "Inputs and scenes" lookup page, and diagnostics."""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_INPUT_SEND_ACTION,
    CONF_INPUT_TARGETS,
    CONF_LOAD_IDS,
    CONF_LOAD_REPORT_OFF,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_NONDIMMABLE_LOADS,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
)
from custom_components.centralite.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)
from custom_components.centralite.elegance_devices import input_rows, load_identifier
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
)

from .conftest import FakeProtocol

_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"

KNOWN = {
    CONF_INPUT_SEND_ACTION: [46],
    CONF_INPUT_TARGETS: {"46": ["L", 55], "27": ["S", 22], "99": ["L", 80]},
    CONF_LOAD_REPORT_OFF: [34],
}


def _entry(hass, *, known: bool = True, per_load: bool = True):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [34, 55],
        CONF_SWITCH_IDS: [27, 46, 99],
        CONF_SCENE_IDS: [9, 22],
    }
    if per_load:
        data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    if known:
        data.update(KNOWN)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={
            OPT_LOAD_NAMES: {"34": "Mantle Outlet", "55": "Office - Recessed"},
            OPT_SWITCH_NAMES: {"27": "Front Entry SW", "46": "Office SW"},
            OPT_SCENE_NAMES: {"22": "Upstairs ALL"},
            OPT_NONDIMMABLE_LOADS: [34],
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


def test_input_rows_resolve_targets_to_current_names():
    data = {CONF_SWITCH_IDS: [27, 46, 99], **KNOWN}
    options = {
        OPT_LOAD_NAMES: {"55": "Office - Recessed"},
        OPT_SWITCH_NAMES: {"46": "Office SW"},
        OPT_SCENE_NAMES: {"22": "Upstairs ALL"},
    }
    rows = {row.idx: row for row in input_rows(data, options)}
    assert (rows[46].label, rows[46].name) == ("B22 (46)", "Office SW")
    assert (rows[46].kind, rows[46].number, rows[46].target_name) == (
        "L", 55, "Office - Recessed",
    )
    assert rows[46].reports is True
    assert (rows[27].kind, rows[27].number, rows[27].target_name) == (
        "S", 22, "Upstairs ALL",
    )
    assert rows[27].reports is False
    # A target that is not in Home Assistant still shows its number.
    assert (rows[99].kind, rows[99].number, rows[99].target_name) == ("L", 80, "")


def test_input_rows_for_an_entry_with_nothing_stored():
    rows = input_rows({CONF_SWITCH_IDS: [46]}, {})
    assert rows[0].kind is None
    assert rows[0].reports is None


async def test_per_load_configure_offers_settings_and_the_lookup_page(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert set(result["menu_options"]) == {"settings", "inputs"}


async def test_lookup_page_lists_inputs_scenes_and_what_does_not_report(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "inputs"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "inputs"
    ph = result["description_placeholders"]
    assert "B22 (46) Office SW \u2192 055 Office - Recessed" in ph["to_loads"]
    assert "E3 (99) \u2192 080" in ph["to_loads"]
    assert "B3 (27) Front Entry SW \u2192 022 Upstairs ALL" in ph["to_scenes"]
    assert "B3 (27) Front Entry SW" in ph["silent_inputs"]
    assert "E3 (99)" in ph["silent_inputs"]
    assert "B22" not in ph["silent_inputs"]
    assert "034 Mantle Outlet" in ph["silent_loads"]
    assert "009" in ph["scenes"] and "022 Upstairs ALL" in ph["scenes"]
    assert ph["unknown"] == "\u2014"
    assert all(value.strip() != "-" for value in ph.values())

    # Submit goes back to the menu and changes nothing.
    before = dict(entry.data)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.MENU
    assert dict(entry.data) == before


async def test_lookup_page_says_when_nothing_is_stored_yet(hass):
    entry = _entry(hass, known=False)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "inputs"}
    )
    ph = result["description_placeholders"]
    assert "B22 (46) Office SW" in ph["unknown"]
    assert ph["to_loads"] == "\u2014"
    assert ph["silent_inputs"] == "\u2014"


async def test_entry_diagnostics_describe_loads_and_inputs(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    json.dumps(diag)
    assert diag["per_load_layout"] is True
    assert diag["per_device_layout"] is False
    inputs = {row["number"]: row for row in diag["elegance"]["inputs"]}
    assert inputs[46] == {
        "number": 46,
        "position": "B22 (46)",
        "name": "Office SW",
        "controls": "L",
        "controls_number": 55,
        "controls_name": "Office - Recessed",
        "third_party_output": True,
    }
    assert inputs[27]["third_party_output"] is False
    loads = {row["number"]: row for row in diag["elegance"]["loads"]}
    assert loads[34]["load_report"] is False
    assert loads[34]["dimmable"] is False
    assert loads[55]["load_report"] is True
    assert any(e.startswith("light.") for e in loads[55]["entities"])
    assert diag["elegance"]["stuck_inputs"] == []


async def test_diagnostics_for_an_older_entry_show_unknown_not_false(hass):
    entry = _entry(hass, known=False, per_load=False)
    await _setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    json.dumps(diag)
    assert diag["per_load_layout"] is False
    assert diag["elegance"]["inputs"][0]["third_party_output"] is None
    assert diag["elegance"]["loads"][0]["load_report"] is None


async def test_device_diagnostics_for_one_load(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    device = dr.async_get(hass).async_get_device_by_identifier(
        load_identifier(entry.entry_id, 55), entry.entry_id
    )
    diag = await async_get_device_diagnostics(hass, entry, device)
    json.dumps(diag)
    assert diag["load"]["number"] == 55
    assert diag["load"]["name"] == "Office - Recessed"
    # The inputs that control this load.
    assert [row["position"] for row in diag["inputs"]] == ["B22 (46)"]
