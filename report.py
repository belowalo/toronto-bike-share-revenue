"""Build static dashboard data and benchmark equivalent warehouse queries."""

import csv
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.request import urlretrieve

import duckdb

from pipeline import DB, RAW, ROOT, WAREHOUSE, literal, sql

DOCS = ROOT / "docs"
STATIONS = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json"


def rows(db, query):
    cursor = db.execute(query)
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def stations(refresh=False):
    cache = RAW / "stations.json"
    if refresh or not cache.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=RAW) as temp:
            catalog = Path(temp) / "catalog.json"
            urlretrieve(STATIONS, catalog)
            feeds = json.loads(catalog.read_text(encoding="utf-8"))["data"]["feeds"]
            url = next(feed["url"] for feed in feeds if feed["name"] == "station_information")
            snapshot = Path(temp) / "stations.json"
            urlretrieve(url, snapshot)
            snapshot.replace(cache)
    feed = json.loads(cache.read_text(encoding="utf-8"))
    return feed["last_updated"], {
        station["station_id"]: [station["lat"], station["lon"]]
        for station in feed["data"]["stations"]
    }


def benchmark(db):
    queries = {"trip_fact": sql("benchmark_fact"), "daily_mart": sql("benchmark")}
    results = {name: db.execute(query).fetchall() for name, query in queries.items()}
    if results["trip_fact"] != results["daily_mart"] or not results["daily_mart"]:
        raise ValueError("Equivalent benchmark SQL returned different or empty results")
    timings = {name: [] for name in queries}
    for run in range(9):
        names = list(queries)
        if run % 2:
            names.reverse()
        for name in names:
            start = perf_counter()
            db.execute(queries[name]).fetchall()
            timings[name].append((perf_counter() - start) * 1000)
    stats = {}
    with TemporaryDirectory() as temp:
        profile = Path(temp) / "duckdb-profile.json"
        for name, query in queries.items():
            db.execute("SET enable_profiling = 'json'")
            db.execute(f"SET profiling_output = {literal(profile)}")
            db.execute(query).fetchall()
            db.execute("PRAGMA disable_profiling")
            scan = json.loads(profile.read_text(encoding="utf-8"))
            stats[name] = {
                "warm_median_ms": round(median(timings[name]), 2),
                "scanned_rows": scan["query"]["total_rows_scanned"],
            }
    return stats


def verify(db):
    parquet = literal(WAREHOUSE / "station_daily" / "service_date=*" / "*.parquet")
    mismatch = db.execute(f"""
        WITH exported AS (
            SELECT service_date::DATE AS service_date, station_id, station_name, casual_trips, member_trips
            FROM read_parquet({parquet}, hive_partitioning = true)
        ), differences AS (
            (SELECT * FROM exported EXCEPT ALL SELECT * FROM mart_station_daily)
            UNION ALL
            (SELECT * FROM mart_station_daily EXCEPT ALL SELECT * FROM exported)
        )
        SELECT count(*) FROM differences
    """).fetchone()[0]
    totals = db.execute("""
        WITH daily_fact AS (SELECT service_date, count(*) AS n FROM fact_trip GROUP BY service_date),
        daily_mart AS (SELECT service_date, sum(casual_trips + member_trips) AS n
                       FROM mart_station_daily GROUP BY service_date)
        SELECT count(*) FROM pipeline_day p
        FULL OUTER JOIN daily_fact f USING (service_date)
        FULL OUTER JOIN daily_mart m USING (service_date)
        WHERE p.accepted_rows IS DISTINCT FROM coalesce(f.n, 0)
           OR p.accepted_rows IS DISTINCT FROM coalesce(m.n, 0)
           OR p.raw_rows <> p.accepted_rows + p.invalid_rows + p.duplicate_rows
    """).fetchone()[0]
    grain_differences = db.execute("""
        WITH expected AS (
            SELECT service_date, station_id,
                   count(*) FILTER (WHERE rider_type = 'casual') AS casual_trips,
                   count(*) FILTER (WHERE rider_type = 'member') AS member_trips
            FROM fact_trip GROUP BY service_date, station_id
        )
        SELECT count(*)
        FROM expected e FULL OUTER JOIN mart_station_daily m USING (service_date, station_id)
        WHERE e.casual_trips IS DISTINCT FROM m.casual_trips
           OR e.member_trips IS DISTINCT FROM m.member_trips
    """).fetchone()[0]
    months, days = db.execute("""
        SELECT (SELECT count(*) FROM pipeline_month), (SELECT count(*) FROM pipeline_day)
    """).fetchone()
    if mismatch or totals or grain_differences or (months, days) != (24, 731):
        raise ValueError(
            f"Warehouse check failed: {mismatch} Parquet differences, "
            f"{grain_differences} station-day differences, {totals} daily reconciliation errors, "
            f"{months} months, {days} days"
        )
    print(f"Verified {months} months, {days} daily partitions and exact Parquet/mart equality")


def write_csv(path, data):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)


def main():
    DOCS.mkdir(exist_ok=True)
    timestamp, coordinates = stations()
    with (ROOT / "reference" / "station_locations.csv").open(encoding="utf-8", newline="") as file:
        historic_coordinates = {
            row["station_id"]: (float(row["lat"]), float(row["lon"]))
            for row in csv.DictReader(file)
        }
    with duckdb.connect(str(DB), read_only=True, config={"threads": 4}) as db:
        verify(db)
        shortlist = rows(db, sql("shortlist"))
        for station in shortlist:
            station_id = str(station["station_id"])
            if station_id in coordinates:
                lat, lon = coordinates[station_id]
                coordinate_source = "GBFS"
            elif station_id in historic_coordinates:
                lat, lon = historic_coordinates[station_id]
                coordinate_source = "Archived station layer"
            else:
                lat, lon, coordinate_source = None, None, None
            station.update(lat=lat, lon=lon, coordinate_source=coordinate_source)
        summary = rows(db, """
            SELECT count(DISTINCT service_date) AS days, count(*) AS mart_rows,
                   sum(casual_trips)::BIGINT AS casual_trips, sum(member_trips)::BIGINT AS member_trips
            FROM mart_station_daily
        """)[0]
        station_weeks = {}
        for station_id, week, casual, member in db.execute("""
            SELECT station_id, date_trunc('week', service_date)::DATE AS week,
                   sum(casual_trips)::BIGINT AS casual, sum(member_trips)::BIGINT AS member
            FROM mart_station_daily
            WHERE service_date < DATE '2025-12-29'
            GROUP BY station_id, week ORDER BY station_id, week
        """).fetchall():
            station_weeks.setdefault(station_id, []).append([str(week), casual, member])
        health = rows(db, sql("health"))
        data = {
            "summary": summary,
            "station_snapshot": timestamp,
            "shortlist": shortlist,
            "weekly": rows(db, sql("trends")),
            "station_weeks": {s["station_id"]: station_weeks[s["station_id"]] for s in shortlist},
            "health": health,
            "months": rows(db, """
                SELECT * EXCLUDE (source_digest, loaded_at), epoch_ms(loaded_at) AS loaded_at
                FROM pipeline_month ORDER BY month
            """),
            "archives": rows(db, "SELECT source_year, unassigned_rows FROM archive_audit ORDER BY source_year"),
            "benchmark": benchmark(db),
        }
    (DOCS / "dashboard-data.json").write_text(json.dumps(data, default=str, separators=(",", ":")), encoding="utf-8")
    write_csv(DOCS / "station-shortlist.csv", shortlist)
    write_csv(DOCS / "pipeline-health.csv", health)
    print(json.dumps({"summary": summary, "top_three": shortlist[:3], "benchmark": data["benchmark"]}, indent=2))


if __name__ == "__main__":
    main()
