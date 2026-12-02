"""Tests for the config flow, options flow and subentry flows."""

from __future__ import annotations

from typing import Any

import aiohttp
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.p1_house_simulator.const import DOMAIN

from .conftest import BASE, HOST, MAC, METER_ID, WIFI_INFO, calls, make_entry, subentry

USER_INPUT: dict[str, Any] = {
    CONF_HOST: f"http://{HOST}/",
    "phases": "3",
    "voltage": 230,
    "send_interval": 30,
    "zero_default_current": True,
}


async def test_user_flow(hass: HomeAssistant, simulator: AiohttpClientMocker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "desimulator"
    assert result["data"] == {CONF_HOST: HOST}
    assert result["options"] == {
        "phases": "3",
        "voltage": 230,
        "send_interval": 30,
        "zero_default_current": True,
    }
    assert result["result"].unique_id == MAC
    # The option was ticked, so the default current on the simulator is set to 0.
    assert calls(simulator, "/setconfig.cmd") == [
        {"settingname": "DEFAULT_CURRENT", "value": "0"}
    ]


async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    aioclient_mock.get(f"{BASE}/meterid.json", exc=aiohttp.ClientConnectionError())
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/meterid.json", text="<html>some other device</html>")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["errors"] == {"base": "invalid_response"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/meterid.json", json=METER_ID)
    aioclient_mock.get(f"{BASE}/wifiinfo.json", json={"hostName": "no-mac"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["errors"] == {"base": "invalid_response"}


async def test_user_flow_already_configured(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    make_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(hass: HomeAssistant, simulator: AiohttpClientMocker) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    new_host = "192.0.2.99"
    simulator.get(f"http://{new_host}/meterid.json", json=METER_ID)
    simulator.get(f"http://{new_host}/wifiinfo.json", json=WIFI_INFO)

    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: new_host}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == new_host


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    other = "192.0.2.50"
    simulator.get(f"http://{other}/meterid.json", json=METER_ID)
    simulator.get(
        f"http://{other}/wifiinfo.json", json={"macAddress": "11:22:33:44:55:66"}
    )

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: other}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_HOST] == HOST


async def test_options_flow(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "phases": "3",
            "voltage": 240,
            "send_interval": 10,
            "zero_default_current": False,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["voltage"] == 240
    # The entry reloaded with the new settings.
    assert entry.runtime_data.controller.voltage == 240
    assert entry.runtime_data.controller.model.phases == 3


async def _start_subentry(
    hass: HomeAssistant, entry_id: str, kind: str
) -> dict[str, Any]:
    return await hass.config_entries.subentries.async_init(
        (entry_id, kind), context={"source": SOURCE_USER}
    )


async def test_appliance_subentry_single_phase(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry(phases="1")
    entry.add_to_hass(hass)

    result = await _start_subentry(hass, entry.entry_id, "appliance")
    assert result["type"] is FlowResultType.FORM
    # A single-phase house does not ask for the phase.
    assert "phase" not in {str(key) for key in result["data_schema"].schema}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Kettle", "power": 2000}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (created,) = entry.subentries.values()
    assert created.title == "Kettle"
    assert created.subentry_type == "appliance"
    assert created.data == {"power": 2000, "profile": "steady", "phase": "l1"}


async def test_solar_subentry_three_phase_and_reconfigure(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry(phases="3")
    entry.add_to_hass(hass)

    result = await _start_subentry(hass, entry.entry_id, "solar")
    assert "phase" in {str(key) for key in result["data_schema"].schema}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Roof", "peak_power": 4000, "mode": "sun", "phase": "l2"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (created,) = entry.subentries.values()
    # Tilt and orientation default to a south-facing roof.
    assert created.data == {
        "peak_power": 4000,
        "mode": "sun",
        "phase": "l2",
        "tilt": 35,
        "orientation": 180,
    }

    result = await entry.start_subentry_reconfigure_flow(hass, created.subentry_id)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "name": "Garage",
            "peak_power": 2500,
            "mode": "manual",
            "phase": "all",
            "tilt": 15,
            "orientation": 90,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    (changed,) = entry.subentries.values()
    assert changed.title == "Garage"
    assert changed.data == {
        "peak_power": 2500,
        "mode": "manual",
        "phase": "all",
        "tilt": 15,
        "orientation": 90,
    }


async def test_battery_subentry_rejects_duplicate_sensor(
    hass: HomeAssistant, simulator: AiohttpClientMocker
) -> None:
    entry = make_entry(
        subentries=[
            subentry(
                "battery",
                "Battery",
                unique_id="sensor.battery_power",
                entity_id="sensor.battery_power",
                sign="charging",
                phase="l1",
            )
        ]
    )
    entry.add_to_hass(hass)

    result = await _start_subentry(hass, entry.entry_id, "battery")
    user_input = {
        "name": "Again",
        "entity_id": "sensor.battery_power",
        "sign": "discharging",
    }
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "already_configured"}

    user_input["entity_id"] = "sensor.other_battery"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(entry.subentries) == 2
