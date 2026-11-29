"""Public Netatmo stations (getpublicdata) → median of the neighbourhood."""

from __future__ import annotations

import math
from statistics import median
from typing import Any

# Bounding box around the location for the request (about 2 x 2 km).
MARGIN_LAT = 0.01
RADII_M = (500, 1000)  # tight first, wider if there are too few stations
MIN_STATIONS = 3
MAX_AGE_S = 3600  # older readings are ignored
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def bounding_box(latitude: float, longitude: float) -> dict[str, float]:
    margin_lon = MARGIN_LAT / max(0.1, math.cos(math.radians(latitude)))
    return {
        "lat_ne": round(latitude + MARGIN_LAT, 4),
        "lon_ne": round(longitude + margin_lon, 4),
        "lat_sw": round(latitude - MARGIN_LAT, 4),
        "lon_sw": round(longitude - margin_lon, 4),
    }


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def direction(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Compass direction from the location to a station (to find it on the Netatmo map)."""
    dy = lat2 - lat1
    dx = (lon2 - lon1) * math.cos(math.radians(lat1))
    degrees = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    return COMPASS[round(degrees / 45) % 8]


def _latest(res: dict[str, list]) -> tuple[int, list] | None:
    if not res:
        return None
    time = max(res, key=int)
    return int(time), res[time]


def stations(
    response: dict[str, Any], latitude: float, longitude: float, now: float
) -> list[dict[str, Any]]:
    """Outdoor modules with a fresh temperature, nearest first."""
    result = []
    for station in response.get("body", []):
        try:
            lon, lat = station["place"]["location"][:2]
        except (KeyError, ValueError, TypeError):
            continue
        temperature = humidity = time = None
        for measure in (station.get("measures") or {}).values():
            types = measure.get("type") or []
            if "temperature" not in types:
                continue
            latest = _latest(measure.get("res") or {})
            if latest is None:
                continue
            time, values = latest
            temperature = values[types.index("temperature")]
            if "humidity" in types and types.index("humidity") < len(values):
                humidity = values[types.index("humidity")]
        if temperature is None or time is None or now - time > MAX_AGE_S:
            continue
        result.append(
            {
                "id": station.get("_id"),
                "distance_m": round(distance_m(latitude, longitude, lat, lon)),
                "direction": direction(latitude, longitude, lat, lon),
                "temperature": temperature,
                "humidity": humidity,
                "time": time,
            }
        )
    return sorted(result, key=lambda s: s["distance_m"])


def neighbourhood(found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Median within the tightest radius holding at least three stations, else None."""
    for radius in RADII_M:
        selected = [s for s in found if s["distance_m"] <= radius]
        if len(selected) < MIN_STATIONS:
            continue
        humidities = [s["humidity"] for s in selected if s["humidity"] is not None]
        return {
            "temperature": round(median(s["temperature"] for s in selected), 1),
            "humidity": round(median(humidities)) if len(humidities) >= MIN_STATIONS else None,
            "count": len(selected),
            "radius_m": radius,
            "range": (
                round(min(s["temperature"] for s in selected), 1),
                round(max(s["temperature"] for s in selected), 1),
            ),
            "time": max(s["time"] for s in selected),
            "selected": selected,
        }
    return None
