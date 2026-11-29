# Changelog

## 0.3.0

First public release.

- Forecast from Open-Meteo with a selectable weather model, hourly for 7 days and daily for about 15 days.
- Own rule for the daily weather symbol based on daylight hours, with sunshine hours and the main rain window per day.
- Near a DWD station: station measurements, rain radar nowcast and MOSMIX as a fallback forecast (via Bright Sky).
- Elsewhere: 15-minute model precipitation as nowcast.
- Optional: median of nearby public Netatmo stations for current temperature and humidity, with per-station statistics to spot badly placed stations.
- Optional: your own outdoor temperature and humidity sensors.
