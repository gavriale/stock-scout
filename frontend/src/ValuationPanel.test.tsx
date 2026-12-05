import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { ReportBlock, ValuationJob, ValuationReport } from "./api";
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
    bottom_line:
      "Under my assumptions the value is about $49.81 per share, against a price of $400.00 " +
      "(close, 2026-11-27): a margin of safety of −703%, below Graham's 25%–30% threshold. " +
      "This is not investment advice.",
    flow: "data → history → assumptions → DCF",
    about: "It sells cars and energy storage.",
    disclaimer: "This report is a learning exercise, not investment advice.",
    disclosure: null,
    author: null,
    screen: "**Step 0, quick screen: Stop.** Ceiling value under generous assumptions: $45.00.",
    special: null,
    unusual_event: null,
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


beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "#/valuation";
});
afterEach(() => {
  vi.restoreAllMocks();
});

type User = ReturnType<typeof userEvent.setup>;

/** Builds the report without the AI analysis (the checkbox is on by default, so it is cleared). */
async function build(user: User, ticker: string) {
  await user.click(screen.getByLabelText("AI analysis"));
  await user.type(screen.getByLabelText("Ticker"), ticker);
  await user.click(screen.getByRole("button", { name: "Build report" }));
}

const job = (over: Partial<ValuationJob>): ValuationJob => ({
  id: "job1",
  ticker: "TSLA",
  ai: true,
  status: "running",
  stage: "research",
  stages: [
    { id: "data", label: "Read SEC filings and the price", state: "done" },
    { id: "research", label: "Research agent: 10-K passages, web, computed numbers", state: "active" },
    { id: "assumptions", label: "Adjust the assumptions", state: "pending" },
    { id: "writer", label: "Write the text and check every number", state: "pending" },
  ],
  cost_usd: 0.0123,
  budget_usd: 2,
  searches: 1,
  calls: { research: 2 },
  elapsed_seconds: 12,
  error: null,
  reused: false,
  stored_at: null,
  report: null,
  ...over,
});

test("builds a report and shows each step with its result and tables", async () => {
  const fetchMock = routeFetch({
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  const user = userEvent.setup();
  render(<App />);

  await build(user, "tsla");

  expect(await screen.findByRole("heading", { name: "TSLA — Valuation Report" })).toBeInTheDocument();
  expect(screen.getByText(/Under my assumptions the value is about \$49.81 per share/)).toBeInTheDocument();
  expect(screen.getByText("Bottom line:").tagName).toBe("B");
  expect(screen.getByText("Step 0, quick screen: Stop.").tagName).toBe("B"); // the verdict in bold
  expect(screen.getByText("What the company does:")).toBeInTheDocument();
  expect(screen.queryByText("Disclosure:")).not.toBeInTheDocument(); // not on the list
  expect(screen.queryByText("Unusual event:")).not.toBeInTheDocument(); // none: the line is omitted
  expect(screen.queryByText(/market cap/i)).not.toBeInTheDocument();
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
  const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/companies/TSLA/valuation"));
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({
    price: 400,
    overrides: { A2: { value: 0.12, reason: "Cut because margins eroded a lot." } },
  });
});

test("invalid overrides are reported without asking the server", async () => {
  const fetchMock = routeFetch({});
  const user = userEvent.setup();
  render(<App />);

  await user.click(screen.getByText("Price and assumption overrides (optional)"));
  await user.click(screen.getByLabelText("Overrides"));
  await user.paste("not json");
  await build(user, "TSLA");

  expect(await screen.findByRole("alert")).toHaveTextContent("must be a JSON object");
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/companies/TSLA/valuation"))).toBe(false);
});

test("a rejected assumption shows the server's own message", async () => {
  routeFetch({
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
  routeFetch({});
  render(<App />);

  const link = screen.getByRole("link", { name: "Valuation" });
  expect(link).toHaveAttribute("href", "#/valuation");
  expect(link).toHaveAttribute("aria-current", "page");
});

test("the AI analysis is on by default and builds through a job that shows stage and cost", async () => {
  const fetchMock = routeFetch({
    "POST /valuation-jobs": () => reply(job({})),
    "GET /valuation-jobs/job1": () =>
      reply(
        job({
          status: "done",
          stage: "writer",
          cost_usd: 0.3456,
          stages: job({}).stages.map((s) => ({ ...s, state: "done" as const })),
          report,
        }),
      ),
  });
  const user = userEvent.setup();
  render(<App />);
  expect(screen.getByLabelText("AI analysis")).toBeChecked();

  await user.type(screen.getByLabelText("Ticker"), "tsla");
  await user.click(screen.getByRole("button", { name: "Build report" }));

  // while it runs: the stage list and the running cost
  expect(await screen.findByText(/Running cost \$0.0123 of \$2.00 cap/)).toBeInTheDocument();
  expect(screen.getByText(/Research agent: 10-K passages/)).toBeInTheDocument();

  // when it is done: the report, and the final cost stays visible
  expect(
    await screen.findByRole("heading", { name: "TSLA — Valuation Report" }, { timeout: 4000 }),
  ).toBeInTheDocument();
  expect(screen.getByText(/Running cost \$0.3456 of \$2.00 cap/)).toBeInTheDocument();
  const start = fetchMock.mock.calls.find(([url]) => url === "/valuation-jobs");
  expect(JSON.parse(String(start?.[1]?.body))).toEqual({
    ticker: "TSLA",
    mode: "full",
    ai: true,
    rebuild: false,
    request: {},
  });
});

test("a failed job shows its reason", async () => {
  routeFetch({
    "POST /valuation-jobs": () =>
      reply(job({ status: "error", error: "The Claude step spent $2.01, over the $2.00 cap." })),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Ticker"), "TSLA");
  await user.click(screen.getByRole("button", { name: "Build report" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("over the $2.00 cap");
});

test("with the Claude step switched off on the server, the page says so", async () => {
  routeFetch({
    "POST /valuation-jobs": () =>
      reply({ error: { message: "The Claude step is off: set VALUATION_AI_PROVIDER." } }, 503),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Ticker"), "TSLA");
  await user.click(screen.getByRole("button", { name: "Build report" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("VALUATION_AI_PROVIDER");
});

test("Download Markdown of a job's report reads the job, never a second model run", async () => {
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:r"), revokeObjectURL: vi.fn() });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  const fetchMock = routeFetch({
    "POST /valuation-jobs": () => reply(job({ status: "done", report })),
    "GET /valuation-jobs/job1/markdown": () => Promise.resolve(new Response("# TSLA\n")),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(screen.getByLabelText("Ticker"), "TSLA");
  await user.click(screen.getByRole("button", { name: "Build report" }));

  await user.click(await screen.findByRole("button", { name: "Download Markdown" }));

  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/companies/TSLA/valuation"))).toBe(
    false,
  );
});

test("a link to a ticker builds without the AI analysis, so it never spends money", async () => {
  window.location.hash = "#/valuation/TSLA";
  const fetchMock = routeFetch({
    "POST /companies/TSLA/valuation?mode=full": () => reply(report),
  });
  render(<App />);

  await screen.findByRole("heading", { name: "TSLA — Valuation Report" });
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/valuation-jobs"))).toBe(false);
});

test("the Rebuild switch builds a new report on the first click instead of showing the stored one", async () => {
  const done = job({ status: "done", stage: "writer", report });
  const bodies: Array<{ rebuild: boolean }> = [];
  routeFetch({
    "POST /valuation-jobs": (init) => {
      bodies.push(JSON.parse(String(init?.body)));
      return reply(done);
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(screen.getByLabelText("Ticker"), "TSLA");
  const rebuild = screen.getByRole("checkbox", { name: "Rebuild" });
  expect(rebuild).not.toBeChecked();

  await user.click(rebuild);
  await user.click(screen.getByRole("button", { name: "Build report" }));
  await screen.findByRole("heading", { name: "TSLA — Valuation Report" });

  expect(bodies).toEqual([expect.objectContaining({ rebuild: true })]);

  await user.click(screen.getByRole("checkbox", { name: "AI analysis" })); // without the AI there is nothing to force
  expect(rebuild).toBeDisabled();
});

test("asking again shows the stored report at once, with no progress, and Rebuild builds anew", async () => {
  const stored = job({
    status: "done",
    stage: "writer",
    cost_usd: 0,
    calls: {},
    reused: true,
    stored_at: new Date().toISOString(),
    stages: job({}).stages.map((s) => ({ ...s, state: "done" as const })),
    report,
  });
  const fresh = job({ ...stored, reused: false, stored_at: null, cost_usd: 0.1, report });
  const bodies: unknown[] = [];
  routeFetch({
    "POST /valuation-jobs": (init) => {
      const sent = JSON.parse(String(init?.body));
      bodies.push(sent);
      return reply(sent.rebuild ? fresh : stored);
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(screen.getByLabelText("Ticker"), "TSLA");
  await user.click(screen.getByRole("button", { name: "Build report" }));

  const notice = await screen.findByRole("status");
  expect(notice).toHaveTextContent(/stored today at/);
  expect(notice).toHaveTextContent("nothing was spent");
  expect(screen.queryByText(/Running cost/)).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "TSLA — Valuation Report" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Rebuild with AI" }));

  await waitFor(() => expect(screen.getByText(/Running cost \$0.1000/)).toBeInTheDocument());
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(bodies).toEqual([
    expect.objectContaining({ rebuild: false }),
    expect.objectContaining({ rebuild: true }),
  ]);
});

test("the ticker suggestions are the stored valuations only, and a built report joins them", async () => {
  let listed = [{ ticker: "PL", company_name: "Planet Labs PBC", stored_at: "2026-12-04T10:00:00Z", as_of: "2026-12-04", ai: false, customized: false }];
  routeFetch({
    "GET /valuations": () => reply(listed),
    "POST /companies/TSLA/valuation?mode=full": () => {
      listed = [
        { ...listed[0], ticker: "TSLA", company_name: "Tesla, Inc." },
        ...listed,
      ];
      return reply(report);
    },
  });
  const user = userEvent.setup();
  const { container } = render(<App />);

  await waitFor(() => expect(container.querySelector("#valuation-tickers option")).not.toBeNull());
  const options = () =>
    Array.from(container.querySelectorAll("#valuation-tickers option")).map((o) => o.getAttribute("value"));
  expect(options()).toEqual(["PL"]); // only stored valuations are offered

  await build(user, "TSLA");
  await screen.findByRole("heading", { name: "TSLA — Valuation Report" });

  await waitFor(() => expect(options()).toEqual(["TSLA", "PL"])); // refreshed after the build
});
