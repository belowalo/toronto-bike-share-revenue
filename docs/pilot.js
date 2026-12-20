"use strict";

const pilotMetrics = [
  { label: "Paid starts at pilot and control docks", key: "direct", example: [1200, 1430, 1180, 1240] },
  { label: "Paid starts at nearby docks", key: "nearby", example: [400, 375, 390, 410] },
  { label: "Contribution across each dock group (CAD)", key: "contribution", example: [4800, 5415, 4710, 4950], signed: true },
];
const pilotPeriods = ["Treated before", "Treated during", "Control before", "Control during"];
const pilotCurrency = new Intl.NumberFormat("en-CA", { style: "currency", currency: "CAD", maximumFractionDigits: 2 });
const pilotNumber = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 2 });

function differenceInDifferences([treatedBefore, treatedDuring, controlBefore, controlDuring]) {
  return (treatedDuring - treatedBefore) - (controlDuring - controlBefore);
}

function initPilotScorecard() {
  const form = document.getElementById("pilot-form");
  const fields = document.getElementById("pilot-inputs");
  const cost = document.getElementById("pilot-cost");
  const output = document.getElementById("pilot-results");
  const status = document.getElementById("score-context");
  let exampleActive = false;
  const inputs = new Map();

  for (const measure of pilotMetrics) {
    const row = fields.insertRow();
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = measure.label;
    row.append(heading);
    inputs.set(measure.key, pilotPeriods.map(period => {
      const input = document.createElement("input");
      input.type = "number";
      input.step = "any";
      if (!measure.signed) input.min = "0";
      input.setAttribute("aria-label", `${measure.label}, ${period}`);
      row.insertCell().append(input);
      return input;
    }));
  }

  function update() {
    output.replaceChildren();
    const read = key => inputs.get(key).map(input => input.valueAsNumber);
    const direct = read("direct");
    const nearby = read("nearby");
    const contribution = read("contribution");
    const valid = values => values.every(Number.isFinite);
    const add = (label, value) => {
      const group = document.createElement("div");
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      group.append(term, description);
      output.append(group);
    };
    const paidLift = valid(direct) && direct.every(value => value >= 0)
      ? differenceInDifferences(direct) : null;
    const nearbyLift = valid(nearby) && nearby.every(value => value >= 0)
      ? differenceInDifferences(nearby) : null;
    add("Incremental paid rides / week", paidLift === null ? "—" : pilotNumber.format(paidLift));
    add("Nearby paid ride change / week", nearbyLift === null ? "—" : pilotNumber.format(nearbyLift));
    add("Net paid rides across dock groups / week", paidLift === null || nearbyLift === null
      ? "—" : pilotNumber.format(paidLift + nearbyLift));
    const weeklyCost = cost.valueAsNumber;
    const net = valid(contribution) && Number.isFinite(weeklyCost) && weeklyCost >= 0
      ? differenceInDifferences(contribution) - weeklyCost : null;
    add("Net incremental contribution / week", net === null ? "—" : pilotCurrency.format(net));

    status.textContent = exampleActive
      ? "Illustrative example using simulated pilot and control data."
      : "The scorecard subtracts the control group’s before-to-during change from the treated group’s change. A negative nearby change may indicate displacement.";
  }

  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("input", update);
  document.getElementById("score-example").addEventListener("click", () => {
    for (const measure of pilotMetrics) {
      inputs.get(measure.key).forEach((input, index) => { input.value = measure.example[index]; });
    }
    cost.value = 300;
    exampleActive = true;
    update();
  });
  document.getElementById("score-clear").addEventListener("click", () => {
    form.reset();
    exampleActive = false;
    update();
  });
  update();
}

function initPilotComparator(shortlist) {
  const picker = document.getElementById("match-station");
  const result = document.getElementById("match-result");
  for (const station of shortlist.slice(0, 50)) {
    picker.add(new Option(station.station_name, station.station_id));
  }
  const hasCoordinates = station => Number.isFinite(station.lat) && Number.isFinite(station.lon);
  const island = station => station.lat < 43.631 && station.lon > -79.396;
  const distance = (a, b) => 111.195 * Math.hypot(b.lat - a.lat, (b.lon - a.lon) * Math.cos(a.lat * Math.PI / 180));

  function match() {
    const pilot = shortlist.find(station => String(station.station_id) === picker.value);
    if (!pilot || !hasCoordinates(pilot) || !pilot.weekly_casual) {
      result.textContent = "This station is missing location or demand information needed for matching.";
      return;
    }
    const matches = [];
    for (const candidate of shortlist) {
      if (candidate.station_id === pilot.station_id || !hasCoordinates(candidate) || island(candidate) !== island(pilot)) continue;
      const km = distance(pilot, candidate);
      const ratio = candidate.weekly_casual / pilot.weekly_casual;
      const mixDifference = Math.abs(candidate.casual_share - pilot.casual_share);
      if (km < .8 || km > 3 || ratio < .5 || ratio > 2 || mixDifference > .2) continue;
      matches.push({ candidate, km, score: Math.abs(Math.log(ratio)) + mixDifference + km / 10 });
    }
    matches.sort((a, b) => a.score - b.score || a.candidate.station_id - b.candidate.station_id);
    const best = matches[0];
    result.textContent = best
      ? `Potential comparison: ${best.candidate.station_name} · ${best.km.toFixed(1)} km away · ${pilotNumber.format(best.candidate.weekly_casual)} casual starts per week versus ${pilotNumber.format(pilot.weekly_casual)} at the pilot dock.`
      : "No comparison meets this screen. Use a cluster-level or multi-station control and check pre-pilot trends before making causal claims.";
  }
  picker.addEventListener("change", match);
  match();
}

initPilotScorecard();
