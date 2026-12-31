import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Region } from "./api";
import PaperPage from "./PaperPage";
import { renderApp } from "./testing";

// The PDF engine needs a real browser. This stand-in shows what the page asks it to display.
vi.mock("./PdfViewer", () => ({
  PdfViewer: ({ page, highlights }: { page: number; highlights: Region[] }) => (
    <p>
      viewer page {page}, {highlights.length} highlights
    </p>
  ),
}));

beforeEach(() => {
  analyses = [{ profile: null, work: null }];
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const region = (page: number) => ({ page, x0: 0, y0: 0, x1: 1, y1: 1 });
const chunk = (id: string, text: string, pages: number[]) => ({
  id,
  section_id: "s",
  content_type: "paragraph",
  text,
  page_start: pages[0],
  page_end: pages.at(-1),
  regions: pages.map(region),
});
const paper = {
  id: "p",
  workspace_id: "w",
  status: "ready",
  title: "Title",
  authors: [],
  abstract: "About things.",
  page_count: 9,
  extraction_warnings: ["No title was found."],
};
const content = {
  sections: [{ id: "s", parent_id: null, heading: "4 Results", page_start: 6, page_end: 7 }],
  chunks: [chunk("c1", "First passage", [3]), chunk("c2", "Second passage", [7, 8])],
};

const entry = {
  aspect: "results",
  text: "It reaches 92.5%.",
  citations: [{ chunk_id: "c2", page: 8, section: null, quote: "ours | 92.5" }],
};
const noted = { entries: [entry], steps: [], model: "m", created_at: "2026-01-01T00:00:00Z" };
let analyses: object[];
let related: object[] = [];
let sent: [string, unknown][] = [];

function open(path: string, status = "ready") {
  const routes = [{ path: "/papers/:paperId", element: <PaperPage /> }];
  return renderApp(routes, path, async (input, init) => {
    const url = String(input);
    if (url.endsWith("/analysis"))
      return Response.json(init?.method ? {} : analyses.length > 1 ? analyses.shift() : analyses[0]);
    if (init?.body) sent.push([url, JSON.parse(String(init.body))]);
    if (url.endsWith("/related"))
      return Response.json(related.length > 1 ? related.shift() : related[0]);
    if (url.endsWith("/conversations")) return Response.json([]);
    if (url.endsWith("/chat/settings"))
      return Response.json({ provider: "Groq", model: "m", ready: true });
    return Response.json(url.endsWith("/content") ? content : { ...paper, status });
  });
}

test("choosing a passage opens its page and puts it in the address", async () => {
  const router = open("/papers/p");
  await screen.findByText("About things.");
  screen.getByText("No title was found.");
  fireEvent.click(screen.getByRole("tab", { name: "Extracted text" }));
  fireEvent.click(await screen.findByText("Second passage"));
  await screen.findByText("viewer page 7, 2 highlights");
  expect(router.state.location.search).toBe("?chunk=c2");
});

test("a link to a passage opens it directly", async () => {
  open("/papers/p?chunk=c1");
  await screen.findByText("viewer page 3, 1 highlights");
});

test("a link to a quote opens the page the quote is on", async () => {
  open("/papers/p?chunk=c2&page=8");
  await screen.findByText("viewer page 8, 2 highlights");
});

test("choosing a section opens its page and clears the passage", async () => {
  open("/papers/p?chunk=c1");
  await screen.findByText("viewer page 3, 1 highlights");
  const sections = within(screen.getByRole("navigation", { name: "Sections" }));
  fireEvent.click(sections.getByRole("button", { name: /4 Results/ }));
  await waitFor(() => screen.getByText("viewer page 6, 0 highlights"));
});

test("a paper that is not ready says so", async () => {
  open("/papers/p", "parsing");
  await screen.findByText(/still being processed/);
});

test("the analyst reads the paper when asked, and its quotes open their passage", async () => {
  const step = { agent: "analyst", tool: "take_notes", why: "The table has the results.", input: {}, outcome: null };
  const work = { id: "a", status: "running", steps: [step], error: null };
  analyses = [...analyses, { profile: null, work }, { profile: noted, work: { ...work, status: "done" } }];
  const router = open("/papers/p");
  fireEvent.click(await screen.findByRole("button", { name: "Analyse this paper" }));
  await screen.findByText("The table has the results.");
  await screen.findByText("It reaches 92.5%.", undefined, { timeout: 3000 });
  screen.getByText(/Nothing noted on: problem, what is new, method/);
  fireEvent.click(screen.getByText("“ours | 92.5”"));
  await screen.findByText("viewer page 8, 2 highlights");
  expect(router.state.location.search).toBe("?chunk=c2&page=8");
});

test("an analysis that stopped says why, and keeps the profile", async () => {
  analyses = [{ profile: noted, work: { id: "a", status: "failed", steps: [], error: "Limit reached" } }];
  open("/papers/p");
  await screen.findByText("Limit reached");
  screen.getByText("It reaches 92.5%.");
  screen.getByRole("button", { name: "Read it again" });
});

test("related papers are searched with the words on screen, and can be added", async () => {
  const item = {
    arxiv_id: "2001.00002",
    title: "A Near Paper",
    authors: ["A", "B", "C", "D"],
    abstract: "Close.",
    year: 2020,
    cited: true,
    paper_id: null,
  };
  const before = { words: "text classification", status: null, error: null, found: [] };
  const done = { ...before, words: "short text", status: "done" };
  sent = [];
  related = [
    before,
    { ...before, status: "working" },
    { ...done, found: [item] },
    { ...done, found: [{ ...item, paper_id: "q" }] },
  ];
  open("/papers/p?tab=related");
  const words = await screen.findByLabelText<HTMLInputElement>("Words to search for");
  expect(words.value).toBe("text classification");
  fireEvent.change(words, { target: { value: "short text" } });
  fireEvent.click(screen.getByRole("button", { name: "Search arXiv" }));
  await screen.findByRole("status");
  const add = await screen.findByRole("button", { name: /Add “A Near Paper”/ }, { timeout: 3000 });
  screen.getByText(/A, B, C and others · 2020 · Cited by this paper/);
  fireEvent.click(add);
  expect((await screen.findByRole("link", { name: "In your library" })).getAttribute("href")).toBe("/papers/q");
  expect(sent).toEqual([
    ["/api/papers/p/related", { words: "short text" }],
    ["/api/workspaces/w/papers/from-arxiv", { url: "2001.00002" }],
  ]);
});
