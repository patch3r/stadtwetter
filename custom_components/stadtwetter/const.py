"""Constants for Stadtwetter."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "stadtwetter"

# Config entry data
CONF_DWD = "dwd"

# Options
CONF_TEMPERATURE_ENTITY = "temperature_entity"
CONF_HUMIDITY_ENTITY = "humidity_entity"
CONF_NETATMO = "netatmo"
CONF_MODEL = "model"

MODEL_AUTO = "auto"
MODEL_LONG_RANGE = "ecmwf_ifs025"
# Open-Meteo model ids offered in the options. "auto" picks DWD ICON where a DWD
# station is nearby and Open-Meteo's "best_match" everywhere else.
MODELS = [
    MODEL_AUTO,
    "best_match",
    "icon_seamless",
    "meteoswiss_icon_seamless",
    "geosphere_seamless",
    "meteofrance_seamless",
    "knmi_seamless",
    "metno_seamless",
    "ukmo_seamless",
    "gfs_seamless",
    "ecmwf_ifs025",
]
# These already reach 15-16 days; all others get ECMWF appended for the long range.
LONG_RANGE_MODELS = {"best_match", "gfs_seamless", "ecmwf_ifs025"}

# A DWD station this close enables station measurements, rain radar and MOSMIX.
DWD_MAX_DISTANCE_M = 30_000

NETATMO_AUTHORIZE = "https://api.netatmo.com/oauth2/authorize"
NETATMO_TOKEN = "https://api.netatmo.com/oauth2/token"
NETATMO_PUBLICDATA = "https://api.netatmo.com/api/getpublicdata"
NETATMO_SCOPE = "read_station"

# Thresholds for the daily condition rule and the nowcast (keys = Thresholds fields).
THRESHOLD_DEFAULTS: dict[str, float] = {
    "rain_hour_mm": 0.2,
    "rain_hours": 3,
    "heavy_rain_mm": 10.0,
    "sunny_share": 0.6,
    "partly_share": 0.25,
    "raining_mm_h": 0.1,
}
THRESHOLD_LIMITS: dict[str, tuple[float, float, float]] = {
    "rain_hour_mm": (0.05, 5, 0.05),
    "rain_hours": (1, 12, 1),
    "heavy_rain_mm": (1, 50, 0.5),
    "sunny_share": (0.1, 1, 0.05),
    "partly_share": (0.05, 1, 0.05),
    "raining_mm_h": (0.01, 5, 0.01),
}

INTERVAL_FORECAST = timedelta(minutes=30)
INTERVAL_MEASUREMENT = timedelta(minutes=10)
INTERVAL_RADAR = timedelta(minutes=5)
INTERVAL_NETATMO = timedelta(minutes=10)

# How long the last good values are kept when a service fails.
KEEP_FORECAST = timedelta(hours=6)
KEEP_MEASUREMENT = timedelta(hours=1)
KEEP_RADAR = timedelta(minutes=15)
KEEP_NETATMO = timedelta(minutes=30)
# If Open-Meteo is down for longer than this, DWD MOSMIX takes over (where available).
FALLBACK_AFTER = timedelta(hours=2)

HOURLY_FORECAST_HOURS = 168

ATTRIBUTION = (
    "Weather data by Open-Meteo.com (CC BY 4.0), Deutscher Wetterdienst via Bright Sky, Netatmo"
)


def model_chain(model: str, dwd: bool) -> list[str]:
    """Open-Meteo models to request, in order of preference."""
    if model == MODEL_AUTO:
        model = "icon_seamless" if dwd else "best_match"
    return [model] if model in LONG_RANGE_MODELS else [model, MODEL_LONG_RANGE]
