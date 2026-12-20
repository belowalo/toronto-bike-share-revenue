"use strict";

const byId = id => document.getElementById(id);
const number = new Intl.NumberFormat("en-CA");
const decimal = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en-CA", { style: "percent", maximumFractionDigits: 1 });
let dataset;
let activeStation = "";
const markers = new Map();

function put(id, value) {
  byId(id).textContent = value;
}

function cell(row, value, className = "") {
  const element = row.insertCell();
  element.textContent = value;
  element.className = className;
  return element;
}

function option(select, value, label) {
  select.add(new Option(label, value));
}

function renderTrends() {
  const station = dataset.shortlist.find(item => String(item.station_id) === activeStation);
  put("trend-title", station
    ? `Weekly completed trips · ${station.station_name}`
    : "Weekly completed trips by rider type");
  if (!window.Plotly) {
    put("trend", "The chart library could not be loaded.");
    return;
  }

  const stationSeries = dataset.station_weeks[activeStation] || [];
  const firstStationWeek = stationSeries[0]?.[0];
  const lastStationWeek = stationSeries.at(-1)?.[0];
  const weeks = dataset.weekly.map(row => row.week)
    .filter(week => !station || (week >= firstStationWeek && week <= lastStationWeek));
  put("trend-context", station
    ? `Toronto Bike Share · weeks starting ${firstStationWeek} to ${lastStationWeek} · missing weeks are gaps`
    : "Toronto Bike Share · Jan 2024–Dec 2025 · complete Monday–Sunday weeks");
  const stationWeeks = new Map(stationSeries
    .map(([week, casual, member]) => [week, { casual_trips: casual, member_trips: member }]));
  const records = station ? weeks.map(week => stationWeeks.get(week)) : dataset.weekly;
  const trace = (key, name, color) => ({
    x: weeks, y: records.map(row => row?.[key] ?? null), name, type: "scatter", mode: "lines",
    line: { color, width: 2.5 }, hovertemplate: "%{y:,} completed starts<extra>%{fullData.name}</extra>",
  });
  const traces = [
    trace("casual_trips", "Casual", "#14735e"),
    trace("member_trips", "Member", "#7f8eac"),
  ];
  if (!station) {
    const average = trace("casual_four_week_average", "Casual · 4-week average", "#946311");
    average.line.dash = "dot";
    traces.push(average);
  }
  Plotly.react("trend", traces, {
    margin: { t: 10, r: 16, b: 38, l: 58 },
    xaxis: { type: "date", tickformat: "%b %Y", showgrid: false },
    yaxis: { rangemode: "tozero", gridcolor: "#e6eee7", tickformat: "~s", title: { text: "Trip starts" } },
    legend: { orientation: "h", x: 0, y: 1.13 },
    hovermode: "x unified",
    paper_bgcolor: "transparent",
    plot_bgcolor: "transparent",
    font: { family: "DM Sans, system-ui", color: "#52675f" },
    autosize: true,
    height: 310,
  }, { responsive: true, displayModeBar: false });
}

function chooseStation(id) {
  activeStation = String(id);
  byId("station-select").value = activeStation;
  for (const row of byId("station-rows").rows) {
    row.setAttribute("aria-current", String(row.dataset.stationId === activeStation));
  }
  for (const [markerId, marker] of markers) {
    const selected = markerId === activeStation;
    marker.setStyle({ color: selected ? "#172a24" : "#16735f", weight: selected ? 3 : 1.5,
      fillColor: selected ? "#b7e978" : "#45a987" });
    if (selected) marker.bringToFront();
  }
  renderTrends();
  calculate();
}

function renderStations() {
  const select = byId("station-select");
  for (const station of dataset.shortlist) {
    option(select, station.station_id, `${station.rank}. ${station.station_name || station.station_id}`);
  }
  select.addEventListener("change", () => chooseStation(select.value));

  const tbody = byId("station-rows");
  for (const station of dataset.shortlist.slice(0, 10)) {
    const row = tbody.insertRow();
    row.dataset.stationId = station.station_id;
    cell(row, station.rank);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "station-button";
    button.textContent = station.station_name || `Station ${station.station_id}`;
    button.addEventListener("click", () => {
      chooseStation(station.station_id);
      markers.get(String(station.station_id))?.openTooltip();
    });
    row.insertCell().append(button);
    cell(row, decimal.format(station.weekly_casual));
    cell(row, percent.format(station.casual_share));
  }

  if (!window.L) {
    put("station-map", "The map library could not be loaded.");
    return;
  }
  const top = dataset.shortlist.slice(0, 25);
  const mapped = top.filter(s => s.lat !== null && s.lon !== null);
  const map = L.map("station-map", { scrollWheelZoom: false }).setView([43.650, -79.397], 12);
  map.attributionControl.setPrefix(false);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "&copy; <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap contributors</a>",
    maxZoom: 19,
  }).addTo(map);
  const bounds = [];
  for (const station of mapped) {
    const position = [station.lat, station.lon];
    bounds.push(position);
    const marker = L.circleMarker(position, {
      radius: Math.max(5, Math.sqrt(station.weekly_casual) / 2.7),
      color: "#16735f", weight: 1.5, fillColor: "#45a987", fillOpacity: .67,
    }).addTo(map);
    const description = document.createElement("span");
    description.textContent = `#${station.rank} ${station.station_name} · ${decimal.format(station.weekly_casual)} casual starts/week`;
    marker.bindTooltip(description);
    marker.on("click", () => chooseStation(station.station_id));
    markers.set(String(station.station_id), marker);
  }
  if (bounds.length) map.fitBounds(bounds, { padding: [25, 25], maxZoom: 14 });
  const snapshot = new Date(dataset.station_snapshot).toLocaleDateString("en-CA", { timeZone: "America/Toronto" });
  const archived = mapped.filter(station => station.coordinate_source === "Archived station layer").length;
  put("map-note", `${mapped.length}/${top.length} mapped · GBFS snapshot ${snapshot} plus ${archived} archived positions. Historic stations may have moved.`);
}

function calculate() {
  const cost = byId("cost").valueAsNumber;
  const margin = byId("margin").valueAsNumber;
  if (!Number.isFinite(cost) || !Number.isFinite(margin) || cost < 0 || margin <= 0) {
    put("break-even", "—");
    put("break-context", "Enter a nonnegative cost and a positive contribution.");
    return;
  }
  const required = Math.ceil(cost / margin);
  put("break-even", number.format(required));
  const station = dataset?.shortlist.find(item => String(item.station_id) === activeStation);
  put("break-context", station && station.weekly_casual
    ? `${percent.format(required / station.weekly_casual)} of the selected station’s observed weekly casual volume, for scale.`
    : "Select a station to compare this threshold with its observed casual volume.");
}

async function renderFreshness() {
  const summary = byId("freshness-status");
  function unavailable(message) {
    summary.textContent = "Check unavailable";
    summary.classList.add("status-unavailable");
    put("freshness-checked", message);
  }

  try {
    const response = await fetch("freshness.json", { cache: "no-cache" });
    if (!response.ok) throw new Error("Source monitor results unavailable");
    const report = await response.json();
    const checked = new Date(report.checked_at);
    if (!Number.isFinite(checked.valueOf())) throw new Error("Invalid freshness timestamp");
    const checkedLabel = checked.toLocaleString("en-CA", { timeZone: "America/Toronto", timeZoneName: "short" });
    if (Date.now() - checked.valueOf() > 48 * 60 * 60 * 1000) {
      unavailable(`Last check: ${checkedLabel}. Results are more than 48 hours old.`);
      return;
    }

    const overdue = report.months.filter(month => month.status === "overdue").length;
    const unknown = report.months.some(month => month.status === "unavailable");
    const pending = report.months.some(month => month.status === "awaiting");
    if (overdue) {
      summary.textContent = `${overdue} overdue`;
      summary.classList.add("status-overdue");
    } else if (unknown) {
      unavailable(`Last check: ${checkedLabel}. Some archives could not be verified.`);
    } else if (pending) {
      summary.textContent = "Awaiting publication";
    } else {
      summary.textContent = "Up to date";
      summary.classList.add("status-healthy");
    }
    if (!unknown || overdue) put("freshness-checked", `Last checked: ${checkedLabel}`);

    const labels = {
      complete: "Complete",
      awaiting: "Awaiting publication",
      unavailable: "Could not verify",
    };
    const tbody = byId("freshness-rows");
    for (const month of report.months) {
      const row = tbody.insertRow();
      cell(row, month.month);
      cell(row, month.deadline);
      cell(row, month.published_days === null ? "—" : `${month.published_days} / ${month.expected_days}`);
      cell(row, labels[month.status] || `${month.days_overdue}d overdue`,
        month.status === "complete" ? "status-healthy" : `status-${month.status}`);
    }
  } catch {
    unavailable("The source monitor results could not be loaded.");
  }
}

async function renderAvailability() {
  try {
    const response = await fetch("availability.json", { cache: "no-cache" });
    if (!response.ok) throw new Error("Availability report unavailable");
    const report = await response.json();
    if (!report.latest_snapshot) {
      put("availability-status", "Waiting for the first published observation.");
      return;
    }
    const checked = new Date(report.latest_snapshot).toLocaleString("en-CA", { timeZone: "America/Toronto", timeZoneName: "short" });
    const stale = Date.now() - report.latest_snapshot > 36 * 60 * 60 * 1000;
    const snapshotLabel = report.snapshots === 1 ? "snapshot" : "snapshots";
    const rankedLabel = report.ranked_count === 1 ? "station qualifies" : "stations qualify";
    const coverage = `${number.format(report.snapshots)} network ${snapshotLabel} in the last 28 days. Latest collection: ${checked}.`;
    const summary = stale ? "Collection is out of date."
      : report.ranked_count ? `${report.ranked_count} ${rankedLabel} for the combined ranking.`
      : "Collecting history. Stations below are shown in summer demand order until enough availability observations are recorded.";
    put("availability-status", `${summary} ${coverage}`);
    const rows = byId("availability-rows");
    for (const station of report.candidates.slice(0, 10)) {
      const row = rows.insertRow();
      cell(row, stale ? "—" : (station.availability_rank ?? "—"));
      cell(row, station.station_name);
      cell(row, decimal.format(station.weekly_casual));
      cell(row, station.valid_hours ? `${station.empty_hours} / ${station.valid_hours}` : "—");
      cell(row, station.empty_share === null ? "—" : percent.format(station.empty_share));
    }
  } catch {
    put("availability-status", "Station observations are temporarily unavailable.");
  }
}

function renderHealth() {
  const select = byId("health-select");
  const months = [...new Set(dataset.health.map(day => day.service_date.slice(0, 7)))];
  for (const month of months.toReversed()) option(select, month, month);

  function showMonth() {
    const selected = select.value;
    const tbody = byId("health-rows");
    tbody.replaceChildren();
    const month = dataset.months.find(row => row.month.startsWith(selected));
    const loaded = month ? new Date(month.loaded_at).toLocaleString("en-CA", { timeZone: "America/Toronto", timeZoneName: "short" }) : null;
    put("health-detail", loaded ? `Last loaded ${loaded} · ${number.format(month.raw_rows)} source rows` : "No load recorded for this month.");
    for (const day of dataset.health.filter(row => row.service_date.startsWith(selected))) {
      const row = tbody.insertRow();
      cell(row, day.service_date);
      cell(row, day.raw_rows === null ? "—" : number.format(day.raw_rows));
      cell(row, day.accepted_rows === null ? "—" : number.format(day.accepted_rows));
      cell(row, day.raw_rows === null ? "—" : number.format(day.invalid_rows + day.duplicate_rows));
      cell(row, day.status[0].toUpperCase() + day.status.slice(1), `status-${day.status}`);
    }
  }
  select.addEventListener("change", showMonth);
  showMonth();
  const missing = dataset.health.filter(day => day.status === "missing").length;
  const review = dataset.health.filter(day => day.status === "review").length;
  const invalid = dataset.months.reduce((total, month) => total + month.invalid_rows, 0);
  const duplicates = dataset.months.reduce((total, month) => total + month.duplicate_rows, 0);
  const unassigned = dataset.archives.reduce((total, archive) => total + archive.unassigned_rows, 0);
  put("expected", number.format(dataset.health.length));
  put("flagged", number.format(missing + review));
  put("flags-detail", `${missing} missing · ${review} flagged for review`);
  put("rejected", number.format(invalid + duplicates + unassigned));
  put("reject-detail", `${number.format(invalid)} invalid · ${number.format(duplicates)} duplicate · ${number.format(unassigned)} unassigned date`);

  for (const [label, stats] of [
    ["Trip-level fact", dataset.benchmark.trip_fact],
    ["Station-day mart", dataset.benchmark.daily_mart],
  ]) {
    const row = byId("benchmark-rows").insertRow();
    cell(row, label);
    cell(row, number.format(stats.scanned_rows));
    cell(row, `${stats.warm_median_ms.toFixed(2)} ms`);
  }
}

async function initialize() {
  const response = await fetch("dashboard-data.json");
  if (!response.ok) throw new Error(`Dashboard data request failed with ${response.status}`);
  dataset = await response.json();
  const { casual_trips, member_trips, mart_rows } = dataset.summary;
  const total = casual_trips + member_trips;
  put("all-trips", number.format(total));
  put("casual-trips", number.format(casual_trips));
  put("casual-context", `${percent.format(casual_trips / total)} of accepted trips`);
  put("eligible-stations", number.format(dataset.shortlist.length));
  put("compression", `${decimal.format(total / mart_rows)}×`);
  renderStations();
  initPilotComparator(dataset.shortlist);
  renderTrends();
  renderHealth();
  void renderFreshness();
  void renderAvailability();
  for (const field of ["cost", "margin"]) byId(field).addEventListener("input", calculate);
  calculate();
  put("load-status", "");
}

initialize().catch(error => {
  put("load-status", "The dashboard could not load its data. Reload to try again.");
  console.error(error);
});
