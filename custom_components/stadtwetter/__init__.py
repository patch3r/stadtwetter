"""Stadtwetter: hyperlocal weather from Open-Meteo, DWD (Bright Sky) and public Netatmo stations."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import Api
from .const import CONF_DWD, CONF_MODEL, MODEL_AUTO, THRESHOLD_DEFAULTS, model_chain
from .coordinator import (
    ForecastSource,
    MeasurementSource,
    NetatmoSource,
    RadarSource,
    Source,
)
from .core.conditions import Thresholds

PLATFORMS = [Platform.SENSOR, Platform.WEATHER]


@dataclass
class Runtime:
    """Everything the entities of one config entry share."""

    forecast: ForecastSource
    thresholds: Thresholds
    options: dict[str, Any] = field(default_factory=dict)
    measurement: MeasurementSource | None = None
    radar: RadarSource | None = None
    netatmo: NetatmoSource | None = None

    @property
    def sources(self) -> tuple[Source, ...]:
        """All active sources."""
        optional = (self.measurement, self.radar, self.netatmo)
        return (self.forecast, *(s for s in optional if s is not None))

    def rain_series(self) -> tuple[list[tuple[int, float]], int, str] | None:
        """Precipitation ahead as (values in mm/h, step in seconds, source).

        Radar where available and fresh, otherwise the 15-minute model values.
        """
        if self.radar is not None and self.radar.data is not None:
            return self.radar.data.data, 300, "dwd_radar"
        if self.forecast.data is not None and self.forecast.data.data.nowcast:
            return self.forecast.data.data.nowcast, 900, "open_meteo"
        return None


type StadtwetterConfigEntry = ConfigEntry[Runtime]


def thresholds_from(options: dict[str, Any]) -> Thresholds:
    """Build the thresholds from the entry options."""
    values = {k: options.get(k, v) for k, v in THRESHOLD_DEFAULTS.items()}
    values["rain_hours"] = int(values["rain_hours"])
    return Thresholds(**values)


async def async_setup_entry(hass: HomeAssistant, entry: StadtwetterConfigEntry) -> bool:
    """Set up Stadtwetter from a config entry."""
    latitude, longitude = entry.data[CONF_LATITUDE], entry.data[CONF_LONGITUDE]
    dwd = entry.data.get(CONF_DWD, False)
    api = Api(async_get_clientsession(hass), latitude, longitude)
    thresholds = thresholds_from(dict(entry.options))
    models = model_chain(entry.options.get(CONF_MODEL, MODEL_AUTO), dwd)

    runtime = Runtime(
        ForecastSource(hass, entry, api, latitude, longitude, models, dwd, thresholds),
        thresholds,
        dict(entry.options),
    )
    if dwd:
        runtime.measurement = MeasurementSource(hass, entry, api)
        runtime.radar = RadarSource(hass, entry, api)
    if "token" in entry.data:
        try:
            implementation = (
                await config_entry_oauth2_flow.async_get_config_entry_implementation(hass, entry)
            )
        except config_entry_oauth2_flow.ImplementationUnavailableError as err:
            raise ConfigEntryNotReady("Netatmo application credentials are missing") from err
        runtime.netatmo = NetatmoSource(
            hass,
            entry,
            config_entry_oauth2_flow.OAuth2Session(hass, entry, implementation),
            latitude,
            longitude,
        )
        await runtime.netatmo.async_load()

    await asyncio.gather(*(s.async_config_entry_first_refresh() for s in runtime.sources))
    if runtime.forecast.data is None:
        raise ConfigEntryNotReady("No forecast available (Open-Meteo unreachable)")

    entry.runtime_data = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: StadtwetterConfigEntry) -> None:
    # Reload only when options changed; a refreshed Netatmo token updates the entry as well.
    if dict(entry.options) != entry.runtime_data.options:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: StadtwetterConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: StadtwetterConfigEntry) -> None:
    """Delete the stored Netatmo station statistics together with the entry."""
    await Store(hass, 1, f"stadtwetter.{entry.entry_id}.stations").async_remove()
