"""Diagnostics for the P1 House Simulator integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import SimulatorConfigEntry

TO_REDACT = {"equipmentID", "macAddress"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SimulatorConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime = entry.runtime_data
    controller = runtime.controller
    snapshot = controller.snapshot
    return {
        "entry": {
            "data": dict(entry.data),
            "options": dict(entry.options),
            "subentries": [
                {
                    "type": subentry.subentry_type,
                    "title": subentry.title,
                    "data": dict(subentry.data),
                }
                for subentry in entry.subentries.values()
            ],
        },
        "simulator": {
            "meter_id": async_redact_data(runtime.meter_id, TO_REDACT),
            "powerchange_timeout": runtime.powerchange_timeout,
            "last_update_success": runtime.coordinator.last_update_success,
            "meter_data": async_redact_data(runtime.coordinator.data or {}, TO_REDACT),
        },
        "house": {
            "model": {
                "phases": controller.model.phases,
                "standby_min": controller.model.standby_min,
                "standby_max": controller.model.standby_max,
                "sun": controller.model.sun and asdict(controller.model.sun),
                "appliances": [
                    {
                        "power": a.power,
                        "phase": a.phase,
                        "profile": a.profile,
                        "is_on": a.is_on,
                    }
                    for a in controller.model.appliances.values()
                ],
                "solar_arrays": [
                    {
                        "peak_power": a.peak_power,
                        "phase": a.phase,
                        "mode": a.mode,
                        "tilt": a.tilt,
                        "orientation": a.orientation,
                        "manual_power": a.manual_power,
                        "cloud_cover": a.cloud_cover,
                        "cloud_activity": a.cloud_activity,
                    }
                    for a in controller.model.solar_arrays.values()
                ],
                "batteries": [asdict(b) for b in controller.model.batteries.values()],
            },
            "snapshot": {**asdict(snapshot), "grid": snapshot.grid},
            "voltage": controller.voltage,
            "last_send_ok": controller.last_send_ok,
        },
    }
