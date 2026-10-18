# Universe data

`nuclear_energy_seed.csv` — a curated seed list of US-listed, nuclear-energy-related
small/mid-cap companies. `cik` is the SEC EDGAR Central Index Key (zero-padded to 10
digits, matching SEC's own file-naming convention), used by Slice 3's 10-K ingestion.

**Source:** hand-curated, cross-checked against SEC EDGAR's company search
(`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=<ticker>&type=10-K&output=atom`)
on 2026-10-13 (nuclear) and 2026-10-18 (other themes, against SEC's
`company_tickers.json`) to confirm each ticker resolves to the CIK listed.

**Why a curated seed instead of the full Russell 2000 (IWM) holdings file:**
free-tier fundamentals providers rate-limit hard (and some fundamentals endpoints
are premium-only), so live-fetching fundamentals for the full ~2,000-name Russell
2000 universe isn't viable yet. Slice 1 scopes down to this ~8-name Nuclear Energy
seed; see the README's "Key decisions" section. The full IWM holdings CSV approach
described in the project brief remains the plan once a paid data tier or a batch
refresh job is added — tracked in `docs/IDEAS.md`.

**To refresh/extend this list:** add a row (cik, ticker, name); verify the CIK via
the SEC EDGAR URL pattern above before committing. There's no automated refresh
script yet — this is a manual, infrequent, hand-reviewed list by design (small-cap
thematic tagging isn't something you want silently drifting).
