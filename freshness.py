"""Check Toronto's source archives for overdue trip dates without refreshing the warehouse."""

import argparse
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

import duckdb

from pipeline import ROOT, SOURCE, checksum, extract_archive, sql

CACHE = ROOT / "data" / "freshness"
TIME_ZONE = ZoneInfo("America/Toronto")
DUE_DAY = 15
WINDOW_MONTHS = 3


def completed_months(today):
    starts = []
    boundary = today.replace(day=1)
    for _ in range(WINDOW_MONTHS):
        boundary = (boundary - timedelta(days=1)).replace(day=1)
        starts.append(boundary)
    return starts


def inspect_archive(archive, year, scratch):
    sources = extract_archive(archive, scratch)
    with duckdb.connect(config={"threads": 4}) as db:
        dates = db.execute(f"""
            SELECT DISTINCT started_at::DATE AS service_date
            FROM ({sql("stage")}) AS source
            WHERE source_month <> 'unassigned'
            ORDER BY service_date
        """, [sources, year]).fetchall()
    if not dates:
        raise ValueError(f"No parseable trip dates in archive for {year}")
    return [day.isoformat() for (day,) in dates]


def validators(headers):
    return [headers.get("ETag"), headers.get("Last-Modified"), headers.get("Content-Length")]


def archive_dates(year, cache_dir):
    url = f"{SOURCE}/bikeshare-ridership-{year}.zip"
    cache_file = cache_dir / f"{year}.json"
    try:
        with urlopen(Request(url, method="HEAD"), timeout=30) as response:
            remote = validators(response.headers)
    except HTTPError as error:
        if error.code == 404:
            return set()
        raise

    if cache_file.exists() and any(remote[:2]):
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        if cached["validators"] == remote and cached["stage"] == checksum(ROOT / "sql" / "stage.sql"):
            print(f"{year}: archive unchanged", flush=True)
            return {date.fromisoformat(day) for day in cached["dates"]}

    with TemporaryDirectory() as folder:
        scratch = Path(folder)
        archive = scratch / "source.zip"
        with urlopen(url, timeout=60) as response, archive.open("wb") as target:
            observed = validators(response.headers)
            shutil.copyfileobj(response, target)
        days = inspect_archive(archive, year, scratch)

    cache_dir.mkdir(parents=True, exist_ok=True)
    temporary = cache_file.with_suffix(".part")
    temporary.write_text(json.dumps({
        "validators": observed, "stage": checksum(ROOT / "sql" / "stage.sql"), "dates": days,
    }), encoding="utf-8")
    temporary.replace(cache_file)
    print(f"{year}: found {len(days)} published trip dates, latest {days[-1]}", flush=True)
    return {date.fromisoformat(day) for day in days}


def evaluate_month(month, today, coverage):
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    deadline = next_month.replace(day=DUE_DAY)
    length = (next_month - month).days
    dates = {month + timedelta(days=i) for i in range(length)}
    observed = len(dates & coverage) if coverage is not None else None
    if observed is None:
        status = "unavailable"
    elif observed == length:
        status = "complete"
    elif today > deadline:
        status = "overdue"
    else:
        status = "awaiting"
    return {
        "month": month.strftime("%Y-%m"),
        "deadline": deadline.isoformat(),
        "expected_days": length,
        "published_days": observed,
        "status": status,
        "days_overdue": (today - deadline).days if status == "overdue" else 0,
    }


def snapshot(now, cache_dir):
    today = now.astimezone(TIME_ZONE).date()
    months = completed_months(today)
    coverage = {}
    for year in sorted({month.year for month in months}):
        try:
            coverage[year] = archive_dates(year, cache_dir)
        except (OSError, ValueError, KeyError, duckdb.Error, BadZipFile) as error:
            print(f"{year}: could not verify source coverage: {error}", flush=True)
            coverage[year] = None
    return {
        "checked_at": now.isoformat(),
        "due_day": DUE_DAY,
        "months": [evaluate_month(month, today, coverage[month.year]) for month in months],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "freshness.json")
    args = parser.parse_args()
    result = snapshot(datetime.now(TIME_ZONE), CACHE)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
