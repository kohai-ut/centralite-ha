"""Diagnostics download for the Centralite integration.

Settings -> Devices & services -> Centralite -> (entry menu) -> Download
diagnostics, or the same on a device page. The file lists every ID and name
the integration has stored, and the last state it saw, so a mismatch with the
lighting system's own programming can be found without reading storage files.

Nothing is redacted: an entry holds a serial port path, device numbers and the
names given to loads and scenes; there are no credentials or locations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import (
    CONF_BUTTON_IDS,
    CONF_DISABLED_LOADS,
    CONF_LOAD_IDS,
    CONF_LOAD_REPORT_OFF,
    CONF_SYSTEM_TYPE,
    DOMAIN,
    OPT_NONDIMMABLE_LOADS,
    SYSTEM_ELEGANCE,
)
from .elegance_devices import (
    input_rows,
    is_per_load,
    load_identifier,
    parse_load_identifier,
)
from .jetstream_buttons import describe_button
from .jetstream_devices import (
    is_per_device,
    parse_unit_identifier,
    unit_addresses,
    unit_identifier,
    unit_name,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry


def _plain(value: Any) -> Any:
    """Entry data as plain JSON types."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(item) for item in value]
    return value


def _inputs(entry: ConfigEntry) -> list[dict[str, Any]]:
    """Elegance inputs: position, name, target and whether they report."""
    return [
        {
            "number": row.idx,
            "position": row.label,
            "name": row.name,
            "controls": row.kind,
            "controls_number": row.number,
            "controls_name": row.target_name,
            "third_party_output": row.reports,
        }
        for row in input_rows(entry.data, entry.options)
    ]


def _load(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> dict[str, Any]:
    """One Elegance load: what is stored for it and its entities."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    data, options = entry.data, entry.options
    ent_reg = er.async_get(hass)
    device = dr.async_get(hass).async_get_device_by_identifier(
        load_identifier(entry.entry_id, idx), entry.entry_id
    )
    if device is not None:
        entities = sorted(
            row.entity_id
            for row in er.async_entries_for_device(
                ent_reg, device.id, include_disabled_entities=True
            )
        )
    else:
        # Single-device layout: the light sits on the panel.
        light = ent_reg.async_get_entity_id(
            "light", DOMAIN, f"{entry.entry_id}_load_{idx:03d}"
        )
        entities = [light] if light else []
    return {
        "number": idx,
        "name": unit_name(options, idx),
        "name_by_user": device.name_by_user if device else None,
        "dimmable": idx not in options.get(OPT_NONDIMMABLE_LOADS, []),
        "imported_disabled": idx in data.get(CONF_DISABLED_LOADS, []),
        # None: the entry never stored it (made before 3.1, or typed-in IDs).
        "load_report": (
            idx not in data[CONF_LOAD_REPORT_OFF]
            if CONF_LOAD_REPORT_OFF in data
            else None
        ),
        "entities": entities,
    }


def _unit(hass: HomeAssistant, entry: ConfigEntry, idx: int) -> dict[str, Any]:
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    data, options = entry.data, entry.options
    device = dr.async_get(hass).async_get_device_by_identifier(
        unit_identifier(entry.entry_id, idx), entry.entry_id
    )
    entities: list[str] = []
    if device is not None:
        entities = sorted(
            row.entity_id
            for row in er.async_entries_for_device(
                er.async_get(hass), device.id, include_disabled_entities=True
            )
        )
    return {
        "device_id": idx,
        "name": unit_name(options, idx),
        "name_by_user": device.name_by_user if device else None,
        "has_load": idx in data.get(CONF_LOAD_IDS, []),
        "dimmable": idx not in options.get(OPT_NONDIMMABLE_LOADS, []),
        "buttons": sorted(
            pair[1]
            for pair in data.get(CONF_BUTTON_IDS, [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] == idx
        ),
        # What the project file says each button controls ("" if not known).
        "button_targets": {
            str(pair[1]): describe_button(data, options, idx, pair[1])
            for pair in sorted(
                tuple(p)
                for p in data.get(CONF_BUTTON_IDS, [])
                if isinstance(p, (list, tuple)) and len(p) == 2 and p[0] == idx
            )
        },
        "entities": entities,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Everything stored for one bridge, and the last state seen."""
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    result: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "version": entry.version,
            "data": _plain(dict(entry.data)),
            "options": _plain(dict(entry.options)),
        },
        "per_device_layout": is_per_device(entry.data),
        "per_load_layout": is_per_load(entry.data),
        "connected": None,
        "state": None,
        "units": [_unit(hass, entry, idx) for idx in unit_addresses(entry.data)],
    }
    if entry.data.get(CONF_SYSTEM_TYPE) == SYSTEM_ELEGANCE:
        result["elegance"] = {
            "inputs": _inputs(entry),
            "loads": [
                _load(hass, entry, idx)
                for idx in sorted(entry.data.get(CONF_LOAD_IDS, []))
            ],
            "stuck_inputs": (
                coordinator.stuck_input_labels() if coordinator is not None else []
            ),
        }
    if coordinator is not None:
        state = coordinator.data
        result["connected"] = bool(coordinator.protocol.connected)
        result["state"] = {
            "loads": {str(idx): dict(value) for idx, value in state["loads"].items()},
            "switches": {
                (
                    f"{key[0]:03d}.{key[1]:02d}"
                    if isinstance(key, tuple)
                    else str(key)
                ): value
                for key, value in state["switches"].items()
            },
            "scenes": {str(idx): value for idx, value in state["scenes"].items()},
        }
    return result


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    """One JetStream unit or Elegance load; the bridge returns the whole entry."""
    load_idx = next(
        (
            parsed
            for identifier in device.identifiers
            if (parsed := parse_load_identifier(entry.entry_id, identifier))
            is not None
        ),
        None,
    )
    if load_idx is not None:
        coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        state = (
            coordinator.data["loads"].get(load_idx)
            if coordinator is not None
            else None
        )
        return {
            "load": _load(hass, entry, load_idx),
            "inputs": [
                row
                for row in _inputs(entry)
                if row["controls"] == "L" and row["controls_number"] == load_idx
            ],
            "load_state": dict(state) if state else None,
        }
    idx = next(
        (
            parsed
            for identifier in device.identifiers
            if (parsed := parse_unit_identifier(entry.entry_id, identifier))
            is not None
        ),
        None,
    )
    if idx is None:
        return await async_get_config_entry_diagnostics(hass, entry)
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    load = coordinator.data["loads"].get(idx) if coordinator is not None else None
    return {
        "unit": _unit(hass, entry, idx),
        "load_state": dict(load) if load else None,
    }
