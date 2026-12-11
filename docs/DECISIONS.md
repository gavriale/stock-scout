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

## Slice: the web page demonstrates everything, and one live run (2026-12-04)

Asked to decide without asking. Each call, with what it affects.

- **AI analysis toggle, on by default.** The Valuation page sends `ai=true` unless the box is cleared.
  Following a link such as `#/valuation/TSLA` (or using the top search bar) builds **without** the AI
  analysis: a link should never spend money. Affects `ValuationPanel.tsx`.
- **Progress through a background job, polled every second** (`POST /valuation-jobs`, `GET
  /valuation-jobs/{id}`, `.../markdown`). Chosen over streaming (SSE/NDJSON) because polling needs
  nothing held open and is trivial to test. Jobs live in memory (50 kept, lost on restart; one process
  only). "Download Markdown" of an AI report reads the job's stored report, never a second model run.
  The cost shown is the cost meter's running total after each model call; stages are
  data / research / assumptions / writer.
- **`search_filing(query, item, k)` replaces `get_filing_text`.** The keyword-trimming code and its
  config (`max_chars`, `keep_first_paragraphs`, `keywords`) were deleted, not kept as dead code.
  `item` is required (one of 1, 1A, 7); `k` defaults to 4, at most 6 (`config/valuation_ai.yaml`).
  Ranking is hybrid: vector ranking fused with BM25 (`keyword_rank.fuse`, RRF), using the brief's
  chunks (`settings.chunk_max_chars`). The query's BM25 terms are its words minus a short stop list.
- **Two stores behind one interface.** If the company's latest 10-K is already stored with the
  configured embedding model, the vector ranking is the existing pgvector query
  (`filing_repo.search_chunks`). Otherwise the 10-K was downloaded, chunked exactly as ingest does,
  embedded on the first search and searched in memory, and thrown away. **Superseded 2026-12-05:** the
  download is now stored (see "The 10-K a valuation downloads is stored" below); the in-memory store
  remains only as the fallback when storing fails.
- **Citations are `{item}.{chunk_index}`** (for example `1A.55`), the position the stored chunk has in
  the whole filing, so a label means the same chunk in both stores and the validators did not change. A
  label can be cited only after a search returned it.
- **Ask page** calls `POST /agent/ask` as it is and lists the tools the agent called. It was **not**
  run live (the budget allowed one live run, for the valuation). Warning shown on the page: it spends
  tokens and `screen_theme` / `ingest_10k` write to the database. `.env` has `BRIEF_PROVIDER=claude`,
  so asking for a brief spends money.
- **MCP: none (superseded 2026-12-05: a read-only server now exists, see its entry below).** Nothing in the project uses the Model Context Protocol; the table of features says so
  rather than inventing a role for it.
- **`VALUATION_AI_PROVIDER=claude` was added to `.env`** (it was unset, so `ai=true` returned 503).
- **SEC client retries a connection that cannot open** (3 tries, 1 s then 2 s pause), and the compose
  `api` service pins public DNS servers. Reason: the first live attempt died in 4 s with
  `[Errno -5] No address associated with hostname` for `data.sec.gov` (the same blip seen earlier in the
  container). It happened before any model call: $0 spent, and that attempt did not count as the live run.
- **Live run settings** (all from `config/valuation_ai.yaml`): `claude-sonnet-5-5`, prompt caching,
  12 turns, 8 web searches, abort above $2.00. One run, no retry.

### What the live run showed (TSLA, 2026-12-04)

- Finished in 96 s for **$0.1853**: research 3 calls $0.0765, assumptions 1 call $0.0194, writer 1 call
  $0.0895. Research cache: 17,754 tokens written, 42,488 read, 10 uncached input tokens.
- 15 blocks, **0 empty text fields, 0 `[unverified]` markers**. Base $53.01, bear $26.78, bull $152.62,
  E[V] $71.35, maximum buy price $49.95, moat none, Graham 1.5 of 7.
- **Web search produced nothing.** (Corrected: an earlier version of this note said the model never
  called it.) The saved research records `searches: 2`, so the model issued two `web_search` calls, but
  the API billed **0** search requests and no URL came back, so the calls returned errors or nothing.
  The tool results were not logged, so the cause is **unconfirmed**. A separate one-search test
  (2026-12-04, about a cent) returned 9 results and billed 1 search, so web search **is enabled** and
  works on its own: the failure is in how the research loop uses it, not in the account. Result: no latest-quarter data, no news, no independent moat
  rating (`second_opinion` is null). Not retried (one run). Open items: log web-search tool errors into
  the report's notes, confirm the setting in the Console, and only then consider requiring searches.
- Step 3 reports "7 from rules, 0 overridden": the model changed no base assumption. Its effect is the
  moat rating (none, so A5 = 12), the bear/bull cases, the risks and the text.
- Bull case $152.62 uses a 22x multiple (the wide-moat value) while the moat rating is "none": the bull
  scenario assumes the moat the base case denies. Intended by the scenario design, worth saying aloud.
- The reference report's bull case ($315.06) was not reproduced; data differs too (see Slice A).
- **Not measured:** the old trimmed reading on the same company (no baseline run), the quality of the
  retrieved passages (no labelled eval for the agent's queries), and anything on a second company.

### Stored valuations, the `get_valuation` agent tool, and web-search errors (2026-12-04)

- **Every built report is stored** in the new table `valuation_report` (migration 0007): ticker, the
  report's date, whether Claude wrote it, whether the caller fixed a price or assumptions
  (`customized`), the report as JSON, and when it was stored. The newest row for a ticker is the one
  read back (`GET /companies/{ticker}/valuation/latest`). History is kept (rows are not replaced), and
  nothing is pruned yet. A failed save is logged and swallowed: losing a report that may have cost money
  because the save failed is worse than not saving. Reports built before this change are not stored
  (the live TSLA run is one of them).
- **It is a snapshot.** The endpoint and the agent report `as_of` and `stored_at`; the agent's prompt
  (rule 8) tells it to say how old the valuation is and not to recompute or extend its numbers.
- **`get_valuation(ticker)`, the agent's sixth tool,** reads the stored valuation, and if none exists
  builds the free arithmetic one (no model) and stores it. It never builds the AI version: that spends
  money, and an agent that can repeat it could spend a lot. The result is compacted (bottom line, each
  step's result lines, 8 notes, sources; no tables or formulas). `/agent/ask` still has no memory
  between questions, so "build it, then ask about it" works inside one question or across questions
  through the stored valuation, not through a conversation.
- **Web-search problems are recorded.** Each reply's web-search results are checked for the API's error
  codes (for example `unavailable`), for empty results and for calls that never got an answer; the
  report's notes now say how the searches went ("returned problems (unavailable x2)", "made no web
  searches", or "N answered"). The cause of the TSLA run's empty searches is still unknown.

### Reusing today's stored valuation; Markdown in the Ask answer (2026-12-04)

Owner's report: pressing "Build report" for NVDA a second time took 46 s and $0.11 although the report
existed. Cause: nothing checked the stored valuations before building (only the research was cached).

- **`POST /valuation-jobs` answers from storage** (`reused: true`, cost 0, no SEC/price/model call) when
  today's newest stored valuation of the ticker fits: the request fixes no price/assumptions, the stored
  one is not customized, `as_of` is today, and if `ai` is asked the stored one has the Claude step. A
  stored AI report also serves a non-AI request. Older reports are **not** reused (stale price).
  `rebuild: true` skips the check (the page's "Rebuild with AI" button). The decision lives in the
  endpoint so every client gets it. The reused report is rebuilt from its JSON (`report_from_dict`), so
  short mode and the Markdown download work and the Markdown is identical to a fresh build (tested).
- **Not changed:** the plain `POST /companies/{ticker}/valuation` and the page's AI-off path still
  build each time (arithmetic only, free, about 3 s). Deep links also build without AI, as before.
- **Known limit:** a stored report is not invalidated when the model, prompts or config change; use
  Rebuild. (The brief's cache key covers those; extending it to valuations is a possible next step.)
- **Ask answers are rendered as Markdown** with `react-markdown` (a mainstream, test-covered library
  that does not render raw HTML), because the model writes `**bold**` and `- ` bullets and the page
  showed the raw characters. New frontend dependency: `react-markdown`.

### Stored valuations are reused for 30 days, not only the same day (2026-12-05)

Owner's report: asked for NVDA, a valuation stored the day before existed, yet a full build started.
Cause: the reuse rule above required `as_of == today`.

- **Rule now:** the newest stored valuation is reused when it is at most `reuse_max_age_days` old
  (30, `config/valuation_ai.yaml`; the owner's choice). All other conditions are unchanged.
- **Trade-off:** its price is that of the day it was built, so a month-old report shows a month-old
  price and margin of safety. The page shows the stored date; Rebuild forces a fresh build.

### A read-only MCP server (2026-12-05)

Goal: let Claude Desktop (or any MCP client) read the stored valuation reports, as a small server the owner can
study. Details in `docs/MCP.md`.

- **Read-only, and enforced by construction.** Two tools (`list_valuations`, `get_valuation_report`), one resource
  (the model config), one prompt. The HTTP client the server uses (`ReadOnlyApi`) has only `get_json`: there is no
  method that could `POST /valuation-jobs`. A test asserts every request the server makes is a GET. *Why:* a
  build costs $0.11 to $0.23 and a minute; an assistant must not be able to start one from a loose sentence. A
  write tool would need, first: a confirmation step the client shows, a spend cap per day, an idempotency rule
  (asking twice must not build twice), a separate key with only that permission, and an audit log.
- **Through the API, not the database.** Same reason as the agent: the API owns the rules (the key check, the
  JSON shape, what "latest" means), and a server reading Postgres would copy them and could drift or bypass them.
  The server needs only a URL and a key, so it can run on another machine.
- **Own small HTTP client, not the agent's `StockScoutApi`.** The agent's client imports `app.config`, which needs
  `DATABASE_URL` and reads `.env`. A server launched by Claude Desktop should need two variables. `ReadOnlyApi`
  copies the agent's pattern (error kinds, retry only what is safe, key only in a header) in about 60 lines, and
  drops POST. Cost: some duplicated retry logic.
- **stdio transport.** The client starts the server as a child process; no port, no network exposure, no server
  authentication to build. Limit: local, one client. Logs go to stderr because stdout is the protocol.
- **No paid actions, no model calls.** The server never calls Claude and never triggers a build; "no stored
  valuation" is an error that says the server cannot build one (the API's own 404 text says to POST a build, so
  the server rewrites it).
- **Only existing endpoints (owner's choice, option A).** So: one report per ticker, no ids, no history, and no
  `model_type` (the report has no structured field for it; parsing prose was rejected). Option B (new read
  endpoints for ids, history and model type) is a possible next step.
- **`mcp>=2.3,<3`, with `sse-starlette==3.0.2` pinned** because installing `mcp` upgraded starlette and broke the
  pinned FastAPI (see `docs/MCP.md`).

### An audit trail for valuation jobs (2026-12-05)

Owner's problem: "I tried GOOGL twice, got a message in the UI, the third time it worked", with no way to see
what had happened except asking Claude or reading the server log. Jobs live in memory and are lost on a restart.

- **Two tables, written by a listener.** `valuation_job` (one row per job: ticker, mode, AI, reused, status,
  last stage, start and end, cost, searches, model calls per stage, error type and message, the **full
  traceback**, and the stored report it produced) and `valuation_job_event` (one row per thing that happened:
  created, each stage, finished, interrupted, with the running cost). Query them with SQL (examples in the
  docstring of `app/services/job_audit.py`). Nothing in the app reads them back.
- **Add-on, not a rewrite (open/closed).** `valuation_jobs.py` gained one extension point: `add_listener` and
  `notify` (a `JobListener` Protocol with `job_created`, `job_stage`, `job_finished`). The audit is a listener
  (`JobAudit`) that registers at startup through FastAPI's `lifespan`. Edits to existing code: the hook in
  `valuation_jobs.py` (about 40 lines), `_run` and the reused branch in the router (they now announce the end and
  keep the exception), and `main.py` (`lifespan=audit_lifespan`). The next behaviour of this kind (a metric, a
  notification) is another listener, not another edit. *Not zero change, and not possible to be:* something has
  to tell the listener the job ended and why.
- **A failing audit never breaks a job.** `notify` catches and logs a listener's exception and goes on to the next
  listener. Tested: a listener whose write raises, and a job that still finishes and is recorded.
- **Restarts.** At startup, rows still `running` are marked `interrupted` (with an event and the cost and stage they
  had reached), because nothing is running them. This assumes one API process, as the project runs today.
- **Times come from the database's clock** (`now()`), not Python's. The first version stamped `started_at` in
  Python and compared it with `valuation_report.created_at` (the database's clock) to find the job's report: the
  Docker database and the host differ by seconds, and the report was not found. Found by the test.
- **`report_id`** is the newest stored report of the ticker saved since the job started (for a reused job, the one it
  showed). It is a best match, not a foreign key written by the build itself, because that would have meant
  changing the build.
- **Not recorded:** requests refused before a job exists (wrong key, bad ticker, "the Claude step is off"); what
  the caller customized (price, assumptions); jobs of other API processes. The page can show `done` a few
  milliseconds before the audit row says so (the final write follows).
- **Cost:** two small database writes per stage change, on the event loop (a few milliseconds each). The DB layer is
  sync throughout, and a job has four stages at most.

### The 10-K a valuation downloads is stored; the brief needs a valuation, not a screen (2026-12-05)

Owner's decisions: "If we already download the 10-K then we must also store it in the database, and the
brief feature should be only for companies that went through the valuation process." The old rule (ingest
and brief only for companies "active" in a theme screen) was left over from the theme-screener product.

- **The valuation stores the 10-K it downloads.** With the Claude step, if the company's 10-K is not stored
  (or was embedded by another model), `valuation_service._download_and_store` ingests it (the same
  `filing_service.ingest_latest_10k` the brief uses: sections, chunks, embeddings, `filing` and
  `filing_chunk` rows) and the research agent then searches the stored copy through pgvector. A company that
  is not in the database (any SEC-listed ticker) gets a `company` row from SEC's ticker list first. If the
  download, parse or SEC call fails, the research falls back to the in-memory copy or the web, as before:
  storing never stops a report. Measured on NVDA, live: first ingest 24.7 s (download, embed, store; 170
  chunks), second 0.46 s. A valuation **without** the Claude step downloads no 10-K (it reads SEC's figures
  only), so it stores none.
- **Ingest no longer needs a screen.** `ingest_latest_10k` dropped the "active in a theme" check; any company
  the database knows can be ingested. A company with a stored valuation but no row (the arithmetic report adds
  none) is added from SEC's list by `filing_service.ensure_company`. A ticker with neither is unknown.
- **A brief needs a stored valuation.** `brief_service._prepare` and the profile service refuse with
  `ValuationRequiredError` (409, "Build its valuation first") when `valuation_report` has no row for the
  ticker. The brief's steps are now filing, financials, brief (no screen step). The old screen result is not
  consulted anywhere on this path. The Ask agent's `get_valuation` builds and stores the free arithmetic
  valuation when none exists, which also satisfies the rule.
- **Ask.** The suggested questions are built from the companies that have a stored valuation, and relate the
  10-K to the valuation ("What are the main risks in NVDA's 10-K, and does its valuation account for them?").
  With no stored valuation there are none and the page says why. The agent's prompt: rule 4 now says brief =
  valuation, then ingest, then brief; a new rule 9 says a combined question needs both tools and must say
  which statement comes from which source.
- **Not done, on purpose:** the screening code, the theme tools of the agent (`list_themes`, `screen_theme`,
  `get_company_score`), `GET /companies` and its theme list are still there, with their tests (removing them is
  a separate, explicit step, as decided on 2026-12-04). `data/eval/agent_questions.yaml` was updated for the new
  flow and gained two combined 10-K and valuation questions; **it has not been run against the real model**
  (it costs tokens), so whether the agent follows the new rule 4 and 9 is not measured.
- **Existing valuations** made before this change have no stored 10-K until a brief or a new AI valuation
  stores it; asking for the brief of NVDA does that (verified live for the ingest).
- **Trade-off:** more rows (a 10-K is about 170 to 280 chunks of 1,500 characters with a vector each) for every
  company valued with the Claude step, and a company row for it. Nothing deletes them.

### Planet Labs: two data bugs, and a limit that is not a bug (2026-12-04)

Report: "At $12.19, the market cap of Planet Labs PBC cannot be computed (no share count)."

- **Bug 1: the cover-page share count.** SEC's company-facts API leaves out any value that carries a
  dimension. A company with several share classes (PL: Class A and Class B) reports its cover-page count
  once per class, each with the class as a dimension, so that API has **no** `dei:EntityCommonStock
  SharesOutstanding` for it (and PL's balance-sheet count stops in 2021). Fix: when the company-facts data
  has no cover count, the report reads it from the newest 10-Q or 10-K itself, from the inline XBRL
  (`services/cover_shares.py`): a count without a class dimension is the total; otherwise the classes'
  newest counts are added up. Nothing is guessed: a figure that is not a plain number is skipped, and with
  nothing readable the count stays missing, as before. The report says where the count came from, with
  each class. Real PL: 363,847,989 shares (Class A 340,354,193 + Class B 23,493,796), 10-Q filed
  2026-09-03; market cap $4.4 billion. Costs two extra SEC requests, only for such companies.
- **Bug 2: debt tags.** PL's only debt is convertible notes (`us-gaap:ConvertibleNotesPayable`,
  $448.3M), a tag the configured debt lists did not have, so debt, and with it net cash (A7), was
  missing. Added `ConvertibleNotesPayableCurrent` to the current-debt list and
  `ConvertibleNotesPayableNoncurrent`, `ConvertibleLongTermNotesPayable` and `ConvertibleNotesPayable`
  as last resorts of the long-term list (`config/valuation_history.yaml`). Real PL: net cash 0.417
  billion. Known risk, as for `LongTermDebt`: a company that reports a total and a current part under
  these tags could be double counted.
- **Not a bug: A1, A2 and A3 stay unset for PL.** Its owner earnings are negative or near zero (the
  last three fiscal years average about -0.075 billion) and its FCF was negative in 4 of the last 5
  years, so there is no positive cash-flow base to project and no growth rate to compute. The rules
  refuse to invent one ("supply a value, with a reason, to continue"), so there is no base, bull or bear
  DCF for PL until the caller supplies A1 and A2 (the page's overrides box). A `$` was also missing from
  the market cap in this incomplete-ledger sentence; fixed.
- **Open policy question for the owner:** what the report should do for a company with no positive
  owner earnings (options: keep refusing and show the market cap and the reverse DCF; let the AI step
  propose A1 and A2 with written reasons; or a documented fallback such as revenue-based scenarios).

### The revenue-margin model (2026-12-04)

Owner's choice for a company with no positive cash flow (Planet Labs): "Option 3", the model the
reference PL report uses. The rule is in `docs/SKILL.md`; the numbers are in `config/valuation_model.yaml`
(`margin_model`). Decisions made while building it:

- **One engine, two models.** `DcfInputs` got two optional fields (`margin_start`, `margin_end`); when
  `margin_end` is set `a1` is revenue_0 and FCF_t = revenue_t × margin_t. Everything after the
  projection (PV, TV, net cash, per share, scenarios, reverse DCF, E[V], decision rules, Graham)
  is the same code, which is what "everything downstream is unchanged" means in practice. The cash-flow
  model's behaviour did not change: all earlier tests pass unmodified (except the debt test below).
- **Switch rule:** TTM FCF (OCF − CapEx) ≤ 0, or FCF negative in 3 or more of the last 5 fiscal years;
  the report states which fired. `model` ("auto", "cash_flow", "revenue_margin") on the request forces
  one (used by tests and as an escape hatch).
- **Ledger A1–A8.** The spec lists A1–A7; A7 was read as net cash with the convertible notes counted as
  debt (the old A7, and the golden input "net cash 366.8M"), and shares became **A8**. The cash-flow
  model keeps A6 shares, A7 net cash. The margin model has its own ranges (`margin_model.ranges`).
- **Scenario defaults.** "Growth −10 / +10 points" is applied to both A2 and A3, with margins 5% / 25%.
  A scenario can override A2, A3, A6.
- **The golden test: what reproduces and what does not.** From the spec's inputs the base value per share
  is **6.302** (it equals 6.30 with 359.594M shares, Planet's diluted weighted-average count in SEC's
  data: the spec gives no share count, so this is inferred), and the reverse DCF gives growth 28.2% and
  margin 28.3% at a price of about $11.64 (the spec gives no price). **Bear and bull do not reproduce from
  the stated defaults:** they give bear 1.40 and bull 21.29, against the reference's 1.20 and 21.41. The
  reference's bear is reached with growth 10% then 0% and a 5% margin (1.197), so its scenario inputs were
  hand-chosen; its bull has no natural inputs I could find. The test asserts what is reproducible and
  documents the rest. **Open question for the owner:** the reference's exact bear and bull inputs.
- **Debt.** A reported total is used when present (`DebtLongtermAndShorttermCombinedAmount`,
  `DebtInstrumentCarryingAmount`); current + long-term is the fallback and the cross-check (the
  `debt_mismatch` anomaly now compares the two and says the total is used). **Consequence for Tesla:** its
  reported total (16.445 in the test data) is larger than current + long-term (10.418), so net cash falls
  by about 6 billion, about 0.4% of its equity value, and no longer equals the reference's 35.029. The
  golden tests feed values as overrides, so they are unaffected.
- **Presentation.** MoS = (value − price) / value is always shown, negative when the price is above the
  value; with a non-positive base value it is "not meaningful". A terminal-value share over 100% (the
  early years burn cash) is shown as such.
- **AI step.** The research and assumptions prompts no longer hardcode what A1–A7 mean; the request
  carries the model, the definitions, units and which ids may be adjusted or set per scenario.
- **Real Planet Labs (free path, 2026-12-04):** A1 0.378 (the reference: 0.3783), net cash 0.417 (the
  reference: 0.3668), starting margin −10.0% (the reference: −10.3%), A2 16.6% (the reference: 25%),
  base $4.20, bear $1.28, bull $13.51, margin of safety −190% at $12.19. Not run with the AI step.

### Ticker suggestions come from the stored valuations (2026-12-04)

The Valuation page's ticker box and the top search bar suggested every seeded company, most of which
have no report. They now suggest only tickers with a stored valuation: `GET /valuations` returns the
newest stored valuation of each ticker (ticker, company name, dates, whether AI wrote it or the caller
customized it; never the report itself), most recently stored first, read straight from
`valuation_report`, so it changes as reports are built or deleted. The page re-reads it after every build.
Typing a ticker that is not listed still works (the box accepts any SEC-listed ticker); the list is only
a suggestion. The Brief page used the seeded-company list (a brief then needed a seeded, screened company); it now uses this list too (see 2026-12-05).

### The new report opening (2026-12-04)

The opening was rewritten to the owner's template (spec in `docs/SKILL.md`; code in
`services/report_opening.py`). Decisions where the template was silent or could not be followed:

- **Everything else in the report is unchanged.** The opening's old pieces (the map line, the market-cap
  sentence, the "% of market cap is a bet" sentence, the overview paragraph, the inline citations) are
  gone from what is printed. `flow` and `disclaimer` stay in the data but are not shown.
- **The "Verification" line is not printed.** The template says every number is in a verification
  appendix and that the scripts are saved with the report. Neither exists, so the sentence would be
  untrue. Add the line when an appendix exists. Citations are likewise dropped from the opening and have
  no appendix to go to; the Sources list at the end still has the research's URLs.
- **`{user name}`:** the server has no user name. The byline is the date, plus `opening.author` from
  `config/valuation_model.yaml` when one is set (empty by default).
- **Without the AI step** the bracketed phrases have defaults: the Graham phrase is computed from the
  margin of safety (above / right at / below 25–30%, or "the price is above the value"), the main risk is
  the bear case's name ("a cut cash flow and stalled growth", or "slower revenue growth and a lower
  margin" in the revenue-margin model), "What the company does" is the stored brief's summary if the
  company has one, and "What's special" and "Unusual event" are left out. The disclosure's relationship
  sentence is "{company} is a major partner or competitor of Anthropic".
- **In the AI step** the writer returns an `opening` object; the code recomposes the bottom line from its
  phrases. A phrase carrying a number the data does not have is **not used** (the default stays) rather
  than printed marked inside a sentence. The research gained an optional `unusual_event`.
- **"Only"** before the implied growth is used only when it is below the company's 5-year history of the
  same measure (FCF growth, or revenue growth in the revenue-margin model).
- **Step 0 follows the spec exactly** (A1 = max(3-year FCF − SBC, TTM owner earnings); growth =
  min(max(10-year revenue CAGR, 5-year operating-income CAGR), 25%); r = 9%, M = 22; Continue if the ceiling
  is above the price). It uses the ledger's own share count and net cash. If no growth rate can be
  computed (Planet Labs: negative operating income, a short history) or the share count or net cash is
  missing, the line says "not computed" and why; it never guesses. **Golden check:** the NVDA fixture is
  not in the repository, so only the formula could be checked: A1 = 147.00, 25% growth, r = 9%, M = 22 give
  an equity value of 10,827.48 billion, and 450.13 per share is that over 24.054 billion shares (no net
  cash), 3.1× a price near 145. The fixture's own A1_ceiling, shares and net cash could not be checked.
- **A data fix found on the way:** NVIDIA's newest 10-Q tags its current marketable securities
  `DebtSecuritiesCurrent` (34.1 billion), not `MarketableSecuritiesCurrent` (which stops a year earlier),
  so its net cash read −10.9 billion; the tag is now counted and net cash is +23.2 billion.
- **Open item (not changed):** NVIDIA's report without the AI step has an incomplete ledger: A2 needs the
  5-year FCF growth, which "cannot be computed (a value is missing or not positive)". The AI step fills it
  in as a model adjustment. Whether that is a data gap or a real feature of the series is not yet known.

### Research validator trusts the model's argument types (2026-12-04, GOOGL): fixed 2026-12-05

**Status: fixed** with options A, C and G below, and part of F (the job error now carries the job id and
points at the log). `app/schemas/research.py` (Pydantic, strict) checks the shape of `submit_research`
before the meaning checks run, so a nested object that arrives as text becomes a problem sent back to
the model. `_run_tool` also catches any exception and logs the raw input. Not done: B, D, E. Tests:
`tests/unit/test_report_ai_parts.py`. The original analysis follows.

Building GOOGL with the Claude step failed twice with "Something went wrong building the report" (jobs
`813f4dfc...` at 12:43:37 and `9e984465...` at 12:44:24), then worked on the third attempt. Every HTTP call
in the failed runs returned 200.

- **Evidence:** both tracebacks end in `validate_research` (`app/services/report_research.py`), called when the
  model submits its final answer: `moat.get("rating")` (line 338) and `business.get(key, "")` (line 318), each
  with `AttributeError: 'str' object has no attribute 'get'`.
- **Root cause:** the model sent a nested field (`moat`, then `business`) as a string instead of an object. The
  API does not enforce the tool's schema on the model's input, and the validator assumes the declared types. The
  loop's retry path handles a returned list of problems, not an exception, so the exception ended the job. It
  looked random because the model's output is not deterministic; the third attempt sent well-typed objects.
- **Contributing:** the user-facing message hides the cause; research is cached only after a valid submission, so
  both failed runs threw away their research (about $0.11 + $0.08 = $0.19); the raw bad input was not logged
  (what the string contained is unknown); offline tests cannot catch it, because the fake model always sends a
  valid object.
- **Fix options, not applied:** (A) type-check each field inside `validate_research` and return a problem, so
  the error goes back to the model in the normal retry turns; (B) accept a string that parses as the expected
  JSON object; (C) catch any exception in the submit step and return it as an error result; (D) strict tool
  input on the provider side, if this model supports it together with server tools (not verified); (E) cache the
  research as soon as it validates, or retry the stage once; (F) return a specific error on the job; (G) log the
  raw input on failure and count failed jobs. Recommended first: A, C and G, then F. Tests to add: a fake model
  that submits `moat`, `business` and `risks` with the wrong types, then a valid answer.

### The product is three features; the theme screener and everything around it is removed (2026-12-05)

Owner's decision: "Everything that is not supporting these 3 should be deleted from the code ... I want to
focus on the minimal product, and minimal code that supports this product":
**Valuation** (build a valuation), **Brief** (only for companies with a built valuation), **Ask** (questions
about the stored 10-K, the stored valuation and the brief). Done on the branch `remove-legacy-screener`.

- **Who writes the 10-K.** Only the valuation. Building it with the Claude step stores the 10-K with its chunks
  and SEC's structured figures (`valuation_service._download_and_store`, `_store_figures`; the figures are
  refreshed on every AI valuation so a new quarter is picked up). The brief and Ask **never download**: the
  brief refuses (409) without a stored valuation and (404) without a stored 10-K, and says to build the
  valuation with AI analysis. The Brief page's "fetch the 10-K and retry" button and the agent's `ingest_10k`
  tool are gone. Consequence: a valuation built without the Claude step has no 10-K, so no brief for it.
- **Removed.** The theme screener (`/themes`, scoring, tagging, the seed lists in `data/themes` and
  `data/universe`, `config/scoring.yaml`, `seed_universe`), the market-data providers that fed it (Alpha Vantage,
  Yahoo fundamentals, the fixture; only the price provider stays), `GET /companies`, `/score`, `/profile`,
  `/filings/ingest`, `/filings/search`, `/financials` and `/financials/ingest`, the agent's four theme and ingest
  tools (Ask has `get_valuation` and `generate_brief`), the company list in the web page, the retrieval-tuning
  scripts and their evaluation data (`eval_retrieval`, `tune_*`, `fetch_filing_html`, `retrieval_eval`,
  `data/eval/*` except the agent questions), and their tests (about 118 of the 598).
- **Database.** Migration `0009` drops `screen_result`, `fundamentals_snapshot`, `company_theme_tag`, `theme` and
  `company.is_active`. **Destructive**: those rows are deleted. The downgrade recreates the empty tables.
- **Not done / open.** `docs/RAG.md`, `docs/STUDY_PLAN.md`, `docs/YOUR_TURN.md`, `docs/LEARNING.md`, `docs/SKILL.md`
  (the theme-era parts), `docs/IDEAS.md`, `kickoff_prompt.md` and the older entries of this file and of
  `docs/guide.html` still describe the removed features as history; only `README.md`, `CLAUDE.md`,
  `docs/AGENT.md` and `docs/FRONTEND.md` were brought up to date, and the README is checked by a test. Ask
  has no tool to search the 10-K freely (only the brief's five sections); a search tool would be a small
  addition if the brief proves too narrow. The agent's live evaluation was not re-run.

### Fail fast: no paid step when a fact is missing (2026-12-05)

Found on Oracle: its debt was tagged `NotesPayableCurrent` and `LongTermNotesAndLoans` (added to
`config/valuation_history.yaml`), net cash was missing, the ledger was incomplete, there was no DCF, and the
Claude step still spent $0.22. Owner: a half-baked report paid for by many users would be a bad outcome.

- **Rule.** `valuation_service._missing_facts`: before the Claude step starts (before any cost and before the
  10-K download), the free arithmetic runs once. If a *fact* is missing, `DataIncompleteError` (422) ends the build
  with a message that names it and says nothing was spent. Facts are the ledger rows the assumptions call never
  adjusts: shares (A6) and net cash (A7) in the cash-flow model; revenue (A1), net cash (A7), shares (A8) and
  today's margin in the revenue-margin model; plus the price. Judgment rows (growth, discount rate, multiple,
  year-10 margin) do not stop it, because the model fills those (the NVIDIA capex gap is one).
- **The free build is unchanged:** it returns the incomplete report, which shows what is missing at no cost.
- **Not done:** the preflight is a check, not a repair: the tag list still grows company by company, and a gap now
  shows as a refusal until the config is fixed. An offline sweep of well-known companies' tags to find gaps before
  users do was not built. The job audit records the refusal like any failed job.


### Munger's test in the opening (2026-12-06)

Owner: Graham's 25-30% margin of safety alone makes a good business at a fair price read as "not a
bargain"; Munger pushed Buffett toward buying good businesses at fair prices, not only discounted ones.

- **Rule.** The bottom line now states, after the margin of safety: "Munger's test, buying at or below the
  value: met | not met, the price is X% below | above the value." The value is the report's "value per share
  under my assumptions". Met when the price is at or below it (or within `fair_value.tolerance` above it,
  default 0, in `config/valuation_model.yaml`). Code writes the sentence (`munger_sentence`), not the model, so
  the number validator is untouched and the wording never says "fair value" (the old guard in the tests).
- **Not changed:** the Graham phrase, the 30% discount in `inversion.max_buy_fraction` and the Step 7 decision
  rules still use Graham's threshold; only the opening states Munger's test. The test measures price against
  value only: it does not judge whether the business is good (the moat rating does that), so a no-moat company
  can pass it. Making the required discount depend on the moat was not built.
