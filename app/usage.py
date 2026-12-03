"""Load and normalize daily service observations without rewriting the export."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Iterable, Self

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

    @property
    def error_rate(self) -> float | None:
        return self.errors / self.requests if self.requests else None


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


class FilterError(ValueError):
    """The requested report scope is invalid."""


class ReportFilters(BaseModel):
    service: str | None
    start: date
    end: date


class Totals(BaseModel):
    requests: int
    errors: int
    error_rate: float | None
    cost_cents: int | None


class ServiceTotals(Totals):
    service: str


class MissingDay(BaseModel):
    date: date
    service: str


class Quality(BaseModel):
    missing_service_days: list[MissingDay]
    missing_p95_rows: int
    excluded_cost_rows: int


class Attention(BaseModel):
    service: str
    recent_rate: float
    previous_rate: float
    recent_errors: int


class UsageReport(BaseModel):
    filters: ReportFilters
    dataset: DatasetMetadata
    summary: Totals
    services: list[ServiceTotals]
    rows: list[Observation]
    quality: Quality
    attention: Attention | None


def _filter_date(name: str, value: str | None, dataset: DatasetMetadata) -> date | None:
    if not value:
        return None
    try:
        parsed = _iso_date(value)
    except ValueError as exc:
        raise FilterError(f"{name} must be a YYYY-MM-DD date.") from exc
    if not dataset.start <= parsed <= dataset.end:
        raise FilterError(f"{name} must be between {dataset.start} and {dataset.end}.")
    return parsed


def _days(start: date, end: date) -> Iterable[date]:
    return (start + timedelta(days=offset) for offset in range((end - start).days + 1))


def _totals(rows: Iterable[Observation]) -> Totals:
    requests = errors = 0
    cost = None
    for row in rows:
        requests += row.requests
        errors += row.errors
        if row.cost_cents is not None:
            cost = (cost or 0) + row.cost_cents
    return Totals(
        requests=requests,
        errors=errors,
        error_rate=errors / requests if requests else None,
        cost_cents=cost,
    )


def _attention(dataset: UsageDataset, services: tuple[str, ...], end: date) -> Attention | None:
    if (end - dataset.metadata.start).days < 13:
        return None
    first = end - timedelta(days=13)
    cutoff = end - timedelta(days=6)
    by_service = defaultdict(list)
    for row in dataset.rows:
        if first <= row.date <= end and row.service in services:
            by_service[row.service].append(row)

    candidates = []
    for service, rows in by_service.items():
        if len({row.date for row in rows}) != 14:
            continue
        prior = _totals(row for row in rows if row.date < cutoff)
        recent = _totals(row for row in rows if row.date >= cutoff)
        if not prior.requests or not recent.requests:
            continue
        prior_rate = Fraction(prior.errors, prior.requests)
        recent_rate = Fraction(recent.errors, recent.requests)
        increase = recent_rate - prior_rate
        if increase >= Fraction(1, 400):
            candidates.append((-increase, -recent.errors, service, Attention(
                service=service,
                recent_rate=float(recent_rate),
                previous_rate=float(prior_rate),
                recent_errors=recent.errors,
            )))
    return min(candidates, key=lambda candidate: candidate[:3])[3] if candidates else None


def build_report(
    dataset: UsageDataset,
    *,
    service: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> UsageReport:
    """Summarize recorded rows and report coverage for the requested scope."""
    metadata = dataset.metadata
    service = (service or "").strip().casefold() or None
    if service and service not in metadata.services:
        raise FilterError(f"Unknown service: {service}.")
    services = (service,) if service else metadata.services

    through = _filter_date("end", end, metadata) or metadata.end
    default_start = through - timedelta(days=min(6, (through - metadata.start).days))
    since = _filter_date("start", start, metadata) or default_start
    if since > through:
        raise FilterError("start must be on or before end.")

    rows = sorted(
        (row for row in dataset.rows if since <= row.date <= through and row.service in services),
        key=lambda row: (-row.date.toordinal(), row.service, row.region),
    )
    by_service = defaultdict(list)
    observed = set()
    for row in rows:
        by_service[row.service].append(row)
        observed.add((row.date, row.service))
    service_totals = [
        ServiceTotals(service=name, **_totals(observations).model_dump())
        for name, observations in by_service.items()
    ]
    service_totals.sort(key=lambda entry: (-entry.errors, entry.service))

    return UsageReport(
        filters=ReportFilters(service=service, start=since, end=through),
        dataset=metadata,
        summary=_totals(rows),
        services=service_totals,
        rows=rows,
        quality=Quality(
            missing_service_days=[
                MissingDay(date=day, service=name)
                for day in _days(since, through)
                for name in services
                if (day, name) not in observed
            ],
            missing_p95_rows=sum(row.p95_ms is None for row in rows),
            excluded_cost_rows=sum(row.cost_cents is None for row in rows),
        ),
        attention=_attention(dataset, services, through),
    )
