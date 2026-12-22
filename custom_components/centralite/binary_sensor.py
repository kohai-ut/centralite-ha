"""Binary sensor platform: "Stuck input" on an Elegance panel.

On while any input has been reported pressed for longer than a button is
ever held on purpose. Elegance keypad buttons are known to stick, and a stuck
button keeps ramping whatever it controls. One sensor for the whole panel, so
a single automation or Node-RED flow can send a notification.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory

from .const import DOMAIN
from .elegance_devices import is_per_load
from .entity import CentraliteBaseEntity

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
    if not is_per_load(entry.data):
        return
    coordinator: CentraliteCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CentraliteStuckInputSensor(coordinator)])


class CentraliteStuckInputSensor(CentraliteBaseEntity, BinarySensorEntity):
    """On while at least one input looks stuck; lists which."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "stuck_input"

    def __init__(self, coordinator: CentraliteCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._entry_id}_stuck_input"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.stuck_inputs)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"inputs": self.coordinator.stuck_input_labels()}
