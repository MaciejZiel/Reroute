-- The kind of day the delay odds are counted by. Public holidays count as Sundays: ZTM runs its
-- "Sundays and holidays" timetable on them, so 11 November is counted with the Sundays, not with
-- the Wednesday it fell on. The Warsaw GTFS cannot say this itself: every service in it runs on
-- exactly one date, so calendar_dates.txt names dates, not kinds of day.

-- Easter Sunday of a year (anonymous Gregorian algorithm). mod() rather than the percent sign,
-- which the driver would read as a placeholder.
CREATE OR REPLACE FUNCTION easter_sunday(y integer) RETURNS date
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    a integer := mod(y, 19);
    b integer := y / 100;
    c integer := mod(y, 100);
    h integer;
    l integer;
    m integer;
BEGIN
    h := mod(19 * a + b - b / 4 - (b - (b + 8) / 25 + 1) / 3 + 15, 30);
    l := mod(32 + 2 * mod(b, 4) + 2 * (c / 4) - h - mod(c, 4), 7);
    m := (a + 11 * h + 22 * l) / 451;
    RETURN make_date(y, (h + l - 7 * m + 114) / 31, mod(h + l - 7 * m + 114, 31) + 1);
END
$$;

-- Statutory public holidays in Poland (ustawa o dniach wolnych od pracy). Easter Sunday and
-- Pentecost are Sundays anyway; Christmas Eve is a holiday from 2025.
CREATE OR REPLACE FUNCTION is_public_holiday(d date) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT to_char(d, 'MM-DD') IN (
               '01-01', '01-06', '05-01', '05-03', '08-15', '11-01', '11-11', '12-25', '12-26'
           )
        OR (to_char(d, 'MM-DD') = '12-24' AND EXTRACT(YEAR FROM d) >= 2025)
        OR d - easter_sunday(EXTRACT(YEAR FROM d)::integer) IN (1, 60)
$$;

CREATE OR REPLACE FUNCTION service_day_type(d date) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN is_public_holiday(d) OR EXTRACT(ISODOW FROM d) = 7 THEN 'sunday'
        WHEN EXTRACT(ISODOW FROM d) = 6 THEN 'saturday'
        ELSE 'weekday'
    END
$$;

-- Same counts as 0005, with the kind of day from service_day_type. Built empty: the collector
-- sees an unpopulated view and recounts it on its next tick.
DROP MATERIALIZED VIEW IF EXISTS stop_delay_odds;
CREATE MATERIALIZED VIEW stop_delay_odds AS
WITH recent AS (
    SELECT line, stop_id, delay_s, service_date,
           (scheduled_at AT TIME ZONE 'Europe/Warsaw') AS local_at
    FROM stop_arrival_events
    WHERE service_date > (now() AT TIME ZONE 'Europe/Warsaw')::date - 28
)
SELECT line, stop_id,
       service_day_type(local_at::date) AS day_type,
       EXTRACT(HOUR FROM local_at)::smallint AS hour,
       count(*)::int AS n,
       count(DISTINCT service_date)::smallint AS days,
       count(*) FILTER (WHERE delay_s > 180)::int AS late3,
       count(*) FILTER (WHERE delay_s > 300)::int AS late5,
       count(*) FILTER (WHERE delay_s < -60)::int AS early1,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY delay_s)::int AS median_s,
       percentile_disc(0.9) WITHIN GROUP (ORDER BY delay_s)::int AS p90_s,
       min(service_date) AS first_day,
       max(service_date) AS last_day
FROM recent
GROUP BY 1, 2, 3, 4
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS ux_stop_delay_odds
    ON stop_delay_odds (stop_id, line, day_type, hour);
