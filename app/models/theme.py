from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Theme(Base):
    """A thin DB mirror of a theme defined in data/themes/<slug>.yaml.

    The YAML file is the source of truth for theme content (seed tickers,
    keywords); this row just gives other tables a stable integer id to
    foreign-key against, instead of repeating the slug string everywhere.
    """

    __tablename__ = "theme"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
