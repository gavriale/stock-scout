from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.financial_fact import FinancialFact
from app.services.xbrl_facts import ExtractedFact


def replace_facts(db: Session, filing_id: int, facts: list[ExtractedFact]) -> None:
    """Make the stored facts for a filing exactly `facts`. Delete-then-insert
    inside the caller's transaction, so re-running never duplicates rows
    (flush only; the service commits, same as the other repositories).
    """
    db.execute(delete(FinancialFact).where(FinancialFact.filing_id == filing_id))
    db.add_all(
        FinancialFact(
            filing_id=filing_id,
            metric=f.metric,
            xbrl_tag=f.xbrl_tag,
            period_start=f.period_start,
            period_end=f.period_end,
            value=f.value,
            unit=f.unit,
            source_form=f.source_form,
            source_accession=f.source_accession,
            source_filed=f.source_filed,
            fiscal_period=f.fiscal_period,
        )
        for f in facts
    )
    db.flush()


def get_for_filing(db: Session, filing_id: int) -> list[FinancialFact]:
    stmt = (
        select(FinancialFact)
        .where(FinancialFact.filing_id == filing_id)
        .order_by(FinancialFact.metric, FinancialFact.period_end.desc())
    )
    return list(db.execute(stmt).scalars())
