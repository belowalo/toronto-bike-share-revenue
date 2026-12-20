SELECT station_id, sum(casual_trips)::BIGINT AS casual, sum(member_trips)::BIGINT AS member
FROM mart_station_daily
WHERE service_date >= DATE '2025-06-02' AND service_date < DATE '2025-09-01'
GROUP BY station_id
ORDER BY station_id
