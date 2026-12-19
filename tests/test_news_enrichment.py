"""
Unit tests for Market News PR 2:
  - Metrics context lookup & share-class disambiguation
  - Raw % price reaction (pre-close, post-close, weekend, live same-day)
  - Batch reaction attachment & BDR/ETF/CRI skipping
"""
import datetime

import pytest

from app.services.news_enrichment import (
    attach_metrics_context,
    pick_best_cached_ticker,
)
from app.services.reaction_service import (
    attach_price_reactions,
    compute_price_reaction,
    reset_reaction_cache,
)


@pytest.fixture(autouse=True)
def _clean_reaction_cache():
    reset_reaction_cache()
    yield
    reset_reaction_cache()


class TestMetricsContext:
    def test_prefers_watchlist_share_class(self):
        by_root = {
            "PETR": [
                ("PETR4.SA", {"price": 38.0, "pe": 5.5, "dividend_yield": 14.0}),
                ("PETR3.SA", {"price": 41.0, "pe": 5.9, "dividend_yield": 13.0}),
            ]
        }
        ticker, payload = pick_best_cached_ticker("PETR", by_root, watchlist_tickers={"PETR3.SA"})
        assert ticker == "PETR3.SA"
        assert payload["price"] == 41.0

    def test_prefers_pn_for_stock_and_11_for_fii(self):
        by_root = {
            "ITUB": [
                ("ITUB3.SA", {"price": 30.0}),
                ("ITUB4.SA", {"price": 35.0}),
            ],
            "HGLG": [
                ("HGLG11.SA", {"price": 155.0, "p_vpa": 0.98, "dividend_yield": 8.5}),
            ],
        }
        assert pick_best_cached_ticker("ITUB", by_root, instrument="stock")[0] == "ITUB4.SA"
        assert pick_best_cached_ticker("HGLG", by_root, instrument="fii")[0] == "HGLG11.SA"

    def test_attach_metrics_context_populates_compact_fields(self):
        by_root = {
            "DIRR": [
                (
                    "DIRR3.SA",
                    {
                        "price": 28.5,
                        "pe": 8.2,
                        "p_vpa": 2.1,
                        "dividend_yield": 7.5,
                        "final_rank": 3,
                        "magic_rank": 5,
                        "roic": 22.4,
                    },
                )
            ]
        }
        rows = [
            {"asset": "DIRR", "instrument": "stock"},
            {"asset": "UNKNOWN", "instrument": "stock"},
            {"asset": None, "instrument": "stock"},
        ]
        attach_metrics_context(rows, by_root=by_root)
        assert rows[0]["metrics"] == {
            "ticker": "DIRR3.SA",
            "price": 28.5,
            "pe": 8.2,
            "p_vpa": 2.1,
            "dividend_yield": 7.5,
            "final_rank": 3,
            "magic_rank": 5,
            "roic": 22.4,
        }
        assert rows[1]["metrics"] is None
        assert rows[2]["metrics"] is None


class TestPriceReaction:
    def _closes(self):
        return {
            datetime.date(2026, 12, 14): 100.0,  # Mon
            datetime.date(2026, 12, 15): 102.0,  # Tue
            datetime.date(2026, 12, 16): 105.0,  # Wed
            datetime.date(2026, 12, 17): 100.0,  # Thu
            datetime.date(2026, 12, 18): 104.0,  # Fri
        }

    def test_pre_close_filing_uses_prior_day_to_same_day(self):
        # Filing Tue 10:00 -> before=Mon(100), after=Tue(102) => +2.0%
        res = compute_price_reaction(self._closes(), datetime.datetime(2026, 12, 15, 10, 0))
        assert res == {"pct": 2.0, "is_live": False}

    def test_post_close_filing_uses_same_day_to_next_day(self):
        # Filing Thu 19:30 -> before=Thu(100), after=Fri(104) => +4.0%
        res = compute_price_reaction(self._closes(), datetime.datetime(2026, 12, 17, 19, 30))
        assert res == {"pct": 4.0, "is_live": False}

    def test_weekend_filing_uses_friday_to_monday(self):
        closes = {
            datetime.date(2026, 12, 11): 50.0,   # Fri
            datetime.date(2026, 12, 14): 47.5,   # Mon
        }
        # Filing Saturday -> before=Fri(50), after=Mon(47.5) => -5.0%
        res = compute_price_reaction(closes, datetime.datetime(2026, 12, 12, 14, 0))
        assert res == {"pct": -5.0, "is_live": False}

    def test_same_day_live_filing_uses_current_price(self):
        # Filing Fri 19:00 -> before=Fri(104), no Mon close yet -> live vs 109.2 => +5.0%
        res = compute_price_reaction(
            self._closes(),
            datetime.datetime(2026, 12, 18, 19, 0),
            current_price=109.2,
        )
        assert res == {"pct": 5.0, "is_live": True}

    def test_attach_price_reactions_skips_bdr_and_uses_batch_fetch(self):
        today = datetime.date.today()
        d_prev = today - datetime.timedelta(days=2)
        d_curr = today - datetime.timedelta(days=1)

        def fake_fetch(tickers, start_date, end_date):
            return {t: ({d_prev: 10.0, d_curr: 10.5}, 1_000_000.0) for t in tickers}

        rows = [
            {
                "asset": "DIRR",
                "instrument": "stock",
                "published_at": datetime.datetime.combine(d_curr, datetime.time(10, 0)),
                "metrics": {"ticker": "DIRR3.SA", "price": 10.5},
            },
            {
                "asset": "B1ZE",
                "instrument": "bdr",
                "published_at": datetime.datetime.combine(d_curr, datetime.time(10, 0)),
                "metrics": None,
            },
        ]
        attach_price_reactions(rows, fetch_fn=fake_fetch)
        assert rows[0]["reaction"] == {"pct": 5.0, "is_live": False, "ticker": "DIRR3.SA"}
        assert rows[1]["reaction"] is None

    def test_historical_date_and_liquid_share_class_fallback(self):
        # Filing from 6 months ago; uncached BMEB tries both BMEB4.SA and BMEB3.SA
        d_thu = datetime.date(2026, 6, 11)
        d_fri = datetime.date(2026, 6, 12)
        seen_window = {}

        def fake_fetch(tickers, start_date, end_date):
            seen_window["tickers"] = tickers
            seen_window["start"] = start_date
            seen_window["end"] = end_date
            return {
                "BMEB3.SA": ({d_thu: 20.0, d_fri: 20.0}, 500.0),      # illiquid flat ON
                "BMEB4.SA": ({d_thu: 22.0, d_fri: 23.1}, 250_000.0),  # liquid PN (+5%)
            }

        rows = [
            {
                "asset": "BMEB",
                "instrument": "stock",
                "published_at": datetime.datetime(2026, 6, 11, 19, 30),
                "metrics": None,
            }
        ]
        attach_price_reactions(rows, fetch_fn=fake_fetch)
        assert set(seen_window["tickers"]) == {"BMEB3.SA", "BMEB4.SA"}
        assert seen_window["start"] == datetime.date(2026, 6, 4)
        assert rows[0]["reaction"] == {"pct": 5.0, "is_live": False, "ticker": "BMEB4.SA"}


def test_news_enrich_endpoint_splits_stocks_and_fiis():
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    with patch("app.api.routes.fetch_many_stocks") as mock_stocks, patch(
        "app.api.routes.fetch_many_reits"
    ) as mock_fiis:
        resp = client.post("/api/news/enrich", json={"tickers": ["BMEB4.SA", "HGLG11", "bmeb4.sa"]})
        assert resp.status_code == 200
        body = resp.json()
        assert body["fetched"] == 2
        assert mock_stocks.call_args[0][0] == ["BMEB4.SA"]
        assert mock_fiis.call_args[0][0] == ["HGLG11.SA"]
