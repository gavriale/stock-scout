import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { CompanyListItem, LatestScreen, ProfileStatus } from "./api";
import { summarize, type ThemeScreen } from "./Dashboard";
import { reply, routeFetch } from "./testing";

const space = { id: 1, slug: "space", name: "Space" };
const ai = { id: 2, slug: "ai", name: "AI" };
const robotics = { id: 3, slug: "robotics", name: "Robotics" };

const row = (ticker: string, score: number, status: string, at = "2026-11-02T10:00:00Z") => ({
  ticker,
  name: `${ticker} Inc`,
  score,
  status,
  computed_at: at,
});

const screens: ThemeScreen[] = [
  { theme: space, rows: [row("PL", 66.1, "active"), row("RKLB", 75.2, "active"), row("BKSY", 48.9, "rejected")] },
  { theme: ai, rows: [row("PL", 70, "active", "2026-11-03T08:00:00Z"), row("PATH", 82.6, "active")] },
];

const companies: CompanyListItem[] = [
  { ticker: "PL", name: "Planet Labs PBC", themes: ["Space", "AI"], brief_stored: true },
  { ticker: "RKLB", name: "Rocket Lab Corp", themes: ["Space"], brief_stored: false },
  { ticker: "BKSY", name: "BlackSky", themes: ["Space"], brief_stored: false },
  { ticker: "PATH", name: "UiPath", themes: ["AI"], brief_stored: true },
];

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "#/";
});
afterEach(() => {
  vi.restoreAllMocks();
});

// ---- the numbers on the page come from one pure function ----

test("a company in two themes is counted once, with its best score", () => {
  const s = summarize(screens, companies);

  expect(s.passing).toBe(3); // PL, RKLB, PATH; BKSY is rejected
  expect(s.top.map((r) => r.ticker)).toEqual(["PATH", "RKLB", "PL", "BKSY"]);
  expect(s.top.find((r) => r.ticker === "PL")).toMatchObject({ score: 70, theme: "AI" });
});

test("totals, stored briefs and the latest screening date", () => {
  const s = summarize(screens, companies);

  expect(s.totalCompanies).toBe(4);
  expect(s.storedBriefs).toBe(2);
  expect(s.lastScreened).toBe("2026-11-03T08:00:00Z");
});

test("with no company list yet, the total falls back to the screened companies", () => {
  expect(summarize(screens, []).totalCompanies).toBe(4);
});

test("only the top few are listed", () => {
  expect(summarize(screens, companies, 2).top).toHaveLength(2);
});

test("nothing screened gives empty totals, not an error", () => {
  expect(summarize([], [])).toMatchObject({ totalCompanies: 0, passing: 0, storedBriefs: 0, top: [], lastScreened: null });
});

// ---- the page ----

function mockDashboard() {
  const latest = (slug: string): LatestScreen | undefined =>
    slug === "space"
      ? { theme: "Space", results: screens[0].rows }
      : slug === "ai"
        ? { theme: "AI", results: screens[1].rows }
        : undefined;
  return routeFetch({
    "GET /companies": () => reply(companies),
    "GET /themes": () => reply({ items: [space, ai, robotics], total: 3, limit: 20, offset: 0 }),
    "GET /themes/space/screen/latest": () => reply(latest("space")),
    "GET /themes/ai/screen/latest": () => reply(latest("ai")),
    // A theme that was never screened: the backend has no result for it yet.
    "GET /themes/robotics/screen/latest": () =>
      reply({ error: { type: "ThemeNotFoundError", message: "never screened" } }, 404),
  });
}

test("the dashboard shows the stat cards, top scores and a card per theme", async () => {
  mockDashboard();
  render(<App />);

  expect(await screen.findByText("Companies tracked")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText("across 3 themes")).toBeInTheDocument());
  expect(screen.getByText(/of 4, active in at least one theme/)).toBeInTheDocument();
  expect(screen.getByText("Highest scores")).toBeInTheDocument();
  expect(screen.getByText("82.6")).toBeInTheDocument(); // PATH, the best score

  const themes = screen.getByRole("heading", { name: "Themes" }).nextElementSibling as HTMLElement;
  expect(within(themes).getByRole("heading", { name: "Space" })).toBeInTheDocument();
  expect(within(themes).getByRole("heading", { name: "AI" })).toBeInTheDocument();
  const spaceCard = within(themes).getByRole("heading", { name: "Space" }).closest("article") as HTMLElement;
  expect(within(spaceCard).getByText("3 companies")).toBeInTheDocument();
  expect(within(spaceCard).getByText("2 passing")).toBeInTheDocument(); // BKSY is rejected
});

test("a theme that was never screened still has a card, with nothing in it", async () => {
  mockDashboard();
  render(<App />);

  const heading = await screen.findByRole("heading", { name: "Robotics" });
  const card = heading.closest("article") as HTMLElement;
  expect(within(card).getByText("0 companies")).toBeInTheDocument();
  expect(within(card).queryByRole("link")).not.toBeInTheDocument();
});

test("without an API key the dashboard says where to add one", async () => {
  localStorage.clear();
  routeFetch({});
  render(<App />);

  expect(await screen.findByText(/to load your data/)).toBeInTheDocument();
});

test("if the screens cannot be loaded the page says so", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /themes": () => reply({ detail: "nope" }, 401),
  });
  render(<App />);

  expect(await screen.findByText(/Could not load the screens/)).toBeInTheDocument();
});

// ---- navigation ----

const stored = (ticker: string): ProfileStatus => ({
  ticker,
  name: `${ticker} Inc`,
  state: "stored",
  steps_needed: [],
  generator: "claude:claude-sonnet-5-5",
  estimated_input_tokens: 0,
  estimated_output_tokens: 0,
  brief: {
    ticker,
    accession_number: "0001",
    filing_date: "2026-03-23",
    generator: "claude:claude-sonnet-5-5",
    disclaimer: "Not investment advice.",
    data_notice: "Annual figures.",
    cached: true,
    generated_at: "2026-11-02T19:18:09Z",
    input_tokens: 1,
    output_tokens: 1,
    sections: [],
  },
});

test("clicking a ticker on a theme card opens its brief and checks for a stored one, free", async () => {
  const fetchMock = routeFetch({
    "GET /companies": () => reply(companies),
    "GET /themes": () => reply({ items: [space], total: 1, limit: 20, offset: 0 }),
    "GET /themes/space/screen/latest": () => reply({ theme: "Space", results: screens[0].rows }),
    "GET /companies/RKLB/profile": () => reply(stored("RKLB")),
  });
  const user = userEvent.setup();
  render(<App />);

  const themes = (await screen.findByRole("heading", { name: "Themes" })).nextElementSibling as HTMLElement;
  await user.click(await within(themes).findByRole("link", { name: "RKLB" }));

  expect(await screen.findByText(/Showing it cost nothing/)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Briefs" })).toBeInTheDocument();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});

test("the top-bar search jumps straight to a company's brief", async () => {
  routeFetch({
    "GET /companies": () => reply(companies),
    "GET /themes": () => reply({ items: [], total: 0, limit: 20, offset: 0 }),
    "GET /companies/PL/profile": () => reply(stored("PL")),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Search tickers"), "pl{Enter}");

  expect(await screen.findByText(/Showing it cost nothing/)).toBeInTheDocument();
  expect(window.location.hash).toBe("#/briefs/PL");
});

test("the sidebar moves between pages and marks the current one", async () => {
  mockDashboard();
  const user = userEvent.setup();
  render(<App />);

  const sidebar = () => within(screen.getByRole("navigation", { name: "Main" }));
  expect(sidebar().getByRole("link", { name: "Dashboard" })).toHaveAttribute("aria-current", "page");
  await user.click(sidebar().getByRole("link", { name: "Ask the agent" }));

  expect(await screen.findByRole("heading", { name: "Ask the agent" })).toBeInTheDocument();
  expect(sidebar().getByRole("link", { name: "Ask the agent" })).toHaveAttribute("aria-current", "page");
  expect(sidebar().getByRole("link", { name: "Dashboard" })).not.toHaveAttribute("aria-current");
});
