"""Tests for the house model."""

from __future__ import annotations

import math

import pytest

from custom_components.p1_house_simulator.model import (
    Appliance,
    BatteryFeedback,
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
