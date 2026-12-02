"""Coordinator that reads back what the simulator reports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import SimulatorClient, SimulatorError
from .const import (
    CLOCK_MAX_DRIFT,
    CLOCK_MIN_SYNC_GAP,
    CLOCK_SYNC_INTERVAL,
    DOMAIN,
    LOGGER,
    POLL_INTERVAL,
)

if TYPE_CHECKING:
    from .controller import HouseController


@dataclass
class RuntimeData:
    """Objects that live as long as the config entry is loaded."""

    client: SimulatorClient
    coordinator: SimulatorCoordinator
    controller: HouseController
    meter_id: dict[str, Any]
    powerchange_timeout: int | None = None


type SimulatorConfigEntry = ConfigEntry[RuntimeData]


def clock_drift(data: dict[str, Any], now: datetime) -> float | None:
    """Return how many seconds the simulator clock is off, if it can be read."""
    try:
        reported = datetime.strptime(
            f"{data['date_pfx']} {data['time']}", "%Y%m%d %H:%M:%S"
        )
    except (KeyError, TypeError, ValueError):
        return None
    return abs((reported - now.replace(tzinfo=None)).total_seconds())


class SimulatorCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll meterdata.json and keep the simulator clock right."""

    config_entry: SimulatorConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: SimulatorConfigEntry,
        client: SimulatorClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=POLL_INTERVAL),
        )
        self.client = client
        self._last_clock_sync: float | None = None
        self._was_failing = False
        # Called when the simulator came back or restarted, so the house
        # values can be sent again right away.
        self.on_reconnect: Callable[[], Awaitable[None]] | None = None

    async def async_sync_clock(self) -> None:
        """Set the simulator clock to Home Assistant's local time."""
        await self.client.async_set_clock(dt_util.now())
        self._last_clock_sync = monotonic()

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.async_get_meter_data()
        except SimulatorError as err:
            self._was_failing = True
            raise UpdateFailed(str(err)) from err

        reconnected = self._was_failing
        self._was_failing = False

        since_sync = (
            None
            if self._last_clock_sync is None
            else monotonic() - self._last_clock_sync
        )
        drift = clock_drift(data, dt_util.now())
        drifted = drift is not None and drift > CLOCK_MAX_DRIFT
        if (
            since_sync is None
            or reconnected
            or (drifted and since_sync > CLOCK_MIN_SYNC_GAP)
            or since_sync > CLOCK_SYNC_INTERVAL
        ):
            # A wrong clock usually means the simulator restarted, so the
            # house values have to be sent again as well.
            reconnected = reconnected or (drifted and since_sync is not None)
            try:
                await self.async_sync_clock()
            except SimulatorError as err:
                LOGGER.debug("Could not set the simulator clock: %s", err)

        if reconnected and self.on_reconnect is not None:
            self.hass.async_create_task(self.on_reconnect())
        return data
