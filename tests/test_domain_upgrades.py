"""
Tests for financial accuracy fixes, domain upgrades, Portfolio Mode,
daily MetricSnapshots, Reverse DCF, and B3 cooldown.
"""
import datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.domain.calculations import (
    calculate_sector_ranking,
    classify_fii_type,
    compute_cash_conversion,
    compute_piotroski_f_score,
)
from app.domain.valuation_engine import compute_dcf_valuation, compute_reverse_dcf_growth
from app.main import app
from app.models import MetricSnapshot, ParsedMetricsCache, PortfolioPosition
from app.providers.yfinance_provider import YFinanceProvider, compute_ttm_fcf
from app.services import data_service
from app.services.news_service import fetch_and_store_news, reset_news_runtime_state
from app.services.portfolio_service import delete_position, get_portfolio_summary
from app.services.valuation_service import (
    _extract_normalized_fcff,
    evaluate_ticker,
    reset_valuation_cache,
)


def test_fx_normalization_for_pa_pnwc_and_marketcap_pfcf():
    provider = YFinanceProvider()
    fake_tk = MagicMock()
    fake_tk.info = {
        "shortName": "VALE TEST",
        "currentPrice": 50.0,
        "marketCap": 250_000.0,       # BRL
        "sharesOutstanding": 1000.0,  # intentionally skewed dual-class share count
        "currency": "BRL",
        "financialCurrency": "USD",
    }
    fake_tk.fast_info = None
    fake_tk.balance_sheet = pd.DataFrame(
        {"2025": [100_000.0, 20_000.0, 10_000.0]},
        index=["Total Assets", "Current Assets", "Current Liabilities"],
    )
    fake_tk.quarterly_cashflow = pd.DataFrame(
        {"Q4": [2500.0], "Q3": [2500.0], "Q2": [2500.0], "Q1": [2500.0]},
        index=["Free Cash Flow"],
    )  # 10,000 USD * 5.0 = 50,000 BRL -> P/FCF = 250,000 / 50,000 = 5.0
    fake_tk.cashflow = pd.DataFrame()
    fake_tk.financials = pd.DataFrame()
    fake_tk.quarterly_financials = pd.DataFrame()

    data = {"ticker": "VALETEST.SA"}
    with (
        patch("app.providers.yfinance_provider.yf.Ticker", return_value=fake_tk),
        patch("app.providers.yfinance_provider.get_fx_rate", return_value=5.0),
    ):
        provider.fetch_stock("VALETEST.SA", data)

    # Total Assets = 100k USD * 5 = 500k BRL -> P/A = 250k / 500k = 0.50 (NOT 2.50!)
    assert data["p_a"] == 0.5
    # NWC = 10k USD * 5 = 50k BRL -> P/NWC = 250k / 50k = 5.0
    assert data["p_nwc"] == 5.0
    # Market cap / TTM FCF = 250k / 50k = 5.0
    assert data["p_fcf"] == 5.0
    assert data["fx_pair"] == "USD→BRL"
    assert data["fx_rate"] == 5.0


def test_compute_ttm_fcf_prefers_market_cap_over_share_count():
    tc_mock = MagicMock()
    tc_mock.info = {"sharesOutstanding": 100.0, "marketCap": 10_000.0, "currency": "BRL", "financialCurrency": "BRL"}
    tc_mock.fast_info = None
    tc_mock.quarterly_cashflow = pd.DataFrame({"Free Cash Flow": [250.0, 250.0, 250.0, 250.0]}).T
    tc_mock.cashflow = pd.DataFrame()

    data = {"ticker": "DUAL4.SA", "price": 50.0, "market_cap": 10_000.0}
    compute_ttm_fcf("DUAL4.SA", data, tc_mock)
    # 10,000 / 1,000 = 10.0 (not 50 / (1000/100) = 5.0)
    assert data["p_fcf"] == 10.0


def test_cash_conversion_and_piotroski_f_score():
    assert compute_cash_conversion(120.0, 100.0) == 120.0
    assert compute_cash_conversion(120.0, -50.0) is None

    fin = pd.DataFrame(
        {
            "2025": [150.0, 1000.0, 450.0],
            "2024": [100.0, 900.0, 360.0],
        },
        index=["Net Income", "Total Revenue", "Gross Profit"],
    )
    bs = pd.DataFrame(
        {
            "2025": [1000.0, 150.0, 400.0, 200.0, 100.0],
            "2024": [1000.0, 200.0, 350.0, 200.0, 100.0],
        },
        index=["Total Assets", "Long Term Debt", "Current Assets", "Current Liabilities", "Ordinary Shares Number"],
    )
    cf = pd.DataFrame(
        {"2025": [200.0], "2024": [120.0]},
        index=["Operating Cash Flow"],
    )
    # All 9 Piotroski signals positive
    assert compute_piotroski_f_score(fin, bs, cf) == 9


def test_sector_ranking_and_fii_type_classification():
    rows = [
        {"ticker": "A", "sector": "Utilities", "rank_score": 10.0, "final_rank": 3},
        {"ticker": "B", "sector": "Utilities", "rank_score": 5.0, "final_rank": 2},
        {"ticker": "C", "sector": "Tech", "rank_score": 1.0, "final_rank": 1},
    ]
    calculate_sector_ranking(rows, "stock")
    by_tk = {r["ticker"]: r for r in rows}
    assert by_tk["C"]["sector_rank"] == 1
    assert by_tk["B"]["sector_rank"] in (1, 2)
    assert by_tk["A"]["sector_rank"] in (1, 2)
    assert by_tk["A"]["final_rank"] == 3  # global rank unchanged

    assert classify_fii_type({"segmento": "Títulos e Val. Mob.", "name": "MXRF11"}) == "papel"
    assert classify_fii_type({"segmento": "Fundo de Fundos", "name": "BCFF11"}) == "fof"
    assert classify_fii_type({"segmento": "Híbrido", "name": "KNRI11"}) == "hibrido"
    assert classify_fii_type({"segmento": "Logística", "name": "HGLG11"}) == "tijolo"


def test_reverse_dcf_recovers_input_growth_rate():
    dcf = compute_dcf_valuation(
        ticker="REVTEST",
        current_price=50.0,
        base_fcf=100.0,
        shares_outstanding=100.0,
        net_debt=200.0,
        wacc=0.11,
        growth_rate=0.12,
        terminal_growth=0.03,
    )
    recovered = compute_reverse_dcf_growth(
        current_price=dcf["fair_value_base"],
        base_fcf=100.0,
        terminal_growth=0.03,
        wacc=0.11,
        net_debt=200.0,
        minority_interest=0.0,
        shares_outstanding=100.0,
    )
    assert recovered == pytest.approx(12.0, abs=0.15)


def test_fcff_adds_back_after_tax_interest_and_respects_settings_overrides():
    fake_tk = MagicMock()
    fake_tk.cashflow = pd.DataFrame({"2025": [100.0]}, index=["Free Cash Flow"])
    fake_tk.financials = pd.DataFrame({"2025": [-50.0]}, index=["Interest Expense"])
    # tax_rate = 0.34 -> 100 + 50 * 0.66 = 133.0
    assert _extract_normalized_fcff(fake_tk, fx_rate=1.0, tax_rate=0.34) == pytest.approx(133.0)

    reset_valuation_cache()
    fii_tk = MagicMock()
    fii_tk.info = {
        "shortName": "Test FII",
        "currentPrice": 100.0,
        "dividendYield": 12.0,
        "trailingAnnualDividendRate": 12.0,
        "bookValue": 100.0,
        "currency": "BRL",
        "financialCurrency": "BRL",
    }
    fii_tk.fast_info = None
    fii_tk.dividends = pd.Series(dtype=float)

    with (
        patch("app.services.valuation_service.yf.Ticker", return_value=fii_tk),
        patch("app.services.valuation_service.get_macro_rates", return_value={"selic": 12.0, "ipca_12m": 4.5, "is_fallback": False}),
    ):
        res = evaluate_ticker("HGLG11.SA", model="ddm", ntnb_override=7.0, spread_override=5.0, selic_override=13.5)
    assert res["assumptions"]["wacc_pct"] == pytest.approx(12.0)  # 7% + 5%
    assert res["macro"]["rf_pct"] == 13.5
    assert res["macro"]["rf_source"] == "Custom Selic"


def test_portfolio_crud_and_snapshot_history():
    client = TestClient(app)
    ParsedMetricsCache.replace(
        ticker="PFTEST.SA",
        data='{"ticker": "PFTEST.SA", "name": "Portfolio Test", "price": 20.0, "pe": 8.0, "dividend_yield": 10.0, "sector": "Energy"}',
        last_updated=datetime.datetime.now(),
    ).execute()
    try:
        r_post = client.post(
            "/api/portfolio",
            json={"ticker": "PFTEST", "quantity": 100, "avg_price": 10.0, "asset_class": "br-stocks"},
        )
        assert r_post.status_code == 200
        assert r_post.json()["ticker"] == "PFTEST.SA"

        with patch("app.services.portfolio_service.get_fx_rate", return_value=5.0):
            summary = get_portfolio_summary()
        assert summary["consolidated_brl"] == pytest.approx(2000.0)
        assert summary["total_pnl_brl"] == pytest.approx(1000.0)
        assert summary["total_pnl_pct"] == pytest.approx(100.0)
        # Annual DPS = 20 * 10% = 2.0; avg_price = 10 -> YoC = 20%
        assert summary["weighted_yoc_pct"] == pytest.approx(20.0)
        assert summary["projected_annual_income_brl"] == pytest.approx(200.0)

        # Daily MetricSnapshot written via data_service._write_to_cache
        data_service._write_to_cache("PFTEST.SA", {"ticker": "PFTEST.SA", "price": 21.0, "pe": 8.4})
        r_hist = client.get("/api/history/PFTEST.SA?days=30")
        assert r_hist.status_code == 200
        snaps = r_hist.json()["snapshots"]
        assert len(snaps) >= 1
        assert snaps[-1]["price"] == 21.0

        r_del = client.delete("/api/portfolio/PFTEST")
        assert r_del.status_code == 200
        assert delete_position("PFTEST") is False
    finally:
        PortfolioPosition.delete().where(PortfolioPosition.ticker == "PFTEST.SA").execute()
        MetricSnapshot.delete().where(MetricSnapshot.ticker == "PFTEST.SA").execute()
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == "PFTEST.SA").execute()


def test_b3_today_fetch_cooldown():
    reset_news_runtime_state()
    today_iso = datetime.date.today().isoformat()
    with patch("app.services.news_service._fetch_b3_chunk", return_value=0) as mock_chunk:
        fetch_and_store_news(target_date_str=today_iso, include_reaction=False)
        fetch_and_store_news(target_date_str=today_iso, include_reaction=False)
        assert mock_chunk.call_count == 1
