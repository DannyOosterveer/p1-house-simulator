"""Calculation model of the simulated house.

This module is pure Python and knows nothing about Home Assistant or about the
device the result is sent to. All powers are in watt.

Sign conventions:
- consumption: positive = the house uses power
- solar: positive = the panels produce power
- battery: positive = the battery charges (takes power)
- grid = consumption - solar + battery; positive = import, negative = export
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import math

type PhasePower = tuple[float, float, float]

ZERO: PhasePower = (0.0, 0.0, 0.0)

# Kasten & Czeplak (1980): share of clear-sky irradiance lost under a fully
# overcast sky, and the exponent that shapes the curve in between.
CLOUD_LOSS = 0.75
CLOUD_EXPONENT = 3.4


class Phase(StrEnum):
    """Where a load or source is connected."""

    L1 = "l1"
    L2 = "l2"
    L3 = "l3"
    ALL = "all"  # spread evenly over the available phases


class SolarMode(StrEnum):
    """How the output of a solar array is determined."""

    MANUAL = "manual"
    SUN = "sun"


def solar_power(
    peak_power: float, sun_elevation: float | None, cloud_cover: float
) -> float:
    """Estimate the output of a solar array from the position of the sun.

    Clear-sky output is the peak power times the sine of the sun's elevation.
    Clouds reduce that by up to 75 % (Kasten & Czeplak). `cloud_cover` is a
    percentage from 0 to 100.
    """
    if sun_elevation is None or sun_elevation <= 0:
        return 0.0
    cloud = min(max(cloud_cover, 0.0), 100.0) / 100
    clear_sky = peak_power * math.sin(math.radians(min(sun_elevation, 90.0)))
    return max(clear_sky * (1 - CLOUD_LOSS * cloud**CLOUD_EXPONENT), 0.0)


def spread(power: float, phase: Phase, phases: int) -> PhasePower:
    """Place a power on the phases of the house.

    A single-phase house has everything on L1.
    """
    if phases == 1:
        return (power, 0.0, 0.0)
    if phase is Phase.ALL:
        share = power / 3
        return (share, share, share)
    index = (Phase.L1, Phase.L2, Phase.L3).index(phase)
    return (
        power if index == 0 else 0.0,
        power if index == 1 else 0.0,
        power if index == 2 else 0.0,
    )


def _add(a: PhasePower, b: PhasePower) -> PhasePower:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


@dataclass
class Appliance:
    """A switchable load."""

    power: float
    phase: Phase = Phase.L1
    is_on: bool = False


@dataclass
class SolarArray:
    """A set of solar panels."""

    peak_power: float
    phase: Phase = Phase.L1
    mode: SolarMode = SolarMode.MANUAL
    manual_power: float = 0.0
    cloud_cover: float = 0.0

    def power(self, sun_elevation: float | None) -> float:
        """Return the current output in watt."""
        if self.mode is SolarMode.SUN:
            return solar_power(self.peak_power, sun_elevation, self.cloud_cover)
        return min(max(self.manual_power, 0.0), self.peak_power)


@dataclass
class BatteryFeedback:
    """Measured power of a real battery; positive = charging."""

    phase: Phase = Phase.L1
    power: float = 0.0


@dataclass(frozen=True)
class HouseSnapshot:
    """Result of one calculation, per phase (L1, L2, L3)."""

    consumption: PhasePower = ZERO
    solar: PhasePower = ZERO
    battery: PhasePower = ZERO
    solar_arrays: dict[str, float] = field(default_factory=dict)

    @property
    def grid(self) -> PhasePower:
        """Return the net grid power per phase; positive = import."""
        return (
            self.consumption[0] - self.solar[0] + self.battery[0],
            self.consumption[1] - self.solar[1] + self.battery[1],
            self.consumption[2] - self.solar[2] + self.battery[2],
        )

    @property
    def consumption_total(self) -> float:
        """Return the total consumption."""
        return sum(self.consumption)

    @property
    def solar_total(self) -> float:
        """Return the total solar production."""
        return sum(self.solar)

    @property
    def battery_total(self) -> float:
        """Return the total battery power; positive = charging."""
        return sum(self.battery)

    @property
    def grid_total(self) -> float:
        """Return the total net grid power; positive = import."""
        return sum(self.grid)


@dataclass
class HouseModel:
    """State of the simulated house."""

    phases: int = 1
    base_load: float = 0.0
    sun_elevation: float | None = None
    appliances: dict[str, Appliance] = field(default_factory=dict)
    solar_arrays: dict[str, SolarArray] = field(default_factory=dict)
    batteries: dict[str, BatteryFeedback] = field(default_factory=dict)

    def compute(self) -> HouseSnapshot:
        """Calculate the power flows for the current state."""
        consumption = spread(self.base_load, Phase.ALL, self.phases)
        for appliance in self.appliances.values():
            if appliance.is_on:
                consumption = _add(
                    consumption, spread(appliance.power, appliance.phase, self.phases)
                )

        solar = ZERO
        per_array: dict[str, float] = {}
        for key, array in self.solar_arrays.items():
            power = array.power(self.sun_elevation)
            per_array[key] = power
            solar = _add(solar, spread(power, array.phase, self.phases))

        battery = ZERO
        for feedback in self.batteries.values():
            battery = _add(battery, spread(feedback.power, feedback.phase, self.phases))

        return HouseSnapshot(
            consumption=consumption,
            solar=solar,
            battery=battery,
            solar_arrays=per_array,
        )
