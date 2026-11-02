# The web page

A single-page app in `frontend/`: React 19, TypeScript, Vite. The backend serves the built files at
`/ui`, so there is one thing to deploy and no cross-origin setup.

You are not expected to read or change this code; Claude builds and maintains it. This file is
here so the pieces are findable.

## Layout

| File | Role |
|---|---|
| `frontend/src/api.ts` | The only place that calls the backend. Types mirror `app/schemas/agent.py`; turns HTTP failures into short messages. |
| `frontend/src/App.tsx` | The screen: API key, request box, Ask button with a running clock, answer, steps, token usage. |
| `frontend/src/styles.css` | Light and dark themes through CSS variables. |
| `frontend/src/App.test.tsx` | Tests with the network mocked: disabled states, answer and steps, step limit, rejected key, backend error, unreachable server, remembered key. |
| `frontend/vite.config.ts` | Serves under `/ui/`; in development forwards `/agent`, `/themes`, `/companies`, `/health` to port 8000. |
| `app/main.py` | `create_app` mounts `frontend/dist` at `/ui` when it exists. |
| `Dockerfile` | A Node stage builds the page; only the built files are copied into the API image. |

## Run it

- With the stack: `docker compose up --build`, then http://localhost:8000/ui/.
- While changing it: `cd frontend && npm install && npm run dev`, then http://localhost:5173/ui/.
- Checks: `npm run typecheck`, `npm test`, `npm run build`.

## How a request flows

The page sends `POST /agent/ask` with `{question}` and the `X-API-Key` header, waits for the whole
run, then shows `answer`, `tool_calls` (the steps) and the token counts. HTTP 401/403 becomes "the
server rejected the API key"; other errors show the backend's own message; a network failure says
the server could not be reached.

## What it does not do yet

- No progress while the agent works (only a clock). Streaming the steps needs a streaming endpoint
  in the backend first.
- No screening table or company charts yet.
- The API key is a single shared secret typed into the page and kept in the browser. Real login
  replaces this when authentication is built.
- No cancel button: leaving the page does not stop a run the server has started, and it still
  costs tokens.

## Testing note

Node 25 ships its own experimental `localStorage` that breaks jsdom's. `src/setupTests.ts` installs
a plain in-memory one for tests.
