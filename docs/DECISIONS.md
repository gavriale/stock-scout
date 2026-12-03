# Decisions log: the valuation report

`docs/SKILL.md` defines the steps, formulas, defaults and blocks. The TSLA report
(`TSLA — Valuation Report.md`) is the reference for A1 (owner earnings). Where both are silent or
vague, the call was made while building and is logged here, with what it affects. Newest slice last.

## Owner's answers (the standing rules)

| # | Rule |
|---|---|
| 1 | Share count for value per share and dilution: the cover page. The diluted weighted-average count is shown as a second, labelled row. |
| 2 | 11 annual points (2015–2025), so the 10-year CAGR exists. |
| 3 | The TSLA report's extras are kept, including "FCF from the peak". |
| 4 | Statements: SEC XBRL (live EDGAR approved). Price, 10-year monthly closes, dividends, splits: yfinance. |
| 5 | English labels. |
| 6 | FCF stability = lowest, highest and standard deviation of the yearly FCF margin. |
| 7 | Golden DCF tests feed the TSLA values through the ledger as overrides; the rule defaults have their own tests. |
| 8 | Defaults: haircut 25%; r = 9% (market cap above $50B and FCF positive 10 of 10 years), 12% (FCF negative in 3 or more of the last 5 years), else 11%; M = 12 / 14 / 19 for no / narrow / wide moat, 14 until the moat step exists. |
| 9 | The Anthropic disclosure line appears only for tickers in a config list (AMZN, GOOGL, NVDA, MSFT, META, AAPL). |
| 10 | Short mode and Markdown output belong to Slice B. |

## Slice A: data and history

- **Data source differs from the TSLA report.** The report used Alpha Vantage; the app reads SEC
  XBRL. Checked live on Tesla: revenue, OCF, CapEx, SBC, equity, cash, TTM figures, the 10- and
  5-year revenue growth, FCF, FCF − SBC and the years FCF fell all match the report. Two inputs
  differ: **D&A** (XBRL `Depreciation`: 5.03 for 2025 vs 6.148 in the report, so owner earnings and
  the default A1 are lower on live data than the report's 6.702) and **debt** (XBRL `DebtCurrent` +
  `LongTermDebt`: 9.267 at Q3 2026 vs 10.418; Yahoo/Alpha Vantage count current finance leases).
  The golden tests use the report's own inputs; a live run will not reproduce 49.81.
- **Tag aliases were fixed on real data**: D&A (`Depreciation` added), debt (`LongTermDebt` as the
  last-resort long-term alias, `DebtInstrumentCarryingAmount` for the cross-check). Risk: for another
  company `LongTermDebt` may include the current portion, which would then be counted twice with
  `DebtCurrent`. Not checked on other companies.
- **Optional metrics** (`optional: true`): short-term investments, current/long-term debt, dividends,
  buybacks, acquisitions, pre-tax income, shares repurchased, diluted shares, current assets and
  liabilities. A sum skips an absent one and says so in `notes`; it is never silently zero.
- **Fiscal years are named after the calendar year of their last day.** A 52/53-week year ending in
  early January would be named a year late. Not handled.
- **TTM = last fiscal year + this year's year to date − last year's same year to date** (the fourth
  quarter exists only inside a 10-K). Needs both from the same tag, else no TTM for that metric. The
  diluted weighted-average count is an average, so it has no TTM value.
- **Share counts and splits.** XBRL gives each count as it stood in the filing. With yfinance's split
  list, every count is multiplied by the splits dated after its filing, which puts the series in
  today's shares (Tesla 2015: 1.97 billion). Without splits data, a jump of 1.8× or more is flagged
  and share growth is not computed.
- **Anomaly rules** (5, detect-only): tax benefit, CapEx surge, cover-page vs balance-sheet shares,
  debt mismatch, shares not split-adjusted. The "interest income counted twice" and "dividend noise"
  items of the TSLA report need judgment and are left to the language-model step.
- **FCF-margin stability** is my reading of SKILL.md's "and its stability" (decision 6).
- **TTM ROIC is left blank**, as in the report.
- `SKILL.md` was at the repo root; moved to `docs/SKILL.md`, where the owner said it lives.

## Slice C: assumptions, DCF, margin of safety, reverse DCF

- **Price** comes from yfinance (`PRICE_PROVIDER=yfinance` in `.env`; the code default is the offline
  fixture, and tests force it). A price that cannot be fetched does not fail the report: Steps 5
  and 6 say it is unavailable. A caller can supply a price in the request.
- **A1** follows the TSLA report: the average owner earnings (OCF − D&A − SBC) of the last 3 fiscal
  years, with the stricter (average FCF − SBC) and latest (TTM owner earnings) bases shown as
  alternatives. SKILL.md's plain-FCF default is not used. If the average is not positive no default
  is proposed.
- **A2** = 5-year FCF CAGR × (1 − 25%), capped at 15%. If the CAGR cannot be computed (a
  non-positive base), A2 and A3 have **no default** and the DCF is not computed until the caller
  supplies A2 with a reason. A default is never invented.
- **A3** = halfway between the effective A2 (overridden or not) and 3%.
- **A4** uses the market cap from price × cover-page shares (not an overridden A6).
- **Ranges and the gate.** Each assumption has a usual range in `config/valuation_model.yaml`. An
  override outside it needs a written reason of 30+ characters, else HTTP 422. A1 and A6 have hard
  ranges (never at or below zero). This is the gate a later model-proposed adjustment goes through.
- **Sensitivity grids.** Grid 1 (g1 × r) uses g1 offsets of −4, 0, +8 points and r offsets of
  −1, 0, +1 point, which reproduces the TSLA report's 8/12/20% and 10/11/12%. Grid 2 (A1 × M) is the
  TSLA report's extra; its multiples are 12, base, 25.
- **Reverse DCF** solves a constant growth by 200 bisection halvings on [−50%, 200%], as the report
  does; if the price is outside what any growth in that range gives, it says "no solution".
- **Margin-of-safety threshold** 25% (the low end of Graham's 25–30%).
- **The API**: `POST /companies/{ticker}/valuation` (body: overrides, price). The older
  `GET /companies/{ticker}/valuation/history` (Steps 1–2 only) stays.
