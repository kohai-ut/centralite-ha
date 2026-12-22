"""Re-importing a JetStream project file and following changed Device IDs."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_BUTTON_IDS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_NONDIMMABLE_LOADS,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
    SYSTEM_JETSTREAM,
)
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
    DeviceEditError,
    unit_identifier,
)
from custom_components.centralite.jetstream_reimport import (
    CONF_UNIT_MACS,
    apply_comparison,
    compare,
    move_ids,
    rekey_unique_id,
)
from custom_components.centralite.parsers.jts import JtsConfig, parse_jts

from .conftest import FakeProtocol

_JS = "custom_components.centralite.protocol.jetstream.JetStreamProtocol"
_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"

A, B, C, D = "AA01", "BB02", "CC03", "DD04"


def _stored(**extra):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [6, 8, 20],
        CONF_BUTTON_IDS: [[6, 1], [8, 1], [8, 2]],
        CONF_SCENE_IDS: [7, 34],
        CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE,
        CONF_UNIT_MACS: {"6": A, "8": B, "20": C},
    }
    data.update(extra)
    options = {
        OPT_LOAD_NAMES: {"6": "Keypad", "8": "Flood", "20": "Hall"},
        OPT_SCENE_NAMES: {"7": "Night", "34": "Front"},
        OPT_SWITCH_NAMES: {"008.01": "Flood B1"},
        OPT_NONDIMMABLE_LOADS: [20],
    }
    return data, options


def _file(loads, macs, *, dimmable=None, buttons=None, scenes=None, duplicates=None):
    return JtsConfig(
        loads=loads,
        macs=macs,
        dimmable=dimmable or {i: True for i in loads},
        buttons=buttons or {},
        scenes=scenes if scenes is not None else {7: "Night", 34: "Front"},
        duplicates=duplicates or {},
    )


# --- parser ----------------------------------------------------------------


def test_parser_reads_the_factory_mac():
    xml = """<GulfStreamCL><DeviceList>
      <Device><DeviceID>8</DeviceID><Name>Flood</Name><EmberID> bb02 </EmberID>
        <SendThirdParty>true</SendThirdParty></Device>
      <Device><DeviceID>9</DeviceID><Name>NoMac</Name>
        <SendThirdParty>true</SendThirdParty></Device>
    </DeviceList></GulfStreamCL>"""
    cfg = parse_jts(xml)
    assert cfg.macs == {8: "BB02"}
    assert set(cfg.loads) == {8, 9}


# --- compare ---------------------------------------------------------------


def test_identical_file_changes_nothing():
    data, options = _stored()
    cmp = compare(
        data,
        options,
        _file(
            {6: "Keypad", 8: "Flood", 20: "Hall"},
            {6: A, 8: B, 20: C},
            dimmable={6: True, 8: True, 20: False},
        ),
    )
    assert not cmp.has_changes
    assert cmp.unchanged == 3


def test_a_device_whose_id_changed_is_recognised_by_mac():
    data, options = _stored()
    # Keypad moved 6 -> 122; Flood moved 8 -> 6; Hall untouched.
    cmp = compare(
        data,
        options,
        _file(
            {122: "Keypad", 6: "Flood", 20: "Hall"},
            {122: A, 6: B, 20: C},
            dimmable={122: True, 6: True, 20: False},
        ),
    )
    assert sorted(cmp.moved) == [(6, 122), (8, 6)]
    assert cmp.new_units == () and cmp.missing_units == () and cmp.blocked == ()


def test_new_missing_renamed_and_type_changes():
    data, options = _stored()
    cmp = compare(
        data,
        options,
        _file(
            {8: "Driveway Flood", 20: "Hall", 81: "Porch"},
            {8: B, 20: C, 81: D},
            dimmable={8: True, 20: True, 81: True},
            buttons={(8, 1): "", (8, 3): "", (81, 1): ""},
            scenes={7: "Night", 40: "Party"},
        ),
    )
    assert cmp.moved == ()
    assert cmp.new_units == (81,)
    assert cmp.missing_units == (6,)
    assert cmp.renamed == ((8, "Flood", "Driveway Flood"),)
    assert cmp.type_changed == (20,)
    assert cmp.new_buttons == ((8, 3),)
    assert cmp.new_scenes == (40,)
    assert cmp.missing_scenes == (34,)


def test_devices_without_a_stored_mac_match_by_id_only():
    data, options = _stored(**{CONF_UNIT_MACS: {}})
    cmp = compare(
        data, options, _file({6: "Keypad", 8: "Flood", 99: "Hall"}, {6: A, 8: B, 99: C})
    )
    assert cmp.moved == ()
    assert cmp.new_units == (99,) and cmp.missing_units == (20,)


def test_duplicate_ids_in_the_file_are_never_matched_as_moved():
    data, options = _stored()
    cmp = compare(
        data,
        options,
        _file(
            {5: "Flood", 6: "Keypad", 20: "Hall"},
            {5: B, 6: A, 20: C},
            duplicates={5: ("Flood", "Other")},
        ),
    )
    assert cmp.moved == ()
    assert cmp.missing_units == (8,) and cmp.new_units == (5,)


def test_move_onto_an_id_still_held_by_a_vanished_device_is_blocked():
    data, options = _stored()
    # Flood moved 8 -> 6, and the keypad that was 6 is gone from the file.
    cmp = compare(data, options, _file({6: "Flood", 20: "Hall"}, {6: B, 20: C}))
    assert cmp.moved == ((8, 6),)
    assert cmp.blocked == ((8, 6),)
    assert cmp.missing_units == (6,)
    with pytest.raises(DeviceEditError) as err:
        apply_comparison(data, options, _file({6: "Flood", 20: "Hall"}, {6: B, 20: C}), cmp)
    assert err.value.code == "id_occupied"


# --- apply -----------------------------------------------------------------


def test_apply_moves_adds_and_keeps_missing_by_default():
    data, options = _stored()
    file = _file(
        {122: "Keypad", 6: "Flood", 81: "Porch"},
        {122: A, 6: B, 81: D},
        dimmable={122: True, 6: True, 81: False},
        buttons={(81, 1): ""},
        scenes={7: "Night", 40: "Party"},
    )
    cmp = compare(data, options, file)
    new_data, new_options = apply_comparison(data, options, file, cmp)

    assert new_data[CONF_LOAD_IDS] == [6, 20, 81, 122]  # 20 kept: not ticked
    assert new_data[CONF_BUTTON_IDS] == [[6, 1], [6, 2], [81, 1], [122, 1]]
    assert new_data[CONF_SCENE_IDS] == [7, 34, 40]  # 34 kept
    assert new_data[CONF_UNIT_MACS] == {"6": B, "20": C, "81": D, "122": A}
    assert new_options[OPT_LOAD_NAMES] == {
        "122": "Keypad", "6": "Flood", "20": "Hall", "81": "Porch",
    }
    assert new_options[OPT_SWITCH_NAMES] == {"006.01": "Flood B1"}
    assert new_options[OPT_NONDIMMABLE_LOADS] == [20, 81]
    assert new_options[OPT_SCENE_NAMES]["40"] == "Party"
    assert data[CONF_LOAD_IDS] == [6, 8, 20]  # input untouched


def test_apply_removes_only_what_was_ticked_and_takes_names_on_request():
    data, options = _stored()
    file = _file({6: "Flood Light", 20: "Hall"}, {6: B, 20: C}, dimmable={6: True, 20: False},
                 scenes={7: "Night"})
    cmp = compare(data, options, file)
    new_data, new_options = apply_comparison(
        data, options, file, cmp, remove_units={6}, remove_scenes={34}, take_names=True
    )
    assert new_data[CONF_LOAD_IDS] == [6, 20]
    assert new_data[CONF_UNIT_MACS] == {"6": B, "20": C}
    assert new_data[CONF_SCENE_IDS] == [7]
    assert new_options[OPT_LOAD_NAMES] == {"6": "Flood Light", "20": "Hall"}


def test_apply_skips_new_devices_and_scenes_that_were_declined():
    data, options = _stored()
    file = _file(
        {6: "Keypad", 8: "Flood", 20: "Hall", 13: "Bridge", 81: "Porch"},
        {6: A, 8: B, 20: C, 13: D, 81: "EE05"},
        dimmable={6: True, 8: True, 20: False, 13: True, 81: True},
        buttons={(13, 1): "", (81, 1): ""},
        scenes={7: "Night", 34: "Front", 40: "Party", 41: "Other"},
    )
    cmp = compare(data, options, file)
    assert cmp.new_units == (13, 81) and cmp.new_scenes == (40, 41)
    new_data, new_options = apply_comparison(
        data, options, file, cmp, skip_units={13}, skip_scenes={41}
    )
    assert new_data[CONF_LOAD_IDS] == [6, 8, 20, 81]
    assert [13, 1] not in new_data[CONF_BUTTON_IDS]
    assert [81, 1] in new_data[CONF_BUTTON_IDS]
    assert "13" not in new_data[CONF_UNIT_MACS]
    assert "13" not in new_options[OPT_LOAD_NAMES]
    assert new_data[CONF_SCENE_IDS] == [7, 34, 40]
    assert "41" not in new_options[OPT_SCENE_NAMES]


def test_move_ids_swap_and_validation():
    data, options = _stored()
    new_data, new_options = move_ids(data, options, {6: 8, 8: 6})
    assert new_data[CONF_BUTTON_IDS] == [[6, 1], [6, 2], [8, 1]]
    assert new_options[OPT_LOAD_NAMES] == {"8": "Keypad", "6": "Flood", "20": "Hall"}
    assert new_data[CONF_UNIT_MACS] == {"8": A, "6": B, "20": C}
    for mapping, code in (({8: 20}, "id_occupied"), ({8: 200}, "id_out_of_range"),
                          ({44: 45}, "unknown_device")):
        with pytest.raises(DeviceEditError) as err:
            move_ids(data, options, mapping)
        assert err.value.code == code


def test_rekey_unique_id():
    m = {8: 6}
    assert rekey_unique_id("E", "E_load_008", m) == "E_load_006"
    assert rekey_unique_id("E", "E_unit_id_008", m) == "E_unit_id_006"
    assert rekey_unique_id("E", "E_button_event_008_02", m) == "E_button_event_006_02"
    assert rekey_unique_id("E", "E_button_008_01", m) == "E_button_006_01"
    assert rekey_unique_id("E", "E_scene_008", m) is None
    assert rekey_unique_id("E", "E_load_020", m) is None
    assert rekey_unique_id("X", "E_load_008", m) is None


# --- flows -----------------------------------------------------------------


def _xml(devices, scenes=((7, "Night"), (34, "Front"))):
    devs = "".join(
        f"<Device><DeviceID>{i}</DeviceID><Name>{n}</Name><EmberID>{mac}</EmberID>"
        f"<Dimmer>{'true' if dim else 'false'}</Dimmer>"
        "<SendThirdParty>true</SendThirdParty><Active>true</Active>"
        "<buttonList><Button><ID>0</ID><tap><BtnAction>1</BtnAction></tap></Button>"
        "</buttonList></Device>"
        for i, n, mac, dim in devices
    )
    scn = "".join(f"<Scene><ID>{i}</ID><Name>{n}</Name></Scene>" for i, n in scenes)
    return f"<GulfStreamCL><DeviceList>{devs}</DeviceList><SceneList>{scn}</SceneList></GulfStreamCL>"


def _rows(hass, entry):
    reg = er.async_get(hass)
    return {
        row.unique_id.removeprefix(f"{entry.entry_id}_"): row
        for row in er.async_entries_for_config_entry(reg, entry.entry_id)
    }


async def _loaded(hass):
    data, options = _stored()
    data[CONF_BUTTON_IDS] = [[6, 1], [8, 1], [20, 1]]
    options.pop(OPT_SWITCH_NAMES)
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, options=options, title="JS",
        unique_id="jetstream@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    patcher = patch(_JS, return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True))
    patcher.start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, patcher


async def test_reconfigure_follows_a_changed_id_and_keeps_the_entities(hass):
    entry, patcher = await _loaded(hass)
    try:
        ent = er.async_get(hass)
        before = _rows(hass, entry)
        flood = before["load_008"]
        ent.async_update_entity(flood.entity_id, name="My flood", icon="mdi:star")
        device = dr.async_get(hass).async_get_device_by_identifier(
            unit_identifier(entry.entry_id, 8), entry.entry_id
        )
        from homeassistant.helpers import area_registry as ar

        yard = ar.async_get(hass).async_create("Yard")
        dr.async_get(hass).async_update_device(
            device.id, name_by_user="Driveway", area_id=yard.id
        )

        result = await entry.start_reconfigure_flow(hass)
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reconfigure"
        # Flood 8 -> 9; keypad 6 and Hall 20 as before; a new Porch at 81;
        # scene 34 no longer in the file.
        text = _xml(
            [(6, "Keypad", A, True), (9, "Flood", B, True), (20, "Hall", C, False),
             (81, "Porch", D, True)],
            scenes=((7, "Night"),),
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"jts_text": text}
        )
        assert result["step_id"] == "reimport_confirm"
        ph = result["description_placeholders"]
        assert "008" in ph["moved"] and "009" in ph["moved"]
        assert "081" in ph["new"]
        assert "034" in ph["missing_scenes"]
        assert ph["blocked_note"] == ""
        assert entry.data[CONF_LOAD_IDS] == [6, 8, 20]  # nothing saved yet

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": False}
        )
        assert result["errors"] == {"confirm": "confirm_required"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"

        assert entry.data[CONF_LOAD_IDS] == [6, 9, 20, 81]
        assert entry.data[CONF_SCENE_IDS] == [7, 34]  # kept: not ticked
        after = _rows(hass, entry)
        assert "load_008" not in after
        moved = after["load_009"]
        assert (moved.id, moved.entity_id, moved.name, moved.icon) == (
            flood.id, flood.entity_id, "My flood", "mdi:star",
        )
        for old, new in (("button_event_008_01", "button_event_009_01"),
                         ("unit_id_008", "unit_id_009")):
            assert after[new].id == before[old].id
        same_device = dr.async_get(hass).async_get(device.id)
        assert same_device.identifiers == {unit_identifier(entry.entry_id, 9)}
        assert same_device.name_by_user == "Driveway"
        assert same_device.area_id == yard.id  # areas are Home Assistant's own
        assert hass.states.get(after["unit_id_009"].entity_id).state == "9"
        assert "load_081" in after and after["load_006"].id == before["load_006"].id
    finally:
        await hass.async_block_till_done()
        patcher.stop()


async def test_reconfigure_removes_a_missing_device_only_when_ticked(hass):
    entry, patcher = await _loaded(hass)
    try:
        result = await entry.start_reconfigure_flow(hass)
        text = _xml([(6, "Keypad", A, True), (8, "Flood", B, True)])
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"jts_text": text}
        )
        assert "020" in result["description_placeholders"]["missing"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True, "remove_units": ["20"]}
        )
        await hass.async_block_till_done()
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_LOAD_IDS] == [6, 8]
        assert not {s for s in _rows(hass, entry) if "_020" in s}
        assert dr.async_get(hass).async_get_device_by_identifier(
            unit_identifier(entry.entry_id, 20), entry.entry_id
        ) is None
    finally:
        await hass.async_block_till_done()
        patcher.stop()


async def test_reconfigure_can_decline_a_new_device_and_scene(hass):
    entry, patcher = await _loaded(hass)
    try:
        before = set(_rows(hass, entry))
        result = await entry.start_reconfigure_flow(hass)
        text = _xml(
            [(6, "Keypad", A, True), (8, "Flood", B, True), (20, "Hall", C, False),
             (13, "RS232 Bridge", D, True)],
            scenes=((7, "Night"), (34, "Front"), (40, "Party")),
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"jts_text": text}
        )
        schema = result["data_schema"].schema
        assert [o["value"] for o in schema["skip_units"].config["options"]] == ["13"]
        assert [o["value"] for o in schema["skip_scenes"].config["options"]] == ["40"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"confirm": True, "skip_units": ["13"], "skip_scenes": ["40"]},
        )
        await hass.async_block_till_done()
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_LOAD_IDS] == [6, 8, 20]
        assert entry.data[CONF_SCENE_IDS] == [7, 34]
        assert set(_rows(hass, entry)) == before
        # The addresses of the devices that are set up were still captured.
        assert entry.data[CONF_UNIT_MACS] == {"6": A, "8": B, "20": C}
    finally:
        await hass.async_block_till_done()
        patcher.stop()


async def test_reconfigure_explains_the_mark_only_when_a_device_is_marked(hass):
    entry, patcher = await _loaded(hass)
    try:
        result = await entry.start_reconfigure_flow(hass)
        # Flood moved 8 -> 6 while the keypad that was 6 is gone from the file.
        text = _xml([(6, "Flood", B, True), (20, "Hall", C, False)])
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"jts_text": text}
        )
        ph = result["description_placeholders"]
        assert "(*)" in ph["moved"] and "(*)" in ph["blocked_note"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True}
        )
        assert result["errors"] == {"base": "id_occupied"}
    finally:
        await hass.async_block_till_done()
        patcher.stop()


async def test_reconfigure_rejects_a_bad_file_and_is_jetstream_only(hass):
    entry, patcher = await _loaded(hass)
    try:
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"jts_text": "not xml"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "jts_unreadable"}
    finally:
        await hass.async_block_till_done()
        patcher.stop()

    elegance = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE, "port": "/dev/ttyUSB1", "baud": 19200,
              CONF_LOAD_IDS: [1], CONF_SWITCH_IDS: [5]},
        title="ELG", unique_id="elegance@/dev/ttyUSB1",
    )
    elegance.add_to_hass(hass)
    with patch(_ELG, return_value=FakeProtocol(bulk_loads={1: True})):
        assert await hass.config_entries.async_setup(elegance.entry_id)
        await hass.async_block_till_done()
        result = await elegance.start_reconfigure_flow(hass)
        assert result["type"] is FlowResultType.ABORT
        # Elegance has its own re-read; on the single-device layout it says so.
        assert result["reason"] == "reconfigure_elg_needs_new_layout"


async def test_reconfigure_is_refused_on_the_old_single_device_layout(hass):
    """New features are built on the per-device layout only."""
    data, options = _stored()
    del data[CONF_TOPOLOGY]
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, options=options,
        title="JS old", unique_id="jetstream@/dev/ttyUSB9",
    )
    entry.add_to_hass(hass)
    with patch(_JS, return_value=FakeProtocol()):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        result = await entry.start_reconfigure_flow(hass)
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_needs_new_layout"
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_change_a_device_id_by_hand(hass):
    entry, patcher = await _loaded(hass)
    try:
        before = _rows(hass, entry)
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert "change_id" in result["menu_options"]
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "change_id"}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"device": "8", "new_id": 20}
        )
        assert result["errors"] == {"new_id": "id_occupied"}
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"device": "8", "new_id": 122}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert entry.data[CONF_LOAD_IDS] == [6, 20, 122]
        assert entry.data[CONF_UNIT_MACS]["122"] == B
        after = _rows(hass, entry)
        assert after["load_122"].id == before["load_008"].id
        assert after["load_122"].entity_id == before["load_008"].entity_id
    finally:
        await hass.async_block_till_done()
        patcher.stop()


async def test_new_jetstream_entry_stores_macs(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM, "port": "/dev/ttyUSB9", "baud": 19200},
    )
    with patch(_JS, return_value=FakeProtocol(supports_bulk=False, supports_scene_push=True)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"elg_text": _xml([(8, "Flood", "bb02", True)])}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_UNIT_MACS] == {"8": "BB02"}
