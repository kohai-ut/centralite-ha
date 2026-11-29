"""Sensor platform: the Device ID of each JetStream unit.

A diagnostic sensor on every unit device, so the address Home Assistant uses
for that unit can be read on its device page. The ID is what JetStream
Designer shows as "Device ID"; it can change when a system is reprogrammed,
and this is where a mismatch becomes visible.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory

from .const import DOMAIN
from .entity import CentraliteBaseEntity
from .jetstream_devices import is_per_device, unit_addresses

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import CentraliteCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if not is_per_device(entry.data):
        return
    coordinator: CentraliteCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        CentraliteDeviceIdSensor(coordinator, idx)
        for idx in unit_addresses(entry.data)
    )


class CentraliteDeviceIdSensor(CentraliteBaseEntity, SensorEntity):
    """The JetStream Device ID (RS-232 address) of one unit."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "device_id"

    def __init__(self, coordinator: CentraliteCoordinator, idx: int) -> None:
        super().__init__(coordinator, unit_idx=idx)
        self._attr_unique_id = f"{self._entry_id}_unit_id_{idx:03d}"
        self._attr_native_value = idx

    @property
    def available(self) -> bool:
        # A stored setting, not something read from the bridge.
        return True
