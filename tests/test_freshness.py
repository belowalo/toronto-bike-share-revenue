from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

import freshness


class FreshnessTest(unittest.TestCase):
    def test_checks_only_closed_months_and_handles_year_boundary(self):
        self.assertEqual(
            freshness.completed_months(date(2027, 1, 1)),
            [date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1)],
        )

    def test_deadline_partial_month_and_leap_day(self):
        month = date(2024, 2, 1)
        dates = {date(2024, 2, day) for day in range(1, 29)}
        due = freshness.evaluate_month(month, date(2024, 3, 15), dates)
        self.assertEqual((due["status"], due["published_days"], due["expected_days"]), ("awaiting", 28, 29))
        late = freshness.evaluate_month(month, date(2024, 3, 16), dates)
        self.assertEqual((late["status"], late["days_overdue"]), ("overdue", 1))
        complete = freshness.evaluate_month(month, date(2024, 3, 17), dates | {date(2024, 2, 29)})
        self.assertEqual(complete["status"], "complete")

    def test_network_failure_is_unavailable_and_missing_archive_is_overdue(self):
        now = datetime(2026, 12, 16, tzinfo=freshness.TIME_ZONE)
        with TemporaryDirectory() as folder:
            cache = Path(folder)
            for code, status in [(503, "unavailable"), (404, "overdue")]:
                error = HTTPError("https://example.com", code, "fixture", None, None)
                with patch.object(freshness, "urlopen", side_effect=error):
                    self.assertEqual(freshness.snapshot(now, cache)["months"][0]["status"], status)

    def test_reads_departure_dates_even_when_filenames_claim_coverage(self):
        header = "Trip_Id,Start_Station_Id,Start_Time,Start_Station_Name,User_Type\n"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "source.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("nested/bikeshare-october-2026.csv", header +
                                 "1,7001,2026-09-30 23:55:00,Toronto,Member\n" +
                                 "2,7001,2026-09-30 23:58:00,Toronto,Casual\n" +
                                 "3,7001,2025-12-31 23:55:00,Toronto,Member\n")
            self.assertEqual(freshness.inspect_archive(path, 2026, root), ["2026-09-30"])


if __name__ == "__main__":
    unittest.main()
