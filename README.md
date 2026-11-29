# Stadtwetter

Hyperlocal weather for Home Assistant: a forecast whose daily symbol matches what the day actually feels like, a rain nowcast for the next two hours, and the current temperature from the stations around your home.

*Stadtwetter* is German for "city weather". [Deutsche Kurzfassung](#deutsch) weiter unten.

## Why

Most weather integrations squeeze 24 hours into one symbol by picking the "worst" weather of the day. The result: the app says *rain* because 3 mm fall at 3 a.m., while the day itself is dry, or it says *fog* on a day with six hours of sunshine.

Stadtwetter builds the daily symbol itself from hourly data and only looks at the hours between sunrise and sunset. A short shower does not hide a sunny day; instead the forecast tells you *when* it rains.

## Features

- **Forecast** from [Open-Meteo](https://open-meteo.com): hourly for 7 days, day and night separately, and daily for about 15 days, with a selectable weather model.
- **Daily forecast extras**: hours of sunshine, precipitation probability, the main rain window (start and end) and a confidence level.
- **Rain nowcast** for the next two hours as a sensor (`dry`, `rain_soon`, `raining`) with the full series as an attribute.
- **Current conditions from measurements** instead of model output, where available.
- **Neighbourhood temperature** (optional): the median of public Netatmo stations within 500 m, with statistics that reveal badly placed stations.
- **Resilient**: every source keeps its last values for a while when a service is down, and falls back to the next best source.

No API key is needed for the forecast. Netatmo is optional and needs a free Netatmo developer app.

## What you get where

| | Near a DWD station (Germany) | Everywhere else |
|---|---|---|
| Forecast | Open-Meteo, DWD ICON (2 km) → ECMWF | Open-Meteo "best match" or a model of your choice |
| Current temperature, humidity | Netatmo median → your sensor → DWD station | Netatmo median → your sensor → model |
| Wind, pressure, clouds, sunshine now | DWD station (10-minute data) | model |
| Rain nowcast | DWD rain radar, 5-minute steps, 1 km grid | model precipitation, 15-minute steps |
| Fallback forecast | DWD MOSMIX | none |

Whether a DWD station is nearby (within 30 km) is detected once during setup. Remove and re-add the entry if you move it across that boundary.

## Installation

### Home Assistant Marketplace / HACS

1. Open the Marketplace (HACS), choose **Custom repositories**, add `https://github.com/patch3r/stadtwetter` with the type **Integration**.
2. Install **Stadtwetter** and restart Home Assistant.

### Manual

Copy `custom_components/stadtwetter` into the `custom_components` folder of your Home Assistant configuration and restart.

## Setup

**Settings → Devices & services → Add integration → Stadtwetter**

| Field | Meaning |
|---|---|
| Name | Name of the weather entity. |
| Latitude, longitude | Defaults to your home location. |
| Use nearby public Netatmo stations | See [Netatmo](#netatmo-optional). |
| Outdoor temperature / humidity sensor | Optional sensors of your own. Used when Netatmo is off or has no value. |

### Options

**Configure** on the integration lets you change the sensors, the weather model and the thresholds of the daily rule.

| Model | Good for |
|---|---|
| Automatic | DWD ICON near a DWD station, otherwise Open-Meteo best match |
| DWD ICON | Germany, Central Europe |
| MeteoSwiss ICON | Switzerland, Alps |
| GeoSphere Austria | Austria |
| Météo-France | France |
| KNMI | Netherlands |
| MET Norway | Nordics |
| UK Met Office | UK, Ireland |
| NOAA GFS/HRRR | North America, global |
| ECMWF IFS | global |

Regional models end after 2 to 7 days. Beyond their range ECMWF IFS is appended automatically.

### Netatmo (optional)

Netatmo owners can share their outdoor readings on the public [Netatmo weather map](https://weathermap.netatmo.com). Stadtwetter reads the stations around you and uses the median, so a single station in the sun does not distort the value. You do not need a Netatmo device.

1. Create a free Netatmo account and an app at <https://dev.netatmo.com/apps>. Set the app's **Redirect URI** to `https://my.home-assistant.io/redirect/oauth`.
2. In Home Assistant open **Settings → Devices & services → ⋮ → Application credentials**, add credentials for **Stadtwetter** and enter the app's client ID and client secret.
3. Add Stadtwetter (or remove and re-add it) with **Use nearby public Netatmo stations** switched on and sign in to Netatmo.

Stadtwetter requests the scope `read_station` only. It uses stations within 500 m; if there are fewer than three it widens to 1 km; if there are still fewer than three it falls back to the next source. Readings older than one hour are ignored.

## Entities

Entity IDs follow the name you chose and Home Assistant's language. The examples assume the name "Stadtwetter" and English.

### `weather.stadtwetter`

Standard weather entity with three forecast types: `daily`, `twice_daily` (day and night) and `hourly`. Extra state attributes:

| Attribute | Meaning |
|---|---|
| `temperature_source` | `netatmo_median`, `sensor`, `dwd_station` or `model` |
| `forecast_source` | `open_meteo` or `dwd_mosmix` |
| `forecast_model` | Open-Meteo model of the current hour |
| `station` | Name of the DWD station (only near one) |
| `netatmo_stations`, `netatmo_radius_m`, `netatmo_range` | Number of stations in the median, radius used, lowest and highest reading |

Forecasts carry extra keys next to the standard ones. They are passed through by `weather.get_forecasts` and the forecast subscription:

| Daily key | Meaning |
|---|---|
| `sunshine_hours` | Hours of sunshine |
| `rain_start`, `rain_end` | Main wet period of the day (ISO timestamps) or `null` |
| `confidence` | `high` (days 1-3), `medium` (4-7), `low` (from day 8) |
| `model` | Weather model the day is based on |

Hourly entries carry `sunshine_minutes`.

#### Day and night (`twice_daily`)

One entry per day (sunrise to sunset) and one per night (sunset to the next sunrise), starting with the current one. Each has its own symbol, so you can show "tonight" with a clear sky or rain from 22:00 even when the day is sunny.

| Key | Meaning |
|---|---|
| `is_daytime` | `true` for the day, `false` for the night |
| `datetime`, `end` | Start and end of the period (sunrise or sunset) |
| `temperature` | High of a day, low of a night |
| `templow` | Low of the period |
| `sunshine_hours`, `rain_start`, `rain_end`, `confidence`, `model` | As in the daily forecast; nights have 0 sunshine hours |

```yaml
# Example: sunshine hours for tomorrow as a template sensor
template:
  - triggers:
      - trigger: time_pattern
        minutes: "/30"
    actions:
      - action: weather.get_forecasts
        target:
          entity_id: weather.stadtwetter
        data:
          type: daily
        response_variable: forecast
    sensor:
      - name: Sunshine tomorrow
        unit_of_measurement: h
        state: "{{ forecast['weather.stadtwetter'].forecast[1].sunshine_hours }}"
```

### `sensor.stadtwetter_rain_nowcast`

State: `dry`, `rain_soon` or `raining`.

| Attribute | Meaning |
|---|---|
| `starts_in_min` | Minutes until rain starts (`0` while raining, `null` if dry) |
| `ends_in_min` | Minutes until it stops (while raining) |
| `now_mm_h`, `max_mm_h` | Intensity now and peak within the series |
| `values` | Intensity in mm/h per step, starting with the current step |
| `start`, `interval_min` | Time of the first value and step width (5 with radar, 15 with model data) |
| `source` | `dwd_radar` or `open_meteo` |

### `sensor.stadtwetter_data_status` (diagnostic)

`ok`, `stale` (a service failed, old values are kept), `fallback` (MOSMIX replaces Open-Meteo) or `failed`. Attributes show source, time and error per data source.

### `sensor.stadtwetter_suspicious_netatmo_stations` (diagnostic, with Netatmo)

Number of stations that are frequently off. The `stations` attribute lists every station that went into the median:

| Key | Meaning |
|---|---|
| `station` | Last characters of the station id |
| `distance_m`, `direction` | Where to find it on the Netatmo map |
| `readings` | Number of readings counted |
| `mean_deviation`, `mean_deviation_day`, `mean_deviation_night` | Average difference to the median in K |
| `outlier_share` | Share of readings at least 1.5 K off |
| `verdict` | `insufficient_data` (fewer than 36 readings), `ok` or `suspicious` |

A station counts as suspicious when at least 30 % of its readings are outliers or when it is at least 1 K off on average, by day or by night. Too warm during the day usually means direct sun, too warm at night a house wall. The statistics survive restarts. Suspicious stations are reported, not excluded: the median already limits their influence.

## How the daily symbol is chosen

The daily symbol answers "what will my day be like", so only hours between sunrise and sunset count. The night is not lost: it has its own symbol in the `twice_daily` forecast, every hour has its own symbol in the `hourly` forecast, and rain at night shows up in `rain_start` / `rain_end` of the day.

1. Thunderstorm in any daylight hour → thunderstorm.
2. Precipitation in at least 3 daylight hours of 0.2 mm or more, or light precipitation during half of the day with at least 1 mm in total → rain, snow or sleet; "pouring" from 10 mm per day.
3. Fog in at least half of the daylight hours → fog. An hour with a fog code but sunshine for at least a quarter of it does not count as foggy.
4. Otherwise by the share of possible sunshine: 60 % and more is sunny, 25 % and more partly cloudy, below that cloudy.

Less rain than in rule 2 leaves the symbol alone and shows up as `rain_start` / `rain_end` instead. All limits are options.

Nights follow the same order (thunderstorm, precipitation, fog), then the average cloud cover decides: below 30 % clear, below 70 % partly cloudy, otherwise cloudy.

## When a service is down

| Source | Values kept for | Then |
|---|---|---|
| Open-Meteo | 2 h | MOSMIX near a DWD station, otherwise kept up to 6 h |
| DWD station | 1 h | model values |
| DWD radar | 15 min | model nowcast |
| Netatmo | 30 min | your sensor, DWD station or model |

If Netatmo rejects the token, Home Assistant asks you to sign in again.

## Privacy

- Open-Meteo and Bright Sky receive your coordinates rounded to two decimals (about 1 km). No account, no key.
- Netatmo receives a bounding box of about 2 × 2 km around your location, together with your access token.
- Nothing else leaves your Home Assistant. Station ids of other people's Netatmo stations are stored locally for the statistics and shown shortened.

## Limitations

- Station measurements and radar are only available near DWD stations, in practice in Germany.
- Whether a rule-based symbol fits your climate is a matter of tuning. The defaults were chosen for Central Europe.
- The forecast is only as good as the models. Days marked `low` confidence are a trend, not a plan.
- Open-Meteo's free API is for non-commercial use.

## Data sources and licences

- [Open-Meteo](https://open-meteo.com): weather model data, CC BY 4.0, free for non-commercial use.
- [Deutscher Wetterdienst](https://www.dwd.de) open data via [Bright Sky](https://brightsky.dev).
- [Netatmo](https://dev.netatmo.com) public weather data, subject to the Netatmo Connect terms.

Stadtwetter is not affiliated with any of them.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/pytest -q
.venv/bin/ruff check .
```

The tests run against recorded responses in `tests/fixtures` (Berlin for the DWD case, Vienna for the case without DWD; the Netatmo data is synthetic). The logic in `custom_components/stadtwetter/core` has no Home Assistant imports.

Issues and pull requests are welcome.

## Licence

[MIT](LICENSE)

---

## Deutsch

Stadtwetter liefert Wetter für Home Assistant, das zum Tag passt:

- **Tagessymbol nach eigener Regel:** Es zählen nur die Stunden zwischen Sonnenauf- und -untergang. Nachtregen macht keinen Regentag, ein kurzer Schauer verdeckt keinen Sonnentag. Stattdessen steht dabei, wann es regnet.
- **Vorhersage** von Open-Meteo, 7 Tage stündlich, Tag und Nacht getrennt mit je eigenem Symbol, und etwa 15 Tage täglich, mit Sonnenstunden, Regenfenster und Sicherheit. Das Wettermodell ist wählbar.
- **Regenvorschau** für die nächsten zwei Stunden. In Deutschland aus dem DWD-Regenradar (5-Minuten-Schritte), sonst aus Modellwerten.
- **Messwerte statt Modellwerte** für das Wetter im Moment, wo eine DWD-Station in der Nähe ist.
- **Temperatur aus der Nachbarschaft** (optional): Median der öffentlichen Netatmo-Stationen im Umkreis von 500 m, dazu eine Auswertung, welche Station oft danebenliegt.

Einrichtung: über den Marketplace (HACS) dieses Repository als eigene Quelle hinzufügen, installieren, neu starten und unter **Einstellungen → Geräte & Dienste** die Integration „Stadtwetter" hinzufügen. Für Netatmo vorher unter <https://dev.netatmo.com/apps> eine kostenlose App anlegen (Redirect URI `https://my.home-assistant.io/redirect/oauth`) und deren Client-ID und Secret als Anwendungszugangsdaten für Stadtwetter eintragen.

Datenschutz: An Open-Meteo und Bright Sky gehen nur auf etwa 1 km gerundete Koordinaten, an Netatmo ein Rechteck von etwa 2 × 2 km um den Ort.

Die Oberfläche der Integration ist auf Deutsch übersetzt. Die ausführliche Beschreibung steht oben auf Englisch.
