# Study plan: understanding how Stock Scout works

A five-week plan (about 1.5 to 2 hours a day) to go from "it works" to "I can explain every part
and defend every choice". Deployment and authentication come after this.

The time estimates are guesses. Take longer where something doesn't click. The order matters more
than the pace.

## How to work (the rhythm that makes it stick)

Every topic goes through four steps. Skipping the last two is how people end up recognising code
without understanding it.

1. **Read** the files listed, in the order listed. Read slowly. Ask me to walk a file line by line
   whenever a line is unclear.
2. **Run** it. Every week has experiments, almost all of them free (no model tokens).
3. **Break** it. Change one thing (a number, a query, a line) and predict what happens before
   running it. If your prediction was wrong, that is the most valuable moment of the week.
4. **Teach back.** Each week ends with questions. Answer them out loud or in writing, without
   looking. Then give them to me to check. An answer you cannot give is the thing to re-read.

Keep a notes file of your own: one page per week, in your own words. The notes are the real output.

**Paid steps** are marked 💲 and are all optional except where stated. In total they come to well
under a dollar (a brief is about 5 cents, an agent request about 5 cents). I will give an exact
estimate before any of them.

**Reference material you already have:** the guide (`docs/guide.html`, also published as an
artifact) has a tab for RAG (8 chapters), one for Agents (7 chapters) and a searchable Jargon tab.
`docs/RAG.md`, `docs/AGENT.md` and `docs/LEARNING.md` explain each slice. `docs/YOUR_TURN.md` has
exercises. Use them as a second voice, not a substitute for the code.

## The map first (days 1 to 3)

Before any detail, learn the three journeys through the system. Everything else hangs on them.

| Journey | Starts at | What happens | Ends at |
|---|---|---|---|
| Screen | `POST /themes/{slug}/screen` | fetch market data, score each company against `config/scoring.yaml`, store results | scores and active/rejected |
| Brief | `POST /companies/{ticker}/profile` | screen check, download 10-K, fetch figures, retrieve passages, model writes cited claims, cache | a stored, cited brief |
| Agent | `POST /agent/ask` | a model decides which of the above to call, reads results, answers | an answer plus its steps |

Do this:
1. Read the README's three Mermaid diagrams, then `docs/guide.html`'s Overview tab.
2. For each journey, open the router, then the service it calls, then the repository, and write the
   call chain down: file and function names, in order. Do not go inside any function yet.
3. Draw the whole system on one page from memory. Compare with the README diagrams.

**Teach back:** what is the difference between a router, a service and a repository here, and why
is the database layer synchronous while the HTTP clients are async? Why does the agent call the
same API the web page does instead of calling the services directly?

## Week 1: Under RAG, from text to searchable vectors

**Goal:** be able to explain, with a concrete example, how a 10-K becomes something a question can
search.

**Read, in order** (about 600 lines in total):
- `app/services/filing_parser.py` (135): HTML to text, then split into Items.
- `app/services/chunker.py` (45): cutting a section into chunks. The whole function fits on a screen.
- `app/clients/embeddings/base.py`, `sentence_transformer.py`, `fake.py`: the one interface and
  its two implementations. Notice why a fake exists (tests, and no model download).
- `app/models/filing.py` (67): the `filing_chunk` table, the vector column and its HNSW index.
- `app/repositories/filing_repo.py` (126): `search_chunks` (the `<=>` cosine distance) and `get_chunks`.
- `app/services/filing_service.py` (181): ingestion end to end, and why it is idempotent.

**Run (free):**
- Ingest is already done for PL and LEU. In psql (`docker compose exec db psql -U stockscout`),
  look at PL's chunk 252: `select chunk_index, length(text), left(text, 300) from filing_chunk where chunk_index = 252;`
  Find the revenue sentence inside it. This is the chunk that retrieval missed.
- Call the search endpoint (`GET /companies/PL/filings/search?q=...`) with five questions of your
  own. Predict the top chunk before you look.
- In a Python shell, embed three sentences with the real model and compute their cosine
  similarities by hand. Make one pair a paraphrase and one pair unrelated.

**Break it:** run the chunker on a section with `max_chars` of 300, 1,500 and 5,000 and look at
what lands in each chunk. Then re-ingest nothing; just reason about what each size does to a query.

**Teach back:**
- What exactly is stored for a chunk, and what does the vector represent?
- Why is cosine similarity used, and what does a similarity of 0.7 tell you? (Chapter 4 of the
  guide's RAG tab: a score does not tell you whether the answer is there.)
- What does the HNSW index do, and what would happen without it?
- Why are tables a problem, and where do the numbers come from instead (`xbrl_facts.py`)?
- Why does the parser fail on Intel's and Microsoft's 10-Ks, and what would fixing it involve?

## Week 2: RAG quality, evals and the PL failure

**Goal:** understand how we know whether retrieval works, and walk through the Planet Labs story
as an example of how real systems fail.

**Read, in order:**
- `docs/RAG.md`, completely, including the Round 2 section on revenue drivers.
- `app/services/retrieval_eval.py` (180): hit@k, MRR, the chance baseline, tune/holdout.
- `app/services/keyword_rank.py` (67): BM25 and reciprocal rank fusion, in one short file.
- `app/scripts/tune_retrieval.py`, `tune_section.py`, `tune_hybrid.py`: how experiments are run.
- `data/eval/*.yaml`: how a question is labelled with the exact phrase that proves a right answer.
- `config/brief.yaml`: how each section chooses vector search or keywords.
- The guide's RAG chapter 8 (retrieval tuning) and its three Optimization records.

**Run (free):**
- `python -m app.scripts.tune_hybrid` (needs the filings in `data/eval/real/`). Read the table
  row by row and explain each cell. Find the two keyword misses (Walmart, Rocket Lab).
- Run it again with `--chunk-size 3000`. Predict first which rows change.

**Break it:**
- Edit the keyword list in `data/eval/real_revenue_section.yaml`: remove "revenue increased" and
  predict which companies fall out of the top 3. Run it.
- Add one new company to the revenue eval: download its 10-K, find the sentence that states what
  drove revenue, label it, and see whether the adopted method finds it. (This is exercise-grade
  work and teaches more than any reading.)

**Exercises from `docs/YOUR_TURN.md`:** overlap between chunks, and the BGE query prefix.

**Teach back:**
- Explain hit@3, MRR and the chance baseline. Why does 17 questions make one question worth 11 points?
- What is overfitting in this setting, and how did the tune/holdout split guard against it? Where
  did we still leak? (The keywords were written after reading some answers.)
- Why did keyword search beat vector search for revenue drivers but would probably lose for the
  business summary?
- Why did 3,000-character chunks look like a fix on four companies and then not on twelve?
- In your own words: what went wrong with PL's empty section, in order, from the question to the
  empty output?

## Week 3: From retrieval to grounded writing

**Goal:** understand how the system makes a model write only what it can cite, and how it avoids
paying twice.

**Read, in order:**
- `config/brief.yaml`, then `app/services/config_models.py` and `config_loader.py`: configuration as data.
- `app/services/brief_sources.py` (274): turning passages and figures into numbered, citable sources.
- `app/services/brief_llm.py` (87): the system prompt, the user prompt, and parsing the reply.
- `app/services/brief_service.py` (334): gather, write, validate, store, and `find_stored_brief`.
- `app/services/brief_cache.py` (54) and `app/models/brief.py`: what goes into the cache key.
- `app/clients/llm/claude.py` (70): a model call is just an HTTP POST. Read how.
- `app/services/profile_service.py` (165): the "get a brief" workflow beside the agent.
- `docs/AGENT.md` Failure handling section, as a preview of week 4.

**Run (free):**
- Request the extractive brief and the stored Claude brief for PL (`GET /companies/PL/profile`).
  Compare them section by section. Open a citation and find its passage in the filing.
- In a Python shell, call `brief_cache.brief_cache_key` for PL, then change one config value and
  call it again. See the key change.

**Run 💲 (optional, about 5 cents):** build one brief for a company with none stored (for example
RKLB) from the page. Read the token counts, then read the claims and find any that were dropped.

**Break it:** make the fake model (`app/clients/llm/fake.py`) return a citation that does not
exist, and see which test catches it and what the brief shows instead. (`tests/unit/test_brief_llm.py`
and `tests/integration/test_brief_endpoint.py` show the pattern.)

**Exercises from `docs/YOUR_TURN.md`:** a rewrite button, and saying why a stored brief is stale.

**Teach back:**
- What stops the model inventing a fact? Name each layer: the prompt, the numbered sources, the
  parser, the validator.
- What belongs in a cache key, and what happens if something is missing from it? (Stale briefs.)
- Why is the extractive mode never stored?
- Why is "no claim survives" reported as `not_supported` instead of filled in?
- What is the difference between retrieval being wrong and the model being wrong, and how would
  you tell them apart from a single bad brief?

## Week 4: Agents, LangChain and LangGraph

**Goal:** understand what a tool-calling agent really is, what LangChain and LangGraph do for us,
and what they hide.

**Read, in order** (about 950 lines in total, and all of it is worth reading):
- `app/agent/prompt.py` (33): the instructions the agent is given.
- `app/agent/tools.py` (295): tools as typed functions, error payloads, output compaction.
- `app/agent/model.py` (30): the model adapter.
- `app/agent/runner.py` (173): `create_agent`, streaming, the recursion limit, and how results are
  collected. This is the file that touches LangChain and LangGraph.
- `app/agent/trace.py` (77) and a few files from `logs/agent/` (inside the container: `/code/logs/agent`).
- `app/agent/eval.py` (145) and `data/eval/agent_questions.yaml`.
- `app/agent/api_client.py`: why the agent calls the HTTP API.
- `docs/AGENT.md`, completely, and the guide's Agents tab (7 chapters).
- Then the LangChain and LangGraph documentation for `create_agent`, messages, tools and graphs.
  Read these after the code, so you know what you are looking for.

**Run (free):**
- Read three real traces. For each model call, write down what it decided and why, and how many
  tokens it used. Compare with the run you paid for: four model calls, 16,736 input tokens, 1,612 output.
- Run the agent tests (`pytest tests/unit/test_agent_runner.py -v`) and read the scripted model in
  `tests/unit/agent_fakes.py`. Explain how a test can drive an agent with no real model.

**Run 💲 (optional, about 5 cents each):** `python -m app.agent "Which Space names pass the screen?"`
and then a question the tools cannot answer, to see failure handling. I will estimate the tokens first.

**Build:** in a scratch file outside `app/` (for example `learning/graph_by_hand.py`), write the
same agent loop with an explicit LangGraph `StateGraph`: a model node, a tools node, and the
conditional edge between them. Run it against the scripted model. This is how `create_agent` stops
being a black box. I will help with this one.

**Exercises from `docs/YOUR_TURN.md`:** stream the agent's steps, stop a run when the tab closes,
and give the agent's brief tool a confirm step.

**Teach back:**
- Draw the loop: what is the state, what does each node do, and when does it stop?
- Where does the agent's cost come from, and why does it grow with the number of steps? Why did
  the last call cost 10,704 input tokens?
- What is tool-result compaction, and what does it trade away?
- What can go wrong that tests cannot show? (Prompt injection through filing text, a tool that
  writes with no approval, a model that skips a tool.)
- When should this system use the agent, and when should it use plain code, as the brief page does?
  (This is the question the project's design answers. Give your own answer.)

## Week 5: How the pieces fit, and defending the design

**Goal:** hold the whole system in your head and be able to justify its trade-offs.

**Read and trace:**
- `app/main.py`, `app/config.py`, `app/db/*`, `app/core/*`: wiring, settings, errors, auth.
- The services you have not yet read: `screening_service.py`, `xbrl_facts.py`,
  `financials_service.py`, `data_notice.py`, and the market data clients including
  `app/clients/market_data/statements.py`.
- The testing strategy: pick one test from each layer (unit, integration, an agent test with a
  scripted model, a frontend test) and say what it protects and how it could still miss a bug.
  `tests/conftest.py` explains the test database.
- `frontend/src/api.ts` only, to see the contract the web page depends on.

**Do:**
- Follow one request all the way through with logging on (for example `GET /companies/PL/profile`):
  router, service, repository, SQL.
- Make a small change of your own in each layer and make a test fail on purpose, then fix it.

**Capstone (the proof you understand it):** write a one-page architecture note in your own words:
the three journeys, where the model is and is not used, where money is spent, where data can be
stale, and the three biggest risks. Then answer these without looking:
- Why pgvector and not a separate vector database?
- Why is RAG hand-built here and the agent built with LangChain? What would change if you used
  LangChain for retrieval?
- What would break first at 100 companies, at 100 users, at a larger model?
- Where would you add authentication so that it protects the agent's write tools?

When the capstone feels easy, you are ready to start deployment and authentication.

## Progress checklist

- [ ] The three journeys drawn from memory
- [ ] Week 1 notes and teach-back done
- [ ] Week 2 notes, eval experiments, one company added to the eval
- [ ] Week 3 notes, cache key experiment, one traced brief
- [ ] Week 4 notes, three traces read, a hand-built graph running
- [ ] Week 5 notes and the capstone page
- [ ] Every Jargon-tab term you met can be explained in a sentence

## How I can help

- **Walk-throughs:** "go through `runner.py` with me line by line."
- **Teach-back checks:** give me your answers and I will point out what is missing or wrong.
- **Quizzes and flashcards** from the Jargon tab or from the questions above.
- **Break-it sessions:** I introduce a deliberate bug and you find it with the tests and the traces.
- **Pairing on the exercises**, so you write the code and I review it.
- **Stop me** whenever an explanation uses a word you cannot define. That word goes in the glossary.

What I will not do during this phase is add features unprompted. The goal is to understand what is
already here.
