"""Collect hourly GBFS station status and publish the availability shortlist."""

import argparse
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import duckdb

from pipeline import ROOT, sql

TORONTO = ZoneInfo("America/Toronto")
DISCOVERY = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json"
OBSERVATIONS = ROOT / "data" / "availability" / "snapshots"


def fetch_json(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("GBFS timestamp must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def collect(directory):
    discovery = fetch_json(DISCOVERY)
    url = next(feed["url"] for feed in discovery["data"]["feeds"] if feed["name"] == "station_status")
    feed = fetch_json(url)
    now = datetime.now(timezone.utc)
    updated = timestamp(feed["last_updated"])
    if not -60 <= (now - updated).total_seconds() <= 300:
        raise ValueError(f"Station feed timestamp outside the freshness window: {updated}")
    slot = now.replace(minute=0, second=0, microsecond=0)
    target = directory / f"{slot:%Y-%m-%d}" / f"{slot:%H}.jsonl.gz"
    if target.exists():
        print(f"Hourly sample already recorded: {target}")
        return

    observations = {}
    local = now.astimezone(TORONTO)
    for station in feed["data"]["stations"]:
        station_id = station["station_id"]
        available = station["num_vehicles_available"]
        if station_id in observations or type(available) is not int or available < 0:
            raise ValueError(f"Invalid or duplicate station observation: {station_id}")
        age = (now - timestamp(station["last_reported"])).total_seconds()
        observations[station_id] = {
            "station_id": station_id,
            "slot": slot.isoformat(),
            "captured_at": now.isoformat(),
            "local_date": local.date().isoformat(),
            "local_hour": local.hour,
            "available": available,
            "renting": station["is_renting"] is True and station["is_installed"] is True,
            "fresh": -60 <= age <= 900,
        }
    if not observations:
        raise ValueError("No stations returned from the status feed")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".part")
    with gzip.open(temporary, "wt", encoding="utf-8") as out:
        for item in sorted(observations.values(), key=lambda item: item["station_id"]):
            out.write(json.dumps(item, separators=(",", ":")) + "\n")
    temporary.replace(target)
    print(f"Captured {len(observations)} stations in {target}")


def build_report(directory, destination):
    cutoff = datetime.now(timezone.utc)
    first_day = cutoff.date() - timedelta(days=28)
    partitions = [
        path.as_posix() for day in sorted(directory.glob("????-??-??"))
        if first_day <= date.fromisoformat(day.name) <= cutoff.date()
        for path in sorted(day.glob("*.jsonl.gz"))
    ]
    if partitions:
        with duckdb.connect() as db:
            cursor = db.execute(sql("availability"), [
                partitions,
                cutoff.isoformat(),
                (ROOT / "docs" / "station-shortlist.csv").as_posix(),
            ])
            headers = [field[0] for field in cursor.description]
            screen = [dict(zip(headers, row, strict=True)) for row in cursor.fetchall()]
    else:
        screen = []
    result = {
        "built_at": cutoff.isoformat(),
        "latest_snapshot": screen[0]["latest_snapshot"] if screen else None,
        "first_snapshot": screen[0]["first_snapshot"] if screen else None,
        "snapshots": screen[0]["snapshots"] if screen else 0,
        "ranked_count": sum(item["availability_rank"] is not None for item in screen),
        "candidates": screen,
    }
    destination.write_text(json.dumps(result, default=str, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Availability report: {result['snapshots']} recent snapshots, {result['ranked_count']} ranked stations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect", "report"))
    parser.add_argument("--snapshots", type=Path, default=OBSERVATIONS)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "availability.json")
    args = parser.parse_args()
    if args.action == "collect":
        collect(args.snapshots)
    else:
        build_report(args.snapshots, args.output)
