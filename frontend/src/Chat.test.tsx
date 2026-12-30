import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { AgentRun, AgentStep, Exchange } from "./api";
import { Chat } from "./Chat";
import { renderApp } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const exchange = {
  id: "e1",
  conversation_id: "c1",
  question: "Which rate?",
  search_query: "Which rate?",
  statements: [
    { text: "It was 0.25.", citations: [{ chunk_id: "k1", page: 4, section: "3 Setup", quote: "a rate of 0.25" }] },
  ],
  missing: null as string | null,
  removed: 0,
  passages: ["k1", "k2"],
  steps: [
    { agent: "research", tool: "answer", why: null, input: {}, outcome: "1 statement" },
  ] as AgentStep[],
};

const look: AgentStep = {
  agent: "research",
  tool: "search_paper",
  why: "The rate is in the setup.",
  input: { query: "learning rate" },
  outcome: "passages 1, 2",
};
const work: AgentRun = {
  id: "a1",
  goal: "Which rate?",
  status: "done",
  steps: [look],
  result: { conversation_id: "c1" },
  error: null,
  created_at: "",
};

interface Options {
  ready?: boolean;
  onOpen?: () => void;
  found?: Exchange;
  /** The agent's work each time the page asks for it; the last one is repeated. */
  works?: AgentRun[];
  waiting?: AgentRun[];
  refuse?: Response;
}

function open({ ready = true, onOpen = vi.fn(), found = exchange, works = [work], waiting = [], refuse }: Options = {}) {
  const posts: unknown[] = [];
  let asked = false;
  const routes = [{ path: "/", element: <Chat paperId="p" openChunk={null} onOpen={onOpen} /> }];
  renderApp(routes, "/", async (input, init) => {
    const url = String(input);
    if (url.endsWith("/chat/settings"))
      return Response.json({ provider: "Groq", model: "m", ready });
    if (url.endsWith("/conversations"))
      return Response.json(asked ? [{ id: "c1", title: "Which rate?", created_at: "" }] : []);
    if (init?.method === "POST") {
      posts.push(JSON.parse(String(init.body)));
      return refuse ?? Response.json({ ...work, status: "queued", steps: [], result: null }, { status: 202 });
    }
    if (url.endsWith("/questions")) return Response.json(waiting);
    if (url.includes("/agent-runs/")) {
      const next = works.length > 1 ? works.shift()! : works[0]!;
      asked = next.status === "done";
      return Response.json(next);
    }
    return Response.json([found]);
  });
  return { posts, onOpen };
}

async function ask(text: string) {
  await screen.findByText(/sent to Groq/);
  fireEvent.change(screen.getByLabelText("Question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

test("an answer shows its quotes, and a quote opens its passage", async () => {
  const onOpen = vi.fn();
  const { posts } = open({ onOpen });
  await ask("Which rate?");
  await screen.findByText("It was 0.25.");
  fireEvent.click(screen.getByRole("button", { name: /Page 4 · 3 Setup.*a rate of 0.25/ }));
  expect(onOpen).toHaveBeenCalledWith("k1", 4, undefined);

  // The next question continues the same conversation.
  await ask("And the batch size?");
  await waitFor(() => expect(posts).toHaveLength(2));
  expect(posts).toEqual([
    { question: "Which rate?", conversation_id: null },
    { question: "And the batch size?", conversation_id: "c1" },
  ]);
});

test("a question the paper does not answer says so", async () => {
  const none = { ...exchange, statements: [], missing: "No batch size is given.", removed: 1 };
  open({ found: none });
  await ask("Which rate?");
  await screen.findByText("The research agent found no answer in the paper.");
  screen.getByText("No batch size is given.");
  screen.getByText(/1 statement was left out/);
});

test("a failure is shown and the question is kept", async () => {
  const failed = { ...work, status: "failed" as const, result: null, error: "The Groq usage limit is reached." };
  open({ works: [failed] });
  await ask("Which rate?");
  await screen.findByText("The Groq usage limit is reached.", undefined, { timeout: 3000 });
  expect(screen.getByLabelText("Question")).toHaveProperty("value", "Which rate?");
  expect(screen.getByRole("button", { name: "Ask" })).toHaveProperty("disabled", false);
});

test("a refused question says why", async () => {
  open({ refuse: Response.json({ detail: "This paper is still being processed" }, { status: 409 }) });
  await ask("Which rate?");
  await screen.findByText("This paper is still being processed");
});

test("after a reload it shows the agent that is still working, then the answer", async () => {
  const running = { ...work, status: "running" as const, result: null, steps: [{ ...look, outcome: null }] };
  open({ waiting: [running], works: [running, work] });
  await screen.findByText("Search the paper");
  screen.getByText(": learning rate");
  screen.getByText("The rate is in the setup.");
  screen.getByText("Working…");
  await screen.findByText("It was 0.25.", undefined, { timeout: 3000 });
  screen.getByText("1 step by the research agent");
});

test("without a key it explains what to do", async () => {
  open({ ready: false });
  await screen.findByText(/REPROVA_GROQ_API_KEY/);
  expect(screen.getByRole("button", { name: "Ask" })).toHaveProperty("disabled", true);
});
