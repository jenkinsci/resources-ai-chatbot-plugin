import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, screen } from "@testing-library/react";

const dashboard = resolve(
  __dirname,
  "../../../chatbot-core/tests/eval/dashboard",
);
const template = readFileSync(resolve(dashboard, "index.html"), "utf8");
const passed = { score: 1, success: true };
const failed = { score: 0, success: false };
const run = {
  errors: [],
  warnings: [],
  issues: [],
  question_count: 4,
  shard_count: 1,
  threshold_score: 0.75,
  minimum_metric_coverage: 0.5,
  metrics: {
    Faithfulness: {
      evaluated_count: 2,
      pass_count: 1,
      average_score: 0.5,
      pass_rate: 0.5,
      coverage: 0.5,
    },
    Relevance: { evaluated_count: 4, pass_count: 3 },
  },
  cases: [
    {
      id: "q-1",
      question: "How do I install a plugin?",
      answer: "",
      expected: null,
      context: [],
      metrics: { Faithfulness: passed, Relevance: failed },
    },
    {
      id: "q-2",
      question: "How do I restart Jenkins?",
      answer: null,
      expected: "",
      context: [],
      metrics: { Faithfulness: failed, Relevance: passed },
    },
    {
      id: "q-3",
      question: "Third question",
      expected: "Third reference",
      answer: "Third answer",
      context: ["first", "second"],
      metrics: { Faithfulness: { error: "Timeout" }, Relevance: passed },
    },
    { id: "q-4", context: [], metrics: { Relevance: passed } },
  ],
};

beforeEach(() => {
  const page = new DOMParser().parseFromString(template, "text/html");
  document.body.replaceChildren(...Array.from(page.body.children));
  document.getElementById("run-data")!.textContent = JSON.stringify(run);
  // The standalone script binds its handlers and renders on load.
  jest.isolateModules(() => {
    jest.requireActual(resolve(dashboard, "dashboard.js"));
  });
});

function visibleIds() {
  return Array.from(
    document.querySelectorAll("#rows button"),
    (b) => b.textContent,
  );
}

test("search matches questions and IDs and reset restores all cases", () => {
  const search = screen.getByRole("searchbox");
  fireEvent.input(search, { target: { value: "  PLUGIN " } });
  expect(visibleIds()).toEqual(["q-1"]);
  fireEvent.input(search, { target: { value: "q-2" } });
  expect(visibleIds()).toEqual(["q-2"]);
  fireEvent.input(search, { target: { value: "unknown" } });
  expect(screen.getByText(/No matching cases/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Reset" }));
  expect(visibleIds()).toEqual(["q-1", "q-2", "q-3", "q-4"]);
});

test("metric and status filters distinguish zero, missing and errored scores", () => {
  const status = screen.getByLabelText("Filter by status");
  fireEvent.change(status, { target: { value: "Failed" } });
  expect(visibleIds()).toEqual(["q-1", "q-2"]);
  fireEvent.change(screen.getByLabelText("Filter by metric"), {
    target: { value: "Faithfulness" },
  });
  expect(visibleIds()).toEqual(["q-2"]);
  expect(screen.getByText("0.000")).toHaveClass("Failed");
  fireEvent.change(status, { target: { value: "Missing" } });
  expect(visibleIds()).toEqual(["q-4"]);
  fireEvent.change(status, { target: { value: "Error" } });
  expect(visibleIds()).toEqual(["q-3"]);
  fireEvent.click(
    screen.getByRole("button", { name: "Show Faithfulness: Passed (1)" }),
  );
  expect(visibleIds()).toEqual(["q-1"]);
});

test("sorting in either direction keeps missing results and errors last", () => {
  const sort = () =>
    fireEvent.click(screen.getByRole("button", { name: "Faithfulness" }));
  sort();
  expect(visibleIds()).toEqual(["q-2", "q-1", "q-4", "q-3"]);
  sort();
  expect(visibleIds()).toEqual(["q-1", "q-2", "q-4", "q-3"]);
});

test("the dialog distinguishes an empty answer from an unavailable one", () => {
  const dialog = document.querySelector("dialog")!;
  // jsdom does not implement showModal.
  dialog.showModal = () => {
    dialog.open = true;
  };
  const answers = () =>
    Array.from(dialog.querySelectorAll(".answers p"), (p) => p.textContent);

  fireEvent.click(screen.getByRole("button", { name: "Inspect q-1" }));
  expect(answers()).toEqual(["Empty answer", "Unavailable"]);
  fireEvent.click(screen.getByRole("button", { name: "Next case" }));
  expect(answers()).toEqual(["Unavailable", "Empty answer"]);
});

function selectFile(text: string) {
  // jsdom does not implement File.text().
  const file = { name: "earlier.html", text: async () => text };
  fireEvent.change(screen.getByLabelText("Previous evaluation dashboard"), {
    target: { files: [file] },
  });
}

function dashboardHtml(data: unknown) {
  return template.replace("{{DATA}}", () =>
    JSON.stringify(data).replace(/</g, "\\u003c"),
  );
}

async function compareWith(data: unknown) {
  selectFile(dashboardHtml(data));
  expect(await screen.findByText(/earlier.html/)).toBeVisible();
}

function filterChanges(value: string) {
  fireEvent.change(screen.getByLabelText("Filter by change"), {
    target: { value },
  });
  return visibleIds();
}

test("joins by ID and metric, uses the reported totals and restores the single run", async () => {
  const [first, second, third, fourth] = run.cases;
  await compareWith({
    ...run,
    metrics: {
      Faithfulness: {
        evaluated_count: 3,
        average_score: 0.625,
        pass_rate: 0.75,
        coverage: 0.75,
      },
      Relevance: run.metrics.Relevance,
    },
    cases: [
      fourth,
      third,
      { ...second, metrics: { Relevance: passed, Faithfulness: passed } },
      { ...first, metrics: { Relevance: failed, Faithfulness: failed } },
    ],
  });
  expect(screen.getByText("0.625 → 0.5")).toBeVisible();
  expect(screen.getAllByText("75% → 50%")).toHaveLength(2);
  expect(screen.getByText("Quality gate passed")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "1 newly failing" }));
  expect(visibleIds()).toEqual(["q-2"]);
  expect(filterChanges("Recovered")).toEqual(["q-1"]);
  expect(filterChanges("Score decreased")).toEqual(["q-2"]);
  expect(filterChanges("Error")).toEqual(["q-3"]);
  expect(filterChanges("Missing")).toEqual(["q-4"]);
  fireEvent.change(screen.getByLabelText("Filter by metric"), {
    target: { value: "Relevance" },
  });
  expect(filterChanges("Recovered")).toEqual([]);
  fireEvent.click(screen.getByText("Remove baseline"));
  expect(visibleIds()).toEqual(["q-1", "q-2", "q-3", "q-4"]);
  expect(screen.queryByText("0.625 → 0.5")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Filter by change")).not.toBeVisible();
});

test("keeps score changes visible when both pass or both fail, including identical answers", async () => {
  const [first, second, third, fourth] = run.cases;
  await compareWith({
    ...run,
    cases: [
      {
        ...first,
        metrics: {
          Faithfulness: passed,
          Relevance: { score: 0.2, success: false },
        },
      },
      second,
      {
        ...third,
        metrics: { ...third.metrics, Relevance: { score: 0.8, success: true } },
      },
      fourth,
    ],
  });
  expect(screen.getByText("0 newly failing")).toBeVisible();
  expect(screen.getByText("0 recovered")).toBeVisible();
  expect(filterChanges("Score decreased")).toEqual(["q-1"]);
  expect(filterChanges("Score increased")).toEqual(["q-3"]);
  expect(filterChanges("Same answer, different score")).toEqual(["q-1", "q-3"]);
  expect(filterChanges("Same inputs, different score")).toEqual(["q-3"]);
  const dialog = document.querySelector("dialog")!;
  dialog.showModal = () => {
    dialog.open = true;
  };
  fireEvent.click(screen.getByRole("button", { name: "Inspect q-3" }));
  expect(dialog).toHaveTextContent("Same inputs");
  expect(dialog).toHaveTextContent("0.800→1.000");
  expect(dialog).toHaveTextContent("Baseline");
  expect(dialog).toHaveTextContent("Current");
  expect(screen.getAllByText("Third answer")).toHaveLength(2);
  expect(screen.getAllByText("Third reference")).toHaveLength(2);
  expect(screen.getAllByText("Passage 2")).toHaveLength(2);
});

test("distinguishes a changed retrieval order from identical inputs", async () => {
  const third = run.cases[2];
  await compareWith({
    ...run,
    cases: [
      {
        ...third,
        context: ["second", "first"],
        metrics: { ...third.metrics, Relevance: failed },
      },
    ],
  });
  expect(filterChanges("Same answer, different score")).toEqual(["q-3"]);
  expect(filterChanges("Same inputs, different score")).toEqual([]);
});

test("an identical run has no changes, even with missing and errored metrics", async () => {
  await compareWith(run);
  expect(filterChanges("Unchanged score")).toEqual(
    run.cases.map((row) => row.id),
  );
  expect(filterChanges("Score decreased")).toEqual([]);
  expect(filterChanges("Score increased")).toEqual([]);
  expect(filterChanges("Same answer, different score")).toEqual([]);
  expect(filterChanges("Unmatched case")).toEqual([]);
});

test("keeps the last valid baseline if a replacement cannot be read", async () => {
  await compareWith(run);
  selectFile(template.replace("{{DATA}}", "bad JSON"));
  expect(await screen.findByText(/invalid JSON/)).toBeVisible();
  expect(screen.getByText("Replace baseline")).toBeEnabled();
  expect(filterChanges("Missing")).toEqual(["q-4"]);
});

test("warns about incompatible runs and keeps unmatched cases out of regression counts", async () => {
  const [first, second, third] = run.cases;
  await compareWith({
    ...run,
    judge_model: "previous judge",
    threshold_score: 0.9,
    cases: [
      { ...first, question: "Old question", metrics: { Faithfulness: failed } },
      { ...second, metrics: { Faithfulness: passed, Relevance: passed } },
      { ...third, expected: "Other reference" },
      { ...first, id: "old" },
    ],
  });
  expect(screen.getByText(/Judge model changed/)).toBeVisible();
  expect(screen.getByText(/Score threshold changed/)).toBeVisible();
  expect(filterChanges("Changed reference")).toEqual(["q-1", "q-3"]);
  expect(filterChanges("Unmatched case")).toEqual(["q-4", "old"]);
  expect(screen.getByText("Current only")).toBeVisible();
  expect(screen.getByText("Baseline only")).toBeVisible();
  expect(filterChanges("Newly failing")).toEqual([]);
  expect(filterChanges("Recovered")).toEqual([]);
});

test.each([
  ["<html></html>", /Select one extracted/],
  [
    dashboardHtml({ ...run, cases: [run.cases[0], run.cases[0]] }),
    /Duplicate baseline case ID/,
  ],
  [dashboardHtml({ ...run, cases: [{}] }), /Missing baseline case ID/],
  [
    dashboardHtml({ ...run, cases: [{ ...run.cases[0], context: "invalid" }] }),
    /Invalid baseline case/,
  ],
])(
  "rejects invalid imports and keeps the current dashboard usable (%#)",
  async (html, error) => {
    selectFile(html);
    expect(await screen.findByText(error)).toBeVisible();
    expect(visibleIds()).toHaveLength(4);
    expect(screen.getByText("Compare runs")).toBeEnabled();
  },
);

test("only reads the data block and shows untrusted baseline text literally", async () => {
  const question = '<img src="external" onerror="alert(1)">';
  selectFile(
    "<iframe src='external'></iframe>" +
      dashboardHtml({
        ...run,
        cases: [{ ...run.cases[0], id: "old", question }],
      }),
  );
  expect(await screen.findByText(question)).toBeVisible();
  expect(document.querySelector("iframe, img")).toBeNull();
});
