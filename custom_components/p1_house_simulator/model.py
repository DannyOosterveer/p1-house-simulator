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
import random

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
    SUN = "sun"  # smooth curve from the sun's elevation
    VARIABLE = "variable"  # as SUN, with passing clouds on top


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


# Passing clouds: (shortest, longest) per property.
SMALL_CLOUD_DURATION = (20.0, 180.0)  # seconds
SMALL_CLOUD_REMAINING = (0.20, 0.40)  # share of the output that is left
BIG_CLOUD_DURATION = (300.0, 1200.0)
BIG_CLOUD_REMAINING = (0.15, 0.30)
BIG_CLOUD_SHARE = 0.15  # one in seven clouds is a big one
SMALL_CLOUD_EDGE = (3.0, 8.0)  # seconds the output takes to drop and recover
BIG_CLOUD_EDGE = (10.0, 40.0)
# The output is never perfectly steady. A slow wave built from three sines
# makes a clear sky shimmer a little and a cloud vary in thickness.
TEXTURE_WAVES = ((11.0, 0.5), (37.0, 0.3), (89.0, 0.2))  # (period s, weight)
CLEAR_SHIMMER = 0.03  # a clear sky moves between 97 % and 100 %
CLOUD_TEXTURE = 0.30  # what is left under a cloud varies by +/- 30 %
# Average clear time between clouds is this many seconds divided by the
# activity percentage: 10 minutes at 10 %, 2 minutes at 50 %, 1 minute at 100 %.
CLOUD_GAP_AT_ONE_PERCENT = 6000.0


class CloudSimulator:
    """Random clouds that pass over a solar array.

    Each cloud makes the output drop within a few seconds to a share of the
    clear value, stay there, and recover again. Small clouds last from twenty
    seconds to a few minutes, big ones from five to twenty minutes.
    """

    def __init__(self, rng: random.Random | None = None, texture: float = 1.0) -> None:
        """Initialize without a cloud in sight.

        `texture` scales the continuous variation; 0 gives flat plateaus.
        """
        self._rng = rng or random.Random()
        self.texture = texture
        self._phases = [self._rng.uniform(0, 2 * math.pi) for _ in TEXTURE_WAVES]
        self._activity = 0.0
        # The current or next cloud: (start, end, edge seconds, remaining share).
        self._cloud: tuple[float, float, float, float] | None = None

    def _schedule(self, after: float) -> None:
        rng = self._rng
        start = after + rng.expovariate(self._activity / CLOUD_GAP_AT_ONE_PERCENT)
        big = rng.random() < BIG_CLOUD_SHARE
        duration = rng.uniform(*(BIG_CLOUD_DURATION if big else SMALL_CLOUD_DURATION))
        remaining = rng.uniform(
            *(BIG_CLOUD_REMAINING if big else SMALL_CLOUD_REMAINING)
        )
        edge = min(
            rng.uniform(*(BIG_CLOUD_EDGE if big else SMALL_CLOUD_EDGE)), duration / 2
        )
        self._cloud = (start, start + duration, edge, remaining)

    def factor(self, now: float, activity: float) -> float:
        """Return the share of the output that gets through at time `now`.

        `activity` is a percentage from 0 (never a cloud) to 100 (about one
        cloud a minute). `now` is a time in seconds that only moves forward.
        """
        activity = min(max(activity, 0.0), 100.0)
        if activity <= 0:
            self._activity = 0.0
            self._cloud = None
            return 1.0
        changed = activity != self._activity
        self._activity = activity
        if self._cloud is None or now >= self._cloud[1]:
            self._schedule(now)
        elif changed and now < self._cloud[0]:
            # Do not wait for a cloud that was planned with the old setting.
            self._schedule(now)
        start, end, edge, remaining = self._cloud  # type: ignore[misc]
        wave = self._wave(now) * self.texture
        clear = 1.0 - CLEAR_SHIMMER * (1 + wave) / 2 if self.texture else 1.0
        if now < start:
            return clear
        remaining = min(max(remaining * (1 + CLOUD_TEXTURE * wave), 0.05), 1.0)
        depth = min((now - start) / edge, (end - now) / edge, 1.0)
        return clear * (1.0 - (1.0 - remaining) * depth)

    def _wave(self, now: float) -> float:
        """Return a slow, smooth value between -1 and 1."""
        return sum(
            weight * math.sin(2 * math.pi * now / period + phase)
            for (period, weight), phase in zip(TEXTURE_WAVES, self._phases, strict=True)
        )


@dataclass
class SolarArray:
    """A set of solar panels."""

    peak_power: float
    phase: Phase = Phase.L1
    mode: SolarMode = SolarMode.MANUAL
    manual_power: float = 0.0
    cloud_cover: float = 0.0
    cloud_activity: float = 0.0
    clouds: CloudSimulator = field(default_factory=CloudSimulator, repr=False)

    def power(self, sun_elevation: float | None, now: float = 0.0) -> float:
        """Return the output in watt at time `now` (seconds)."""
        if self.mode is SolarMode.MANUAL:
            return min(max(self.manual_power, 0.0), self.peak_power)
        power = solar_power(self.peak_power, sun_elevation, self.cloud_cover)
        if self.mode is SolarMode.VARIABLE:
            power *= self.clouds.factor(now, self.cloud_activity)
        return power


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

    def compute(self, now: float = 0.0) -> HouseSnapshot:
        """Calculate the power flows at time `now` (seconds)."""
        consumption = spread(self.base_load, Phase.ALL, self.phases)
        for appliance in self.appliances.values():
            if appliance.is_on:
                consumption = _add(
                    consumption, spread(appliance.power, appliance.phase, self.phases)
                )

        solar = ZERO
        per_array: dict[str, float] = {}
        for key, array in self.solar_arrays.items():
            power = array.power(self.sun_elevation, now)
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
