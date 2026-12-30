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
    if (input === "/api/runs") return Response.json([]);
    if (init?.method === "POST") {
      const workspace = {
        id: "1",
        created_at: "2026-01-01T00:00:00Z",
        paper_count: 1,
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
  expect(screen.getByText("1 paper")).toBeTruthy();
  expect(saved).toMatchObject([{ name: "Papers" }]);
});

test("recent runs show what came out of them", async () => {
  const recent = { paper_title: "Tricks", comparison: null, created_at: "2026-01-01T00:00:00Z" };
  const comparison = {
    metric: "accuracy",
    unit: "percent",
    reported_value: 92.5,
    measured_value: 92.40789,
    tolerance: 0.5,
  };
  renderApp(routes, "/", async (input) => {
    if (input === "/api/health") return Response.json({ status: "ok", pgvector: "1" });
    if (input !== "/api/runs") return Response.json([]);
    return Response.json([
      { ...recent, id: "1", name: "First", status: "running", verdict: null },
      { ...recent, id: "2", name: "Second", status: "completed", verdict: "partially_reproduced", comparison },
      { ...recent, id: "3", name: "Third", status: "timed_out", verdict: "inconclusive" },
    ]);
  });
  const link = async (name: string) =>
    (await screen.findByRole("link", { name })).getAttribute("href");
  expect(await link("First")).toBe("/runs/1");
  expect(await link("Second")).toBe("/runs/2/report");
  expect(screen.getByText("92.408 percent")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Read the latest report" }).getAttribute("href")).toBe(
    "/runs/2/report",
  );
  expect(screen.getByText("Running")).toBeTruthy();
  expect(screen.getByText("Partially reproduced")).toBeTruthy();
  expect(screen.getByText("Out of time")).toBeTruthy();
});

test("says so when the backend is down", async () => {
  renderApp(routes, "/", async () => new Response(null, { status: 503 }));
  await screen.findByText("API or database unavailable");
  await screen.findByText(/Could not load workspaces/);
});

test("the theme can be switched and is remembered", async () => {
  document.documentElement.dataset.theme = "light";
  renderApp(routes, "/", async () => Response.json([]));
  fireEvent.click(screen.getByRole("button", { name: "Dark theme" }));
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(localStorage.getItem("theme")).toBe("dark");
  fireEvent.click(screen.getByRole("button", { name: "Light theme" }));
  expect(localStorage.getItem("theme")).toBe("light");
});
