# Changelog

## 0.4.0

- New forecast type `twice_daily`: day (sunrise to sunset) and night (sunset to sunrise) with their own symbols. Nights are classified by thunderstorm, precipitation, fog and cloud cover.
- Hours with a fog code but sunshine are shown as sunny or partly cloudy instead of fog.
- A fog hour only counts towards a fog day while the sun does not break through.

## 0.3.0

First public release.

- Forecast from Open-Meteo with a selectable weather model, hourly for 7 days and daily for about 15 days.
- Own rule for the daily weather symbol based on daylight hours, with sunshine hours and the main rain window per day.
- Near a DWD station: station measurements, rain radar nowcast and MOSMIX as a fallback forecast (via Bright Sky).
- Elsewhere: 15-minute model precipitation as nowcast.
- Optional: median of nearby public Netatmo stations for current temperature and humidity, with per-station statistics to spot badly placed stations.
- Optional: your own outdoor temperature and humidity sensors.
