# Running Reroute: collector, deployment and performance

The README covers a local start. This page is for running the collector for real, putting the app behind nginx on a small server, and what the API does to stay cheap.

## Importing the real timetable

A fresh `docker compose up` loads a small fictional demo network, so the app works with no import. To import the current Warsaw bus and tram timetable (about 100 MB, cached under `data/`; 3 to 4 minutes):

```bash
docker compose exec backend python -m app.import_gtfs
```

Databases imported by an older version need this import again (the API answers 503 with a hint until then). Repeat imports reuse the cached archive; pass `--force-download` for the latest version or `--file` for a local archive. Re-importing replaces only the real network and keeps the demo network. Every API response carries `data_mode` (`demo` or `live`) and a source notice.

## Collector

`docker compose up` also starts the `collector`: a separate process that polls the GTFS-Realtime vehicle and alert feeds every 20 s and records every vehicle observation, the stop arrivals derived from them and service alerts. It serves `/healthz` and Prometheus `/metrics` on port 9100 inside the container. Without a collector the API polls the feed itself, so a plain `db + backend` start still works.

A feed that answers but carries no vehicles, or a snapshot older than 10 minutes, records nothing. The collector logs a warning when that starts, every 30 minutes while it lasts and when it ends, and exports `feed_stale` and `polls_stale_total`. (A stretch like that on 4 November 2026 went unnoticed for 34 hours, which is why that day is missing from the model's data.)

Settings (environment):

| variable | default | meaning |
| --- | --- | --- |
| `POLL_INTERVAL_S` | 20 | seconds between polls |
| `OBSERVATION_RETENTION_DAYS` | 7 | raw vehicle observations |
| `ARRIVAL_RETENTION_DAYS` | 90 | derived stop arrivals, about 220 MB a day; use 60 on a 40 GB disk |
| `RAW_ARCHIVE_DIR` | unset | also keep gzipped raw snapshots there |
| `STORE_UNMATCHED` | on | also store observations of vehicles that match no trip |
| `SCHEDULE_REFRESH_HOURS` | 24 | re-import the static timetable in a child process once it is older than this, because realtime trip ids stop matching an old timetable within days; 0 turns it off |

Replay archived snapshots (`<dir>/<YYYY-MM-DD>/v_<HHMMSS>.pb.gz`, UTC); repeated runs continue after the last processed file:

```bash
docker compose run --rm -v ~/reroute-data/raw:/raw collector python -m app.collector backfill --raw-dir /raw
```

Export training rows for another model: `python -m app.features export --from 2026-10-13 --to 2026-10-20 --out rows.jsonl`. The delay model itself is trained from the arrival table directly (see the [model card](model-card.md)); `PREDICTOR=package.module:ClassName` plugs in any other predictor (see `backend/app/predict.py`).

## Migrations

Schema changes are plain SQL files in `backend/app/migrations/`, applied at start-up and by `python -m app.migrate`. The one exception is the BRIN index on `stop_arrival_events(actual_at)` that the delay model's live inputs use: `app.migrate` builds it in code, per partition and `CONCURRENTLY`, so the collector keeps writing while it builds (checked with 4 million rows and inserts running: longest insert 25 ms). Roll it back with `python -m app.migrate --drop-arrival-time-index`.

## Deployment on a small server

`docker-compose.prod.yml` runs nginx (serving the built frontend and proxying `/api`), the API, the collector and Postgres; only port 80 is published.

```bash
echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)" > .env
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec api python -m app.import_gtfs
```

Plan for 2 vCPU, 4 GB RAM and 40 GB of disk (arrival retention defaults to 60 days there).

The public instance runs behind an existing nginx on a home server instead, with the three files in `deploy/termux/`:

- `nginx-http.conf` (http block): per-visitor `limit_req` zones keyed on `CF-Connecting-IP`. It does not set `limit_req_status`, so it does not change the status code of other sites on the same nginx.
- `nginx-location.conf` (inside the host's server block): `limit_req_status 429` for this host only; a strict zone (1 request/s, burst 5) for the endpoints that cost real work (`/api/punctuality`, `/api/stops/{id}/departures`, `/api/vehicles/...`, `/api/predictions`) and a general zone for the rest of `/api/`; `Cache-Control` (`index.html` no-cache, hashed `/assets/` immutable for a year, icons for a day, no caching of 404s); a real 404 for `/robots.txt` and `/.well-known/` instead of the SPA page. The `location /` SPA fallback stays in your own server block.
- `nginx-headers.conf`: Content-Security-Policy, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy` (geolocation allowed for the site itself, for "Stops near me"). The CSP allows exactly what the app loads (its own scripts and styles, Google Fonts, OpenFreeMap tiles and glyphs, MapLibre's blob worker); it was checked against the production build in Chromium. It is included at server level and again in every location that sets its own `add_header`, because nginx drops inherited headers there. Replace `/path/to/reroute` in the `include` lines with the checkout's absolute path.

The configuration was checked with `nginx -t` and with curl against a running nginx (headers, 404s, 429 after the burst).

## How the API keeps requests cheap

- `/api/network` is serialised and gzipped once per imported timetable, with the overview's route shapes simplified to about a metre (2.4 MB gzipped became 0.6 MB for Warsaw; the line view still gets the full shape), and sent with an ETag, so a returning visitor gets a 304.
- `/api/punctuality` accepts at most 360 minutes, sums windows over an hour in 5-minute steps in SQL and caches each answer for 60 s.
- Departures predict only the rows that can still be shown; `/api/vehicles` reuses its serialised body for the same poll (at most 10 s).
- The delay odds (`GET /api/stops/{id}/odds`) read a materialised view, `stop_delay_odds`, that the collector refreshes once a night in a background thread, so a request reads a few hundred precomputed rows. Polish public holidays count as Sundays, because ZTM runs its Sunday timetable on them (migration 0006).
- Every request statement is cancelled after `DB_STATEMENT_TIMEOUT_MS` (5000) and waits at most `DB_POOL_TIMEOUT_S` (5) for a connection; both end as `503` with `Retry-After`. Migrations, the collector, the timetable import and the training export use a separate engine without the statement timeout.
- When the real timetable is loaded but no vehicle positions arrive, `/api/vehicles` answers with no vehicles, `feed_outage: true` and a notice saying so; fictional demo vehicles appear only on a demo installation.

## Performance

Measured on the real Warsaw timetable (314 lines, 7,241 stops, 282,430 trips over 9 service days) with about 1,900 live vehicles, local PostGIS in Docker, with `backend/scripts/benchmark_live.py --runs 100 --seed 7`:

| request | p50 | p95 |
| --- | --- | --- |
| stop departures, random stops (whole station) | 29 ms | 53 ms |
| stop departures, 20 busiest interchanges | 62 ms | 108 ms |
| stop search | 15 ms | 20 ms |
| line detail (shape and stops) | 13 ms | 22 ms |
| line vehicles | 12 ms | 19 ms |
| all vehicles | 70 ms | 139 ms |
| vehicle detail | 14 ms | 21 ms |

Departure lookups use `pattern_stops(stop_id)`, `trip_schedules(pattern_id, service_date)` and the trip primary key, and read the departure time with `split_part` in SQL. Collector: about 86 MiB RSS and 0.14 s per poll; observations take about 146 B a row (about 6.5 million rows and 0.95 GB a day, measured live), arrival events about 170 B a row (about 220 MB a day).
