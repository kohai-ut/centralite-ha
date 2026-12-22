"""Reconfigure for Elegance (re-read the .elg) and Delete on a load device."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_DISABLED_LOADS,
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
from custom_components.centralite.elegance_devices import load_identifier
from custom_components.centralite.elegance_reimport import apply, compare
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
)
from custom_components.centralite.parsers.elg import parse_elg

from .conftest import FakeProtocol

_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"

DATA = {
    CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
    "port": "/dev/ttyUSB0",
    "baud": 19200,
    CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE,
    CONF_LOAD_IDS: [5, 7, 34],
    CONF_DISABLED_LOADS: [7],
    CONF_SWITCH_IDS: [27, 46],
    CONF_SCENE_IDS: [9, 22],
}
OPTIONS = {
    OPT_LOAD_NAMES: {"5": "Master Bath", "34": "Mantle"},
    OPT_SWITCH_NAMES: {"27": "Front Entry SW", "46": "Office SW"},
    OPT_SCENE_NAMES: {"9": "Office Scene", "22": "Upstairs ALL"},
    OPT_NONDIMMABLE_LOADS: [34],
}

# Against DATA: load 5 renamed and now a relay; load 7 still unnamed but now
# reports; load 34 gone; load 60 new; input 27 gone, 46 same, 118 new; scene 9
# renamed, 22 gone, 30 new.
ELG = """\
[LOAD 005]
  NAME=Master Bath-Recessed
  DIMMER=N
  AUX3=YES
[LOAD 007]
  NAME=
  DIMMER=Y
  AUX3=YES
[LOAD 034]
  NAME=
  DIMMER=N
  AUX3=NO
[LOAD 060]
  NAME=Pantry
  DIMMER=Y
  AUX3=NO
[SCENE 09- Office All]
  LOAD_007- x
[SCENE 30- Party]
  LOAD_005- x
[B22]
  LOAD/SCENE=L
  #=5
  NAME=Office SW
  SENDACTION=True
  ACTIVE=1
[E22]
  LOAD/SCENE=S
  #=30
  NAME=Closet SW
  SENDACTION=False
  ACTIVE=1
"""


def test_compare_sorts_every_difference():
    diff = compare(DATA, OPTIONS, parse_elg(ELG))
    assert diff.new_loads == [60]
    assert diff.missing_loads == [34]
    assert diff.new_inputs == [118]
    assert diff.missing_inputs == [27]
    assert diff.new_scenes == [30]
    assert diff.missing_scenes == [22]
    assert diff.renamed == [
        ("load", 5, "Master Bath", "Master Bath-Recessed"),
        ("scene", 9, "Office Scene", "Office All"),
    ]
    assert diff.dimmer_changed == [5]
    # load 7, input 46: in both and nothing differs.
    assert diff.unchanged == 2


def test_compare_of_the_same_file_finds_nothing():
    cfg = parse_elg(ELG)
    data, options = apply(DATA, OPTIONS, cfg, compare(DATA, OPTIONS, cfg), take_names=True,
                          remove_loads=[34], remove_inputs=[27], remove_scenes=[22])
    again = compare(data, options, cfg)
    assert not (again.new_loads or again.missing_loads or again.new_inputs)
    assert not (again.missing_inputs or again.new_scenes or again.missing_scenes)
    assert again.renamed == [] and again.dimmer_changed == []


def test_apply_adds_new_keeps_missing_and_keeps_held_names_by_default():
    cfg = parse_elg(ELG)
    data, options = apply(DATA, OPTIONS, cfg, compare(DATA, OPTIONS, cfg))
    assert data[CONF_LOAD_IDS] == [5, 7, 34, 60]  # 34 kept, 60 added
    assert data[CONF_SWITCH_IDS] == [27, 46, 118]
    assert data[CONF_SCENE_IDS] == [9, 22, 30]
    assert options[OPT_LOAD_NAMES] == {"5": "Master Bath", "34": "Mantle", "60": "Pantry"}
    assert options[OPT_SCENE_NAMES]["9"] == "Office Scene"
    assert options[OPT_SWITCH_NAMES]["118"] == "Closet SW"
    # Dimmer setting follows the file for loads the file has.
    assert options[OPT_NONDIMMABLE_LOADS] == [5, 34]
    # Load 7 reports now, so it is no longer held back as disabled.
    assert data[CONF_DISABLED_LOADS] == []
    # Reporting and targets are stored for what the entry now holds.
    assert data[CONF_INPUT_SEND_ACTION] == [46]
    assert data[CONF_INPUT_TARGETS] == {"46": ["L", 5], "118": ["S", 30]}
    assert data[CONF_LOAD_REPORT_OFF] == [34, 60]
    # Untouched keys survive.
    assert data[CONF_TOPOLOGY] == TOPOLOGY_PER_DEVICE and data["port"] == "/dev/ttyUSB0"


def test_apply_take_names_declines_and_removals():
    cfg = parse_elg(ELG)
    data, options = apply(
        DATA,
        OPTIONS,
        cfg,
        compare(DATA, OPTIONS, cfg),
        skip_loads=[60],
        skip_inputs=[118],
        skip_scenes=[30],
        remove_loads=[34, 5],  # 5 is not missing: ignored
        remove_inputs=[27],
        remove_scenes=[22],
        take_names=True,
    )
    assert data[CONF_LOAD_IDS] == [5, 7]
    assert data[CONF_SWITCH_IDS] == [46]
    assert data[CONF_SCENE_IDS] == [9]
    assert options[OPT_LOAD_NAMES] == {"5": "Master Bath-Recessed"}
    assert options[OPT_SCENE_NAMES] == {"9": "Office All"}
    assert options[OPT_SWITCH_NAMES] == {"46": "Office SW"}
    assert options[OPT_NONDIMMABLE_LOADS] == [5]
    assert data[CONF_LOAD_REPORT_OFF] == []


def test_a_new_unnamed_load_that_does_not_report_arrives_disabled():
    cfg = parse_elg("[LOAD 090]\nNAME=\nAUX3=NO\n[SCENE 01- X]\nLOAD_090- x\n")
    data, _ = apply({CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE}, {}, cfg, compare({}, {}, cfg))
    assert data[CONF_LOAD_IDS] == [90]
    assert data[CONF_DISABLED_LOADS] == [90]


# --- through the flow -------------------------------------------------------


def _entry(hass, **data):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**DATA, **data},
        options=dict(OPTIONS),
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


def _load(hass, entry, idx):
    return dr.async_get(hass).async_get_device_by_identifier(
        load_identifier(entry.entry_id, idx), entry.entry_id
    )


async def test_reconfigure_asks_for_the_elg_and_shows_the_differences(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_elg"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": ELG}
    )
    assert result["step_id"] == "reimport_elg_confirm"
    ph = result["description_placeholders"]
    assert "060 Pantry" in ph["new_loads"]
    assert "034 Mantle" in ph["missing_loads"]
    assert "E22 (118) Closet SW" in ph["new_inputs"]
    assert "B3 (27) Front Entry SW" in ph["missing_inputs"]
    assert "030 Party" in ph["new_scenes"]
    assert "022 Upstairs ALL" in ph["missing_scenes"]
    assert "Master Bath \u2192 Master Bath-Recessed" in ph["renamed"]
    assert "005" in ph["dimmer_changed"]
    # What would not report if everything offered is accepted.
    assert "E22 (118) Closet SW" in ph["silent_inputs"]
    assert "060 Pantry" in ph["silent_loads"]
    assert all(value.strip() != "-" for value in ph.values())
    # Nothing has changed yet.
    assert entry.data[CONF_LOAD_IDS] == [5, 7, 34]


async def test_reconfigure_needs_the_box_ticked(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": ELG}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"confirm": False}
    )
    assert result["errors"] == {"confirm": "confirm_required"}
    assert entry.data[CONF_LOAD_IDS] == [5, 7, 34]


async def test_reconfigure_applies_keeps_rows_and_removes_only_what_is_ticked(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    reg = er.async_get(hass)
    light5 = reg.async_get(_eid(hass, entry, "light", "load_005"))
    assert reg.async_get(_eid(hass, entry, "light", "load_007")).disabled_by is not None
    assert _eid(hass, entry, "event", "input_event_027")

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": ELG}
    )
    with patch(_ELG, return_value=proto):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "confirm": True,
                "remove_inputs": ["27"],
                "remove_scenes": ["22"],
                "skip_scenes": ["30"],
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"

    # Existing light: same row, same entity ID.
    after5 = reg.async_get(_eid(hass, entry, "light", "load_005"))
    assert (after5.id, after5.entity_id) == (light5.id, light5.entity_id)
    # Load 34 was not ticked for removal: kept. Load 60 added, on its own device.
    assert _eid(hass, entry, "light", "load_034")
    assert _load(hass, entry, 60).name == "Pantry"
    # Load 7 reports now: the integration's own disable is lifted.
    assert reg.async_get(_eid(hass, entry, "light", "load_007")).disabled_by is None
    # Ticked removals are gone with their entities; the declined scene never arrived.
    assert _eid(hass, entry, "event", "input_event_027") is None
    assert _eid(hass, entry, "button", "input_tap_027") is None
    assert _eid(hass, entry, "switch", "scene_022") is None
    assert _eid(hass, entry, "switch", "scene_030") is None
    assert _eid(hass, entry, "event", "input_event_118")
    assert entry.data[CONF_INPUT_SEND_ACTION] == [46]


async def test_reconfigure_does_not_lift_a_disable_the_user_set(hass):
    entry = _entry(hass, **{CONF_DISABLED_LOADS: []})
    proto = await _setup(hass, entry)
    reg = er.async_get(hass)
    eid = _eid(hass, entry, "light", "load_007")
    reg.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": ELG}
    )
    with patch(_ELG, return_value=proto):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True}
        )
        await hass.async_block_till_done()
    assert reg.async_get(eid).disabled_by is er.RegistryEntryDisabler.USER


async def test_reconfigure_removing_a_load_removes_its_device(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    assert _load(hass, entry, 34) is not None
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": ELG}
    )
    with patch(_ELG, return_value=proto):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True, "remove_loads": ["34"]}
        )
        await hass.async_block_till_done()
    assert _load(hass, entry, 34) is None
    assert _eid(hass, entry, "light", "load_034") is None
    assert _eid(hass, entry, "sensor", "load_number_034") is None
    assert 34 not in entry.data[CONF_LOAD_IDS]


async def test_reconfigure_rejects_text_that_is_not_an_elg(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": "<xml>not this</xml>"}
    )
    assert result["step_id"] == "reconfigure_elg"
    assert result["errors"] == {"base": "elg_unreadable"}


async def test_reconfigure_is_refused_on_the_single_device_layout(hass):
    data = {k: v for k, v in DATA.items() if k != CONF_TOPOLOGY}
    entry = MockConfigEntry(domain=DOMAIN, data=data, options=dict(OPTIONS),
                            title="E", unique_id="elegance@/dev/ttyUSB3")
    entry.add_to_hass(hass)
    await _setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_elg_needs_new_layout"


async def test_first_reconfigure_of_an_older_entry_stores_reporting_with_no_other_change(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    assert CONF_INPUT_SEND_ACTION not in entry.data
    same = (
        "[LOAD 005]\nNAME=Master Bath\nDIMMER=Y\nAUX3=YES\n"
        "[LOAD 007]\nNAME=\nAUX3=NO\n[LOAD 034]\nNAME=Mantle\nDIMMER=N\nAUX3=YES\n"
        "[SCENE 09- Office Scene]\nLOAD_007- x\n[SCENE 22- Upstairs ALL]\n"
        "[B3]\nNAME=Front Entry SW\nSENDACTION=True\nLOAD/SCENE=S\n#=22\n"
        "[B22]\nNAME=Office SW\nSENDACTION=True\nLOAD/SCENE=L\n#=5\n"
    )
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"elg_text": same}
    )
    with patch(_ELG, return_value=proto):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True}
        )
        await hass.async_block_till_done()
    assert entry.data[CONF_INPUT_SEND_ACTION] == [27, 46]
    assert entry.data[CONF_LOAD_REPORT_OFF] == [7]
    assert entry.data[CONF_INPUT_TARGETS] == {"27": ["S", 22], "46": ["L", 5]}


# --- Delete on a load device ------------------------------------------------


async def _delete(hass, hass_ws_client, entry, device_id):
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": entry.entry_id,
            "device_id": device_id,
        }
    )
    return await client.receive_json()


async def test_delete_on_a_load_device_removes_the_load(hass, hass_ws_client):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    device = _load(hass, entry, 34)
    with patch(_ELG, return_value=proto):
        response = await _delete(hass, hass_ws_client, entry, device.id)
        await hass.async_block_till_done()
    assert response["success"]
    assert entry.data[CONF_LOAD_IDS] == [5, 7]
    assert "34" not in entry.options[OPT_LOAD_NAMES]
    assert entry.options[OPT_NONDIMMABLE_LOADS] == []
    assert _load(hass, entry, 34) is None
    assert _eid(hass, entry, "light", "load_034") is None
    assert _load(hass, entry, 5) is not None


async def test_the_panel_device_cannot_be_deleted(hass, hass_ws_client):
    entry = _entry(hass)
    await _setup(hass, entry)
    panel = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    response = await _delete(hass, hass_ws_client, entry, panel.id)
    assert not response["success"]
    assert entry.data[CONF_LOAD_IDS] == [5, 7, 34]


async def test_use_the_names_from_the_file_renames_the_load_device(hass):
    """Without the tick the held name stays; with it the device follows the file.
    A name the user set on the device is kept either way."""
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    assert _load(hass, entry, 5).name == "Master Bath"

    async def reconfigure(**ticks):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"elg_text": ELG}
        )
        with patch(_ELG, return_value=proto):
            await hass.config_entries.flow.async_configure(
                result["flow_id"], {"confirm": True, **ticks}
            )
            await hass.async_block_till_done()

    await reconfigure()
    assert _load(hass, entry, 5).name == "Master Bath"
    dev_reg.async_update_device(_load(hass, entry, 5).id, name_by_user="Bath cans")
    await reconfigure(take_names=True)
    device = _load(hass, entry, 5)
    assert device.name == "Master Bath-Recessed"
    assert device.name_by_user == "Bath cans"
