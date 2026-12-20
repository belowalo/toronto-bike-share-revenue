"""Load Toronto bike trips, reconcile partitions, and materialize the station-day mart."""

import argparse
from calendar import monthrange
from datetime import date, timedelta
from hashlib import file_digest
from io import TextIOWrapper
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve
from zipfile import ZipFile

import duckdb

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
STAGE = ROOT / "data" / "stage"
WAREHOUSE = ROOT / "data" / "warehouse"
DB = WAREHOUSE / "toronto.duckdb"
SOURCE = "https://opendata.toronto.ca/toronto.parking.authority/bike-share-toronto-ridership-data"
TRANSFORM_FILES = ("stage", "classify", "aggregate")


def sql(name):
    return (ROOT / "sql" / f"{name}.sql").read_text(encoding="utf-8")


def checksum(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def literal(path):
    return "'" + Path(path).as_posix().replace("'", "''") + "'"


def download(year):
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{year}.zip"
    temp = path.with_suffix(".part")
    urlretrieve(f"{SOURCE}/bikeshare-ridership-{year}.zip", temp)
    with ZipFile(temp) as archive:
        if not archive.namelist():
            raise ValueError(f"Empty archive for {year}")
    temp.replace(path)
    return path


def extract_csv(archive, member, target):
    # Toronto's 2025 archive includes both UTF-8 and Windows-1252 files.
    # Decode strictly and preserve CSV newlines and quoted fields.
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            with (
                TextIOWrapper(archive.open(member), encoding=encoding, newline="") as source,
                target.open("w", encoding="utf-8", newline="") as out,
            ):
                shutil.copyfileobj(source, out)
            if encoding != "utf-8-sig":
                print(f"{member.filename}: transcoded {encoding} to UTF-8", flush=True)
            return
        except UnicodeDecodeError:
            if encoding == "cp1252":
                raise


def extract_archive(archive_path, scratch):
    csvs = []
    with ZipFile(archive_path) as archive:
        for member in archive.infolist():
            name = Path(member.filename)
            if name.suffix.lower() != ".csv" or any(p.startswith((".", "__MACOSX")) for p in name.parts):
                continue
            target = scratch / f"{len(csvs)}.csv"
            extract_csv(archive, member, target)
            csvs.append(str(target))
    if not csvs:
        raise ValueError(f"No CSV files in {archive_path}")
    return csvs


def stage_archive(db, year, archive_path):
    archive_digest = checksum(archive_path)
    staging_key = archive_digest + "-" + checksum(ROOT / "sql" / "stage.sql")[:12]
    stage = STAGE / str(year) / staging_key
    if stage.is_dir():
        return stage, archive_digest

    stage.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=stage.parent) as tmp:
        scratch = Path(tmp)
        csvs = extract_archive(archive_path, scratch)
        db.execute("CREATE TEMP TABLE source_parsed AS " + sql("stage"), [csvs, year])
        try:
            partitioned = scratch / "partitioned"
            db.execute(
                f"COPY source_parsed TO {literal(partitioned)} "
                "(FORMAT PARQUET, PARTITION_BY (source_month))"
            )
            canonical = scratch / "canonical"
            canonical.mkdir()
            # Sort the projected rows before COPY so repackaged or reordered source
            # files yield the same monthly checksum.
            for folder in sorted(partitioned.iterdir()):
                month = folder.name.split("=", 1)[1]
                source_glob = literal(folder / "*.parquet")
                db.execute(f"""
                    COPY (
                        SELECT * FROM read_parquet({source_glob}, hive_partitioning = false)
                        ORDER BY ALL
                    ) TO {literal(canonical / f"{month}.parquet")}
                    (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 122880, PER_THREAD_OUTPUT false,
                     PRESERVE_ORDER true)
                """)
            canonical.replace(stage)
        finally:
            db.execute("DROP TABLE source_parsed")
    return stage, archive_digest


def record_unassigned(db, year, stage, digest):
    source = stage / "unassigned.parquet"
    label = f"{year}-unassigned"
    db.begin()
    try:
        db.execute("DELETE FROM rejected_trip WHERE source_month = ?", [label])
        if source.exists():
            db.execute("""
                INSERT INTO rejected_trip
                SELECT ?, raw_trip_id, raw_station_id, raw_start, station_name,
                       raw_rider, 'unparseable_or_out_of_archive_year'
                FROM read_parquet(?)
            """, [label, str(source)])
        db.execute("""
            INSERT OR REPLACE INTO archive_audit
            SELECT ?, ?, count(*) FROM rejected_trip WHERE source_month = ?
        """, [year, digest, label])
        db.commit()
    except Exception:
        db.rollback()
        raise


def sync_month(db, month, source, force=False):
    days = monthrange(month.year, month.month)[1]
    end = month + timedelta(days=days)
    label = month.strftime("%Y-%m")
    if source is None:
        prior = db.execute("SELECT 1 FROM pipeline_month WHERE month = ?", [month]).fetchone()
        if prior:
            raise ValueError(f"Refreshed source lost previously loaded month {label}")
        print(f"{label}: source missing", flush=True)
        return False

    digest = ":".join([checksum(source), *(checksum(ROOT / "sql" / f"{name}.sql") for name in TRANSFORM_FILES)])
    prior = db.execute("SELECT source_digest FROM pipeline_month WHERE month = ?", [month]).fetchone()
    if prior == (digest,) and not force:
        print(f"{label}: unchanged", flush=True)
        return False

    db.begin()
    try:
        db.execute("CREATE OR REPLACE TEMP TABLE classified AS " + sql("classify"), [str(source)])
        cross_month = db.execute("""
            SELECT c.trip_id
            FROM classified c JOIN fact_trip f USING (trip_id)
            WHERE c.rejection IS NULL AND (f.service_date < ? OR f.service_date >= ?)
            LIMIT 1
        """, [month, end]).fetchone()
        if cross_month:
            raise ValueError(f"Trip {cross_month[0]} already exists in another month")

        raw, accepted, invalid, duplicates = db.execute("""
            SELECT count(*),
                   count(*) FILTER (WHERE rejection IS NULL),
                   count(*) FILTER (WHERE invalid_reason IS NOT NULL),
                   count(*) FILTER (WHERE rejection = 'duplicate_trip_id')
            FROM classified
        """).fetchone()
        if raw != accepted + invalid + duplicates or not accepted:
            raise ValueError(f"Inconsistent reconciliation for {label}")

        for table in ("fact_trip", "mart_station_daily", "pipeline_day"):
            db.execute(f"DELETE FROM {table} WHERE service_date >= ? AND service_date < ?", [month, end])
        db.execute("DELETE FROM rejected_trip WHERE source_month = ?", [label])
        db.execute("""
            INSERT INTO rejected_trip
            SELECT ?, raw_trip_id, raw_station_id, raw_start, station_name, raw_rider, rejection
            FROM classified WHERE rejection IS NOT NULL
        """, [label])
        db.execute("""
            INSERT INTO fact_trip
            SELECT trip_id, started_at, service_date, station_id, station_name, rider_type
            FROM classified WHERE rejection IS NULL ORDER BY service_date, station_id, trip_id
        """)
        db.execute("INSERT INTO mart_station_daily " + sql("aggregate"), [month, end])
        db.execute("""
            INSERT INTO pipeline_day
            WITH counts AS (
                SELECT service_date, count(*) AS raw_rows,
                       count(*) FILTER (WHERE rejection IS NULL) AS accepted_rows,
                       count(*) FILTER (WHERE invalid_reason IS NOT NULL) AS invalid_rows,
                       count(*) FILTER (WHERE rejection = 'duplicate_trip_id') AS duplicate_rows
                FROM classified GROUP BY service_date
            )
            SELECT day::DATE, coalesce(raw_rows,0), coalesce(accepted_rows,0),
                   coalesce(invalid_rows,0), coalesce(duplicate_rows,0)
            FROM generate_series(?::DATE, ?::DATE - 1, INTERVAL 1 DAY) t(day)
            LEFT JOIN counts c ON c.service_date = day::DATE
        """, [month, end])
        mart_total = db.execute("""
            SELECT sum(casual_trips + member_trips) FROM mart_station_daily
            WHERE service_date >= ? AND service_date < ?
        """, [month, end]).fetchone()[0]
        if mart_total != accepted:
            raise ValueError(f"Mart totals do not match accepted trips for {label}")
        db.execute("""
            INSERT OR REPLACE INTO pipeline_month VALUES (?, ?, current_timestamp, ?, ?, ?, ?)
        """, [month, digest, raw, accepted, invalid, duplicates])
        db.commit()
    except Exception:
        db.rollback()
        raise
    print(f"{label}: loaded {accepted:,} of {raw:,} trips ({invalid:,} invalid, {duplicates:,} duplicate)", flush=True)
    return True


def export_partitions(db, month):
    days = monthrange(month.year, month.month)[1]
    label = month.strftime("%Y-%m")
    manifest = db.execute("SELECT source_digest FROM pipeline_month WHERE month = ?", [month]).fetchone()
    if not manifest:
        return
    mart = WAREHOUSE / "station_daily"
    marker = mart / "_manifests" / f"{label}.json"
    dates = [month + timedelta(days=i) for i in range(days)]
    files = [mart / f"service_date={day}" / "station_daily.parquet" for day in dates]
    if (marker.exists() and json.loads(marker.read_text()) == manifest[0]
            and all(path.exists() for path in files)):
        return

    for day, path in zip(dates, files, strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".part")
        db.execute(f"""
            COPY (SELECT station_id, station_name, casual_trips, member_trips
                  FROM mart_station_daily WHERE service_date = ? ORDER BY station_id)
            TO {literal(temp)} (FORMAT PARQUET, COMPRESSION ZSTD)
        """, [day])
        temp.replace(path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    temp = marker.with_suffix(".part")
    temp.write_text(json.dumps(manifest[0]), encoding="utf-8")
    temp.replace(marker)


def parse_month(value):
    parsed = date.fromisoformat(value + "-01")
    if parsed.strftime("%Y-%m") != value:
        raise ValueError("Use YYYY-MM")
    return parsed


def run(start, end, refresh=False, force=False):
    if not date(2024, 1, 1) <= start <= end <= date(2025, 12, 1):
        raise ValueError("Select a month range within 2024–2025")
    WAREHOUSE.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(DB), config={"threads": 4}) as db:
        db.execute(sql("schema"))
        for year in range(start.year, end.year + 1):
            path = RAW / f"{year}.zip"
            if refresh or not path.exists():
                path = download(year)
            stage, digest = stage_archive(db, year, path)
            previous = db.execute("SELECT archive_digest FROM archive_audit WHERE source_year = ?", [year]).fetchone()
            if previous != (digest,):
                record_unassigned(db, year, stage, digest)
            for number in range(1, 13):
                month = date(year, number, 1)
                if start <= month <= end:
                    source = stage / f"{month:%Y-%m}.parquet"
                    sync_month(db, month, source if source.exists() else None, force=force)
                    export_partitions(db, month)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=parse_month)
    parser.add_argument("end", type=parse_month, nargs="?")
    parser.add_argument("--refresh", action="store_true", help="Download selected year archives again")
    parser.add_argument("--force", action="store_true", help="Reprocess selected months even if unchanged")
    args = parser.parse_args()
    run(args.start, args.end or args.start, refresh=args.refresh, force=args.force)
