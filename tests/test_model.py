"""Tests for the house model."""

from __future__ import annotations

import itertools
import math
import random

import pytest

from custom_components.p1_house_simulator.model import (
    Appliance,
    BatteryFeedback,
    CloudSimulator,
    HouseModel,
    Phase,
    SolarArray,
    SolarMode,
    solar_power,
    spread,
)
from custom_components.p1_house_simulator.output import power_to_current


def test_empty_house() -> None:
    snapshot = HouseModel().compute()
    assert snapshot.grid == (0.0, 0.0, 0.0)
    assert snapshot.grid_total == 0


def test_single_phase_puts_everything_on_l1() -> None:
    model = HouseModel(phases=1, base_load=300)
    model.appliances["kettle"] = Appliance(power=2000, phase=Phase.L3, is_on=True)
    model.solar_arrays["roof"] = SolarArray(
        peak_power=4000, phase=Phase.L2, manual_power=500
    )
    model.batteries["bat"] = BatteryFeedback(phase=Phase.ALL, power=-800)
    snapshot = model.compute()
    assert snapshot.consumption == (2300, 0, 0)
    assert snapshot.solar == (500, 0, 0)
    assert snapshot.battery == (-800, 0, 0)
    # grid = consumption - solar + battery (charging positive)
    assert snapshot.grid == (1000, 0, 0)


def test_three_phases() -> None:
    model = HouseModel(phases=3, base_load=300)
    model.appliances["kettle"] = Appliance(power=2000, phase=Phase.L2, is_on=True)
    model.appliances["oven"] = Appliance(power=3000, phase=Phase.ALL, is_on=True)
    model.appliances["off"] = Appliance(power=9999, phase=Phase.L1, is_on=False)
    model.solar_arrays["roof"] = SolarArray(
        peak_power=6000, phase=Phase.L3, manual_power=1500
    )
    model.batteries["bat"] = BatteryFeedback(phase=Phase.L1, power=400)
    snapshot = model.compute()
    assert snapshot.consumption == (1100, 3100, 1100)
    assert snapshot.solar == (0, 0, 1500)
    assert snapshot.grid == (1500, 3100, -400)
    assert snapshot.consumption_total == 5300
    assert snapshot.solar_total == 1500
    assert snapshot.battery_total == 400
    assert snapshot.grid_total == 4200
    assert snapshot.solar_arrays == {"roof": 1500}


def test_spread() -> None:
    assert spread(900, Phase.ALL, 3) == (300, 300, 300)
    assert spread(900, Phase.L2, 3) == (0, 900, 0)
    assert spread(900, Phase.L2, 1) == (900, 0, 0)


def test_manual_solar_is_limited_to_peak_power() -> None:
    array = SolarArray(peak_power=1000, manual_power=5000)
    assert array.power(None) == 1000


@pytest.mark.parametrize(
    ("elevation", "cloud", "expected"),
    [
        (None, 0, 0),
        (-5, 0, 0),
        (0, 0, 0),
        (90, 0, 4000),
        (30, 0, 2000),
        (90, 100, 1000),
        (90, 250, 1000),
        (90, 50, 4000 * (1 - 0.75 * 0.5**3.4)),
    ],
)
def test_solar_power(elevation: float | None, cloud: float, expected: float) -> None:
    assert math.isclose(solar_power(4000, elevation, cloud), expected, abs_tol=1e-6)


def test_solar_array_follows_sun() -> None:
    model = HouseModel(sun_elevation=30)
    model.solar_arrays["roof"] = SolarArray(
        peak_power=4000, mode=SolarMode.SUN, manual_power=123
    )
    assert math.isclose(model.compute().solar_total, 2000)
    assert math.isclose(model.compute().grid_total, -2000)


def test_power_to_current() -> None:
    assert power_to_current(2300, 230) == 10
    assert power_to_current(-460, 230) == -2
    assert power_to_current(100, 230) == 0.435
    assert power_to_current(100, 0) == 0


class FixedRandom(random.Random):
    """Always pick the middle: a small cloud 10 s from now."""

    def expovariate(self, lambd: float = 1.0) -> float:
        return 10.0

    def random(self) -> float:
        return 0.5

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def test_cloud_passes() -> None:
    # Starts at 10 s, lasts 100 s, edges of 5.5 s, 30 % of the output remains.
    clouds = CloudSimulator(FixedRandom(), texture=0)
    assert clouds.factor(0, 50) == 1
    assert clouds.factor(9.9, 50) == 1
    assert math.isclose(clouds.factor(10 + 2.75, 50), 0.65)
    assert math.isclose(clouds.factor(60, 50), 0.3)
    assert math.isclose(clouds.factor(110 - 2.75, 50), 0.65)
    # After the cloud the next one is planned and the sky is clear again.
    assert clouds.factor(111, 50) == 1
    assert math.isclose(clouds.factor(111 + 10 + 50, 50), 0.3)


def test_no_clouds_without_activity() -> None:
    clouds = CloudSimulator(FixedRandom(), texture=0)
    assert clouds.factor(0, 50) == 1
    # Turning the activity off also removes the cloud that is overhead.
    assert clouds.factor(60, 0) == 1
    assert clouds.factor(61, 0) == 1


def test_changed_activity_replans_a_cloud_that_has_not_started() -> None:
    clouds = CloudSimulator(FixedRandom(), texture=0)
    clouds.factor(0, 1)
    # Planned at 10 s; changing the setting at 8 s plans it again, at 18 s.
    assert clouds.factor(8, 100) == 1
    assert clouds.factor(12, 100) == 1
    assert math.isclose(clouds.factor(60, 100), 0.3)


def test_random_clouds_stay_within_bounds() -> None:
    clouds = CloudSimulator(random.Random(1))
    factors = [clouds.factor(second, 100) for second in range(0, 4 * 3600, 2)]
    assert min(factors) >= 0.1
    assert 0.99 < max(factors) <= 1
    # The output keeps moving: hardly any two samples in a row are equal.
    still = sum(1 for a, b in itertools.pairwise(factors) if a == b)
    assert still < len(factors) / 100
    clouded = sum(1 for factor in factors if factor < 0.9) / len(factors)
    assert 0.2 < clouded < 0.95


def test_variable_solar_array() -> None:
    model = HouseModel(sun_elevation=90)
    model.solar_arrays["roof"] = SolarArray(
        peak_power=1000,
        mode=SolarMode.VARIABLE,
        cloud_activity=50,
        clouds=CloudSimulator(FixedRandom(), texture=0),
    )
    assert math.isclose(model.compute(now=0).solar_total, 1000)
    assert math.isclose(model.compute(now=60).solar_total, 300)
    # The general cloud cover still applies on top.
    model.solar_arrays["roof"].cloud_cover = 100
    assert math.isclose(model.compute(now=61).solar_total, 75)


def test_texture_varies_within_bounds() -> None:
    clouds = CloudSimulator(FixedRandom())
    clear = [clouds.factor(second / 10, 50) for second in range(0, 99)]
    assert all(0.97 <= factor <= 1 for factor in clear)
    # Under the cloud (30 % left on average) the thickness varies by 30 %.
    covered = [clouds.factor(16 + second, 50) for second in range(0, 88)]
    assert all(0.97 * 0.21 <= factor <= 0.39 for factor in covered)
    assert max(covered) - min(covered) > 0.05
