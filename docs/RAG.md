# RAG in this project

How retrieval-augmented generation is built here, how to measure it, and what
the measurements showed. A longer, illustrated version (seven chapters with
exercises) is the "RAG deep-dive" part of the guide page.

## The two paths

**Ingest (once per filing)**: download the 10-K -> `html_to_text` ->
`split_sections` (Items 1, 1A, 3, 7, 7A) -> `chunk_text` -> embed each chunk ->
store in `filing_chunk` (`vector(384)`, HNSW index).

**Query (every question, and each brief section)**: embed the question with the
same model -> nearest chunks by cosine distance -> optionally an LLM writes from
those chunks -> answer with citations.

Slice 3 built the retrieval half. Slice 4 step 2 added generation, and its
default `extractive` mode skips the LLM and quotes the retrieved passages.

## Measuring retrieval

```bash
python -m app.scripts.eval_retrieval --provider local --chunk-sizes 400 800 1500 3000
python -m app.scripts.eval_retrieval --provider local --restrict --verbose
```

It parses a synthetic 10-K (`data/eval/`), chunks, embeds, ranks, and scores 12
answerable and 3 unanswerable questions. No database needed. Metrics: hit@k,
MRR (mean reciprocal rank), and the chance baseline for random ranking.

## Results (bge-small, synthetic filing, 12 answerable questions)

| chunk_max_chars | chunks | chance@3 | hit@1 | hit@3 | MRR | hit@1 inside the right Item |
|---|---|---|---|---|---|---|
| 400 | 31 | 0.10 | 0.92 | 1.00 | 0.96 | 0.92 |
| 800 | 14 | 0.21 | 0.83 | 1.00 | 0.92 | 0.92 |
| 1500 (default) | 9 | 0.33 | 0.58 | 0.83 | 0.74 | 0.75 |
| 3000 | 6 | 0.50 | 0.67 | 0.92 | 0.80 | 0.92 |

With the keyword-only fake embedder, hit@1 was 0.17 to 0.33 across the same
sizes, so the real model is doing real work.

**Similarity cannot detect "no answer".** Best-match similarity (800 chars) was
0.65 to 0.77 for the 12 answerable questions and 0.50, 0.68 and 0.71 for the
three unanswerable ones. No cutoff separates them, so the brief decides
`not_supported` from emptiness (no source text, no stored figures), not from a
score.

## How far to trust this

12 questions means one question moves a score by 8 points; 3000 beating 1500 is
noise. The document is synthetic and its paragraphs are short and tidy, so
small chunk sizes look better than they would on a real filing. The default
(1500) scored lowest here, which is a reason to test it on a real filing, not
proof it is wrong. Change one thing at a time, and keep some questions out of
tuning.

## Known failure modes and where they are handled

See chapter 6 of the guide page. In short: numbers come from XBRL not text;
missing sections are reported, not padded; chunks have no overlap yet; there is
no similarity cutoff; a valid citation is not necessarily a faithful one; and
prompt injection becomes a real concern when the Slice 6 agent has tools.

## Why Postgres and pgvector

One database means a filing, its chunks and its figures are written and deleted
in one transaction, filtering is plain SQL in the same query as the vector
search, and there is one thing to deploy. At about 600,000 chunks for the whole
Russell 2000 (2,000 companies at roughly 300 chunks each) the vectors are under
1 GB. We would revisit with tens of millions of vectors, strict latency targets
under heavy traffic, or a need for managed hybrid search.
