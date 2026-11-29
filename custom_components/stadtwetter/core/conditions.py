"""Weather condition for an hour, a day and right now (Home Assistant condition strings)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import Any
from zoneinfo import ZoneInfo

SNOW = {71, 73, 75, 77, 85, 86}
MIXED = {56, 57, 66, 67}
FOG = {45, 48}
THUNDER = {95, 96, 99}


@dataclass(frozen=True)
class Thresholds:
    """Tunable limits (integration options)."""

    rain_hour_mm: float = 0.2  # mm per hour from which an hour counts as a rain hour
    rain_hours: int = 3  # this many rainy daylight hours → rain symbol for the day
    heavy_rain_mm: float = 10.0  # daily total from which rain becomes "pouring"
    sunny_share: float = 0.6  # share of possible sunshine for "sunny"
    partly_share: float = 0.25  # share of possible sunshine for "partlycloudy"
    raining_mm_h: float = 0.1  # nowcast: intensity from which it "rains"


def wmo_condition(code: int, is_day: bool = True) -> str:
    """WMO weather code → Home Assistant weather condition."""
    if code in (0, 1):
        return "sunny" if is_day else "clear-night"
    if code == 2:
        return "partlycloudy"
    if code == 3:
        return "cloudy"
    if code in FOG:
        return "fog"
    if code in THUNDER:
        return "lightning-rainy"
    if code in (65, 82):
        return "pouring"
    if code in MIXED:
        return "snowy-rainy"
    if code in SNOW:
        return "snowy"
    if 51 <= code <= 82:
        return "rainy"
    return "cloudy"


def daylight_s(start: float, end: float, sunrise: float, sunset: float) -> float:
    """Seconds of daylight within [start, end)."""
    return max(0.0, min(end, sunset) - max(start, sunrise))


def hour_condition(hour: dict[str, Any], sun: tuple[float, float] | None) -> str:
    """Condition of one hour; during the day actual sunshine has a say.

    Models often report an hour as "overcast" although the sun is out half of
    the time. For codes 0-3 the share of possible sunshine therefore decides.
    """
    code = hour["code"]
    if sun is not None:
        light = daylight_s(hour["time"], hour["time"] + 3600, *sun)
        is_day = light >= 1800
    else:
        light = 3600.0 if hour.get("is_day") else 0.0
        is_day = bool(hour.get("is_day"))
    if (code <= 3 or code in FOG) and light >= 900 and hour.get("sunshine_s") is not None:
        share = min(1.0, hour["sunshine_s"] / light)
        if share >= 0.7:
            return "sunny"
        if share >= 0.25:
            return "partlycloudy"
        if code in FOG:
            return "fog"
        return "cloudy" if code >= 2 else "partlycloudy"
    return wmo_condition(code, is_day)


def _sunny_share(hour: dict[str, Any]) -> float:
    """Share of the hour with sunshine (0 when unknown)."""
    return min(1.0, (hour.get("sunshine_s") or 0) / 3600)


def _is_foggy(hour: dict[str, Any]) -> bool:
    """A fog code only counts while the sun does not break through."""
    return hour["code"] in FOG and _sunny_share(hour) < 0.25


def rain_window(
    hours: list[dict[str, Any]], minimum: float = 0.1
) -> tuple[int, int, float] | None:
    """Contiguous wet period with the largest amount: (start, end, mm)."""
    best: tuple[int, int, float] | None = None
    run: list[dict[str, Any]] = []
    for hour in [*hours, None]:
        if hour is not None and (hour.get("precip") or 0) >= minimum:
            run.append(hour)
            continue
        if run:
            amount = round(sum(h["precip"] for h in run), 1)
            if best is None or amount > best[2]:
                best = (run[0]["time"], run[-1]["time"] + 3600, amount)
            run = []
    return best


def _mean_bearing(degrees: list[float]) -> int | None:
    if not degrees:
        return None
    x = sum(math.cos(math.radians(d)) for d in degrees)
    y = sum(math.sin(math.radians(d)) for d in degrees)
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return None
    return round(math.degrees(math.atan2(y, x))) % 360


def _values(hours: list[dict[str, Any]], field: str) -> list[float]:
    return [h[field] for h in hours if h.get(field) is not None]


def _daylight_hours(hours: list[dict[str, Any]], sun: tuple[float, float]) -> list[dict[str, Any]]:
    return [h for h in hours if daylight_s(h["time"], h["time"] + 3600, *sun) >= 1800]


def _precip_condition(wet: list[dict[str, Any]], total: float, thr: Thresholds) -> str:
    """Rain, snow or sleet, depending on the codes of the wet hours."""
    snow = sum(1 for h in wet if h["code"] in SNOW)
    mixed = sum(1 for h in wet if h["code"] in MIXED)
    if snow * 2 > len(wet):
        return "snowy"
    if (snow + mixed) * 2 >= len(wet):
        return "snowy-rainy"
    if total >= thr.heavy_rain_mm:
        return "pouring"
    return "rainy"


def _wet_hours(hours: list[dict[str, Any]], thr: Thresholds) -> list[dict[str, Any]] | None:
    """Hours that make a period wet, or None if the period counts as dry."""
    wet = [h for h in hours if (h.get("precip") or 0) >= thr.rain_hour_mm]
    if len(wet) >= thr.rain_hours:
        return wet
    # Light but persistent rain or snow: hardly an hour above the limit, yet
    # damp for half of the period and noticeable in total.
    light = [h for h in hours if (h.get("precip") or 0) >= 0.1]
    if light and len(light) * 2 >= len(hours) and sum(_values(hours, "precip")) >= 1.0:
        return light
    return None


def night_condition(hours: list[dict[str, Any]], thr: Thresholds) -> str:
    """Symbol for the hours between sunset and sunrise.

    Same order as during the day, but without sunshine: cloud cover decides
    between a clear and a cloudy night.
    """
    if not hours:
        return "cloudy"
    if any(h["code"] in THUNDER for h in hours):
        return "lightning-rainy"
    wet = _wet_hours(hours, thr)
    if wet is not None:
        return _precip_condition(wet, sum(_values(hours, "precip")), thr)
    if sum(1 for h in hours if h["code"] in FOG) * 2 >= len(hours):
        return "fog"
    clouds = _values(hours, "clouds")
    if not clouds:
        codes = [wmo_condition(h["code"], False) for h in hours]
        return max(set(codes), key=codes.count)
    mean = sum(clouds) / len(clouds)
    if mean < 30:
        return "clear-night"
    if mean < 70:
        return "partlycloudy"
    return "cloudy"


def day_condition(
    hours: list[dict[str, Any]], sun: tuple[float, float], thr: Thresholds
) -> tuple[str, float]:
    """Daily symbol by our own rule, plus hours of sunshine.

    Only the hours between sunrise and sunset count: rain at night does not
    turn the day into a rainy day, and a short shower does not hide a sunny day.
    """
    sunrise, sunset = sun
    day_hours = _daylight_hours(hours, sun)
    sunshine_s = sum(_values(day_hours, "sunshine_s"))
    sunshine_hours = round(sunshine_s / 3600, 1)
    if not day_hours:  # polar night: fall back to the most frequent hourly condition
        codes = [wmo_condition(h["code"], False) for h in hours]
        return (max(set(codes), key=codes.count) if codes else "cloudy"), sunshine_hours

    if any(h["code"] in THUNDER for h in day_hours):
        return "lightning-rainy", sunshine_hours

    wet = _wet_hours(day_hours, thr)
    if wet is not None:
        return _precip_condition(wet, sum(_values(hours, "precip")), thr), sunshine_hours

    if sum(1 for h in day_hours if _is_foggy(h)) * 2 >= len(day_hours):
        return "fog", sunshine_hours

    share = sunshine_s / max(1.0, sunset - sunrise)
    if share >= thr.sunny_share:
        return "sunny", sunshine_hours
    if share >= thr.partly_share:
        return "partlycloudy", sunshine_hours
    return "cloudy", sunshine_hours


def days(
    hours: list[dict[str, Any]],
    sun_times: dict[date, tuple[float, float]],
    time_zone: str,
    today: date,
    thr: Thresholds,
) -> list[dict[str, Any]]:
    """Aggregate hours into local calendar days."""
    tz = ZoneInfo(time_zone)
    by_day: dict[date, list[dict[str, Any]]] = {}
    for h in hours:
        by_day.setdefault(datetime.fromtimestamp(h["time"], tz).date(), []).append(h)

    result = []
    for day in sorted(by_day):
        if day < today or day not in sun_times:
            continue
        day_all = sorted(by_day[day], key=lambda h: h["time"])
        temps = _values(day_all, "temperature")
        if len(temps) < 20:  # incomplete day at the end of the model range
            continue
        sun = sun_times[day]
        condition, sunshine_hours = day_condition(day_all, sun, thr)
        day_hours = _daylight_hours(day_all, sun) or day_all
        precip = round(sum(_values(day_all, "precip")), 1)
        window = rain_window(day_all) if precip >= thr.rain_hour_mm else None
        index = (day - today).days
        prob = _values(day_all, "precip_prob")
        humidity = _values(day_all, "humidity")
        clouds = _values(day_hours, "clouds")
        wind, gusts, uv = (_values(day_all, f) for f in ("wind", "gusts", "uv"))
        result.append(
            {
                "date": day.isoformat(),
                "start": int(datetime.combine(day, dtime.min, tz).timestamp()),
                "condition": condition,
                "temp_max": round(max(temps), 1),
                "temp_min": round(min(temps), 1),
                "precip": precip,
                "precip_prob": round(max(prob)) if prob else None,
                "wind": round(max(wind), 1) if wind else None,
                "gusts": round(max(gusts), 1) if gusts else None,
                "bearing": _mean_bearing(_values(day_hours, "bearing")),
                "uv": round(max(uv), 1) if uv else None,
                "humidity": round(sum(humidity) / len(humidity)) if humidity else None,
                "clouds": round(sum(clouds) / len(clouds)) if clouds else None,
                "sunshine_hours": sunshine_hours,
                "rain_start": window[0] if window else None,
                "rain_end": window[1] if window else None,
                "confidence": "high" if index <= 2 else "medium" if index <= 6 else "low",
                "model": day_all[len(day_all) // 2]["model"],
            }
        )
    return result


def periods(
    hours: list[dict[str, Any]],
    sun_times: dict[date, tuple[float, float]],
    now: float,
    today: date,
    thr: Thresholds,
) -> list[dict[str, Any]]:
    """Day and night periods (sunrise→sunset, sunset→next sunrise), current one first.

    Each period gets its own symbol: the day by the daily rule, the night by
    rain, fog and cloud cover.
    """
    bounds: list[tuple[float, float, bool, date]] = []
    for day in sorted(sun_times):
        sunrise, sunset = sun_times[day]
        bounds.append((sunrise, sunset, True, day))
        following = sun_times.get(day + timedelta(days=1))
        if following is not None:
            bounds.append((sunset, following[0], False, day))

    result = []
    for start, end, is_day, day in bounds:
        if end <= now or end - start < 3600:
            continue  # over already, or no real day/night (polar regions)
        part = [h for h in hours if start <= h["time"] + 1800 < end]
        if len(part) < (end - start) / 3600 * 0.8:
            continue  # beyond the end of the forecast
        temps = _values(part, "temperature")
        if not temps:
            continue
        if is_day:
            condition, sunshine_hours = day_condition(part, (start, end), thr)
        else:
            condition, sunshine_hours = night_condition(part, thr), 0.0
        precip = round(sum(_values(part, "precip")), 1)
        window = rain_window(part) if precip >= thr.rain_hour_mm else None
        prob, humidity, clouds = (_values(part, f) for f in ("precip_prob", "humidity", "clouds"))
        wind, gusts, uv = (_values(part, f) for f in ("wind", "gusts", "uv"))
        index = (day - today).days
        result.append(
            {
                "start": int(start),
                "end": int(end),
                "is_daytime": is_day,
                "condition": condition,
                "temp_max": round(max(temps), 1),
                "temp_min": round(min(temps), 1),
                "precip": precip,
                "precip_prob": round(max(prob)) if prob else None,
                "wind": round(max(wind), 1) if wind else None,
                "gusts": round(max(gusts), 1) if gusts else None,
                "bearing": _mean_bearing(_values(part, "bearing")),
                "uv": round(max(uv), 1) if uv else None,
                "humidity": round(sum(humidity) / len(humidity)) if humidity else None,
                "clouds": round(sum(clouds) / len(clouds)) if clouds else None,
                "sunshine_hours": sunshine_hours,
                "rain_start": window[0] if window else None,
                "rain_end": window[1] if window else None,
                "confidence": "high" if index <= 2 else "medium" if index <= 6 else "low",
                "model": part[len(part) // 2]["model"],
            }
        )
    return result


def dew_point(temperature: float, humidity: float) -> float | None:
    """Dew point by the Magnus formula."""
    if humidity <= 0:
        return None
    a, b = 17.62, 243.12
    g = math.log(humidity / 100) + a * temperature / (b + temperature)
    return round(b * g / (a - g), 1)


def current_condition(
    *,
    rain_mm_h: float | None,
    measurement: dict[str, Any] | None,
    temperature: float | None,
    is_day: bool,
    model_condition: str | None,
    thr: Thresholds,
) -> str | None:
    """Condition right now: rain nowcast → station weather → station sun/clouds → model."""
    m = measurement or {}
    dwd = m.get("dwd_condition")

    raining = rain_mm_h is not None and rain_mm_h >= thr.raining_mm_h
    if rain_mm_h is None and dwd in ("rain", "snow", "sleet", "hail"):
        raining = True
    if raining:
        if dwd == "thunderstorm":
            return "lightning-rainy"
        if dwd == "hail":
            return "hail"
        if dwd == "snow" or (dwd != "rain" and temperature is not None and temperature <= 0.5):
            return "snowy"
        if dwd == "sleet" or (dwd != "rain" and temperature is not None and temperature <= 1.5):
            return "snowy-rainy"
        if rain_mm_h is not None and rain_mm_h >= 4:
            return "pouring"
        return "rainy"

    if dwd == "thunderstorm":
        return "lightning"
    if dwd == "fog":
        return "fog"

    clouds = m.get("clouds")
    sunshine = m.get("sunshine_30_min")
    condition: str | None
    if is_day:
        if sunshine is not None:
            if sunshine >= 20:
                condition = "sunny"
            elif sunshine >= 5 or clouds is not None and clouds < 50:
                condition = "partlycloudy"
            else:
                condition = "cloudy"
        elif clouds is not None:
            condition = "sunny" if clouds < 20 else "partlycloudy" if clouds < 70 else "cloudy"
        else:
            condition = None
    elif clouds is not None:
        condition = "clear-night" if clouds < 30 else "partlycloudy" if clouds < 70 else "cloudy"
    else:
        condition = None

    if condition is None:
        if model_condition in ("rainy", "pouring", "snowy", "snowy-rainy") and rain_mm_h is not None:
            return "cloudy"  # the nowcast says it is dry right now
        return model_condition

    wind, gusts = m.get("wind") or 0, m.get("gusts") or 0
    if wind >= 40 or gusts >= 60:
        return "windy-variant" if condition == "cloudy" else "windy"
    return condition


def nowcast(
    values: list[tuple[int, float]], now: float, thr: Thresholds, interval_s: int = 300
) -> dict[str, Any] | None:
    """Evaluate a precipitation series (mm/h) starting with the current step."""
    current = [v for v in values if v[0] > now - interval_s]
    if not current:
        return None

    def minutes(t: int) -> int:
        return max(0, round((t - now) / 60))

    raining = current[0][1] >= thr.raining_mm_h
    starts = next((minutes(t) for t, v in current if v >= thr.raining_mm_h), None)
    ends = (
        next((minutes(t) for t, v in current if v < thr.raining_mm_h), None) if raining else None
    )
    return {
        "state": "raining" if raining else "rain_soon" if starts is not None else "dry",
        "now_mm_h": current[0][1],
        "starts_in_min": 0 if raining else starts,
        "ends_in_min": ends,
        "max_mm_h": max(v for _, v in current),
        "values": [v for _, v in current],
        "start": current[0][0],
        "interval_min": interval_s // 60,
    }


def sun_times(
    latitude: float, longitude: float, elevation: float, time_zone: str, first: date, count: int
) -> dict[date, tuple[float, float]]:
    """Sunrise and sunset per day (astral ships with Home Assistant)."""
    from astral import Observer  # noqa: PLC0415
    from astral.sun import elevation as sun_elevation  # noqa: PLC0415
    from astral.sun import sunrise, sunset

    observer = Observer(latitude=latitude, longitude=longitude, elevation=max(0.0, elevation))
    tz = ZoneInfo(time_zone)
    result = {}
    for i in range(count):
        day = first + timedelta(days=i)
        try:
            result[day] = (
                sunrise(observer, day, tzinfo=tz).timestamp(),
                sunset(observer, day, tzinfo=tz).timestamp(),
            )
        except ValueError:  # polar day or polar night
            start = datetime.combine(day, dtime.min, tz)
            noon = start + timedelta(hours=12)
            up = sun_elevation(observer, noon) > 0
            result[day] = (
                start.timestamp(),
                (start + timedelta(days=1)).timestamp() if up else start.timestamp(),
            )
    return result
