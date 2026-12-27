\set ON_ERROR_STOP on
\pset pager off
\pset footer off

BEGIN;
SELECT version();
SELECT current_setting('temp_buffers') AS temp_buffers,
       current_setting('work_mem') AS work_mem;

CREATE TEMP TABLE date_bench_application (
    id bigint PRIMARY KEY,
    offer_id bigint NOT NULL,
    status varchar(24) NOT NULL,
    submitted_at timestamptz
);

INSERT INTO date_bench_application (id, offer_id, status, submitted_at)
SELECT n, (n - 1) % 58 + 1,
       (ARRAY['submitted', 'verified', 'qualified', 'confirmed', 'draft'])[
           ((n - 1) / 58) % 5 + 1
       ],
       CASE WHEN ((n - 1) / 58) % 5 <> 4
            THEN TIMESTAMPTZ '2027-10-01 00:00:00+00' + n * INTERVAL '6 seconds'
       END
FROM generate_series(1, 580000) AS source(n);

-- Cztery rekordy na granicach doby lokalnej. Niedziela zmiany czasu ma 25 godzin.
INSERT INTO date_bench_application VALUES
    (580001, 21, 'submitted', TIMESTAMPTZ '2027-10-30 21:59:59.999999+00'),
    (580002, 21, 'submitted', TIMESTAMPTZ '2027-10-30 22:00:00+00'),
    (580003, 21, 'submitted', TIMESTAMPTZ '2027-10-31 22:59:59.999999+00'),
    (580004, 21, 'submitted', TIMESTAMPTZ '2027-10-31 23:00:00+00');

-- Taka sama kolejność kluczy jak w istniejącym indeksie application_queue.
CREATE INDEX date_bench_queue ON date_bench_application (offer_id, status, submitted_at);
ANALYZE date_bench_application;

CREATE TEMP VIEW date_filter_before AS
SELECT id, submitted_at
FROM date_bench_application
WHERE offer_id = 21 AND status = 'submitted'
  AND (submitted_at AT TIME ZONE 'Europe/Warsaw')::date = DATE '2027-10-31';

CREATE TEMP VIEW date_filter_after AS
SELECT id, submitted_at
FROM date_bench_application
WHERE offer_id = 21 AND status = 'submitted'
  AND submitted_at >= (TIMESTAMP '2027-10-31 00:00:00' AT TIME ZONE 'Europe/Warsaw')
  AND submitted_at <  (TIMESTAMP '2027-11-01 00:00:00' AT TIME ZONE 'Europe/Warsaw');

\echo 'Zbiór testowy i równoważność wyników'
SELECT (SELECT count(*) FROM date_bench_application) AS zgłoszenia,
       (SELECT count(*) FROM date_filter_before) AS przed,
       (SELECT count(*) FROM date_filter_after) AS po,
       (SELECT count(*) FROM (
           (TABLE date_filter_before EXCEPT ALL TABLE date_filter_after)
           UNION ALL
           (TABLE date_filter_after EXCEPT ALL TABLE date_filter_before)
       ) AS differences) AS różnice;

SELECT id, submitted_at AT TIME ZONE 'Europe/Warsaw' AS czas_lokalny,
       id IN (SELECT id FROM date_filter_after) AS należy_do_doby
FROM date_bench_application
WHERE id > 580000
ORDER BY id;

DO $check$
BEGIN
    IF EXISTS (
        (TABLE date_filter_before EXCEPT ALL TABLE date_filter_after)
        UNION ALL
        (TABLE date_filter_after EXCEPT ALL TABLE date_filter_before)
    ) THEN
        RAISE EXCEPTION 'Warianty zwracają różne dane';
    END IF;
    IF (SELECT array_agg(id ORDER BY id) FROM date_filter_after WHERE id > 580000)
       IS DISTINCT FROM ARRAY[580002,580003]::bigint[] THEN
        RAISE EXCEPTION 'Niezgodność na granicy doby lokalnej';
    END IF;
END
$check$;

\echo 'Przed: funkcja na kolumnie czasu'
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM date_filter_before ORDER BY submitted_at, id;

\echo 'Po: zakres na kolumnie czasu'
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM date_filter_after ORDER BY submitted_at, id;

CREATE TEMP TABLE date_bench_measurement (variant text, runtime_ms float8, plan_cost float8);
DO $measure$
DECLARE
    repetition integer;
    views text[];
    source_view text;
    plan_data json;
BEGIN
    FOR repetition IN 1..11 LOOP
        views := CASE WHEN repetition % 2 = 0
                 THEN ARRAY['date_filter_after', 'date_filter_before']
                 ELSE ARRAY['date_filter_before', 'date_filter_after']
                 END;
        FOREACH source_view IN ARRAY views LOOP
            EXECUTE format(
                'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '
                'SELECT * FROM pg_temp.%I ORDER BY submitted_at, id',
                source_view
            ) INTO plan_data;
            IF repetition > 2 THEN
                INSERT INTO date_bench_measurement
                VALUES (source_view,
                        (plan_data->0->>'Execution Time')::float8,
                        (plan_data->0->'Plan'->>'Total Cost')::float8);
            END IF;
        END LOOP;
    END LOOP;
END
$measure$;

\echo 'Mediana po rozgrzewce; koszt planera nie ma jednostki czasu'
SELECT variant, count(*) AS próby,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY runtime_ms))::numeric, 3)
           AS mediana_ms,
       round(min(plan_cost)::numeric, 2) AS koszt_całkowity
FROM date_bench_measurement
GROUP BY variant
ORDER BY variant DESC;

ROLLBACK;
