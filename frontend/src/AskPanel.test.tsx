import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { AskResult } from "./api";
import { reply, routeFetch } from "./testing";

const result: AskResult = {
  status: "ok",
  answer: "LEU and BWXT pass the Nuclear Energy screen.",
  error: null,
  run_id: "r1",
  model_calls: 3,
  input_tokens: 1200,
  output_tokens: 150,
  tool_calls: [
    { name: "screen_theme", args: { slug: "nuclear-energy" }, ok: true },
    { name: "ingest_10k", args: { ticker: "LEU" }, ok: false },
  ],
};

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "#/ask";
});
afterEach(() => {
  vi.restoreAllMocks();
});

test("the answer comes with the tools the agent called and their outcome", async () => {
  const fetchMock = routeFetch({
    "GET /companies": () => reply([]),
    "POST /agent/ask": () => reply(result),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Question"), "Which Nuclear Energy names pass?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByText(/LEU and BWXT pass/)).toBeInTheDocument();
  const tools = screen.getByRole("region", { name: "Tools the agent called" });
  expect(tools).toHaveTextContent("screen_theme");
  expect(tools).toHaveTextContent('{"slug":"nuclear-energy"}');
  expect(tools).toHaveTextContent("ingest_10k");
  expect(tools).toHaveTextContent("failed");
  expect(screen.getByText(/3 model call\(s\)/)).toBeInTheDocument();
  const sent = fetchMock.mock.calls.find(([url]) => url === "/agent/ask");
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ question: "Which Nuclear Energy names pass?" });
});

test("an example question fills the box, and a server error is shown", async () => {
  routeFetch({
    "GET /companies": () => reply([]),
    "POST /agent/ask": () => reply({ error: { message: "ANTHROPIC_API_KEY is not set." } }, 503),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.click(screen.getByRole("button", { name: "Which themes can you screen?" }));
  expect(screen.getByLabelText("Question")).toHaveValue("Which themes can you screen?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("ANTHROPIC_API_KEY");
});

test("the model's Markdown is shown as bold text and a list, not as raw asterisks", async () => {
  const markdown = {
    ...result,
    answer: "**NVDA snapshot.** As of today.\n\n- **Bull case:** $173.59\n- **Bear case:** $40.87",
  };
  routeFetch({
    "GET /companies": () => reply([]),
    "POST /agent/ask": () => reply(markdown),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Question"), "What is the bull case for NVDA?");
  await user.click(screen.getByRole("button", { name: "Ask" }));

  const answer = await screen.findByRole("region", { name: "Answer" });
  expect(within(answer).getByText("NVDA snapshot.").tagName).toBe("STRONG");
  expect(within(answer).getAllByRole("listitem")).toHaveLength(2);
  expect(answer).not.toHaveTextContent("**");
});
