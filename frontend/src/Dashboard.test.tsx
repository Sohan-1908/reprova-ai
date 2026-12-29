import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Dashboard } from "./Dashboard";
import { Layout } from "./Layout";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const routes = [{ element: <Layout />, children: [{ path: "/", element: <Dashboard /> }] }];

test("creates a workspace and links to it", async () => {
  const saved: object[] = [];
  renderApp(routes, "/", async (input, init) => {
    if (input === "/api/health") return Response.json({ status: "ok", pgvector: "1" });
    if (init?.method === "POST") {
      const workspace = {
        id: "1",
        created_at: "2026-01-01T00:00:00Z",
        ...JSON.parse(String(init.body)),
      };
      saved.push(workspace);
      return Response.json(workspace, { status: 201 });
    }
    return Response.json(saved);
  });

  await screen.findByText(/No workspaces yet/);
  await screen.findByText("System ready");
  fireEvent.change(screen.getByLabelText("Workspace name"), { target: { value: " Papers " } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  const link = await screen.findByRole("link", { name: "Papers" });
  expect(link.getAttribute("href")).toBe("/workspaces/1");
  expect(saved).toMatchObject([{ name: "Papers" }]);
});

test("says so when the backend is down", async () => {
  renderApp(routes, "/", async () => new Response(null, { status: 503 }));
  await screen.findByText("API or database unavailable");
  await screen.findByText(/Could not load workspaces/);
});
