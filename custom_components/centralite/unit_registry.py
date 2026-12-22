"""Registry changes that go with editing the JetStream device list.

Used by the reconfigure (re-import) flow and by Configure -> Change a
device's ID. Both first work out new entry data with the pure functions in
``jetstream_reimport``; these helpers make the entity and device registries
follow, so a renumbered unit keeps its rows (entity IDs, names, areas,
history) and a removed one leaves nothing behind.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .elegance_devices import load_identifier
from .jetstream_devices import unit_identifier
from .jetstream_reimport import rekey_unique_id

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_MOVING = "__moving"


@callback
def async_rekey_units(
    hass: HomeAssistant, entry: ConfigEntry, mapping: Mapping[int, int]
) -> None:
    """Point each moved unit's entities and device at its new Device ID.

    Done in two passes through temporary values, so two units can swap IDs
    without colliding half-way.
    """
    if not mapping:
        return
    ent_reg = er.async_get(hass)
    staged: list[tuple[str, str]] = []
    for row in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if row.platform != DOMAIN:
            continue
        new_unique_id = rekey_unique_id(entry.entry_id, row.unique_id, mapping)
        if new_unique_id is None:
            continue
        ent_reg.async_update_entity(
            row.entity_id, new_unique_id=row.unique_id + _MOVING
        )
        staged.append((row.entity_id, new_unique_id))
    for entity_id, new_unique_id in staged:
        ent_reg.async_update_entity(entity_id, new_unique_id=new_unique_id)

    dev_reg = dr.async_get(hass)
    devices: list[tuple[str, int]] = []
    for old, new in mapping.items():
        device = dev_reg.async_get_device_by_identifier(
            unit_identifier(entry.entry_id, old), entry.entry_id
        )
        if device is None:
            continue
        dev_reg.async_update_device(
            device.id,
            new_identifiers={(DOMAIN, f"{entry.entry_id}{_MOVING}_{old:03d}")},
        )
        devices.append((device.id, new))
    for device_id, new in devices:
        dev_reg.async_update_device(
            device_id, new_identifiers={unit_identifier(entry.entry_id, new)}
        )


@callback
def async_remove_unit_rows(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> None:
    """Delete one unit's entities and its device."""
    ent_reg = er.async_get(hass)
    gone = {idx: 0}
    for row in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if row.platform == DOMAIN and rekey_unique_id(
            entry.entry_id, row.unique_id, gone
        ):
            ent_reg.async_remove(row.entity_id)
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        unit_identifier(entry.entry_id, idx), entry.entry_id
    )
    if device is not None:
        dev_reg.async_remove_device(device.id)


@callback
def async_remove_scene_row(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> None:
    """Delete one scene's entity."""
    ent_reg = er.async_get(hass)
    entity_id = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_scene_{idx:03d}"
    )
    if entity_id:
        ent_reg.async_remove(entity_id)


def _remove_by_unique_id(
    hass: HomeAssistant, entry: ConfigEntry, suffixes: tuple[str, ...]
) -> None:
    ent_reg = er.async_get(hass)
    wanted = {f"{entry.entry_id}_{suffix}" for suffix in suffixes}
    for row in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if row.platform == DOMAIN and row.unique_id in wanted:
            ent_reg.async_remove(row.entity_id)


@callback
def async_remove_load_rows(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> None:
    """Delete one Elegance load's entities and its device."""
    _remove_by_unique_id(
        hass, entry, (f"load_{idx:03d}", f"load_number_{idx:03d}")
    )
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        load_identifier(entry.entry_id, idx), entry.entry_id
    )
    if device is not None:
        dev_reg.async_remove_device(device.id)


@callback
def async_remove_input_rows(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> None:
    """Delete one Elegance input's entities (either layout's)."""
    _remove_by_unique_id(
        hass,
        entry,
        (f"input_event_{idx:03d}", f"input_tap_{idx:03d}", f"switch_{idx:03d}"),
    )


@callback
def async_enable_reporting_loads(
    hass: HomeAssistant, entry: ConfigEntry, loads: set[int]
) -> None:
    """Switch on lights the import had held back, never one the user disabled."""
    ent_reg = er.async_get(hass)
    for idx in loads:
        entity_id = ent_reg.async_get_entity_id(
            "light", DOMAIN, f"{entry.entry_id}_load_{idx:03d}"
        )
        row = ent_reg.async_get(entity_id) if entity_id else None
        if row is not None and row.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            ent_reg.async_update_entity(entity_id, disabled_by=None)
