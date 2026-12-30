import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Paper } from "./api";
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
  created_at: "2026-01-01T00:00:00Z",
};

let papers: Paper[];
let calls: string[];

beforeEach(() => {
  papers = [];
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
