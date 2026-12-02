"""Switch entities: one per simulated appliance."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import SUBENTRY_APPLIANCE
from .coordinator import SimulatorConfigEntry
from .entity import HouseEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SimulatorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a switch per appliance."""
    async_add_entities(
        ApplianceSwitch(entry, subentry)
        for subentry in entry.get_subentries_of_type(SUBENTRY_APPLIANCE)
    )


class ApplianceSwitch(HouseEntity, SwitchEntity, RestoreEntity):
    """Turn a simulated appliance on or off."""

    def __init__(self, entry: SimulatorConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "appliance", subentry)
        self._appliance = self.controller.model.appliances[subentry.subentry_id]
        self._attr_extra_state_attributes = {
            "power": self._appliance.power,
            "phase": self._appliance.phase.value,
            "profile": self._appliance.profile.value,
        }

    @property
    def is_on(self) -> bool:
        """Return whether the appliance is on."""
        return self._appliance.is_on

    async def async_added_to_hass(self) -> None:
        """Restore the previous state."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            self._set(True)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the appliance on."""
        self._set(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the appliance off."""
        self._set(False)
        self.async_write_ha_state()

    def _set(self, is_on: bool) -> None:
        self._appliance.is_on = is_on
        self.controller.async_refresh()
