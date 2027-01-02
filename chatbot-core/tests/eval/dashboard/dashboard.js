"use strict";

const byId = id => document.getElementById(id);
const run = JSON.parse(byId("run-data").textContent);
const names = Object.keys(run.metrics);
const search = byId("search");
const metric = byId("metric");
const statusFilter = byId("status");
const changeFilter = byId("change");
const baselineFile = byId("baseline");
const dialog = document.querySelector("dialog");
const content = byId("content");
const percentage = new Intl.NumberFormat("en", {style: "percent", maximumFractionDigits: 4});
const percent = value => value == null ? "—" : percentage.format(value);
const quantity = (n, label) => n + " " + label + (n === 1 ? "" : "s");
let visible = [];
let sortKey = "";
let descending = false;
let selected = 0;
let comparison = null;
const currentRows = run.cases.map(current => ({id: current.id, current}));

// All strings from the run, including IDs and diagnostics, are untrusted.
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function outcome(row) {
  if (row?.error) return "Error";
  if (!Number.isFinite(row?.score)) return "Missing";
  return row.success ? "Passed" : "Failed";
}

// Read only the JSON block emitted by generate_dashboard.py. Never create a
// document from the selected HTML, even an off-screen one that could load URLs.
function readBaseline(text) {
  // Escape both tags so this script can itself be inlined in a future baseline.
  const marker = '\x3cscript type="application/json" id="run-data">';
  const start = text.indexOf(marker);
  const end = text.indexOf("\x3c/script>", start + marker.length);
  if (start < 0 || end < 0 || text.lastIndexOf(marker) !== start) {
    throw new Error("Select one extracted evaluation-dashboard.html file.");
  }
  let data;
  try {
    data = JSON.parse(text.slice(start + marker.length, end));
  } catch {
    throw new Error("The baseline contains invalid JSON.");
  }
  const record = value => value && typeof value === "object" && !Array.isArray(value);
  const optionalText = value => value == null || typeof value === "string";
  const numeric = value => value == null || Number.isFinite(value);
  if (!record(data?.metrics) || !Object.keys(data.metrics).length || !Array.isArray(data.cases) ||
      !Number.isFinite(data.threshold_score) || !Number.isFinite(data.minimum_metric_coverage) ||
      !optionalText(data.response_model) || !optionalText(data.judge_model)) {
    throw new Error("The baseline is missing valid evaluation data.");
  }
  for (const [name, stats] of Object.entries(data.metrics)) {
    if (!name.trim() || !record(stats) || !Number.isInteger(stats.evaluated_count) ||
        ![stats.average_score, stats.coverage, stats.pass_rate].every(numeric)) {
      throw new Error("Invalid baseline metric summary.");
    }
  }
  const ids = new Set();
  for (const item of data.cases) {
    if (typeof item?.id !== "string" || !item.id.trim()) throw new Error("Missing baseline case ID.");
    if (ids.has(item.id)) throw new Error("Duplicate baseline case ID: " + item.id);
    ids.add(item.id);
    if (!record(item.metrics) || ![item.question, item.answer, item.expected].every(optionalText) ||
        !Array.isArray(item.context) || !item.context.every(p => typeof p === "string")) {
      throw new Error("Invalid baseline case: " + item.id);
    }
    for (const result of Object.values(item.metrics)) {
      if (!record(result) || !numeric(result.score) || !numeric(result.threshold) ||
          !optionalText(result.error) || (result.score != null && typeof result.success !== "boolean")) {
        throw new Error("Invalid baseline score for " + item.id);
      }
    }
  }
  return data;
}

function compareMetric(row, name, baseline) {
  const {previous, current, changedReference, sameInputs} = row;
  const before = previous?.metrics[name];
  const after = current?.metrics[name];
  const tags = [];
  if (!previous || !current) return {tags: ["Unmatched case"]};
  if (changedReference) tags.push("Changed reference");
  const thresholdChanged = (before?.threshold ?? baseline.threshold_score) !==
    (after?.threshold ?? run.threshold_score);
  if (thresholdChanged) tags.push("Changed threshold");
  const states = [outcome(before), outcome(after)];
  for (const state of ["Error", "Missing"]) {
    if (states.includes(state)) tags.push(state);
  }
  if (tags.includes("Error") || tags.includes("Missing") || changedReference) return {tags};

  const delta = after.score - before.score;
  // A change to the pass criterion alone can flip a result.
  if (!thresholdChanged && before.success !== after.success) {
    tags.push(after.success ? "Recovered" : "Newly failing");
  }
  tags.push(delta === 0 ? "Unchanged score" : delta > 0 ? "Score increased" : "Score decreased");
  if (delta !== 0 && row.sameAnswer) {
    tags.push("Same answer, different score");
    if (sameInputs) tags.push("Same inputs, different score");
  }
  return {tags, delta};
}

function compareRuns(baseline) {
  const warnings = [];
  for (const [key, label] of [
    ["judge_model", "Judge model"], ["response_model", "Response model"],
    ["threshold_score", "Score threshold"], ["minimum_metric_coverage", "Minimum coverage"]
  ]) {
    if (baseline[key] !== run[key]) {
      warnings.push(label + " changed: " + (baseline[key] ?? "Unknown") + " → " + (run[key] ?? "Unknown"));
    }
  }
  const metrics = [...new Set([...names, ...Object.keys(baseline.metrics)])];
  if (metrics.some(name => !Object.hasOwn(run.metrics, name) || !Object.hasOwn(baseline.metrics, name))) {
    warnings.push("The runs use different metric sets.");
  }
  const unmatchedBaseline = new Map(baseline.cases.map(item => [item.id, item]));
  const rows = currentRows.map(({id, current}) => {
    const previous = unmatchedBaseline.get(id);
    unmatchedBaseline.delete(id);
    return {id, previous, current};
  });
  for (const [id, previous] of unmatchedBaseline) rows.push({id, previous});
  for (const row of rows) {
    const {previous, current} = row;
    if (previous && current) {
      row.changedReference = previous.question !== current.question || previous.expected !== current.expected;
      row.sameAnswer = current.answer != null && previous.answer === current.answer;
      row.sameInputs = row.sameAnswer && !row.changedReference &&
        current.question != null && current.expected != null &&
        previous.context.length === current.context.length &&
        previous.context.every((passage, i) => passage === current.context[i]);
    }
    row.changes = new Map(metrics.map(name => [name, compareMetric(row, name, baseline)]));
  }
  const unmatched = rows.filter(row => !row.previous || !row.current).length;
  if (unmatched) warnings.push(quantity(unmatched, "case") + " in only one run.");
  const changed = rows.filter(row => row.changedReference);
  if (changed.length) warnings.push("Question or expected answer changed for " +
    changed.map(row => row.id).join(", ") + ". These scores are shown without deltas.");
  return {baseline, metrics, rows, warnings};
}

function badge(row) {
  const state = outcome(row);
  const label = state === "Passed" || state === "Failed" ? row.score.toFixed(3) : state;
  const node = element("span", label, "badge " + state);
  node.title = row?.error || (Number.isFinite(row?.score) ? state + " · " + row.score : state);
  node.setAttribute("aria-label", node.title);
  return node;
}

function difference(value, unit = "") {
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  const magnitude = Math.abs(value);
  const text = magnitude && magnitude < 0.0001 ? magnitude.toExponential(1) : Number(magnitude.toFixed(4));
  return element("span", sign + text + unit, "delta " + (value > 0 ? "Passed" : value < 0 ? "Failed" : "Missing"));
}

function comparisonOverview(filename) {
  const {baseline, rows, metrics, warnings} = comparison;
  byId("source").textContent = filename + " · " + quantity(baseline.cases.length, "baseline case");
  const notices = byId("differences");
  notices.hidden = !warnings.length;
  notices.replaceChildren(...warnings.map(message => element("div", message)));
  byId("summary").replaceChildren(...metrics.map(name => {
    const card = element("article");
    card.append(element("h2", name));
    const prior = baseline.metrics[name];
    const now = run.metrics[name];
    for (const [key, label, rate] of [
      ["average_score", "Average"], ["pass_rate", "Pass rate", true],
      ["coverage", "Coverage", true], ["evaluated_count", "Evaluated"]
    ]) {
      const line = element("div", null, "stat-line");
      const format = n => rate ? percent(n) : n ?? "—";
      const before = prior?.[key], after = now?.[key];
      line.append(element("span", label), element("strong", format(before) + " → " + format(after)));
      if (before != null && after != null) {
        line.append(difference((after - before) * (rate ? 100 : 1), rate ? " pp" : ""));
      }
      card.append(line);
    }
    return card;
  }));
  const highlights = byId("highlights");
  highlights.replaceChildren();
  for (const tag of ["Newly failing", "Recovered", "Same answer, different score", "Same inputs, different score"]) {
    const count = rows.reduce((sum, row) =>
      sum + metrics.filter(name => row.changes.get(name).tags.includes(tag)).length, 0);
    const button = element("button", count + " " + tag.toLowerCase(), "outline");
    button.onclick = () => {
      resetFilters();
      changeFilter.value = tag;
      render();
    };
    highlights.append(button);
  }
}

function setBaseline(data, filename) {
  comparison = data ? compareRuns(data) : null;
  // Discard content from any previously inspected file, including the closed dialog.
  for (const id of ["source", "differences", "summary", "highlights", "dialog-title", "content", "import-error"]) {
    byId(id).replaceChildren();
  }
  byId("overview").hidden = !!comparison;
  byId("comparison").hidden = changeFilter.hidden = !comparison;
  byId("import-error").hidden = true;
  byId("load").textContent = comparison ? "Replace baseline" : "Compare runs";
  statusFilter.options[0].text = comparison ? "All current statuses" : "All statuses";
  metric.options.length = 1;
  for (const name of comparison?.metrics ?? names) metric.add(new Option(name, name));
  if (comparison) comparisonOverview(filename);
  resetFilters();
  render();
}

byId("load").onclick = () => baselineFile.click();
byId("remove").onclick = () => setBaseline(null);
baselineFile.onchange = async () => {
  const file = baselineFile.files[0];
  if (!file) return;
  baselineFile.value = "";
  byId("load").disabled = byId("remove").disabled = true;
  try {
    setBaseline(readBaseline(await file.text()), file.name);
  } catch (error) {
    byId("import-error").textContent = "Could not load baseline. " + error.message;
    byId("import-error").hidden = false;
  } finally {
    byId("load").disabled = byId("remove").disabled = false;
  }
};

function distribution(name) {
  const bins = Array(10).fill(0);
  for (const item of run.cases) {
    const row = item.metrics[name];
    if (Number.isFinite(row?.score) && !row.error) {
      bins[Math.max(0, Math.min(9, Math.floor(row.score * 10)))]++;
    }
  }
  const peak = Math.max(1, ...bins);
  const chart = element("div", null, "chart");
  chart.setAttribute("role", "img");
  const labels = bins.map((count, i) => {
    const bar = element("span");
    bar.style.height = (100 * count / peak) + "%";
    if (count) bar.className = "filled";
    bar.title = `${i / 10}–${(i + 1) / 10}: ${quantity(count, "score")}`;
    chart.append(bar);
    return bar.title;
  });
  chart.setAttribute("aria-label", "Score distribution, " + labels.join(", "));
  const figure = element("div", null, "distribution");
  const scale = element("small");
  scale.append(element("span", "0"), element("span", "Score distribution"), element("span", "1"));
  figure.append(chart, scale);
  return figure;
}

function overview() {
  const failed = run.errors.length > 0;
  byId("gate").textContent = failed ? "Quality gate failed" : "Quality gate passed";
  byId("gate").className = failed ? "Failed" : "Passed";
  for (const text of [
    quantity(run.question_count, "question"), quantity(run.shard_count, "shard"),
    "Score threshold " + run.threshold_score, "Minimum coverage " + percent(run.minimum_metric_coverage)
  ]) byId("metadata").append(element("span", text));

  const notices = byId("notices");
  const messages = [...run.issues, ...run.errors, ...run.warnings];
  if (messages.length) {
    notices.hidden = false;
    notices.open = run.issues.length > 0;
    const details = [[run.issues, "data issue"], [run.errors, "error"], [run.warnings, "warning"]]
      .filter(([items]) => items.length)
      .map(([items, label]) => quantity(items.length, label));
    notices.querySelector("summary").textContent = "Run diagnostics · " + details.join(", ");
    for (const message of messages) notices.append(element("p", message));
  }

  for (const name of names) {
    metric.add(new Option(name, name));
    const stats = run.metrics[name];
    const card = element("article");
    const values = element("div", null, "values");
    const average = element("div");
    average.append(element("strong", stats.average_score ?? "—"), element("small", "Average score"));
    values.append(average, distribution(name));
    const counts = element("div", null, "counts");
    const errors = run.cases.filter(item => outcome(item.metrics[name]) === "Error").length;
    const missing = run.cases.filter(item => outcome(item.metrics[name]) === "Missing").length;
    for (const [label, count] of [
      ["Passed", stats.pass_count], ["Failed", stats.evaluated_count - stats.pass_count],
      ["Missing", missing], ["Error", errors]
    ]) {
      const text = label === "Error" ? quantity(count, "error") : count + " " + label.toLowerCase();
      const chip = element("button", text, label);
      chip.setAttribute("aria-label", `Show ${name}: ${label} (${count})`);
      chip.onclick = () => {
        metric.value = name;
        statusFilter.value = label;
        selectMetric();
      };
      counts.append(chip);
    }
    const footer = element("div", null, "stats");
    footer.append(
      element("span", "Pass rate " + percent(stats.pass_rate)),
      element("span", "Coverage " + percent(stats.coverage))
    );
    card.append(element("h2", name), values, counts, footer);
    byId("overview").append(card);
  }
}

function compare(a, b) {
  const direction = descending ? -1 : 1;
  if (sortKey === "ID") return direction * a.id.localeCompare(b.id, "en", {numeric: true});
  const left = a.current?.metrics[sortKey];
  const right = b.current?.metrics[sortKey];
  // Keep unscored rows after all numeric scores in either direction.
  const rank = {Passed: 0, Failed: 0, Missing: 1, Error: 2};
  const first = rank[outcome(left)];
  const second = rank[outcome(right)];
  return first || second ? first - second : direction * (left.score - right.score);
}

function column(label) {
  const header = element("th");
  if (label === "Question") {
    header.textContent = label;
    return header;
  }
  const active = sortKey === label;
  const button = element("button", label);
  const arrow = element("span", !active ? "↕" : descending ? "↓" : "↑");
  arrow.setAttribute("aria-hidden", "true");
  button.append(arrow);
  if (active) header.setAttribute("aria-sort", descending ? "descending" : "ascending");
  button.onclick = () => {
    const index = header.cellIndex;
    descending = active && !descending;
    sortKey = label;
    render();
    byId("columns").children[index].querySelector("button").focus();
  };
  header.append(button);
  return header;
}

function comparisonScore(item, name) {
  const block = element("div", null, "pair");
  const {tags, delta} = item.changes.get(name);
  const score = record => record ? badge(record.metrics[name]) : element("small", "No case");
  block.append(score(item.previous), element("span", "→"), score(item.current));
  const detail = element("div", null, "change-detail");
  if (delta) detail.append(difference(delta));
  for (const [tag, label] of [
    ["Newly failing", "Newly failing"], ["Recovered", "Recovered"],
    ["Changed reference", "Changed reference"], ["Changed threshold", "Changed threshold"],
    ["Same inputs, different score", "Same inputs"], ["Same answer, different score", "Same answer"]
  ]) {
    if (!tags.includes(tag)) continue;
    detail.append(element("small", label));
    if (label === "Same inputs") break;
  }
  const result = element("div");
  result.append(block);
  if (detail.childElementCount) result.append(detail);
  return result;
}

function render() {
  const query = search.value.trim().toLowerCase();
  const shown = metric.value ? [metric.value] : comparison?.metrics ?? names;
  const rows = comparison?.rows ?? currentRows;
  visible = rows.filter(item => {
    const text = [item.id, item.current?.question, item.previous?.question].join(" ");
    return text.toLowerCase().includes(query) && shown.some(name =>
      (!statusFilter.value || (item.current && outcome(item.current.metrics[name]) === statusFilter.value)) &&
      (!changeFilter.value || item.changes.get(name).tags.includes(changeFilter.value))
    );
  });
  if (sortKey) visible.sort(compare);
  byId("count").textContent = `${visible.length} / ${rows.length}`;
  byId("empty").hidden = visible.length > 0;
  byId("columns").replaceChildren(...["ID", "Question", ...shown].map(column));
  byId("rows").replaceChildren(...visible.map((item, index) => {
    const row = element("tr");
    const link = element("button", item.id, "link");
    link.setAttribute("aria-label", "Inspect " + item.id);
    const id = element("td");
    id.append(link);
    if (comparison && (!item.previous || !item.current)) {
      id.append(element("small", item.previous ? "Baseline only" : "Current only"));
    }
    row.append(id, element("td", item.current?.question || item.previous?.question || "Question unavailable"));
    for (const name of shown) {
      const cell = element("td");
      cell.append(comparison ? comparisonScore(item, name) : badge(item.current.metrics[name]));
      row.append(cell);
    }
    row.onclick = () => inspect(index);
    return row;
  }));
}

function selectMetric() {
  sortKey = metric.value;
  descending = false;
  render();
}

function showDialog(title, isCase) {
  byId("dialog-title").textContent = title;
  byId("previous").hidden = byId("next").hidden = !isCase;
  if (!dialog.open) dialog.showModal();
  content.scrollTop = 0;
}

function inspect(index) {
  selected = index;
  const row = visible[index];
  byId("previous").disabled = !index;
  byId("next").disabled = index === visible.length - 1;
  if (comparison) inspectComparison(row);
  else inspectCurrent(row.current);
  showDialog(`${row.id}  ·  ${index + 1} of ${visible.length}`, true);
}

function inspectComparison(row) {
  const scores = element("div", null, "scores paired-scores");
  for (const name of comparison.metrics) {
    const block = element("section");
    block.append(element("h4", name), comparisonScore(row, name));
    scores.append(block);
  }
  const sides = element("div", null, "answers comparison-answers");
  for (const [title, item] of [["Baseline", row.previous], ["Current", row.current]]) {
    const side = element("section");
    side.append(element("h3", title));
    sides.append(side);
    if (!item) {
      side.append(element("p", "Case absent from this run"));
      continue;
    }
    side.append(element("h4", "Question"), element("p", item.question || "Question unavailable"));
    for (const name of comparison.metrics) {
      const error = item.metrics[name]?.error;
      if (error) side.append(element("p", name + " · " + error, "diagnostic"));
    }
    appendAnswers(side, item);
  }
  content.replaceChildren(scores, sides);
}

function inspectCurrent(item) {
  content.replaceChildren(element("h3", item.question || "Question unavailable"));
  const scores = element("div", null, "scores");
  for (const name of names) {
    const row = item.metrics[name];
    const block = element("div", name);
    block.append(badge(row));
    scores.append(block);
  }
  content.append(scores);
  for (const name of names) {
    const error = item.metrics[name]?.error;
    if (error) content.append(element("p", name + " · " + error, "diagnostic"));
  }
  appendAnswers(content, item);
}

function appendAnswers(parent, item) {
  const answers = element("div", null, comparison ? "stack" : "answers");
  for (const [title, value] of [["Generated answer", item.answer], ["Expected answer", item.expected]]) {
    const block = element("section");
    const text = value === "" ? "Empty answer" : value ?? "Unavailable";
    block.append(element("h4", title), element("p", text));
    answers.append(block);
  }
  parent.append(answers, element("h4", "Retrieved context (" + item.context.length + ")"));
  if (!item.context.length) parent.append(element("p", "No context available"));
  item.context.forEach((text, i) => {
    const passage = element("details");
    passage.append(element("summary", "Passage " + (i + 1)), element("p", text));
    parent.append(passage);
  });
}

byId("details").onclick = () => {
  content.replaceChildren(
    element("h4", "Response model"), element("p", run.response_model || "Unknown"),
    element("h4", "Judge model"), element("p", run.judge_model || "Unknown")
  );
  for (const name of names) {
    const stats = run.metrics[name];
    content.append(element("h4", name), element("p",
      `${stats.evaluated_count} evaluated · Min ${stats.minimum_score ?? "—"} · Max ${stats.maximum_score ?? "—"}`));
  }
  showDialog("Run details", false);
};
byId("previous").onclick = () => inspect(selected - 1);
byId("next").onclick = () => inspect(selected + 1);
byId("close").onclick = () => dialog.close();
function resetFilters() {
  search.value = metric.value = statusFilter.value = changeFilter.value = "";
  sortKey = "";
  descending = false;
}
byId("reset").onclick = () => {
  resetFilters();
  render();
};
search.oninput = statusFilter.onchange = changeFilter.onchange = render;
metric.onchange = selectMetric;
overview();
render();
