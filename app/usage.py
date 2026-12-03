"""Load and normalize daily service observations without rewriting the export."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)


def _iso_date(value: str) -> date:
    if isinstance(value, str):
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    raise ValueError("expected a YYYY-MM-DD date")


NonnegativeInt = Annotated[int, Field(strict=True, ge=0)]
NonblankStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _SourceRow(BaseModel):
    date: Annotated[date, BeforeValidator(_iso_date)]
    service: Annotated[NonblankStr, BeforeValidator(lambda value: value.casefold() if isinstance(value, str) else value)]
    region: NonblankStr
    requests: NonnegativeInt
    errors: NonnegativeInt
    p95_ms: NonnegativeInt | None
    cost_usd: Annotated[Decimal, Field(allow_inf_nan=False, decimal_places=2)]

    @model_validator(mode="after")
    def check_error_count(self) -> Self:
        if self.errors > self.requests:
            raise ValueError("errors cannot exceed requests")
        return self


class Observation(BaseModel):
    date: date
    service: str
    region: str
    requests: int
    errors: int
    p95_ms: int | None
    cost_cents: int | None


class DatasetMetadata(BaseModel):
    start: date
    end: date
    services: tuple[str, ...]
    duplicates_removed: int
    conflicting_keys: int


@dataclass(frozen=True)
class UsageDataset:
    metadata: DatasetMetadata
    rows: tuple[Observation, ...]


_export = TypeAdapter(Annotated[list[_SourceRow], Field(min_length=1)])


def load_usage(path: Path) -> UsageDataset:
    """Validate the export, collapse exact duplicates, and quarantine conflicting keys."""
    try:
        source = _export.validate_python(json.loads(path.read_bytes(), parse_float=Decimal))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid usage export {path}: {exc}") from exc

    groups = defaultdict(list)
    for row in source:
        groups[row.date, row.service, row.region].append(row)

    rows = []
    duplicates = conflicts = 0
    for first, *rest in groups.values():
        if any(row != first for row in rest):
            conflicts += 1
            continue
        duplicates += len(rest)
        numerator, denominator = first.cost_usd.as_integer_ratio()
        rows.append(Observation(
            date=first.date,
            service=first.service,
            region=first.region,
            requests=first.requests,
            errors=first.errors,
            p95_ms=first.p95_ms,
            cost_cents=numerator * 100 // denominator if numerator >= 0 else None,
        ))

    return UsageDataset(
        metadata=DatasetMetadata(
            start=min(row.date for row in source),
            end=max(row.date for row in source),
            services=tuple(sorted({row.service for row in source})),
            duplicates_removed=duplicates,
            conflicting_keys=conflicts,
        ),
        rows=tuple(rows),
    )
