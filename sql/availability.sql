-- Hourly observations are a sample of station conditions, not outage durations.
WITH observations AS (
    SELECT * FROM read_json(?, format = 'newline_delimited',
        columns = {station_id: 'VARCHAR', slot: 'TIMESTAMPTZ', captured_at: 'TIMESTAMPTZ',
                   local_date: 'DATE', local_hour: 'INTEGER', available: 'INTEGER',
                   renting: 'BOOLEAN', fresh: 'BOOLEAN'})
    WHERE slot >= ?::TIMESTAMPTZ - INTERVAL 28 DAY
), feed AS (
    SELECT epoch_ms(max(captured_at)) AS latest_snapshot, epoch_ms(min(captured_at)) AS first_snapshot,
           count(DISTINCT slot) AS snapshots,
           count(DISTINCT slot) FILTER (WHERE local_hour BETWEEN 7 AND 21) AS target_snapshots
    FROM observations
), station AS (
    SELECT station_id,
           count(*) FILTER (WHERE available = 0) AS empty_hours,
           count(*) AS valid_hours, count(DISTINCT local_date) AS valid_days
    FROM observations
    WHERE local_hour BETWEEN 7 AND 21 AND renting AND fresh
    GROUP BY station_id
), demand AS (
    SELECT station_id::VARCHAR AS station_id, station_name, rank AS summer_rank, weekly_casual,
           1 - percent_rank() OVER (ORDER BY weekly_casual DESC) AS demand_percentile
    FROM read_csv(?, header = true)
), candidate AS (
    SELECT demand.*, coalesce(empty_hours, 0) AS empty_hours,
           coalesce(valid_hours, 0) AS valid_hours, coalesce(valid_days, 0) AS valid_days,
           empty_hours::DOUBLE / nullif(valid_hours, 0) AS empty_share, feed.*,
           coalesce(valid_hours >= 40 AND valid_days >= 7
                    AND valid_hours >= 0.7 * target_snapshots, false) AS eligible
    FROM demand CROSS JOIN feed LEFT JOIN station USING (station_id)
), ranked AS (
    SELECT station_id, row_number() OVER (
        ORDER BY (demand_percentile + empty_percentile) DESC, empty_share DESC, summer_rank
    ) AS availability_rank
    FROM (
        SELECT *, 1 - percent_rank() OVER (ORDER BY empty_share DESC) AS empty_percentile
        FROM candidate WHERE eligible
    )
)
SELECT candidate.*, ranked.availability_rank
FROM candidate LEFT JOIN ranked USING (station_id)
ORDER BY ranked.availability_rank NULLS LAST, summer_rank
