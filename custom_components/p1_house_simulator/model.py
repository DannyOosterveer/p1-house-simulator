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


SOLAR_CONSTANT = 1353.0  # W/m2 outside the atmosphere
STC_IRRADIANCE = 1000.0  # W/m2 at which a panel delivers its peak power
DIFFUSE_SHARE = 0.10  # diffuse light from the sky, relative to the direct beam
DEFAULT_TILT = 35.0
DEFAULT_ORIENTATION = 180.0  # south


@dataclass(frozen=True)
class SunPosition:
    """Where the sun is, in degrees."""

    elevation: float  # above the horizon
    azimuth: float  # compass direction: 90 = east, 180 = south, 270 = west


def clear_sky_fraction(
    sun: SunPosition | None,
    tilt: float = DEFAULT_TILT,
    orientation: float = DEFAULT_ORIENTATION,
) -> float:
    """Return the share of its peak power a panel delivers under a clear sky.

    The direct beam gets weaker the more atmosphere it crosses (Meinel, with
    the air mass of Kasten & Young) and counts for the cosine of the angle at
    which it hits the panel. A little diffuse light from the sky is added.
    """
    if sun is None or sun.elevation <= 0:
        return 0.0
    elevation = math.radians(min(sun.elevation, 90.0))
    tilt_rad = math.radians(min(max(tilt, 0.0), 90.0))
    air_mass = 1 / (
        math.sin(elevation) + 0.50572 * (min(sun.elevation, 90.0) + 6.07995) ** -1.6364
    )
    beam = SOLAR_CONSTANT * 0.7 ** (air_mass**0.678)
    incidence = math.sin(elevation) * math.cos(tilt_rad) + math.cos(
        elevation
    ) * math.sin(tilt_rad) * math.cos(math.radians(sun.azimuth - orientation))
    sky_view = (1 + math.cos(tilt_rad)) / 2
    irradiance = beam * max(incidence, 0.0) + DIFFUSE_SHARE * beam * sky_view
    return min(irradiance / STC_IRRADIANCE, 1.0)


def solar_power(
    peak_power: float,
    sun: SunPosition | None,
    cloud_cover: float,
    tilt: float = DEFAULT_TILT,
    orientation: float = DEFAULT_ORIENTATION,
) -> float:
    """Estimate the output of a solar array from the position of the sun.

    Clouds reduce the clear-sky output by up to 75 % (Kasten & Czeplak).
    `cloud_cover` is a percentage from 0 to 100.
    """
    cloud = min(max(cloud_cover, 0.0), 100.0) / 100
    clear_sky = peak_power * clear_sky_fraction(sun, tilt, orientation)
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


class SmoothNoise:
    """A slow, smooth, never repeating wave between -1 and 1.

    It is the sum of a few sines with random phases, so it can be evaluated
    for any moment without keeping history.
    """

    def __init__(
        self, waves: tuple[tuple[float, float], ...], rng: random.Random | None = None
    ) -> None:
        """Initialize with (period in seconds, weight) per sine."""
        rng = rng or random.Random()
        self._waves = waves
        self._phases = [rng.uniform(0, 2 * math.pi) for _ in waves]

    def value(self, now: float) -> float:
        """Return the wave at time `now` (seconds)."""
        return sum(
            weight * math.sin(2 * math.pi * now / period + phase)
            for (period, weight), phase in zip(self._waves, self._phases, strict=True)
        )


class ApplianceProfile(StrEnum):
    """How an appliance draws power while it is switched on."""

    STEADY = "steady"
    CYCLING = "cycling"  # a thermostat switches the element on and off


# A hob or oven first heats up, then keeps its temperature in short bursts.
CYCLE_HEAT_UP = (60.0, 180.0)  # seconds
CYCLE_ON = (15.0, 60.0)
CYCLE_OFF = (10.0, 45.0)


class Cycler:
    """Thermostat of an appliance: alternates between heating and resting."""

    def __init__(self, rng: random.Random | None = None) -> None:
        """Initialize in the switched-off state."""
        self._rng = rng or random.Random()
        self._heating = True
        self._until: float | None = None

    def reset(self) -> None:
        """Forget the cycle; the next start begins with heating up."""
        self._until = None

    def is_heating(self, now: float) -> bool:
        """Return whether the element draws power at time `now` (seconds)."""
        if self._until is None:
            self._heating = True
            self._until = now + self._rng.uniform(*CYCLE_HEAT_UP)
        while now >= self._until:
            self._heating = not self._heating
            self._until += self._rng.uniform(
                *(CYCLE_ON if self._heating else CYCLE_OFF)
            )
        return self._heating


@dataclass
class Appliance:
    """A switchable load."""

    power: float
    phase: Phase = Phase.L1
    is_on: bool = False
    profile: ApplianceProfile = ApplianceProfile.STEADY
    cycler: Cycler = field(default_factory=Cycler, repr=False)

    def current_power(self, now: float = 0.0) -> float:
        """Return what the appliance draws at time `now` (seconds)."""
        if not self.is_on:
            self.cycler.reset()
            return 0.0
        if self.profile is ApplianceProfile.CYCLING:
            return self.power if self.cycler.is_heating(now) else 0.0
        return self.power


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
        self._noise = SmoothNoise(TEXTURE_WAVES, self._rng)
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
        wave = self._noise.value(now) * self.texture
        clear = 1.0 - CLEAR_SHIMMER * (1 + wave) / 2 if self.texture else 1.0
        if now < start:
            return clear
        remaining = min(max(remaining * (1 + CLOUD_TEXTURE * wave), 0.05), 1.0)
        depth = min((now - start) / edge, (end - now) / edge, 1.0)
        return clear * (1.0 - (1.0 - remaining) * depth)


@dataclass
class SolarArray:
    """A set of solar panels."""

    peak_power: float
    phase: Phase = Phase.L1
    mode: SolarMode = SolarMode.MANUAL
    manual_power: float = 0.0
    tilt: float = DEFAULT_TILT
    orientation: float = DEFAULT_ORIENTATION
    cloud_cover: float = 0.0
    cloud_activity: float = 0.0
    clouds: CloudSimulator = field(default_factory=CloudSimulator, repr=False)

    def power(self, sun: SunPosition | None, now: float = 0.0) -> float:
        """Return the output in watt at time `now` (seconds)."""
        if self.mode is SolarMode.MANUAL:
            return min(max(self.manual_power, 0.0), self.peak_power)
        power = solar_power(
            self.peak_power, sun, self.cloud_cover, self.tilt, self.orientation
        )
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


# Fridge compressors, chargers and the like: fast ripple on slower swings.
STANDBY_WAVES = ((17.0, 0.25), (71.0, 0.35), (233.0, 0.40))  # (period s, weight)


@dataclass
class HouseModel:
    """State of the simulated house."""

    phases: int = 1
    # Standby consumption wanders between these two values.
    standby_min: float = 0.0
    standby_max: float = 0.0
    standby_noise: SmoothNoise = field(
        default_factory=lambda: SmoothNoise(STANDBY_WAVES), repr=False
    )
    sun: SunPosition | None = None
    appliances: dict[str, Appliance] = field(default_factory=dict)
    solar_arrays: dict[str, SolarArray] = field(default_factory=dict)
    batteries: dict[str, BatteryFeedback] = field(default_factory=dict)

    def standby(self, now: float = 0.0) -> float:
        """Return the standby consumption at time `now` (seconds)."""
        low = min(self.standby_min, self.standby_max)
        high = max(self.standby_min, self.standby_max)
        wave = min(max(self.standby_noise.value(now), -1.0), 1.0)
        return (low + high) / 2 + (high - low) / 2 * wave

    def compute(self, now: float = 0.0) -> HouseSnapshot:
        """Calculate the power flows at time `now` (seconds)."""
        consumption = spread(self.standby(now), Phase.ALL, self.phases)
        for appliance in self.appliances.values():
            if power := appliance.current_power(now):
                consumption = _add(
                    consumption, spread(power, appliance.phase, self.phases)
                )

        solar = ZERO
        per_array: dict[str, float] = {}
        for key, array in self.solar_arrays.items():
            power = array.power(self.sun, now)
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
