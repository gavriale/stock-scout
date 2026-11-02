import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { AskResponse } from "./api";

const okResponse: AskResponse = {
  status: "ok",
  answer: "PL scores 66.1 and is active.",
  error: null,
  run_id: "abc123",
  model_calls: 2,
  input_tokens: 1200,
  output_tokens: 80,
  tool_calls: [
    { name: "get_score", args: { ticker: "PL" }, ok: true },
    { name: "ingest_10k", args: { ticker: "PL" }, ok: false },
  ],
};

function reply(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }));
}

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  vi.restoreAllMocks();
});

async function fill(user: ReturnType<typeof userEvent.setup>, key: string, question: string) {
  await user.type(screen.getByLabelText("API key"), key);
  await user.type(screen.getByLabelText("Your request"), question);
}

test("Ask stays disabled until there is a key and a long enough question", async () => {
  const user = userEvent.setup();
  render(<App />);
  const ask = screen.getByRole("button", { name: "Ask" });
  expect(ask).toBeDisabled();

  await user.type(screen.getByLabelText("API key"), "k");
  await user.type(screen.getByLabelText("Your request"), "hi");
  expect(ask).toBeDisabled(); // two characters: the backend would reject it

  await user.type(screen.getByLabelText("Your request"), "!");
  expect(ask).toBeEnabled();
});

test("shows the answer, the steps it took and the token usage", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(() => reply(okResponse));
  const user = userEvent.setup();
  render(<App />);

  await fill(user, "secret", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText("PL scores 66.1 and is active.")).toBeInTheDocument();
  expect(screen.getByText("get_score")).toBeInTheDocument();
  expect(screen.getByText("ingest_10k")).toBeInTheDocument();
  expect(screen.getByText("done")).toBeInTheDocument();
  expect(screen.getByText("failed")).toBeInTheDocument();
  expect(screen.getByText(/1,200 input and 80 output tokens/)).toBeInTheDocument();

  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/agent/ask");
  expect((init as RequestInit).headers).toMatchObject({ "X-API-Key": "secret" });
  expect(JSON.parse((init as RequestInit).body as string)).toEqual({ question: "Brief me on PL" });
});

test("says so when the model stopped at the step limit", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(() =>
    reply({ ...okResponse, status: "max_steps", error: "Stopped after 8 steps." }),
  );
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText("Stopped at the step limit")).toBeInTheDocument();
  expect(screen.getByText("Stopped after 8 steps.")).toBeInTheDocument();
});

test("a rejected key is reported plainly", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(() => reply({ detail: "nope" }, 401));
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "wrong", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("The server rejected the API key.");
});

test("a backend error shows its message", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(() =>
    reply({ error: { type: "LlmNotConfiguredError", message: "ANTHROPIC_API_KEY is not set." } }, 503),
  );
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("ANTHROPIC_API_KEY is not set.");
});

test("an unreachable server is reported, not left spinning", async () => {
  vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("network"));
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Could not reach the server");
  await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled());
});

test("the key is remembered for next time", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(() => reply(okResponse));
  const user = userEvent.setup();
  const { unmount } = render(<App />);
  await fill(user, "remember-me", "Brief me on PL");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  await screen.findByText("PL scores 66.1 and is active.");
  unmount();

  render(<App />);
  expect(screen.getByLabelText("API key")).toHaveValue("remember-me");
});

test("an example fills the request box", async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole("button", { name: "Brief me on PL" }));
  expect(screen.getByLabelText("Your request")).toHaveValue("Brief me on PL");
});
