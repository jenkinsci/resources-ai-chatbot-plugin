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
    Faithfulness: { evaluated_count: 2, pass_count: 1 },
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
      metrics: { Faithfulness: { error: "Timeout" }, Relevance: passed },
    },
    { id: "q-4", metrics: { Relevance: passed } },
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
