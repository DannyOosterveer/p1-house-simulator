"""Tests for setup, entities and sending to the simulator."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import aiohttp
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.p1_house_simulator.const import DOMAIN
from custom_components.p1_house_simulator.controller import (
    sun_position as real_sun_position,
)
from custom_components.p1_house_simulator.model import SunPosition

from .conftest import BASE, MAC, calls, last_values, make_entry, meter_data, subentry


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def settle(hass: HomeAssistant, seconds: float = 1) -> None:
    """Let the send debouncer fire."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, unique_suffix: str) -> str:
    found = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{MAC}_{unique_suffix}"
    )
    assert found, unique_suffix
    return found


async def test_setup_single_phase(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry()
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    # Clock set on start-up, default current left alone.
    assert len(calls(simulator, "/setrtc.cmd")) == 1
    assert calls(simulator, "/setconfig.cmd") == []

    # Standby consumption of 200 W on L1 at 230 V; L2 and L3 at zero.
    assert last_values(simulator) == {
        "electricity.voltage_L1": 230,
        "electricity.voltage_L2": 230,
        "electricity.voltage_L3": 230,
        "electricity.current_L1": 0.87,
        "electricity.current_L2": 0,
        "electricity.current_L3": 0,
    }

    assert hass.states.get(entity_id(hass, "sensor", "consumption")).state == "200.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid")).state == "200.0"
    assert hass.states.get(entity_id(hass, "sensor", "meter_power")).state == "200"
    # Per-phase sensors only exist for a three-phase house.
    assert (
        er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{MAC}_grid_l2")
        is None
    )

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    assert devices[0].manufacturer == "Benefactus"
    assert devices[0].model == "XS210 ESMR 5.0"


async def test_zero_default_current(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    await setup(hass, make_entry(zero_default_current=True))
    assert calls(simulator, "/setconfig.cmd") == [
        {"settingname": "DEFAULT_CURRENT", "value": "0"}
    ]


async def test_zero_default_current_not_rewritten(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    simulator.clear_requests()
    simulator.get(f"{BASE}/meterid.json", json={"deviceID": "x"})
    simulator.get(f"{BASE}/meterdata.json", json=meter_data())
    simulator.get(f"{BASE}/setvalue.cmd", json={})
    simulator.get(f"{BASE}/setrtc.cmd", text="OK")
    simulator.get(f"{BASE}/getconfig.cmd", text="0")
    await setup(hass, make_entry(zero_default_current=True))
    assert calls(simulator, "/setconfig.cmd") == []


async def test_house_three_phase(
    hass: HomeAssistant, simulator: AiohttpClientMocker, sun: MagicMock
) -> None:
    hass.states.async_set("sensor.battery_power", "0.5", {"unit_of_measurement": "kW"})
    entry = make_entry(
        phases="3",
        subentries=[
            subentry("appliance", "Kettle", power=2300, phase="l2"),
            subentry("solar", "Roof", peak_power=2000, mode="sun", phase="l3", tilt=0),
            subentry("solar", "Shed", peak_power=1000, mode="manual", phase="l1"),
            subentry(
                "battery",
                "Battery",
                unique_id="sensor.battery_power",
                entity_id="sensor.battery_power",
                sign="discharging",
                phase="l1",
            ),
        ],
    )
    await setup(hass, entry)
    kettle, roof, shed, _battery = entry.subentries

    # Base load 200 W spread, the sun overhead gives 2000 W, battery discharges 500 W.
    assert hass.states.get(entity_id(hass, "sensor", "consumption")).state == "200.0"
    assert hass.states.get(entity_id(hass, "sensor", "solar")).state == "2000.0"
    assert hass.states.get(entity_id(hass, "sensor", "battery")).state == "-500.0"
    assert (
        hass.states.get(entity_id(hass, "sensor", f"{roof}_solar_array")).state
        == "2000.0"
    )

    # Switch the kettle on, set the manual array and add clouds.
    switch = entity_id(hass, "switch", f"{kettle}_appliance")
    assert hass.states.get(switch).state == "off"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": entity_id(hass, "number", f"{shed}_solar_manual_power"),
            "value": 600,
        },
        blocking=True,
    )
    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": entity_id(hass, "number", f"{roof}_solar_cloud_cover"),
            "value": 100,
        },
        blocking=True,
    )
    for key in ("standby_min", "standby_max"):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", key), "value": 300},
            blocking=True,
        )
    simulator.mock_calls.clear()
    await settle(hass)

    # L1: 100 base - 600 shed - 500 battery = -1000 W
    # L2: 100 base + 2300 kettle = 2400 W
    # L3: 100 base - 500 roof (fully overcast leaves 25 %) = -400 W
    assert hass.states.get(entity_id(hass, "sensor", "grid_l1")).state == "-1000.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid_l2")).state == "2400.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid_l3")).state == "-400.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid")).state == "1000.0"
    # The four changes were sent as one debounced update.
    # Only what changed is sent; the voltage is still 230 V.
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.current_L1", "value": "-4.348"},
        {"fieldname": "electricity.current_L2", "value": "10.435"},
        {"fieldname": "electricity.current_L3", "value": "-1.739"},
    ]

    # The battery starts charging at 230 W and the sun sets.
    hass.states.async_set("sensor.battery_power", "-230", {"unit_of_measurement": "W"})
    sun.return_value = SunPosition(elevation=-3, azimuth=300)
    await hass.async_block_till_done()
    await settle(hass, 31)
    await settle(hass)
    assert hass.states.get(entity_id(hass, "sensor", "battery")).state == "230.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid_l1")).state == "-270.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid_l3")).state == "100.0"

    # An unavailable battery sensor counts as zero.
    hass.states.async_set("sensor.battery_power", STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "sensor", "battery")).state == "0.0"


async def test_keepalive(hass: HomeAssistant, simulator: AiohttpClientMocker) -> None:
    await setup(hass, make_entry())
    await settle(hass)
    simulator.mock_calls.clear()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.voltage_L123", "value": "230.000"},
        {"fieldname": "electricity.current_L1", "value": "0.870"},
        {"fieldname": "electricity.current_L2", "value": "0.000"},
        {"fieldname": "electricity.current_L3", "value": "0.000"},
    ]


async def test_values_are_restored_after_reload(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry(
        subentries=[subentry("appliance", "Kettle", power=1150, phase="l1")]
    )
    await setup(hass, entry)
    (kettle,) = entry.subentries
    switch = entity_id(hass, "switch", f"{kettle}_appliance")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    for key in ("standby_min", "standby_max"):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", key), "value": 0},
            blocking=True,
        )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await settle(hass)
    assert hass.states.get(switch).state == "on"
    assert hass.states.get(entity_id(hass, "sensor", "grid")).state == "1150.0"
    assert last_values(simulator)["electricity.current_L1"] == 5


async def test_unload_leaves_simulator_at_zero(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry()
    await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert last_values(simulator)["electricity.current_L1"] == 0


async def test_setup_retries_when_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/meterid.json", exc=aiohttp.ClientConnectionError())
    entry = make_entry()
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_simulator_goes_away_and_returns(
    hass: HomeAssistant,
    simulator: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    entry = make_entry()
    await setup(hass, entry)
    meter = entity_id(hass, "sensor", "meter_power")
    grid = entity_id(hass, "sensor", "grid")

    simulator.clear_requests()
    simulator.get(f"{BASE}/meterdata.json", exc=aiohttp.ClientConnectionError())
    simulator.get(f"{BASE}/setvalue.cmd", exc=aiohttp.ClientConnectionError())
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()

    # What the simulator reports is unavailable; the house itself keeps working.
    assert hass.states.get(meter).state == STATE_UNAVAILABLE
    assert hass.states.get(grid).state == "200.0"
    assert entry.runtime_data.controller.last_send_ok is False
    assert "Sending to the simulator failed" in caplog.text
    assert entry.state is ConfigEntryState.LOADED

    # It comes back, as after a restart, with its clock at the built-in date.
    simulator.clear_requests()
    simulator.get(
        f"{BASE}/meterdata.json", json=meter_data(date_pfx="20240101", time="00:00:05")
    )
    simulator.get(f"{BASE}/setvalue.cmd", json={})
    simulator.get(f"{BASE}/setrtc.cmd", text="OK")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=70))
    await hass.async_block_till_done()

    assert hass.states.get(meter).state == "200"
    assert entry.runtime_data.controller.last_send_ok is True
    assert len(calls(simulator, "/setrtc.cmd")) == 1
    assert last_values(simulator)["electricity.current_L1"] == 0.87


async def test_diagnostics(hass: HomeAssistant, simulator: AiohttpClientMocker) -> None:
    from custom_components.p1_house_simulator.diagnostics import (  # noqa: PLC0415
        async_get_config_entry_diagnostics,
    )

    entry = make_entry(
        subentries=[subentry("appliance", "Kettle", power=1150, phase="l1")]
    )
    await setup(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["simulator"]["meter_id"]["equipmentID"] == "**REDACTED**"
    assert result["house"]["snapshot"]["grid"] == (200.0, 0.0, 0.0)
    assert result["entry"]["subentries"][0]["title"] == "Kettle"


async def test_removed_subentry_removes_its_entities(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry(
        subentries=[
            subentry("appliance", "Kettle", power=1150, phase="l1"),
            subentry("solar", "Roof", peak_power=4000, mode="manual", phase="l1"),
        ]
    )
    await setup(hass, entry)
    kettle, roof = entry.subentries
    switch = entity_id(hass, "switch", f"{kettle}_appliance")
    manual = entity_id(hass, "number", f"{roof}_solar_manual_power")
    assert (
        len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)) == 1
    )

    # Removing the appliance and switching the array to "follow the sun"
    # reloads the entry and drops the entities that no longer apply.
    hass.config_entries.async_remove_subentry(entry, kettle)
    hass.config_entries.async_update_subentry(
        entry,
        entry.subentries[roof],
        data={"peak_power": 4000, "mode": "sun", "phase": "l1"},
    )
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert registry.async_get(switch) is None
    assert registry.async_get(manual) is None
    assert entity_id(hass, "number", f"{roof}_solar_cloud_cover")
    assert entry.state is ConfigEntryState.LOADED


async def test_variable_clouds(
    hass: HomeAssistant, simulator: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    from .test_model import FixedRandom  # noqa: PLC0415

    entry = make_entry(
        subentries=[
            subentry(
                "solar", "Roof", peak_power=1000, mode="variable", phase="l1", tilt=0
            )
        ]
    )
    await setup(hass, entry)
    (roof,) = entry.subentries
    array = entry.runtime_data.controller.model.solar_arrays[roof]
    array.clouds._rng = FixedRandom()
    array.clouds.texture = 0
    array.clouds._cloud = None

    activity = entity_id(hass, "number", f"{roof}_solar_cloud_activity")
    assert hass.states.get(activity).state == "50.0"
    assert entity_id(hass, "number", f"{roof}_solar_cloud_cover")
    production = entity_id(hass, "sensor", f"{roof}_solar_array")

    # Clear sky: the first tick plans a cloud 10 s later that lasts 100 s.
    freezer.tick(2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(production).state == "1000.0"

    # Under the cloud 30 % is left: 200 W base load - 300 W solar.
    simulator.mock_calls.clear()
    freezer.tick(60)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await settle(hass)
    assert hass.states.get(production).state == "300.0"
    assert hass.states.get(entity_id(hass, "sensor", "grid")).state == "-100.0"
    assert last_values(simulator)["electricity.current_L1"] == -0.435

    # No clouds at all when the slider is at zero.
    await hass.services.async_call(
        "number", "set_value", {"entity_id": activity, "value": 0}, blocking=True
    )
    assert hass.states.get(production).state == "1000.0"


async def test_sun_position_uses_home_location(hass: HomeAssistant) -> None:
    hass.config.latitude = 52.1
    hass.config.longitude = 5.1
    hass.config.elevation = 0
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    amsterdam = ZoneInfo("Europe/Amsterdam")

    # Late November in the Netherlands: a low sun in the south around noon.
    noon = real_sun_position(hass, datetime(2026, 11, 27, 12, 30, tzinfo=amsterdam))
    assert 15 < noon.elevation < 18
    assert 170 < noon.azimuth < 190
    night = real_sun_position(hass, datetime(2026, 11, 27, 23, 0, tzinfo=amsterdam))
    assert night.elevation < 0


async def test_standby_band_and_cycling_appliance(
    hass: HomeAssistant, simulator: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    entry = make_entry(
        subentries=[
            subentry("appliance", "Hob", power=1800, phase="l1", profile="cycling")
        ]
    )
    await setup(hass, entry)
    (hob,) = entry.subentries
    consumption = entity_id(hass, "sensor", "consumption")

    # Widen the band: the standby consumption starts to wander inside it.
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": entity_id(hass, "number", "standby_max"), "value": 300},
        blocking=True,
    )
    seen = set()
    for _ in range(60):
        freezer.tick(2)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        seen.add(float(hass.states.get(consumption).state))
    assert len(seen) > 20
    assert 200 <= min(seen) < max(seen) <= 300
    # The simulator follows along.
    assert (
        200 / 230 - 0.001
        <= last_values(simulator)["electricity.current_L1"]
        <= 300 / 230 + 0.001
    )

    # The hob heats up at full power and then cycles on and off.
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": entity_id(hass, "switch", f"{hob}_appliance")},
        blocking=True,
    )
    assert float(hass.states.get(consumption).state) >= 2000
    levels = set()
    for _ in range(300):
        freezer.tick(2)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        levels.add(float(hass.states.get(consumption).state) >= 2000)
    assert levels == {True, False}
