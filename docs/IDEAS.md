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
