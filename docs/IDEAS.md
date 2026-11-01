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
