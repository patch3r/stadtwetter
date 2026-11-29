"""The integration inside a Home Assistant test instance."""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.components.application_credentials import (
    ClientCredential,
    async_import_client_credential,
)
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.stadtwetter.const import (
    CONF_DWD,
    CONF_HUMIDITY_ENTITY,
    CONF_TEMPERATURE_ENTITY,
    DOMAIN,
    NETATMO_AUTHORIZE,
    NETATMO_TOKEN,
)

from .conftest import (
    LATITUDE,
    LONGITUDE,
    MEASUREMENT,
    MOSMIX,
    NETATMO,
    NOW_TS,
    OPEN_METEO,
    RADAR,
    load,
)

WEATHER = "weather.stadtwetter"
NOWCAST = "sensor.stadtwetter_rain_nowcast"
STATUS = "sensor.stadtwetter_data_status"
STATIONS = "sensor.stadtwetter_suspicious_netatmo_stations"
CONDITIONS = {"sunny", "clear-night", "partlycloudy", "cloudy", "fog", "rainy", "pouring",
              "snowy", "snowy-rainy", "windy", "windy-variant", "lightning", "lightning-rainy", "hail"}
TOKEN = {
    "access_token": "access",
    "refresh_token": "refresh",
    "type": "Bearer",
    "expires_in": 10800,
    "expires_at": NOW_TS + 10800,
}


def _entry(hass: HomeAssistant, *, dwd: bool = True, options=None, token=False) -> MockConfigEntry:
    data = {CONF_NAME: "Stadtwetter", CONF_LATITUDE: LATITUDE, CONF_LONGITUDE: LONGITUDE, CONF_DWD: dwd}
    if token:
        data |= {"auth_implementation": DOMAIN, "token": TOKEN}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Stadtwetter", unique_id="52.52_13.40", data=data, options=options or {}
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass: HomeAssistant, **kwargs) -> MockConfigEntry:
    entry = _entry(hass, **kwargs)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _forecast(hass: HomeAssistant, kind: str) -> list[dict]:
    response = await hass.services.async_call(
        "weather",
        "get_forecasts",
        {"entity_id": WEATHER, "type": kind},
        blocking=True,
        return_response=True,
    )
    return response[WEATHER]["forecast"]


async def _credentials(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "application_credentials", {})
    await async_import_client_credential(hass, DOMAIN, ClientCredential("client-id", "secret"), DOMAIN)


async def test_setup_with_dwd(berlin, services):
    hass = berlin
    await _setup(hass)

    state = hass.states.get(WEATHER)
    measured = load("brightsky_current.json")
    assert state.state in CONDITIONS
    assert state.attributes["temperature"] == measured["weather"]["temperature"]
    assert state.attributes["temperature_source"] == "dwd_station"
    assert state.attributes["station"] == measured["sources"][0]["station_name"]
    assert state.attributes["forecast_source"] == "open_meteo"
    assert state.attributes["forecast_model"] == "icon_seamless"

    local = datetime.fromtimestamp(NOW_TS, ZoneInfo("Europe/Berlin"))
    days = await _forecast(hass, "daily")
    assert len(days) >= 14
    assert days[0]["datetime"] == local.replace(hour=0, minute=0, second=0).isoformat()
    for key in ("sunshine_hours", "rain_start", "rain_end", "confidence", "model"):
        assert key in days[0]  # the extra keys reach frontends
    assert days[0]["confidence"] == "high"

    periods = await _forecast(hass, "twice_daily")
    assert len(periods) >= 26
    assert periods[0]["is_daytime"] is True  # recorded around noon
    assert periods[1]["is_daytime"] is False
    assert periods[1]["temperature"] == periods[1]["templow"]  # a night shows its low
    for key in ("end", "sunshine_hours", "rain_start", "confidence"):
        assert key in periods[1]

    hours = await _forecast(hass, "hourly")
    assert len(hours) == 168
    assert hours[0]["datetime"] == local.replace(minute=0, second=0).isoformat()
    assert "sunshine_minutes" in hours[0]

    nowcast = hass.states.get(NOWCAST)
    assert nowcast.state in ("dry", "rain_soon", "raining")
    assert nowcast.attributes["source"] == "dwd_radar"
    assert nowcast.attributes["interval_min"] == 5
    assert len(nowcast.attributes["values"]) >= 20
    assert hass.states.get(STATUS).state == "ok"


async def test_setup_without_dwd_uses_model_only(berlin, aioclient_mock):
    hass = berlin
    aioclient_mock.get(OPEN_METEO, json=load("open_meteo_best_match.json"))
    await _setup(hass, dwd=False)

    state = hass.states.get(WEATHER)
    assert state.state in CONDITIONS
    assert state.attributes["temperature_source"] == "model"
    assert state.attributes["forecast_model"] == "best_match"
    assert "station" not in state.attributes
    assert len(await _forecast(hass, "daily")) >= 14

    nowcast = hass.states.get(NOWCAST)
    assert nowcast.attributes["source"] == "open_meteo"
    assert nowcast.attributes["interval_min"] == 15
    status = hass.states.get(STATUS)
    assert status.state == "ok"
    assert "radar_source" not in status.attributes
    # Only Open-Meteo was contacted.
    assert all("open-meteo" in str(call[1]) for call in aioclient_mock.mock_calls)


async def test_own_sensor_replaces_station(berlin, services):
    hass = berlin
    hass.states.async_set("sensor.outdoor_temperature", "-0.3")
    hass.states.async_set("sensor.outdoor_humidity", "85.1")
    await _setup(
        hass,
        options={
            CONF_TEMPERATURE_ENTITY: "sensor.outdoor_temperature",
            CONF_HUMIDITY_ENTITY: "sensor.outdoor_humidity",
        },
    )
    state = hass.states.get(WEATHER)
    assert state.attributes["temperature"] == -0.3
    assert state.attributes["humidity"] == 85
    assert state.attributes["temperature_source"] == "sensor"

    hass.states.async_set("sensor.outdoor_temperature", "0.4")
    await hass.async_block_till_done()
    assert hass.states.get(WEATHER).attributes["temperature"] == 0.4

    hass.states.async_set("sensor.outdoor_temperature", "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(WEATHER).attributes["temperature_source"] == "dwd_station"


async def test_open_meteo_down_mosmix_takes_over(berlin, aioclient_mock):
    hass = berlin
    aioclient_mock.get(OPEN_METEO, exc=aiohttp.ClientError("down"))
    aioclient_mock.get(MEASUREMENT, json=load("brightsky_current.json"))
    aioclient_mock.get(RADAR, json=load("brightsky_radar.json"))
    aioclient_mock.get(MOSMIX, json=load("brightsky_mosmix.json"))
    await _setup(hass)

    assert hass.states.get(WEATHER).attributes["forecast_source"] == "dwd_mosmix"
    assert len(await _forecast(hass, "daily")) >= 9
    assert hass.states.get(STATUS).state == "fallback"


async def test_radar_down_keeps_values_then_falls_back_to_model(berlin, services, freezer):
    hass = berlin
    await _setup(hass)
    services.clear_requests()
    services.get(OPEN_METEO, json=load("open_meteo_dwd.json"))
    services.get(MEASUREMENT, json=load("brightsky_current.json"))
    services.get(RADAR, exc=aiohttp.ClientError("down"))

    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(NOWCAST).attributes["source"] == "dwd_radar"
    assert hass.states.get(STATUS).state == "stale"

    for _ in range(3):  # more than 15 minutes without radar
        freezer.tick(timedelta(minutes=6))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert hass.states.get(NOWCAST).attributes["source"] == "open_meteo"
    assert hass.states.get(STATUS).state == "failed"
    assert hass.states.get(WEATHER).state in CONDITIONS


async def test_nothing_reachable_retries_later(berlin, aioclient_mock):
    hass = berlin
    for pattern in (OPEN_METEO, MEASUREMENT, RADAR, MOSMIX):
        aioclient_mock.get(pattern, exc=aiohttp.ClientError("down"))
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_config_flow_detects_dwd_and_options_reload(berlin, services):
    hass = berlin
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Stadtwetter",
            CONF_LATITUDE: LATITUDE,
            CONF_LONGITUDE: LONGITUDE,
            "netatmo": False,
            CONF_TEMPERATURE_ENTITY: "sensor.outdoor_temperature",
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DWD] is True
    assert result["options"] == {CONF_TEMPERATURE_ENTITY: "sensor.outdoor_temperature"}
    entry = result["result"]
    assert entry.unique_id == "52.52_13.40"
    assert entry.runtime_data.radar is not None

    options = await hass.config_entries.options.async_init(entry.entry_id)
    options = await hass.config_entries.options.async_configure(
        options["flow_id"],
        {
            "model": "best_match",
            "rain_hour_mm": 0.3,
            "rain_hours": 2,
            "heavy_rain_mm": 10,
            "sunny_share": 0.6,
            "partly_share": 0.25,
            "raining_mm_h": 0.1,
        },
    )
    await hass.async_block_till_done()
    assert options["type"] is FlowResultType.CREATE_ENTRY
    assert entry.runtime_data.thresholds.rain_hours == 2


async def test_config_flow_without_dwd_station(berlin, aioclient_mock):
    hass = berlin
    aioclient_mock.get(MEASUREMENT, status=404, json={"detail": "No sources match your criteria"})
    aioclient_mock.get(OPEN_METEO, json=load("open_meteo_best_match.json"))
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Stadtwetter", CONF_LATITUDE: 48.21, CONF_LONGITUDE: 16.37, "netatmo": False},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DWD] is False
    assert result["result"].runtime_data.radar is None


async def test_config_flow_cannot_connect(berlin, aioclient_mock):
    hass = berlin
    aioclient_mock.get(MEASUREMENT, exc=aiohttp.ClientError("down"))
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Stadtwetter", CONF_LATITUDE: LATITUDE, CONF_LONGITUDE: LONGITUDE, "netatmo": False},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_netatmo_sign_in_and_median(
    berlin, services, hass_client_no_auth, current_request_with_host
):
    hass = berlin
    await _credentials(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Stadtwetter", CONF_LATITUDE: LATITUDE, CONF_LONGITUDE: LONGITUDE, "netatmo": True},
    )
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert result["url"].startswith(NETATMO_AUTHORIZE)
    assert "scope=read_station" in result["url"]

    state = config_entry_oauth2_flow._encode_jwt(
        hass,
        {"flow_id": result["flow_id"], "redirect_uri": "https://example.com/auth/external/callback"},
    )
    client = await hass_client_no_auth()
    response = await client.get(f"/auth/external/callback?code=abcd&state={state}")
    assert response.status == 200

    services.post(NETATMO_TOKEN, json={k: v for k, v in TOKEN.items() if k != "expires_at"})
    services.get(NETATMO, json=load("netatmo_publicdata.json"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["token"]["access_token"] == "access"

    state = hass.states.get(WEATHER)
    assert state.attributes["temperature_source"] == "netatmo_median"
    assert state.attributes["temperature"] == round(median([-0.3, 0.5, -1.4, 0.0]), 1)
    assert state.attributes["humidity"] == 84
    assert state.attributes["netatmo_stations"] == 4
    assert state.attributes["netatmo_radius_m"] == 500

    stations = hass.states.get(STATIONS)
    assert stations.state == "0"
    assert len(stations.attributes["stations"]) == 4
    assert stations.attributes["found"] == 8
    assert all(s["readings"] == 1 for s in stations.attributes["stations"])


async def test_netatmo_without_stations_falls_back_to_dwd(berlin, services):
    hass = berlin
    await _credentials(hass)
    services.get(NETATMO, json={"body": [], "status": "ok"})
    await _setup(hass, token=True)
    assert hass.states.get(WEATHER).attributes["temperature_source"] == "dwd_station"
    assert hass.states.get(STATUS).state == "ok"


async def test_rejected_netatmo_token_starts_reauth(berlin, services):
    hass = berlin
    await _credentials(hass)
    services.get(NETATMO, status=401)
    entry = _entry(hass, token=True)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(
        flow["context"]["source"] == SOURCE_REAUTH
        for flow in hass.config_entries.flow.async_progress()
    )


async def test_token_refresh_does_not_reload_and_stats_accumulate(berlin, services, freezer):
    hass = berlin
    await _credentials(hass)
    services.get(NETATMO, json=load("netatmo_publicdata.json"))
    entry = await _setup(hass, token=True)
    runtime = entry.runtime_data
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "token": {**TOKEN, "access_token": "new"}}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime

    # A newer reading per station → second reading in the statistics.
    newer = load("netatmo_publicdata.json")
    for station in newer["body"]:
        for measure in station["measures"].values():
            if "res" in measure:
                measure["res"] = {str(int(k) + 600): v for k, v in measure["res"].items()}
    services.clear_requests()
    services.get(NETATMO, json=newer)
    services.get(OPEN_METEO, json=load("open_meteo_dwd.json"))
    services.get(MEASUREMENT, json=load("brightsky_current.json"))
    services.get(RADAR, json=load("brightsky_radar.json"))
    freezer.tick(timedelta(minutes=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert all(s["readings"] == 2 for s in hass.states.get(STATIONS).attributes["stations"])
