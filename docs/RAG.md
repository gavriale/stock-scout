# RAG in this project

How retrieval-augmented generation is built here and what is known about it. A longer, illustrated
version (seven chapters with exercises) is the "RAG deep-dive" part of `docs/guide.html`.

## The two paths

**Ingest (once per filing, done by the valuation).** Building a valuation with the Claude step downloads the
latest 10-K, then `html_to_text` -> `split_sections` (Items 1, 1A, 3, 7, 7A) -> `chunk_text` -> embed each chunk ->
store in `filing_chunk` (`vector(384)`, HNSW index), together with SEC's structured figures
(`financial_fact`). Nothing else downloads a 10-K: the brief and Ask only read what is stored.
Code: `app/services/filing_service.py`, `filing_parser.py`, `chunker.py`, `valuation_service.py`.

**Query (three readers of the stored filing).**
- **The research agent** inside the valuation calls `search_filing(query, item, k)`: vector ranking fused with
  keyword (BM25) ranking, through pgvector (`app/services/report_filing.py`, `keyword_rank.py`).
- **The brief** runs one search per section (`config/brief.yaml`): by vector similarity, or by keywords for
  "revenue drivers", then either quotes the passages (`extractive`, default, no model) or has a model write
  claims that must cite them (`app/services/brief_service.py`).
- **Ask** gets the brief through its `generate_brief` tool.

Embeddings come from an interface (`app/clients/embeddings/`): a deterministic fake for tests and the local
`bge-small-en-v1.5` model. A filing records which model embedded it, and a search refuses to compare vectors
from different models.

## What was measured (and no longer reproducible)

The evaluation scripts and their data were removed on 2026-12-05 with the theme screener, so these results
cannot be re-run from this repository; they are kept as findings, with their limits. The detail is in the
guide's RAG chapter 8 and in `docs/DECISIONS.md`.

- On one real filing (LEU) and 17 questions, the default chunk size (1,500 characters) matched the best size
  tested; overlap and the BGE query instruction gave no consistent gain.
- Similarity scores could not tell a question the filing answers from one it does not, so there is no
  score cutoff for "not found".
- "Revenue drivers" retrieved poorly by vector search on some filings; keyword ranking fixed most of them
  (checked on 12 filings). The brief's queries were tuned on LEU and read against BWXT and SMR.

## Known failure modes and where they are handled

Numbers come from XBRL, not text; missing sections are reported, not padded; chunks have no overlap; there is
no similarity cutoff; a valid citation is not necessarily a faithful one; the first search of an unstored
filing takes about 25 seconds (embedding on CPU); and filings and web pages are untrusted text that reaches a
model, so prompt injection is a mitigated risk, not a solved one (chapter 6 of the guide).

## Why Postgres and pgvector

One database means a filing, its chunks and its figures are written and deleted in one transaction, filtering is
plain SQL in the same query as the vector search, and there is one thing to deploy. A 10-K is roughly 170 to 280
chunks, so thousands of companies stay under a few GB of vectors. We would revisit with tens of millions of
vectors, strict latency targets under heavy traffic, or a need for managed hybrid search.
