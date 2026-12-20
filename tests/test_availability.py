from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

from pipeline import sql


class AvailabilityRankingTest(unittest.TestCase):
    def test_combines_demand_and_stockouts_after_coverage_gate(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            shortlist = root / "demand.csv"
            shortlist.write_text(
                "station_id,station_name,rank,weekly_casual\n"
                "1,Busy dock,1,200\n2,Often empty,2,100\n3,Sparse dock,3,50\n",
                encoding="utf-8",
            )
            archive = root / "hours.jsonl.gz"
            with gzip.open(archive, "wt", encoding="utf-8") as out:
                for day_number in range(7):
                    day = date(2026, 6, 1) + timedelta(days=day_number)
                    for hour in range(12, 18):
                        slot = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
                        for station in ("1", "2", "3"):
                            out.write(json.dumps({
                                "station_id": station, "slot": slot.isoformat(), "captured_at": slot.isoformat(),
                                "local_date": day.isoformat(), "local_hour": hour - 4,
                                "available": int(station == "1" or (station == "2" and hour % 2 == 0)),
                                "renting": station != "3" or hour != 12,
                                "fresh": station != "3" or day_number < 2,
                            }) + "\n")
            with duckdb.connect() as db:
                cursor = db.execute(sql("availability"), [[str(archive)], "2026-06-09T12:00:00+00:00", str(shortlist)])
                positions = {field[0]: index for index, field in enumerate(cursor.description)}
                result = [
                    (row[positions["station_id"]], row[positions["valid_hours"]],
                     row[positions["empty_hours"]], row[positions["availability_rank"]])
                    for row in cursor.fetchall()
                ]
            self.assertEqual(result, [("2", 42, 21, 1), ("1", 42, 0, 2), ("3", 10, 10, None)])


if __name__ == "__main__":
    unittest.main()
