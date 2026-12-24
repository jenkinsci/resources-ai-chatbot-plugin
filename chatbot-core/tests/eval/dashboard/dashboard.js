"use strict";

const byId = id => document.getElementById(id);
const run = JSON.parse(byId("run-data").textContent);
const names = Object.keys(run.metrics);
const search = byId("search");
const metric = byId("metric");
const statusFilter = byId("status");
const dialog = document.querySelector("dialog");
const content = byId("content");
const percentage = new Intl.NumberFormat("en", {style: "percent", maximumFractionDigits: 4});
const percent = value => value == null ? "—" : percentage.format(value);
const quantity = (n, label) => n + " " + label + (n === 1 ? "" : "s");
let visible = [];
let sortKey = "";
let descending = false;
let selected = 0;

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

function badge(row) {
  const state = outcome(row);
  const label = state === "Passed" || state === "Failed" ? row.score.toFixed(3) : state;
  const node = element("span", label, "badge " + state);
  node.title = row?.error || (Number.isFinite(row?.score) ? state + " · " + row.score : state);
  node.setAttribute("aria-label", node.title);
  return node;
}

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
  const left = a.metrics[sortKey];
  const right = b.metrics[sortKey];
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

function render() {
  const query = search.value.trim().toLowerCase();
  const shown = metric.value ? [metric.value] : names;
  visible = run.cases.filter(item =>
    (item.id + " " + (item.question || "")).toLowerCase().includes(query) &&
    (!statusFilter.value || shown.some(name => outcome(item.metrics[name]) === statusFilter.value))
  );
  if (sortKey) visible.sort(compare);
  byId("count").textContent = `${visible.length} / ${run.cases.length}`;
  byId("empty").hidden = visible.length > 0;
  byId("columns").replaceChildren(...["ID", "Question", ...shown].map(column));
  byId("rows").replaceChildren(...visible.map((item, index) => {
    const row = element("tr");
    const link = element("button", item.id, "link");
    link.setAttribute("aria-label", "Inspect " + item.id);
    const id = element("td");
    id.append(link);
    row.append(id, element("td", item.question || "Question unavailable"));
    for (const name of shown) {
      const cell = element("td");
      cell.append(badge(item.metrics[name]));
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
  const item = visible[index];
  byId("previous").disabled = !index;
  byId("next").disabled = index === visible.length - 1;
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
  const answers = element("div", null, "answers");
  for (const [title, value] of [["Generated answer", item.answer], ["Expected answer", item.expected]]) {
    const block = element("section");
    const text = value === "" ? "Empty answer" : value ?? "Unavailable";
    block.append(element("h4", title), element("p", text));
    answers.append(block);
  }
  content.append(answers, element("h4", "Retrieved context (" + item.context.length + ")"));
  if (!item.context.length) content.append(element("p", "No context available"));
  item.context.forEach((text, i) => {
    const passage = element("details");
    passage.append(element("summary", "Passage " + (i + 1)), element("p", text));
    content.append(passage);
  });
  showDialog(`${item.id}  ·  ${index + 1} of ${visible.length}`, true);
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
byId("reset").onclick = () => {
  search.value = metric.value = statusFilter.value = "";
  selectMetric();
};
search.oninput = statusFilter.onchange = render;
metric.onchange = selectMetric;
overview();
render();
