"""
Tests for performance, concurrency, and caching optimizations:
  - GZipMiddleware compresses large JSON responses
  - evaluate_ticker TTL cache hit & reset_valuation_cache()
  - _read_many_from_cache batch lookup
  - Sync route definitions (no event-loop blocking on sync I/O)
"""
import inspect
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi.testclient import TestClient

from app.api.routes import clear_cache, get_news, update_cache_config
from app.main import app
from app.models import ParsedMetricsCache
from app.services.data_service import _read_many_from_cache, _write_to_cache
from app.services.valuation_service import evaluate_ticker, reset_valuation_cache


def test_io_routes_are_synchronous_def():
    assert not inspect.iscoroutinefunction(get_news)
    assert not inspect.iscoroutinefunction(update_cache_config)
    assert not inspect.iscoroutinefunction(clear_cache)


def test_gzip_middleware_compresses_large_response():
    payload = [
        {"ticker": f"TICK{i}", "name": "Long Company Name " * 5, "price": 100.0 + i}
        for i in range(60)
    ]
    client = TestClient(app)
    with patch("app.api.routes.fetch_and_store_news", return_value=payload):
        resp = client.get("/api/news", headers={"Accept-Encoding": "gzip"})
    assert resp.status_code == 200
    assert resp.headers.get("content-encoding") == "gzip"
    assert len(resp.json()) == 60


def test_read_many_from_cache_returns_valid_and_error_entries():
    valid_tk = "BATCH_VALID_TEST.SA"
    err_tk = "BATCH_ERR_TEST.SA"
    miss_tk = "BATCH_MISS_TEST.SA"
    try:
        _write_to_cache(valid_tk, {"ticker": valid_tk, "name": "Valid Co", "price": 42.5})
        _write_to_cache(err_tk, {"ticker": err_tk, "name": err_tk})  # no price -> negative cache
        found = _read_many_from_cache([valid_tk, err_tk, miss_tk])
        assert set(found.keys()) == {valid_tk, err_tk}
        assert found[valid_tk]["price"] == 42.5
        assert found[err_tk]["_error"] is True
        assert miss_tk not in found
    finally:
        ParsedMetricsCache.delete().where(
            ParsedMetricsCache.ticker.in_([valid_tk, err_tk, miss_tk])
        ).execute()


def test_evaluate_ticker_uses_ttl_cache_and_reset_clears_it():
    reset_valuation_cache()
    mock_tk = MagicMock()
    mock_tk.info = {
        "shortName": "Cache Test Inc",
        "currentPrice": 100.0,
        "marketCap": 1_000_000_000.0,
        "sharesOutstanding": 10_000_000.0,
        "totalDebt": 100_000_000.0,
        "totalCash": 50_000_000.0,
        "beta": 1.0,
        "revenueGrowth": 0.08,
        "currency": "USD",
        "financialCurrency": "USD",
    }
    mock_tk.fast_info = None
    mock_tk.cashflow = pd.DataFrame(
        {"2025": [80_000_000.0], "2024": [75_000_000.0]},
        index=["Free Cash Flow"],
    )
    mock_tk.financials = pd.DataFrame()
    mock_tk.dividends = pd.Series(dtype=float)

    try:
        with patch("app.services.valuation_service.yf.Ticker", return_value=mock_tk) as mock_cls:
            r1 = evaluate_ticker("CTEST", model="dcf")
            r2 = evaluate_ticker("CTEST", model="dcf")
            assert mock_cls.call_count == 1
            assert r1["fair_value_base"] == r2["fair_value_base"]

            # Different override bypasses cache entry
            evaluate_ticker("CTEST", model="dcf", wacc_override=12.0)
            assert mock_cls.call_count == 2

            # Reset forces a fresh fetch
            reset_valuation_cache()
            evaluate_ticker("CTEST", model="dcf")
            assert mock_cls.call_count == 3
    finally:
        reset_valuation_cache()
