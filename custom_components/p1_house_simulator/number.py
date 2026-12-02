"""Number entities: base load, manual solar power and cloud cover."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    DEFAULT_CLOUD_ACTIVITY,
    DEFAULT_STANDBY_MAX,
    DEFAULT_STANDBY_MIN,
    SUBENTRY_SOLAR,
)
from .coordinator import SimulatorConfigEntry
from .entity import HouseEntity
from .model import SolarMode

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SimulatorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the number entities."""
    async_add_entities([StandbyMinNumber(entry), StandbyMaxNumber(entry)])
    arrays = entry.runtime_data.controller.model.solar_arrays
    for subentry in entry.get_subentries_of_type(SUBENTRY_SOLAR):
        mode = arrays[subentry.subentry_id].mode
        entities: list[HouseNumber]
        if mode is SolarMode.MANUAL:
            entities = [SolarPowerNumber(entry, subentry)]
        else:
            entities = [CloudCoverNumber(entry, subentry)]
            if mode is SolarMode.VARIABLE:
                entities.append(CloudActivityNumber(entry, subentry))
        async_add_entities(entities)


class HouseNumber(HouseEntity, RestoreNumber):
    """Number that restores its value and feeds it into the model."""

    def _apply(self, value: float) -> None:
        """Store the value in the model."""
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        """Restore the previous value."""
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self._attr_native_value = min(
                max(last.native_value, self.native_min_value), self.native_max_value
            )
        self._apply(float(self._attr_native_value or 0))
        self.controller.async_refresh()

    async def async_set_native_value(self, value: float) -> None:
        """Change the value."""
        self._attr_native_value = value
        self._apply(value)
        self.controller.async_refresh()
        self.async_write_ha_state()


class _StandbyNumber(HouseNumber):
    """One end of the band the standby consumption wanders in."""

    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_native_min_value = 0
    _attr_native_max_value = 25000
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX


class StandbyMinNumber(_StandbyNumber):
    """Lowest standby consumption of the house."""

    def __init__(self, entry: SimulatorConfigEntry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "standby_min")
        self._attr_native_value = DEFAULT_STANDBY_MIN

    def _apply(self, value: float) -> None:
        self.controller.model.standby_min = value


class StandbyMaxNumber(_StandbyNumber):
    """Highest standby consumption of the house."""

    def __init__(self, entry: SimulatorConfigEntry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "standby_max")
        self._attr_native_value = DEFAULT_STANDBY_MAX

    def _apply(self, value: float) -> None:
        self.controller.model.standby_max = value


class SolarPowerNumber(HouseNumber):
    """Manually set output of a solar array."""

    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_native_value = 0

    def __init__(self, entry: SimulatorConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "solar_manual_power", subentry)
        self._attr_native_max_value = self.controller.model.solar_arrays[
            subentry.subentry_id
        ].peak_power

    def _apply(self, value: float) -> None:
        self.controller.model.solar_arrays[self.subentry_id].manual_power = value


class CloudCoverNumber(HouseNumber):
    """Cloud cover for a solar array that follows the sun."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_native_value = 0

    def __init__(self, entry: SimulatorConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "solar_cloud_cover", subentry)

    def _apply(self, value: float) -> None:
        self.controller.model.solar_arrays[self.subentry_id].cloud_cover = value


class CloudActivityNumber(HouseNumber):
    """How often a cloud passes over a solar array."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_native_value = DEFAULT_CLOUD_ACTIVITY

    def __init__(self, entry: SimulatorConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "solar_cloud_activity", subentry)

    def _apply(self, value: float) -> None:
        self.controller.model.solar_arrays[self.subentry_id].cloud_activity = value
