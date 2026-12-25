"""PostgreSQL query constructs for both supported SQLAlchemy APIs."""

from typing import Any

from sqlalchemy import Select
from sqlalchemy.dialects import postgresql


def distinct_on(statement: Select, *columns: Any) -> Select:
    """Select the first ordered row per key without changing the caller's ORDER BY."""
    if hasattr(postgresql, "distinct_on"):  # SQLAlchemy 2.1+
        return statement.ext(postgresql.distinct_on(*columns))
    return statement.distinct(*columns)
