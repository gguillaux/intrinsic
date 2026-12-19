"""
Unit tests for Market News PR 3:
  - Chunked B3 fetching (<=7-day windows) + NewsFetchLog skipping
  - Date range, categories, types, tickers, and limit query parameters
"""
import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.news_service import compute_fetch_chunks


class TestComputeFetchChunks:
    def test_splits_15_days_into_7_day_chunks(self):
        chunks = compute_fetch_chunks(
            datetime.date(2026, 12, 1),
            datetime.date(2026, 12, 15),
            fetched_dates=set(),
            today=datetime.date(2026, 12, 19),
        )
        assert chunks == [
            (datetime.date(2026, 12, 1), datetime.date(2026, 12, 7)),
            (datetime.date(2026, 12, 8), datetime.date(2026, 12, 14)),
            (datetime.date(2026, 12, 15), datetime.date(2026, 12, 15)),
        ]

    def test_skips_logged_past_days_but_always_fetches_today(self):
        today = datetime.date(2026, 12, 19)
        logged = {"2026-12-16", "2026-12-17", "2026-12-19"}  # even if today were logged
        chunks = compute_fetch_chunks(
            datetime.date(2026, 12, 15),
            datetime.date(2026, 12, 19),
            fetched_dates=logged,
            today=today,
        )
        assert chunks == [
            (datetime.date(2026, 12, 15), datetime.date(2026, 12, 15)),
            (datetime.date(2026, 12, 18), datetime.date(2026, 12, 19)),
        ]

    def test_all_past_days_logged_returns_empty(self):
        chunks = compute_fetch_chunks(
            datetime.date(2026, 12, 10),
            datetime.date(2026, 12, 12),
            fetched_dates={"2026-12-10", "2026-12-11", "2026-12-12"},
            today=datetime.date(2026, 12, 19),
        )
        assert chunks == []


@patch("app.api.routes.fetch_and_store_news")
def test_news_route_forwards_range_and_filters(mock_fetch):
    mock_fetch.return_value = []
    client = TestClient(app)
    resp = client.get(
        "/api/news?from=2026-12-10&to=2026-12-17&categories=material,proventos"
        "&types=Fato+Relevante,Aviso&tickers=PETR4,VALE3&limit=300&include_reaction=false"
    )
    assert resp.status_code == 200
    mock_fetch.assert_called_once_with(
        target_date_str=None,
        watch=None,
        index=None,
        include_reaction=False,
        from_date_str="2026-12-10",
        to_date_str="2026-12-17",
        categories="material,proventos",
        types="Fato Relevante,Aviso",
        tickers="PETR4,VALE3",
        limit=300,
    )
