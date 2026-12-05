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

const stored = (ticker: string) => ({
  ticker,
  company_name: `${ticker} Corp`,
  stored_at: "2026-12-05T08:00:00Z",
  as_of: "2026-12-05",
  ai: true,
  customized: false,
});

test("the suggested questions relate a stored company's 10-K to its valuation, and one fills the box", async () => {
  routeFetch({
    "GET /companies": () => reply([]),
    "GET /valuations": () => reply([stored("NVDA"), stored("GOOGL")]),
    "POST /agent/ask": () => reply({ error: { message: "ANTHROPIC_API_KEY is not set." } }, 503),
  });
  const user = userEvent.setup();
  render(<App />);

  const first = await screen.findByRole("button", {
    name: "What are the main risks in NVDA's 10-K, and does its valuation account for them?",
  });
  expect(
    screen.getByRole("button", { name: "Does GOOGL's 10-K support the growth rate its valuation assumes?" }),
  ).toBeInTheDocument();
  expect(screen.queryByText(/themes/i)).not.toBeInTheDocument(); // nothing from the old screener
  await user.click(first);
  expect(screen.getByLabelText("Question")).toHaveValue(
    "What are the main risks in NVDA's 10-K, and does its valuation account for them?",
  );
  await user.click(screen.getByRole("button", { name: "Ask" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("ANTHROPIC_API_KEY");
});

test("with no stored valuation there are no suggestions, and the page says why", async () => {
  routeFetch({ "GET /companies": () => reply([]), "GET /valuations": () => reply([]) });
  render(<App />);

  expect(await screen.findByText(/need a stored valuation/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /10-K/ })).not.toBeInTheDocument();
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
