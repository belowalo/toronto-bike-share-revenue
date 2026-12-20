WITH validated AS (
    SELECT *, started_at::DATE AS service_date,
           CASE WHEN coalesce(trip_id, 0) <= 0 THEN 'invalid_trip_id'
                WHEN coalesce(station_id, 0) <= 0 THEN 'invalid_start_station'
                WHEN rider_type IS NULL THEN 'unknown_rider_type' END AS invalid_reason
    FROM read_parquet(?, hive_partitioning = false)
), ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY trip_id, invalid_reason
        ORDER BY started_at, station_id, rider_type, station_name,
                 raw_trip_id, raw_station_id, raw_start, raw_rider
    ) AS copy_number
    FROM validated
)
SELECT *, coalesce(invalid_reason,
                   CASE WHEN copy_number > 1 THEN 'duplicate_trip_id' END) AS rejection
FROM ranked
