import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { reply, routeFetch } from "./testing";

const noCompanies = () => reply([]);

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("stock-scout-api-key", "secret");
  window.location.hash = "";
});
afterEach(() => {
  vi.restoreAllMocks();
});

test("the app opens on the valuation form", () => {
  routeFetch({ "GET /companies": noCompanies });
  render(<App />);

  expect(screen.getByRole("heading", { name: "Valuation" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Build report" })).toBeInTheDocument();
});

test("valuation, brief, ask and settings are the only pages in the sidebar", () => {
  routeFetch({ "GET /companies": noCompanies });
  render(<App />);

  const nav = screen.getByRole("navigation", { name: "Main" });
  const labels = Array.from(nav.querySelectorAll("a")).map((a) => a.textContent?.trim());
  expect(labels).toEqual(["Valuation", "Brief", "Ask", "Settings"]);
});

test("an old link to a removed page falls back to the valuation form", () => {
  window.location.hash = "#/agent/PL";
  routeFetch({ "GET /companies": noCompanies });
  render(<App />);

  expect(screen.getByRole("heading", { name: "Valuation" })).toBeInTheDocument();
});

test("the search box in the top bar opens that ticker's report", async () => {
  routeFetch({
    "GET /companies": noCompanies,
    "POST /companies/TSLA/valuation?mode=full": () => reply({ error: { message: "stop here" } }, 500),
  });
  const user = userEvent.setup();
  render(<App />);

  await user.type(screen.getByLabelText("Search tickers"), "tsla{Enter}");

  expect(window.location.hash).toBe("#/valuation/TSLA");
});

test("the key typed in Settings is remembered for next time", async () => {
  localStorage.clear();
  window.location.hash = "#/settings";
  routeFetch({ "GET /companies": noCompanies });
  const user = userEvent.setup();
  const { unmount } = render(<App />);
  await user.type(screen.getByLabelText("API key"), "remember-me");
  unmount();

  render(<App />);
  expect(screen.getByLabelText("API key")).toHaveValue("remember-me");
});
