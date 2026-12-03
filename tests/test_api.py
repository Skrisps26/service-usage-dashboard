import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_usage_report_filters_and_totals():
    with TestClient(app) as client:
        response = client.get("/api/usage")
        assert response.status_code == 200
        report = response.json()
        assert report["filters"] == {"service": None, "start": "2026-10-24", "end": "2026-10-30"}
        assert len(report["rows"]) == 56
        assert report["summary"] == {
            "requests": 10454127,
            "errors": 62655,
            "error_rate": pytest.approx(0.0059933268),
            "cost_cents": 397471,
        }
        assert report["services"][0]["service"] == "search"
        assert report["attention"] == {
            "service": "search",
            "recent_rate": pytest.approx(0.02695083),
            "previous_rate": pytest.approx(0.00840513),
            "recent_errors": 42156,
        }

        response = client.get("/api/usage", params={
            "service": "search", "start": "2026-10-30", "end": "2026-10-30",
        })
        assert response.status_code == 200
        daily = response.json()
        assert len(daily["rows"]) == 1
        row = daily["rows"][0]
        assert (row["service"], row["date"], row["p95_ms"]) == ("search", "2026-10-30", 1389)
        assert (daily["summary"]["requests"], daily["summary"]["errors"]) == (276439, 9911)
        assert daily["summary"]["error_rate"] == pytest.approx(9911 / 276439)
        assert daily["attention"] == report["attention"]

        response = client.get("/api/usage", params={
            "service": "web-gateway", "start": "2026-10-19", "end": "2026-10-19",
        })
        assert response.status_code == 200
        missing = response.json()
        assert missing["rows"] == []
        assert missing["summary"]["error_rate"] is None
        assert missing["summary"]["cost_cents"] is None
        assert missing["quality"]["missing_service_days"] == [
            {"service": "web-gateway", "date": "2026-10-19"},
        ]
        assert missing["attention"] is None


@pytest.mark.parametrize(("params", "message"), [
    ({"service": "unknown"}, "Unknown service"),
    ({"start": "2026-10-32"}, "start must be a YYYY-MM-DD date"),
    ({"end": "2026-11-01"}, "end must be between"),
    ({"start": "2026-10-30", "end": "2026-10-29"}, "start must be on or before end"),
])
def test_usage_report_rejects_invalid_filters(params, message):
    with TestClient(app) as client:
        response = client.get("/api/usage", params=params)
    assert response.status_code == 422
    assert message in response.json()["detail"]
