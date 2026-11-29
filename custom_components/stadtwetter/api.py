"""Requests to Open-Meteo and Bright Sky (neither needs an API key)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import aiohttp

from .core.sources import OPEN_METEO_HOURLY

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
BRIGHT_SKY_URL = "https://api.brightsky.dev"
TIMEOUT = aiohttp.ClientTimeout(total=20)
HEADERS = {"Accept-Encoding": "gzip, deflate"}  # the Bright Sky radar requires compression


class Api:
    """Requests for one location. Coordinates are rounded to about 1 km before sending."""

    def __init__(self, session: aiohttp.ClientSession, latitude: float, longitude: float) -> None:
        self._session = session
        self._lat = round(latitude, 2)
        self._lon = round(longitude, 2)

    async def _json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        async with self._session.get(
            url, params=params, timeout=TIMEOUT, headers=HEADERS
        ) as response:
            response.raise_for_status()
            return await response.json()

    async def forecast(self, models: list[str]) -> dict[str, Any]:
        """16 days hourly plus 2.5 hours of 15-minute precipitation."""
        return await self._json(
            OPEN_METEO_URL,
            {
                "latitude": self._lat,
                "longitude": self._lon,
                "hourly": OPEN_METEO_HOURLY,
                "minutely_15": "precipitation",
                "forecast_minutely_15": 10,
                "models": ",".join(models),
                "forecast_days": 16,
                "timeformat": "unixtime",
            },
        )

    async def measurement(self, max_distance_m: int) -> dict[str, Any]:
        """Current weather of the nearest DWD station (HTTP 404 if none is in range)."""
        return await self._json(
            f"{BRIGHT_SKY_URL}/current_weather",
            {"lat": self._lat, "lon": self._lon, "max_dist": max_distance_m},
        )

    async def radar(self, now: datetime) -> dict[str, Any]:
        """DWD radar nowcast for the 1 km cell of the location, next two hours."""
        return await self._json(
            f"{BRIGHT_SKY_URL}/radar",
            {
                "lat": self._lat,
                "lon": self._lon,
                "distance": 0,
                "format": "plain",
                "date": (now - timedelta(minutes=5)).isoformat(timespec="minutes"),
                "last_date": (now + timedelta(hours=2)).isoformat(timespec="minutes"),
            },
        )

    async def mosmix(self, today: date) -> dict[str, Any]:
        """DWD MOSMIX station forecast, used as a fallback."""
        return await self._json(
            f"{BRIGHT_SKY_URL}/weather",
            {
                "lat": self._lat,
                "lon": self._lon,
                "date": today.isoformat(),
                "last_date": (today + timedelta(days=10)).isoformat(),
            },
        )
