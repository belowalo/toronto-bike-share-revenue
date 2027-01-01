# Toronto Bike Share · Where to test rebalancing

[Read the one-page case study](https://belowalo.github.io/toronto-bike-share-revenue/case-study.html) · [Open the interactive dashboard](https://belowalo.github.io/toronto-bike-share-revenue/) · [Pipeline monitor](https://belowalo.github.io/toronto-bike-share-revenue/#quality) · [Download the station shortlist](docs/station-shortlist.csv)

**Centre Island Ferry Dock** is the first place I’d check for bike shortages. It averaged **4,490 casual departures per week** over 13 weeks from June 2 through August 31, 2025. Six of the seven busiest stations for casual departures were on the islands.

| Station | Weekly casual departures | Pilot role |
| --- | ---: | --- |
| Centre Island Ferry Dock | 4,490 | Check bike availability at peak times |
| Ward's Island Ferry Dock | 1,690 | Check whether riders switch docks |
| Centre Island | 1,661 | Track nearby demand during the pilot |

## What would justify a pilot?

Use the dashboard to vary weekly operating costs and contribution per additional ride. At CAD 300 per week and CAD 3 per ride, the pilot needs **100 additional paid rides per week**, about 2.2% of the lead station’s observed casual volume.

Departures measure completed trips. They cannot show how many people walked away from an empty dock. Verify stockouts, payment mix, variable costs and member service before estimating returns. Treat nearby docks as a group so a shift between stations does not count as new demand. Assess York St / Queens Quay W separately as a mainland candidate.

## Data pipeline

Python and DuckDB processed **14,765,607 trips** from 2024 and 2025. A daily station table returned the same summer counts as the trip table while cutting the median warm query time from **13.69 ms to 1.76 ms** in the [local benchmark](#warehouse-results).

Toronto Open Data provides trip ID, departure station and local start time, and rider type. The 2024 archive contains one annual CSV. The 2025 archive contains monthly CSVs with mixed UTF-8 and Windows-1252 encodings. Both are staged once, split by local start month, and canonicalized for checksum comparison. Trip facts preserve local wall-clock times because the source timestamps have no UTC offsets. Service date is the local departure date, including on clock-change weekends.

| Layer | Grain and use |
| --- | --- |
| Raw | Official yearly ZIPs with original CSVs |
| Staging | Typed monthly Parquet in `data/stage/`; an unassigned bucket holds unparseable or out-of-archive-year timestamps |
| `fact_trip` | One accepted trip ID, sortable by service date and station |
| `mart_station_daily` | One row per service date and departure station, with casual and member counts |
| Serving Parquet | One file per service date under `data/warehouse/station_daily/`; DuckDB derives the date from Hive-style directory names |
| Audit | `rejected_trip`, `archive_audit`, `pipeline_month`, and `pipeline_day` record reconciliation and rejected input |

The SQL checks trip and station IDs, standardizes rider labels, trims station text, parses timestamps, and ranks duplicate trip rows deterministically. Cross-month trip ID collisions fail the transaction for investigation. The pipeline projects only fields needed to count and name departure stations, so end station, bike, model, duration and hourly grain add no rows to the mart.

A month refresh replaces that month's warehouse rows in one transaction and leaves other months intact. Parquet files are replaced individually after the transaction. A per-month manifest is written after all daily files are present so an interrupted export can be repaired on rerun. For consistent multi-day reads during a refresh, query the DuckDB mart or wait for the export to finish.

The shortlist uses 13 complete Monday–Sunday weeks. Eligibility requires at least four days with recorded starts in at least 10 weeks. The denominator is 13 weeks for every eligible station. The trend uses a four-week window at the network level. The warehouse monitor uses a date spine to expose gaps, identifies days with zero accepted rows or more than 1% attributable rejects, and lists month load timestamps.

The source freshness monitor runs daily in GitHub Actions and checks all calendar dates in the three most recent completed Toronto months against the actual departure dates in the upstream archives. It flags incomplete coverage starting on the 16th of the following month, using the Toronto Parking Authority's [documented release target](https://www.toronto.ca/legdocs/mmis/2020/ie/bgrd/backgroundfile-158245.pdf#page=3). Archive validators let unchanged sources reuse cached date coverage. If an archive cannot be verified or the snapshot is over 48 hours old, the dashboard shows that the check is unavailable.

### Station availability and pilot measurement

An hourly GitHub Action collects GBFS station status and persists one compressed partition per UTC hour on the [station observations branch](https://github.com/belowalo/toronto-bike-share-revenue/tree/codex/station-observations). The dashboard publishes results from the prior 28 days. It uses Toronto-local hours 07:00–21:59 and excludes closed or uninstalled stations and station reports more than 15 minutes old. Empty share is the fraction of valid samples with no vehicles available. Hourly samples estimate exposure to stockouts and can miss shorter outages.

The combined priority ranking gives equal weight to historical casual volume percentile and the recent empty-share percentile. A station qualifies after 40 valid samples across at least seven dates and observations in at least 70% of collected daytime hours. The dashboard shows the number of collected samples so scheduling gaps remain visible. Summer demand and current availability describe different periods.

The scorecard screens potential controls within 0.8–3 km on the same side of the harbour, with 0.5–2× the pilot station's casual volume and a casual share within 20 percentage points. A historical match is a starting point for a more rigorous pre-pilot trend and capacity check. The scorecard uses difference-in-differences on operator-supplied weekly averages. Enter nearby paid rides as a separate group to measure possible displacement. For the contribution measure use the total across the pilot and nearby docks, then subtract incremental rebalancing costs. The example is simulated.

## Warehouse results

- **14,765,607 accepted trips**, of which **3,728,345** were casual, across **731 daily partitions**.
- **544,412 station-day rows**, roughly **27.1× fewer** than the trip fact.
- **7 rejected rows** in the 2025 source, with zero duplicate trip IDs and zero unassigned dates in these archive snapshots.
- The summer station query returned identical counts from both tables. In the published run, the daily mart scanned **202,520 rows** versus **3,337,383** for the trip fact and reduced the warm median from **13.69 ms to 1.76 ms**. Both queries used the same DuckDB instance, nine alternating runs, and full result fetches. Scan counts come from DuckDB’s JSON profiler. Timing depends on the machine and cache.

## Reproduce locally

Use Python 3.13 and allow several GB for downloads, temporary files, staging Parquet and the warehouse. Commands work inside a Python virtual environment. On Windows, use `py -3.13` if `python` resolves to the Microsoft Store.

```sh
python -m pip install -r requirements.txt
python pipeline.py 2024-01
python pipeline.py 2024-01 2025-12
python report.py
python freshness.py
python availability.py collect
python availability.py report
python -m http.server 8765 --directory docs
```

Open [the local dashboard](http://localhost:8765). The one-month run reads January trips from the annual download. The second run skips unchanged January and replays the remaining months in order. Use `--refresh` to check revised upstream archives and `--force` to rebuild chosen months. To validate the deliberately messy fixture and its replay:

```sh
python -m unittest discover -s tests -v
```

The report verifies all 24 months, exact equality between the mart and serving Parquet, and daily totals from fact through mart. It regenerates the Plotly/Leaflet dashboard data and CSVs. GitHub Actions publishes the dashboard and its latest source freshness snapshot to GitHub Pages. Raw files, staging and database files are excluded from Git.

## Sources

- City of Toronto and Toronto Parking Authority trip records. Contains information licensed under the Open Government Licence – Toronto. [Trip archive](https://open.toronto.ca/dataset/bike-share-toronto-ridership-data/) · [Licence](https://open.toronto.ca/open-data-licence/)
- Bike Share Toronto's live GBFS station information, cached locally on first report run, provides most map coordinates. Six fallback coordinates from an archived public ArcGIS station layer cover selected stations absent in the live feed. One historical top-25 station remains unmapped. Station locations may have moved. [Live GBFS discovery feed](https://toronto.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json) · [Archived station layer](https://services1.arcgis.com/9NvE8jKNWWlDGsUJ/ArcGIS/rest/services/Transit__Cycling__and_Safety_Access_in_Toronto_Neighbourhoods_WFL1/FeatureServer/1)
- Bike Share Toronto describes the island stations and their service area. [Toronto Islands service](https://bikesharetoronto.com/toronto-islands/)
