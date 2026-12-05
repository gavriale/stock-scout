# The MCP server

## MCP in five lines

1. **MCP (Model Context Protocol)** is an open protocol, JSON-RPC messages over stdio or HTTP, that lets an AI
   application (the *client*: Claude Desktop, Claude Code, an IDE) use things a separate program (the *server*)
   offers.
2. A server offers three kinds of thing: **tools** (functions the model may call), **resources** (documents the
   application can attach as context) and **prompts** (ready-made requests the user picks).
3. The server *describes* each tool (name, description, argument schema). The client hands those descriptions to
   the model, and **the model decides from the description when to call a tool**. The client runs the call.
4. Write the integration once and every MCP client can use it. This differs from the function-calling in
   `app/agent/tools.py`, where the tool definitions live inside one application.
5. The server never talks to the model. It only answers the client's requests.

## What this server offers (`app/mcp_server/`)

| Kind | Name | What it does |
|---|---|---|
| Tool | `list_valuations(ticker=None, limit=10)` | The stored valuations: **one row per ticker** (the newest), most recently built first: ticker, company, `built_at`, `as_of`, `age_days`, whether the AI research step was used, whether it was customized. |
| Tool | `get_valuation_report(ticker)` | The newest stored report for a ticker as Markdown, with `built_at`, `as_of`, `age_days`, `ai_research_used`, `customized` and `truncated`. Cut at 40,000 characters (`MCP_MAX_REPORT_CHARS`); a full report is about 33,000. When cut, `truncated` is true and `note` says how much is missing. |
| Resource | `stockscout://methodology` | The text of `config/valuation_model.yaml`: default assumptions, the ranges outside which an assumption needs a written reason, the rules for switching to the revenue-margin model. |
| Prompt | `review_valuation(ticker)` | Fetch the latest report, state its date and age first, summarise the key assumptions and model, flag what is missing or estimated, no investment advice. |

**Why that resource.** It is static, so it suits a resource (an application attaches it; the model does not
need a call). It is what a model needs to judge whether a report's assumptions are reasonable ("A2 of 18% against
a 15% cap"), and it already exists in the repo, so nothing is invented. The file is self-documenting: its
comments explain each number.

**Limits that follow from the API, not from the server** (decided with the owner: use only existing endpoints):

- **One report per ticker.** The API has no history and no report id, so there is no `valuation_id` argument and
  no way to read an older report. The tool descriptions say so, so the model does not ask for one.
- **No model type** (cash-flow DCF or revenue-margin). The report has no structured field for it; it appears
  only in prose. The server does not parse prose, so it leaves the field out. The prompt tells the model to
  say "not stated" rather than guess.

## Why read-only

A valuation costs money and takes time: a full build is about $0.11 to $0.23 and 46 to 96 seconds. An assistant
that can start one on its own can spend money from a loose sentence. So:

- The server has **no tool that writes, builds or spends**. It cannot call `POST /valuation-jobs`.
- That is enforced by construction, not by a promise: `ReadOnlyApi` (`app/mcp_server/api.py`) has only
  `get_json`. There is no `post_json` to call, whatever a future tool does.
- Both tools carry `readOnlyHint=True`, so a client can skip its "allow this?" prompt or show it as safe.
- A test sends every kind of call and asserts that every request the fake API saw was a `GET`, and that none
  touched `/valuation-jobs`.
- When no report is stored, the tool error says the server cannot build one. (The API's own 404 text says
  "POST ... first"; the server rewrites it, so the model is not told to do something it cannot.)

## How a request flows

```
Claude Desktop ──stdin/stdout──▶ python -m app.mcp_server ──HTTP GET + X-API-Key──▶ Stock Scout API ──SQL──▶ Postgres
 (the model picks a tool)         (MCPServer: validates args,           (FastAPI: /valuations,                (valuation_report
                                   calls ReadOnlyApi, shapes result)     /companies/{t}/valuation/latest)       table)
```

1. Claude Desktop starts the server as a child process and talks to it over its stdin/stdout (the **stdio**
   transport). So **stdout belongs to the protocol**: nothing else may print there. All logging goes to stderr.
2. The model chooses `get_valuation_report` from its description and fills in `ticker`.
3. The server validates the arguments, then `ReadOnlyApi.get_json` calls the running API with the `X-API-Key`
   header. The server never touches the database.
4. The API reads the newest stored row and returns JSON. The server renders it as Markdown (the same renderer
   as the web page's download), adds the age, applies the size cap and returns the result.
5. On failure (API down, wrong key, unknown ticker) the server raises a tool error: the client shows the model a
   readable message with `isError`, and the server keeps running.

## Run and test it

The API must be running (`docker compose up`). From the project root, in the project's venv:

```
set MCP_API_KEY=dev-local-key            (the API's API_KEY; required)
set MCP_API_BASE_URL=http://localhost:8000   (optional; this is the default)
.venv\Scripts\python -m app.mcp_server
```

It then waits silently on stdin for a client. Try it with the **MCP Inspector**, which launches the server
and gives you a page (or a CLI) to call every tool, resource and prompt:

```
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe -m app.mcp_server
npx @modelcontextprotocol/inspector --cli --config inspector.json --server stock-scout --method tools/list
(inspector.json is the same `mcpServers` entry as the Desktop config below)
```

Offline tests (`pytest tests/unit/test_mcp_server.py tests/unit/test_mcp_server_session.py`): a fake HTTP layer
(`httpx.MockTransport`) for the happy path, unknown ticker, API down, wrong key, retry rules, truncation and "only
GET"; and one test that connects a real client session to the server in memory and lists the tools, the resource and
the prompt.

### Claude Desktop (Windows)

The project and its `.venv` are on Windows, so Desktop launches the venv's Python directly. **No `wsl` wrapper.**
Add this to `%APPDATA%\Claude\claude_desktop_config.json` (then restart Claude Desktop):

```json
{
  "mcpServers": {
    "stock-scout": {
      "command": "C:\\Users\\gavri\\Desktop\\stock-scout\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "C:\\Users\\gavri\\Desktop\\stock-scout",
      "env": {
        "MCP_API_KEY": "<the API_KEY from your .env>",
        "MCP_API_BASE_URL": "http://localhost:8000"
      }
    }
  }
}
```

`cwd` matters: `-m app.mcp_server` finds the `app` package from the working directory. **The key sits in plain
text in that file.** Anyone who can read your user profile can read it, and it may end up in a backup or a
screenshot. It is the same key the web page and agent use; if it leaks, change `API_KEY` in `.env`. If the
project ever lives in WSL, use `"command": "wsl.exe"` with `-d <distro> --cd <path> <venv>/bin/python -m app.mcp_server`
instead.

## What differs from mcp 1.x

`requirements.txt` pins `mcp>=2.3,<3`. Most tutorials show 1.x:

- **`FastMCP` is now `MCPServer`**, imported from `mcp.server.mcpserver`. Importing `mcp.server.fastmcp` raises an
  error that points at the migration guide.
- The tool-error class is `mcp.server.mcpserver.exceptions.ToolError`: raise it for a failure you expect and the
  model sees your message. Any other exception shows the model only "Error executing tool ...".
- The in-memory test client is `mcp.Client(server)`; it takes the server object directly.
- Dependency: `mcp` pulls in `sse-starlette`, whose newest releases need `starlette>=0.49` while the pinned
  FastAPI needs `starlette<0.47`. Installing `mcp` alone upgraded starlette and **broke the API** (a `Router`
  `on_startup` error at import). `requirements.txt` pins `sse-starlette==3.0.2` to avoid it. The stdio server does
  not use SSE. Revisit when FastAPI is upgraded.

## Known limits

- **Only Inspector and in-process tests have run it.** I have not connected it to Claude Desktop myself (the
  config is not edited for you). Whether a real model picks the right tool from these descriptions is untested.
- One report per ticker; no history, no ids, no model type (see above).
- A report is a **snapshot** and may be up to 30 days old (the API reuses stored valuations for that long). The
  results carry `built_at` and `age_days` for that reason; the model is told to state them.
- A 40,000-character report is roughly 10,000 tokens of the client's context. The cap truncates the *end* (the
  later steps and the summary), not the middle.
- stdio means local only: one client, one user, a process the client starts. There is no authentication of the
  client, because it is your own process. A remote (HTTP) server would need real authentication.
- The server's own key is the API key, which can do everything the API allows. Read-only is enforced by what
  the server does, not by a limited key. A separate read-only key would be better; the API has none.
- The resource reads `config/valuation_model.yaml` from the repo checkout.
- It does not run inside Docker. It runs from the host venv, like the tests.
