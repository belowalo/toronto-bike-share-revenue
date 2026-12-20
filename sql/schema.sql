CREATE TABLE IF NOT EXISTS fact_trip (
    trip_id BIGINT PRIMARY KEY,
    started_at TIMESTAMP NOT NULL,
    service_date DATE NOT NULL,
    station_id INTEGER NOT NULL,
    station_name VARCHAR,
    rider_type VARCHAR NOT NULL CHECK (rider_type IN ('casual','member'))
);
CREATE TABLE IF NOT EXISTS mart_station_daily (
    service_date DATE NOT NULL,
    station_id INTEGER NOT NULL,
    station_name VARCHAR,
    casual_trips BIGINT NOT NULL,
    member_trips BIGINT NOT NULL,
    PRIMARY KEY (service_date, station_id)
);
CREATE TABLE IF NOT EXISTS pipeline_month (
    month DATE PRIMARY KEY,
    source_digest VARCHAR NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL,
    raw_rows BIGINT NOT NULL,
    accepted_rows BIGINT NOT NULL,
    invalid_rows BIGINT NOT NULL,
    duplicate_rows BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS pipeline_day (
    service_date DATE PRIMARY KEY,
    raw_rows BIGINT NOT NULL,
    accepted_rows BIGINT NOT NULL,
    invalid_rows BIGINT NOT NULL,
    duplicate_rows BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_audit (
    source_year INTEGER PRIMARY KEY,
    archive_digest VARCHAR NOT NULL,
    unassigned_rows BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS rejected_trip (
    source_month VARCHAR,
    raw_trip_id VARCHAR,
    raw_station_id VARCHAR,
    raw_start VARCHAR,
    station_name VARCHAR,
    raw_rider VARCHAR,
    rejection VARCHAR NOT NULL
);
