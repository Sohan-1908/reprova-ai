import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Dashboard } from "./Dashboard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderWith(fetchMock: typeof fetch) {
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Dashboard />
    </QueryClientProvider>,
  );
}

test("creates a workspace and shows it in the list", async () => {
  const saved: object[] = [];
  renderWith(async (input, init) => {
    if (input === "/api/health") return Response.json({ status: "ok", pgvector: "1" });
    if (init?.method === "POST") {
      const workspace = { id: "1", created_at: "2026-01-01T00:00:00Z", ...JSON.parse(String(init.body)) };
      saved.push(workspace);
      return Response.json(workspace, { status: 201 });
    }
    return Response.json(saved);
  });

  await screen.findByText(/No workspaces yet/);
  await screen.findByText("System ready");
  fireEvent.change(screen.getByLabelText("Workspace name"), { target: { value: " Papers " } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  await screen.findByText("Papers");
  expect(saved).toMatchObject([{ name: "Papers" }]);
});

test("says so when the backend is down", async () => {
  renderWith(async () => new Response(null, { status: 503 }));
  await screen.findByText("API or database unavailable");
  await screen.findByText(/Could not load workspaces/);
});
