"""Sensors: the simulated house and what the simulator reports back."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import PHASES_THREE, SUBENTRY_SOLAR
from .coordinator import SimulatorConfigEntry, SimulatorCoordinator
from .entity import HouseEntity, device_info, entry_unique_id
from .model import HouseSnapshot

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HouseSensorDescription(SensorEntityDescription):
    """Describe a sensor of the house model."""

    value_fn: Callable[[HouseSnapshot], float]
    three_phase_only: bool = False


@dataclass(frozen=True, kw_only=True)
class MeterSensorDescription(SensorEntityDescription):
    """Describe a sensor read from the simulator."""

    value_fn: Callable[[dict[str, Any]], StateType]
    three_phase_only: bool = False


def _power(**kwargs: Any) -> dict[str, Any]:
    return {
        "device_class": SensorDeviceClass.POWER,
        "state_class": SensorStateClass.MEASUREMENT,
        "native_unit_of_measurement": UnitOfPower.WATT,
        "suggested_display_precision": 0,
        **kwargs,
    }


HOUSE_SENSORS: tuple[HouseSensorDescription, ...] = (
    HouseSensorDescription(
        key="consumption", value_fn=lambda s: s.consumption_total, **_power()
    ),
    HouseSensorDescription(key="solar", value_fn=lambda s: s.solar_total, **_power()),
    HouseSensorDescription(
        key="battery", value_fn=lambda s: s.battery_total, **_power()
    ),
    HouseSensorDescription(key="grid", value_fn=lambda s: s.grid_total, **_power()),
    *(
        HouseSensorDescription(
            key=f"grid_l{phase + 1}",
            value_fn=lambda s, phase=phase: s.grid[phase],
            three_phase_only=True,
            **_power(),
        )
        for phase in range(3)
    ),
)


def _kw_to_w(*keys_sign: tuple[str, int]) -> Callable[[dict[str, Any]], StateType]:
    """Return a function that sums kW fields into watt."""

    def value(data: dict[str, Any]) -> StateType:
        try:
            return round(sum(float(data[key]) * sign for key, sign in keys_sign) * 1000)
        except (KeyError, TypeError, ValueError):
            return None

    return value


def _energy(key: str, field: str) -> MeterSensorDescription:
    return MeterSensorDescription(
        key=key,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.get(field),
    )


METER_SENSORS: tuple[MeterSensorDescription, ...] = (
    MeterSensorDescription(
        key="meter_power",
        value_fn=_kw_to_w(("actualPowerDelivered", 1), ("actualPowerGenerated", -1)),
        **_power(),
    ),
    MeterSensorDescription(
        key="meter_power_delivered",
        value_fn=_kw_to_w(("actualPowerDelivered", 1)),
        **_power(),
    ),
    MeterSensorDescription(
        key="meter_power_generated",
        value_fn=_kw_to_w(("actualPowerGenerated", 1)),
        **_power(),
    ),
    *(
        MeterSensorDescription(
            key=f"meter_power_l{phase}",
            value_fn=_kw_to_w(
                (f"actualPowerDelivered_L{phase}", 1),
                (f"actualPowerGenerated_L{phase}", -1),
            ),
            three_phase_only=True,
            **_power(),
        )
        for phase in (1, 2, 3)
    ),
    _energy("meter_energy_delivered_t1", "delivered_T1"),
    _energy("meter_energy_delivered_t2", "delivered_T2"),
    _energy("meter_energy_generated_t1", "generated_T1"),
    _energy("meter_energy_generated_t2", "generated_T2"),
    MeterSensorDescription(
        key="meter_gas",
        device_class=SensorDeviceClass.GAS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda data: data.get("gasDelivered"),
    ),
    MeterSensorDescription(
        key="meter_tariff",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.get("tariff"),
    ),
    *(
        MeterSensorDescription(
            key=f"meter_voltage_l{phase}",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            value_fn=lambda data, phase=phase: data.get(f"voltage_L{phase}"),
        )
        for phase in (1, 2, 3)
    ),
    *(
        MeterSensorDescription(
            key=f"meter_current_l{phase}",
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            value_fn=lambda data, phase=phase: data.get(f"current_L{phase}"),
        )
        for phase in (1, 2, 3)
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SimulatorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    three_phase = entry.runtime_data.controller.model.phases == int(PHASES_THREE)
    async_add_entities(
        [
            *(
                HouseSensor(entry, description)
                for description in HOUSE_SENSORS
                if three_phase or not description.three_phase_only
            ),
            *(
                MeterSensor(entry, description)
                for description in METER_SENSORS
                if three_phase or not description.three_phase_only
            ),
        ]
    )
    for subentry in entry.get_subentries_of_type(SUBENTRY_SOLAR):
        async_add_entities([SolarArraySensor(entry, subentry)])


class _SnapshotSensor(HouseEntity, SensorEntity):
    """Sensor that follows the snapshots of the controller."""

    async def async_added_to_hass(self) -> None:
        """Follow the controller."""
        await super().async_added_to_hass()
        self.async_on_remove(self.controller.async_add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class HouseSensor(_SnapshotSensor):
    """A value calculated by the house model."""

    entity_description: HouseSensorDescription

    def __init__(
        self, entry: SimulatorConfigEntry, description: HouseSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float:
        """Return the value."""
        return round(self.entity_description.value_fn(self.controller.snapshot), 1)


class SolarArraySensor(_SnapshotSensor):
    """Output of one solar array."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    def __init__(self, entry: SimulatorConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "solar_array", subentry)

    @property
    def native_value(self) -> float:
        """Return the value."""
        return round(
            self.controller.snapshot.solar_arrays.get(self.subentry_id, 0.0), 1
        )


class MeterSensor(CoordinatorEntity[SimulatorCoordinator], SensorEntity):
    """A value from the telegram the simulator sent last."""

    _attr_has_entity_name = True
    entity_description: MeterSensorDescription

    def __init__(
        self, entry: SimulatorConfigEntry, description: MeterSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(entry.runtime_data.coordinator)
        self.entity_description = description
        self._attr_translation_key = description.key
        self._attr_unique_id = f"{entry_unique_id(entry)}_{description.key}"
        self._attr_device_info = device_info(entry)
        entry.runtime_data.controller.unique_ids.add(self._attr_unique_id)

    @property
    def native_value(self) -> StateType:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.data)
