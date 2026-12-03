"""Read the valuation report's inputs out of SEC's XBRL company-facts payload: several years of
annual figures, the latest quarter's balance sheet, the trailing twelve months (TTM), and the
cover-page share count.

Unlike app/services/xbrl_facts.py (one filing, current and prior year, for the brief), this reads
the whole history in the payload, because the report shows about eleven years side by side.

Pure functions: no I/O, no DB. A figure no tag supports is absent from the result, never estimated.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.config_models import HistoryMetricConfig, ValuationHistoryConfig

SHARES_COVER = "shares_cover"  # the cover-page count is not tied to a fiscal period end


@dataclass(frozen=True)
class Point:
    """One number and where it came from."""

    value: Decimal
    tag: str  # the XBRL tag that carried it, e.g. "us-gaap:Revenues"
    end: date
    accession: str | None
    filed: date | None


@dataclass
class HistoryFacts:
    annual: dict[str, dict[int, Point]] = field(default_factory=dict)  # metric -> fiscal year
    fiscal_year_ends: dict[int, date] = field(default_factory=dict)
    quarter_end: date | None = None  # the latest 10-Q's period end, if newer than the last 10-K
    quarter_instants: dict[str, Point] = field(default_factory=dict)  # balance sheet at quarter_end
    ttm: dict[str, Decimal] = field(default_factory=dict)  # trailing twelve months, flows only
    cover_shares: Point | None = None
    metrics_missing: list[str] = field(
        default_factory=list
    )  # required metrics with no annual value


@dataclass(frozen=True)
class _Entry:
    point: Point
    start: date | None
    form: str | None


def extract_history(payload: dict[str, Any], config: ValuationHistoryConfig) -> HistoryFacts:
    entries = {m.name: _entries(payload, m) for m in config.metrics}
    metrics = {m.name: m for m in config.metrics}

    anchor = metrics[config.anchor_metric]
    anchor_ends = sorted(_annual_by_end(entries[anchor.name], anchor, config))
    fiscal_year_ends = {end.year: end for end in anchor_ends[-config.years :]}
    if not fiscal_year_ends:
        return HistoryFacts(metrics_missing=[m.name for m in config.metrics if not m.optional])

    annual: dict[str, dict[int, Point]] = {}
    for m in config.metrics:
        if m.name == SHARES_COVER:
            continue
        by_end = (
            _annual_by_end(entries[m.name], m, config)
            if m.kind == "duration"
            else _instant_by_end(entries[m.name], m)
        )
        series: dict[int, Point] = {}
        for end, entry in by_end.items():
            year = _fiscal_year_of(end, fiscal_year_ends, config)
            if year is not None:
                series[year] = entry.point
        annual[m.name] = series

    last_year = max(fiscal_year_ends)
    facts = HistoryFacts(annual=annual, fiscal_year_ends=fiscal_year_ends)
    facts.metrics_missing = [
        m.name for m in config.metrics if not m.optional and not annual.get(m.name)
    ]
    facts.cover_shares = _latest(entries.get(SHARES_COVER, []))

    quarter_end = _latest_quarter_end(entries, fiscal_year_ends[last_year], config)
    if quarter_end is not None:
        facts.quarter_end = quarter_end
        for m in config.metrics:
            if m.kind == "instant" and m.name != SHARES_COVER:
                point = _instant_at(entries[m.name], m, quarter_end)
                if point is not None:
                    facts.quarter_instants[m.name] = point
            elif m.kind == "duration" and not m.average:
                fiscal_year = annual.get(m.name, {}).get(last_year)
                ttm = _trailing_twelve_months(entries[m.name], m, fiscal_year, quarter_end, config)
                if ttm is not None:
                    facts.ttm[m.name] = ttm
    return facts


def _entries(payload: dict[str, Any], metric: HistoryMetricConfig) -> list[_Entry]:
    found: list[_Entry] = []
    for tag in metric.tags:
        taxonomy, _, name = tag.partition(":")
        rows = payload.get("facts", {}).get(taxonomy, {}).get(name, {}).get("units", {})
        for row in rows.get(metric.unit, []):
            if "end" not in row or "val" not in row:
                continue
            point = Point(
                # str() first: going through float would add binary rounding noise.
                value=Decimal(str(row["val"])),
                tag=tag,
                end=date.fromisoformat(row["end"]),
                accession=row.get("accn"),
                filed=date.fromisoformat(row["filed"]) if row.get("filed") else None,
            )
            start = date.fromisoformat(row["start"]) if row.get("start") else None
            found.append(_Entry(point, start, row.get("form")))
    return found


def _order(entry: _Entry, metric: HistoryMetricConfig) -> tuple[int, int]:
    """Which entry wins when several describe the same period: the tag listed first, then the
    most recently filed (a later filing restates an earlier figure)."""
    filed = entry.point.filed.toordinal() if entry.point.filed else 0
    return (metric.tags.index(entry.point.tag), -filed)


def _best_per_end(
    entries: list[_Entry], metric: HistoryMetricConfig, keep: Callable[[_Entry], bool]
) -> dict[date, _Entry]:
    best: dict[date, _Entry] = {}
    for entry in entries:
        if not keep(entry):
            continue
        current = best.get(entry.point.end)
        if current is None or _order(entry, metric) < _order(current, metric):
            best[entry.point.end] = entry
    return best


def _annual_by_end(
    entries: list[_Entry], metric: HistoryMetricConfig, config: ValuationHistoryConfig
) -> dict[date, _Entry]:
    return _best_per_end(
        entries,
        metric,
        lambda e: e.start is not None
        and config.annual_min_days <= (e.point.end - e.start).days <= config.annual_max_days,
    )


def _instant_by_end(entries: list[_Entry], metric: HistoryMetricConfig) -> dict[date, _Entry]:
    return _best_per_end(entries, metric, lambda e: e.start is None)


def _fiscal_year_of(
    end: date, fiscal_year_ends: dict[int, date], config: ValuationHistoryConfig
) -> int | None:
    """The fiscal year whose end this date is (within the tolerance), else None. A year is named
    after the calendar year its last day falls in."""
    for year, fiscal_end in fiscal_year_ends.items():
        if abs((end - fiscal_end).days) <= config.period_match_tolerance_days:
            return year
    return None


def _latest(entries: list[_Entry]) -> Point | None:
    if not entries:
        return None
    newest = max(entries, key=lambda e: (e.point.end, e.point.filed or date.min))
    return newest.point


def _latest_quarter_end(
    entries: dict[str, list[_Entry]], last_fiscal_end: date, config: ValuationHistoryConfig
) -> date | None:
    """The newest period end reported in a 10-Q that falls after the last fiscal year end."""
    ends = [
        e.point.end
        for name, rows in entries.items()
        if name != SHARES_COVER
        for e in rows
        if e.form in config.quarterly_forms
        and (e.point.end - last_fiscal_end).days > config.period_match_tolerance_days
    ]
    return max(ends) if ends else None


def _instant_at(entries: list[_Entry], metric: HistoryMetricConfig, end: date) -> Point | None:
    candidates = _instant_by_end(entries, metric)
    entry = candidates.get(end)
    return entry.point if entry else None


def _trailing_twelve_months(
    entries: list[_Entry],
    metric: HistoryMetricConfig,
    last_fiscal_year: Point | None,
    quarter_end: date,
    config: ValuationHistoryConfig,
) -> Decimal | None:
    """Last fiscal year + this year's year-to-date - last year's same year-to-date.

    A 10-Q reports the year to date (for Q3: nine months) and the same span a year earlier. That
    gives the last four quarters without needing each quarter alone, which Q4 never has (a 10-K
    covers it). Needs the year-to-date and its prior-year twin from the SAME tag, else None.
    """
    if last_fiscal_year is None:
        return None
    for tag in metric.tags:
        flows = [e for e in entries if e.point.tag == tag and e.start is not None]
        this_year = [
            e for e in flows if e.point.end == quarter_end and _span(e) < config.annual_min_days
        ]
        if not this_year:
            continue
        year_to_date = max(this_year, key=_span)
        prior = next(
            (
                e
                for e in flows
                if config.annual_min_days
                <= (quarter_end - e.point.end).days
                <= config.annual_max_days
                and abs(_span(e) - _span(year_to_date)) <= config.period_match_tolerance_days
            ),
            None,
        )
        if prior is not None:
            return last_fiscal_year.value + year_to_date.point.value - prior.point.value
    return None


def _span(entry: _Entry) -> int:
    assert entry.start is not None
    return (entry.point.end - entry.start).days


SHARE_METRICS = ("shares_balance_sheet", "shares_diluted")


def adjust_shares_for_splits(facts: HistoryFacts, splits: list[tuple[date, float]]) -> int:
    """Express every reported share count in today's shares, using the stock-split list.

    SEC reports each count as it stood in the filing that contains it, before any LATER split. So a
    count is multiplied by every split whose date is after the filing's date. Returns how many
    figures were changed. With no splits (or none after a filing) nothing changes.
    """

    def factor(point: Point) -> float:
        if point.filed is None:
            return 1.0
        out = 1.0
        for on, ratio in splits:
            if on > point.filed:
                out *= ratio
        return out

    def adjusted(point: Point) -> Point:
        f = factor(point)
        return point if f == 1.0 else replace(point, value=point.value * Decimal(str(f)))

    changed = 0
    for name in SHARE_METRICS:
        for year, point in list(facts.annual.get(name, {}).items()):
            new = adjusted(point)
            changed += new is not point
            facts.annual[name][year] = new
        quarter = facts.quarter_instants.get(name)
        if quarter is not None:
            new = adjusted(quarter)
            changed += new is not quarter
            facts.quarter_instants[name] = new
    if facts.cover_shares is not None:
        new = adjusted(facts.cover_shares)
        changed += new is not facts.cover_shares
        facts.cover_shares = new
    return changed
