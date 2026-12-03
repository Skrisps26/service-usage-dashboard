from datetime import date
from pathlib import Path

from app.usage import load_usage


DATA_FILE = Path(__file__).resolve().parents[1] / "service-usage.json"


def test_normalizes_supplied_export():
    dataset = load_usage(DATA_FILE)
    assert dataset.metadata.services == (
        "auth-api",
        "ledger",
        "media-resize",
        "notifications",
        "payments-api",
        "reports",
        "search",
        "web-gateway",
    )
    assert len(dataset.rows) == 238
    assert dataset.metadata.duplicates_removed == 1
    assert dataset.metadata.conflicting_keys == 1

    by_day = {(row.date, row.service): row for row in dataset.rows}
    assert (date(2026, 10, 19), "payments-api") not in by_day
    assert (date(2026, 10, 19), "web-gateway") not in by_day
    payments = [
        row for row in dataset.rows
        if row.date == date(2026, 10, 12) and row.service == "payments-api"
    ]
    assert [row.requests for row in payments] == [92895]

    search = by_day[date(2026, 10, 9), "search"]
    assert (search.requests, search.errors, search.cost_cents) == (273809, 1695, None)
    media = by_day[date(2026, 10, 5), "media-resize"]
    assert (media.requests, media.errors, media.p95_ms) == (56975, 584, None)
