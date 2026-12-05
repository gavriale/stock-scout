# The agent

An agent that answers questions by calling this service's own API as tools. It
uses LangChain's `create_agent` (built on LangGraph) with Claude through
`langchain-anthropic`. You can use it from Swagger UI or from the command line.

**From Swagger UI** (no terminal): open <http://localhost:8000/docs>, click
**Authorize** and enter the API key (`dev-local-key` by default), then open
`POST /agent/ask`, click **Try it out**, and send:

```json
{"question": "What are NVDA's main risks in its 10-K, and does its valuation account for them?", "max_steps": 6}
```

The response has the `answer`, the `status` (`ok`, `max_steps` or `model_error`;
the HTTP code is 200 in all three), every tool call with whether it succeeded, token
counts, and the full `trace`. Without `ANTHROPIC_API_KEY` in the container you get
a 503 saying so. The call waits until the run finishes, which can take a while,
and each call costs tokens and can write to the database.

**From a terminal:**

```bash
# the API must be running, and .env must hold ANTHROPIC_API_KEY
python -m app.agent "What are NVDA's main risks in its 10-K, and does its valuation account for them?"
```

The live trace goes to stderr, the answer to stdout, and a JSON-lines trace of
the run to `logs/agent/<run id>.jsonl`. Exit codes: 0 answered, 2 stopped at the
step limit, 3 the model failed, 4 not configured.

**Status:** built and tested with a scripted model and with the real
`ChatAnthropic` class against a local stand-in for Anthropic's API. It has also
had its first live run (see "First live run: results"), on the synthetic
fixture data only.

## The loop

1. Send the model the question, the system prompt and the two tool definitions.
2. The model replies with an answer, or with a request to call a tool.
3. Our code runs the tool and sends the result back as a message.
4. Repeat until the model answers or the step limit is reached.

LangGraph provides the loop. Everything around it is ours: the tools, the HTTP
client, retries, the step limit, error handling and the trace.

## Tools (all in `app/agent/tools.py`)

| Tool | Calls | Notes |
|---|---|---|
| `get_valuation` | `GET /companies/{ticker}/valuation/latest`, else `POST /companies/{ticker}/valuation` | The stored valuation with its date; if none is stored it builds and stores the free arithmetic-only one. Having a valuation is what allows a brief. |
| `generate_brief` | `POST /companies/{ticker}/brief` | A cited brief of the stored 10-K. Refused (409) for a company with no stored valuation. It reads only: the 10-K is stored when a valuation is built with the Claude step. Result is shrunk and cut marks are explicit. |

The agent is the "Ask" feature: with a valuation, a stored 10-K and a brief it
can answer questions that combine them. The theme tools it used to have
(`list_themes`, `screen_theme`, `get_company_score`) and `ingest_10k` were removed
on 2026-12-05 with the theme screener; `docs/DECISIONS.md` says why.

## Failure handling

| Situation | What happens |
|---|---|
| Service unreachable / connection refused | Retried with backoff (1s, 2s, 4s plus up to 25% jitter), then reported as `unreachable`. |
| Timeout | Retried only for idempotent calls; a brief is not repeated. |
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

## First live run: results

Run on 2026-11-01 against `claude-sonnet-5-5`, with the fixture market data and
the synthetic fixture 10-K, so the content of the answers is invented data.
What it tested is behaviour.

- **Claude brief** (`BRIEF_PROVIDER=claude`, LEU): five sections in 13 seconds,
  none dropped, every statement cited. Checked by hand against the cited text:
  the figures and the year-on-year changes match the computed lines, including
  the sign handling for losses.
- **Agent evaluation:** all seven cases passed (one needed a fix to a too-broad
  check, below). Tool choice was right every time (this run used the theme tools since removed); "is the
  sector hot", "should I buy" and "who is the CEO" were declined without an
  improvised answer and without needless tool calls. About 47,000 input and
  4,800 output tokens for the seven cases; each took 4 to 28 seconds.
- **It noticed a real inconsistency.** In two answers the agent warned that the
  screen (P/E 12.5, positive cash flow) disagrees with the filing (net loss,
  negative operating cash flow). That is correct: the market-data fixture and
  the filing fixture are two independent invented datasets. Real data can also
  disagree, because market-data providers and SEC's XBRL define periods and
  terms differently, so the caution is worth keeping.
- **Two fixes came out of it.** The "Is the Space sector hot?" check forbade the
  phrase "is hot", which the correct refusal itself contains ("whether a sector
  is hot or cold"), so a good answer failed. It now forbids claims, not the
  refusal wording. And the agent told users "the brief omitted 3 items" because
  tool results were capped at 6 items per section while one section has 10;
  the cap is now 10.

Not yet tested: a real 10-K, other companies and themes, rephrased questions,
repeated runs of the same question, and an injection attempt.

## First live run checklist (to repeat on real data)

1. Set `ANTHROPIC_API_KEY` in `.env`, start the stack, and rebuild if needed
   (`docker compose up --build`; new dependencies were added).
2. `python -m app.agent "What does the stored LEU valuation say?"` and read
   the trace.
3. `python -m app.agent.eval` and read each failure. Expect to adjust tool
   descriptions and the system prompt; those are the levers.
4. Check `LLM_MODEL` is a model your key can use.

## Known limits

- Run live only on synthetic data and one company (LEU); behaviour on real
  filings, other companies and differently worded questions is unobserved.
- Prompt injection: briefs quote filing text, which reaches the model as a tool
  result. The prompt says to treat it as data, but that is a mitigation, not a
  guarantee. One tool can write (`get_valuation` stores the free valuation when none
  exists); there is no per-user authorization or confirm-before-write step yet.
- One question at a time; no conversation memory between runs.
- No sector or market tools: "is the sector hot?" cannot be answered, by design.
- The section "First live run" above predates the removal of the theme tools and the
  v2 questions in `data/eval/agent_questions.yaml`, which have not been run live.
