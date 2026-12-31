import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { AgentRun, Evaluation, ProposedChange, RunReport } from "./api";
import { ticks } from "./Comparison";
import { EvaluationPage } from "./EvaluationPage";
import { ReportPage } from "./ReportPage";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const quote = { id: "e1", chunk_id: "c1", page: 3, section: null, quote: "a rate of 0.25" };
const found: RunReport = {
  run_id: "r1",
  project_id: "j1",
  plan_id: "x",
  report: {
    name: "fastText on AG News",
    paper_id: "p1",
    paper_title: "Bag of Tricks",
    paper_source: null,
    verdict: "partially_reproduced",
    reasons: ["It is within the tolerance.", "The code never reads epochs."],
    metric: "test accuracy",
    unit: "percent",
    reported_value: 92.5,
    evidence: [{ ...quote, id: "e0", page: 4, quote: "fastText, h = 10 92.5" }],
    measured_value: 92.40789,
    difference: -0.09211,
    relative_difference: -0.09957,
    tolerance: 0.5,
    planned_tolerance: 0.5,
    settings: [
      { path: "training.epochs", label: "epochs", value: 5, provenance: "reported", rationale: null, evidence: [quote] },
      { path: "training.seed", label: "seed", value: 0, provenance: "assumed", rationale: "Any will do", evidence: [] },
    ],
    unread_settings: ["epochs"],
    choices: ["Weights start at zero."],
    limitations: ["One seed."],
    started_at: "2026-01-01T00:00:00Z",
    finished_at: "2026-01-01T00:03:00Z",
    model: "m",
    edited_files: ["model.py"],
    code_hash: "abc",
    data: null,
    limits: { cpus: 2, memory_mb: 1024, timeout_seconds: 600 },
    environment: { image: "sandbox" },
  },
  explanation: null,
  review: null,
  improved_by: null,
  other_runs: [
    { id: "r0", status: "completed", verdict: "not_reproduced", measured_value: 88, created_at: "2026-01-01T00:00:00Z" },
    { id: "r2", status: "failed", verdict: "inconclusive", measured_value: null, created_at: "2026-01-01T00:00:00Z" },
  ],
};
const routes = [
  { path: "/runs/:runId/report", element: <ReportPage /> },
  { path: "/evaluation", element: <EvaluationPage /> },
];
const section = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);

test("a report shows the verdict with its reasons, conditions and evidence", async () => {
  renderApp(routes, "/runs/r1/report", async () => Response.json(found));
  await screen.findByText("Partially reproduced");
  expect(screen.getByText("The code never reads epochs.")).toBeTruthy();

  const comparison = section("Comparison");
  expect(screen.getByText("92.5 percent")).toBeTruthy();
  expect(screen.getByText("92.408 percent")).toBeTruthy();
  expect(comparison.getByText(/−0.0921 percentage points, −0.10% of the paper's value/)).toBeTruthy();
  const page = comparison.getByRole("link", { name: "Open page 4 in a new tab" });
  expect(page.getAttribute("href")).toBe("/papers/p1?chunk=c1&page=4");
  fireEvent.focus(comparison.getByRole("button", { name: "This run: 92.408 percent" }));
  expect(comparison.getByRole("status").textContent).toContain("−0.0921 percentage points from the paper");
  expect(comparison.getAllByRole("button")).toHaveLength(2); // the failed run has no mark

  expect(section("Taken from the paper").getByText("The code never reads this.")).toBeTruthy();
  expect(section("Assumed, because it was not found in the paper").getByText("Any will do")).toBeTruthy();
  expect(section("Other runs for the same result").getByText("Failed")).toBeTruthy();
  expect(section("Record").getByText(/then changed by you: model.py/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Download Markdown" }).getAttribute("href")).toBe(
    "/api/runs/r1/report.md",
  );
});

const explanation: NonNullable<RunReport["explanation"]> = {
  model: "m",
  reasons: [{ text: "Seeds may matter.", facts: ["Assumed, seed: 0"], check: "Try five." }],
  removed: 1,
  change: null,
  refused: null,
  steps: [{ agent: "critic", tool: "conclude", why: null, input: {}, outcome: "1 possible reason" }],
};
const review: AgentRun = {
  id: "a1",
  goal: "fastText",
  status: "running",
  steps: [{ agent: "critic", tool: "read_code", why: "Compare it.", input: { file: "model.py" }, outcome: null }],
  result: null,
  error: null,
  created_at: "",
};
const change: ProposedChange = {
  content_hash: "hash-of-the-change",
  kind: "code",
  title: "Shuffle in each epoch",
  instruction: "Shuffle the rows before each epoch.",
  because: "The plan says so.",
  code: [{ file: "model.py", text: "for row in train:" }],
  facts: ["Step of the plan: Shuffle"],
  evidence: [{ chunk_id: "c1", page: 3, section: null, quote: "shuffled every epoch" }],
  setting: null,
  value: null,
  old_value: null,
};

test("the critic works on request, and its steps are shown", async () => {
  const sent: string[] = [];
  let reads = 0;
  renderApp(routes, "/runs/r1/report", async (input, init) => {
    if (init?.method === "POST") {
      sent.push(String(input));
      if (sent.length === 1) return Response.json({ detail: "Limit reached" }, { status: 503 });
      return Response.json({ ...found, review }, { status: 202 });
    }
    if (reads++ === 0) return Response.json(found);
    return Response.json({ ...found, explanation, review: { ...review, status: "done" } });
  });
  const button = await screen.findByRole("button", { name: "Ask the critic" });
  expect(sent).toEqual([]);
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toBe("Limit reached");
  fireEvent.click(button);
  await screen.findByText("Read the code");
  screen.getByText(": model.py");
  await screen.findByText("Seeds may matter.", undefined, { timeout: 3000 });
  expect(sent).toEqual(["/api/runs/r1/review", "/api/runs/r1/review"]);
  expect(screen.getByText("Assumed, seed: 0")).toBeTruthy();
  expect(screen.getByText(/Guesses by the critic \(m\), not findings.*Left out because they did not: 1/)).toBeTruthy();
  expect(screen.getByText("It found nothing that should be changed.")).toBeTruthy();
});

test("a proposed change needs approval, which names exactly that change", async () => {
  const sent: unknown[] = [];
  const router = renderApp(
    [...routes, { path: "/projects/:id", element: <p>New code</p> }],
    "/runs/r1/report",
    async (input, init) => {
      if (init?.method !== "POST") return Response.json({ ...found, explanation: { ...explanation, change } });
      sent.push([String(input), JSON.parse(String(init.body))]);
      return Response.json({ id: "j2" }, { status: 201 });
    },
  );
  await screen.findByText("Shuffle in each epoch");
  screen.getByText("for row in train:");
  screen.getByText(/shuffled every epoch/);
  screen.getByText("Step of the plan: Shuffle");
  expect(sent).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Approve this change" }));
  await screen.findByText("New code");
  expect(sent).toEqual([["/api/runs/r1/change", { content_hash: "hash-of-the-change" }]]);
  expect(router.state.location.pathname).toBe("/projects/j2");
});

test("a change of a setting shows both values, and an approved one leads to its code", async () => {
  const setting = { ...change, kind: "setting" as const, code: [], setting: "training.seed", old_value: "0", value: "7" };
  renderApp(routes, "/runs/r1/report", async () =>
    Response.json({ ...found, explanation: { ...explanation, change: setting }, improved_by: "j2" }),
  );
  const text = await screen.findByText(/Setting in the plan: seed/);
  expect(text.textContent).toBe("Setting in the plan: seed, from 0 to 7.");
  expect(screen.queryByRole("button", { name: "Approve this change" })).toBeNull();
  expect(screen.getByRole("link", { name: "Open the changed code" }).getAttribute("href")).toBe("/projects/j2");
});

test("a run without a result has nothing to compare or explain", async () => {
  const report = {
    ...found.report,
    verdict: "inconclusive" as const,
    measured_value: null,
    difference: null,
    relative_difference: null,
  };
  renderApp(routes, "/runs/r1/report", async () => Response.json({ ...found, report, other_runs: [] }));
  await screen.findByText("Inconclusive");
  expect(screen.getByText("Nothing")).toBeTruthy();
  expect(screen.queryByRole("figure")).toBeNull();
  expect(screen.queryByRole("button", { name: "Ask the critic" })).toBeNull();
});

test("the axis has round values", () => {
  expect(ticks(91.85, 93.15)).toEqual([92, 92.5, 93]);
  expect(ticks(0, 0.4)).toEqual([0, 0.1, 0.2, 0.3, 0.4]);
  expect(ticks(-30, 1000)).toEqual([0, 500, 1000]);
});

test("the evaluation page shows scores with their limits", async () => {
  const scores: Evaluation = {
    id: "planning",
    title: "Planning",
    question: "Are plans right?",
    headline: "4 of 4",
    label: "targets",
    date: "2026-12-29",
    complete: false,
    by_script: false,
    command: "python x.py",
    method: "Seven goals.",
    columns: ["Measure", "Score"],
    rows: [["Right target", "4/4"]],
    notes: ["LoRA was never scored."],
  };
  const stats = { agent: "supervisor", runs: 4, done: 3, failed: 1, steps: 2.5, refused: 0.1, seconds: 40, tokens: 2100 };
  const decisions = { plans_approved: 2, plans_rejected: 1, runs_approved: 3, changes_approved: 1 };
  renderApp(routes, "/evaluation", async (input) =>
    Response.json(
      input === "/api/agent-usage" ? { agents: [stats], decisions } : { sections: [scores] },
    ),
  );
  await screen.findByText("Incomplete");
  expect(screen.getByRole("cell", { name: "4/4" })).toBeTruthy();
  expect(screen.getByText("LoRA was never scored.")).toBeTruthy();
  expect(screen.getByText(/Copied by hand from:/)).toBeTruthy();
  await screen.findByRole("cell", { name: "3 of 4" });
  expect(screen.getByRole("cell", { name: "10%" })).toBeTruthy();
  expect(screen.getByText(/You approved 2 and rejected 1 plans/)).toBeTruthy();
});

test("a report says whether the comparison is fair, if it was checked", async () => {
  const conditions = [
    { name: "Metric", fit: "same" as const, paper: "accuracy", run: "accuracy", note: "The plan follows the paper." },
    { name: "Test examples", fit: "differs" as const, paper: "7600", run: "500", note: "Only a part was used." },
  ];
  const answer = async () => Response.json({ ...found, report: { ...found.report, conditions } });
  renderApp(routes, "/runs/r1/report", answer);
  await screen.findByText("Partially reproduced");
  const fair = section("Is the comparison fair?");
  expect(fair.getByText("Both: accuracy")).toBeTruthy();
  expect(fair.getByText("Different")).toBeTruthy();
  expect(fair.getByText("Paper: 7600")).toBeTruthy();
  cleanup();
  renderApp(routes, "/runs/r1/report", async () => Response.json(found)); // an older report
  await screen.findByText("Partially reproduced");
  expect(screen.queryByText("Is the comparison fair?")).toBeNull();
});
