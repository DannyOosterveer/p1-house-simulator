"""Tests for the simulator client with mocked HTTP."""

from __future__ import annotations

from datetime import datetime

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.p1_house_simulator.client import (
    SimulatorClient,
    SimulatorConnectionError,
    SimulatorResponseError,
    format_number,
    normalize_host,
)
from custom_components.p1_house_simulator.output import BenefactusOutput

from .conftest import BASE, HOST, METER_ID, calls


@pytest.fixture
def client(hass: HomeAssistant, simulator: AiohttpClientMocker) -> SimulatorClient:
    return SimulatorClient(async_get_clientsession(hass), HOST)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("192.168.1.227", "192.168.1.227"),
        (" http://192.168.1.227/ ", "192.168.1.227"),
        ("http://sim.local:8080/index.htm", "sim.local:8080"),
    ],
)
def test_normalize_host(value: str, expected: str) -> None:
    assert normalize_host(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0.000"),
        (-0.0001, "0.000"),
        (4.34783, "4.348"),
        (-2.5, "-2.500"),
        (1e9, "99999.000"),
        (-1e9, "-99999.000"),
    ],
)
def test_format_number(value: float, expected: str) -> None:
    assert format_number(value) == expected


async def test_read(client: SimulatorClient) -> None:
    assert await client.async_get_meter_id() == METER_ID
    assert (await client.async_get_wifi_info())["hostName"] == "desimulator"
    assert (await client.async_get_meter_data())["tariff"] == 1
    assert await client.async_get_config("DEFAULT_CURRENT") == "30"


async def test_set_currents_per_phase(
    client: SimulatorClient, simulator: AiohttpClientMocker
) -> None:
    await client.async_set_currents(1.5, -2, 0)
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.current_L1", "value": "1.500"},
        {"fieldname": "electricity.current_L2", "value": "-2.000"},
        {"fieldname": "electricity.current_L3", "value": "0.000"},
    ]


async def test_set_equal_currents_uses_one_request(
    client: SimulatorClient, simulator: AiohttpClientMocker
) -> None:
    await client.async_set_currents(3, 3, 3)
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.current_L123", "value": "3.000"}
    ]


async def test_output_converts_power_to_current(
    client: SimulatorClient, simulator: AiohttpClientMocker
) -> None:
    await BenefactusOutput(client).async_write((2300, 0, -1150), 230)
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.voltage_L123", "value": "230.000"},
        {"fieldname": "electricity.current_L1", "value": "10.000"},
        {"fieldname": "electricity.current_L2", "value": "0.000"},
        {"fieldname": "electricity.current_L3", "value": "-5.000"},
    ]


async def test_output_sends_only_changes_unless_full(
    client: SimulatorClient, simulator: AiohttpClientMocker
) -> None:
    output = BenefactusOutput(client)
    await output.async_write((230, 0, 0), 230)
    simulator.mock_calls.clear()

    await output.async_write((230, 0, 0), 230, full=False)
    assert calls(simulator, "/setvalue.cmd") == []

    await output.async_write((460, 0, 0), 230, full=False)
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.current_L1", "value": "2.000"}
    ]

    # After a failure nothing is assumed about the simulator any more.
    simulator.clear_requests()
    simulator.get(f"{BASE}/setvalue.cmd", status=400, text="busy")
    with pytest.raises(SimulatorResponseError):
        await output.async_write((690, 0, 0), 230, full=False)
    simulator.clear_requests()
    simulator.get(f"{BASE}/setvalue.cmd", json={})
    await output.async_write((690, 0, 0), 230, full=False)
    assert calls(simulator, "/setvalue.cmd") == [
        {"fieldname": "electricity.voltage_L123", "value": "230.000"},
        {"fieldname": "electricity.current_L1", "value": "3.000"},
        {"fieldname": "electricity.current_L2", "value": "0.000"},
        {"fieldname": "electricity.current_L3", "value": "0.000"},
    ]


async def test_set_clock_and_config(
    client: SimulatorClient, simulator: AiohttpClientMocker
) -> None:
    await client.async_set_clock(datetime(2026, 12, 2, 11, 1, 32))
    await client.async_set_config("DEFAULT_CURRENT", "0")
    assert calls(simulator, "/setrtc.cmd") == [
        {"date": "2026-12-02", "time": "11:01:32"}
    ]
    assert calls(simulator, "/setconfig.cmd") == [
        {"settingname": "DEFAULT_CURRENT", "value": "0"}
    ]


async def test_errors(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    client = SimulatorClient(async_get_clientsession(hass), HOST)

    aioclient_mock.get(f"{BASE}/setvalue.cmd", status=400, text="unknown fieldname")
    with pytest.raises(SimulatorResponseError, match="400"):
        await client.async_set_value("nonsense", 1)

    aioclient_mock.get(f"{BASE}/meterid.json", text="<html>not json</html>")
    with pytest.raises(SimulatorResponseError):
        await client.async_get_meter_id()

    aioclient_mock.get(f"{BASE}/wifiinfo.json", text="[1, 2]")
    with pytest.raises(SimulatorResponseError):
        await client.async_get_wifi_info()

    aioclient_mock.get(f"{BASE}/meterdata.json", exc=aiohttp.ClientConnectionError())
    with pytest.raises(SimulatorConnectionError):
        await client.async_get_meter_data()

    aioclient_mock.get(f"{BASE}/getrtc.cmd", exc=TimeoutError())
    with pytest.raises(SimulatorConnectionError):
        await client._get("/getrtc.cmd")
