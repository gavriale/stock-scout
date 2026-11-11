# Ideas (beyond current scope)

Things worth considering later, out of scope for the current slice plan in
`kickoff_prompt.md`.

- Switch from `pip` + `requirements.txt` to `uv` once comfortable with
  Python packaging basics — faster installs, lockfile support.
- Structured JSON logging with request-correlation ids, once there's a
  multi-step request flow (the agent, in particular) worth tracing that
  way.
- Revisit Postgres+pgvector vs. a dedicated vector DB if embedding volume
  or query patterns ever outgrow it.
- Confirm with a real personal Alpha Vantage API key whether
  BALANCE_SHEET/CASH_FLOW are genuinely free-tier or premium-only — the
  shared MCP connector's key returned an ambiguous "premium endpoint"
  message on one call during Slice 1 that wasn't fully conclusive.
- Keep every version of a brief instead of replacing it on refresh, so two
  prompt versions can be compared side by side.
- Run the integration tests against their own database, so they can never delete
  data you ingested by hand.
- A second pass that asks a model to check each claim against its cited
  sources (a faithfulness check), as a step after the cheap citation check.
- Compare this year's and last year's 10-K *text* (Item 1A, Item 7) for
  "what changed", not just the XBRL numbers.
- Slice 5 (theme heat index + history) was dropped by decision on 2026-10-30: it is not part of the core flow. The Slice 6 agent has four tools (screen_theme, get_company_score, ingest_10k, generate_brief). If revisited, it needs a daily-prices method on MarketDataProvider (Alpha Vantage free tier: 25 requests/day, about 1 per ticker).
- `POST /agent/ask` so the agent is reachable from a phone or a web page, once
  authentication and per-user limits exist (it spends money and writes data).
- Authorization at the tool level: read tools for everyone, write tools
  (`screen_theme`, `ingest_10k`) for admins, with confirm-before-write.
- Conversation memory: a LangGraph checkpointer keyed by a conversation id.
- Hosted tracing (LangSmith) as an alternative to the JSON-lines files.
- Run the agent eval repeatedly and track pass rates per prompt version.
- Read the latest 10-Q's text as well (its MD&A and risk-factor changes), not only its
  figures. The ingestion pipeline already handles sections and chunks; it needs a second
  filing per company and a rule for which one a search should use.
- A standalone latest quarter (the 3 months alone) next to the year to date, and a
  quarter-on-quarter comparison. The 10-Q payload already contains these periods.
- Check for a newly filed quarter on a schedule instead of only when the financials ingest
  is run.

## Scope update, 2026-11-11: evaluate any SEC-registered company, not only theme names

Decided, not built. The current slices stay as planned; this is the direction after the brief slice and the Buffett lens.

- **Two modes.**
  1. *On-demand evaluation of any ticker:* resolve the ticker to a CIK, fetch the latest 10-K and
     its XBRL facts from EDGAR, evaluate. Cache by **accession number**, so a filing is fetched,
     parsed and judged once and a new filing is picked up automatically.
  2. *Full-market funnel:* deterministic XBRL criteria over SEC's **bulk company-facts data**
     (`companyfacts.zip`, refreshed nightly) for every registrant, then LLM / 10-K judgment only on the
     survivors. The cheap numeric pass narrows thousands of companies to a short list, so
     model spend scales with survivors, not with the market. Needs a retrieval-style eval of the funnel
     itself: do known-good companies survive the numeric pass?
- **Themes become an optional tag/filter**, not the universe. A company can carry zero, one or
  several themes; the funnel and on-demand mode work without any.
- **Rubric design flag: sectors the generic criteria do not fit.** Banks and insurers (no
  gross margin or capex in the usual sense, leverage is the business), REITs (earnings are distorted by
  depreciation; FFO matters) and utilities (regulated returns, heavy debt by design) need
  *sector-specific criteria* or an explicit **"not covered" result**. Never score them with the
  generic rubric and present the number as comparable. Decide this per criterion when the rubric is written,
  keyed on SIC code from the submissions data.
- **Out of scope for now: foreign filers** (20-F / 40-F). Different forms, often IFRS rather than
  US-GAAP tags, so the 10-K and XBRL assumptions do not hold. Return "not covered".
- **Small caps raise the cost of missing data:** thin or absent XBRL tags, late filings, shell
  companies. Keep the rule that missing data is represented as missing, and have the funnel report how many
  companies it could not evaluate and why, not just how many passed.

## Parked: the Buffett lens (rubric from the Berkshire letters)

**Status: parked, not deleted.** Everything built so far is on the branch `feature/buffett-letters`
(one commit). The app on the main line is as it was before it. To pick it up again:
`git checkout feature/buffett-letters` or merge it; the downloaded letters were moved out of the
repo to `../stock-scout-parked/letters/` (copy them back to `data/letters/`; they are git-ignored on
that branch); then `alembic upgrade heads` and `python -m app.scripts.ingest_letters`.
What the branch holds: a polite downloader, loaders and chunker for the 48 letters, a dev-only
`letter_chunk` table (its own Alembic branch), dev search and keyword endpoints behind
`ENABLE_LETTER_CORPUS`, an eval script, and `data/rubric/buffett_draft.yaml` (the draft rubric,
evidence cited by chunk id).

- **The 14 criteria (owner's, in order).** Business quality: 1 understand how it makes money;
  2 durable competitive advantage (moat); 3 products still needed in 10-20 years; 4 ability to
  reinvest earnings and compound capital (ROE / ROIC); 5 consistent, predictable cash flows;
  6 not dependent on favourable market conditions (cyclicality). Red flags: 7 debt / fragility,
  especially with unpredictable earnings; 8 needs constant capital just to maintain its position;
  9 aggressive or misleading accounting, cash flow vs reported earnings; 10 dilution; 11 poor
  acquisitions / capital allocation; 12 management I can trust. Price: 13 intrinsic value estimate
  and margin of safety; 14 great business vs just a cheap stock (derived, not a separate test).
- **The five that matter most: 2, 4, 7, 9, 12.** 2 (moat) and 4 (return on capital) carry the highest
  weights among the scored criteria. **7, 9 and 12 are vetoes, not weights:** a "not met" caps the
  overall result at no-action; a veto that cannot be decided (the usual case for 12) is shown as an
  **open flag**, caps the result at "watch", and is never silently a pass.
- **Process habits, not scored:** circle of competence (a user-config list of industries matched
  by SIC code, not an LLM call), inversion (a "how could I lose money permanently" section from
  Item 1A chunks), the scorecard as the checklist, patience ("no action" is a valid, expected
  output), intellectual honesty (record the thesis and what would break it; later).
- **Production runs from the rubric file alone.** The letters are copyrighted and exist only in
  development, to help write and check the rubric. The production app never reads, stores or
  serves letter text; the rubric file (criteria, tests, thresholds) is the only artifact that
  ships. The chunk ids in the rubric are for verification in development only.
- **Per-criterion judging with deterministic aggregation.** Each criterion gets its own verdict
  (met / partly met / not met / needs human judgment / not covered) from its own tests: XBRL facts
  where testable, a focused model judgment over cited 10-K passages where partly testable, and
  "needs human judgment" where the filing cannot decide. The model never produces the overall
  result: scores, vetoes and caps are computed by plain code from the verdicts, with weights and
  thresholds in config. Untestable criteria are excluded from the score and shown as a range, not
  counted as pass or fail. An eval of the judging comes from decisions Buffett describes in the letters.
- **Scope idea: any SEC filer** (see the scope update above): on-demand evaluation of any ticker, and
  a full-market funnel where deterministic XBRL criteria run over the SEC bulk company-facts data
  first and model judgment only runs on survivors. Banks, insurers, REITs and utilities need
  sector-specific criteria or a "not covered" result; foreign 20-F/40-F filers are out of scope.
- **Constraints.** Copyright: the letters stay out of git, out of the Docker image and out of
  anything the production app serves; the rubric paraphrases ideas and cites by year and chunk id,
  with no long quotes. The output is research leads, **not investment advice**.
- **Open decisions waiting for the owner:** the valuation approach for criterion 13 (four options in
  the draft rubric); weights and thresholds; strict vs tolerant wording for criterion 5; whether to
  adopt the three proposed extras (pricing power, buybacks only below intrinsic value, low-cost position).
