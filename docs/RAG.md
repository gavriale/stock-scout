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

That test has since been run on a real filing; see "Tuning on a real filing" below. In
short, the synthetic result did not carry over: 1,500 characters was as good as any size.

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

## Tuning on a real filing (LEU)

Centrus Energy's real FY2025 10-K (232 chunks at the default size), 17 questions whose
answers are phrases copied from the filing (9 `tune`, 8 `holdout`), searched inside the
question's Item, as the brief does. Run it yourself with
`python -m app.scripts.fetch_filing_html LEU --cik 0001065059` then
`python -m app.scripts.tune_retrieval`. No tokens are spent.

| Experiment | Result | Decision |
|---|---|---|
| Chunk size 400 / 800 / 1500 / 3000 (hit@3, tune / holdout) | 0.44 / 0.88, 0.56 / 0.62, **0.78 / 0.75**, 0.78 / 0.88 | Keep 1,500. It sits on a plateau with 3,000. Small chunks were worse, the opposite of the synthetic result. |
| Search only the question's Item (1,500) | tune 0.78 vs 0.67; holdout 0.75 vs 0.88 | Inconclusive (one holdout question is 12 points). Kept; it is the design. |
| BGE query instruction | 800: tune up (hit@3 0.56 to 0.78), holdout flat; 1,500: tune hit@1 0.44 to 0.33 | Not adopted: no consistent gain. |
| Overlap (experiment only) | 400: helps (tune hit@1 0.22 to 0.44) but still below plain 1,500; 1,500: hurts (hit@1 0.44 to 0.22-0.33) | Not adopted. |
| Top-k at 1,500 (tune / holdout hit@k) | k=1 0.44 / 0.62, k=2 0.78 / 0.75, k=4 0.78 / 0.88, k=6 0.89 / 0.88 | Unchanged. k=4 is the cheap lever if recall is needed. |
| Query wording (rank of the first right passage, 1,500) | business summary 7 to 1; revenue drivers 7 to 1; changes vs. prior year 17 to 1 | Adopted for the first two (see below). |

**Query wording.** Each brief section's search query was tested against alternatives written
in generic 10-K style. Because the variants were chosen and scored on the same passages,
they were then read on a second company's 10-K (BWXT, 167 chunks) as a check. Business
summary and revenue drivers carried over (BWXT's segment descriptions and "Consolidated
revenues increased 18.3%" now come back). Changes vs. prior year did not clearly carry
over (one good passage, one accounting-policy paragraph), so it was left unchanged.

**Effect on the stored LEU brief** (extractive mode, top passages): business summary went
from employee-training text to the company overview and segment backlog; revenue drivers
went from tax and sensitivity analyses to the results-of-operations passage and the
Technical Solutions revenue paragraph. Key risks and balance sheet were already fine.

**Open gap (since closed, see below).** The "changes vs. prior year" section opened with
pension passages. Its numbers come from XBRL, so only the explanatory text was weak.

**Caveats.** 17 questions on one filing, so one question moves a score by 11 to 12 points
and small differences are noise. The query wordings have a second-company check by eye, not a
labelled one. The chunk-size finding is for this filing's long, fact-dense paragraphs and may
differ elsewhere.

### Closing the last gap: "changes vs. prior year"

Eight wordings and three merged pairs of queries (multi-query retrieval) were tested on three
real filings: LEU, BWXT and SMR, whose Item 7 is only 24 chunks and phrases its comparisons as a
heading plus "The decrease in Revenue was primarily due to...". Run it with
`python -m app.scripts.tune_section`. Each is scored by the rank of the first right passage and by
**coverage**: how many different right answers (revenue, profit, cash flow) are in the top
results. Coverage matters because a query about cash flow alone ranks a cash-flow passage first
but covers one answer out of three.

| Wording | Rank of first right passage (LEU / BWXT / SMR) | Coverage in the top 2, summed over the 3 companies |
|---|---|---|
| old wording | 17 / 6 / 2 | 1 of 9 |
| cash flow only | 1 / 1 / 1 | 4 of 9 |
| **statement style** | **1 / 2 / 1** | **5 of 9** |
| statement style + cash, merged | 1 / 1 / 1 | 5 of 9 |

**Adopted:** the statement-style wording (`increased million to million in the year ended compared
to million in the prior year, primarily due to`) as a single query, and `top_k` 4 for this
section. The merged pair did no better, so multi-query retrieval stays in the harness and out of
the app.

**Result on the real LEU brief:** the passages went from pension paragraphs to "Net income was
$77.8 million and $73.2 million... an increase of $4.6 million (or 6%)" and "net cash provided by
operating activities was $51.0 million. The net increase was primarily attributable to...".

**Weakness, stated plainly:** on SMR the right passage still ranks first, but in the top 4 the
new wording covers 1 of 3 different answers where the old wording covered 3 of 3. SMR's Item 7 is
so short that almost any query lands near the answers, so this is a smaller worry than the large
gains on the other two. Three companies are still few.

### Round 2: "revenue drivers" on 12 filings (keyword search)

The first Claude brief for Planet Labs (PL) had an empty Revenue drivers section. The paragraph
that states the driver ("The increase in revenue was primarily driven by a $64.0 million increase
in the defense and intelligence vertical") is in the stored filing, whole, but ranked 7th and the
section keeps 3. Look-alike paragraphs about other costs took the top three.

The wording above had been tuned on three filings. A new eval, `data/eval/real_revenue_section.yaml`,
holds **12 real 10-Ks** (LEU, BWXT, SMR, PL, IonQ, UiPath, Rocket Lab, Alphabet, Walmart, Vertex,
Caterpillar, Netflix), one answer sentence each, split 6 tune / 6 holdout before any result was
seen. `python -m app.scripts.tune_hybrid` compares the searches (needs `fetch_filing_html` first).
Intel and Microsoft were dropped: the parser finds no sections in Intel's 10-K and only a
5,000-character fragment of Microsoft's Item 7 (a parser bug, see Known limitations).

| Search (1,500-character chunks) | Right paragraph in top 3 | Tune | Holdout |
|---|---|---|---|
| Vector, the wording adopted earlier | **4 of 12** | 2/6 | 2/6 |
| Vector merged with keywords (reciprocal rank fusion) | 5 to 10 of 12 | 4/6-5/6 | 2/6-5/6 |
| Keyword words only | 10 of 12 | 5/6 | 5/6 |
| Keyword phrases only | 9 of 12 | 5/6 | 4/6 |
| **Keyword phrases + words, plurals folded (adopted)** | **10 of 12** | 5/6 | 5/6 |

**Adopted:** `revenue_drivers` in `config/brief.yaml` now has `keywords` instead of `query`. The
section ranks the Item 7 chunks with BM25 (`app/services/keyword_rank.py`) and keeps the top 3.
Four keyword variants tied on the tune group; the tie was broken by the sum of ranks on the tune
group only (decided before looking at holdout). On the stored PL filing the paragraph that states
the driver is now the first passage returned.

**What did not hold up:** 3,000-character chunks looked like the fix on four companies; on twelve
no search tried at that size passed more than 8. The best merge of vector and keyword ranking
(vector + phrases) tied keyword alone at 10 of 12 with one miss at rank 16, so the simpler
keyword-only form was kept.

**Caveats:** one answer sentence per company; the keyword terms were written after reading the
LEU, BWXT, SMR and PL paragraphs, so holdout is a fair check but not blind; only this section was
tested (business summary and risks ask about meaning and probably still suit vector search); the
two misses sit at rank 4 and word revenue as "sales"; and retrieving the right paragraph is not
the same as Claude writing a good brief from it, which has not been re-run for PL.
