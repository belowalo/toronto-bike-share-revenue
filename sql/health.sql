WITH calendar AS (
    SELECT day::DATE AS service_date
    FROM generate_series(DATE '2024-01-01', DATE '2025-12-31', INTERVAL 1 DAY) AS t(day)
)
SELECT calendar.service_date, p.raw_rows, p.accepted_rows, p.invalid_rows, p.duplicate_rows,
       CASE WHEN p.service_date IS NULL OR p.raw_rows = 0 THEN 'missing'
            WHEN p.accepted_rows = 0 OR (p.invalid_rows + p.duplicate_rows) * 100.0 / p.raw_rows > 1
                THEN 'review'
            ELSE 'healthy' END AS status
FROM calendar LEFT JOIN pipeline_day p USING (service_date)
ORDER BY calendar.service_date
