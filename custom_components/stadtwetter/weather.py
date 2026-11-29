"""Weather entity: now, hourly (7 days), day/night periods and daily (about 15 days)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.components.weather import Forecast, WeatherEntity, WeatherEntityFeature
from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from . import StadtwetterConfigEntry
from .const import CONF_HUMIDITY_ENTITY, CONF_TEMPERATURE_ENTITY, HOURLY_FORECAST_HOURS
from .core import conditions
from .entity import StadtwetterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: StadtwetterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the weather entity."""
    async_add_entities([StadtwetterWeather(entry)])


def _iso(time: float | None, tz: ZoneInfo) -> str | None:
    return None if time is None else datetime.fromtimestamp(time, tz).isoformat()


def _first(*values: Any) -> Any:
    return next((v for v in values if v is not None), None)


class StadtwetterWeather(StadtwetterEntity, WeatherEntity):
    """The weather at the configured location."""

    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS
    _attr_native_wind_speed_unit = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_visibility_unit = UnitOfLength.KILOMETERS
    _attr_supported_features = (
        WeatherEntityFeature.FORECAST_DAILY
        | WeatherEntityFeature.FORECAST_HOURLY
        | WeatherEntityFeature.FORECAST_TWICE_DAILY
    )

    def __init__(self, entry: StadtwetterConfigEntry) -> None:
        """Initialize the weather entity."""
        super().__init__(entry, "weather")

    async def async_added_to_hass(self) -> None:
        """Subscribe to the forecast and to the optional sensors."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._entry.runtime_data.forecast.async_add_listener(self._handle_forecast)
        )
        options = self._entry.options
        sensors = [
            e for e in (options.get(CONF_TEMPERATURE_ENTITY), options.get(CONF_HUMIDITY_ENTITY)) if e
        ]
        if sensors:
            self.async_on_remove(
                async_track_state_change_event(self.hass, sensors, self._handle_sensor)
            )

    @callback
    def _handle_forecast(self) -> None:
        self.hass.async_create_task(self.async_update_listeners(None))

    @callback
    def _handle_sensor(self, _event: Event[EventStateChangedData]) -> None:
        self._handle_update()

    def _sensor(self, key: str) -> float | None:
        entity_id = self._entry.options.get(key)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    @callback
    def _compute(self) -> None:
        rt = self._entry.runtime_data
        now = dt_util.utcnow().timestamp()
        today = dt_util.now().date()
        measurement: dict[str, Any] = (
            rt.measurement.data.data if rt.measurement and rt.measurement.data else {}
        )
        forecast = rt.forecast.data.data if rt.forecast.data else None

        hour: dict[str, Any] = {}
        if forecast:
            hour = next((h for h in forecast.hours if h["time"] <= now < h["time"] + 3600), {})

        # Temperature and humidity: Netatmo median → own sensor → DWD station → model.
        median = (rt.netatmo.data.data["median"] if rt.netatmo and rt.netatmo.data else None) or {}
        temperature, source = median.get("temperature"), "netatmo_median"
        if temperature is None:
            temperature, source = self._sensor(CONF_TEMPERATURE_ENTITY), "sensor"
        if temperature is None:
            temperature, source = measurement.get("temperature"), "dwd_station"
        if temperature is None:
            temperature, source = hour.get("temperature"), "model"
        humidity = _first(
            median.get("humidity"),
            self._sensor(CONF_HUMIDITY_ENTITY),
            measurement.get("humidity"),
            hour.get("humidity"),
        )

        dew_point = measurement.get("dew_point")
        if source != "dwd_station" and temperature is not None and humidity is not None:
            dew_point = conditions.dew_point(temperature, humidity)

        sun = forecast.sun_times.get(today) if forecast else None
        is_day = sun[0] <= now < sun[1] if sun else bool(hour.get("is_day", True))
        series = rt.rain_series()
        rain = conditions.nowcast(series[0], now, rt.thresholds, series[1]) if series else None

        self._attr_condition = conditions.current_condition(
            rain_mm_h=rain["now_mm_h"] if rain else None,
            measurement=measurement,
            temperature=temperature,
            is_day=is_day,
            model_condition=hour.get("condition"),
            thr=rt.thresholds,
        )
        self._attr_native_temperature = temperature
        self._attr_humidity = None if humidity is None else round(humidity)
        self._attr_native_dew_point = None if dew_point is None else round(dew_point, 1)
        self._attr_native_pressure = measurement.get("pressure")
        self._attr_native_wind_speed = _first(measurement.get("wind"), hour.get("wind"))
        self._attr_native_wind_gust_speed = _first(measurement.get("gusts"), hour.get("gusts"))
        self._attr_wind_bearing = _first(measurement.get("bearing"), hour.get("bearing"))
        self._attr_cloud_coverage = _first(measurement.get("clouds"), hour.get("clouds"))
        self._attr_native_visibility = measurement.get("visibility_km")
        self._attr_uv_index = hour.get("uv")
        attributes: dict[str, Any] = {
            "temperature_source": source,
            "forecast_source": rt.forecast.data.source if rt.forecast.data else None,
            "forecast_model": hour.get("model"),
        }
        if measurement:
            attributes["station"] = measurement.get("station")
        if median:
            attributes |= {
                "netatmo_stations": median["count"],
                "netatmo_radius_m": median["radius_m"],
                "netatmo_range": list(median["range"]),
            }
        self._attr_extra_state_attributes = attributes

    async def async_forecast_daily(self) -> list[Forecast] | None:
        """Daily forecast; extra keys are passed through to frontends unchanged."""
        result = self._entry.runtime_data.forecast.data
        if result is None:
            return None
        tz = ZoneInfo(self.hass.config.time_zone)
        return [
            {
                "datetime": _iso(d["start"], tz),
                "condition": d["condition"],
                "native_temperature": d["temp_max"],
                "native_templow": d["temp_min"],
                "native_precipitation": d["precip"],
                "precipitation_probability": d["precip_prob"],
                "native_wind_speed": d["wind"],
                "native_wind_gust_speed": d["gusts"],
                "wind_bearing": d["bearing"],
                "uv_index": d["uv"],
                "humidity": d["humidity"],
                "cloud_coverage": d["clouds"],
                "sunshine_hours": d["sunshine_hours"],
                "rain_start": _iso(d["rain_start"], tz),
                "rain_end": _iso(d["rain_end"], tz),
                "confidence": d["confidence"],
                "model": d["model"],
            }
            for d in result.data.days
        ]

    async def async_forecast_twice_daily(self) -> list[Forecast] | None:
        """Day and night periods: daytime from sunrise, night from sunset.

        The temperature of a day period is its high, that of a night its low.
        """
        result = self._entry.runtime_data.forecast.data
        if result is None:
            return None
        tz = ZoneInfo(self.hass.config.time_zone)
        return [
            {
                "datetime": _iso(p["start"], tz),
                "is_daytime": p["is_daytime"],
                "condition": p["condition"],
                "native_temperature": p["temp_max"] if p["is_daytime"] else p["temp_min"],
                "native_templow": p["temp_min"],
                "native_precipitation": p["precip"],
                "precipitation_probability": p["precip_prob"],
                "native_wind_speed": p["wind"],
                "native_wind_gust_speed": p["gusts"],
                "wind_bearing": p["bearing"],
                "uv_index": p["uv"],
                "humidity": p["humidity"],
                "cloud_coverage": p["clouds"],
                "end": _iso(p["end"], tz),
                "sunshine_hours": p["sunshine_hours"],
                "rain_start": _iso(p["rain_start"], tz),
                "rain_end": _iso(p["rain_end"], tz),
                "confidence": p["confidence"],
                "model": p["model"],
            }
            for p in result.data.periods
        ]

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        """Hourly forecast for the next seven days."""
        result = self._entry.runtime_data.forecast.data
        if result is None:
            return None
        tz = ZoneInfo(self.hass.config.time_zone)
        start = dt_util.utcnow().timestamp() - 3600
        hours = [h for h in result.data.hours if h["time"] > start][:HOURLY_FORECAST_HOURS]
        return [
            {
                "datetime": _iso(h["time"], tz),
                "condition": h["condition"],
                "native_temperature": h["temperature"],
                "native_precipitation": h["precip"],
                "precipitation_probability": h["precip_prob"],
                "native_wind_speed": h["wind"],
                "native_wind_gust_speed": h["gusts"],
                "wind_bearing": h["bearing"],
                "humidity": h["humidity"],
                "cloud_coverage": h["clouds"],
                "uv_index": h["uv"],
                "sunshine_minutes": None
                if h["sunshine_s"] is None
                else round(h["sunshine_s"] / 60),
            }
            for h in hours
        ]
