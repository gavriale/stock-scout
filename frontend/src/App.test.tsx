import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { AskResponse } from "./api";
import { reply, routeFetch } from "./testing";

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

const noCompanies = () => reply([]);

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
  routeFetch({ "GET /companies": noCompanies });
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
  const fetchMock = routeFetch({
    "GET /companies": noCompanies,
    "POST /agent/ask": () => reply(okResponse),
  });
  const user = userEvent.setup();
  render(<App />);

  await fill(user, "secret", "Which Space names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText("PL scores 66.1 and is active.")).toBeInTheDocument();
  expect(screen.getByText("get_score")).toBeInTheDocument();
  expect(screen.getByText("ingest_10k")).toBeInTheDocument();
  expect(screen.getByText("done")).toBeInTheDocument();
  expect(screen.getByText("failed")).toBeInTheDocument();
  expect(screen.getByText(/1,200 input and 80 output tokens/)).toBeInTheDocument();

  const askCall = fetchMock.mock.calls.find(([url]) => url === "/agent/ask");
  expect((askCall?.[1] as RequestInit).headers).toMatchObject({ "X-API-Key": "secret" });
  expect(JSON.parse((askCall?.[1] as RequestInit).body as string)).toEqual({
    question: "Which Space names pass?",
  });
});

test("says so when the model stopped at the step limit", async () => {
  routeFetch({
    "GET /companies": noCompanies,
    "POST /agent/ask": () =>
      reply({ ...okResponse, status: "max_steps", error: "Stopped after 8 steps." }),
  });
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Which Space names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText("Stopped at the step limit")).toBeInTheDocument();
  expect(screen.getByText("Stopped after 8 steps.")).toBeInTheDocument();
});

test("a rejected key is reported plainly", async () => {
  routeFetch({
    "GET /companies": () => reply({ detail: "nope" }, 401),
    "POST /agent/ask": () => reply({ detail: "nope" }, 401),
  });
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "wrong", "Which Space names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("The server rejected the API key.");
});

test("a backend error shows its message", async () => {
  routeFetch({
    "GET /companies": noCompanies,
    "POST /agent/ask": () =>
      reply(
        { error: { type: "LlmNotConfiguredError", message: "ANTHROPIC_API_KEY is not set." } },
        503,
      ),
  });
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Which Space names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("ANTHROPIC_API_KEY is not set.");
});

test("an unreachable server is reported, not left spinning", async () => {
  vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("network"));
  const user = userEvent.setup();
  render(<App />);
  await fill(user, "k", "Which Space names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Could not reach the server");
  await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled());
});

test("the key is remembered for next time", async () => {
  routeFetch({ "GET /companies": noCompanies });
  const user = userEvent.setup();
  const { unmount } = render(<App />);
  await user.type(screen.getByLabelText("API key"), "remember-me");
  unmount();

  render(<App />);
  expect(screen.getByLabelText("API key")).toHaveValue("remember-me");
});

test("an example fills the request box", async () => {
  routeFetch({ "GET /companies": noCompanies });
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole("button", { name: "Which Space names pass the screen?" }));
  expect(screen.getByLabelText("Your request")).toHaveValue("Which Space names pass the screen?");
});
