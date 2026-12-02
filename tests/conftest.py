"""Fixtures for the P1 House Simulator tests."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

from homeassistant.const import CONF_HOST
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.p1_house_simulator.const import (
    CONF_PHASES,
    CONF_SEND_INTERVAL,
    CONF_VOLTAGE,
    CONF_ZERO_DEFAULT_CURRENT,
    DOMAIN,
)
from custom_components.p1_house_simulator.model import SunPosition

HOST = "192.0.2.10"
BASE = f"http://{HOST}"
MAC = "aa:bb:cc:dd:ee:ff"

METER_ID = {"deviceID": "XS210 ESMR 5.0", "equipmentID": "E0047000007630818"}
WIFI_INFO = {"macAddress": "AA:BB:CC:DD:EE:FF", "hostName": "desimulator"}


def meter_data(**overrides: Any) -> dict[str, Any]:
    """Return a telegram as the simulator reports it, with a correct clock."""
    now = dt_util.now()
    data: dict[str, Any] = {
        "date": now.strftime("%d-%m-%Y"),
        "date_pfx": now.strftime("%Y%m%d"),
        "time": now.strftime("%H:%M:%S"),
        **METER_ID,
        "tariff": 1,
        "delivered_T1": 0.052,
        "delivered_T2": 0.0,
        "generated_T1": 0.0,
        "generated_T2": 0.0,
        "actualPowerDelivered": 0.2,
        "actualPowerGenerated": 0.0,
        "gasDelivered": 0.0,
    }
    for phase in (1, 2, 3):
        data[f"actualPowerDelivered_L{phase}"] = 0.2 if phase == 1 else 0.0
        data[f"actualPowerGenerated_L{phase}"] = 0.0
        data[f"current_L{phase}"] = 1 if phase == 1 else 0
        data[f"voltage_L{phase}"] = 230
    return data | overrides


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components."""


@pytest.fixture(autouse=True)
def sun() -> Iterator[MagicMock]:
    """Put the sun straight overhead; set `sun.return_value` to move it."""
    with patch(
        "custom_components.p1_house_simulator.controller.sun_position",
        return_value=SunPosition(elevation=90, azimuth=180),
    ) as mock:
        yield mock


@pytest.fixture(autouse=True)
def steady_standby() -> Iterator[None]:
    """Start with a standby consumption of exactly 200 W, without a band."""
    module = "custom_components.p1_house_simulator.number"
    with (
        patch(f"{module}.DEFAULT_STANDBY_MIN", 200.0),
        patch(f"{module}.DEFAULT_STANDBY_MAX", 200.0),
    ):
        yield


@pytest.fixture
def simulator(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Mock a reachable simulator."""
    aioclient_mock.get(f"{BASE}/meterid.json", json=METER_ID)
    aioclient_mock.get(f"{BASE}/wifiinfo.json", json=WIFI_INFO)
    aioclient_mock.get(f"{BASE}/meterdata.json", json=meter_data())
    aioclient_mock.get(f"{BASE}/setvalue.cmd", json={"fieldname": "x", "value": "0"})
    aioclient_mock.get(f"{BASE}/setrtc.cmd", text="OK")
    aioclient_mock.get(f"{BASE}/setconfig.cmd", text="OK")
    aioclient_mock.get(
        f"{BASE}/getconfig.cmd",
        params={"settingname": "DEFAULT_CURRENT"},
        text="30",
    )
    aioclient_mock.get(
        f"{BASE}/getconfig.cmd",
        params={"settingname": "POWERCHANGE_TIMEOUT"},
        text="300",
    )
    return aioclient_mock


def calls(mock: AiohttpClientMocker, path: str) -> list[dict[str, str]]:
    """Return the query parameters of all requests to `path`, in order."""
    return [
        dict(url.query)
        for _method, url, _data, _headers in mock.mock_calls
        if url.path == path
    ]


def last_values(mock: AiohttpClientMocker) -> dict[str, float]:
    """Return the last value sent per setvalue field, L123 expanded."""
    values: dict[str, float] = {}
    for query in calls(mock, "/setvalue.cmd"):
        field, value = query["fieldname"], float(query["value"])
        if field.endswith("_L123"):
            for phase in (1, 2, 3):
                values[f"{field[:-3]}{phase}"] = value
        else:
            values[field] = value
    return values


def make_entry(
    phases: str = "1",
    zero_default_current: bool = False,
    subentries: list[dict[str, Any]] | None = None,
) -> MockConfigEntry:
    """Create a config entry for the mocked simulator."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="desimulator",
        unique_id=MAC,
        data={CONF_HOST: HOST},
        options={
            CONF_PHASES: phases,
            CONF_VOLTAGE: 230,
            CONF_SEND_INTERVAL: 30,
            CONF_ZERO_DEFAULT_CURRENT: zero_default_current,
        },
        subentries_data=subentries or [],
    )


def subentry(
    kind: str, title: str, unique_id: str | None = None, **data: Any
) -> dict[str, Any]:
    """Describe a subentry for `make_entry`."""
    return {"subentry_type": kind, "title": title, "unique_id": unique_id, "data": data}
