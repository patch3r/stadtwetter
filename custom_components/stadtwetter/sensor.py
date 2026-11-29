"""Sensors: rain nowcast, data status and Netatmo station statistics."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import StadtwetterConfigEntry
from .core import conditions, station_stats
from .entity import StadtwetterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: StadtwetterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    entities: list[SensorEntity] = [RainNowcastSensor(entry), DataStatusSensor(entry)]
    if entry.runtime_data.netatmo:
        entities.append(NetatmoStationsSensor(entry))
    async_add_entities(entities)


def _iso(time: float | None, tz: ZoneInfo) -> str | None:
    return None if time is None else datetime.fromtimestamp(time, tz).isoformat()


class RainNowcastSensor(StadtwetterEntity, SensorEntity):
    """dry / rain_soon / raining; attribute `values` holds mm/h per step for the next 2 hours."""

    _attr_translation_key = "rain_nowcast"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["dry", "rain_soon", "raining"]

    def __init__(self, entry: StadtwetterConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "rain_nowcast")

    @callback
    def _compute(self) -> None:
        rt = self._entry.runtime_data
        tz = ZoneInfo(self.hass.config.time_zone)
        series = rt.rain_series()
        result = (
            conditions.nowcast(series[0], dt_util.utcnow().timestamp(), rt.thresholds, series[1])
            if series
            else None
        )
        if result is None:
            self._attr_native_value = None
            self._attr_extra_state_attributes = {}
            return
        self._attr_native_value = result["state"]
        self._attr_extra_state_attributes = {
            "starts_in_min": result["starts_in_min"],
            "ends_in_min": result["ends_in_min"],
            "now_mm_h": result["now_mm_h"],
            "max_mm_h": result["max_mm_h"],
            "values": result["values"],
            "start": _iso(result["start"], tz),
            "interval_min": result["interval_min"],
            "source": series[2],
        }


class DataStatusSensor(StadtwetterEntity, SensorEntity):
    """ok / stale (old values kept) / fallback (MOSMIX in use) / failed."""

    _attr_translation_key = "data_status"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "stale", "fallback", "failed"]

    def __init__(self, entry: StadtwetterConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "data_status")

    @callback
    def _compute(self) -> None:
        tz = ZoneInfo(self.hass.config.time_zone)
        rt = self._entry.runtime_data
        results = {"forecast": rt.forecast.data}
        for name in ("measurement", "radar", "netatmo"):
            if (source := getattr(rt, name)) is not None:
                results[name] = source.data
        if any(r is None for r in results.values()):
            state = "failed"
        elif results["forecast"].source == "dwd_mosmix":
            state = "fallback"
        elif any(r.error for r in results.values()):
            state = "stale"
        else:
            state = "ok"
        self._attr_native_value = state
        attributes: dict[str, str | None] = {}
        for name, result in results.items():
            attributes[f"{name}_source"] = result.source if result else None
            attributes[f"{name}_updated"] = _iso(result.updated, tz) if result else None
            attributes[f"{name}_error"] = result.error if result else None
        self._attr_extra_state_attributes = attributes


class NetatmoStationsSensor(StadtwetterEntity, SensorEntity):
    """Number of suspicious Netatmo stations; per-station figures in the `stations` attribute."""

    _attr_translation_key = "netatmo_stations"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: StadtwetterConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "netatmo_stations")

    @property
    def _sources(self):
        return (self._entry.runtime_data.netatmo,)

    @callback
    def _compute(self) -> None:
        source = self._entry.runtime_data.netatmo
        evaluation = station_stats.evaluate(source.stats)
        median = source.data.data["median"] if source.data else None
        self._attr_native_value = sum(1 for e in evaluation if e["verdict"] == "suspicious")
        self._attr_extra_state_attributes = {
            "stations": evaluation,
            "in_median": median["count"] if median else 0,
            "radius_m": median["radius_m"] if median else None,
            "found": source.data.data["found"] if source.data else 0,
        }
