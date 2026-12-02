"""Config flow, options flow and subentry flows."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_ENTITY_ID,
    CONF_HOST,
    CONF_NAME,
    UnitOfElectricPotential,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import format_mac
import voluptuous as vol

from .client import (
    SimulatorClient,
    SimulatorConnectionError,
    SimulatorError,
    normalize_host,
)
from .const import (
    CONF_MODE,
    CONF_ORIENTATION,
    CONF_PEAK_POWER,
    CONF_PHASE,
    CONF_PHASES,
    CONF_POWER,
    CONF_PROFILE,
    CONF_SEND_INTERVAL,
    CONF_SIGN,
    CONF_TILT,
    CONF_VOLTAGE,
    CONF_ZERO_DEFAULT_CURRENT,
    DEFAULT_PHASES,
    DEFAULT_SEND_INTERVAL,
    DEFAULT_VOLTAGE,
    DOMAIN,
    MAX_SEND_INTERVAL,
    MIN_SEND_INTERVAL,
    PHASES_SINGLE,
    PHASES_THREE,
    SIGN_CHARGING,
    SIGN_DISCHARGING,
    SOLAR_MODE_MANUAL,
    SOLAR_MODE_SUN,
    SOLAR_MODE_VARIABLE,
    SUBENTRY_APPLIANCE,
    SUBENTRY_BATTERY,
    SUBENTRY_SOLAR,
)
from .model import DEFAULT_ORIENTATION, DEFAULT_TILT, ApplianceProfile, Phase

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PHASES, default=DEFAULT_PHASES): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[PHASES_SINGLE, PHASES_THREE],
                translation_key="phases",
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
        vol.Required(CONF_VOLTAGE, default=DEFAULT_VOLTAGE): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=100,
                max=260,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement=UnitOfElectricPotential.VOLT,
            )
        ),
        vol.Required(
            CONF_SEND_INTERVAL, default=DEFAULT_SEND_INTERVAL
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_SEND_INTERVAL,
                max=MAX_SEND_INTERVAL,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement=UnitOfTime.SECONDS,
            )
        ),
        vol.Required(CONF_ZERO_DEFAULT_CURRENT, default=False): bool,
    }
)

USER_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str}).extend(OPTIONS_SCHEMA.schema)
RECONFIGURE_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str})

DOCS_URL = "https://www.benefactus.nl/downloads/slimmemetersimulator_esp/index.htm"


def _clean_options(user_input: dict[str, Any]) -> dict[str, Any]:
    """Return the options part of a form with plain types."""
    return {
        CONF_PHASES: user_input[CONF_PHASES],
        CONF_VOLTAGE: int(user_input[CONF_VOLTAGE]),
        CONF_SEND_INTERVAL: int(user_input[CONF_SEND_INTERVAL]),
        CONF_ZERO_DEFAULT_CURRENT: user_input[CONF_ZERO_DEFAULT_CURRENT],
    }


class P1HouseSimulatorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a simulator."""

    VERSION = 1

    async def _async_identify(
        self, host: str, errors: dict[str, str]
    ) -> tuple[str, str] | None:
        """Return (MAC address, title) of the simulator, or fill `errors`."""
        client = SimulatorClient(async_get_clientsession(self.hass), host)
        try:
            meter_id = await client.async_get_meter_id()
            wifi = await client.async_get_wifi_info()
        except SimulatorConnectionError:
            errors["base"] = "cannot_connect"
            return None
        except SimulatorError:
            errors["base"] = "invalid_response"
            return None
        mac = wifi.get("macAddress")
        if "deviceID" not in meter_id or not isinstance(mac, str) or not mac:
            errors["base"] = "invalid_response"
            return None
        return format_mac(mac), str(wifi.get("hostName") or meter_id["deviceID"])

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address and the basic set-up."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            if identity := await self._async_identify(host, errors):
                await self.async_set_unique_id(identity[0])
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(
                    title=identity[1],
                    data={CONF_HOST: host},
                    options=_clean_options(user_input),
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
            description_placeholders={"docs_url": DOCS_URL},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address of the simulator."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            if identity := await self._async_identify(host, errors):
                await self.async_set_unique_id(identity[0])
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                # The update listener in __init__ reloads the entry.
                return self.async_update_and_abort(
                    entry, data_updates={CONF_HOST: host}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return P1HouseSimulatorOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the things a user can add to the house."""
        return {
            SUBENTRY_APPLIANCE: ApplianceSubentryFlow,
            SUBENTRY_SOLAR: SolarSubentryFlow,
            SUBENTRY_BATTERY: BatterySubentryFlow,
        }


class P1HouseSimulatorOptionsFlow(OptionsFlow):
    """Change phases, voltage, send interval and the default current option."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            # The update listener in __init__ reloads the entry.
            return self.async_create_entry(data=_clean_options(user_input))
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )


def _power_selector(maximum: int, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=1,
            max=maximum,
            step=1,
            mode=selector.NumberSelectorMode.BOX,
            unit_of_measurement=unit,
        )
    )


def _angle_selector(maximum: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0,
            max=maximum,
            step=1,
            mode=selector.NumberSelectorMode.BOX,
            unit_of_measurement="°",
        )
    )


PHASE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[phase.value for phase in Phase],
        translation_key="phase",
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
)


class _HouseSubentryFlow(ConfigSubentryFlow):
    """Shared behaviour of the subentry flows: one form for add and change."""

    def _fields(self) -> dict[vol.Marker, Any]:
        """Return the form fields, without the phase."""
        raise NotImplementedError

    def _unique_id(self, data: dict[str, Any]) -> str | None:
        return None

    def _schema(self) -> vol.Schema:
        fields = self._fields()
        # A single-phase house has everything on L1, so do not ask.
        if self._get_entry().options.get(CONF_PHASES) == PHASES_THREE:
            fields[vol.Required(CONF_PHASE, default=Phase.L1.value)] = PHASE_SELECTOR
        return vol.Schema(fields)

    def _data(self, user_input: dict[str, Any]) -> dict[str, Any]:
        data = {key: value for key, value in user_input.items() if key != CONF_NAME}
        data.setdefault(CONF_PHASE, Phase.L1.value)
        return data

    def _is_duplicate(self, unique_id: str | None, own_id: str | None) -> bool:
        return unique_id is not None and any(
            subentry.unique_id == unique_id and subentry.subentry_id != own_id
            for subentry in self._get_entry().subentries.values()
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a new item."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = self._data(user_input)
            unique_id = self._unique_id(data)
            if self._is_duplicate(unique_id, None):
                errors["base"] = "already_configured"
            else:
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=data, unique_id=unique_id
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(self._schema(), user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change an existing item."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = self._data(user_input)
            unique_id = self._unique_id(data)
            if self._is_duplicate(unique_id, subentry.subentry_id):
                errors["base"] = "already_configured"
            else:
                # The update listener in __init__ reloads the entry.
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=user_input[CONF_NAME],
                    data=data,
                    unique_id=unique_id,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._schema(),
                user_input or {**subentry.data, CONF_NAME: subentry.title},
            ),
            errors=errors,
        )


class ApplianceSubentryFlow(_HouseSubentryFlow):
    """Add or change a switchable appliance."""

    def _fields(self) -> dict[vol.Marker, Any]:
        return {
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_POWER): _power_selector(25000, UnitOfPower.WATT),
            vol.Required(
                CONF_PROFILE, default=ApplianceProfile.STEADY.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[profile.value for profile in ApplianceProfile],
                    translation_key="appliance_profile",
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }


class SolarSubentryFlow(_HouseSubentryFlow):
    """Add or change a solar array."""

    def _fields(self) -> dict[vol.Marker, Any]:
        return {
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_PEAK_POWER): _power_selector(50000, "Wp"),
            vol.Required(CONF_MODE, default=SOLAR_MODE_SUN): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[SOLAR_MODE_SUN, SOLAR_MODE_VARIABLE, SOLAR_MODE_MANUAL],
                    translation_key="solar_mode",
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Required(CONF_TILT, default=DEFAULT_TILT): _angle_selector(90),
            vol.Required(
                CONF_ORIENTATION, default=DEFAULT_ORIENTATION
            ): _angle_selector(359),
        }


class BatterySubentryFlow(_HouseSubentryFlow):
    """Add or change the feedback of a real battery."""

    def _fields(self) -> dict[vol.Marker, Any]:
        return {
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_ENTITY_ID): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Required(CONF_SIGN, default=SIGN_CHARGING): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[SIGN_CHARGING, SIGN_DISCHARGING],
                    translation_key="battery_sign",
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }

    def _unique_id(self, data: dict[str, Any]) -> str | None:
        return data[CONF_ENTITY_ID]
