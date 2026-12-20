import csv
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import duckdb

import pipeline


class PartitionReplayTest(unittest.TestCase):
    def test_cleanup_partition_replacement_and_unchanged_reload(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "2024.zip"

            def write_archive(january_name):
                headers = ("Trip_Id", "Start_Station_Id", "Start_Time", "Start_Station_Name", "User_Type")
                rows = [
                    ("101", "7001.0", "2024-01-01 10:00:00", january_name, " CASUAL "),
                    ("101", "7001.0", "2024-01-01 10:00:00", january_name, "casual"),
                    ("102", "7001", "2024-01-01 10:30:00", january_name, "Annual Member"),
                    ("103", "7001.5", "2024-01-01 11:00:00", january_name, "casual"),
                    ("104", "7001", "2024-01-01 11:15:00", january_name, "other"),
                    ("105", "7002", "2024-02-01 12:00:00", "Union", "Member"),
                    ("106", "7002", "not a timestamp", "Union", "Member"),
                ]
                source = root / "archive.csv"
                with source.open("w", encoding="cp1252", newline="") as f:
                    csv.writer(f).writerows([headers, *rows])
                with ZipFile(archive, "w") as f:
                    f.write(source, arcname="nested/2024.csv")

            write_archive("  Téléphone   – Bay ")
            jan, feb = date(2024, 1, 1), date(2024, 2, 1)
            with (
                patch.object(pipeline, "STAGE", root / "stage"),
                patch.object(pipeline, "WAREHOUSE", root / "warehouse"),
                duckdb.connect(config={"threads": 2}) as db,
            ):
                db.execute(pipeline.sql("schema"))
                stage, digest = pipeline.stage_archive(db, 2024, archive)
                pipeline.record_unassigned(db, 2024, stage, digest)
                jan_file, feb_file = stage / "2024-01.parquet", stage / "2024-02.parquet"
                self.assertTrue(pipeline.sync_month(db, jan, jan_file))
                self.assertTrue(pipeline.sync_month(db, feb, feb_file))
                self.assertFalse(pipeline.sync_month(db, jan, jan_file))
                db.execute("""
                    SELECT raw_rows, accepted_rows, invalid_rows, duplicate_rows
                    FROM pipeline_month WHERE month = '2024-01-01'
                """)
                self.assertEqual(db.fetchall(), [(5, 2, 2, 1)])
                self.assertEqual(db.execute("SELECT unassigned_rows FROM archive_audit").fetchall(), [(1,)])
                self.assertEqual(db.execute("""
                    SELECT station_name, casual_trips, member_trips
                    FROM mart_station_daily WHERE service_date = '2024-01-01'
                """).fetchall(), [("Téléphone – Bay", 1, 1)])

                pipeline.export_partitions(db, jan)
                file = pipeline.WAREHOUSE / "station_daily" / "service_date=2024-01-01" / "station_daily.parquet"
                first = file.stat().st_mtime_ns
                pipeline.export_partitions(db, jan)
                self.assertEqual(file.stat().st_mtime_ns, first)
                file.unlink()
                pipeline.export_partitions(db, jan)
                self.assertTrue(file.is_file())

                write_archive("New Name – Bay")
                revised, _ = pipeline.stage_archive(db, 2024, archive)
                self.assertFalse(pipeline.sync_month(db, feb, revised / "2024-02.parquet"))
                self.assertTrue(pipeline.sync_month(db, jan, revised / "2024-01.parquet"))
                pipeline.export_partitions(db, jan)
                self.assertEqual(db.execute("SELECT count(*) FROM fact_trip").fetchall(), [(3,)])
                self.assertEqual(db.execute(
                    "SELECT station_name FROM read_parquet(?)", [str(file)]
                ).fetchall(), [("New Name – Bay",)])


if __name__ == "__main__":
    unittest.main()
