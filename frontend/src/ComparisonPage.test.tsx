import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { Comparison, ProfileEntry } from "./api";
import { ComparisonPage } from "./ComparisonPage";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const note = (aspect: ProfileEntry["aspect"], text: string): ProfileEntry => ({
  aspect,
  text,
  citations: [{ chunk_id: "k", page: 2, section: null, quote: `quote: ${text}` }],
});
const comparison: Comparison = {
  id: "c",
  workspace_id: "w",
  title: "One and Two",
  focus: "speed",
  status: "done",
  created_at: "2026-01-01T00:00:00Z",
  papers: [
    { id: "p1", title: "One", year: 2016, entries: [note("results", "It reaches 92.5%."), note("datasets", "AG News.")] },
    { id: "p2", title: "Two", year: null, entries: [note("results", "It reaches 28.4 BLEU.")] },
  ],
  points: [
    { kind: "differ", text: "They measure different things.", entries: [{ paper_id: "p1", entry: 0 }, { paper_id: "p2", entry: 0 }] },
  ],
  removed: 1,
  model: "m",
  work: null,
};
const routes = [{ path: "/comparisons/:comparisonId", element: <ComparisonPage /> }];

test("papers stand side by side, and points lead to the notes they rest on", async () => {
  renderApp(routes, "/comparisons/c", async () => Response.json(comparison));
  const row = (await screen.findByRole("rowheader", { name: "Data" })).closest("tr")!;
  within(row).getByText("AG News.");
  within(row).getByText("Not found");
  screen.getByText("“quote: It reaches 28.4 BLEU.”");
  const link = screen.getByRole("link", { name: "Paper 2, results" });
  expect(document.querySelector(link.getAttribute("href")!)?.textContent).toContain("28.4 BLEU");
  screen.getByText("Nothing that the notes show."); // what they share
  screen.getByText(/1 point was left out/);
});

test("while it is made, the steps are shown and nothing can be deleted", async () => {
  const step = { agent: "comparer", tool: "profile_paper", why: null, input: { paper: "One" }, outcome: null };
  const work = { id: "a", goal: "", steps: [step], result: null, error: null, created_at: "", status: "running" as const };
  renderApp(routes, "/comparisons/c", async () =>
    Response.json({ ...comparison, status: "running", papers: [], points: [], work }),
  );
  await screen.findByText("Have the analyst read");
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  expect(screen.queryByText("What they share")).toBeNull();
});
