import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Goal, Paper } from "./api";
import { Library } from "./Library";
import { renderApp } from "./testing";

const base: Paper = {
  id: "p1",
  workspace_id: "w",
  source: "upload",
  source_url: null,
  file_name: "mine.pdf",
  status: "ready",
  error: null,
  title: "A Ready Paper",
  authors: ["A", "B", "C", "D"],
  abstract: null,
  year: 2016,
  page_count: 5,
  extraction_warnings: [],
  tags: [],
  created_at: "2026-01-01T00:00:00Z",
};

let papers: Paper[];
let goals: Goal[];
let calls: string[];

beforeEach(() => {
  papers = [];
  goals = [];
  calls = [];
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(answer?: (path: string, init?: RequestInit) => Response | undefined) {
  renderApp([{ path: "/workspaces/:workspaceId", element: <Library /> }], "/workspaces/w", async (
    input,
    init,
  ) => {
    const path = String(input);
    if (init?.method) calls.push(`${init.method} ${path}`);
    const custom = answer?.(path, init);
    if (custom) return custom;
    if (path === "/api/workspaces/w") return Response.json({ id: "w", name: "My space" });
    if (path.endsWith("/goals")) return Response.json(goals);
    if (path.endsWith("/comparisons")) return Response.json([]);
    return Response.json(papers);
  });
}

test("shows papers, and only links those that are ready", async () => {
  papers = [
    base,
    { ...base, id: "p2", title: null, status: "failed", error: "This PDF is password protected." },
  ];
  open();
  const link = await screen.findByRole("link", { name: "A Ready Paper" });
  expect(link.getAttribute("href")).toBe("/papers/p1");
  expect(screen.getAllByText("A, B, C and others · 2016 · 5 pages")).toHaveLength(2);
  screen.getByText("This PDF is password protected.");
  expect(screen.queryByRole("link", { name: "mine.pdf" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(calls).toEqual(["POST /api/papers/p2/retry"]));
});

test("uploads a file and says when it is already there", async () => {
  papers = [base];
  open((path, init) => {
    if (init?.method !== "POST") return undefined;
    expect(path).toBe("/api/workspaces/w/papers");
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
    return Response.json(base);
  });
  await screen.findByText("A Ready Paper");
  fireEvent.change(screen.getByLabelText("Upload PDF"), {
    target: { files: [new File(["%PDF-"], "mine.pdf")] },
  });
  await screen.findByText(/already in this workspace/);
});

test("shows the server's reason when a link is refused", async () => {
  open((_, init) =>
    init?.method === "POST"
      ? Response.json({ detail: "Enter an arXiv link or ID" }, { status: 422 })
      : undefined,
  );
  fireEvent.change(await screen.findByLabelText("arXiv link or ID"), { target: { value: "x" } });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  await screen.findByText("Enter an arXiv link or ID");
});

test("asks before deleting", async () => {
  papers = [base];
  const confirm = vi.fn(() => false);
  vi.stubGlobal("confirm", confirm);
  open((_, init) => (init?.method === "DELETE" ? new Response(null, { status: 204 }) : undefined));
  const button = await screen.findByRole("button", { name: "Delete A Ready Paper" });
  fireEvent.click(button);
  expect(calls).toEqual([]);
  confirm.mockReturnValue(true);
  fireEvent.click(button);
  await waitFor(() => expect(calls).toEqual(["DELETE /api/papers/p1"]));
});

test("a workspace can be renamed, and says what deleting it removes", async () => {
  papers = [base];
  const confirm = vi.fn(() => true);
  vi.stubGlobal("confirm", confirm);
  const sent: unknown[] = [];
  open((_, init) => {
    if (init?.method === "PATCH") {
      sent.push(JSON.parse(String(init.body)));
      return Response.json({ id: "w", name: "Text papers" });
    }
    return init?.method === "DELETE" ? new Response(null, { status: 204 }) : undefined;
  });
  await screen.findByRole("heading", { name: "My space" });
  fireEvent.click(screen.getByRole("button", { name: "Rename" }));
  fireEvent.change(screen.getByLabelText("New name"), { target: { value: " Text papers " } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByRole("heading", { name: "Text papers" });
  expect(sent).toEqual([{ name: "Text papers" }]);

  await screen.findByText("A Ready Paper");
  fireEvent.click(screen.getByRole("button", { name: "Delete workspace" }));
  await waitFor(() => expect(calls).toContain("DELETE /api/workspaces/w"));
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining("also deletes its paper"));
});

test("a goal shows the agents at work, and then what came of it", async () => {
  papers = [base];
  const step = { agent: "supervisor", tool: "ask_paper", why: "It is a question.", input: { paper: 1, question: "Which rate?" }, outcome: null };
  const search = { agent: "research", tool: "search_paper", why: null, input: { query: "learning rate" }, outcome: "passages 1, 2" };
  const goal: Goal = {
    id: "g1", goal: "Find the rate", status: "running", steps: [step, search], result: null, error: null,
    created_at: "2026-01-01T00:00:00Z", note: "", answers: [], plan: null, review: null, analysis: null, comparison: null, related: null,
  };
  const sent: unknown[] = [];
  open((path, init) => {
    if (path !== "/api/workspaces/w/goals" || init?.method !== "POST") return undefined;
    sent.push(JSON.parse(String(init.body)));
    goals = [goal];
    return Response.json(goal, { status: 202 });
  });
  fireEvent.change(await screen.findByLabelText("Your goal"), { target: { value: " Find the rate " } });
  fireEvent.click(screen.getByRole("button", { name: "Start" }));
  await screen.findByText("Search the paper");
  expect(sent).toEqual([{ goal: "Find the rate" }]);
  screen.getByText("It is a question.");
  screen.getByText("Research agent");
  screen.getByText("Deciding on the next step…");
  expect(screen.getByRole("button", { name: "Working…" })).toHaveProperty("disabled", true);

  goals = [
    {
      ...goal,
      status: "done",
      note: "Pick the number next.",
      steps: [{ ...step, outcome: "answered" }, search],
      answers: [
        {
          papers: [{ id: "p1", title: "A Ready Paper" }, { id: "p2", title: "Second" }],
          exchange: {
            id: "e", conversation_id: "c", question: "Which rate?", search_query: "rate", missing: null, removed: 0, passages: [], steps: [],
            statements: [{ text: "It was 0.25.", citations: [{ paper_id: "p2", chunk_id: "k", page: 4, section: null, quote: "0.25" }] }],
          },
        },
      ],
      plan: { id: "x", paper_title: "A Ready Paper", goal: "AG accuracy", status: "choosing" },
      review: { run_id: "r1", name: "ours on AG", status: "done", verdict: "not_reproduced" },
      analysis: { paper: { id: "p1", title: "A Ready Paper" }, status: "running" },
      comparison: { id: "c1", title: "One and Two", status: "failed" },
    },
  ];
  await screen.findByText("It was 0.25.", undefined, { timeout: 3000 });
  expect(screen.getByRole("link", { name: "Open the plan: AG accuracy" }).getAttribute("href")).toBe("/plans/x");
  screen.getByText("Next: pick the number to reproduce.");
  expect(screen.getByRole("link", { name: "Open the report: ours on AG" }).getAttribute("href")).toBe("/runs/r1/report");
  screen.getByText("Pick the number next.");
  screen.getByText("Second · Page 4"); // which of the papers the quote is from
  screen.getByText("The analyst is reading the paper.");
  expect(screen.getByRole("link", { name: "Open the comparison: One and Two" }).getAttribute("href")).toBe("/comparisons/c1");
  screen.getByText("It stopped before it was finished. Open it to see why.");
  screen.getByText("2 steps by the supervisor and the research agent");
});

test("papers can be narrowed down, tagged and searched inside", async () => {
  papers = [
    { ...base, tags: ["text"] },
    { ...base, id: "p2", title: "About Speed", authors: ["Zed"], abstract: "Faster heads." },
  ];
  const sent: unknown[] = [];
  open((path, init) => {
    if (init?.method === "PATCH") {
      sent.push(JSON.parse(String(init.body)));
      return Response.json(papers[1]);
    }
    if (path === "/api/workspaces/w/passages?q=heads")
      return Response.json([
        { paper_id: "p2", paper_title: "About Speed", chunk_id: "k", page: 3, section: "2 Method", text: "We use 8 heads." },
      ]);
    return undefined;
  });
  await screen.findByRole("link", { name: "About Speed" });
  const find = screen.getByLabelText("Find papers");
  fireEvent.click(screen.getByRole("button", { name: "text", pressed: false }));
  expect(screen.queryByRole("link", { name: "About Speed" })).toBeNull();
  fireEvent.change(find, { target: { value: "zed SPEED" } });
  expect(screen.queryByRole("link", { name: "A Ready Paper" })).toBeNull();
  fireEvent.change(find, { target: { value: "xyz" } });
  screen.getByText(/No paper has “xyz”/);

  fireEvent.change(find, { target: { value: "heads" } });
  fireEvent.click(screen.getByRole("button", { name: "Search inside the papers" }));
  await screen.findByText("We use 8 heads.");
  expect(screen.getByRole("link", { name: "About Speed, page 3 · 2 Method" }).getAttribute("href")).toBe("/papers/p2?chunk=k");

  fireEvent.click(screen.getByRole("button", { name: "Add a tag to About Speed" }));
  fireEvent.change(screen.getByLabelText("New tag"), { target: { value: " fast " } });
  fireEvent.submit(screen.getByLabelText("New tag"));
  await waitFor(() => expect(sent).toEqual([{ tags: ["fast"] }]));
});

test("ticked papers can be compared", async () => {
  papers = [base, { ...base, id: "p2", title: "Second" }, { ...base, id: "p3", title: "Third", status: "parsing" }];
  const sent: unknown[] = [];
  open((path, init) => {
    if (path !== "/api/workspaces/w/comparisons" || !init?.method) return undefined;
    sent.push(JSON.parse(String(init.body)));
    return Response.json({ detail: "Not now" }, { status: 503 });
  });
  fireEvent.click(await screen.findByLabelText("Choose A Ready Paper to compare"));
  const button = screen.getByRole("button", { name: "Compare" });
  expect(button).toHaveProperty("disabled", true);
  expect(screen.getByLabelText("Choose Third to compare")).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByLabelText("Choose Second to compare"));
  fireEvent.change(screen.getByLabelText("What to compare"), { target: { value: "speed" } });
  fireEvent.click(button);
  await screen.findByText("Not now");
  expect(sent).toEqual([{ paper_ids: ["p1", "p2"], focus: "speed" }]);
});
