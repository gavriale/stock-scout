from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.config_models import FinancialMetricsConfig, MetricConfig


@dataclass
class ExtractedFact:
    metric: str  # our key from config, e.g. "cash"
    xbrl_tag: str  # the tag that actually carried the value, e.g. "us-gaap:Assets"
    period_start: date | None  # None for balance-sheet (point-in-time) values
    period_end: date
    value: Decimal
    unit: str


@dataclass
class ExtractionResult:
    facts: list[ExtractedFact]
    metrics_missing: list[str]  # metric keys with no current-year value in the filing
    fiscal_year_end: date | None


@dataclass
class _Candidate:
    tag: str
    start: date | None
    end: date
    value: Decimal


def extract_facts(
    payload: dict[str, Any], accession_number: str, config: FinancialMetricsConfig
) -> ExtractionResult:
    """Pick the configured metrics out of SEC's company-facts payload, for
    ONE filing (identified by accession number).

    The payload holds every value the company ever tagged, across all its
    filings. A 10-K's own figures are the entries whose `accn` equals the
    filing's accession number -- and that includes the prior year, because a
    10-K shows two years side by side. For each metric we keep the current
    fiscal year plus, when the same tag has it, the prior year.

    Pure function: no I/O, no DB. A metric nothing in the payload supports is
    reported in `metrics_missing`; values are never estimated or defaulted.
    """
    per_metric = {
        m.name: _candidates_by_tag(payload, accession_number, m, config) for m in config.metrics
    }

    fiscal_year_end = _fiscal_year_end(per_metric, config)
    if fiscal_year_end is None:
        everything_missing = [m.name for m in config.metrics]
        return ExtractionResult(facts=[], metrics_missing=everything_missing, fiscal_year_end=None)

    facts: list[ExtractedFact] = []
    missing: list[str] = []
    for metric in config.metrics:
        picked = _pick(metric, per_metric[metric.name], fiscal_year_end, config)
        if not picked:
            missing.append(metric.name)
        facts.extend(picked)
    return ExtractionResult(facts=facts, metrics_missing=missing, fiscal_year_end=fiscal_year_end)


def _candidates_by_tag(
    payload: dict[str, Any],
    accession_number: str,
    metric: MetricConfig,
    config: FinancialMetricsConfig,
) -> dict[str, list[_Candidate]]:
    """For each of the metric's tags (in priority order), the usable entries
    belonging to this filing.
    """
    result: dict[str, list[_Candidate]] = {}
    for tag in metric.tags:
        taxonomy, _, name = tag.partition(":")
        by_unit = payload.get("facts", {}).get(taxonomy, {}).get(name, {}).get("units", {})
        entries = by_unit.get(metric.unit, [])
        found: list[_Candidate] = []
        for entry in entries:
            if entry.get("accn") != accession_number or "end" not in entry or "val" not in entry:
                continue
            start = date.fromisoformat(entry["start"]) if entry.get("start") else None
            end = date.fromisoformat(entry["end"])
            if metric.kind == "duration" and not _is_annual(start, end, config):
                continue  # quarters and odd stubs repeated inside a 10-K
            if metric.kind == "instant" and start is not None:
                continue
            # str() first: going through float would add binary rounding noise.
            value = Decimal(str(entry["val"]))
            found.append(_Candidate(tag=tag, start=start, end=end, value=value))
        if found:
            result[tag] = found
    return result


def _is_annual(start: date | None, end: date, config: FinancialMetricsConfig) -> bool:
    if start is None:
        return False
    days = (end - start).days
    return config.annual_min_days <= days <= config.annual_max_days


def _fiscal_year_end(
    per_metric: dict[str, dict[str, list[_Candidate]]], config: FinancialMetricsConfig
) -> date | None:
    """The filing's fiscal year end = the latest end date among its ANNUAL
    (income / cash-flow) facts. Balance-sheet values are only trusted when
    they land on that same date. Falls back to the latest date overall if the
    filing has no annual flow facts at all.
    """
    duration_names = {m.name for m in config.metrics if m.kind == "duration"}
    flow_ends = [c.end for name in duration_names for cs in per_metric[name].values() for c in cs]
    if flow_ends:
        return max(flow_ends)
    every_end = [c.end for tags in per_metric.values() for cs in tags.values() for c in cs]
    return max(every_end) if every_end else None


def _pick(
    metric: MetricConfig,
    by_tag: dict[str, list[_Candidate]],
    fiscal_year_end: date,
    config: FinancialMetricsConfig,
) -> list[ExtractedFact]:
    # First tag (in config priority order) that has a value for the current
    # fiscal year wins. A tag with only prior-year data is skipped.
    for tag in metric.tags:
        candidates = by_tag.get(tag, [])
        current = next((c for c in candidates if c.end == fiscal_year_end), None)
        if current is None:
            continue
        # Prior year: the same tag, ending about one year earlier (the same
        # day-count range that defines an "annual" period, so 52/53-week
        # fiscal years that drift by a few days still match).
        earlier = (c for c in candidates if _is_year_earlier(c.end, fiscal_year_end, config))
        prior = next(earlier, None)
        return [_to_fact(metric, c) for c in (current, prior) if c is not None]
    return []


def _is_year_earlier(end: date, fiscal_year_end: date, config: FinancialMetricsConfig) -> bool:
    return config.annual_min_days <= (fiscal_year_end - end).days <= config.annual_max_days


def _to_fact(metric: MetricConfig, c: _Candidate) -> ExtractedFact:
    return ExtractedFact(
        metric=metric.name,
        xbrl_tag=c.tag,
        period_start=c.start,
        period_end=c.end,
        value=c.value,
        unit=metric.unit,
    )
