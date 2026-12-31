import { useQuery } from "@tanstack/react-query";
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { AccountGate, AccountPage } from "./Account";
import { getOverview, listWorkspaces } from "./api";
import { Layout } from "./Layout";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function Home() {
  const list = useQuery({ queryKey: ["workspaces"], queryFn: listWorkspaces, retry: false });
  return <p>Workspaces: {list.data?.map((w) => w.name).join(", ")}</p>;
}

const routes = [
  {
    element: (
      <AccountGate>
        <Layout />
      </AccountGate>
    ),
    children: [
      { path: "/", element: <Home /> },
      { path: "/account", element: <AccountPage /> },
    ],
  },
];

/** An API with these accounts, where `now.name` is signed in. */
function api(accounts: Record<string, string>, now: { name: string | null }) {
  const read = () => Response.json({ name: now.name, exists: Object.keys(accounts).length > 0 });
  const no = (status: number, detail: string) => Response.json({ detail }, { status });
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    const does = `${init?.method ?? "GET"} ${input}`;
    if (does === "GET /api/health") return Response.json({ status: "ok", pgvector: "1" });
    if (does === "GET /api/account") return read();
    if (does === "POST /api/account") {
      if (accounts[body.name]) return no(409, "This name is taken");
      now.name ??= body.name;
      accounts[body.name] = body.password;
      return read();
    }
    if (does === "POST /api/session") {
      if (accounts[body.name] !== body.password) return no(401, "The name or password is wrong");
      now.name = body.name;
      return read();
    }
    if (does === "DELETE /api/session") {
      now.name = null;
      return new Response(null, { status: 204 });
    }
    if (does === "PUT /api/account/password") {
      if (accounts[now.name!] !== body.old) return no(401, "The name or password is wrong");
      accounts[now.name!] = body.new;
      return new Response(null, { status: 204 });
    }
    if (!now.name) return no(401, "Sign in first");
    return Response.json([{ id: "1", name: `Papers of ${now.name}` }]);
  });
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

test("the first visit makes an account", async () => {
  const accounts = {};
  renderApp(routes, "/", api(accounts, { name: null }));
  await screen.findByRole("heading", { name: "Create your account" });
  type("Name", "ada");
  type("Password", "a long password");
  press("Create account");
  await screen.findByText("Workspaces: Papers of ada");
  expect(accounts).toEqual({ ada: "a long password" });
  expect(screen.getByRole("link", { name: "Account: ada" })).toBeTruthy();
});

test("signing in, and out again", async () => {
  const fetches = api({ ada: "ada's password", bob: "bob's password" }, { name: null });
  renderApp(routes, "/", fetches);
  await screen.findByRole("heading", { name: "Sign in" });
  expect(fetches.mock.calls.map(([url]) => url)).toEqual(["/api/account"]);
  type("Name", "ada");
  type("Password", "wrong");
  press("Sign in");
  expect((await screen.findByRole("alert")).textContent).toBe("The name or password is wrong");
  type("Password", "ada's password");
  press("Sign in");
  await screen.findByText("Workspaces: Papers of ada");

  fireEvent.click(screen.getByRole("link", { name: "Account: ada" }));
  press("Sign out");
  await screen.findByRole("heading", { name: "Sign in" });
});

test("what was loaded for one person is not shown to the next", async () => {
  const now = { name: "ada" as string | null };
  const accounts = { ada: "ada's password", bob: "bob's password" };
  renderApp(routes, "/", api(accounts, now));
  await screen.findByText("Workspaces: Papers of ada");
  now.name = null; // the session ends on the server
  await getOverview().catch(() => {});
  await screen.findByRole("heading", { name: "Sign in" });
  type("Name", "bob");
  type("Password", "bob's password");
  press("Sign in");
  await screen.findByText(/^Workspaces:/);
  expect(screen.queryByText(/ada/)).toBeNull();
  await screen.findByText("Workspaces: Papers of bob");
});

test("changing the password and adding someone", async () => {
  const accounts: Record<string, string> = { ada: "ada's password" };
  renderApp(routes, "/account", api(accounts, { name: "ada" }));
  await screen.findByText("Signed in as ada");
  type("Current password", "wrong");
  type("New password", "a better password");
  press("Change password");
  expect((await screen.findByRole("alert")).textContent).toBe("The name or password is wrong");
  type("Current password", "ada's password");
  press("Change password");
  await screen.findByText(/^Changed/);
  type("Their name", "bob");
  type("A first password", "bob's password");
  press("Add account");
  await screen.findByText(/^Added/);
  expect(accounts).toEqual({ ada: "a better password", bob: "bob's password" });
  expect(screen.getByText("Signed in as ada")).toBeTruthy();
});

test("says so when the API cannot be reached", async () => {
  const works = api({ ada: "x" }, { name: "ada" });
  let up = false;
  renderApp(routes, "/", (...call) => (up ? works(...call) : Promise.reject(new Error("down"))));
  await screen.findByText(/cannot be reached/);
  up = true;
  press("Try again");
  await waitFor(() => screen.getByText("Workspaces: Papers of ada"));
});
