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
    # Which SEC report the number comes from. The annual extractor sets "10-K" and
    # "FY"; the quarterly one sets "10-Q" and the quarter ("Q1".."Q3").
    source_form: str = "10-K"
    source_accession: str | None = None
    source_filed: date | None = None
    fiscal_period: str | None = None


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
    filed: date | None = None
    fiscal_period: str | None = None  # SEC's own "fp": FY, Q1, Q2, Q3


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
        facts.extend(f for f in (_to_fact(metric, c, accession_number) for c in picked))
    return ExtractionResult(facts=facts, metrics_missing=missing, fiscal_year_end=fiscal_year_end)


def _entries(payload: dict[str, Any], tag: str, unit: str) -> list[dict[str, Any]]:
    taxonomy, _, name = tag.partition(":")
    by_unit = payload.get("facts", {}).get(taxonomy, {}).get(name, {}).get("units", {})
    entries: list[dict[str, Any]] = by_unit.get(unit, [])
    return entries


def _candidate(tag: str, entry: dict[str, Any]) -> _Candidate:
    return _Candidate(
        tag=tag,
        start=date.fromisoformat(entry["start"]) if entry.get("start") else None,
        end=date.fromisoformat(entry["end"]),
        # str() first: going through float would add binary rounding noise.
        value=Decimal(str(entry["val"])),
        filed=date.fromisoformat(entry["filed"]) if entry.get("filed") else None,
        fiscal_period=entry.get("fp"),
    )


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
        found: list[_Candidate] = []
        for entry in _entries(payload, tag, metric.unit):
            if entry.get("accn") != accession_number or "end" not in entry or "val" not in entry:
                continue
            candidate = _candidate(tag, entry)
            if metric.kind == "duration" and not _is_annual(candidate.start, candidate.end, config):
                continue  # quarters and odd stubs repeated inside a 10-K
            if metric.kind == "instant" and candidate.start is not None:
                continue
            found.append(candidate)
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
) -> list[_Candidate]:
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
        return [c for c in (current, prior) if c is not None]
    return []


def _is_year_earlier(end: date, fiscal_year_end: date, config: FinancialMetricsConfig) -> bool:
    return config.annual_min_days <= (fiscal_year_end - end).days <= config.annual_max_days


def _to_fact(
    metric: MetricConfig, c: _Candidate, accession: str, form: str = "10-K"
) -> ExtractedFact:
    return ExtractedFact(
        metric=metric.name,
        xbrl_tag=c.tag,
        period_start=c.start,
        period_end=c.end,
        value=c.value,
        unit=metric.unit,
        source_form=form,
        source_accession=accession,
        source_filed=c.filed,
        fiscal_period=c.fiscal_period or ("FY" if form == "10-K" else None),
    )


# --- the latest quarterly report (10-Q) -----------------------------------------------


@dataclass
class QuarterlyExtraction:
    facts: list[ExtractedFact]
    accession: str | None  # the 10-Q the figures come from; None = no newer 10-Q
    fiscal_period: str | None  # "Q1", "Q2" or "Q3"
    period_end: date | None  # the quarter's last day
    filed: date | None


NO_QUARTER = QuarterlyExtraction(
    facts=[], accession=None, fiscal_period=None, period_end=None, filed=None
)


def extract_quarterly_facts(
    payload: dict[str, Any], config: FinancialMetricsConfig, annual_year_end: date
) -> QuarterlyExtraction:
    """The configured metrics from the company's LATEST 10-Q, if that 10-Q is
    for a period after the 10-K's fiscal year end (`annual_year_end`).

    What a 10-Q contains, and what is kept:
      - balance-sheet values at the quarter end. A 10-Q also repeats the last
        fiscal year end (already stored from the 10-K) and sometimes older
        quarter ends; only the quarter end itself is kept.
      - flows (revenue, net income, cash flow) for several periods: the quarter
        alone and the year to date, each with the same span a year earlier. The
        LONGEST period ending at the quarter end is kept -- the year to date --
        with its prior-year counterpart. For Q1 that is the quarter itself.

    A 10-K filed after the 10-Q makes the 10-Q obsolete, hence the date check.
    Pure function: no I/O, no DB; nothing is estimated.
    """
    accession = _latest_quarterly_accession(payload, config)
    if accession is None:
        return NO_QUARTER

    per_metric = {m.name: _quarterly_candidates(payload, accession, m) for m in config.metrics}
    ends = [c.end for tags in per_metric.values() for cs in tags.values() for c in cs]
    if not ends or max(ends) <= annual_year_end:
        return NO_QUARTER
    quarter_end = max(ends)

    facts: list[ExtractedFact] = []
    for metric in config.metrics:
        picked = _pick_quarterly(metric, per_metric[metric.name], quarter_end, config)
        facts.extend(_to_fact(metric, c, accession, form="10-Q") for c in picked)
    if not facts:
        return NO_QUARTER
    current = next(f for f in facts if f.period_end == quarter_end)
    return QuarterlyExtraction(
        facts=facts,
        accession=accession,
        fiscal_period=current.fiscal_period,
        period_end=quarter_end,
        filed=current.source_filed,
    )


def _latest_quarterly_accession(
    payload: dict[str, Any], config: FinancialMetricsConfig
) -> str | None:
    """The 10-Q filed most recently, over all the configured metrics' tags."""
    newest: tuple[str, str] | None = None  # (filed date, accession)
    for metric in config.metrics:
        for tag in metric.tags:
            for entry in _entries(payload, tag, metric.unit):
                if entry.get("form") in config.quarterly_forms and entry.get("filed"):
                    key = (entry["filed"], entry.get("accn", ""))
                    if newest is None or key > newest:
                        newest = key
    return newest[1] if newest else None


def _quarterly_candidates(
    payload: dict[str, Any], accession: str, metric: MetricConfig
) -> dict[str, list[_Candidate]]:
    result: dict[str, list[_Candidate]] = {}
    for tag in metric.tags:
        found = [
            _candidate(tag, entry)
            for entry in _entries(payload, tag, metric.unit)
            if entry.get("accn") == accession and "end" in entry and "val" in entry
        ]
        if found:
            result[tag] = found
    return result


def _pick_quarterly(
    metric: MetricConfig,
    by_tag: dict[str, list[_Candidate]],
    quarter_end: date,
    config: FinancialMetricsConfig,
) -> list[_Candidate]:
    for tag in metric.tags:  # first tag (priority order) with a value for this quarter wins
        candidates = by_tag.get(tag, [])
        if metric.kind == "instant":
            current = next(
                (c for c in candidates if c.end == quarter_end and c.start is None), None
            )
            if current is not None:
                return [current]
            continue
        ending_now = [c for c in candidates if c.end == quarter_end and c.start is not None]
        if not ending_now:
            continue
        year_to_date = max(ending_now, key=_span_days)  # the longest period = the year to date
        prior = next(
            (
                c
                for c in candidates
                if c.start is not None
                and _is_year_earlier(c.end, quarter_end, config)
                and abs(_span_days(c) - _span_days(year_to_date))
                <= config.period_match_tolerance_days
            ),
            None,
        )
        return [c for c in (year_to_date, prior) if c is not None]
    return []


def _span_days(candidate: _Candidate) -> int:
    assert candidate.start is not None
    return (candidate.end - candidate.start).days
