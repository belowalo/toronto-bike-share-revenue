-- Run on complete June–August 2025 weeks. Match candidate stations to
-- untreated stations before launch using pre-pilot trends, geography and capacity.
WITH weekly AS (
    SELECT date_trunc('week', service_date)::DATE AS week, station_id,
           any_value(station_name ORDER BY service_date DESC) AS station_name,
           sum(casual_trips) AS casual_trips, sum(member_trips) AS member_trips,
           count(*) FILTER (WHERE casual_trips + member_trips > 0) AS active_days
    FROM mart_station_daily
    WHERE service_date >= DATE '2025-06-02' AND service_date < DATE '2025-09-01'
    GROUP BY week, station_id
), periods AS (
    SELECT station_id,
           any_value(station_name ORDER BY week DESC) AS station_name,
           count(*) FILTER (WHERE active_days >= 4) AS regular_weeks,
           sum(casual_trips)::BIGINT AS casual_trips,
           sum(member_trips)::BIGINT AS member_trips,
           round(sum(casual_trips) / 13.0, 1) AS weekly_casual,
           round(sum(casual_trips) / nullif(sum(casual_trips + member_trips), 0), 4) AS casual_share
    FROM weekly
    GROUP BY station_id
    HAVING regular_weeks >= 10
)
SELECT row_number() OVER (ORDER BY weekly_casual DESC, casual_trips DESC, station_id) AS rank, *
FROM periods
ORDER BY rank
