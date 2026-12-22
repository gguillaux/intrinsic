"""
Tests for US REIT FFO metrics, provider enrichment, and ranking quality.
"""
from unittest.mock import patch

import pandas as pd
import pytest

from app.domain.calculations import (
    US_REIT_RANKING_INDICATORS,
    calculate_ranking,
    compute_us_reit_ffo_metrics,
)
from app.domain.models import StockMetrics
from app.providers.yfinance_provider import YFinanceProvider


class TestComputeUsReitFfoMetrics:
    def test_standard_ffo_metrics(self):
        # FFO = 300 + 200 = 500; shares = 100 -> FFO/share = 5.0
        # price = 50 -> P/FFO = 10.0, FFO Yield = 10.0%, payout = 3.5 / 5.0 = 70.0%
        res = compute_us_reit_ffo_metrics(
            price=50.0,
            shares=100.0,
            net_income=300.0,
            depreciation_amortization=200.0,
            annual_dps=3.5,
        )
        assert res == {
            "ffo_cota": 5.0,
            "p_ffo": 10.0,
            "ffo_yield": 10.0,
            "ffo_payout": 70.0,
        }

    def test_none_da_treated_as_zero(self):
        res = compute_us_reit_ffo_metrics(
            price=40.0,
            shares=100.0,
            net_income=200.0,
            depreciation_amortization=None,
            annual_dps=None,
        )
        assert res == {
            "ffo_cota": 2.0,
            "p_ffo": 20.0,
            "ffo_yield": 5.0,
            "ffo_payout": None,
        }

    def test_negative_ffo_omits_ratios(self):
        res = compute_us_reit_ffo_metrics(
            price=25.0,
            shares=100.0,
            net_income=-150.0,
            depreciation_amortization=50.0,
            annual_dps=2.0,
        )
        assert res["ffo_cota"] == -1.0
        assert res["p_ffo"] is None
        assert res["ffo_yield"] is None
        assert res["ffo_payout"] is None

    @pytest.mark.parametrize(
        "price,shares,net_income",
        [
            (None, 100.0, 200.0),
            (0.0, 100.0, 200.0),
            (-10.0, 100.0, 200.0),
            (50.0, None, 200.0),
            (50.0, 0.0, 200.0),
            (50.0, 100.0, None),
        ],
    )
    def test_invalid_inputs_return_empty(self, price, shares, net_income):
        res = compute_us_reit_ffo_metrics(price, shares, net_income, 100.0, 2.0)
        assert res == {
            "ffo_cota": None,
            "p_ffo": None,
            "ffo_yield": None,
            "ffo_payout": None,
        }


class _FakeTicker:
    def __init__(self):
        self.info = {
            "shortName": "Realty Income Corp",
            "currentPrice": 55.0,
            "marketCap": 55_000.0,
            "sharesOutstanding": 1000.0,
            "sector": "Real Estate",
            "industry": "REIT - Retail",
            "dividendYield": 5.6,
            "trailingAnnualDividendRate": 3.08,
            "priceToBook": 1.15,
            "totalDebt": 20_000.0,
            "totalCash": 1_000.0,
            "ebitda": 4_000.0,
            "returnOnEquity": 0.04,
            "profitMargins": 0.18,
            "fiftyTwoWeekLow": 48.0,
            "fiftyTwoWeekHigh": 64.5,
            "52WeekChange": 0.0725,
            "financialCurrency": "USD",
            "currency": "USD",
        }
        self.fast_info = type("FastInfo", (), {"last_price": 55.0, "shares": 1000.0})()
        self.balance_sheet = pd.DataFrame(
            {"2025": [100_000.0]}, index=["Total Assets"]
        )
        self.quarterly_financials = pd.DataFrame(
            {
                "Q4": [400.0],
                "Q3": [350.0],
                "Q2": [375.0],
                "Q1": [375.0],
            },
            index=["Net Income Common Stockholders"],
        )
        self.financials = pd.DataFrame({"2025": [1500.0]}, index=["Net Income"])
        self.quarterly_cashflow = pd.DataFrame(
            {
                "Q4": [625.0, 900.0],
                "Q3": [625.0, 900.0],
                "Q2": [625.0, 900.0],
                "Q1": [625.0, 900.0],
            },
            index=["Depreciation And Amortization", "Free Cash Flow"],
        )
        self.cashflow = pd.DataFrame(
            {"2025": [2500.0, 3600.0]},
            index=["Depreciation And Amortization", "Free Cash Flow"],
        )
        # Dividends spanning 4+ years so 3y CAGR is computed
        idx = pd.date_range(end=pd.Timestamp.now(), periods=17, freq="90D")
        vals = [0.70] * 4 + [0.72] * 4 + [0.75] * 4 + [0.77] * 5
        self.dividends = pd.Series(vals, index=idx)


class TestYFinanceProviderUsReit:
    def test_fetch_stock_with_is_us_reit_populates_reit_metrics(self):
        provider = YFinanceProvider()
        data = {"ticker": "O"}
        with patch("app.providers.yfinance_provider.yf.Ticker", return_value=_FakeTicker()):
            provider.fetch_stock("O", data, is_us_reit=True)

        assert data["segmento"] == "Retail"
        assert data["min_52w"] == 48.0
        assert data["max_52w"] == 64.5
        assert data["val_12m"] == 7.25
        # TTM NI = 1500, TTM D&A = 2500 -> FFO = 4000, FFO/share = 4.0
        assert data["ffo_cota"] == 4.0
        assert data["p_ffo"] == 13.75  # 55 / 4
        assert data["ffo_yield"] == 7.27  # (4 / 55) * 100
        assert data["ffo_payout"] == 77.0  # (3.08 / 4) * 100
        assert data["dy_cagr"] is not None
        assert data["p_fcf"] is not None
        assert data["debt_ebit"] == 4.75  # (20000 - 1000) / 4000

        # Ensure StockMetrics preserves p_ffo on round-trip
        round_trip = StockMetrics.from_dict(data).to_dict()
        assert round_trip["p_ffo"] == 13.75

    def test_fetch_stock_without_is_us_reit_skips_reit_enrichment(self):
        provider = YFinanceProvider()
        data = {"ticker": "O"}
        with patch("app.providers.yfinance_provider.yf.Ticker", return_value=_FakeTicker()):
            provider.fetch_stock("O", data, is_us_reit=False)

        assert "segmento" not in data
        assert "p_ffo" not in data
        assert "ffo_yield" not in data
        assert "dy_cagr" not in data


class TestUsReitRankingQuality:
    def test_healthy_equity_reit_beats_leveraged_mreit_yield_trap(self):
        assert sum(ind["weight"] for ind in US_REIT_RANKING_INDICATORS) == pytest.approx(1.0)
        reits = [
            {
                "ticker": "O",
                "segmento": "Retail",
                "ffo_yield": 7.5,
                "p_fcf": 14.0,
                "p_vpa": 1.15,
                "p_a": 0.55,
                "debt_ebit": 4.8,
                "ffo_payout": 75.0,
                "dy_cagr": 4.0,
                "dividend_yield": 5.6,
            },
            {
                "ticker": "ARR",
                "segmento": "Mortgage",
                "ffo_yield": 3.5,
                "p_fcf": -5.0,
                "p_vpa": 0.75,
                "p_a": 0.08,
                "debt_ebit": 18.0,
                "ffo_payout": 190.0,
                "dy_cagr": -12.0,
                "dividend_yield": 22.0,  # kept eligible per user choice, flagged visually
            },
        ]
        ranked = calculate_ranking(reits, "us_reit")
        by_ticker = {r["ticker"]: r for r in ranked}
        assert by_ticker["O"]["final_rank"] == 1
        assert by_ticker["ARR"]["final_rank"] == 2
