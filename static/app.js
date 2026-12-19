"use strict";

let lastPayload = null;
let lastResult = null;
const form = document.getElementById("form");

function payloadFromForm() {
  const formData = new FormData(form);
  const payload = Object.fromEntries(formData.entries());
  payload.users = payload.users.trim();
  payload.storage_gb = payload.storage_gb || "0";
  payload.data_out_gb = payload.data_out_gb || "0";
  payload.os_control = formData.has("os_control");
  payload.data_must_stay_on_campus = formData.has("data_must_stay_on_campus");
  if (payload.template === "custom") {
    payload.traffic_curve = (payload.traffic_curve || "").split(",").map(value => value.trim());
  } else {
    delete payload.traffic_curve;
  }
  return payload;
}

function money(value) {
  return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error("The server returned an unreadable response.");
  }
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

function setError(id, message) {
  document.getElementById(id).textContent = message || "";
}

function showEstimate(data) {
  document.getElementById("output").classList.remove("hidden");
  const rec = document.getElementById("rec");
  rec.replaceChildren();
  [
    [data.recommendation.service_model, data.recommendation.service_reason],
    [data.recommendation.deployment_model + " cloud", data.recommendation.deployment_reason]
  ].forEach(([title, reason]) => {
    const card = document.createElement("div");
    const heading = document.createElement("b");
    heading.textContent = title;
    const description = document.createElement("p");
    description.textContent = reason;
    card.append(heading, description);
    rec.appendChild(card);
  });

  const costs = document.getElementById("costs");
  costs.replaceChildren();
  Object.entries(data.monthly_costs).forEach(([name, cost]) => {
    const card = document.createElement("article");
    const heading = document.createElement("h3");
    heading.textContent = name;
    const total = document.createElement("strong");
    total.textContent = money(cost.total);
    const detail = document.createElement("p");
    detail.textContent = cost.detail;
    const breakdown = document.createElement("small");
    breakdown.textContent = `Compute ${money(cost.compute)} · Storage ${money(cost.storage)} · Transfer ${money(cost.transfer)}`;
    card.append(heading, total, detail, breakdown);
    costs.appendChild(card);
  });
  document.getElementById("costAssumptions").textContent = data.cost_assumptions.join(" ");

  const scaling = data.scaling;
  const summary = document.createElement("p");
  summary.textContent = `Peak fixed provisioning: ${scaling.fixed_peak_instances} instances · estimated waste: ${scaling.overprovisioning_waste_percent}% · savings: ${scaling.savings_percent}% (${money(scaling.money_saved_vs_fixed)}/month)`;
  const breach = document.createElement("p");
  breach.textContent = "SLA breach hours (0–23): " + (scaling.sla_breach_hours.length ? scaling.sla_breach_hours.join(", ") : "None");
  const hours = document.createElement("div");
  hours.className = "hours";
  scaling.hours.forEach(hour => {
    const cell = document.createElement("span");
    cell.title = `${hour.requests_per_second} req/s; ${hour.needed_instances} needed; ${hour.scaled_instances} provisioned`;
    cell.textContent = `H${hour.hour}`;
    const count = document.createElement("b");
    count.textContent = `${hour.scaled_instances}/${hour.needed_instances}`;
    cell.appendChild(count);
    hours.appendChild(cell);
  });
  const explanation = document.createElement("small");
  explanation.textContent = scaling.assumptions.join(" ") + " " + scaling.note;
  const scalingTarget = document.getElementById("scaling");
  scalingTarget.replaceChildren(summary, breach, hours, explanation);
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  setError("formError", "");
  try {
    const payload = payloadFromForm();
    const data = await requestJson("/api/estimate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    lastPayload = payload;
    lastResult = data;
    showEstimate(data);
  } catch (error) {
    lastPayload = null;
    lastResult = null;
    setError("formError", error.message);
  }
});

document.getElementById("save").addEventListener("click", async () => {
  setError("formError", "");
  try {
    const payload = payloadFromForm();
    const data = await requestJson("/api/scenarios", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    lastPayload = payload;
    lastResult = data.result;
    showEstimate(data.result);
    const target = document.getElementById("saveLink");
    target.replaceChildren();
    const paragraph = document.createElement("p");
    paragraph.append("Saved scenario: ");
    const link = document.createElement("a");
    link.href = data.share_url;
    link.textContent = location.origin + data.share_url;
    paragraph.appendChild(link);
    target.appendChild(paragraph);
    await loadScenarios();
  } catch (error) {
    setError("formError", error.message);
  }
});

async function loadScenarios() {
  setError("compareError", "");
  const list = document.getElementById("scenarioList");
  list.textContent = "Loading…";
  try {
    const data = await requestJson("/api/scenarios?limit=50");
    list.replaceChildren();
    if (!data.scenarios.length) {
      list.textContent = "No scenarios have been saved yet.";
      return;
    }
    const items = document.createElement("div");
    items.className = "scenario-items";
    data.scenarios.forEach(scenario => {
      const row = document.createElement("label");
      row.className = "scenario-row";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.name = "compareScenario";
      checkbox.value = scenario.id;
      const link = document.createElement("a");
      link.href = "/scenario/" + encodeURIComponent(scenario.id);
      link.textContent = scenario.name + " · " + scenario.id;
      row.append(checkbox, link);
      items.appendChild(row);
    });
    const compare = document.createElement("button");
    compare.type = "button";
    compare.textContent = "Compare selected two";
    compare.addEventListener("click", compareSelected);
    list.append(items, compare);
  } catch (error) {
    list.textContent = error.message;
  }
}

async function compareSelected() {
  setError("compareError", "");
  const ids = Array.from(document.querySelectorAll('input[name="compareScenario"]:checked')).map(input => input.value);
  try {
    const query = new URLSearchParams();
    ids.forEach(id => query.append("ids", id));
    const data = await requestJson("/api/compare?" + query.toString());
    const output = document.getElementById("compareResult");
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(data.scenarios.map(item => ({
      id: item.id,
      name: item.name,
      monthly_costs: item.result.monthly_costs,
      recommendation: item.result.recommendation
    })), null, 2);
    output.replaceChildren(pre);
  } catch (error) {
    setError("compareError", error.message);
  }
}

document.getElementById("refreshScenarios").addEventListener("click", loadScenarios);
