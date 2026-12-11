<p align="center">
  <img src="docs/logo.svg" width="72" height="72" alt="Reroute logo">
</p>

<h1 align="center">Reroute</h1>

<p align="center">
  <a href="https://reroute.maciejzielinski.dev">Live app</a> · <a href="https://status.maciejzielinski.dev">Status</a> · <a href="docs/model-card.md">Model card</a>
</p>

<p align="center">
  <a href="https://github.com/MaciejZiel/Reroute/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/MaciejZiel/Reroute/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-green"></a>
</p>

Reroute is a live map of Warsaw's trams and buses for one question: is my tram or bus coming, and is it late? It runs at <https://reroute.maciejzielinski.dev> on a home server.

Warsaw's realtime feed publishes vehicle positions, but no delays and no arrival predictions. Reroute works out each vehicle's delay from its position against the timetable, records every stop it passes, and trains a small model on those records that predicts the delay at the next 1 to 12 stops, with an 80% range and a one-line reason.

<p align="center">
  <img src="docs/assets/demo.gif" alt="Reroute: search a stop, see live departures with delays, open a line and watch its vehicles on the map" width="860">
</p>

## How it works

- A collector polls the GTFS-Realtime feed every 20 s, projects each vehicle onto its trip's stops and stores the observations and the derived stop arrivals in PostgreSQL with PostGIS (about 220 MB of arrivals a day, kept 90 days).
- A FastAPI backend serves stops, departures, lines, vehicles, punctuality and predictions; a React and MapLibre frontend draws them. You pick a stop and get the next departures with delays, a line and get its route and vehicles, a vehicle and get its next stops.
- The delay model is LightGBM quantile regression, trained on my laptop and exported to a JSON file that about 200 lines of pure Python evaluate on the server, so the API needs no ML libraries. Where it must not answer (a stale vehicle report, more than 12 stops ahead) the server falls back to "the current delay persists" and the app says so.
- A "chance of a delay" view per stop and line is plain counting over the last 28 days of recorded arrivals, no model.

<p align="center">
  <img src="docs/screenshots/model-panel.png" width="860" alt="Reroute's About the model panel over a light map of Warsaw: the model version, its training and test windows, mean errors of 69.6 s for the current delay persisting, 67.7 s for the scaled baseline, 66.4 s for a linear model and 59.6 s for the model, and how often the 80% range held">
</p>

<p align="center"><sub>The "About the model" panel with the committed model's card. Taken locally with the API mocked, so the map shows no vehicles.</sub></p>

## The model result

I recorded 11 service days, 26 October to 6 November 2026: 7.1 million stop arrivals. 4 November is missing: the feed answered every poll but carried no vehicles from Tuesday 22:00 to Thursday 08:00. The split is by time only. The model was trained on 26 October to 2 November (a weekend and All Saints' Day included), 3 November was held out for early stopping, Thursday morning calibrated the range and picked the best baseline, and every number below comes from the last 23 hours (Thursday 5 November 13:00 to Friday 6 November 11:58), which the model never saw.

| predictor | mean absolute error |
| --- | --- |
| gradient-boosted trees (the model) | 59.6 s |
| ridge regression on the same features | 66.4 s |
| the current delay persists, scaled on the calibration window (best baseline) | 67.7 s |
| the current delay persists (what the server falls back to) | 69.6 s |

The model's error is 11.9% lower than the best baseline's (bootstrap interval 11.6% to 12.3%, resampling clusters of one line and 15 minutes) and 14.3% lower than plain persistence. Its 80% range held 79.6% of the time, but only about 77% in the rush hours. The server serves a model by default only if it beats the best baseline by at least 5% with the whole bootstrap interval above zero, and its 80% range holds within 3 points of 80% on the test window; this one passed.

What these numbers do not show:

- It is one test window of 23 hours, from Thursday afternoon to Friday noon. There is no winter, no school holiday and no weather in the data.
- All three quantile heads ran the full 400-round cap; early stopping never fired. I capped the trees because the server walks every tree for each explained prediction, so the cap, not the data, set the model's size.
- The model under-predicts how much later vehicles get along a trip (bias -14 s). A previous model trained on three times less data scored the same on the same predictions (57.9 s against 57.8 s); more of the same days narrowed the range, not the error.
- In a simulated "when do I leave for the stop" check the model's passenger misses fewer vehicles and waits 8 to 11% less than one following persistence, about 10 seconds per trip ([table](docs/ml/decisions.md)).

The [model card](docs/model-card.md) has the data gaps, every baseline, calibration by hour, the check of the previous model on eight days it never saw, explainability and how to retrain. The same card is served at `/api/model` and shown in the app.

## Run it locally

```bash
cp .env.example .env
docker compose up --build
```

The app is at http://localhost:5173 and the API docs at http://localhost:8000/docs. A small fictional demo network loads on first start, so this works offline. `docker compose exec backend python -m app.import_gtfs` imports the real Warsaw timetable (about 100 MB, 3 to 4 minutes).

Tests:

```bash
cd backend
uv sync --frozen --extra dev --extra ml
uv run --frozen ruff check . && uv run --frozen ruff format --check .
uv run --frozen pytest -q    # database tests skip unless TEST_DATABASE_URL points at a PostGIS database named *_test (it is wiped)

cd ../frontend
npm ci
npm run lint && npm test && npm run build
npm run e2e                  # Playwright, API mocked
```

CI runs all of it against a PostGIS service. The `ml` extra (numpy and LightGBM) is only for training and the ML tests; the server does not install it. Retraining (`make ml-pull`, `ml-frozen`, `ml-train`, `ml-test`) is described in the [model card](docs/model-card.md#retraining).

## Architecture

```mermaid
flowchart LR
    GTFS[(ZTM GTFS archive<br/>mkuran.pl)] -->|python -m app.import_gtfs| DB
    RT[(GTFS-Realtime<br/>vehicles.pb, alerts.pb)] -->|gtfs-rt-kit, every 20 s| COL[collector<br/>python -m app.collector]
    RAW[(raw .pb.gz snapshots)] -->|backfill| COL
    COL -->|observations, arrival events,<br/>vehicle_latest, alerts| DB[(PostgreSQL + PostGIS)]
    DB --> API[FastAPI<br/>/api/stops /api/lines<br/>/api/vehicles /api/predictions<br/>/api/punctuality]
    API --> WEB[React + MapLibre GL]
```

Backend: Python 3.12, FastAPI, SQLAlchemy 2, GeoAlchemy2, Shapely and [gtfs-rt-kit](https://github.com/MaciejZiel/gtfs-rt-kit). Database: PostgreSQL 16 with PostGIS 3.5, daily and monthly partitions. Frontend: React 19, TypeScript, Vite, MapLibre GL with a light and a dark basemap drawn from OpenFreeMap vector tiles.

Some decisions that shaped it:

- A delay is the observation time minus the scheduled time interpolated at the vehicle's projection onto its trip's stops. Trip ids embed the service date, so a vehicle maps to exactly one stored timetable. All instants are computed in UTC from the service day's origin, so after-midnight trips and the 23- and 25-hour DST days come out right. A vehicle more than 250 m from its trip, waiting at the first stop or outside -15 to +90 min gets no delay instead of a guess.
- Observations (every new position, kept 7 days) and arrival events (when a vehicle passed each stop, kept 90 days) are separate tables. Arrival derivation is one pure function shared by the live loop and the backfill.
- A stop panel covers every platform with the same name within 400 m.
- Departures and the vehicle view go through a `Predictor` interface, so the model replaced the baseline without changing the API.

More detail: [docs/design.md](docs/design.md) (data model, retention, collector, the prediction seam), [docs/operations.md](docs/operations.md) (collector settings, backfill, nginx deployment, how the API keeps requests cheap, benchmarks) and [docs/model-card.md](docs/model-card.md).

## Limitations

- The feed can carry stale or ghost vehicles; a position older than 3 minutes gets no delay.
- Delays use straight lines between stops rather than the route shape, dwell times are not modelled, and arrival times are interpolated between reports about 30 s apart. The model is scored against these derived times, not a ground-truth feed.
- The departure from the first stop is not recorded (the layover hides it).
- The model has no calendar input. Hour and weekday features exist but are switched off: with one recorded weekend they would memorise single days.

## Data and attribution

- Warsaw schedules, routes and stops are provided by ZTM Warsaw in GTFS, distributed by Mikołaj Kuranowski: <https://mkuran.pl/gtfs/>. The feed's `attributions.txt` is retained and exposed by the API.
- Live positions are published by Miasto Stołeczne Warszawa and distributed as GTFS-Realtime by Mikołaj Kuranowski: <https://mkuran.pl/gtfs/>. The app shows the feed timestamp and links the city source; no API key is required. The test fixtures contain a short trimmed recording of this feed and the matching ZTM timetables, with the same attribution.
- Base map: vector tiles from [OpenFreeMap](https://openfreemap.org) (free public instance, no API key, attribution shown on the map), © [OpenMapTiles](https://www.openmaptiles.org/), data © OpenStreetMap contributors (ODbL). The light and dark styles are drawn in `frontend/src/basemap.ts`; to self-host the tiles, point `url` and `glyphs` there at your own instance.

## Licence

MIT License, see [LICENSE](LICENSE). Transit data fetched from the GTFS feeds remains subject to the terms of its source.
