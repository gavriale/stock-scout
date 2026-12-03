# The web page

A single-page app in `frontend/`: React 19, TypeScript, Vite. The backend serves the built files at
`/ui`, so there is one thing to deploy and no cross-origin setup.

You are not expected to read or change this code; Claude builds and maintains it. This file is
here so the pieces are findable.

## Layout

| File | Role |
|---|---|
| `frontend/src/api.ts` | The only place that calls the backend. Types mirror `app/schemas/agent.py`; turns HTTP failures into short messages. |
| `frontend/src/App.tsx` | The shell: top bar (brand, ticker search, API docs link), left sidebar, and the page for the current route. |
| `frontend/src/nav.ts` | Pages are addressed by the URL hash (`#/`, `#/briefs`, `#/briefs/PL`, `#/valuation`, `#/valuation/TSLA`, `#/ask`, `#/settings`), so no router library. |
| `frontend/src/session.tsx` | The API key (kept in localStorage) and the company list, shared by every page. |
| `frontend/src/Dashboard.tsx` | The home page. `summarize` is a pure function behind the numbers; the rest loads the latest screen of every theme. |
| `frontend/src/Settings.tsx` | Where the API key is entered. |
| `frontend/src/icons.tsx` | Line icons and the theme illustrations, drawn in code (no icon library). |
| `frontend/src/BriefPanel.tsx` | Get a brief: ticker box with suggestions, checks for a stored brief (free), shows the confirm step with the steps and token estimate when none is stored, builds on click. |
| `frontend/src/BriefView.tsx` | Renders a brief: sections, claims, each claim's sources with the quoted passage, gaps, disclaimer. |
| `frontend/src/ValuationPanel.tsx` | The Valuation page: ticker, full or short version, optional price and assumption overrides (JSON); builds the report (no model tokens), shows it, and downloads the Markdown version. |
| `frontend/src/ValuationView.tsx` | Renders the report document: the opening, each step's blocks (what we do, why, formula, substitution, result, tables, pitfall, next), glossary, sources. Cells and lines carry `**bold**` and `code` only. |
| `frontend/src/AskPanel.tsx` | Ask the agent: request box, running clock, answer, steps, token usage. |
| `frontend/src/testing.ts` | Test helper: a fetch router that fails on any request nobody registered. |
| `frontend/src/styles.css` | The design system: warm off-white, white bordered panels, near-black buttons, grey tags, tinted theme cards; light and dark through CSS variables; the sidebar becomes a strip under 860 px. The look follows the Claude Console layout. |
| `frontend/src/App.test.tsx`, `BriefPanel.test.tsx`, `Dashboard.test.tsx` | Tests with the network mocked: the agent form's states and errors; stored brief opens free and never offers a build; confirm step before any spend; cancel; build and cost report; extractive mode; unknown ticker; failed build; suggestions; the dashboard's numbers and theme cards; a never-screened theme; navigation, search and deep links. |
| `frontend/vite.config.ts` | Serves under `/ui/`; in development forwards `/agent`, `/themes`, `/companies`, `/health` to port 8000. |
| `app/main.py` | `create_app` mounts `frontend/dist` at `/ui` when it exists. |
| `Dockerfile` | A Node stage builds the page; only the built files are copied into the API image. |

## Run it

- With the stack: `docker compose up --build`, then http://localhost:8000/ui/.
- While changing it: `cd frontend && npm install && npm run dev`, then http://localhost:5173/ui/.
- Checks: `npm run typecheck`, `npm test`, `npm run build`.

## How "Get a brief" flows

1. `GET /companies/{ticker}/profile` (free: never calls the model, never writes).
2. State `stored`: the brief comes back in the same response and is shown. Done, nothing spent.
3. State `missing`: the page shows `steps_needed` and `estimated_*_tokens`; the person clicks Build.
4. `POST /companies/{ticker}/profile` runs the missing steps in order and returns the brief plus
   `steps_run`. The page reports the tokens the brief step used.

The backend decides everything here (`app/services/profile_service.py`); the page only asks and
shows.

## How the valuation report flows

1. The page sends `POST /companies/{ticker}/valuation?mode=full|short` with the optional price and
   overrides in the body. No model is called; it reads SEC and the price provider.
2. The answer is the report as a document (`steps` made of `blocks`, each with formatted text lines and
   tables). The page only lays it out; every number was computed by the backend.
3. "Download Markdown" asks the same endpoint with `format=markdown` and saves the text.
4. A rejected override (outside its usual range without a written reason) comes back as 422 with the
   reason, which the page shows.

## How an agent request flows

The page sends `POST /agent/ask` with `{question}` and the `X-API-Key` header, waits for the whole
run, then shows `answer`, `tool_calls` (the steps) and the token counts. HTTP 401/403 becomes "the
server rejected the API key"; other errors show the backend's own message; a network failure says
the server could not be reached.

## What it does not do yet

- No progress while the agent works (only a clock). Streaming the steps needs a streaming endpoint
  in the backend first.
- The dashboard shows each theme's latest stored screen but cannot run one; screening is still the API (`POST /themes/{slug}/screen`).
- No per-company page with charts yet.
- No "rewrite this brief" button: a stored brief is only replaced when its inputs change.
- The API key is a single shared secret typed into the page and kept in the browser. Real login
  replaces this when authentication is built.
- No cancel button: leaving the page does not stop a run the server has started, and it still
  costs tokens.

## Testing note

Node 25 ships its own experimental `localStorage` that breaks jsdom's. `src/setupTests.ts` installs
a plain in-memory one for tests.
