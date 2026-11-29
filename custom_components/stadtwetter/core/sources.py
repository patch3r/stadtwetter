"""Turn Open-Meteo and Bright Sky responses into one common hourly format.

An hour is a dict with the keys:
time (unix seconds, start of the hour), model, code (WMO weather code),
temperature (°C), humidity (%), precip (mm), precip_prob (%), clouds (%),
sunshine_s (seconds of sunshine), wind, gusts (km/h), bearing (°), uv, is_day.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

OPEN_METEO_FIELDS = {
    "code": "weather_code",
    "temperature": "temperature_2m",
    "humidity": "relative_humidity_2m",
    "precip": "precipitation",
    "precip_prob": "precipitation_probability",
    "clouds": "cloud_cover",
    "sunshine_s": "sunshine_duration",
    "wind": "wind_speed_10m",
    "gusts": "wind_gusts_10m",
    "bearing": "wind_direction_10m",
    "uv": "uv_index",
    "is_day": "is_day",
}
OPEN_METEO_HOURLY = ",".join(OPEN_METEO_FIELDS.values())


def _series(block: dict[str, list], field: str, model: str, single: bool) -> list | None:
    """Open-Meteo suffixes keys with the model id only when several models are requested."""
    values = block.get(f"{field}_{model}")
    if values is None and single:
        values = block.get(field)
    return values


def _value(block: dict[str, list], field: str, model: str, single: bool, i: int) -> Any:
    values = _series(block, field, model, single)
    if values is None or i >= len(values):
        return None
    return values[i]


def open_meteo_hours(response: dict[str, Any], models: list[str]) -> list[dict[str, Any]]:
    """Hourly values; per hour the first model that has a weather code and temperature.

    If the chosen model lacks a single field (for example precipitation
    probability), the next model fills in just that field.
    """
    block = response["hourly"]
    single = len(models) == 1
    hours: list[dict[str, Any]] = []
    for i, time in enumerate(block["time"]):
        model = next(
            (
                m
                for m in models
                if _value(block, "weather_code", m, single, i) is not None
                and _value(block, "temperature_2m", m, single, i) is not None
            ),
            None,
        )
        if model is None:
            continue
        hour: dict[str, Any] = {"time": int(time), "model": model}
        for name, field in OPEN_METEO_FIELDS.items():
            value = _value(block, field, model, single, i)
            if value is None:
                value = next(
                    (
                        v
                        for m in models
                        if (v := _value(block, field, m, single, i)) is not None
                    ),
                    None,
                )
            hour[name] = value
        hour["code"] = int(hour["code"])
        hour["is_day"] = None if hour["is_day"] is None else bool(hour["is_day"])
        hours.append(hour)
    return hours


def open_meteo_nowcast(response: dict[str, Any], models: list[str]) -> list[tuple[int, float]]:
    """15-minute precipitation → (time, mm/h). Used where no rain radar is available."""
    block = response.get("minutely_15") or {}
    single = len(models) == 1
    values: list[tuple[int, float]] = []
    for i, time in enumerate(block.get("time", [])):
        amount = next(
            (
                v
                for m in models
                if (v := _value(block, "precipitation", m, single, i)) is not None
            ),
            None,
        )
        if amount is not None:
            values.append((int(time), round(amount * 4, 2)))
    return values


def _time(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp())


# Bright Sky / DWD condition → closest WMO code, so the same daily rule applies.
_DWD_CODE = {"thunderstorm": 95, "hail": 96, "fog": 45, "snow": 73, "sleet": 66, "rain": 61}


def _code_from_dwd(condition: str | None, clouds: float | None) -> int:
    if condition in _DWD_CODE:
        return _DWD_CODE[condition]
    if clouds is None:
        return 3
    if clouds < 20:
        return 0
    if clouds < 50:
        return 1
    if clouds < 85:
        return 2
    return 3


def mosmix_hours(response: dict[str, Any]) -> list[dict[str, Any]]:
    """DWD MOSMIX station forecast via Bright Sky (fallback, about 10 days)."""
    hours = []
    for w in response.get("weather", []):
        if w.get("temperature") is None:
            continue
        sunshine_min = w.get("sunshine")
        icon = w.get("icon") or ""
        hours.append(
            {
                "time": _time(w["timestamp"]),
                "model": "dwd_mosmix",
                "code": _code_from_dwd(w.get("condition"), w.get("cloud_cover")),
                "temperature": w.get("temperature"),
                "humidity": w.get("relative_humidity"),
                "precip": w.get("precipitation"),
                "precip_prob": w.get("precipitation_probability"),
                "clouds": w.get("cloud_cover"),
                "sunshine_s": None if sunshine_min is None else sunshine_min * 60,
                "wind": w.get("wind_speed"),
                "gusts": w.get("wind_gust_speed"),
                "bearing": w.get("wind_direction"),
                "uv": None,
                "is_day": None if not icon else not icon.endswith("-night"),
            }
        )
    return hours


def _first(w: dict[str, Any], *keys: str) -> Any:
    return next((w[k] for k in keys if w.get(k) is not None), None)


def bright_sky_current(response: dict[str, Any]) -> dict[str, Any]:
    """Measurements of the nearest DWD station (Bright Sky current_weather)."""
    w = response["weather"]
    sources = {s["id"]: s for s in response.get("sources", [])}
    station = sources.get(w.get("source_id"), {})
    visibility = w.get("visibility")
    return {
        "time": _time(w["timestamp"]),
        "temperature": w.get("temperature"),
        "humidity": w.get("relative_humidity"),
        "dew_point": w.get("dew_point"),
        "pressure": w.get("pressure_msl"),
        "wind": _first(w, "wind_speed_10", "wind_speed_30", "wind_speed_60"),
        "gusts": _first(w, "wind_gust_speed_10", "wind_gust_speed_30", "wind_gust_speed_60"),
        "bearing": _first(w, "wind_direction_10", "wind_direction_30", "wind_direction_60"),
        "clouds": w.get("cloud_cover"),
        "visibility_km": None if visibility is None else round(visibility / 1000, 1),
        "sunshine_30_min": w.get("sunshine_30"),
        "precip_60_mm": w.get("precipitation_60"),
        "dwd_condition": w.get("condition"),
        "station": station.get("station_name"),
        "distance_m": station.get("distance"),
    }


def nearest_station_distance(response: dict[str, Any]) -> float | None:
    """Distance in metres of the station a current_weather response came from."""
    return bright_sky_current(response)["distance_m"]


def bright_sky_radar(response: dict[str, Any]) -> list[tuple[int, float]]:
    """Radar (format=plain, distance=0): 0.01 mm per 5 min → (time, mm/h)."""
    values = []
    for entry in response.get("radar", []):
        grid = entry.get("precipitation_5") or [[None]]
        raw = grid[0][0] if grid and grid[0] else None
        if raw is None:
            continue
        values.append((_time(entry["timestamp"]), round(raw * 0.01 * 12, 2)))
    return sorted(values)
