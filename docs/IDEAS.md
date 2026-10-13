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
