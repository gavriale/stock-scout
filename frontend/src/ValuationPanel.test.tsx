import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { ReportBlock, ValuationReport } from "./api";
import { reply, routeFetch } from "./testing";

const block = (over: Partial<ReportBlock>): ReportBlock => ({
  id: "4",
  title: "Step 4: DCF",
  what_we_do: "Discount 10 years of expected cash flow.",
  why: "A dollar in 10 years is worth less than a dollar today.",
  formula: "PV_t = FCF_t / (1 + r)^t",
  substitution: ["At 11%: 100 / 1.11^10 = $35.22."],
  results: {},
  transition: "Compare the value with the price.",
  headline: "$49.81 per share",
  what_it_means: null,
  pitfall: null,
  tables: [
    {
      title: "Sensitivity 1: g1 × r",
      header: ["g1 \\ r", "10%", "11%"],
      rows: [["12%", "52.94", "**49.81**"]],
      note: null,
    },
  ],
  bullets: ["The terminal value is 59.0% of the operating value."],
  ...over,
});

const report: ValuationReport = {
  ticker: "TSLA",
  company_name: "Tesla",
  as_of: "2026-12-03",
  opening: {
    bottom_line: "At $400.00, Tesla is worth $1,581.1 billion in the market.",
    flow: "data → history → assumptions → DCF",
    about: null,
    disclaimer: "This report is a learning exercise, not investment advice.",
    disclosure: null,
  },
  steps: [
    {
      id: "2",
      title: "Step 2: History (what the business has proven)",
      blocks: [
        block({ id: "2.1", title: "Free cash flow (FCF)", headline: "FCF 2025 = 6.220", tables: [], bullets: [] }),
        block({ id: "2.2", title: "FCF minus SBC", headline: null, tables: [], bullets: [] }),
      ],
      tables: [],
      bullets: [],
      paragraph: null,
      transition: "This is where judgment enters.",
    },
    {
      id: "4",
      title: "Step 4: DCF",
      blocks: [block({})],
      tables: [],
      bullets: [],
      paragraph: null,
      transition: "Compare the value with the price.",
    },
  ],
  glossary: [["FCF", "Free cash flow: OCF − CapEx."]],
  sources: ["SEC EDGAR XBRL company facts (data.sec.gov)."],
  notes: [],
  stages_built: ["1-2", "3-6", "7-11"],
};

const noCompanies = () => reply([]);

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "#/valuation";
});
afterEach(() => {
  vi.restoreAllMocks();
});

async function build(user: ReturnType<typeof userEvent.setup>, ticker: string) {
  await user.type(screen.getByLabelText("Ticker"), ticker);
  await user.click(screen.getByRole("button", { name: "Build report" }));
}

test("builds a report and shows each step with its result and tables", async () => {
  const fetchMock = routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  const user = userEvent.setup();
  render(<App />);

  await build(user, "tsla");

  expect(await screen.findByRole("heading", { name: "TSLA — Valuation Report" })).toBeInTheDocument();
  expect(screen.getByText(/Tesla is worth \$1,581.1 billion/)).toBeInTheDocument();
  const dcf = screen.getByRole("region", { name: "Step 4: DCF" });
  expect(within(dcf).getByText("$49.81 per share")).toBeInTheDocument();
  expect(within(dcf).getByText("At 11%: 100 / 1.11^10 = $35.22.")).toBeInTheDocument();
  expect(within(dcf).getByText("49.81").tagName).toBe("B"); // **bold** in a cell
  expect(within(dcf).getByText("PV_t = FCF_t / (1 + r)^t").tagName).toBe("CODE");
  expect(screen.getByRole("heading", { name: "Glossary" })).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(
    "/companies/TSLA/valuation?mode=full",
    expect.objectContaining({ method: "POST" }),
  );
});

test("step 2 shows its items as sub-headings, a single-block step does not", async () => {
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  const user = userEvent.setup();
  render(<App />);

  await build(user, "TSLA");

  expect(await screen.findByRole("heading", { name: "2.1 Free cash flow (FCF)" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "4 Step 4: DCF" })).not.toBeInTheDocument();
  expect(screen.getByText("FCF 2025 = 6.220")).toBeInTheDocument();
});

test("the short version asks the server for it and shows no why text", async () => {
  const short: ValuationReport = {
    ...report,
    steps: report.steps.map((s) => ({ ...s, blocks: s.blocks.map((b) => ({ ...b, why: "" })) })),
  };
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=short": () => reply(short),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.selectOptions(screen.getByLabelText("Version"), "short");
  await build(user, "TSLA");

  expect(await screen.findByText("$49.81 per share")).toBeInTheDocument();
  expect(screen.queryByText("Why:")).not.toBeInTheDocument();
});

test("price and overrides are sent in the request body", async () => {
  const fetchMock = routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.click(screen.getByText("Price and assumption overrides (optional)"));
  await user.type(screen.getByLabelText("Price"), "400");
  await user.click(screen.getByLabelText("Overrides"));
  await user.paste('{"A2": {"value": 0.12, "reason": "Cut because margins eroded a lot."}}');
  await build(user, "TSLA");

  await screen.findByRole("heading", { name: "TSLA — Valuation Report" });
  const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/valuation"));
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({
    price: 400,
    overrides: { A2: { value: 0.12, reason: "Cut because margins eroded a lot." } },
  });
});

test("invalid overrides are reported without asking the server", async () => {
  const fetchMock = routeFetch({ "GET /companies": noCompanies });
  const user = userEvent.setup();
  render(<App />);

  await user.click(screen.getByText("Price and assumption overrides (optional)"));
  await user.click(screen.getByLabelText("Overrides"));
  await user.paste("not json");
  await build(user, "TSLA");

  expect(await screen.findByRole("alert")).toHaveTextContent("must be a JSON object");
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/valuation"))).toBe(false);
});

test("a rejected assumption shows the server's own message", async () => {
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () =>
      reply({ error: { type: "AssumptionRejectedError", message: "A2 = 0.4 is outside [-0.1, 0.15]: give a written reason." } }, 422),
  });
  const user = userEvent.setup();
  render(<App />);

  await build(user, "TSLA");

  expect(await screen.findByRole("alert")).toHaveTextContent("give a written reason");
});

test("a link to #/valuation/TSLA builds the report at once", async () => {
  window.location.hash = "#/valuation/TSLA";
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  render(<App />);

  expect(await screen.findByRole("heading", { name: "TSLA — Valuation Report" })).toBeInTheDocument();
});

test("Download Markdown fetches the Markdown version and saves it", async () => {
  const createUrl = vi.fn(() => "blob:report");
  Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
    "POST /companies/TSLA/valuation?format=markdown&mode=full": () =>
      Promise.resolve(new Response("# TSLA — Valuation Report\n")),
  });
  const user = userEvent.setup();
  render(<App />);
  await build(user, "TSLA");

  await user.click(await screen.findByRole("button", { name: "Download Markdown" }));

  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(createUrl).toHaveBeenCalled();
});

test("the sidebar links to the valuation page", async () => {
  routeFetch({ "GET /companies": noCompanies });
  render(<App />);

  const link = screen.getByRole("link", { name: "Valuation" });
  expect(link).toHaveAttribute("href", "#/valuation");
  expect(link).toHaveAttribute("aria-current", "page");
});
