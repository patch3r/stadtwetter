"""Config flow: location, optional sensors, optional Netatmo sign-in."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow, selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import Api
from .const import (
    CONF_DWD,
    CONF_HUMIDITY_ENTITY,
    CONF_MODEL,
    CONF_NETATMO,
    CONF_TEMPERATURE_ENTITY,
    DOMAIN,
    DWD_MAX_DISTANCE_M,
    MODEL_AUTO,
    MODELS,
    NETATMO_SCOPE,
    THRESHOLD_DEFAULTS,
    THRESHOLD_LIMITS,
)

_LOGGER = logging.getLogger(__name__)


def _entity(device_class: str) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class=device_class)
    )


def _number(minimum: float, maximum: float, step: float | str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX
        )
    )


def _sensor_fields(temperature: str | None, humidity: str | None) -> dict:
    return {
        vol.Optional(
            CONF_TEMPERATURE_ENTITY, description={"suggested_value": temperature}
        ): _entity("temperature"),
        vol.Optional(
            CONF_HUMIDITY_ENTITY, description={"suggested_value": humidity}
        ): _entity("humidity"),
    }


class StadtwetterConfigFlow(config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN):
    """Ask for the location, then optionally sign in to Netatmo with your own app."""

    DOMAIN = DOMAIN
    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        super().__init__()
        self._input: dict[str, Any] = {}
        self._dwd = False

    @property
    def logger(self) -> logging.Logger:
        """Return the logger."""
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        """Request read access to weather station data only."""
        return {"scope": NETATMO_SCOPE}

    async def _dwd_station_nearby(self, latitude: float, longitude: float) -> bool:
        """Bright Sky answers 404 when no DWD station is within range."""
        api = Api(async_get_clientsession(self.hass), latitude, longitude)
        try:
            await api.measurement(DWD_MAX_DISTANCE_M)
        except aiohttp.ClientResponseError as err:
            if err.status == 404:
                return False
            raise
        return True

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the first step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            latitude, longitude = user_input[CONF_LATITUDE], user_input[CONF_LONGITUDE]
            await self.async_set_unique_id(f"{latitude:.2f}_{longitude:.2f}")
            self._abort_if_unique_id_configured()
            try:
                self._dwd = await self._dwd_station_nearby(latitude, longitude)
            except (aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                self._input = user_input
                if user_input.get(CONF_NETATMO):
                    return await self.async_step_pick_implementation()
                return self._create({})

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default="Stadtwetter"): str,
                vol.Required(CONF_LATITUDE, default=self.hass.config.latitude): _number(
                    -90, 90, "any"
                ),
                vol.Required(CONF_LONGITUDE, default=self.hass.config.longitude): _number(
                    -180, 180, "any"
                ),
                vol.Required(CONF_NETATMO, default=False): bool,
                **_sensor_fields(None, None),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create the entry (or update it on re-authentication) after the Netatmo sign-in."""
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)
        return self._create(data)

    def _create(self, auth: dict[str, Any]) -> ConfigFlowResult:
        i = self._input
        options = {
            k: i[k] for k in (CONF_TEMPERATURE_ENTITY, CONF_HUMIDITY_ENTITY) if i.get(k)
        }
        return self.async_create_entry(
            title=i[CONF_NAME],
            data={
                CONF_NAME: i[CONF_NAME],
                CONF_LATITUDE: i[CONF_LATITUDE],
                CONF_LONGITUDE: i[CONF_LONGITUDE],
                CONF_DWD: self._dwd,
                **auth,
            },
            options=options,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Netatmo access was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the re-authentication."""
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_pick_implementation()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return StadtwetterOptionsFlow()


class StadtwetterOptionsFlow(OptionsFlow):
    """Sensors, weather model and thresholds."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        o = self.config_entry.options
        schema = vol.Schema(
            {
                **_sensor_fields(o.get(CONF_TEMPERATURE_ENTITY), o.get(CONF_HUMIDITY_ENTITY)),
                vol.Required(
                    CONF_MODEL, default=o.get(CONF_MODEL, MODEL_AUTO)
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=MODELS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key="model",
                    )
                ),
                **{
                    vol.Required(k, default=o.get(k, THRESHOLD_DEFAULTS[k])): _number(
                        *THRESHOLD_LIMITS[k]
                    )
                    for k in THRESHOLD_DEFAULTS
                },
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
