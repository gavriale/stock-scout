# The agent

An agent that answers questions by calling this service's own API as tools. It
uses LangChain's `create_agent` (built on LangGraph) with Claude through
`langchain-anthropic`. You can use it from Swagger UI or from the command line.

**From Swagger UI** (no terminal): open <http://localhost:8000/docs>, click
**Authorize** and enter the API key (`dev-local-key` by default), then open
`POST /agent/ask`, click **Try it out**, and send:

```json
{"question": "Which Nuclear Energy names pass the screen?", "max_steps": 6}
```

The response has the `answer`, the `status` (`ok`, `max_steps` or `model_error`;
the HTTP code is 200 in all three), every tool call with whether it succeeded, token
counts, and the full `trace`. Without `ANTHROPIC_API_KEY` in the container you get
a 503 saying so. The call waits until the run finishes, which can take a while,
and each call costs tokens and can write to the database.

**From a terminal:**

```bash
# the API must be running, and .env must hold ANTHROPIC_API_KEY
python -m app.agent "Which Nuclear Energy names pass the screen, and brief me on the best one?"
```

The live trace goes to stderr, the answer to stdout, and a JSON-lines trace of
the run to `logs/agent/<run id>.jsonl`. Exit codes: 0 answered, 2 stopped at the
step limit, 3 the model failed, 4 not configured.

**Status:** everything is built and tested with a scripted model and with the
real `ChatAnthropic` class against a local stand-in for Anthropic's API. It has
not yet run against the live model. That needs credits; see "First live run".

## The loop

1. Send the model the question, the system prompt and the five tool definitions.
2. The model replies with an answer, or with a request to call a tool.
3. Our code runs the tool and sends the result back as a message.
4. Repeat until the model answers or the step limit is reached.

LangGraph provides the loop. Everything around it is ours: the tools, the HTTP
client, retries, the step limit, error handling and the trace.

## Tools (all in `app/agent/tools.py`)

| Tool | Calls | Notes |
|---|---|---|
| `list_themes` | `GET /themes` | Theme slugs come from here, never from the prompt. |
| `screen_theme` | `POST /themes/{slug}/screen` | Writes a new run; not retried after a timeout. |
| `get_company_score` | `GET /companies/{ticker}/score` | New endpoint added for the agent. |
| `ingest_10k` | filing ingest, then financials ingest | Both idempotent. Partial success is reported. |
| `generate_brief` | `POST /companies/{ticker}/brief` | Result is shrunk and cut marks are explicit. |

There is no `get_theme_heat` tool: the heat index was dropped. The system prompt
tells the agent to say so rather than improvise.

## Failure handling

| Situation | What happens |
|---|---|
| Service unreachable / connection refused | Retried with backoff (1s, 2s, 4s plus up to 25% jitter), then reported as `unreachable`. |
| Timeout | Retried only for idempotent calls; a screen or brief is not repeated. |
| 502 (SEC or another dependency down), 503, 504 | Retried, then reported with the service's own message. |
| 4xx | Never retried. The service's message (which says what to do next) is passed to the model. |
| Not JSON, or a required field missing | `bad_response`. The raw text is not passed on. |
| Empty result | `ok: true` with a note, so the model reports it instead of inventing one. |
| Result too large | Items dropped from the end, with `truncated` and `omitted` set. |
| Bug in a tool | Logged with a traceback; the model is told `internal_error`. |
| Model API failure | The SDK retries rate limits and 5xx; if it still fails the run ends with status `model_error`. |
| Model writes no answer | Status `model_error`. |
| Model keeps calling tools | Stops at `AGENT_MAX_STEPS` rounds with status `max_steps` and a statement of what actually ran. |

The rule behind all of it: a failure is returned as data the model must report,
and a run never claims success it did not have.

## Testing

| Layer | What it proves | Where |
|---|---|---|
| Unit | API client retry rules; tool result shaping | `tests/unit/test_agent_api_client.py`, `test_agent_tools.py` |
| Scripted model | The loop, step limit, failure paths, tracing | `test_agent_runner.py`, `agent_fakes.py` |
| Wiring | Real `ChatAnthropic` against a fake Anthropic server: tool schemas, `tool_use` and `tool_result` | `test_agent_anthropic_wiring.py` |
| End to end | Tools through the real FastAPI app and database | `tests/integration/test_agent_end_to_end.py` |
| Real model | Which tool it picks, whether it admits what it cannot do | `python -m app.agent.eval` |

The last layer cannot be tested without the live model.

## First live run (when you have credits)

1. Set `ANTHROPIC_API_KEY` in `.env`, start the stack, and rebuild if needed
   (`docker compose up --build`; new dependencies were added).
2. `python -m app.agent "Which Nuclear Energy names pass the screen?"` and read
   the trace.
3. `python -m app.agent.eval` and read each failure. Expect to adjust tool
   descriptions and the system prompt; those are the levers.
4. Check `LLM_MODEL` is a model your key can use.

## Known limits

- Never run live, so tool choice and answer quality are unobserved.
- Prompt injection: briefs quote filing text, which reaches the model as a tool
  result. The prompt says to treat it as data, but that is a mitigation, not a
  guarantee. Two tools write to the database (`screen_theme`, `ingest_10k`);
  there is no per-user authorization or confirm-before-write step yet.
- One question at a time; no conversation memory between runs.
- No heat index, so "is the sector hot?" cannot be answered, by design.
