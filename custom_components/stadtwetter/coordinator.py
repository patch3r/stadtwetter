"""Data sources, each with its own interval and its own failure handling."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, OAuth2TokenRequestReauthError
from homeassistant.helpers.config_entry_oauth2_flow import OAuth2Session
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import Api
from .const import (
    DWD_MAX_DISTANCE_M,
    FALLBACK_AFTER,
    INTERVAL_FORECAST,
    INTERVAL_MEASUREMENT,
    INTERVAL_NETATMO,
    INTERVAL_RADAR,
    KEEP_FORECAST,
    KEEP_MEASUREMENT,
    KEEP_NETATMO,
    KEEP_RADAR,
    NETATMO_PUBLICDATA,
)
from .core import conditions, netatmo, sources, station_stats

_LOGGER = logging.getLogger(__name__)

ERRORS = (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, IndexError)


@dataclass(frozen=True)
class Result:
    """Processed data of one source."""

    data: Any
    updated: float  # unix time of the successful request
    source: str
    error: str | None = None  # set while old values are being kept


@dataclass(frozen=True)
class Forecast:
    """Hourly and daily forecast plus the model-based precipitation nowcast."""

    hours: list[dict[str, Any]]
    days: list[dict[str, Any]]
    periods: list[dict[str, Any]]
    sun_times: dict[date, tuple[float, float]]
    nowcast: list[tuple[int, float]]


def _now() -> float:
    return dt_util.utcnow().timestamp()


def _text(err: Exception) -> str:
    return str(err) or type(err).__name__


class Source(DataUpdateCoordinator[Result | None]):
    """A request that keeps its last values for a while instead of failing right away."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        name: str,
        interval: timedelta,
        keep: timedelta,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Stadtwetter {name}",
            update_interval=interval,
        )
        self.keep = keep

    async def _fetch(self) -> tuple[Any, str]:
        raise NotImplementedError

    async def _async_update_data(self) -> Result | None:
        try:
            data, source = await self._fetch()
        except ERRORS as err:
            _LOGGER.warning("%s: request failed: %s", self.name, _text(err))
            return await self._on_error(err)
        return Result(data, _now(), source)

    async def _on_error(self, err: Exception) -> Result | None:
        return self._keep_old(err, self.keep)

    def _keep_old(self, err: Exception, duration: timedelta) -> Result | None:
        old = self.data
        if old is not None and _now() - old.updated <= duration.total_seconds():
            return replace(old, error=_text(err))
        return None


class ForecastSource(Source):
    """Open-Meteo forecast; where DWD is available, MOSMIX takes over on long outages."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: Api,
        latitude: float,
        longitude: float,
        models: list[str],
        mosmix_fallback: bool,
        thresholds: conditions.Thresholds,
    ) -> None:
        super().__init__(hass, entry, "forecast", INTERVAL_FORECAST, KEEP_FORECAST)
        self._api = api
        self._latitude = latitude
        self._longitude = longitude
        self._models = models
        self._mosmix_fallback = mosmix_fallback
        self.thresholds = thresholds

    async def _fetch(self) -> tuple[Forecast, str]:
        response = await self._api.forecast(self._models)
        hours = sources.open_meteo_hours(response, self._models)
        if not hours:
            raise ValueError("Open-Meteo returned no hours")
        return self._process(hours, sources.open_meteo_nowcast(response, self._models)), "open_meteo"

    async def _on_error(self, err: Exception) -> Result | None:
        kept = self._keep_old(err, FALLBACK_AFTER)
        if kept is not None or not self._mosmix_fallback:
            return kept or self._keep_old(err, self.keep)
        try:
            hours = sources.mosmix_hours(await self._api.mosmix(dt_util.now().date()))
        except ERRORS as err2:
            _LOGGER.warning("%s: MOSMIX fallback failed: %s", self.name, _text(err2))
        else:
            if hours:
                return Result(self._process(hours, []), _now(), "dwd_mosmix", _text(err))
        return self._keep_old(err, self.keep)

    def _process(self, hours: list[dict[str, Any]], nowcast: list[tuple[int, float]]) -> Forecast:
        time_zone = self.hass.config.time_zone
        tz = ZoneInfo(time_zone)
        today = dt_util.now().date()
        first = min(datetime.fromtimestamp(hours[0]["time"], tz).date(), today)
        count = (datetime.fromtimestamp(hours[-1]["time"], tz).date() - first).days + 1
        sun_times = conditions.sun_times(
            self._latitude, self._longitude, self.hass.config.elevation, time_zone, first, count
        )
        processed = []
        for hour in hours:
            day = datetime.fromtimestamp(hour["time"], tz).date()
            processed.append(
                {**hour, "condition": conditions.hour_condition(hour, sun_times.get(day))}
            )
        days = conditions.days(processed, sun_times, time_zone, today, self.thresholds)
        periods = conditions.periods(processed, sun_times, _now(), today, self.thresholds)
        return Forecast(processed, days, periods, sun_times, nowcast)


class MeasurementSource(Source):
    """Measurements of the nearest DWD station via Bright Sky."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: Api) -> None:
        super().__init__(hass, entry, "measurement", INTERVAL_MEASUREMENT, KEEP_MEASUREMENT)
        self._api = api

    async def _fetch(self) -> tuple[dict[str, Any], str]:
        response = await self._api.measurement(DWD_MAX_DISTANCE_M)
        return sources.bright_sky_current(response), "dwd_station"


class RadarSource(Source):
    """DWD rain radar via Bright Sky: 5-minute steps, two hours ahead."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: Api) -> None:
        super().__init__(hass, entry, "radar", INTERVAL_RADAR, KEEP_RADAR)
        self._api = api

    async def _fetch(self) -> tuple[list[tuple[int, float]], str]:
        values = sources.bright_sky_radar(await self._api.radar(dt_util.utcnow()))
        if not values:
            raise ValueError("radar returned no values")
        return values, "dwd_radar"


class NetatmoSource(Source):
    """Public Netatmo stations around the location; median within 500 m or 1 km."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: OAuth2Session,
        latitude: float,
        longitude: float,
    ) -> None:
        super().__init__(hass, entry, "Netatmo", INTERVAL_NETATMO, KEEP_NETATMO)
        self._session = session
        self._latitude = latitude
        self._longitude = longitude
        # The per-station statistics survive restarts.
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"stadtwetter.{entry.entry_id}.stations"
        )
        self.stats: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        """Load the stored per-station statistics."""
        self.stats = (await self._store.async_load()) or {}

    def _is_day(self) -> bool:
        from astral import Observer  # noqa: PLC0415
        from astral.sun import elevation  # noqa: PLC0415

        observer = Observer(latitude=self._latitude, longitude=self._longitude)
        return elevation(observer, dt_util.utcnow()) > 0

    async def _fetch(self) -> tuple[dict[str, Any], str]:
        try:
            response = await self._session.async_request(
                "get",
                NETATMO_PUBLICDATA,
                params={
                    **netatmo.bounding_box(self._latitude, self._longitude),
                    "filter": "false",
                },
            )
        except OAuth2TokenRequestReauthError as err:
            raise ConfigEntryAuthFailed("Netatmo sign-in has expired") from err
        if response.status in (401, 403):
            raise ConfigEntryAuthFailed("Netatmo rejected the access token")
        response.raise_for_status()
        found = netatmo.stations(
            await response.json(), self._latitude, self._longitude, _now()
        )
        median = netatmo.neighbourhood(found)
        if median and station_stats.update(
            self.stats, median["selected"], median["temperature"], self._is_day()
        ):
            self._store.async_delay_save(lambda: self.stats, 600)
        return {"median": median, "found": len(found)}, "netatmo"
