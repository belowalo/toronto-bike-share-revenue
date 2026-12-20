SELECT station_id,
       count(*) FILTER (WHERE rider_type = 'casual') AS casual,
       count(*) FILTER (WHERE rider_type = 'member') AS member
FROM fact_trip
WHERE service_date >= DATE '2025-06-02' AND service_date < DATE '2025-09-01'
GROUP BY station_id
ORDER BY station_id
