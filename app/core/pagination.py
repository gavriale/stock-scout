from dataclasses import dataclass
from typing import Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel

T = TypeVar("T")


@dataclass
class PaginationParams:
    limit: int
    offset: int


def pagination_params(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginationParams:
    """Shared `?limit=&offset=` dependency for list endpoints.

    `Query(20, ge=1, le=100)` both sets the default and validates the
    range -- an out-of-range value becomes a 422 before the route body
    ever runs, the same role `@Min`/`@Max` bean-validation annotations play
    on a Spring `@RequestParam`.
    """
    return PaginationParams(limit=limit, offset=offset)


class Page(BaseModel, Generic[T]):
    """Generic paginated response envelope. `Page[ThemeOut]` fixes T to
    ThemeOut for one route's response_model -- Python generics, resolved at
    class-definition time, standing in for Java's `Page<ThemeDto>`."""

    items: list[T]
    total: int
    limit: int
    offset: int
