# The web page

A single-page app in `frontend/`: React 19, TypeScript, Vite. The backend serves the built files at
`/ui`, so there is one thing to deploy and no cross-origin setup.

You are not expected to read or change this code; Claude builds and maintains it. This file is
here so the pieces are findable.

## Layout

| File | Role |
|---|---|
| `frontend/src/api.ts` | The only place that calls the backend. Types mirror `app/schemas/valuation.py`; turns HTTP failures into short messages. |
| `frontend/src/App.tsx` | The shell: top bar (brand, ticker search, API docs link), left sidebar, and the page for the current route. |
| `frontend/src/nav.ts` | Pages are addressed by the URL hash (`#/valuation`, `#/valuation/TSLA`, `#/brief/TSLA`, `#/ask`, `#/settings`), so no router library. |
| `frontend/src/session.tsx` | The API key (kept in localStorage), the company list (the Brief page's suggestions) and the **stored valuations** (`GET /valuations`: the Valuation page's and the top search bar's ticker suggestions), shared by every page. `refreshValuations()` re-reads the list after a report is built. |
| `frontend/src/BriefPanel.tsx` | The Brief page (only for a company that has a stored valuation; the ticker list is the stored valuations, and the server's 409 "Build its valuation first" is shown as is): ticker, builds the cited brief from `POST /companies/{ticker}/brief` and shows each section with its citations (open one to read the retrieved 10-K passage). If the server has no stored 10-K (404) it offers to fetch it (`filings/ingest`, then `financials/ingest`) and retry. |
| `frontend/src/Settings.tsx` | Where the API key is entered. |
| `frontend/src/icons.tsx` | Line icons and the theme illustrations, drawn in code (no icon library). |
| `frontend/src/ValuationPanel.tsx` | The Valuation page: ticker, full or short version, an **AI analysis** checkbox (on by default), optional price and assumption overrides (JSON). With AI on it starts a background job (`POST /valuation-jobs`) and polls it every second, showing the stages, the running cost against the cap, searches and model calls; with it off (and for deep links) it calls the plain endpoint, no model. Asking again for a ticker with a stored report at most 30 days old shows it at once with a "Showing the report stored today at ..." (or "on <date> at ...") notice and a **Rebuild with AI** button (the server decides: `reused` in the job). Downloads the Markdown version (an AI report's Markdown is read from the job, not rebuilt). |
| `frontend/src/AskPanel.tsx` | The Ask page: suggested questions that relate a stored company's 10-K to its valuation (filled with tickers from the stored valuations; none, with a hint, when there is no valuation); a question to `POST /agent/ask`; shows the answer (rendered from Markdown with `react-markdown`: bold, lists), its status, tokens and the list of tools the agent called with their arguments and outcome. |
| `frontend/src/ValuationView.tsx` | Renders the report document: the opening, each step's blocks (what we do, why, formula, substitution, result, tables, pitfall, next), glossary, sources. Cells and lines carry `**bold**` and `code` only. |
| `frontend/src/testing.ts` | Test helper: a fetch router that fails on any request nobody registered. |
| `frontend/src/styles.css` | The design system: warm off-white, white bordered panels, near-black buttons, grey tags, tinted theme cards; light and dark through CSS variables; the sidebar becomes a strip under 860 px. The look follows the Claude Console layout. |
| `frontend/src/App.test.tsx`, `ValuationPanel.test.tsx` | Tests with the network mocked: the app opens on the valuation form; only Valuation, Brief, Ask and Settings are in the sidebar; an old link falls back; the key is remembered; a report renders with its tables and bold cells; the short version; overrides sent and invalid ones refused; the server's rejection shown; deep link; Markdown download; a brief with citations and a not-supported section; fetch-the-10-K-then-retry; a `#/brief/LEU` deep link; the AI analysis job with its stage list and running cost, a failed job, the Claude step being off (503), the Markdown of a job's report, a ticker link building without AI; the Ask answer with its tool list. |
| `frontend/vite.config.ts` | Serves under `/ui/`; in development forwards `/companies` and `/health` to port 8000. |
| `app/main.py` | `create_app` mounts `frontend/dist` at `/ui` when it exists. |
| `Dockerfile` | A Node stage builds the page; only the built files are copied into the API image. |

## Run it

- With the stack: `docker compose up --build`, then http://localhost:8000/ui/.
- While changing it: `cd frontend && npm install && npm run dev`, then http://localhost:5173/ui/.
- Checks: `npm run typecheck`, `npm test`, `npm run build`.

## How the valuation report flows

1. With AI analysis off, the page sends `POST /companies/{ticker}/valuation?mode=full|short` with the
   optional price and overrides in the body. No model is called; it reads SEC and the price provider.
   With it on, it sends `POST /valuation-jobs` and polls `GET /valuation-jobs/{id}` until the job is done
   (stage, running cost, then the report).
2. The answer is the report as a document (`steps` made of `blocks`, each with formatted text lines and
   tables). The page only lays it out; every number was computed by the backend.
3. "Download Markdown" asks the same endpoint with `format=markdown` and saves the text.
4. A rejected override (outside its usual range without a written reason) comes back as 422 with the
   reason, which the page shows.

## What it does not do yet

- No overrides form: assumption overrides are entered as JSON in a collapsed box.
- The model-written parts of the report (what it means, company-specific pitfalls, research) are
  empty until that step exists.
- The screening dashboard is not in the page (the backend routes still exist). The Ask page has not been run against the real agent: it needs `ANTHROPIC_API_KEY` and the agent's tools call this API over HTTP (`AGENT_API_BASE_URL`). The
  Brief page does not show which query or method (vector or keyword) found each passage: the
  response does not carry it.

## How the brief flows

1. The page sends `POST /companies/{ticker}/brief`. With the default `BRIEF_PROVIDER=extractive` no
   model is called: each section is the retrieved passages quoted, plus stored XBRL figures.
2. A 404 means no 10-K is stored for that ticker. "Fetch the 10-K and retry" calls
   `POST .../filings/ingest` then `POST .../financials/ingest` (both safe to repeat), then asks again.
   A company that is not "active" in a screen is refused by the server (409); the page shows its message.
3. The page only lays out what came back; retrieval and citation checks are the backend's.
