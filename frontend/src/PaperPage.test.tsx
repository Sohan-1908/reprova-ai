import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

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

function open(path: string, status = "ready") {
  const routes = [{ path: "/papers/:paperId", element: <PaperPage /> }];
  return renderApp(routes, path, async (input) => {
    const url = String(input);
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
