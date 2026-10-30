# Retrieval evaluation data

Used by `python -m app.scripts.eval_retrieval` and
`tests/unit/test_retrieval_eval.py`.

- `synthetic_10k.html` is a **synthetic** 10-K for a made-up company. Nothing in
  it is real. It has the structure of a real filing (table of contents that
  repeats the Item headings, hidden inline-XBRL metadata) and the traps below.
- `questions.yaml` holds the questions. Each answerable question names the Item
  its answer lives in and a phrase that must appear in a correct chunk. A unit
  test checks both against the document.

## The traps built into the document

| Trap | Where | What it tests |
|---|---|---|
| Customer concentration discussed in three places | Items 1A, 7, 7A | Lookalike sections: does the right one rank first? |
| A question with no shared keywords ("biggest buyers walked away") | Item 1A | Meaning versus keyword matching |
| One long catch-all "General risks" paragraph that mentions many topics | Item 1A | Diluted chunks |
| Total assets stated only in Item 8 | Item 8 (not ingested) | The answer exists in the filing but not in our store |
| Questions whose answer is nowhere | n/a | Whether similarity can say "not found" (it cannot) |

## Limits

The document is short (9 to 31 chunks depending on chunk size) and the
paragraphs are tidy, so absolute numbers are friendlier than a real filing
would give. Treat results as a direction, and validate on a real filing before
changing a default. To add a case, append a question to `questions.yaml` and, if
needed, the text it depends on to the HTML.
