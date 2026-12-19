"""
Unit tests for Market News PR 4:
  - Ticker news statistics & filing-burst detection
  - GET /api/news/ticker/{root}?days=90 route
"""
import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.news_service import compute_ticker_news_stats


class TestFilingBurstStats:
    def test_detects_filing_burst_when_recent_week_is_3x_prior_avg(self):
        today = datetime.date(2026, 12, 19)
        # 4 filings in the last 7 days vs 5 filings spread over the prior 83 days (~0.42/wk)
        rows = [
            {"category": "material", "published_at": datetime.datetime(2026, 12, 18, 18, 0)},
            {"category": "material", "published_at": datetime.datetime(2026, 12, 17, 19, 0)},
            {"category": "proventos", "published_at": datetime.datetime(2026, 12, 16, 10, 0)},
            {"category": "routine", "published_at": datetime.datetime(2026, 12, 15, 11, 0)},
            {"category": "routine", "published_at": datetime.datetime(2026, 11, 20, 10, 0)},
            {"category": "routine", "published_at": datetime.datetime(2026, 11, 10, 10, 0)},
            {"category": "routine", "published_at": datetime.datetime(2026, 10, 25, 10, 0)},
            {"category": "routine", "published_at": datetime.datetime(2026, 10, 10, 10, 0)},
            {"category": "other", "published_at": datetime.datetime(2026, 9, 25, 10, 0)},
        ]
        stats = compute_ticker_news_stats(rows, days=90, today=today)
        assert stats["total"] == 9
        assert stats["last_7d_count"] == 4
        assert stats["filing_burst"] is True
        assert stats["by_category"] == {"material": 2, "proventos": 1, "routine": 5, "other": 1}

    def test_no_burst_when_cadence_is_normal(self):
        today = datetime.date(2026, 12, 19)
        # 1 filing in the last 7 days, 12 prior filings (~1/wk)
        rows = [{"category": "routine", "published_at": datetime.datetime(2026, 12, 17, 10, 0)}]
        for w in range(1, 13):
            d = today - datetime.timedelta(days=w * 7)
            rows.append({"category": "routine", "published_at": datetime.datetime.combine(d, datetime.time(10, 0))})

        stats = compute_ticker_news_stats(rows, days=90, today=today)
        assert stats["last_7d_count"] == 1
        assert stats["filing_burst"] is False


@patch("app.api.routes.get_ticker_news_history")
def test_ticker_history_endpoint(mock_hist):
    mock_hist.return_value = {
        "root": "DIRR",
        "ticker": "DIRR3.SA",
        "days": 90,
        "total": 4,
        "last_7d_count": 3,
        "weekly_avg": 0.31,
        "filing_burst": True,
        "by_category": {"material": 2, "proventos": 1, "routine": 1, "other": 0},
        "metrics": None,
        "prices": [{"date": "2026-12-17", "close": 28.5}],
        "items": [],
    }
    client = TestClient(app)
    resp = client.get("/api/news/ticker/DIRR3.SA?days=90")
    assert resp.status_code == 200
    mock_hist.assert_called_once_with(root="DIRR3.SA", days=90, market="BR")
    body = resp.json()
    assert body["filing_burst"] is True
    assert body["ticker"] == "DIRR3.SA"
