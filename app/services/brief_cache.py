"""When may a stored brief be reused?

A brief is a function of: the filing's text (fixed once stored), the stored
financial figures, the brief config (sections, queries, disclaimer), the prompt
the model is given, the model that writes it, and our own generation code. The
filing and the model are columns on the stored row. Everything else is folded
into one hash, so changing ANY of them makes the old row a miss and a fresh
brief is generated, instead of serving something that no longer matches.

Pure functions: no database, no model.
"""

import hashlib
import json
from collections.abc import Sequence

from app.models.financial_fact import FinancialFact
from app.services.config_models import BriefConfig

# Bump when the code that builds sources or prompts changes in a way that
# would change what a brief says, but nothing above would show it. Forgetting
# means stale briefs are served until someone refreshes them.
BRIEF_LOGIC_VERSION = "3"  # 2: quarterly lines added; 3: sections can use keyword search


def facts_signature(facts: Sequence[FinancialFact]) -> list[list[str]]:
    """The stored figures in a stable order. Order must not matter: the same
    figures fetched in a different order are the same brief."""
    rows = [
        [
            f.metric,
            f.xbrl_tag,
            f.period_start.isoformat() if f.period_start else "",
            f.period_end.isoformat(),
            str(f.value),
            f.unit,
            f.source_form or "10-K",
            f.source_accession or "",
            f.fiscal_period or "",
        ]
        for f in facts
    ]
    return sorted(rows)


def brief_cache_key(config: BriefConfig, facts: Sequence[FinancialFact], system_prompt: str) -> str:
    material = {
        "logic": BRIEF_LOGIC_VERSION,
        "config": config.model_dump(),
        "prompt": system_prompt,
        "facts": facts_signature(facts),
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
