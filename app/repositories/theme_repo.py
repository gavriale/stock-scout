from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.tag import CompanyThemeTag
from app.models.theme import Theme

# Repositories never commit -- they flush (so the row gets an id and is
# visible within the current transaction) and leave the commit/rollback
# decision to whoever owns the unit of work (a route, a service, a script).
# Same reasoning as not calling SaveChanges() inside an EF Core repository
# method.


def get_by_slug(db: Session, slug: str) -> Theme | None:
    return db.execute(select(Theme).where(Theme.slug == slug)).scalar_one_or_none()


def upsert_theme(db: Session, *, slug: str, name: str) -> Theme:
    theme = get_by_slug(db, slug)
    if theme is None:
        theme = Theme(slug=slug, name=name)
        db.add(theme)
    else:
        theme.name = name
    db.flush()
    return theme


def get_themes_for_company(db: Session, company_id: int) -> list[Theme]:
    """The themes a company belongs to, in a stable order."""
    stmt = (
        select(Theme)
        .join(CompanyThemeTag, CompanyThemeTag.theme_id == Theme.id)
        .where(CompanyThemeTag.company_id == company_id)
        .order_by(Theme.slug)
    )
    return list(db.execute(stmt).scalars().all())


def list_themes(db: Session, *, limit: int, offset: int) -> tuple[list[Theme], int]:
    total = db.execute(select(func.count()).select_from(Theme)).scalar_one()
    stmt = select(Theme).order_by(Theme.slug).limit(limit).offset(offset)
    items = db.execute(stmt).scalars().all()
    return list(items), total
