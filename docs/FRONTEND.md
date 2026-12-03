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
| `frontend/src/nav.ts` | Pages are addressed by the URL hash (`#/valuation`, `#/valuation/TSLA`, `#/settings`), so no router library. |
| `frontend/src/session.tsx` | The API key (kept in localStorage) and the company list, shared by every page. |
| `frontend/src/Settings.tsx` | Where the API key is entered. |
| `frontend/src/icons.tsx` | Line icons and the theme illustrations, drawn in code (no icon library). |
| `frontend/src/ValuationPanel.tsx` | The Valuation page: ticker, full or short version, optional price and assumption overrides (JSON); builds the report (no model tokens), shows it, and downloads the Markdown version. |
| `frontend/src/ValuationView.tsx` | Renders the report document: the opening, each step's blocks (what we do, why, formula, substitution, result, tables, pitfall, next), glossary, sources. Cells and lines carry `**bold**` and `code` only. |
| `frontend/src/testing.ts` | Test helper: a fetch router that fails on any request nobody registered. |
| `frontend/src/styles.css` | The design system: warm off-white, white bordered panels, near-black buttons, grey tags, tinted theme cards; light and dark through CSS variables; the sidebar becomes a strip under 860 px. The look follows the Claude Console layout. |
| `frontend/src/App.test.tsx`, `ValuationPanel.test.tsx` | Tests with the network mocked: the app opens on the valuation form; only Valuation and Settings are in the sidebar; an old link falls back; the key is remembered; a report renders with its tables and bold cells; the short version; overrides sent and invalid ones refused; the server's rejection shown; deep link; Markdown download. |
| `frontend/vite.config.ts` | Serves under `/ui/`; in development forwards `/companies` and `/health` to port 8000. |
| `app/main.py` | `create_app` mounts `frontend/dist` at `/ui` when it exists. |
| `Dockerfile` | A Node stage builds the page; only the built files are copied into the API image. |

## Run it

- With the stack: `docker compose up --build`, then http://localhost:8000/ui/.
- While changing it: `cd frontend && npm install && npm run dev`, then http://localhost:5173/ui/.
- Checks: `npm run typecheck`, `npm test`, `npm run build`.

## How the valuation report flows

1. The page sends `POST /companies/{ticker}/valuation?mode=full|short` with the optional price and
   overrides in the body. No model is called; it reads SEC and the price provider.
2. The answer is the report as a document (`steps` made of `blocks`, each with formatted text lines and
   tables). The page only lays it out; every number was computed by the backend.
3. "Download Markdown" asks the same endpoint with `format=markdown` and saves the text.
4. A rejected override (outside its usual range without a written reason) comes back as 422 with the
   reason, which the page shows.

## What it does not do yet

- No overrides form: assumption overrides are entered as JSON in a collapsed box.
- The model-written parts of the report (what it means, company-specific pitfalls, research) are
  empty until that step exists.
- The briefs, the agent and the screening dashboard are not in the page any more (the backend routes
  still exist).
