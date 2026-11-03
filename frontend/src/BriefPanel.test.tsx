import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Brief, CompanyListItem, ProfileBuilt, ProfileStatus } from "./api";
import { reply, routeFetch } from "./testing";

const brief: Brief = {
  ticker: "PL",
  accession_number: "0001193125-26-119957",
  filing_date: "2026-03-23",
  generator: "claude:claude-sonnet-5-5",
  disclaimer: "Research lead only, not investment advice.",
  data_notice: "Annual figures: fiscal year ended 2026-01-31.",
  cached: true,
  generated_at: "2026-11-02T19:18:09Z",
  input_tokens: 9465,
  output_tokens: 3158,
  sections: [
    {
      id: "revenue_drivers",
      title: "Revenue drivers",
      status: "supported",
      reason: null,
      gaps: [],
      dropped_claims: 0,
      items: [
        {
          text: "The revenue increase was primarily driven by the defense and intelligence vertical.",
          citations: [
            {
              kind: "filing_chunk",
              label: "Item 7 Management's Discussion and Analysis, chunk 252",
              excerpt: "Revenue increased $63.4 million, or 26%",
              metric: null,
              period_end: null,
            },
          ],
        },
      ],
    },
    {
      id: "key_risks",
      title: "Key risks",
      status: "not_supported",
      reason: "No matching passage was found.",
      gaps: ["employees"],
      dropped_claims: 0,
      items: [],
    },
  ],
};

const companies: CompanyListItem[] = [
  { ticker: "PL", name: "Planet Labs PBC", themes: ["Space"], brief_stored: true },
  { ticker: "RKLB", name: "Rocket Lab Corp", themes: ["Space"], brief_stored: false },
];

const stored: ProfileStatus = {
  ticker: "PL",
  name: "Planet Labs PBC",
  state: "stored",
  brief,
  steps_needed: [],
  generator: "claude:claude-sonnet-5-5",
  estimated_input_tokens: 0,
  estimated_output_tokens: 0,
};

const missing: ProfileStatus = {
  ticker: "RKLB",
  name: "Rocket Lab Corp",
  state: "missing",
  brief: null,
  steps_needed: [
    { code: "filing", text: "Download the latest 10-K from the SEC and store its text." },
    { code: "brief", text: "Have the model write the cited brief." },
  ],
  generator: "claude:claude-sonnet-5-5",
  estimated_input_tokens: 9500,
  estimated_output_tokens: 3100,
};

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "dev-local-key");
  window.location.hash = "#/briefs";
});
afterEach(() => {
  vi.restoreAllMocks();
});

async function getBrief(user: ReturnType<typeof userEvent.setup>, ticker: string) {
  await user.type(screen.getByLabelText("Ticker"), ticker);
  await user.click(screen.getByRole("button", { name: "Get brief" }));
}

test("a stored brief opens straight away, says it was free, and never offers to build", async () => {
  const fetchMock = routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/PL/profile": () => reply(stored),
  });
  const user = userEvent.setup();
  render(<App />);

  await getBrief(user, "pl"); // lower case is accepted

  expect(await screen.findByText(/Showing it cost nothing/)).toBeInTheDocument();
  expect(screen.getByText(/primarily driven by the defense and intelligence vertical/)).toBeInTheDocument();
  expect(screen.getByText("Revenue drivers")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Build brief" })).not.toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});

test("a section the filing cannot support says so instead of inventing text", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/PL/profile": () => reply(stored),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "PL");

  expect(await screen.findByText("not supported")).toBeInTheDocument();
  expect(screen.getByText("No matching passage was found.")).toBeInTheDocument();
  expect(screen.getByText(/Not reported in the filing: employees/)).toBeInTheDocument();
});

test("every claim shows its sources, with the quoted passage", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/PL/profile": () => reply(stored),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "PL");

  await user.click(await screen.findByText("1 source"));
  expect(screen.getByText(/Item 7 Management's Discussion and Analysis, chunk 252/)).toBeInTheDocument();
  expect(screen.getByText(/Revenue increased \$63.4 million, or 26%/)).toBeInTheDocument();
});

test("with no stored brief it shows what building involves and spends nothing until asked", async () => {
  const fetchMock = routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/RKLB/profile": () => reply(missing),
  });
  const user = userEvent.setup();
  render(<App />);

  await getBrief(user, "RKLB");

  expect(await screen.findByText("No stored brief for RKLB yet")).toBeInTheDocument();
  expect(screen.getByText("Download the latest 10-K from the SEC and store its text.")).toBeInTheDocument();
  expect(screen.getByText("Have the model write the cited brief.")).toBeInTheDocument();
  expect(screen.getByText("9,500")).toBeInTheDocument();
  expect(screen.getByText("3,100")).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});

test("cancel leaves without building anything", async () => {
  const fetchMock = routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/RKLB/profile": () => reply(missing),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "RKLB");

  await user.click(await screen.findByRole("button", { name: "Cancel" }));

  expect(screen.queryByText("No stored brief for RKLB yet")).not.toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});

test("confirming builds it, shows the brief, and reports what it cost", async () => {
  const built: ProfileBuilt = {
    steps_run: missing.steps_needed,
    brief: { ...brief, ticker: "RKLB", cached: false, input_tokens: 9400, output_tokens: 3000 },
  };
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/RKLB/profile": () => reply(missing),
    "POST /companies/RKLB/profile": () => reply(built),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "RKLB");

  await user.click(await screen.findByRole("button", { name: "Build brief" }));

  expect(await screen.findByText(/Writing it used 9,400 input and 3,000 output tokens/)).toBeInTheDocument();
  expect(screen.getByText(/it is stored now, so showing it again is free/)).toBeInTheDocument();
  expect(screen.getByText("Revenue drivers")).toBeInTheDocument();
});

test("the extractive mode is described as free and unstored", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/RKLB/profile": () =>
      reply({ ...missing, generator: "extractive", estimated_input_tokens: 0, estimated_output_tokens: 0 }),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "RKLB");

  expect(await screen.findByText(/builds a free brief from quoted passages/)).toBeInTheDocument();
  expect(screen.queryByText(/Writing the brief uses about/)).not.toBeInTheDocument();
});

test("an unknown ticker or a company that fails the screen shows the backend's reason", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/NOPE/profile": () =>
      reply({ error: { type: "CompanyNotFoundError", message: "Unknown ticker 'NOPE'." } }, 404),
  });
  const user = userEvent.setup();
  render(<App />);

  await getBrief(user, "NOPE");

  expect(await screen.findByRole("alert")).toHaveTextContent("Unknown ticker 'NOPE'.");
});

test("a failed build reports the reason and leaves nothing half-shown", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/RKLB/profile": () => reply(missing),
    "POST /companies/RKLB/profile": () =>
      reply(
        {
          error: {
            type: "CompanyNotActiveError",
            message: "RKLB did not pass the screen (best score 40.0, cutoff 55), so no brief is built for it.",
          },
        },
        409,
      ),
  });
  const user = userEvent.setup();
  render(<App />);
  await getBrief(user, "RKLB");

  await user.click(await screen.findByRole("button", { name: "Build brief" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("did not pass the screen");
  expect(screen.queryByText("Revenue drivers")).not.toBeInTheDocument();
});

test("the ticker box suggests known companies and says which already have a stored brief", async () => {
  routeFetch({ "GET /companies": () => reply(companies) });
  render(<App />);

  const list = document.getElementById("known-tickers") as HTMLElement;
  const planet = await within(list).findByRole("option", { hidden: true, name: /Planet Labs PBC/ });
  expect(planet).toHaveTextContent("Space");
  expect(planet).toHaveTextContent("stored brief");
  const rocket = within(list).getByRole("option", { hidden: true, name: /Rocket Lab Corp/ });
  expect(rocket).not.toHaveTextContent("stored brief");
});

test("Get brief needs a key, and the page says where to add one", async () => {
  localStorage.clear();
  routeFetch({ "GET /companies": () => reply(companies) });
  const user = userEvent.setup();
  render(<App />);
  const button = screen.getByRole("button", { name: "Get brief" });

  await user.type(screen.getByLabelText("Ticker"), "PL");

  expect(button).toBeDisabled();
  expect(screen.getByText(/to get briefs/)).toBeInTheDocument();
});

test("a link to a company opens it without typing", async () => {
  window.location.hash = "#/briefs/PL";
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /companies/PL/profile": () => reply(stored),
  });
  render(<App />);

  expect(await screen.findByText(/Showing it cost nothing/)).toBeInTheDocument();
  expect(screen.getByLabelText("Ticker")).toHaveValue("PL");
});
