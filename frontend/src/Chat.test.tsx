import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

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
};

function open(answer: () => Response, { ready = true, onOpen = vi.fn() } = {}) {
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
      const response = answer();
      asked = response.ok;
      return response;
    }
    return Response.json([exchange]);
  });
  return { posts, onOpen };
}

async function ask(text: string) {
  await screen.findByText(/sent to Groq/);
  fireEvent.change(screen.getByLabelText("Question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

test("an answer shows its quotes, and a quote opens its passage", async () => {
  const { posts, onOpen } = open(() => Response.json(exchange, { status: 201 }));
  await ask("Which rate?");
  await screen.findByText("It was 0.25.");
  fireEvent.click(screen.getByRole("button", { name: /Page 4 · 3 Setup.*a rate of 0.25/ }));
  expect(onOpen).toHaveBeenCalledWith("k1", 4);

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
  open(() => Response.json(none, { status: 201 }));
  await ask("Which rate?");
  await screen.findByText("No answer was found in the closest passages.");
  screen.getByText("No batch size is given.");
  screen.getByText(/1 statement was left out/);
});

test("a failure is shown and the question is kept", async () => {
  open(() => Response.json({ detail: "The Groq usage limit is reached." }, { status: 503 }));
  await ask("Which rate?");
  await screen.findByText("The Groq usage limit is reached.");
  expect(screen.getByLabelText("Question")).toHaveProperty("value", "Which rate?");
});

test("without a key it explains what to do", async () => {
  open(() => Response.json(exchange), { ready: false });
  await screen.findByText(/REPROVA_GROQ_API_KEY/);
  expect(screen.getByRole("button", { name: "Ask" })).toHaveProperty("disabled", true);
});
