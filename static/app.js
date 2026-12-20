"use strict";

const form = document.getElementById("form");
let lastPayload = null;
let lastResult = null;
let scenariosLoaded = false;
let toastTimer = null;

const viewTitles = {
  dashboard: "Dashboard",
  advisor: "Cost advisor",
  simulator: "Workload simulator",
  scenarios: "Saved scenarios",
  compare: "Compare scenarios",
  "rate-card": "Rate card"
};

function money(value) {
  return "₹" + Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function requestJson(url, options) {
  return fetch(url, options || {}).then(async function (response) {
    let data;
    try {
      data = await response.json();
    } catch (error) {
      throw new Error("The server returned an unreadable response.");
    }
    if (!response.ok) throw new Error(data.error || "The request failed.");
    return data;
  });
}

function byId(id) {
  return document.getElementById(id);
}

function setText(id, value) {
  const element = byId(id);
  if (element) element.textContent = value;
}

function showError(id, message) {
  setText(id, message || "");
}

function showToast(message, kind) {
  const toast = byId("toast");
  if (!toast) return;
  setText("toastMessage", message);
  toast.classList.toggle("toast-error", kind === "error");
  toast.hidden = false;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(function () { toast.hidden = true; }, 4200);
}

function setBusy(button, busy) {
  if (!button) return;
  button.disabled = busy;
  button.classList.toggle("is-loading", busy);
  button.setAttribute("aria-busy", busy ? "true" : "false");
}

function showView(name, updateLocation) {
  const target = document.querySelector('.app-view[data-view="' + name + '"]');
  if (!target) return;
  document.querySelectorAll(".app-view").forEach(function (view) {
    const active = view === target;
    view.classList.toggle("is-active", active);
    view.hidden = !active;
  });
  document.querySelectorAll("[data-view-link]").forEach(function (link) {
    const active = link.dataset.viewLink === name;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  setText("pageCrumb", viewTitles[name] || "Dashboard");
  if (updateLocation) history.replaceState(null, "", "#" + name);
  document.querySelector(".app-shell").classList.remove("sidebar-open");
  const menu = byId("sidebarToggle");
  if (menu) menu.setAttribute("aria-expanded", "false");
  if (name === "scenarios" && !scenariosLoaded) loadScenarios();
  if (name === "compare") updateSelectedCount();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function payloadFromForm() {
  const data = new FormData(form);
  const payload = Object.fromEntries(data.entries());
  payload.users = payload.users.trim();
  payload.storage_gb = payload.storage_gb || "0";
  payload.data_out_gb = payload.data_out_gb || "0";
  payload.os_control = data.has("os_control");
  payload.data_must_stay_on_campus = data.has("data_must_stay_on_campus");
  if (payload.template === "custom") {
    payload.traffic_curve = (payload.traffic_curve || "").split(",").map(function (value) { return value.trim(); });
  } else {
    delete payload.traffic_curve;
  }
  return payload;
}

function selectedOption(data) {
  const model = data.recommendation.service_model;
  if (model === "IaaS") return ["On-demand IaaS", data.monthly_costs["On-demand IaaS"]];
  if (model === "PaaS") return ["PaaS", data.monthly_costs.PaaS];
  return ["SaaS", data.monthly_costs.SaaS];
}

function appendIconLabel(parent, title, text) {
  const wrapper = document.createElement("div");
  wrapper.className = "recommendation-detail";
  const heading = document.createElement("strong");
  heading.textContent = title;
  const paragraph = document.createElement("p");
  paragraph.textContent = text;
  wrapper.append(heading, paragraph);
  parent.appendChild(wrapper);
}

const tradeoffs = {
  "On-demand IaaS": "Virtual-machine control with compute billed hourly. You manage the guest OS and application stack.",
  "Reserved IaaS": "Reserved VM compute with the rate-card discount assumption. The reservation assumes all monthly hours qualify.",
  "PaaS": "Managed application instances billed by capacity. The estimate uses peak traffic and the supplied instance rate.",
  "SaaS": "Per-user monthly pricing for a ready-made product; it is not custom application hosting.",
  "On-premise": "Local server capacity with amortized equipment and monthly upkeep. This estimate excludes unlisted facility costs."
};

function renderModelCards(data) {
  const target = byId("costs");
  target.replaceChildren();
  const recommended = data.recommendation.service_model;
  Object.entries(data.monthly_costs).forEach(function (entry) {
    const name = entry[0];
    const cost = entry[1];
    const model = name.indexOf("IaaS") === 0 ? "IaaS" : name;
    const isRecommended = model === recommended;
    const card = document.createElement("article");
    card.className = "model-card" + (isRecommended ? " model-card-recommended" : "");
    const top = document.createElement("div");
    top.className = "model-card-top";
    const type = document.createElement("span");
    type.className = "model-type";
    type.textContent = name === "On-premise" ? "ON-PREMISES" : model.toUpperCase();
    top.appendChild(type);
    if (isRecommended) {
      const badge = document.createElement("span");
      badge.className = "recommended-badge";
      badge.textContent = "Recommended fit";
      top.appendChild(badge);
    }
    const title = document.createElement("h3");
    title.textContent = name;
    const total = document.createElement("strong");
    total.className = "model-total";
    total.textContent = money(cost.total);
    const unit = document.createElement("small");
    unit.textContent = "estimated / month";
    const detail = document.createElement("p");
    detail.className = "model-detail";
    detail.textContent = cost.detail;
    const tradeoff = document.createElement("p");
    tradeoff.className = "model-tradeoff";
    tradeoff.textContent = tradeoffs[name] || "";
    const breakdown = document.createElement("div");
    breakdown.className = "model-mini-breakdown";
    [["Compute", cost.compute], ["Storage", cost.storage], ["Data out", cost.transfer]].forEach(function (part) {
      const cell = document.createElement("span");
      cell.textContent = part[0] + " " + money(part[1]);
      breakdown.appendChild(cell);
    });
    card.append(top, title, total, unit, detail, tradeoff, breakdown);
    target.appendChild(card);
  });
}

function renderCostChart(target, costs) {
  target.replaceChildren();
  target.classList.remove("empty-chart");
  const values = Object.entries(costs);
  const max = Math.max.apply(null, values.map(function (item) { return Number(item[1].total); }).concat([1]));
  values.forEach(function (item) {
    const name = item[0];
    const value = item[1];
    const row = document.createElement("div");
    row.className = "bar-row";
    const label = document.createElement("span");
    label.className = "bar-label";
    label.textContent = name;
    const track = document.createElement("span");
    track.className = "bar-track";
    const fill = document.createElement("span");
    fill.className = "bar-fill";
    fill.style.width = Math.max(2, Number(value.total) / max * 100) + "%";
    track.appendChild(fill);
    const amount = document.createElement("strong");
    amount.className = "bar-value";
    amount.textContent = money(value.total);
    row.append(label, track, amount);
    target.appendChild(row);
  });
}

function renderBreakdown(data, selected) {
  const target = byId("breakdownGrid");
  const key = selected[0];
  const cost = selected[1];
  setText("breakdownTitle", key + " · 30-day estimate");
  target.replaceChildren();
  [["Compute", cost.compute, "Instance or user charge"], ["Storage", cost.storage, "GB-month assumption"], ["Data transfer", cost.transfer, "Outbound data assumption"], ["Total", cost.total, "Estimated monthly total"]].forEach(function (item, index) {
    const card = document.createElement("div");
    card.className = "breakdown-item" + (index === 3 ? " breakdown-total" : "");
    const label = document.createElement("span");
    label.textContent = item[0];
    const amount = document.createElement("strong");
    amount.textContent = money(item[1]);
    const note = document.createElement("small");
    note.textContent = item[2];
    card.append(label, amount, note);
    target.appendChild(card);
  });
  const assumptions = byId("costAssumptions");
  assumptions.replaceChildren();
  data.cost_assumptions.forEach(function (text) {
    const li = document.createElement("li");
    li.textContent = text;
    assumptions.appendChild(li);
  });
}

function renderRecommendation(data) {
  const target = byId("recommendation");
  target.replaceChildren();
  const mark = document.createElement("span");
  mark.className = "recommendation-mark";
  mark.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>';
  const content = document.createElement("div");
  content.className = "recommendation-content";
  const kicker = document.createElement("span");
  kicker.className = "section-kicker";
  kicker.textContent = "BEST-FIT MODEL";
  const heading = document.createElement("h2");
  heading.textContent = data.recommendation.service_model + " is recommended";
  const reason = document.createElement("p");
  reason.textContent = data.recommendation.service_reason;
  const deployment = document.createElement("p");
  deployment.className = "deployment-reason";
  deployment.textContent = data.recommendation.deployment_model + " deployment · " + data.recommendation.deployment_reason;
  content.append(kicker, heading, reason, deployment);
  target.append(mark, content);
}

function updateDashboard(data, selected) {
  const peak = Math.max.apply(null, data.workload.traffic_curve);
  setText("metricMonthlyCost", money(selected[1].total));
  setText("metricMonthlyLabel", selected[0] + " at the recommended model");
  setText("metricServiceModel", data.recommendation.service_model);
  setText("metricServiceLabel", data.recommendation.deployment_model + " deployment recommendation");
  setText("metricSavings", money(data.scaling.money_saved_vs_fixed));
  setText("metricSavingsLabel", data.scaling.savings_percent + "% vs fixed peak provisioning");
  setText("metricCapacity", Number(peak).toLocaleString("en-IN") + " req/s");
  const needed = data.scaling.fixed_peak_instances;
  setText("metricCapacityLabel", needed + " peak PaaS instance" + (needed === 1 ? "" : "s") + " at target utilization");
  renderCostChart(byId("dashboardCostChart"), data.monthly_costs);
  const summary = byId("dashboardRecommendation");
  summary.replaceChildren();
  const model = document.createElement("span");
  model.className = "summary-model-tag";
  model.textContent = data.recommendation.service_model;
  const reason = document.createElement("p");
  reason.textContent = data.recommendation.service_reason;
  const deployment = document.createElement("div");
  deployment.className = "summary-deployment";
  deployment.textContent = data.recommendation.deployment_model + " deployment";
  summary.append(model, reason, deployment);
}

function showEstimate(data) {
  lastResult = data;
  const selected = selectedOption(data);
  byId("estimateResults").hidden = false;
  setText("resultSubtitle", "Estimate for " + data.workload.app_name + " · peak " + Math.max.apply(null, data.workload.traffic_curve).toLocaleString("en-IN") + " requests/second");
  renderRecommendation(data);
  renderModelCards(data);
  renderCostChart(byId("costChart"), data.monthly_costs);
  renderBreakdown(data, selected);
  updateDashboard(data, selected);
  renderSimulator(data.scaling);
}

function createSvgElement(name, attrs) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.keys(attrs || {}).forEach(function (key) { element.setAttribute(key, attrs[key]); });
  return element;
}

function renderSimulator(simulation) {
  if (!simulation) return;
  byId("simulatorEmpty").hidden = true;
  byId("simulatorResults").hidden = false;
  setText("simFixed", simulation.fixed_peak_instances);
  setText("simWaste", simulation.overprovisioning_waste_percent + "%");
  setText("simSavings", simulation.savings_percent + "%");
  setText("simSavingsDollars", money(simulation.money_saved_vs_fixed) + " estimated / month");
  setText("simBreachCount", simulation.sla_breach_hours.length);
  drawCapacityChart(simulation);
  drawInstanceChart(simulation);
  const breaches = byId("breachList");
  breaches.replaceChildren();
  if (simulation.sla_breach_hours.length) {
    simulation.sla_breach_hours.forEach(function (hour) {
      const pill = document.createElement("span");
      pill.className = "breach-pill";
      pill.textContent = "Hour " + hour;
      breaches.appendChild(pill);
    });
  } else {
    const safe = document.createElement("span");
    safe.className = "safe-state";
    safe.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg> No breach hours in this estimate';
    breaches.appendChild(safe);
  }
  const assumptions = byId("simulatorAssumptions");
  assumptions.replaceChildren();
  simulation.assumptions.forEach(function (text) {
    const p = document.createElement("p");
    p.textContent = text;
    assumptions.appendChild(p);
  });
  const note = document.createElement("p");
  note.className = "simulation-note";
  note.textContent = simulation.note;
  assumptions.appendChild(note);
}

function drawCapacityChart(simulation) {
  const target = byId("simulatorChart");
  target.replaceChildren();
  const width = 900;
  const height = 300;
  const plot = { left: 52, top: 24, right: 875, bottom: 240 };
  const maxDemand = Math.max.apply(null, simulation.hours.map(function (hour) { return hour.requests_per_second; }).concat([1]));
  const fixedCap = simulation.fixed_peak_instances * 150 * 0.7;
  const maximum = Math.max(maxDemand, fixedCap, 1);
  const svg = createSvgElement("svg", { viewBox: "0 0 " + width + " " + height, role: "img", "aria-label": "24-hour request demand compared with elastic and fixed PaaS capacity" });
  const y = function (value) { return plot.bottom - (value / maximum) * (plot.bottom - plot.top); };
  const x = function (hour) { return plot.left + hour * (plot.right - plot.left) / 23; };
  for (let tick = 0; tick <= 4; tick++) {
    const value = maximum * tick / 4;
    const yPos = y(value);
    svg.appendChild(createSvgElement("line", { x1: plot.left, y1: yPos, x2: plot.right, y2: yPos, class: "chart-grid-line" }));
    const label = createSvgElement("text", { x: plot.left - 10, y: yPos + 4, "text-anchor": "end", class: "svg-axis-label" });
    label.textContent = Math.round(value).toLocaleString("en-IN");
    svg.appendChild(label);
  }
  [0, 6, 12, 18, 23].forEach(function (hour) {
    const label = createSvgElement("text", { x: x(hour), y: plot.bottom + 23, "text-anchor": "middle", class: "svg-axis-label" });
    label.textContent = "H" + hour;
    svg.appendChild(label);
  });
  function pathFor(values) {
    return values.map(function (value, index) { return (index === 0 ? "M" : "L") + x(index).toFixed(1) + " " + y(value).toFixed(1); }).join(" ");
  }
  const demand = simulation.hours.map(function (hour) { return hour.requests_per_second; });
  const elastic = simulation.hours.map(function (hour) { return hour.scaled_instances * 150 * 0.7; });
  const fixed = simulation.hours.map(function () { return fixedCap; });
  const area = pathFor(demand) + " L" + x(23) + " " + plot.bottom + " L" + x(0) + " " + plot.bottom + " Z";
  svg.appendChild(createSvgElement("path", { d: area, class: "demand-area" }));
  svg.appendChild(createSvgElement("path", { d: pathFor(fixed), class: "capacity-line capacity-fixed" }));
  svg.appendChild(createSvgElement("path", { d: pathFor(elastic), class: "capacity-line capacity-elastic" }));
  svg.appendChild(createSvgElement("path", { d: pathFor(demand), class: "capacity-line capacity-demand" }));
  simulation.hours.forEach(function (hour, index) {
    const point = createSvgElement("circle", { cx: x(index), cy: y(hour.requests_per_second), r: 3.2, class: simulation.sla_breach_hours.indexOf(index) >= 0 ? "demand-point breach-point" : "demand-point" });
    const title = createSvgElement("title", {});
    title.textContent = "Hour " + index + ": " + hour.requests_per_second + " req/s; " + hour.scaled_instances + " scaled instance(s)";
    point.appendChild(title);
    svg.appendChild(point);
  });
  target.appendChild(svg);
}

function drawInstanceChart(simulation) {
  const target = byId("instanceChart");
  target.replaceChildren();
  const max = Math.max.apply(null, simulation.hours.map(function (hour) { return Math.max(hour.needed_instances, hour.scaled_instances); }).concat([1]));
  simulation.hours.forEach(function (hour) {
    const cell = document.createElement("div");
    cell.className = "instance-cell";
    cell.title = "Hour " + hour.hour + ": " + hour.scaled_instances + " provisioned, " + hour.needed_instances + " needed";
    const bars = document.createElement("div");
    bars.className = "instance-bars";
    const scaled = document.createElement("span");
    scaled.className = "instance-bar instance-scaled";
    scaled.style.height = Math.max(5, hour.scaled_instances / max * 100) + "%";
    const needed = document.createElement("span");
    needed.className = "instance-bar instance-needed";
    needed.style.height = Math.max(5, hour.needed_instances / max * 100) + "%";
    bars.append(scaled, needed);
    const label = document.createElement("small");
    label.textContent = String(hour.hour).padStart(2, "0");
    cell.append(bars, label);
    target.appendChild(cell);
  });
}

function updateSelectedCount() {
  const count = document.querySelectorAll('input[name="compareScenario"]:checked').length;
  setText("selectedCount", count + " selected");
}

function addScenarioRow(container, scenario) {
  const row = document.createElement("article");
  row.className = "scenario-row";
  const select = document.createElement("label");
  select.className = "scenario-select";
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.name = "compareScenario";
  checkbox.value = scenario.id;
  checkbox.setAttribute("aria-label", "Select " + scenario.name + " for comparison");
  checkbox.addEventListener("change", updateSelectedCount);
  const checkmark = document.createElement("span");
  checkmark.className = "table-checkbox";
  select.append(checkbox, checkmark);
  const info = document.createElement("div");
  info.className = "scenario-info";
  const link = document.createElement("a");
  link.className = "scenario-name";
  link.href = "/scenario/" + encodeURIComponent(scenario.id);
  link.textContent = scenario.name;
  const id = document.createElement("span");
  id.className = "scenario-id";
  id.textContent = scenario.id;
  info.append(link, id);
  const date = document.createElement("time");
  date.className = "scenario-date";
  const parsed = new Date(scenario.created_at);
  date.textContent = Number.isNaN(parsed.getTime()) ? "Saved scenario" : parsed.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  date.dateTime = Number.isNaN(parsed.getTime()) ? "" : parsed.toISOString();
  const actions = document.createElement("div");
  actions.className = "scenario-actions";
  const open = document.createElement("a");
  open.className = "table-action";
  open.href = link.href;
  open.textContent = "Open";
  const share = document.createElement("button");
  share.type = "button";
  share.className = "table-action";
  share.textContent = "Copy link";
  share.addEventListener("click", function () {
    const url = new URL(link.href, location.origin).href;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(function () { showToast("Scenario link copied."); }).catch(function () { showToast(url); });
    } else {
      showToast(url);
    }
  });
  actions.append(open, share);
  row.append(select, info, date, actions);
  container.appendChild(row);
}

async function loadScenarios() {
  const container = byId("scenarioList");
  if (!container) return;
  const refresh = byId("refreshScenarios");
  setBusy(refresh, true);
  showError("scenarioError", "");
  container.classList.add("is-loading");
  container.innerHTML = '<div class="loading-row"><span class="skeleton skeleton-square"></span><span class="skeleton skeleton-line"></span><span class="skeleton skeleton-line short"></span></div><div class="loading-row"><span class="skeleton skeleton-square"></span><span class="skeleton skeleton-line"></span><span class="skeleton skeleton-line short"></span></div>';
  try {
    const data = await requestJson("/api/scenarios?limit=50");
    scenariosLoaded = true;
    container.replaceChildren();
    const count = data.scenarios.length;
    setText("scenarioSummary", count + " scenario" + (count === 1 ? "" : "s"));
    const badge = byId("scenarioCount");
    badge.textContent = String(count);
    badge.hidden = count === 0;
    if (!count) {
      const empty = document.createElement("div");
      empty.className = "empty-state compact-empty";
      const icon = document.createElement("span");
      icon.className = "empty-icon";
      icon.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-layers"></use></svg>';
      const heading = document.createElement("h3");
      heading.textContent = "No saved scenarios yet";
      const text = document.createElement("p");
      text.textContent = "Save an estimate to create a shareable scenario and compare it later.";
      const button = document.createElement("button");
      button.className = "button button-secondary";
      button.type = "button";
      button.textContent = "Create an estimate";
      button.addEventListener("click", function () { showView("advisor", true); });
      empty.append(icon, heading, text, button);
      container.appendChild(empty);
    } else {
      const header = document.createElement("div");
      header.className = "scenario-table-head";
      ["", "SCENARIO", "SAVED", "ACTIONS"].forEach(function (text) {
        const item = document.createElement("span");
        item.textContent = text;
        header.appendChild(item);
      });
      container.appendChild(header);
      data.scenarios.forEach(function (scenario) { addScenarioRow(container, scenario); });
      const compareBar = document.createElement("div");
      compareBar.className = "scenario-compare-bar";
      const hint = document.createElement("span");
      hint.textContent = "Select exactly two scenarios to compare their estimates.";
      const action = document.createElement("button");
      action.className = "button button-primary";
      action.type = "button";
      action.dataset.compareRun = "";
      action.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-scale"></use></svg> Compare selected';
      action.addEventListener("click", compareSelected);
      compareBar.append(hint, action);
      container.appendChild(compareBar);
    }
  } catch (error) {
    scenariosLoaded = false;
    container.replaceChildren();
    showError("scenarioError", error.message);
    setText("scenarioSummary", "Could not load");
  } finally {
    container.classList.remove("is-loading");
    setBusy(refresh, false);
    updateSelectedCount();
  }
}

async function compareSelected() {
  showError("compareError", "");
  const ids = Array.from(document.querySelectorAll('input[name="compareScenario"]:checked')).map(function (input) { return input.value; });
  if (ids.length !== 2) {
    showError("compareError", "Select exactly two saved scenarios in the library.");
    showView("scenarios", true);
    return;
  }
  const button = document.querySelector("[data-compare-run]");
  setBusy(button, true);
  try {
    const query = new URLSearchParams();
    ids.forEach(function (id) { query.append("ids", id); });
    const data = await requestJson("/api/compare?" + query.toString());
    renderComparison(data.scenarios);
    showView("compare", true);
    byId("compareResult").hidden = false;
  } catch (error) {
    showError("compareError", error.message);
    showView("compare", true);
  } finally {
    setBusy(button, false);
  }
}

function renderComparison(scenarios) {
  const target = byId("compareResult");
  target.replaceChildren();
  scenarios.forEach(function (scenario) {
    const card = document.createElement("article");
    card.className = "surface-card compare-card";
    const heading = document.createElement("div");
    heading.className = "section-kicker";
    heading.textContent = "SAVED SCENARIO";
    const title = document.createElement("h2");
    title.textContent = scenario.name;
    const model = document.createElement("div");
    model.className = "compare-model";
    model.textContent = scenario.result.recommendation.service_model + " · " + scenario.result.recommendation.deployment_model;
    card.append(heading, title, model);
    Object.entries(scenario.result.monthly_costs).forEach(function (entry) {
      const line = document.createElement("div");
      line.className = "compare-cost-line";
      const name = document.createElement("span");
      name.textContent = entry[0];
      const value = document.createElement("strong");
      value.textContent = money(entry[1].total);
      line.append(name, value);
      card.appendChild(line);
    });
    target.appendChild(card);
  });
}

function setCustomCurveVisibility() {
  const select = byId("template");
  const wrap = byId("customCurveWrap");
  if (select && wrap) wrap.hidden = select.value !== "custom";
}

function handleEstimate(event) {
  event.preventDefault();
  showError("formError", "");
  if (!form.reportValidity()) return;
  const button = byId("estimateButton");
  setBusy(button, true);
  requestJson("/api/estimate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payloadFromForm())
  }).then(function (data) {
    lastPayload = payloadFromForm();
    showEstimate(data);
    byId("estimateResults").scrollIntoView({ behavior: "smooth", block: "start" });
    showToast("Estimate ready from the current workload inputs.");
  }).catch(function (error) {
    lastPayload = null;
    showError("formError", error.message);
    showToast(error.message, "error");
  }).finally(function () { setBusy(button, false); });
}

function handleSave() {
  showError("formError", "");
  if (!form.reportValidity()) return;
  const button = byId("save");
  setBusy(button, true);
  const payload = payloadFromForm();
  requestJson("/api/scenarios", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  }).then(function (data) {
    lastPayload = payload;
    showEstimate(data.result);
    const notice = byId("saveLink");
    notice.replaceChildren();
    const message = document.createElement("span");
    message.textContent = "Scenario saved";
    const link = document.createElement("a");
    link.href = data.share_url;
    link.textContent = "Open share page";
    const id = document.createElement("code");
    id.textContent = data.id;
    notice.append(message, link, id);
    notice.hidden = false;
    showToast("Scenario saved to the configured database.");
    scenariosLoaded = false;
    loadScenarios();
  }).catch(function (error) {
    showError("formError", error.message);
    showToast(error.message, "error");
  }).finally(function () { setBusy(button, false); });
}

function initialize() {
  document.querySelectorAll("[data-view-link]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      if (location.pathname === "/" || location.pathname === "") {
        const name = link.dataset.viewLink;
        if (document.querySelector('.app-view[data-view="' + name + '"]')) {
          event.preventDefault();
          showView(name, true);
        }
      }
    });
  });
  document.querySelectorAll("[data-navigate]").forEach(function (button) {
    button.addEventListener("click", function () { showView(button.dataset.navigate, true); });
  });
  const hashView = location.hash.slice(1);
  if (hashView && document.querySelector('.app-view[data-view="' + hashView + '"]')) showView(hashView, false);

  const shell = document.querySelector(".app-shell");
  const savedSidebar = localStorage.getItem("cloudwise-sidebar-collapsed");
  if (savedSidebar === "true") shell.classList.add("sidebar-collapsed");
  byId("sidebarToggle").addEventListener("click", function () {
    if (window.matchMedia("(max-width: 760px)").matches) {
      const open = shell.classList.toggle("sidebar-open");
      byId("sidebarToggle").setAttribute("aria-expanded", String(open));
    } else {
      shell.classList.toggle("sidebar-collapsed");
      localStorage.setItem("cloudwise-sidebar-collapsed", String(shell.classList.contains("sidebar-collapsed")));
    }
  });
  byId("sidebarScrim").addEventListener("click", function () {
    shell.classList.remove("sidebar-open");
    byId("sidebarToggle").setAttribute("aria-expanded", "false");
  });
  const theme = localStorage.getItem("cloudwise-theme");
  if (theme === "dark") document.body.dataset.theme = "dark";
  byId("themeToggle").addEventListener("click", function () {
    const next = document.body.dataset.theme === "dark" ? "light" : "dark";
    document.body.dataset.theme = next;
    localStorage.setItem("cloudwise-theme", next);
    byId("themeToggle").setAttribute("aria-label", next === "dark" ? "Switch to light theme" : "Switch to dark theme");
  });
  byId("toastClose").addEventListener("click", function () { byId("toast").hidden = true; });
  if (form) {
    form.addEventListener("submit", handleEstimate);
    byId("save").addEventListener("click", handleSave);
    byId("template").addEventListener("change", setCustomCurveVisibility);
    setCustomCurveVisibility();
  }
  const refresh = byId("refreshScenarios");
  if (refresh) refresh.addEventListener("click", loadScenarios);
  document.querySelectorAll("[data-compare-run]").forEach(function (button) { button.addEventListener("click", compareSelected); });
  if (form) loadScenarios();
}

document.addEventListener("DOMContentLoaded", initialize);
