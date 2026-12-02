"""P1 House Simulator: simulate a household on a Benefactus smart meter simulator."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import SimulatorClient, SimulatorError
from .const import (
    CONF_SEND_INTERVAL,
    CONF_ZERO_DEFAULT_CURRENT,
    DEFAULT_SEND_INTERVAL,
    LOGGER,
    SETTING_DEFAULT_CURRENT,
    SETTING_POWERCHANGE_TIMEOUT,
)
from .controller import HouseController
from .coordinator import RuntimeData, SimulatorConfigEntry, SimulatorCoordinator
from .output import BenefactusOutput

PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]


async def _async_prepare_simulator(
    entry: SimulatorConfigEntry, client: SimulatorClient
) -> int | None:
    """Apply settings on the simulator and return its power change time-out."""
    if entry.options.get(CONF_ZERO_DEFAULT_CURRENT, False):
        current = await client.async_get_config(SETTING_DEFAULT_CURRENT)
        try:
            is_zero = float(current) == 0
        except ValueError:
            is_zero = False
        # Only write when needed: settings are stored in flash memory.
        if not is_zero:
            await client.async_set_config(SETTING_DEFAULT_CURRENT, "0")
            LOGGER.info(
                "Changed %s on the simulator from %s to 0",
                SETTING_DEFAULT_CURRENT,
                current,
            )

    try:
        timeout = int(float(await client.async_get_config(SETTING_POWERCHANGE_TIMEOUT)))
    except ValueError:
        return None
    interval = int(entry.options.get(CONF_SEND_INTERVAL, DEFAULT_SEND_INTERVAL))
    if 0 < timeout < 2 * interval:
        LOGGER.warning(
            "The simulator falls back to its default current after %s s without "
            "updates, but the send interval is %s s. Lower the send interval or "
            "raise %s on the simulator",
            timeout,
            interval,
            SETTING_POWERCHANGE_TIMEOUT,
        )
    return timeout


@callback
def _async_remove_stale_entities(
    hass: HomeAssistant, entry: SimulatorConfigEntry, current: set[str]
) -> None:
    """Remove entities of appliances, solar arrays and phases that are gone.

    All entities share one device, and a device can belong to one subentry
    only. The entities are therefore not tied to their subentry and Home
    Assistant does not clean them up by itself.
    """
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id not in current:
            registry.async_remove(entity.entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: SimulatorConfigEntry) -> bool:
    """Set up a simulator from a config entry."""
    client = SimulatorClient(async_get_clientsession(hass), entry.data[CONF_HOST])
    coordinator = SimulatorCoordinator(hass, entry, client)

    try:
        meter_id = await client.async_get_meter_id()
        timeout = await _async_prepare_simulator(entry, client)
    except SimulatorError as err:
        raise ConfigEntryNotReady(str(err)) from err

    # The first refresh also sets the clock of the simulator.
    await coordinator.async_config_entry_first_refresh()

    controller = HouseController(hass, entry, BenefactusOutput(client))
    coordinator.on_reconnect = controller.async_send
    entry.runtime_data = RuntimeData(
        client=client,
        coordinator=coordinator,
        controller=controller,
        meter_id=meter_id,
        powerchange_timeout=timeout,
    )

    # Entities restore their last values into the model while being added.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_remove_stale_entities(hass, entry, controller.unique_ids)
    await controller.async_start()

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SimulatorConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.controller.async_stop()
    return unloaded


async def _async_update_listener(
    hass: HomeAssistant, entry: SimulatorConfigEntry
) -> None:
    """Reload when options or subentries changed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)
