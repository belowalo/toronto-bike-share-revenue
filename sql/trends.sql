-- Render missing weeks explicitly in the frontend when looking at one station.
WITH weekly AS (
    SELECT date_trunc('week', service_date)::DATE AS week,
           sum(casual_trips)::BIGINT AS casual_trips,
           sum(member_trips)::BIGINT AS member_trips
    FROM mart_station_daily
    WHERE service_date >= DATE '2024-01-01' AND service_date < DATE '2025-12-29'
    GROUP BY week
)
SELECT *, round(avg(casual_trips) OVER (ORDER BY week
           ROWS BETWEEN 3 PRECEDING AND CURRENT ROW), 1) AS casual_four_week_average
FROM weekly
ORDER BY week
