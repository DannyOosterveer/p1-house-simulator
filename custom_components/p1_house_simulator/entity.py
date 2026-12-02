"""Shared entity helpers."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER
from .controller import HouseController
from .coordinator import SimulatorConfigEntry


def entry_unique_id(entry: SimulatorConfigEntry) -> str:
    """Return the stable id of the simulator (its MAC address)."""
    return entry.unique_id or entry.entry_id


def device_info(entry: SimulatorConfigEntry) -> DeviceInfo:
    """Return the single device all entities belong to."""
    meter_id = entry.runtime_data.meter_id
    return DeviceInfo(
        identifiers={(DOMAIN, entry_unique_id(entry))},
        name=entry.title,
        manufacturer=MANUFACTURER,
        model=meter_id.get("deviceID"),
        serial_number=meter_id.get("equipmentID"),
        configuration_url=f"http://{entry.data[CONF_HOST]}",
    )


class HouseEntity(Entity):
    """Entity that shows or changes a value of the house model."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: SimulatorConfigEntry,
        key: str,
        subentry: ConfigSubentry | None = None,
    ) -> None:
        """Initialize the entity."""
        self.controller: HouseController = entry.runtime_data.controller
        self._attr_device_info = device_info(entry)
        self._attr_translation_key = key
        if subentry is None:
            self._attr_unique_id = f"{entry_unique_id(entry)}_{key}"
        else:
            self.subentry_id = subentry.subentry_id
            self._attr_unique_id = (
                f"{entry_unique_id(entry)}_{subentry.subentry_id}_{key}"
            )
            self._attr_translation_placeholders = {"name": subentry.title}
        self.controller.unique_ids.add(self._attr_unique_id)
