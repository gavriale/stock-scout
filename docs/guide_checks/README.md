# Guide checks

Keeps `docs/guide.html` (the learning guide, published as a Claude Artifact) and the
README diagrams correct. Node is needed; these are separate from the Python tests.

```bash
cd docs/guide_checks
npm install     # once: jsdom and mermaid
npm run check
```

| Script | What it checks |
|---|---|
| `check_render.js` | The page script runs against a stub DOM; every panel renders with no `undefined` in it. |
| `check_glossary.mjs` | In a real DOM (jsdom): the Jargon tab opens, search and the area filters work, every "see also" names a real entry. |
| `check_records.mjs` | Every Optimization record has all seven parts, non-empty; the tabs that must have one still do; the glossary has the terms the records use. |
| `check_diagrams.mjs` | Every Mermaid diagram in `README.md` parses with the real Mermaid parser. |

## Editing the guide

`docs/guide.html` is the source of the published page. It is body content only (no doctype or head; the
Artifact tool adds those), so open it in Chrome to read it locally. After editing, run `npm run check`,
then republish the same file with the Artifact tool so the link keeps its URL.

Rules for what goes in it are in `CLAUDE.md`: every optimization gets an Optimization record under its
tab, and every new jargon term goes in the Jargon tab.
