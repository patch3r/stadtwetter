"""Shared test helpers.

The fixtures are real responses recorded for the centre of Berlin (DWD station
nearby) and Vienna (no DWD station); the Netatmo data is synthetic.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    """Load a JSON fixture."""
    return json.loads((FIXTURES / name).read_text())


NOW = load("meta.json")["recorded_at"]
NOW_TS = datetime.fromisoformat(NOW).timestamp()
LATITUDE, LONGITUDE = 52.52, 13.40

OPEN_METEO = re.compile(r"^https://api\.open-meteo\.com/v1/forecast")
MEASUREMENT = re.compile(r"^https://api\.brightsky\.dev/current_weather")
RADAR = re.compile(r"^https://api\.brightsky\.dev/radar")
MOSMIX = re.compile(r"^https://api\.brightsky\.dev/weather")
NETATMO = re.compile(r"^https://api\.netatmo\.com/api/getpublicdata")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Allow loading the custom integration."""
    return


@pytest.fixture
async def berlin(hass: HomeAssistant, freezer) -> HomeAssistant:
    """Home Assistant at the recorded place and time."""
    freezer.move_to(NOW)
    await hass.config.async_update(
        latitude=LATITUDE, longitude=LONGITUDE, elevation=40, time_zone="Europe/Berlin"
    )
    return hass


@pytest.fixture
def services(aioclient_mock):
    """All services answer with the recorded data."""
    aioclient_mock.get(OPEN_METEO, json=load("open_meteo_dwd.json"))
    aioclient_mock.get(MEASUREMENT, json=load("brightsky_current.json"))
    aioclient_mock.get(RADAR, json=load("brightsky_radar.json"))
    aioclient_mock.get(MOSMIX, json=load("brightsky_mosmix.json"))
    return aioclient_mock
