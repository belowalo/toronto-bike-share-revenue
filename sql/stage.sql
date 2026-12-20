WITH projected AS (
    SELECT trim(Trip_Id) AS raw_trip_id,
           trim(Start_Station_Id) AS raw_station_id,
           trim(Start_Time) AS raw_start,
           nullif(regexp_replace(trim(Start_Station_Name), '\s+', ' ', 'g'), '') AS station_name,
           lower(trim(User_Type)) AS raw_rider
    FROM read_csv(?, header = true, all_varchar = true, union_by_name = true)
), typed AS (
    SELECT *,
           CASE WHEN regexp_full_match(raw_trip_id, '[0-9]+')
                THEN try_cast(raw_trip_id AS BIGINT) END AS trip_id,
           CASE WHEN regexp_full_match(raw_station_id, '[0-9]+(\.0+)?')
                THEN try_cast(raw_station_id AS INTEGER) END AS station_id,
           try_strptime(raw_start, ['%Y-%m-%d %H:%M:%S', '%m/%d/%Y %H:%M:%S',
                                     '%m/%d/%Y %H:%M']) AS started_at,
           CASE WHEN raw_rider IN ('casual', 'casual member') THEN 'casual'
                WHEN raw_rider IN ('member', 'annual member') THEN 'member' END AS rider_type
    FROM projected
)
SELECT *, CASE WHEN started_at IS NULL OR year(started_at) <> ? THEN 'unassigned'
               ELSE strftime(started_at, '%Y-%m') END AS source_month
FROM typed
