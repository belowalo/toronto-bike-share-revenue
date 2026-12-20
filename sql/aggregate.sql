SELECT service_date, station_id,
       any_value(station_name ORDER BY started_at DESC, trip_id DESC) AS station_name,
       count(*) FILTER (WHERE rider_type = 'casual') AS casual_trips,
       count(*) FILTER (WHERE rider_type = 'member') AS member_trips
FROM fact_trip
WHERE service_date >= ? AND service_date < ?
GROUP BY service_date, station_id
