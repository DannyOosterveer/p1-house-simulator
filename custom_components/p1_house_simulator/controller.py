"""Glue between Home Assistant, the house model and the output."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_ENTITY_ID,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.sun import get_astral_location
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

from .client import SimulatorError
from .const import (
    CLOUD_TICK,
    CONF_MODE,
    CONF_ORIENTATION,
    CONF_PEAK_POWER,
    CONF_PHASE,
    CONF_PHASES,
    CONF_POWER,
    CONF_SEND_INTERVAL,
    CONF_SIGN,
    CONF_TILT,
    CONF_VOLTAGE,
    DEFAULT_BASE_LOAD,
    DEFAULT_PHASES,
    DEFAULT_SEND_INTERVAL,
    DEFAULT_VOLTAGE,
    LOGGER,
    SEND_DEBOUNCE,
    SIGN_DISCHARGING,
    SUBENTRY_APPLIANCE,
    SUBENTRY_BATTERY,
    SUBENTRY_SOLAR,
    SUN_TICK,
)
from .model import (
    DEFAULT_ORIENTATION,
    DEFAULT_TILT,
    Appliance,
    BatteryFeedback,
    HouseModel,
    HouseSnapshot,
    Phase,
    SolarArray,
    SolarMode,
    SunPosition,
)
from .output import GridOutput


def battery_power_from_state(state: State | None, sign: str) -> float:
    """Read a battery power sensor as watt, positive = charging."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return 0.0
    try:
        value = float(state.state)
    except ValueError:
        return 0.0
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in PowerConverter.VALID_UNITS and unit != UnitOfPower.WATT:
        value = PowerConverter.convert(value, unit, UnitOfPower.WATT)
    return -value if sign == SIGN_DISCHARGING else value


def sun_position(hass: HomeAssistant, when: datetime) -> SunPosition:
    """Calculate where the sun is for Home Assistant's home location."""
    location, elevation = get_astral_location(hass)
    position: Any = location
    return SunPosition(
        elevation=position.solar_elevation(when, elevation),
        azimuth=position.solar_azimuth(when, elevation),
    )


class HouseController:
    """Keep the model up to date and send the result to the output."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, output: GridOutput
    ) -> None:
        """Build the model from the config entry and its subentries."""
        self.hass = hass
        self._output = output
        self.voltage = float(entry.options.get(CONF_VOLTAGE, DEFAULT_VOLTAGE))
        self._send_interval = int(
            entry.options.get(CONF_SEND_INTERVAL, DEFAULT_SEND_INTERVAL)
        )
        self.model = HouseModel(
            phases=int(entry.options.get(CONF_PHASES, DEFAULT_PHASES)),
            base_load=DEFAULT_BASE_LOAD,
        )
        # entity_id -> (subentry_id, sign convention)
        self._battery_sources: dict[str, tuple[str, str]] = {}

        for subentry in entry.subentries.values():
            data = subentry.data
            phase = Phase(data.get(CONF_PHASE, Phase.L1))
            if subentry.subentry_type == SUBENTRY_APPLIANCE:
                self.model.appliances[subentry.subentry_id] = Appliance(
                    power=float(data[CONF_POWER]), phase=phase
                )
            elif subentry.subentry_type == SUBENTRY_SOLAR:
                self.model.solar_arrays[subentry.subentry_id] = SolarArray(
                    peak_power=float(data[CONF_PEAK_POWER]),
                    phase=phase,
                    mode=SolarMode(data[CONF_MODE]),
                    tilt=float(data.get(CONF_TILT, DEFAULT_TILT)),
                    orientation=float(data.get(CONF_ORIENTATION, DEFAULT_ORIENTATION)),
                )
            elif subentry.subentry_type == SUBENTRY_BATTERY:
                self.model.batteries[subentry.subentry_id] = BatteryFeedback(
                    phase=phase
                )
                self._battery_sources[data[CONF_ENTITY_ID]] = (
                    subentry.subentry_id,
                    data[CONF_SIGN],
                )

        self.snapshot: HouseSnapshot = self.model.compute()
        self.last_send_ok: bool | None = None
        # Unique ids of the entities created for the current configuration.
        self.unique_ids: set[str] = set()
        self._listeners: set[CALLBACK_TYPE] = set()
        self._unsubscribe: list[CALLBACK_TYPE] = []
        self._send_lock = asyncio.Lock()
        self._debouncer = Debouncer(
            hass,
            LOGGER,
            cooldown=SEND_DEBOUNCE,
            immediate=False,
            function=self._async_send_changes,
        )

    @property
    def uses_sun(self) -> bool:
        """Return whether a solar array follows the sun."""
        return any(
            array.mode is not SolarMode.MANUAL
            for array in self.model.solar_arrays.values()
        )

    @property
    def has_passing_clouds(self) -> bool:
        """Return whether a solar array simulates passing clouds."""
        return any(
            array.mode is SolarMode.VARIABLE
            for array in self.model.solar_arrays.values()
        )

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> Callable[[], None]:
        """Call `listener` whenever a new snapshot is available."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    async def async_start(self) -> None:
        """Start following inputs and sending to the output."""
        if self._battery_sources:
            for entity_id in self._battery_sources:
                self._read_battery(entity_id, self.hass.states.get(entity_id))
            self._unsubscribe.append(
                async_track_state_change_event(
                    self.hass, list(self._battery_sources), self._handle_battery
                )
            )
        self._unsubscribe.append(
            async_track_time_interval(
                self.hass,
                self._handle_keepalive,
                timedelta(seconds=self._send_interval),
            )
        )
        if self.uses_sun:
            # The sun moves slowly; clouds need a faster pace.
            tick = CLOUD_TICK if self.has_passing_clouds else SUN_TICK
            self._unsubscribe.append(
                async_track_time_interval(
                    self.hass, self._handle_tick, timedelta(seconds=tick)
                )
            )
        self._recompute()
        await self.async_send()

    async def async_stop(self) -> None:
        """Stop sending and leave the simulator at zero power."""
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe.clear()
        self._debouncer.async_shutdown()
        async with self._send_lock:
            try:
                await self._output.async_write((0.0, 0.0, 0.0), self.voltage)
            except SimulatorError as err:
                LOGGER.debug("Could not reset the simulator on unload: %s", err)

    @callback
    def async_refresh(self) -> None:
        """Recalculate after an input changed and schedule a send."""
        self._recompute()
        self._debouncer.async_schedule_call()

    @callback
    def _compute(self) -> HouseSnapshot:
        now = dt_util.utcnow()
        if self.uses_sun:
            self.model.sun = sun_position(self.hass, now)
        return self.model.compute(now.timestamp())

    @callback
    def _recompute(self) -> None:
        self.snapshot = self._compute()
        for listener in list(self._listeners):
            listener()

    async def _async_send_changes(self) -> None:
        await self.async_send(full=False)

    async def async_send(self, full: bool = True) -> None:
        """Send the current grid power to the output."""
        async with self._send_lock:
            try:
                await self._output.async_write(
                    self.snapshot.grid, self.voltage, full=full
                )
            except SimulatorError as err:
                if self.last_send_ok is not False:
                    LOGGER.warning("Sending to the simulator failed: %s", err)
                self.last_send_ok = False
                return
            if self.last_send_ok is False:
                LOGGER.info("Sending to the simulator works again")
            self.last_send_ok = True

    @callback
    def _handle_tick(self, _now: datetime) -> None:
        """Follow the sun and the clouds; only send when the result changed."""
        if self._compute() != self.snapshot:
            self.async_refresh()

    async def _handle_keepalive(self, _now: datetime) -> None:
        await self.async_send()

    def _read_battery(self, entity_id: str, state: State | None) -> None:
        subentry_id, sign = self._battery_sources[entity_id]
        self.model.batteries[subentry_id].power = battery_power_from_state(state, sign)

    @callback
    def _handle_battery(self, event: Event[EventStateChangedData]) -> None:
        self._read_battery(event.data["entity_id"], event.data["new_state"])
        self.async_refresh()
