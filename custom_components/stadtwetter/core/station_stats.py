"""Which Netatmo station is often off? Deviation from the median, split by day and night.

A station in direct sun reads too warm during the day, one on a house wall
reads too warm at night. Every new reading of a station that went into the
median is counted once.
"""

from __future__ import annotations

from typing import Any

OUTLIER_K = 1.5  # deviation from which a single reading counts as an outlier
MIN_READINGS = 36  # readings (about 6 h) before a station gets a verdict
OUTLIER_SHARE = 0.3  # this share of outliers → station is suspicious
MEAN_LIMIT_K = 1.0  # or this far off on average, by day or by night


def _empty() -> dict[str, Any]:
    return {
        "n": 0,
        "sum": 0.0,
        "sum_abs": 0.0,
        "outliers": 0,
        "day_n": 0,
        "day_sum": 0.0,
        "night_n": 0,
        "night_sum": 0.0,
        "last_time": 0,
    }


def update(
    stats: dict[str, dict[str, Any]],
    stations: list[dict[str, Any]],
    median: float,
    is_day: bool,
) -> bool:
    """Add new readings. Returns True if anything changed."""
    changed = False
    for s in stations:
        if s.get("id") is None:
            continue
        st = stats.setdefault(s["id"], _empty())
        st["distance_m"] = s["distance_m"]
        st["direction"] = s.get("direction")
        if s["time"] <= st["last_time"]:
            continue  # this reading has been counted already
        deviation = s["temperature"] - median
        st["last_time"] = s["time"]
        st["n"] += 1
        st["sum"] += deviation
        st["sum_abs"] += abs(deviation)
        st["outliers"] += abs(deviation) >= OUTLIER_K
        part = "day" if is_day else "night"
        st[f"{part}_n"] += 1
        st[f"{part}_sum"] += deviation
        changed = True
    return changed


def _mean(total: float, n: int) -> float | None:
    return round(total / n, 2) if n else None


def evaluate(stats: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Figures and a verdict per station, nearest first."""
    result = []
    for station_id, st in stats.items():
        n = st["n"]
        day = _mean(st["day_sum"], st["day_n"])
        night = _mean(st["night_sum"], st["night_n"])
        share = round(st["outliers"] / n, 2) if n else None
        if n < MIN_READINGS:
            verdict = "insufficient_data"
        elif share >= OUTLIER_SHARE or any(
            m is not None and abs(m) >= MEAN_LIMIT_K for m in (day, night)
        ):
            verdict = "suspicious"
        else:
            verdict = "ok"
        result.append(
            {
                "station": station_id[-8:],  # shortened id, enough to tell stations apart
                "distance_m": st.get("distance_m"),
                "direction": st.get("direction"),
                "readings": n,
                "mean_deviation": _mean(st["sum"], n),
                "mean_deviation_day": day,
                "mean_deviation_night": night,
                "mean_abs_deviation": _mean(st["sum_abs"], n),
                "outlier_share": share,
                "verdict": verdict,
            }
        )
    return sorted(result, key=lambda e: e["distance_m"] or 0)
