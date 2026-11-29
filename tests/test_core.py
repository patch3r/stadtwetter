"""Weather logic without Home Assistant."""

from __future__ import annotations

from datetime import date, datetime
from statistics import median
from zoneinfo import ZoneInfo

import pytest

from custom_components.stadtwetter.core import (
    conditions as c,
)
from custom_components.stadtwetter.core import (
    netatmo,
    sources,
    station_stats,
)

from .conftest import LATITUDE, LONGITUDE, NOW_TS, load

TZ = ZoneInfo("Europe/Berlin")
THR = c.Thresholds()
MODELS = ["icon_seamless", "ecmwf_ifs025"]


def _ts(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=TZ).timestamp())


def _day(overrides: dict[int, dict], **defaults) -> list[dict]:
    """24 hours on 2026-12-03, overcast and dry unless overridden."""
    hours = []
    for h in range(24):
        hour = {
            "time": _ts(f"2026-12-03T{h:02d}:00"),
            "code": 3,
            "temperature": 2.0,
            "precip": 0.0,
            "sunshine_s": 0.0,
            "model": "test",
            **defaults,
        }
        hour.update(overrides.get(h, {}))
        hours.append(hour)
    return hours


SUN = (_ts("2026-12-03T07:50"), _ts("2026-12-03T16:20"))  # about 8.5 h of daylight


def test_rain_at_night_does_not_make_a_rainy_day():
    hours = _day({h: {"precip": 1.1, "code": 61} for h in (2, 3, 4)})
    assert c.day_condition(hours, SUN, THR)[0] == "cloudy"
    assert c.rain_window(hours) == (_ts("2026-12-03T02:00"), _ts("2026-12-03T05:00"), 3.3)


def test_rainy_from_three_wet_daylight_hours():
    hours = _day({h: {"precip": 0.5, "code": 61} for h in (10, 11, 12)})
    assert c.day_condition(hours, SUN, THR)[0] == "rainy"


def test_short_shower_keeps_the_sunny_symbol():
    hours = _day(
        {h: {"sunshine_s": 3000, "code": 1} for h in range(8, 16)}
        | {15: {"precip": 0.8, "code": 80}}
    )
    condition, sunshine_hours = c.day_condition(hours, SUN, THR)
    assert condition == "sunny"
    assert sunshine_hours == pytest.approx(5.8, abs=0.1)


def test_morning_fog_but_sunny_day():
    hours = _day(
        {h: {"code": 45} for h in range(8)}
        | {h: {"code": 1, "sunshine_s": 3000} for h in range(8, 16)}
    )
    assert c.day_condition(hours, SUN, THR)[0] == "sunny"


def test_fog_all_day():
    assert c.day_condition(_day({}, code=45), SUN, THR)[0] == "fog"


def test_light_persistent_snow():
    hours = _day({}, code=71, precip=0.15, temperature=-1.0)
    assert c.day_condition(hours, SUN, THR)[0] == "snowy"


def test_thunderstorm_wins():
    hours = _day({14: {"code": 95, "precip": 2.0}})
    assert c.day_condition(hours, SUN, THR)[0] == "lightning-rainy"


def test_heavy_rain():
    hours = _day({h: {"precip": 2.0, "code": 63} for h in range(9, 15)})
    assert c.day_condition(hours, SUN, THR)[0] == "pouring"


def test_hour_with_sunshine_despite_overcast_code():
    hour = {"time": _ts("2026-12-03T12:00"), "code": 3, "sunshine_s": 1800}
    assert c.hour_condition(hour, SUN) == "partlycloudy"
    assert c.hour_condition({**hour, "sunshine_s": 3300}, SUN) == "sunny"
    night = {"time": _ts("2026-12-03T22:00"), "code": 0, "sunshine_s": 0}
    assert c.hour_condition(night, SUN) == "clear-night"


def test_polar_night_and_polar_day_do_not_fail():
    winter = c.sun_times(78.2, 15.6, 0, "Arctic/Longyearbyen", date(2026, 12, 21), 1)
    summer = c.sun_times(78.2, 15.6, 0, "Arctic/Longyearbyen", date(2026, 6, 21), 1)
    (sunrise, sunset), = winter.values()
    assert sunset - sunrise == 0
    (sunrise, sunset), = summer.values()
    assert sunset - sunrise == 86400
    assert c.day_condition(_day({}), next(iter(winter.values())), THR)[0] == "cloudy"


def test_open_meteo_switches_from_first_model_to_long_range():
    hours = sources.open_meteo_hours(load("open_meteo_dwd.json"), MODELS)
    models = [h["model"] for h in hours]
    assert models[0] == "icon_seamless"
    assert models[-1] == "ecmwf_ifs025"
    assert models.index("ecmwf_ifs025") > 24 * 6
    assert all(h["temperature"] is not None for h in hours)


def test_open_meteo_single_model_has_unsuffixed_keys():
    response = load("open_meteo_best_match.json")
    hours = sources.open_meteo_hours(response, ["best_match"])
    assert len(hours) > 24 * 14
    assert {h["model"] for h in hours} == {"best_match"}
    nowcast = sources.open_meteo_nowcast(response, ["best_match"])
    assert len(nowcast) == 10
    assert nowcast[1][0] - nowcast[0][0] == 900


def test_days_from_recording():
    hours = sources.open_meteo_hours(load("open_meteo_dwd.json"), MODELS)
    today = datetime.fromtimestamp(NOW_TS, TZ).date()
    sun = c.sun_times(LATITUDE, LONGITUDE, 40, "Europe/Berlin", today, 17)
    days = c.days(hours, sun, "Europe/Berlin", today, THR)
    assert len(days) >= 14
    assert days[0]["date"] == today.isoformat()
    assert [d["confidence"] for d in days[:8]] == ["high"] * 3 + ["medium"] * 4 + ["low"]
    for d in days:
        assert d["temp_min"] <= d["temp_max"]
        assert (d["rain_start"] is None) == (d["rain_end"] is None)


def test_mosmix_fallback_format():
    hours = sources.mosmix_hours(load("brightsky_mosmix.json"))
    assert len(hours) > 200
    assert {h["model"] for h in hours} == {"dwd_mosmix"}


def test_measurement_and_radar():
    m = sources.bright_sky_current(load("brightsky_current.json"))
    assert m["station"]
    assert m["distance_m"] < 30_000
    assert m["temperature"] is not None
    radar = sources.bright_sky_radar(load("brightsky_radar.json"))
    assert len(radar) >= 20
    assert radar == sorted(radar)


def test_nowcast_rain_starts_and_ends():
    t0 = _ts("2026-12-03T12:00")
    values = [(t0 + i * 300, v) for i, v in enumerate([0, 0, 0, 0.6, 1.2, 0.4, 0, 0])]
    dry_now = c.nowcast(values, t0, THR)
    assert dry_now["state"] == "rain_soon"
    assert dry_now["starts_in_min"] == 15
    raining = c.nowcast(values, t0 + 3 * 300, THR)
    assert raining["state"] == "raining"
    assert raining["ends_in_min"] == 15
    assert c.nowcast(values[:3], t0, THR)["state"] == "dry"
    quarter = c.nowcast([(t0, 0.0), (t0 + 900, 2.0)], t0 + 600, THR, 900)
    assert quarter["interval_min"] == 15
    assert quarter["starts_in_min"] == 5


@pytest.mark.parametrize(
    ("rain", "measurement", "temperature", "is_day", "expected"),
    [
        (2.0, {}, 5.0, True, "rainy"),
        (5.0, {}, 5.0, True, "pouring"),
        (1.0, {}, 0.0, True, "snowy"),
        (1.0, {"dwd_condition": "rain"}, 0.0, True, "rainy"),
        (0.0, {"dwd_condition": "fog"}, 1.0, True, "fog"),
        (0.0, {"sunshine_30_min": 25, "clouds": 60}, 5.0, True, "sunny"),
        (0.0, {"sunshine_30_min": 8, "clouds": 90}, 5.0, True, "partlycloudy"),
        (0.0, {"sunshine_30_min": 0, "clouds": 100}, 5.0, True, "cloudy"),
        (0.0, {"clouds": 10}, 5.0, False, "clear-night"),
        (0.0, {"sunshine_30_min": 25, "gusts": 70}, 5.0, True, "windy"),
        (None, {}, None, True, "partlycloudy"),  # nothing measured → model
    ],
)
def test_current_condition(rain, measurement, temperature, is_day, expected):
    assert (
        c.current_condition(
            rain_mm_h=rain,
            measurement=measurement,
            temperature=temperature,
            is_day=is_day,
            model_condition="partlycloudy",
            thr=THR,
        )
        == expected
    )


def test_model_rain_is_overruled_by_a_dry_nowcast():
    kwargs = {"measurement": {}, "temperature": 5.0, "is_day": True, "thr": THR}
    assert c.current_condition(rain_mm_h=0.0, model_condition="rainy", **kwargs) == "cloudy"
    assert c.current_condition(rain_mm_h=None, model_condition="rainy", **kwargs) == "rainy"


def test_dew_point():
    assert c.dew_point(-0.3, 85) == pytest.approx(-2.5, abs=0.2)


def test_netatmo_stations_and_median():
    found = netatmo.stations(load("netatmo_publicdata.json"), LATITUDE, LONGITUDE, NOW_TS)
    assert [s["distance_m"] for s in found][:4] == [220, 340, 410, 430]
    assert "70:ee:50:00:00:99" not in {s["id"] for s in found}  # two hours old
    result = netatmo.neighbourhood(found)
    assert result["radius_m"] == 500
    assert result["count"] == 4
    assert result["temperature"] == round(median([-0.3, 0.5, -1.4, 0.0]), 1)
    assert result["range"] == (-1.4, 0.5)
    assert found[0]["direction"] == "NE"


def test_netatmo_widens_the_radius_then_gives_up():
    near = [
        {"id": str(i), "distance_m": d, "temperature": 1.0, "humidity": 80, "time": 1}
        for i, d in enumerate((200, 450, 700, 900))
    ]
    assert netatmo.neighbourhood(near)["radius_m"] == 1000
    assert netatmo.neighbourhood(near[:2]) is None


def test_bounding_box_is_about_two_kilometres_wide_everywhere():
    for latitude in (0.0, 52.5, 69.0):
        box = netatmo.bounding_box(latitude, 10.0)
        width = netatmo.distance_m(latitude, box["lon_sw"], latitude, box["lon_ne"])
        assert width == pytest.approx(2226, rel=0.02)


def test_station_stats_find_the_station_in_the_sun():
    stats: dict = {}
    for i in range(40):  # 40 daytime readings, station b always 2.3 K too warm
        readings = [
            {"id": "aa:aa:aa:aa", "distance_m": 200, "direction": "N", "temperature": 5.0, "time": i + 1},
            {"id": "bb:bb:bb:bb", "distance_m": 300, "direction": "S", "temperature": 7.5, "time": i + 1},
            {"id": "cc:cc:cc:cc", "distance_m": 400, "direction": "E", "temperature": 5.2, "time": i + 1},
        ]
        station_stats.update(stats, readings, 5.2, is_day=True)
    assert not station_stats.update(stats, readings, 5.2, is_day=True)  # no double counting

    result = {e["station"]: e for e in station_stats.evaluate(stats)}
    sunny = result["bb:bb:bb"]
    assert sunny["verdict"] == "suspicious"
    assert sunny["mean_deviation_day"] == 2.3
    assert sunny["mean_deviation_night"] is None
    assert sunny["outlier_share"] == 1.0
    assert result["aa:aa:aa"]["verdict"] == "ok"
    assert result["cc:cc:cc"]["readings"] == 40


def test_station_stats_need_enough_data():
    stats: dict = {}
    station_stats.update(
        stats, [{"id": "x", "distance_m": 1, "temperature": 9.0, "time": 1}], 0.0, is_day=False
    )
    assert station_stats.evaluate(stats)[0]["verdict"] == "insufficient_data"


def _night(overrides: dict[int, dict], **defaults) -> list[dict]:
    """Twelve night hours from 18:00 on 2026-12-03, overcast and dry unless overridden."""
    hours = []
    for i in range(12):
        hour = {
            "time": _ts("2026-12-03T18:00") + i * 3600,
            "code": 3,
            "temperature": 0.0,
            "precip": 0.0,
            "clouds": 100,
            "model": "test",
            **defaults,
        }
        hour.update(overrides.get(i, {}))
        hours.append(hour)
    return hours


def test_night_clear_cloudy_rain_fog():
    assert c.night_condition(_night({}, clouds=10, code=0), THR) == "clear-night"
    assert c.night_condition(_night({}, clouds=50, code=2), THR) == "partlycloudy"
    assert c.night_condition(_night({}), THR) == "cloudy"
    wet = {i: {"precip": 0.8, "code": 61} for i in (2, 3, 4)}
    assert c.night_condition(_night(wet), THR) == "rainy"
    assert c.night_condition(_night({}, code=45), THR) == "fog"
    snow = {i: {"precip": 0.5, "code": 73} for i in range(6)}
    assert c.night_condition(_night(snow), THR) == "snowy"


def test_fog_code_with_full_sun_is_sunny():
    hour = {"time": _ts("2026-12-03T12:00"), "code": 45, "sunshine_s": 3600}
    assert c.hour_condition(hour, SUN) == "sunny"
    assert c.hour_condition({**hour, "sunshine_s": 0}, SUN) == "fog"


def test_morning_fog_with_afternoon_sun_is_not_a_fog_day():
    hours = _day(
        {h: {"code": 45} for h in range(8, 11)}
        | {h: {"code": 45, "sunshine_s": 3600} for h in range(11, 16)}
    )
    # Fog codes all day, but the sun breaks through from 11:00: not a fog day.
    assert c.day_condition(hours, SUN, THR)[0] == "partlycloudy"  # 5 of 8.5 h sun


def test_periods_alternate_and_start_with_the_current_one():
    hours = sources.open_meteo_hours(load("open_meteo_dwd.json"), MODELS)
    today = datetime.fromtimestamp(NOW_TS, TZ).date()
    sun = c.sun_times(LATITUDE, LONGITUDE, 40, "Europe/Berlin", today, 17)
    result = c.periods(hours, sun, NOW_TS, today, THR)
    assert len(result) >= 26
    assert result[0]["start"] <= NOW_TS < result[0]["end"]
    flags = [p["is_daytime"] for p in result]
    assert all(a != b for a, b in zip(flags, flags[1:], strict=False))
    for p, q in zip(result, result[1:], strict=False):
        assert p["end"] == q["start"]
    for p in result:
        assert p["temp_min"] <= p["temp_max"]
        if not p["is_daytime"]:
            assert p["sunshine_hours"] == 0
            assert p["condition"] not in ("sunny",)
