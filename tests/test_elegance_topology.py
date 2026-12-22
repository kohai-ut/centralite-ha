"""Elegance on the one-device-per-load layout (real platform setup, fake protocol).

The layout is one flag in the entry data. Absent means the original single
panel device. Flipping it re-links the SAME entity rows; JetStream is not
affected by anything here.
"""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.centralite.const import (
    CONF_DISABLED_LOADS,
    CONF_LOAD_IDS,
    CONF_SCENE_IDS,
    CONF_SWITCH_IDS,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_LOAD_NAMES,
    OPT_SCENE_NAMES,
    OPT_SWITCH_NAMES,
    SYSTEM_ELEGANCE,
    SYSTEM_JETSTREAM,
)
from custom_components.centralite.elegance_devices import (
    is_per_load,
    load_identifier,
    parse_load_identifier,
)
from custom_components.centralite.jetstream_devices import (
    CONF_TOPOLOGY,
    TOPOLOGY_PER_DEVICE,
    is_per_device,
)

from .conftest import FakeProtocol

_ELG = "custom_components.centralite.protocol.elegance.EleganceProtocol"


def _entry(hass, *, per_load: bool, **data):
    base = {
        CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE,
        "port": "/dev/ttyUSB0",
        "baud": 19200,
        CONF_LOAD_IDS: [5, 7, 96],
        CONF_DISABLED_LOADS: [96],
        CONF_SWITCH_IDS: [46],
        CONF_SCENE_IDS: [9],
    }
    base.update(data)
    if per_load:
        base[CONF_TOPOLOGY] = TOPOLOGY_PER_DEVICE
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=base,
        options={
            OPT_LOAD_NAMES: {"5": "Master Bath-Recessed"},
            OPT_SWITCH_NAMES: {"46": "Office - Recessed SW"},
            OPT_SCENE_NAMES: {"9": "Office Scene"},
        },
        title="Centralite Elegance",
        unique_id="elegance@/dev/ttyUSB0",
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass, entry):
    proto = FakeProtocol(supports_bulk=True, supports_clock=True)
    with patch(_ELG, return_value=proto):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return proto


def _row(hass, entry, domain, suffix):
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{suffix}")
    assert eid, suffix
    return reg.async_get(eid)


def _panel(hass, entry):
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )


def _load(hass, entry, idx):
    return dr.async_get(hass).async_get_device_by_identifier(
        load_identifier(entry.entry_id, idx), entry.entry_id
    )


def test_flag_is_read_per_system():
    elegance = {CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE, CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE}
    jetstream = {CONF_SYSTEM_TYPE: SYSTEM_JETSTREAM, CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE}
    assert is_per_load(elegance) and not is_per_device(elegance)
    assert is_per_device(jetstream) and not is_per_load(jetstream)
    assert not is_per_load({CONF_SYSTEM_TYPE: SYSTEM_ELEGANCE})


def test_load_identifier_round_trip_and_is_not_a_jetstream_unit():
    from custom_components.centralite.jetstream_devices import parse_unit_identifier

    ident = load_identifier("abc", 7)
    assert parse_load_identifier("abc", ident) == 7
    assert parse_load_identifier("other", ident) is None
    assert parse_unit_identifier("abc", ident) is None
    assert parse_load_identifier("abc", (DOMAIN, "abc")) is None


async def test_missing_flag_keeps_everything_on_the_panel(hass):
    entry = _entry(hass, per_load=False)
    await _setup(hass, entry)
    panel = _panel(hass, entry)
    for domain, suffix in (
        ("light", "load_005"),
        ("switch", "switch_046"),
        ("switch", "scene_009"),
    ):
        assert _row(hass, entry, domain, suffix).device_id == panel.id
    assert _load(hass, entry, 5) is None
    assert _row(hass, entry, "light", "load_005").original_name == "Master Bath-Recessed"
    reg = er.async_get(hass)
    assert not [
        r
        for r in er.async_entries_for_config_entry(reg, entry.entry_id)
        if r.domain == "sensor"
    ]


async def test_each_load_is_its_own_device_linked_to_the_panel(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    panel = _panel(hass, entry)

    named = _load(hass, entry, 5)
    assert named is not None
    assert named.name == "Master Bath-Recessed"
    assert named.via_device_id == panel.id
    light = _row(hass, entry, "light", "load_005")
    assert light.device_id == named.id
    # The light is the main entity of its device: no name of its own.
    assert light.original_name is None
    assert hass.states.get(light.entity_id).name == "Master Bath-Recessed"

    # Scenes and the clock button stay on the panel.
    assert _row(hass, entry, "switch", "scene_009").device_id == panel.id
    assert _row(hass, entry, "button", "sync_clock").device_id == panel.id


async def test_unnamed_load_device_is_named_from_the_translation_file(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    assert _load(hass, entry, 7).name == "Load 007"
    # Imported disabled (it does not report): the device exists, the light is off
    # in the registry until the user enables it.
    assert _load(hass, entry, 96).name == "Load 096"
    assert _row(hass, entry, "light", "load_096").disabled_by is not None
    assert _row(hass, entry, "light", "load_007").disabled_by is None


async def test_load_number_sensor_on_each_load_device(hass):
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    row = _row(hass, entry, "sensor", "load_number_005")
    assert row.device_id == _load(hass, entry, 5).id
    assert row.entity_category == "diagnostic"
    state = hass.states.get(row.entity_id)
    assert state.state == "5"
    assert state.name == "Master Bath-Recessed Load number"
    # No JetStream "Device ID" sensor on an Elegance load.
    reg = er.async_get(hass)
    assert reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_unit_id_005") is None


async def test_flipping_the_flag_relinks_the_same_rows(hass):
    entry = _entry(hass, per_load=False)
    await _setup(hass, entry)
    before = _row(hass, entry, "light", "load_005")
    panel = _panel(hass, entry)
    assert before.device_id == panel.id

    proto = FakeProtocol(supports_bulk=True, supports_clock=True)
    with patch(_ELG, return_value=proto):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOPOLOGY: TOPOLOGY_PER_DEVICE}
        )
        await hass.async_block_till_done()

    after = _row(hass, entry, "light", "load_005")
    assert after.id == before.id
    assert after.entity_id == before.entity_id
    assert after.unique_id == before.unique_id
    assert after.device_id == _load(hass, entry, 5).id
    assert _panel(hass, entry).id == panel.id


async def test_jetstream_unit_entities_are_not_created_for_elegance(hass):
    """Nothing JetStream-specific leaks onto an Elegance per-load entry."""
    entry = _entry(hass, per_load=True)
    await _setup(hass, entry)
    reg = er.async_get(hass)
    unique_ids = [
        r.unique_id for r in er.async_entries_for_config_entry(reg, entry.entry_id)
    ]
    # JetStream's per-unit entities all carry "_button_" or "_unit_id_".
    assert not [u for u in unique_ids if "_button_" in u or "_unit_id_" in u]
