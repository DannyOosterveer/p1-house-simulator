"""HTTP client for the Benefactus "Slimme Meter Simulator met WiFi".

The simulator speaks plain HTTP without authentication and only accepts GET
requests. See https://www.benefactus.nl/downloads/slimmemetersimulator_esp/
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
from typing import Any

import aiohttp
from yarl import URL

REQUEST_TIMEOUT = 10
# The firmware accepts at most five digits before and after the decimal point.
MAX_VALUE = 99999.0
DECIMALS = 3


class SimulatorError(Exception):
    """Base error for the simulator client."""


class SimulatorConnectionError(SimulatorError):
    """The simulator could not be reached."""


class SimulatorResponseError(SimulatorError):
    """The simulator answered with an error or something unexpected."""


def normalize_host(value: str) -> str:
    """Turn user input into a bare host[:port]."""
    host = value.strip()
    if "://" in host:
        host = host.split("://", 1)[1]
    return host.split("/", 1)[0].strip()


def format_number(value: float) -> str:
    """Format a number the way the simulator accepts it."""
    clamped = min(max(value, -MAX_VALUE), MAX_VALUE)
    text = f"{clamped:.{DECIMALS}f}"
    # Avoid sending "-0.000".
    return text.lstrip("-") if float(text) == 0 else text


class SimulatorClient:
    """Talk to one simulator."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        *,
        request_timeout: float = REQUEST_TIMEOUT,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self.host = normalize_host(host)
        self._base = URL(f"http://{self.host}")
        self._timeout = aiohttp.ClientTimeout(total=request_timeout)
        # The ESP8266 handles one request at a time comfortably.
        self._lock = asyncio.Lock()

    async def _get(self, path: str, params: dict[str, str] | None = None) -> str:
        url = self._base.with_path(path)
        if params:
            url = url.with_query(params)
        try:
            async with (
                self._lock,
                self._session.get(url, timeout=self._timeout) as response,
            ):
                text = await response.text()
                status = response.status
        except (TimeoutError, aiohttp.ClientError) as err:
            raise SimulatorConnectionError(
                f"Cannot reach the simulator at {self.host}: {err!r}"
            ) from err
        if status != 200:
            raise SimulatorResponseError(
                f"Simulator answered {status} on {path}: {text.strip()[:200]}"
            )
        return text

    async def _get_json(
        self, path: str, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        text = await self._get(path, params)
        try:
            data = json.loads(text)
        except ValueError as err:
            raise SimulatorResponseError(
                f"Simulator sent invalid JSON on {path}"
            ) from err
        if not isinstance(data, dict):
            raise SimulatorResponseError(f"Unexpected answer on {path}")
        return data

    async def async_get_meter_id(self) -> dict[str, Any]:
        """Return the meter identification."""
        return await self._get_json("/meterid.json")

    async def async_get_wifi_info(self) -> dict[str, Any]:
        """Return network details such as the MAC address."""
        return await self._get_json("/wifiinfo.json")

    async def async_get_meter_data(self) -> dict[str, Any]:
        """Return the telegram the simulator sent last."""
        return await self._get_json("/meterdata.json")

    async def async_set_value(self, fieldname: str, value: float) -> None:
        """Set one field of the telegram."""
        await self._get_json(
            "/setvalue.cmd", {"fieldname": fieldname, "value": format_number(value)}
        )

    async def async_set_currents(self, l1: float, l2: float, l3: float) -> None:
        """Set the current per phase in ampere; negative = feeding in."""
        if l1 == l2 == l3:
            await self.async_set_value("electricity.current_L123", l1)
            return
        await self.async_set_value("electricity.current_L1", l1)
        await self.async_set_value("electricity.current_L2", l2)
        await self.async_set_value("electricity.current_L3", l3)

    async def async_set_voltage(self, voltage: float) -> None:
        """Set the voltage of all phases."""
        await self.async_set_value("electricity.voltage_L123", voltage)

    async def async_get_config(self, name: str) -> str:
        """Read a setting of the simulator."""
        return (await self._get("/getconfig.cmd", {"settingname": name})).strip()

    async def async_set_config(self, name: str, value: str) -> None:
        """Change a setting of the simulator."""
        await self._get("/setconfig.cmd", {"settingname": name, "value": value})

    async def async_set_clock(self, now: datetime) -> None:
        """Set the clock of the simulator (local time)."""
        await self._get(
            "/setrtc.cmd",
            {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M:%S")},
        )
