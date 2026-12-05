import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Brief } from "./api";
import { reply, routeFetch } from "./testing";

const brief: Brief = {
  ticker: "LEU",
  accession_number: "0001-26-000001",
  filing_date: "2026-02-20",
  generator: "extractive",
  disclaimer: "Research lead only, not investment advice.",
  data_notice: "Figures come from the 10-K filed 2026-02-20.",
  cached: false,
  input_tokens: 0,
  output_tokens: 0,
  sections: [
    {
      id: "key_risks",
      title: "Key risks",
      status: "supported",
      reason: null,
      gaps: [],
      dropped_claims: 0,
      items: [
        {
          text: "We depend on a single supplier.",
          citations: [
            { kind: "filing_chunk", label: "Item 1A Risk Factors, chunk 14", excerpt: "Our supplier is the sole source." },
          ],
        },
      ],
    },
    {
      id: "balance_sheet_health",
      title: "Balance-sheet health",
      status: "not_supported",
      reason: "No passage matched.",
      gaps: ["long_term_debt"],
      dropped_claims: 0,
      items: [],
    },
  ],
};


beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "#/brief";
});
afterEach(() => {
  vi.restoreAllMocks();
});

test("a brief shows each section with its citations and says what is not supported", async () => {
  routeFetch({ "POST /companies/LEU/brief": () => reply(brief) });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Ticker"), "leu");
  await user.click(screen.getByRole("button", { name: "Build brief" }));

  expect(await screen.findByText("We depend on a single supplier.")).toBeInTheDocument();
  expect(screen.getByText("Item 1A Risk Factors, chunk 14")).toBeInTheDocument();
  expect(screen.getByText("No passage matched.")).toBeInTheDocument();
  expect(screen.getByText(/long_term_debt/)).toBeInTheDocument();
  expect(window.location.hash).toBe("#/brief/LEU");
});

test("a brief that cannot be built shows the server's reason and offers nothing to fetch", async () => {
  routeFetch({
    "POST /companies/LEU/brief": () =>
      reply({ error: { message: "No 10-K is stored for LEU: build the valuation with AI analysis." } }, 404),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Ticker"), "LEU");
  await user.click(screen.getByRole("button", { name: "Build brief" }));

  expect(await screen.findByText(/No 10-K is stored for LEU/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Fetch the 10-K/ })).not.toBeInTheDocument();
});

test("a link to #/brief/LEU builds that brief at once", async () => {
  window.location.hash = "#/brief/LEU";
  routeFetch({ "POST /companies/LEU/brief": () => reply(brief) });
  render(<App />);

  expect(await screen.findByText("We depend on a single supplier.")).toBeInTheDocument();
});

test("the ticker list offers the companies that have a valuation, and a refusal is shown as is", async () => {
  window.location.hash = "#/brief";
  routeFetch({
    "GET /valuations": () =>
      reply([
        {
          ticker: "NVDA",
          company_name: "NVIDIA CORP",
          stored_at: "2026-12-05T08:00:00Z",
          as_of: "2026-12-05",
          ai: true,
          customized: false,
        },
      ]),
    "POST /companies/ZZZ/brief": () =>
      reply(
        { error: { message: "No valuation has been built for ZZZ yet. Build its valuation first." } },
        409,
      ),
  });
  const user = userEvent.setup();
  render(<App />);

  await waitFor(() =>
    expect(
      Array.from(document.querySelectorAll("#brief-tickers option")).map((o) => o.getAttribute("value")),
    ).toEqual(["NVDA"]),
  );
  await user.type(screen.getByLabelText("Ticker"), "zzz");
  await user.click(screen.getByRole("button", { name: "Build brief" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Build its valuation first.");
});
