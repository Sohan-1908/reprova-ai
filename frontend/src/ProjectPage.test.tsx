import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { Dataset, Project, Run } from "./api";
import { Code } from "./Code";
import { ProjectPage } from "./ProjectPage";
import { RunPage } from "./RunPage";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const dataset: Dataset = {
  id: "d1",
  name: "AG News",
  catalog_key: "ag_news",
  status: "ready",
  error: null,
  files: [{ name: "train.csv", size: 2_000_000, sha256: "s", rows: 120000 }],
};
const project: Project = {
  id: "j1",
  plan_id: "x",
  status: "review",
  error: null,
  outdated: false,
  created_at: "2026-01-01T00:00:00Z",
  name: "ours on AG",
  paper_id: "p1",
  model: "m",
  files: { "main.py": "main code", "data.py": "data code", "model.py": "model code" },
  editable: ["data.py", "model.py", "tests.py"],
  choices: ["Weights start at zero."],
  checklist: { steps: [], settings: [] },
  check: { passed: true, problem: null, log: "ok", estimated_seconds: 300 },
  repairs_left: 3,
  steps: [],
  change: null,
  content_hash: "hash-of-the-code",
  mentions_result: [],
  dataset,
  limits: { cpus: 2, memory_mb: 1024, timeout_seconds: 600 },
  max_limits: { cpus: 4, memory_mb: 4096, timeout_seconds: 3600 },
  runs: [],
};
const run: Run = {
  id: "r1",
  status: "completed",
  verdict: "not_reproduced",
  error: null,
  created_at: "2026-01-01T00:00:00Z",
  started_at: "2026-01-01T00:00:00Z",
  finished_at: "2026-01-01T00:03:00Z",
  name: "ours on AG",
  project_id: "j1",
  plan_id: "x",
  paper_id: "p1",
  cancel_requested: false,
  exit_code: 0,
  code_hash: "c",
  approved_hash: "hash-of-the-code",
  config: {},
  limits: project.limits,
  data: { id: "d1", name: "AG News", content_hash: "dh", files: dataset.files },
  environment: { image: "sandbox" },
  target: { metric: "test accuracy", unit: "percent", reported_value: 92.5 },
  metrics: [{ name: "test accuracy", value: 91.87654, unit: "percent", split: "test" }],
  artifacts: [{ name: "metrics.json", size: 90, sha256: "a" }],
  resumed: null,
  resume_hash: null,
};

type Answer = (init?: RequestInit) => unknown;

/** Answers "METHOD /path" from a table, and records the bodies that were sent. */
function open(path: string, answers: Record<string, Answer>) {
  const sent: [string, unknown][] = [];
  const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "")}`;
    if (typeof init?.body === "string") sent.push([key, JSON.parse(init.body)]);
    const answer = answers[key];
    if (!answer) return Response.json({ detail: `no answer for ${key}` }, { status: 500 });
    const body = answer(init);
    return body instanceof Response ? body : Response.json(body);
  });
  renderApp(
    [
      { path: "/projects/:projectId", element: <ProjectPage /> },
      { path: "/runs/:runId", element: <RunPage /> },
      { path: "/plans/:planId", element: <Code planId="x" approved /> },
    ],
    path,
    fetchMock as typeof fetch,
  );
  return { sent, fetchMock };
}

test("a run is approved with the hash of the code on screen and the chosen limits", async () => {
  const { sent } = open("/projects/j1", {
    "GET /projects/j1": () => project,
    "POST /projects/j1/runs": () => run,
    "GET /runs/r1": () => run,
    "GET /runs/r1/log?offset=0": () => ({ text: "", offset: 0 }),
  });
  await screen.findByText("model code");
  fireEvent.change(screen.getByLabelText(/Time \(minutes\)/), { target: { value: "2" } });
  expect(screen.getByText(/would probably be stopped/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/Time \(minutes\)/), { target: { value: "90" } });
  const approve = screen.getByRole<HTMLButtonElement>("button", { name: "Approve and run" });
  expect(approve.disabled).toBe(true); // more than this installation allows
  fireEvent.change(screen.getByLabelText(/Time \(minutes\)/), { target: { value: "20" } });
  fireEvent.click(approve);
  await screen.findByText("91.877 percent");
  expect(sent).toEqual([
    [
      "POST /projects/j1/runs",
      {
        content_hash: "hash-of-the-code",
        limits: { cpus: 2, memory_mb: 1024, timeout_seconds: 1200 },
      },
    ],
  ]);
});

test("only files written by the AI can be edited, and an open edit blocks the run", async () => {
  const { sent } = open("/projects/j1", {
    "GET /projects/j1": () => project,
    "PATCH /projects/j1": () => ({ ...project, status: "checking", check: null }),
  });
  await screen.findByText("model code");
  fireEvent.click(screen.getByRole("button", { name: "main.py" }));
  expect(screen.getByText("main code")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /^Edit/ })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: /data\.py/ }));
  fireEvent.click(screen.getByRole("button", { name: "Edit data.py" }));
  const approve = screen.getByRole<HTMLButtonElement>("button", { name: "Approve and run" });
  expect(approve.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("data.py"), { target: { value: "new code" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and check" }));
  await screen.findByText(/Running the tests/);
  expect(screen.queryByRole("button", { name: "Approve and run" })).toBeNull();
  expect(sent[0]).toEqual([
    "PATCH /projects/j1",
    { content_hash: "hash-of-the-code", files: { "data.py": "new code" } },
  ]);
});

test("code for a changed plan cannot be run", async () => {
  open("/projects/j1", { "GET /projects/j1": () => ({ ...project, outdated: true }) });
  await screen.findByText(/can no longer be run/);
  expect(screen.queryByRole("button", { name: "Approve and run" })).toBeNull();
});

test("a failed check shows its log and can be retried", async () => {
  let current: Project = {
    ...project,
    status: "failed",
    error: "The code did not pass its check.",
    check: { passed: false, problem: "p", log: "NameError: spam", estimated_seconds: null },
  };
  open("/projects/j1", {
    "GET /projects/j1": () => current,
    "POST /projects/j1/retry": () => (current = { ...current, status: "writing", error: null }),
  });
  await screen.findByText("NameError: spam");
  fireEvent.click(screen.getByRole("button", { name: "Let the AI try again" }));
  await screen.findByText("Writing");
});

test("code that contains the paper's number is flagged", async () => {
  open("/projects/j1", {
    "GET /projects/j1": () => ({ ...project, mentions_result: ["model.py"] }),
  });
  expect((await screen.findByRole("alert")).textContent).toContain("appears in model.py");
});

test("a finished run shows its verdict and leads to the report", async () => {
  open("/runs/r1", {
    "GET /runs/r1": () => run,
    "GET /runs/r1/log?offset=0": () => ({ text: "Epoch 1 done\n", offset: 13 }),
    "GET /runs/r1/log?offset=13": () => ({ text: "", offset: 13 }),
  });
  await screen.findByText("91.877 percent");
  expect(screen.getByText("The paper reports 92.5 percent.")).toBeTruthy();
  expect(screen.getByText("Not reproduced")).toBeTruthy();
  const steps = within(screen.getByRole("navigation", { name: "Steps" })).getAllByRole("link");
  expect(steps.map((step) => step.getAttribute("href"))).toEqual([
    "/papers/p1",
    "/plans/x",
    "/projects/j1",
    "/runs/r1/report",
  ]);
  expect(screen.getByRole("link", { name: "Read the report" }).getAttribute("href")).toBe(
    "/runs/r1/report",
  );
  await waitFor(() => expect(screen.getByLabelText("Log").textContent).toBe("Epoch 1 done\n"));
  expect(screen.getByText("3 minutes", { exact: false })).toBeTruthy();
  expect(screen.getByRole("link", { name: "metrics.json" }).getAttribute("href")).toBe(
    "/api/runs/r1/files/metrics.json",
  );
});

test("a running run can be stopped and its log is followed", async () => {
  let current: Run = { ...run, status: "running", finished_at: null, metrics: [], artifacts: [] };
  open("/runs/r1", {
    "GET /runs/r1": () => current,
    "GET /runs/r1/log?offset=0": () => ({ text: "one\n", offset: 4 }),
    "GET /runs/r1/log?offset=4": () => ({ text: "two\n", offset: 8 }),
    "GET /runs/r1/log?offset=8": () => ({ text: "", offset: 8 }),
    "POST /runs/r1/cancel": () => (current = { ...current, cancel_requested: true }),
  });
  await waitFor(() => expect(screen.getByLabelText("Log").textContent).toBe("one\ntwo\n"));
  fireEvent.click(screen.getByRole("button", { name: "Stop the run" }));
  const button = await screen.findByRole<HTMLButtonElement>("button", { name: "Stopping…" });
  expect(button.disabled).toBe(true);
});

test("data is only downloaded on request, and then used to write code", async () => {
  let datasets: Dataset[] = [];
  const { sent, fetchMock } = open("/plans/x", {
    "GET /chat/settings": () => ({ provider: "Groq", model: "m", ready: true }),
    "GET /plans/x/projects": () => [],
    "GET /datasets": () => datasets,
    "GET /datasets/catalog": () => [
      {
        key: "ag_news",
        name: "AG News",
        description: "News topics.",
        terms: "Non-commercial use.",
        source: "https://data.test",
        files: [{ name: "train.csv", size: 31_300_000 }],
      },
    ],
    "POST /datasets/catalog/ag_news": () => (datasets = [dataset])[0],
    "POST /plans/x/generate-project": () => project,
    "GET /projects/j1": () => project,
  });
  const download = await screen.findByRole("button", { name: "Download AG News (31.3 MB)" });
  expect(screen.getByText(/Non-commercial use/)).toBeTruthy();
  const write = screen.getByRole<HTMLButtonElement>("button", { name: "Write the code" });
  expect(write.disabled).toBe(true);
  expect(fetchMock.mock.calls.every(([, init]) => !init?.method)).toBe(true);

  fireEvent.click(download);
  await screen.findByText("train.csv: 120,000 rows");
  await waitFor(() => expect(write.disabled).toBe(false));
  fireEvent.click(write);
  await screen.findByText("model code");
  expect(sent).toEqual([["POST /plans/x/generate-project", { dataset_id: "d1" }]]);
});

test("changed code shows the change, the difference and the steps", async () => {
  const changed: Project = {
    ...project,
    steps: [{ agent: "coder", tool: "change_code", why: null, input: {}, outcome: "It shuffles now." }],
    change: {
      run_id: "r0",
      measured: 85,
      kind: "code",
      title: "Shuffle in each epoch",
      because: "The plan says so.",
      applied: true,
      diff: "--- model.py\n+++ model.py\n+shuffle(train)",
    },
  };
  renderApp([{ path: "/projects/:projectId", element: <ProjectPage /> }], "/projects/j1", async () =>
    Response.json(changed),
  );
  await screen.findByText("Shuffle in each epoch");
  screen.getByText("+shuffle(train)");
  expect(screen.getByRole("link", { name: "Report of the earlier run" }).getAttribute("href")).toBe("/runs/r0/report");
  screen.getByText("1 step by the coding agent");
  screen.getByText(/It shuffles now/);
});

test("the checklist leads from a step of the plan to its line in the code", async () => {
  const none = { value: null, assumed: false, places: [] };
  const problems = vi.spyOn(console, "error");
  // Browsers return a promise here, and React would take it for a clean-up function.
  vi.spyOn(Element.prototype, "scrollIntoView").mockReturnValue(Promise.resolve() as never);
  open("/projects/j1", {
    "GET /projects/j1": () => ({
      ...project,
      files: { "model.py": "import x\n\ndef train():\n    pass", "data.py": "data code" },
      checklist: {
        steps: [
          { ...none, text: "Train with SGD.", places: [{ file: "model.py", line: 3, name: "train" }] },
          { ...none, text: "Lowercase the text." },
        ],
        settings: [{ ...none, text: "epochs", value: 5, assumed: true, places: [{ file: "data.py", line: 1, name: null }] }],
      },
    }),
  });
  fireEvent.click(await screen.findByRole("button", { name: "data.py line 1" }));
  expect(screen.getByLabelText("data.py").querySelector("mark")!.textContent).toBe("data code");
  fireEvent.click(screen.getByRole("button", { name: "train, model.py line 3" }));
  const code = screen.getByLabelText("model.py");
  expect(code.querySelector("mark")!.textContent).toBe("def train():");
  expect(screen.getByText("No place in the code was found")).toBeTruthy();
  expect(screen.getByText(/assumed/)).toBeTruthy();
  cleanup();
  expect(problems).not.toHaveBeenCalled();
});

test("a run shows its reported values and what it used, also as numbers", async () => {
  const log = "epoch 1\n[progress] epoch=1 loss=0.5 lr=0.1\n[progress] epoch=2 lo";
  const rest = "ss=0.25 lr=nan\n[progress] <b>=1 x=2\n";
  open("/runs/r1", {
    "GET /runs/r1": () => run,
    "GET /runs/r1/log?offset=0": () => ({ text: log, offset: 60 }),
    "GET /runs/r1/log?offset=60": () => ({ text: rest, offset: 99 }), // cut in the middle of a line
    "GET /runs/r1/log?offset=99": () => ({ text: "", offset: 99 }),
    "GET /runs/r1/usage?after=0": () => [
      { seconds: 3, cpus: 1.5, memory_mb: 300 },
      { seconds: 6, cpus: 0.5, memory_mb: 200 },
    ],
    "GET /runs/r1/usage?after=2": () => [],
  });
  const loss = await screen.findByRole("group", { name: /loss Latest: 0.25/ });
  screen.getByRole("group", { name: /lr Latest: 0.1/ }); // not a number is left out
  fireEvent.keyDown(loss, { key: "ArrowLeft" });
  expect(within(loss).getByRole("status").textContent).toBe("0.5 at epoch 1");
  await screen.findByRole("group", { name: /CPUs Highest: 1.5 of 2/ });
  screen.getByRole("group", { name: /Memory in MB Highest: 300 of 1024/ });
  expect(screen.getAllByRole("table")).toHaveLength(4);
});

test("a stopped run is continued from the state on screen", async () => {
  const { sent } = open("/runs/r1", {
    "GET /runs/r1": () => ({ ...run, status: "timed_out", verdict: null, resume_hash: "hash-of-the-state" }),
    "POST /runs/r1/resume": () => ({ ...run, id: "r2" }),
    "GET /runs/r2": () => ({ ...run, id: "r2", resumed: { run_id: "r1", seconds: 600 } }),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Approve and continue" }));
  const earlier = await screen.findByRole("link", { name: "an earlier run" });
  expect(earlier.getAttribute("href")).toBe("/runs/r1");
  expect(earlier.closest("p")!.textContent).toContain("stopped after 10 minutes");
  expect(sent).toEqual([["POST /runs/r1/resume", { content_hash: "hash-of-the-state" }]]);
});
