"""Moving an existing Elegance entry to one device per load (Configure menu)."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
)
from custom_components.centralite.elegance_devices import is_per_load, load_identifier
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
)
from custom_components.centralite.topology_migrate import (
    async_prepare_units,
    build_preview,
)

from .conftest import FakeProtocol

_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"


def _entry(hass, *, per_load: bool = False):
    data = {
        CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [5, 55],
        CONF_SWITCH_IDS: [46, 99],
        CONF_SCENE_IDS: [9],
    }
    if per_load:
        data[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={
            OPT_LOAD_NAMES: {"5": "Master Bath", "55": "Office - Recessed"},
            OPT_SWITCH_NAMES: {"46": "Office - Recessed SW"},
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


def _row(hass, entry, domain, suffix):
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{suffix}")
    return reg.async_get(eid) if eid else None


def _panel(hass, entry):
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )


def _load(hass, entry, idx):
    return dr.async_get(hass).async_get_device_by_identifier(
        load_identifier(entry.entry_id, idx), entry.entry_id
    )


def _notice(hass, entry):
    return ir.async_get(hass).async_get_issue(
        DOMAIN, f"elegance_layout_{entry.entry_id}"
    )


async def _open_move(hass, entry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "organize_loads"}
    )


async def test_preview_counts_loads_and_lists_only_input_switches(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    preview = build_preview(hass, entry)
    assert preview.units == 2
    assert preview.lights == 2
    assert sorted(preview.removed_switches) == sorted(
        [
            _row(hass, entry, "switch", "switch_046").entity_id,
            _row(hass, entry, "switch", "switch_099").entity_id,
        ]
    )
    assert _row(hass, entry, "switch", "scene_009").entity_id not in preview.removed_switches


async def test_preview_lists_lights_the_user_renamed(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    light = _row(hass, entry, "light", "load_005")
    er.async_get(hass).async_update_entity(light.entity_id, name="My bath")
    assert build_preview(hass, entry).renamed_lights == [light.entity_id]


async def test_old_layout_offers_the_move_and_settings(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert set(result["menu_options"]) == {"settings", "organize_loads"}


async def test_move_screen_shows_the_counts_and_requires_confirmation(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await _open_move(hass, entry)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "organize_loads"
    ph = result["description_placeholders"]
    assert (ph["units"], ph["lights"], ph["switches"]) == ("2", "2", "2")
    assert _row(hass, entry, "switch", "switch_046").entity_id in ph["switch_list"]
    assert all(value.strip() != "-" for value in ph.values())

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"confirm": False}
    )
    assert result["errors"] == {"confirm": "confirm_required"}
    assert not is_per_load(entry.data)


async def test_move_keeps_light_rows_and_areas_and_replaces_input_switches(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    areas = ar.async_get(hass)
    bath, basement = areas.async_create("Bath"), areas.async_create("Basement")
    panel = _panel(hass, entry)
    lighting = lr.async_get(hass).async_create("lighting").label_id
    dev_reg.async_update_device(panel.id, area_id=basement.id, labels={lighting})
    light5 = _row(hass, entry, "light", "load_005")
    light55 = _row(hass, entry, "light", "load_055")
    ent_reg.async_update_entity(light5.entity_id, area_id=bath.id)

    result = await _open_move(hass, entry)
    with patch(_ELG, return_value=proto):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"confirm": True}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert is_per_load(entry.data)

    after5 = _row(hass, entry, "light", "load_005")
    assert (after5.id, after5.entity_id) == (light5.id, light5.entity_id)
    assert after5.device_id == _load(hass, entry, 5).id
    assert _row(hass, entry, "light", "load_055").id == light55.id
    # A light with its own area hands it to its device; others follow the panel.
    assert _load(hass, entry, 5).area_id == bath.id
    assert after5.area_id is None
    assert _load(hass, entry, 55).area_id == basement.id
    assert _load(hass, entry, 5).labels == {lighting}
    assert _load(hass, entry, 5).name == "Master Bath"
    # Input switches are replaced; the scene stays where it was.
    assert _row(hass, entry, "switch", "switch_046") is None
    assert _row(hass, entry, "event", "input_event_046").device_id == panel.id
    assert _row(hass, entry, "switch", "scene_009").device_id == panel.id
    assert _notice(hass, entry) is None


async def test_prepare_does_not_overwrite_later_user_changes(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    den = ar.async_get(hass).async_create("Den")
    async_prepare_units(hass, entry)
    dr.async_get(hass).async_update_device(_load(hass, entry, 5).id, area_id=den.id)
    async_prepare_units(hass, entry)
    assert _load(hass, entry, 5).area_id == den.id


async def test_move_refused_while_the_panel_is_disabled(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    dr.async_get(hass).async_update_device(
        _panel(hass, entry).id, disabled_by=dr.DeviceEntryDisabler.USER
    )
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "organize_loads"}
    )
    assert result["type"] is FlowResultType.ABORT


async def test_per_load_entry_is_not_offered_the_move_again(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "organize_loads" not in result.get("menu_options", [])
    assert "organize" not in result.get("menu_options", [])


async def test_old_layout_raises_one_notice_and_per_load_none(hass):
    old = _entry(hass)
    await _setup(hass, old)
    issue = _notice(hass, old)
    assert issue is not None
    assert issue.translation_key == "elegance_layout_deprecated"
    assert issue.is_fixable is False
    # Not the JetStream notice.
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"jetstream_layout_{old.entry_id}"
    ) is None


async def test_per_load_layout_has_no_notice(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    assert _notice(hass, entry) is None


async def test_notice_goes_when_the_entry_is_removed(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    assert _notice(hass, entry) is not None
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _notice(hass, entry) is None


async def test_a_new_elegance_import_starts_on_the_per_load_layout(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"system_type": "elegance", "port": "/dev/ttyUSB7", "baud": 19200},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "elg_text": "[LOAD 001]\nNAME=Hall\nAUX3=YES\n",
            "load_ids_csv": "",
            "scene_ids_csv": "",
            "switch_ids_csv": "",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert is_per_load(result["data"])


# --- lights that carry their own stored name --------------------------------


async def _rename(hass, entry, suffix, name):
    row = _row(hass, entry, "light", suffix)
    er.async_get(hass).async_update_entity(row.entity_id, name=name)
    await hass.async_block_till_done()
    return row


async def _move(hass, entry, proto, **extra):
    result = await _open_move(hass, entry)
    with patch(_ELG, return_value=proto):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"confirm": True, **extra}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_move_screen_offers_the_name_choice_only_when_a_light_has_its_own_name(hass):
    entry = _entry(hass)
    await _setup(hass, entry)
    result = await _open_move(hass, entry)
    assert "light_names" not in {str(k.schema) for k in result["data_schema"].schema}

    row = await _rename(hass, entry, "load_005", "Bath cans")
    result = await _open_move(hass, entry)
    assert "light_names" in {str(k.schema) for k in result["data_schema"].schema}
    # Both names are shown: Home Assistant's, then the file's.
    assert f"{row.entity_id}: Bath cans \u2192 Master Bath" in (
        result["description_placeholders"]["renamed"]
    )


async def test_by_default_the_users_name_moves_onto_the_device(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    before = await _rename(hass, entry, "load_005", "Bath cans")
    await _move(hass, entry, proto)

    device = _load(hass, entry, 5)
    assert device.name == "Master Bath"  # what the file says, kept underneath
    assert device.name_by_user == "Bath cans"
    after = _row(hass, entry, "light", "load_005")
    assert after.entity_id == before.entity_id and after.id == before.id
    # The light is the main entity: no name of its own, shown once.
    assert after.name is None
    assert hass.states.get(after.entity_id).name == "Bath cans"
    # A light without its own name is untouched.
    assert _load(hass, entry, 55).name_by_user is None
    assert hass.states.get(_row(hass, entry, "light", "load_055").entity_id).name == (
        "Office - Recessed"
    )


async def test_choosing_the_file_names_drops_the_lights_own_name(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    before = await _rename(hass, entry, "load_005", "Bath cans")
    await _move(hass, entry, proto, light_names="from_file")

    device = _load(hass, entry, 5)
    assert device.name_by_user is None
    after = _row(hass, entry, "light", "load_005")
    assert after.entity_id == before.entity_id
    assert after.name is None
    assert hass.states.get(after.entity_id).name == "Master Bath"


async def test_a_name_equal_to_the_file_name_is_not_copied_to_the_device(hass):
    entry = _entry(hass)
    proto = await _setup(hass, entry)
    await _rename(hass, entry, "load_005", "Master Bath")
    await _move(hass, entry, proto)
    assert _load(hass, entry, 5).name_by_user is None
    row = _row(hass, entry, "light", "load_005")
    assert hass.states.get(row.entity_id).name == "Master Bath"
