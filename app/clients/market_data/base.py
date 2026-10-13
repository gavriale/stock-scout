from abc import ABC, abstractmethod
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class CompanyFundamentals(BaseModel):
    """The normalized shape every provider returns, real or fake.

    All the financial fields are optional: a small-cap name can genuinely
    lack a meaningful P/E (unprofitable) or a reported gross margin. None
    means "we don't know this," never "assume zero" -- the scoring model
    depends on that distinction.
    """

    symbol: str
    description: str | None = None
    pe_ratio: Decimal | None = None
    eps: Decimal | None = None
    revenue_growth_yoy: Decimal | None = None
    gross_margin: Decimal | None = None
    debt_to_equity: Decimal | None = None
    cash: Decimal | None = None
    cash_burn_quarterly: Decimal | None = None
    as_of_date: date


class MarketDataProvider(ABC):
    """Every external fundamentals source implements this -- real API or
    test fixture. Code that screens companies depends on this interface,
    never on a concrete provider, so swapping one for the other (or mocking
    it in a test) never touches screening_service.py.

    Java/C# comparison: this is an ABC the same way you'd declare a Java
    `interface` or a C# `interface` -- `@abstractmethod` is what makes a
    subclass that skips `get_fundamentals` fail at instantiation, not just
    at the call site.
    """

    name: str

    @abstractmethod
    async def get_fundamentals(self, symbol: str) -> CompanyFundamentals: ...
