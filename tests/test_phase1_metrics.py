"""
Unit tests for Phase 1 metrics:
  - Real ROIC (NOPAT / Invested Capital)
  - Daily total-return annualized volatility & Sharpe ratio
  - BCB SGS live macro provider & /api/macro endpoint
"""
import math
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.domain.calculations import (
    compute_annualized_volatility,
    compute_roic,
    compute_sharpe_from_returns,
    enrich_fii_metrics,
)
from app.main import app
from app.providers.bcb_provider import get_macro_rates
from app.providers.yfinance_provider import compute_stock_roic


class TestComputeROIC:
    def test_standard_roic(self):
        # EBIT=100, tax=25% -> NOPAT=75; IC = 200 + 300 - 50 = 450 -> 16.67%
        roic = compute_roic(ebit=100.0, tax_rate=0.25, total_debt=200.0, equity=300.0, cash=50.0)
        assert roic == 16.67

    def test_statutory_fallback_when_tax_missing_or_extreme(self):
        # Missing tax -> falls back to statutory (0.34 for BR)
        roic_missing = compute_roic(
            ebit=100.0, tax_rate=None, total_debt=100.0, equity=200.0, cash=0.0, statutory_tax_rate=0.34
        )
        assert roic_missing == 22.0  # 66 / 300 * 100

        # Negative or >60% effective tax -> falls back to statutory
        roic_neg = compute_roic(
            ebit=100.0, tax_rate=-0.10, total_debt=100.0, equity=200.0, cash=0.0, statutory_tax_rate=0.21
        )
        assert roic_neg == 26.33  # 79 / 300 * 100

        roic_high = compute_roic(
            ebit=100.0, tax_rate=0.85, total_debt=100.0, equity=200.0, cash=0.0, statutory_tax_rate=0.21
        )
        assert roic_high == 26.33

    def test_returns_none_for_non_positive_invested_capital(self):
        # Cash exceeds debt + equity
        assert compute_roic(ebit=50.0, tax_rate=0.20, total_debt=10.0, equity=40.0, cash=60.0) is None
        assert compute_roic(ebit=None, tax_rate=0.20, total_debt=10.0, equity=40.0, cash=0.0) is None

    def test_compute_stock_roic_from_statements(self):
        fin = pd.DataFrame(
            {"2025": [1000.0, 200.0, 800.0]},
            index=["EBIT", "Tax Provision", "Pretax Income"],
        )
        bs = pd.DataFrame(
            {"2025": [500.0, 2000.0, 300.0]},
            index=["Total Debt", "Stockholders Equity", "Cash And Cash Equivalents"],
        )
        # tax = 200/800 = 0.25 -> NOPAT = 750; IC = 500 + 2000 - 300 = 2200 -> 34.09%
        roic = compute_stock_roic("WEGE3.SA", {"ticker": "WEGE3.SA"}, {}, fin, None, bs)
        assert roic == 34.09

    def test_compute_stock_roic_returns_none_for_banks(self):
        fin = pd.DataFrame({"2025": [1000.0]}, index=["EBIT"])
        bs = pd.DataFrame({"2025": [500.0, 2000.0]}, index=["Total Debt", "Stockholders Equity"])
        roic = compute_stock_roic("ITUB4.SA", {"ticker": "ITUB4.SA", "industry": "Banks - Regional"}, {}, fin, None, bs)
        assert roic is None


class TestDailyReturnSharpe:
    def test_insufficient_observations_returns_none(self):
        closes = [100.0 + i * 0.1 for i in range(150)]
        assert compute_annualized_volatility(closes, min_obs=200) is None
        assert compute_sharpe_from_returns(closes, min_obs=200) is None

    def test_constant_price_returns_none(self):
        closes = [100.0] * 252
        assert compute_annualized_volatility(closes) is None

    def test_golden_volatility_and_sharpe(self):
        # Alternating +1% and -0.5% daily moves over 252 days
        closes = [100.0]
        for i in range(1, 252):
            factor = 1.01 if i % 2 == 1 else 0.995
            closes.append(closes[-1] * factor)

        vol = compute_annualized_volatility(closes)
        assert vol is not None
        # Sample std of alternating ln(1.01) and ln(0.995) is ~0.00748 -> * sqrt(252) * 100 ≈ 11.88%
        assert 11.5 < vol < 12.3

        sharpe = compute_sharpe_from_returns(closes, rf_annual_pct=10.5, annual_return_pct=22.5)
        expected = round((22.5 - 10.5) / vol, 4)
        assert sharpe == expected

    def test_enrich_fii_metrics_prefers_daily_volatility(self):
        items = [
            {
                "ticker": "HGLG11.SA",
                "price": 150.0,
                "dividend_yield": 9.0,
                "val_12m": 6.0,       # total_return_12m = 15.0%
                "min_52w": 130.0,
                "max_52w": 170.0,
                "volatility_1y": 10.0,
                "liquidez": 2_000_000,
            }
        ]
        enriched = enrich_fii_metrics(items, selic_rate=12.0)
        # (15.0 - 12.0) / 10.0 = 0.3
        assert enriched[0]["sharpe_ratio"] == 0.3


class TestBCBMacroProvider:
    @patch("app.providers.bcb_provider._write_macro_cache")
    @patch("app.providers.bcb_provider._read_macro_cache", return_value=None)
    @patch("app.providers.bcb_provider.requests.get")
    def test_fetches_live_series(self, mock_get, _mock_read, mock_write):
        def side_effect(url, **kwargs):
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            if "432" in url:
                resp.json.return_value = [{"data": "14/12/2026", "valor": "14.25"}]
            elif "4389" in url:
                resp.json.return_value = [{"data": "14/12/2026", "valor": "14.15"}]
            else:
                resp.json.return_value = [{"data": "01/11/2026", "valor": "4.83"}]
            return resp

        mock_get.side_effect = side_effect
        res = get_macro_rates(use_cache=True)
        assert res["selic"] == 14.25
        assert res["cdi"] == 14.15
        assert res["ipca_12m"] == 4.83
        assert res["source"] == "bcb_sgs"
        assert res["is_fallback"] is False
        mock_write.assert_called_once()

    @patch("app.providers.bcb_provider._read_macro_cache", return_value=None)
    @patch("app.providers.bcb_provider.requests.get", side_effect=RuntimeError("timeout"))
    def test_falls_back_on_error(self, _mock_get, _mock_read):
        res = get_macro_rates(use_cache=True)
        assert res["is_fallback"] is True
        assert res["source"] == "fallback"
        assert res["selic"] == 10.5

    @patch("app.api.routes.get_macro_rates")
    def test_macro_endpoint(self, mock_macro):
        mock_macro.return_value = {
            "selic": 14.25,
            "cdi": 14.15,
            "ipca_12m": 4.83,
            "as_of": "14/12/2026",
            "source": "bcb_sgs",
            "is_fallback": False,
        }
        client = TestClient(app)
        resp = client.get("/api/macro")
        assert resp.status_code == 200
        body = resp.json()
        assert body["selic"] == 14.25
        assert body["source"] == "bcb_sgs"
