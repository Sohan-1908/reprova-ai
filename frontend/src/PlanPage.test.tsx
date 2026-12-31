import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { ExperimentSpec, Plan, Sourced } from "./api";
import { PlanPage } from "./PlanPage";
import { Reproduce } from "./Reproduce";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const reported = (value: Sourced["value"]): Sourced => ({
  provenance: "reported",
  value,
  evidence_ids: ["e1"],
  rationale: null,
});
const unknown: Sourced = {
  provenance: "unknown",
  value: null,
  evidence_ids: [],
  rationale: null,
};
const spec: ExperimentSpec = {
  paper_id: "p",
  name: "ours on AG",
  objective: "Reproduce it",
  dataset: {
    name: reported("AG"),
    version: reported("v1"),
    split: reported("standard"),
    preprocessing: reported(["lowercase", "split"]),
  },
  architecture: reported("linear"),
  implementation_steps: ["Load the data", "Train"],
  training: {
    optimizer: reported("SGD"),
    learning_rate: reported(0.25),
    batch_size: unknown,
    epochs: reported(5),
    seed: reported(1),
    other: { "hidden units": reported("10") },
  },
  target: {
    metric: "test accuracy",
    unit: "percent",
    higher_is_better: true,
    reported_value: 92.5,
    evidence_ids: ["e1"],
    protocol: reported("held-out test set"),
    tolerance: 1,
  },
  limits: { cpus: 2, memory_mb: 1024, timeout_seconds: 600 },
  risks: ["Data may differ"],
};
const plan: Plan = {
  id: "x",
  paper_id: "p",
  goal: "accuracy on AG",
  status: "review",
  error: null,
  created_at: "",
  model: "m",
  results: [
    {
      id: "r1",
      method: "ours",
      dataset: "AG",
      metric: "test accuracy",
      unit: "percent",
      value: 92.5,
      table_column: "AG",
      evidence_ids: ["e1"],
      chosen: false,
    },
  ],
  evidence: [{ id: "e1", chunk_id: "c1", page: 3, section: "3", quote: "ours | 92.5" }],
  draft: spec,
  spec,
  content_hash: "h1",
  suggestions: { "training.batch_size": { value: 32, rationale: "A common size." } },
  mentions: {},
  steps: [],
  blockers: ["Decide training.batch_size: it was not found in the paper."],
  approvals: [],
};

/** Shows a plan. `answer` replies to each change; by default an edit is stored. */
function open(initial: Partial<Plan>, answer?: () => Response) {
  let current = { ...plan, ...initial };
  const sent: { url: string; method: string; body: any }[] = [];
  renderApp([{ path: "/plans/:planId", element: <PlanPage /> }], "/plans/x", async (input, init) => {
    if (init?.method) {
      const body = init.body ? JSON.parse(String(init.body)) : null;
      sent.push({ url: String(input), method: init.method, body });
      if (answer) return answer();
      if (init.method === "PATCH")
        current = { ...current, spec: body.spec, content_hash: "h2", blockers: [] };
    }
    return Response.json(current);
  });
  return sent;
}

test("an unknown setting has no value until a suggestion is accepted", async () => {
  const scrollTo = vi.fn();
  vi.stubGlobal("scrollTo", scrollTo);
  const sent = open({});
  await screen.findByText(/From the paper: 11 · Assumptions: 0 · Not found: 1/);
  expect(screen.getByText("Not found")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Approve plan" })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("button", { name: "Use the suggestion for Batch size" }));

  await screen.findByText(/Assumptions: 1 · Not found: 0/);
  expect(sent[0]!.body.content_hash).toBe("h1");
  expect(sent[0]!.body.spec.training.batch_size).toEqual({
    provenance: "assumed",
    value: 32,
    evidence_ids: [],
    rationale: "A common size.",
  });
  // Approval names the plan that is on the screen now.
  fireEvent.click(screen.getByRole("button", { name: "Approve plan" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]).toEqual({
    url: "/api/plans/x/approve",
    method: "POST",
    body: { content_hash: "h2" },
  });
  // The next step appears at the top, far from the button.
  await waitFor(() => expect(scrollTo).toHaveBeenCalledWith({ top: 0 }));
});

test("a changed paper value becomes an assumption with a reason, and can be put back", async () => {
  const sent = open({ blockers: [] });
  fireEvent.click(await screen.findByRole("button", { name: "Change Learning rate" }));
  expect(screen.getByRole("button", { name: "Approve plan" })).toHaveProperty("disabled", true);
  const value = screen.getByLabelText("Learning rate: value");
  const save = screen.getByRole("button", { name: "Save as assumption" });

  fireEvent.change(value, { target: { value: "fast" } });
  fireEvent.click(save);
  screen.getByText(/Enter a number/);
  fireEvent.change(value, { target: { value: "1e-2" } });
  fireEvent.click(save);
  screen.getByText("Say why you chose this value.");
  expect(sent).toHaveLength(0);
  fireEvent.change(screen.getByLabelText("Learning rate: reason"), {
    target: { value: "Diverged" },
  });
  fireEvent.click(save);

  fireEvent.click(await screen.findByRole("button", { name: "Use the paper’s value: 0.25" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[0]!.body.spec.training.learning_rate).toEqual({
    provenance: "assumed",
    value: 0.01,
    evidence_ids: [],
    rationale: "Diverged",
  });
  expect(sent[1]!.body.spec.training.learning_rate).toEqual(spec.training.learning_rate);
});

test("the tolerance shows which results count as reproduced", async () => {
  const sent = open({ spec: { ...spec, target: { ...spec.target, tolerance: null } } });
  await screen.findByText(/You decide this now/);
  fireEvent.change(screen.getByLabelText("Tolerance (percent)"), { target: { value: "0.7" } });
  const target = screen.getByRole("heading", { name: "Target result" }).parentElement!;
  fireEvent.submit(target.querySelector("form")!);
  await screen.findByText("A run counts as reproduced from 91.8 to 93.2 percent.");
  expect(sent[0]!.body.spec.target.tolerance).toBe(0.7);
});

test("a refused change is explained and the plan is loaded again", async () => {
  open({ blockers: [] }, () =>
    Response.json({ detail: "The plan was changed somewhere else." }, { status: 409 }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Approve plan" }));
  await screen.findByText("The plan was changed somewhere else.");
});

test("choosing the target shows its quote and page", async () => {
  const sent = open({ status: "choosing", spec: null, draft: null });
  await screen.findByText("92.5 percent");
  screen.getByText("Table column: AG");
  const link = screen.getByRole("link", { name: "Open page 3 in a new tab" });
  expect(link.getAttribute("href")).toBe("/papers/p?chunk=c1&page=3");
  fireEvent.click(screen.getByRole("button", { name: /Reproduce 92.5/ }));
  await waitFor(() => expect(sent[0]!.body).toEqual({ result_id: "r1" }));
});

test("a failed plan can be tried again", async () => {
  const sent = open({ status: "failed", error: "The Groq usage limit is reached.", spec: null });
  await screen.findByText("The Groq usage limit is reached.");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(sent[0]!.url).toBe("/api/plans/x/retry"));
});

test("starting a plan opens it", async () => {
  const router = renderApp(
    [
      { path: "/", element: <Reproduce paperId="p" /> },
      { path: "/plans/:planId", element: <p>plan page</p> },
    ],
    "/",
    async (input, init) => {
      if (String(input).endsWith("/chat/settings"))
        return Response.json({ provider: "Groq", model: "m", ready: true });
      return init?.method ? Response.json(plan) : Response.json([plan]);
    },
  );
  await screen.findByText("Needs review");
  screen.getByText(/sent to Groq/);
  fireEvent.change(screen.getByLabelText("Which result do you want to reproduce?"), {
    target: { value: "accuracy on AG" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Find this result" }));
  await screen.findByText("plan page");
  expect(router.state.location.pathname).toBe("/plans/x");
});

test("shows where the paper gives other values", async () => {
  const mention = (values: number[], quote: string) => ({ values, quote, page: 19, chunk_id: "c9" });
  open({
    mentions: {
      "training.epochs": [mention([30, 5, 60], "# Epochs | 30 | 5 | 60"), mention([2], "for 2 epochs")],
      "training.batch_size": [mention([16], "a batch size of 16")],
    },
  });
  await screen.findByText(/The paper also gives 30, 60, 2\. Check which one belongs/);
  screen.getByText(/The paper mentions 16\. Check whether one belongs/);
  screen.getByText("“# Epochs | 30 | 5 | 60”");
  const link = screen.getAllByRole("link", { name: "Open page 19 in a new tab", hidden: true })[0]!;
  expect(link.getAttribute("href")).toBe("/papers/p?chunk=c9&page=19");
});
