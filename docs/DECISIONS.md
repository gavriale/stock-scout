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

## Slice D: inversion, moat, management, Graham, summary (Steps 7-11)

- **Scenario defaults** (SKILL.md names the scenarios but gives no values): bear = A1 from the
  average FCF − SBC, g1 5%, the multiple of a no-moat company (12); bull = A1 from TTM owner
  earnings, g1 at the 15% cap, the multiple of a wide-moat company (19); base = the ledger. g2 fades
  halfway to 3% in all three; r, shares and net cash are shared. Scenario overrides (A1, A2, A3, A5
  only) go through the same range gate as the ledger, so the TSLA bull case (40%, 25) needs a reason.
  **A live run does not reproduce the report's bull $315** (it gives about $80 on defaults); the
  golden test passes the report's bull inputs as overrides.
- **Probabilities** default to 25/50/25 and are marked as placeholders in the report. A custom set
  must have the keys bear/base/bull and sum to 1, else 422.
- **Decision rules.** (1) price below the maximum buy price; (2) bear-case loss tolerable, which I
  defined as at most 30% (SKILL.md says "ideally V_bear near the price"); (3) upside/downside ratio
  of at least 2, passing when there is no downside; (4) "cheap only in the bull case means not
  cheap", which I implemented as: the price must be at or below the base value.
- **Risks are research**, not computed: the risk table comes from the request. Without it the table
  says so. The same for the moat's sources, threats and a second opinion (SKILL.md: "Morningstar if
  findable"; the app has no source for it).
- **Moat rating.** A rule proposes it from Step 2: share of the last 10 fiscal years with ROIC above
  15% (80%+ wide, 50%+ narrow, else none). The caller can set a different rating but must give a
  written reason; this makes TSLA "none" by rule, where the report (and Morningstar) say "narrow".
  The rating feeds A5 through the config table 12 / 14 / 19; with no rating given the rule's is used.
- **Step 9.** Buffett's dollar test uses the first fiscal year's year-end close (Yahoo, split-adjusted)
  times that year's split-adjusted share count, against today's price × cover-page shares.
  "Buybacks at what prices vs. the Step 4 value" is computed only when SEC gives both the dollars
  and the shares repurchased; otherwise the dollars alone are shown.
- **Step 10.** Pass = 1, partial = 0.5, fail = 0; only "financial condition" (current ratio ≥ 2 and
  long-term debt below working capital) can be partial. A criterion with missing inputs is "not
  testable" and scores 0, never a guess. "Large" = revenue of at least $2 billion. Dividend history
  comes from Yahoo (a year counts if it has an ex-date); "uninterrupted for 20 years" means a
  dividend in each of the last 20 fiscal years. EPS = net income / split-adjusted share count.
- **Step 11.** "The assumptions that move the result" reads the effect off the two sensitivity grids
  (g1, A1, M, r), so the numbers match the grids exactly; the top 3 are listed and the rest compared.
  The summary paragraph is templated from the numbers (the language-model step may rewrite it). The
  three practice questions are generated from the company's numbers; their reference answers are in
  `results.practice_answers` and are not rendered.
- **Pitfall lines** are static text from config, only where the pitfall is a property of the method
  (Steps 7–10). Company-specific pitfalls ("SBC jumped because of the CEO award") need the model.
- **"What the company does"** (opening) is the business-summary section of a stored brief, if one
  exists for the company; nothing is generated. Otherwise it is left out.
- **Disclosure line** (decision 9): appears for AMZN, GOOGL, NVDA, MSFT, META, AAPL only. TSLA is
  not on the list, so the TSLA report's own SpaceX/xAI disclosure is not reproduced.
- **Glossary** is a config list; it carries every term the report uses.

## Slice B: the document form

- **One document model, two renderers.** Every step builder produces `Block`/`Step`/`Table` objects
  (`app/services/report_doc.py`); Markdown (`report_markdown.py`) and the web page read only those, so
  a new step never needs a new renderer. Cells and lines are formatted strings; the numbers are kept in
  each block's `results`.
- **The "result" line** (SKILL.md: the number, in bold) is a per-block `headline`, set by each builder.
- **Short mode** (decision 10) drops each block's "why" and "pitfall" and keeps what we do, formula,
  substitution, result and next. It applies to both the Markdown and the JSON.
- **Output.** `POST /companies/{ticker}/valuation?format=markdown|json&mode=full|short`, and
  `python -m app.scripts.build_valuation_report TICKER [--short] [--price P] [--overrides JSON]
  [--cik C --name N]` which writes `reports/<TICKER>-<date>.md` (git-ignored). The script's `--cik`
  exists because a ticker outside the seeded lists has no row in the database. SKILL.md's "save a copy
  in a claude.ai Project" does not apply to the app.
- **Empty "what it means" and "what the history says".** They are the language-model step's and are
  not rendered when empty (no empty headings). Nothing in the report is written by a model.
- **The web page** is a new "Valuation" page (`#/valuation/TICKER`). Overrides are entered as JSON in
  a collapsed box rather than a form, to keep the page small; the server's reason for a rejection is
  shown as is.
- **Not done**: the language-model step (interpretation, pitfalls that depend on the company, risk and
  moat research, a model that may adjust defaults within the allowed ranges), and a ticker outside the
  seeded universe through the endpoint (only through the script's `--cik`).

## Known limits found on live runs (2026-12-03)

- **Companies with several share classes** (checked on Planet Labs) can have no single
  `dei:EntityCommonStockSharesOutstanding` value, so A6 and the market cap are missing and the report
  stops at Step 3 with the reason. The report never substitutes a count. Not handled.
- **Fiscal years that end off the calendar year** are named after the year of their last day (Planet
  Labs: the year ended 2026-01-31 is "2026").
- **Live Tesla does not reproduce the report's 49.81 / 315.06**, for the reasons in Slice A and D.
- The browser was not available (Chrome extension disconnected), so the new page was verified by its
  tests, the production build, and live API calls (LEU and PL), not by looking at it.

## The web app is valuation-only

- **Asked for:** "I actually want it to be the single feature in the application, the Valuation and
  that's it."
- **Done:** the page has two entries, Valuation (the home page) and Settings (the API key). The
  dashboard, the briefs page and the agent page were removed from `frontend/`, along with their tests
  and the API functions only they used. An old link such as `#/briefs/PL` opens the valuation form.
- **Any listed ticker works.** A ticker that is not in the database is looked up in SEC's own ticker
  list (`company_tickers.json`, fetched once per process); if SEC lists it, the report is built from
  its CIK, so TSLA works without being seeded. A ticker SEC does not list is a 404 that says so.
- **Not done, on purpose:** the backend routes for briefs, the RAG pipeline, the agent and screening
  are still there, with their tests. They are what the project is presented with, and deleting them
  cannot be undone by a rebuild. Removing them is a separate, explicit step.

## The Claude step: research, assumptions, writer, validator

Asked for on 2026-12-03, with a hard budget of $4 on the Anthropic account. Built entirely on a fake
model; one live run on TSLA afterwards. Where the brief was silent, the call is here.

**Budget and caps (all in `config/valuation_ai.yaml`, none in code)**
- Model `claude-sonnet-5-5` for every stage. Prices ($2 / $10 per million tokens, cache write $2.50,
  cache read $0.10, web search $0.01 each) are config, from the published prices cached 2026-11-03.
  **Unverified:** the web-search price per request; the exact bill is the account's, not this meter's.
- 12 model calls in the research loop, 8 web searches for the whole loop, abort past $2.00. The search
  cap is enforced across turns by the loop (`max_uses` of one request is lowered as the budget runs
  out, and the tool is removed at zero), because the API's `max_uses` only limits one request.
- The running cost is printed after every model call; the same lines are in the report's notes.
- `effort: medium` on every stage (output tokens are the expensive part). No fallback model: the
  brief says Sonnet 5.5 for every step, so the API's refusal-fallback option is **not** enabled; a
  refusal is an error.
- Web search tool `web_search_20260209` (the type the current docs give for this model). Its code
  execution (dynamic filtering) is documented as not billed beyond tokens; not checked on a bill.

**Client.** `ClaudeAgentModel` is raw `httpx`, like `ClaudeLlmClient`, not the Anthropic SDK: it keeps
one way of calling the API in the project, needs no new dependency and is tested with
`httpx.MockTransport`. Transient 429/5xx/529 are retried twice; nothing else is, so a request that
ran is never run twice.

**Research agent.** A hand-written tool loop on the `AgentModel` interface (not LangGraph, which is the
app's separate agent). Tools: `get_filing_text` (Items 1, 1A, 7), `get_computed_results`, web search,
and `submit_research`, whose input schema *is* the output format (forced `tool_choice` is rejected by
this model, so the submission is a tool the prompt asks for). A bad submission goes back as a tool
error naming the problems (wrong number of risks, a citation that was not shown to the model, a short
moat reason) and costs a turn. Citations must be a 10-K paragraph label the model was given, a URL its
searches returned, or `computed`.
- Cached per ticker per day in `reports/cache/` (git-ignored). A second report the same day costs no
  research.
- The 10-K goes in as tool results, so the rolling cache marker (moved to the newest block every
  request) caches it after the first read. The system prompts never change, so they are cached too.
- 10-K trimming: Item 1 to 14,000 characters, 1A to 16,000, 7 to 18,000 (about 12,000 tokens in all).
  Rule: the first 6 paragraphs, then the paragraphs with the most keyword hits (list in config), in
  original order, each labelled `[1A.12]`. No model decides what to keep.
- If research fails (turn cap, bad output), the report is still built without it and says so; a
  budget abort is never swallowed.

**Anomalies.** The two judgment cases named in the brief were not detected by any rule, so two were
added: `interest_income_overlap` (interest income at least 5% of operating cash flow while net cash is
positive; needs the new optional metric `interest_income`, XBRL `InvestmentIncomeInterest`) and
`dividend_noise` (the price data lists a dividend in the last 2 years while SEC reports none). They
only detect; the research explains. They do not fire when their inputs are missing.

**Assumption step.** One call. The model may adjust A1-A5 and set A1, A2, A3 and A5 for the bear and
bull cases, each with a reason of at least 10 characters. A4, A6 and A7 are shared by the scenarios in
the model that already exists, so "every assumption" means the four a scenario can vary; A6 and A7 are
facts and are never adjusted. Every value goes through `validate_override` (ranges, hard bounds, the
30-character reason outside a range); a rejected one leaves the default and is noted in the report.
- User overrides win over the model's, for the ledger and for the scenarios.
- The moat rating is the research's, unless the user gave one; it sets A5 through the existing rule
  (a rating that differs from the ROIC rule needs its 30-character reason, else the rule's rating
  stays and the report says so).
- If the model's bear/base/bull are not in order, its scenario values are dropped, not repaired.
- Bull case guidance is in the prompt, generally: if the research finds a business the price pays for
  that is not yet in the numbers, the bull case must reflect it. Nothing about TSLA is in the code.

**Writer and validator.** One call writes every block's what we do / why / what it means / pitfall /
next, the history, moat, management and summary paragraphs, the note under "assumptions that move the
result", 2-3 practice questions and the glossary. The code-built formula, substitution, result and
tables are never touched.
- Validator: each number in the text must match a provided number within the rounding it is written
  with (and as a fraction/percent, or billions/trillions of one). Signs are ignored. Exempt: years,
  whole numbers up to 20 (counts, horizons), IDs like A1 and g2, and "Step 2.3".
- "Provided" numbers are the report's own, the configured thresholds, the model's assumption
  adjustments, **and the numbers in the research** (they carry a citation). The brief says "computed";
  letting cited research numbers through is the one liberty taken, because a report that cannot quote
  the quarter's revenue it just researched is not useful. Everything else stays blocked.
- One retry for only the failed fields, with the offending numbers listed; then the field is kept and
  marked `[unverified: numbers not found in the data: ...]`. A glossary definition that fails is
  dropped instead. Practice questions replace the template ones, so their reference answers are
  cleared.
- Short mode is unchanged: it drops why and pitfall when rendering.

**Wiring.** `build_report_ai` in `report_builder.py`: research -> moat -> assumptions -> the report's
numbers -> writer -> notes. Used only when asked: `POST .../valuation?ai=true` or
`build_valuation_report --ai` (which also writes a JSON copy), and only if
`VALUATION_AI_PROVIDER` is `claude` or `fake`; otherwise 503. The default report is still pure
arithmetic. `compare_reference` prints the side-by-side with DATA / JUDGMENT / BUG labels.
