"""Tests for Deep Value blocks A (metrics/risk/ranking), C1 (scanner), and C2 (journal)."""
import datetime
import json

import pandas as pd
from fastapi.testclient import TestClient

from app.domain.calculations import (
    apply_deep_value_ranking,
    assess_risk_and_deep_value,
)
from app.main import app
from app.models import ParsedMetricsCache
from app.providers.yfinance_provider import compute_deep_value_metrics
from app.services.scanner_service import query_cached_deep_value

client = TestClient(app)


def _annual_cols():
    return [
        pd.Timestamp("2025-12-31"),
        pd.Timestamp("2024-12-31"),
        pd.Timestamp("2023-12-31"),
        pd.Timestamp("2022-12-31"),
    ]


def test_compute_deep_value_metrics_with_fx_normalization():
    cols = _annual_cols()
    fin = pd.DataFrame(
        {
            cols[0]: [1000.0, 200.0, -20.0],
            cols[1]: [900.0, 180.0, -20.0],
            cols[2]: [850.0, 170.0, -25.0],
            cols[3]: [800.0, 150.0, -30.0],
        },
        index=["Total Revenue", "Operating Income", "Interest Expense"],
    )
    bs = pd.DataFrame(
        {
            cols[0]: [400.0, 200.0, 500.0, 100.0, 600.0, 100.0, 95.0],
            cols[1]: [380.0, 200.0, 480.0, 120.0, 560.0, 100.0, 98.0],
            cols[2]: [360.0, 200.0, 460.0, 140.0, 520.0, 100.0, 100.0],
            cols[3]: [340.0, 200.0, 440.0, 160.0, 480.0, 100.0, 100.0],
        },
        index=[
            "Current Assets",
            "Current Liabilities",
            "Stockholders Equity",
            "Goodwill And Other Intangible Assets",
            "Cash And Cash Equivalents",
            "Total Debt",
            "Ordinary Shares Number",
        ],
    )
    acf = pd.DataFrame(
        {
            cols[0]: [160.0, 16.0, -40.0, -20.0],
            cols[1]: [140.0, 14.0, -35.0, -15.0],
            cols[2]: [120.0, 12.0, -30.0, -10.0],
            cols[3]: [100.0, 10.0, -25.0, 0.0],
        },
        index=[
            "Free Cash Flow",
            "Stock Based Compensation",
            "Cash Dividends Paid",
            "Net Common Stock Issuance",
        ],
    )

    # Market cap & EV are in BRL (5x USD financials)
    data = {"ticker": "VALE3.SA", "price": 50.0, "market_cap": 5000.0}
    info = {"marketCap": 5000.0, "enterpriseValue": 2500.0}

    compute_deep_value_metrics(
        data=data,
        info=info,
        fin=fin,
        qf=None,
        bs=bs,
        acf=acf,
        qcf=None,
        fx_rate=5.0,
        fx_mismatch=False,
    )

    # TTM FCF = 160 USD * 5 = 800 BRL; EV = 2500 BRL => 32.0%
    assert data["fcf_ev"] == 32.0
    # 3y avg FCF = (160 + 140 + 120) / 3 = 140 * 5 = 700 / 2500 = 28.0%
    assert data["fcf_ev_3y"] == 28.0
    assert data["fcf_positive_years"] == 4
    assert data["fcf_total_years"] == 4
    assert data["fcf_consistency"] == "4/4"
    # SBC = 16 / 160 = 10.0%
    assert data["sbc_pct_fcf"] == 10.0
    # Owner earnings = (160 - 16) * 5 = 720 / 2500 = 28.8%
    assert data["owner_earnings_ev"] == 28.8
    # Buybacks: 95 / 100 over 3 years => -1.7%/yr
    assert data["share_dilution_3y"] == round(((95.0 / 100.0) ** (1 / 3) - 1.0) * 100.0, 2)
    # Shareholder yield = (40 + 20) * 5 / 5000 = 6.0%
    assert data["shareholder_yield"] == 6.0
    # Interest coverage = 200 / 20 = 10.0x
    assert data["interest_coverage"] == 10.0
    # Current ratio = 400 / 200 = 2.0x
    assert data["current_ratio"] == 2.0
    # P/TBV = 5000 / ((500 - 100) * 5) = 2.5
    assert data["p_tbv"] == 2.5
    # Net cash % MCap = (600 - 100) * 5 / 5000 = 50.0%
    assert data["net_cash_pct_mcap"] == 50.0
    assert len(data["history_4y"]) == 4
    assert data["history_4y"][0]["year"] == 2025
    assert data["history_4y"][0]["operating_margin"] == 20.0


def test_compute_deep_value_metrics_guards_fx_mismatch():
    cols = _annual_cols()[:2]
    acf = pd.DataFrame({cols[0]: [100.0], cols[1]: [90.0]}, index=["Free Cash Flow"])
    bs = pd.DataFrame(
        {cols[0]: [200.0, 100.0, 300.0, 50.0]},
        index=["Current Assets", "Current Liabilities", "Stockholders Equity", "Total Debt"],
    )
    data = {"ticker": "CROSS3.SA", "market_cap": 1000.0}
    compute_deep_value_metrics(data, {"enterpriseValue": 1200.0}, None, None, bs, acf, None, 1.0, True)

    assert "fcf_ev" not in data
    assert "fcf_ev_3y" not in data
    assert "owner_earnings_ev" not in data
    assert "p_tbv" not in data
    assert "net_cash_pct_mcap" not in data
    # Same-statement ratios remain safe
    assert data["current_ratio"] == 2.0
    assert data["fcf_consistency"] == "2/2"


def test_assess_risk_and_apply_deep_value_ranking():
    clean = {
        "ticker": "SAFE3.SA",
        "final_rank": 3,
        "rank_score": 4.2,
        "ebit_ev": 14.0,
        "roic": 22.0,
        "fcf_ev": 11.0,
        "fcf_ev_3y": 10.0,
        "owner_earnings_ev": 10.5,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "sbc_pct_fcf": 5.0,
        "shareholder_yield": 8.0,
        "share_dilution_3y": -1.5,
        "interest_coverage": 12.0,
        "current_ratio": 2.2,
        "debt_ebit": 0.4,
        "altman_z": 4.5,
        "piotroski_score": 8,
        "cash_conversion": 105.0,
        "net_cash_pct_mcap": 5.0,
        "p_tbv": 1.6,
    }
    net_cash = {
        "ticker": "CASH3.SA",
        "final_rank": 2,
        "rank_score": 3.5,
        "ebit_ev": 18.0,
        "roic": 15.0,
        "fcf_ev": 9.0,
        "fcf_ev_3y": 8.5,
        "owner_earnings_ev": 9.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "shareholder_yield": 6.0,
        "interest_coverage": 15.0,
        "current_ratio": 3.0,
        "debt_ebit": -1.2,
        "altman_z": 5.0,
        "piotroski_score": 7,
        "cash_conversion": 98.0,
        "net_cash_pct_mcap": 40.0,
        "p_tbv": 0.85,
    }
    trap = {
        "ticker": "TRAP3.SA",
        "final_rank": 1,
        "rank_score": 1.1,
        "ebit_ev": 25.0,
        "roic": 10.0,
        "fcf_ev": 22.0,
        "fcf_ev_3y": 8.0,          # cyclical spike > 1.8x
        "owner_earnings_ev": 5.0,
        "fcf_positive_years": 2,
        "fcf_total_years": 4,      # inconsistent
        "sbc_pct_fcf": 55.0,       # high SBC
        "share_dilution_3y": 4.0,  # dilution
        "interest_coverage": 1.5,  # severe distress
        "current_ratio": 0.9,
        "debt_ebit": 4.5,          # severe distress
        "altman_z": 1.4,           # severe distress
        "piotroski_score": 3,
        "cash_conversion": 40.0,
    }
    bank = {
        "ticker": "ITUB4.SA",
        "sector": "Financial Services",
        "industry": "Banks - Regional",
        "pe": 7.5,
        "roe": 21.0,
        "debt_ebit": 8.0,          # ignored for banks
        "current_ratio": 0.5,      # ignored for banks
        "fcf_ev": -5.0,            # ignored for banks
        "share_dilution_3y": 0.0,
    }

    items = [trap, clean, net_cash, bank]
    apply_deep_value_ranking(items, strategy="deep_value")

    # final_rank and rank_score untouched
    assert trap["final_rank"] == 1
    assert trap["rank_score"] == 1.1
    assert clean["final_rank"] == 3
    assert clean["rank_score"] == 4.2

    assert clean["risk_tier"] == "low"
    assert clean["dv_pass"] is True
    assert trap["risk_tier"] == "high"
    assert trap["dv_pass"] is False
    assert "SBC > 40% do FCF" in trap["risk_flags"]
    assert "Pico cíclico (TTM >> 3a)" in trap["risk_flags"]
    assert "FCF inconsistente" in trap["risk_flags"]
    assert "Diluição >2%/ano" in trap["risk_flags"]
    assert trap["dv_rank"] == 4  # demoted behind all passing items

    # Bank skips non-bank industrial flags
    assert bank["risk_flags"] == []
    assert bank["risk_tier"] == "low"
    assert bank["dv_pass"] is True

    # Acquirer strategy puts CASH3.SA (#1) ahead of SAFE3.SA
    apply_deep_value_ranking([clean, net_cash], strategy="acquirer")
    assert net_cash["dv_rank"] == 1
    assert clean["dv_rank"] == 2

    # Sanity check direct helper
    sample = {"ticker": "NEG3.SA", "fcf_ev": -2.0, "ebit_ev": 10.0}
    assess_risk_and_deep_value(sample)
    assert sample["risk_tier"] == "high"
    assert "FCF negativo" in sample["risk_flags"]
    assert sample["dv_pass"] is False


def test_scanner_query_and_endpoints():
    now = datetime.datetime.now()
    rows = [
        {
            "ticker": "GOOD3.SA",
            "name": "Good Co",
            "price": 20.0,
            "ebit_ev": 16.0,
            "roic": 20.0,
            "fcf_ev": 12.0,
            "fcf_ev_3y": 10.5,
            "owner_earnings_ev": 11.5,
            "fcf_positive_years": 4,
            "fcf_total_years": 4,
            "debt_ebit": 0.5,
            "piotroski_score": 8,
            "altman_z": 4.2,
            "interest_coverage": 10.0,
            "current_ratio": 2.0,
            "net_cash_pct_mcap": 15.0,
            "p_tbv": 1.1,
        },
        {
            "ticker": "BAD3.SA",
            "name": "Bad Co",
            "price": 10.0,
            "ebit_ev": 5.0,
            "fcf_ev": -3.0,
            "debt_ebit": 5.0,
            "piotroski_score": 2,
            "altman_z": 1.1,
        },
        {
            "ticker": "HGLG11.SA",
            "name": "CSHG Logistica FII",
            "price": 160.0,
            "ebit_ev": 10.0,
        },
    ]
    for r in rows:
        ParsedMetricsCache.replace(
            ticker=r["ticker"],
            data=json.dumps(r),
            last_updated=now,
        ).execute()

    res = query_cached_deep_value(
        market="BR",
        strategy="deep_value",
        only_passing=True,
        max_risk="low",
        min_fcf_ev=8.0,
        min_piotroski=7,
    )
    assert res["total_scanned"] == 2  # HGLG11.SA excluded as FII
    assert res["passing_count"] == 1
    assert res["returned_count"] == 1
    assert res["items"][0]["ticker"] == "GOOD3.SA"

    resp = client.get("/api/scanner/results?market=BR&only_passing=true&strategy=acquirer")
    assert resp.status_code == 200
    body = resp.json()
    assert body["returned_count"] == 1
    assert body["items"][0]["ticker"] == "GOOD3.SA"

    st_resp = client.get("/api/scanner/status")
    assert st_resp.status_code == 200
    assert "running" in st_resp.json()


def test_journal_crud_return_and_win_rate():
    # Seed cached price for VALE3.SA
    ParsedMetricsCache.replace(
        ticker="VALE3.SA",
        data=json.dumps({"ticker": "VALE3.SA", "name": "Vale", "price": 60.0, "fcf_ev": 12.0, "piotroski_score": 7}),
        last_updated=datetime.datetime.now(),
    ).execute()

    r1 = client.post(
        "/api/journal",
        json={
            "ticker": "VALE3",
            "market": "BR",
            "status": "active",
            "entry_date": (datetime.date.today() - datetime.timedelta(days=30)).isoformat(),
            "entry_price": 50.0,
            "target_price": 75.0,
            "thesis": "Strong FCF yield at cycle trough",
            "catalyst": "Buyback execution",
            "kill_switches": "Net debt/EBITDA > 2.5x",
        },
    )
    assert r1.status_code == 200
    entry1 = r1.json()
    assert entry1["ticker"] == "VALE3.SA"
    assert entry1["current_price"] == 60.0
    assert entry1["return_pct"] == 20.0
    assert entry1["upside_to_target_pct"] == 25.0
    assert entry1["days_held"] == 30
    assert entry1["entry_fcf_ev"] == 12.0
    assert entry1["entry_piotroski"] == 7

    # Update to closed_win and add a closed_loss
    r1_upd = client.post(
        "/api/journal",
        json={"id": entry1["id"], "ticker": "VALE3.SA", "status": "closed_win", "outcome_notes": "Hit catalyst"},
    )
    assert r1_upd.status_code == 200
    assert r1_upd.json()["status"] == "closed_win"

    r2 = client.post(
        "/api/journal",
        json={"ticker": "INTC", "market": "US", "status": "closed_loss", "entry_price": 40.0},
    )
    assert r2.status_code == 200
    entry2 = r2.json()

    listing = client.get("/api/journal")
    assert listing.status_code == 200
    data = listing.json()
    assert data["summary"]["total"] == 2
    assert data["summary"]["closed_win"] == 1
    assert data["summary"]["closed_loss"] == 1
    assert data["summary"]["win_rate_pct"] == 50.0
    assert data["summary"]["avg_return_pct"] == 20.0

    # Filter by status
    filtered = client.get("/api/journal?status=closed_win").json()
    assert len(filtered["entries"]) == 1
    assert filtered["entries"][0]["id"] == entry1["id"]

    # Delete
    assert client.delete(f"/api/journal/{entry1['id']}").status_code == 200
    assert client.delete(f"/api/journal/{entry2['id']}").status_code == 200
    assert client.delete("/api/journal/999999").status_code == 404


def test_force_refresh_and_snapshot_rank_update():
    from unittest.mock import patch

    from app.models import MetricSnapshot
    from app.services import data_service

    tk = "FORCE_TEST.SA"
    calls = []

    class FakeProvider:
        name = "fake"
        priority = 1

        def fetch_stock(self, ticker, data, **kwargs):
            calls.append(ticker)
            data["price"] = 10.0 * len(calls)

        def fetch_reit(self, ticker, data, **kwargs):
            pass

    try:
        with patch.object(data_service, "get_providers", return_value=[FakeProvider()]):
            r1 = data_service.fetch_stock_metrics(tk, force_refresh=False)
            assert r1["price"] == 10.0
            # Cached hit
            r2 = data_service.fetch_stock_metrics(tk, force_refresh=False)
            assert r2["price"] == 10.0
            assert len(calls) == 1
            # Force refresh bypasses valid cache
            r3 = data_service.fetch_stock_metrics(tk, force_refresh=True)
            assert r3["price"] == 20.0
            assert len(calls) == 2

        data_service.update_snapshot_ranks([{"ticker": tk, "final_rank": 3}])
        snap = MetricSnapshot.get(
            (MetricSnapshot.ticker == tk)
            & (MetricSnapshot.snap_date == datetime.date.today().isoformat())
        )
        assert snap.final_rank == 3.0
    finally:
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == tk).execute()
        MetricSnapshot.delete().where(MetricSnapshot.ticker == tk).execute()


def test_scanner_excludes_us_reits_and_filters_min_adtv():
    now = datetime.datetime.now()
    for row in (
        {
            "ticker": "USGOOD",
            "name": "US Good Co",
            "price": 100.0,
            "ebit_ev": 14.0,
            "roic": 18.0,
            "fcf_ev": 10.0,
            "fcf_ev_3y": 9.5,
            "adtv": 5_000_000.0,
        },
        {
            "ticker": "USTHIN",
            "name": "US Illiquid Co",
            "price": 10.0,
            "ebit_ev": 15.0,
            "fcf_ev": 11.0,
            "adtv": 200_000.0,
        },
        {
            "ticker": "USREIT1",
            "name": "Some REIT",
            "price": 50.0,
            "industry": "REIT - Retail",
            "_us_reit_enriched": True,
            "ebit_ev": 12.0,
            "fcf_ev": 9.0,
            "adtv": 10_000_000.0,
        },
    ):
        ParsedMetricsCache.replace(
            ticker=row["ticker"],
            data=json.dumps(row),
            last_updated=now,
        ).execute()
    try:
        res = query_cached_deep_value(market="US", min_adtv=1_000_000.0)
        tickers = [it["ticker"] for it in res["items"]]
        assert "USREIT1" not in tickers
        assert "USTHIN" not in tickers
        assert "USGOOD" in tickers
    finally:
        ParsedMetricsCache.delete().where(
            ParsedMetricsCache.ticker.in_(["USGOOD", "USTHIN", "USREIT1"])
        ).execute()


def test_dcf_no_fcff_cherry_picking_and_economic_shares():
    from unittest.mock import MagicMock, patch

    from app.services.valuation_service import (
        _extract_normalized_fcff,
        evaluate_ticker,
        reset_valuation_cache,
    )

    # 2 cash-burn years + 1 small positive year => average MUST be negative (-266.67)
    bad_tk = MagicMock()
    bad_tk.cashflow = pd.DataFrame(
        {"2025": [100.0], "2024": [-400.0], "2023": [-500.0]},
        index=["Free Cash Flow"],
    )
    bad_tk.financials = pd.DataFrame()
    avg_fcff = _extract_normalized_fcff(bad_tk, fx_rate=1.0, tax_rate=0.25)
    assert avg_fcff is not None and avg_fcff < 0

    # Dual-class B3 share count mismatch >15% => DCF uses market_cap / price
    reset_valuation_cache()
    dual_tk = MagicMock()
    dual_tk.info = {
        "shortName": "Dual Co",
        "currentPrice": 50.0,
        "marketCap": 10000.0,
        "sharesOutstanding": 100.0,   # skewed half-class count (100 * 50 = 5000 != 10000)
        "totalDebt": 0.0,
        "totalCash": 0.0,
        "beta": 1.0,
        "currency": "BRL",
        "financialCurrency": "BRL",
    }
    dual_tk.fast_info = None
    dual_tk.cashflow = pd.DataFrame({"2025": [1000.0]}, index=["Free Cash Flow"])
    dual_tk.financials = pd.DataFrame()
    dual_tk.balance_sheet = pd.DataFrame()
    with (
        patch("app.services.valuation_service.yf.Ticker", return_value=dual_tk),
        patch("app.services.valuation_service.get_macro_rates", return_value={"selic": 12.0, "ipca_12m": 4.5, "is_fallback": False}),
    ):
        val = evaluate_ticker("DUAL4.SA", model="dcf", wacc_override=12.0, growth_override=6.0, terminal_g_override=4.0)
    assert val["assumptions"]["shares_outstanding"] == 200.0


def test_financial_holdings_subgroup_ranking_and_new_domain_flags():
    bank = {
        "ticker": "ITUB4.SA",
        "sector": "Financial Services",
        "pe": 7.0,
        "roe": 21.0,
        "p_vpa": 1.4,
        "dividend_yield": 8.0,
        "adtv": 500_000_000.0,
    }
    holding = {
        "ticker": "ITSA4.SA",
        "pe": 6.5,
        "roe": 18.0,
        "p_vpa": 1.1,
        "dividend_yield": 9.0,
        "adtv": 200_000_000.0,
    }
    ind = {
        "ticker": "IND3.SA",
        "ebit_ev": 14.0,
        "roic": 20.0,
        "fcf_ev": 10.0,
        "fcf_ev_3y": 9.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "debt_ebit": 0.5,
        "adtv": 20_000_000.0,
    }
    apply_deep_value_ranking([bank, holding, ind], strategy="deep_value")
    assert bank["dv_pass"] is True
    assert holding["dv_pass"] is True
    assert bank["dv_score"] <= 100.0
    assert holding["dv_score"] <= 100.0

    # New domain metrics + risk flags
    cols = _annual_cols()[:3]
    fin = pd.DataFrame(
        {
            cols[0]: [1000.0, 200.0, 300.0],
            cols[1]: [900.0, 180.0, 200.0],
            cols[2]: [850.0, 160.0, 180.0],
        },
        index=["Total Revenue", "Operating Income", "Net Income"],
    )
    bs = pd.DataFrame(
        {
            cols[0]: [1000.0, 150.0, 100.0, 120.0],
            cols[1]: [950.0, 120.0, 100.0, 110.0],
            cols[2]: [900.0, 100.0, 100.0, 100.0],
        },
        index=["Total Assets", "Current Debt", "Cash And Cash Equivalents", "Total Debt"],
    )
    acf = pd.DataFrame(
        {
            cols[0]: [200.0, -50.0, 100.0, 100.0],
            cols[1]: [50.0, -50.0, 100.0, 100.0],
            cols[2]: [10.0, -50.0, 100.0, 100.0],
        },
        index=[
            "Free Cash Flow",
            "Capital Expenditure",
            "Depreciation And Amortization",
            "Operating Cash Flow",
        ],
    )
    d = {"ticker": "RISK3.SA", "price": 10.0, "market_cap": 1000.0, "debt_ebit": 1.8}
    info = {"averageDailyVolume10Day": 10_000, "enterpriseValue": 1200.0}
    compute_deep_value_metrics(d, info, fin, None, bs, acf, None, 1.0, False)

    assert d["adtv"] == 100_000.0
    assert d["capex_to_da"] == 0.5
    assert d["st_debt_to_cash"] == 1.5
    assert d["sloan_accruals"] == 20.0
    assert d["fcf_stability"] == round(10.0 / ((200.0 + 50.0 + 10.0) / 3.0), 2)

    assess_risk_and_deep_value(d)
    assert "Subinvestimento (CapEx < D&A)" in d["risk_flags"]
    assert "FCF volátil (mín << média)" in d["risk_flags"]
    assert "Risco refinanciamento (CP > Caixa)" in d["risk_flags"]
    assert "Accruals elevados (>10%)" in d["risk_flags"]
    assert "Baixa liquidez" in d["risk_flags"]


def test_journal_exit_price_locks_return_and_derives_risk_tier():
    ParsedMetricsCache.replace(
        ticker="LOCK3.SA",
        data=json.dumps({
            "ticker": "LOCK3.SA",
            "name": "Lock Co",
            "price": 100.0,
            "fcf_ev": -5.0,  # high risk -> derived automatically
        }),
        last_updated=datetime.datetime.now(),
    ).execute()
    try:
        r = client.post(
            "/api/journal",
            json={
                "ticker": "LOCK3",
                "market": "BR",
                "status": "closed_win",
                "entry_date": "2026-01-01",
                "entry_price": 50.0,
                "exit_price": 70.0,
                "exit_date": "2026-02-01",
            },
        )
        assert r.status_code == 200
        e = r.json()
        assert e["entry_risk_tier"] == "high"
        # Locked to exit_price (70 vs 50 = +40%), NOT current_price (100 vs 50 = +100%)
        assert e["return_pct"] == 40.0
        assert e["days_held"] == 31
        assert client.delete(f"/api/journal/{e['id']}").status_code == 200
    finally:
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == "LOCK3.SA").execute()


def test_p0_fake_fcf_non_organic_yield_and_hapv_exclusion():
    from app.domain.calculations import is_financial_institution

    # HAPV3 must NOT be treated as a financial institution
    assert is_financial_institution(
        {"ticker": "HAPV3.SA", "sector": "Financial Services", "industry": "Insurance - Life"}
    ) is False

    # Fake FCF (ALLD3-style: FCF 116% vs EBIT/EV 31%) flagged and winsorized
    alld = {
        "ticker": "ALLD3.SA",
        "fcf_ev": 116.0,
        "fcf_ev_3y": 200.0,
        "owner_earnings_ev": 116.0,
        "ebit_ev": 31.0,
        "roic": 10.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "cash_conversion": 650.0,
        "shareholder_yield": 47.0,
        "debt_ebit": 0.2,
        "interest_coverage": 2.2,  # ignored because debt_ebit <= 0.5
        "piotroski_score": 6,
    }
    clean = {
        "ticker": "CLEAN3.SA",
        "fcf_ev": 25.0,
        "fcf_ev_3y": 24.0,
        "owner_earnings_ev": 25.0,
        "ebit_ev": 32.0,
        "roic": 22.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "cash_conversion": 98.0,
        "shareholder_yield": 12.0,
        "debt_ebit": 0.1,
        "interest_coverage": 20.0,
        "piotroski_score": 8,
    }
    apply_deep_value_ranking([alld, clean], strategy="deep_value")
    assert "FCF anômalo (>2x EBIT)" in alld["risk_flags"]
    assert "Cobertura de juros <4x" not in alld["risk_flags"]
    assert clean["dv_rank"] == 1

    # Debt-funded buyback (CRM-style) flagged
    crm = {
        "ticker": "CRM",
        "fcf_ev": 9.7,
        "ebit_ev": 8.1,
        "shareholder_yield": 30.0,
        "debt_ebit": 2.67,
        "current_ratio": 0.76,
    }
    assess_risk_and_deep_value(crm)
    assert "Distribuição > FCF (dívida/extra)" in crm["risk_flags"]
    assert "Liquidez corrente <1.1x" in crm["risk_flags"]  # debt_ebit > 1.5 -> real stress


def test_p0_valuation_floor_conditional_cr_and_piotroski_gate():
    # PG-style expensive US compounder with low current ratio but strong balance sheet
    pg = {
        "ticker": "PG",
        "fcf_ev": 3.59,
        "fcf_ev_3y": 3.56,
        "owner_earnings_ev": 3.47,
        "ebit_ev": 4.98,
        "roic": 21.3,
        "debt_ebit": 0.94,
        "interest_coverage": 23.6,
        "current_ratio": 0.68,
        "altman_z": 5.98,
        "piotroski_score": 6,
    }
    assess_risk_and_deep_value(pg)
    assert "Liquidez corrente <1.1x" not in pg["risk_flags"]
    assert pg["risk_tier"] == "low"
    assert pg["dv_pass"] is False
    assert pg["dv_fail_reason"] == "Múltiplo caro (sem prêmio sobre Rf)"

    # VLID3-style Piotroski <= 3 forced to high risk & DV FAIL
    vlid = {
        "ticker": "VLID3.SA",
        "fcf_ev": 19.8,
        "ebit_ev": 30.0,
        "piotroski_score": 3,
        "revenue_cagr_3y": -7.5,
        "op_margin_delta": -5.2,
    }
    assess_risk_and_deep_value(vlid)
    assert vlid["risk_tier"] == "high"
    assert vlid["dv_pass"] is False
    assert "Receita em queda (<-5%/ano)" in vlid["risk_flags"]
    assert "Margem em compressão (<-4pp)" in vlid["risk_flags"]


def test_p1_dedupe_br_classes_and_stale_schema_count():
    from app.domain.calculations import dedupe_br_share_classes
    from app.services.data_service import METRICS_SCHEMA_VERSION

    items = [
        {"ticker": "POMO3.SA", "adtv": 5_000_000.0},
        {"ticker": "POMO4.SA", "adtv": 80_000_000.0},
        {"ticker": "AAPL", "adtv": 1_000_000_000.0},
    ]
    deduped = dedupe_br_share_classes(items)
    tks = {x["ticker"] for x in deduped}
    assert tks == {"POMO4.SA", "AAPL"}

    before_stale = query_cached_deep_value(market="BR", dedupe_classes=True)["stale_schema_count"]
    now = datetime.datetime.now()
    for row in (
        {"ticker": "OLDX3.SA", "price": 10.0, "fcf_ev": 14.0, "ebit_ev": 18.0, "adtv": 2_000_000.0},
        {"ticker": "OLDX4.SA", "price": 10.0, "fcf_ev": 14.0, "ebit_ev": 18.0, "adtv": 10_000_000.0},
        {"ticker": "NEWX3.SA", "price": 20.0, "fcf_ev": 14.0, "ebit_ev": 18.0, "_schema_v": METRICS_SCHEMA_VERSION, "adtv": 5_000_000.0},
    ):
        ParsedMetricsCache.replace(ticker=row["ticker"], data=json.dumps(row), last_updated=now).execute()
    try:
        res = query_cached_deep_value(market="BR", dedupe_classes=True)
        assert res["stale_schema_count"] - before_stale == 2
        res_tks = [it["ticker"] for it in res["items"]]
        assert "OLDX4.SA" in res_tks
        assert "OLDX3.SA" not in res_tks
    finally:
        ParsedMetricsCache.delete().where(
            ParsedMetricsCache.ticker.in_(["OLDX3.SA", "OLDX4.SA", "NEWX3.SA"])
        ).execute()


def test_p2_archetypes_reverse_dcf_and_checklist():
    from app.domain.calculations import compute_implied_fcf_growth_from_yield

    g_low = compute_implied_fcf_growth_from_yield(15.0, is_br=False)
    g_high = compute_implied_fcf_growth_from_yield(3.0, is_br=False)
    assert g_low is not None and g_high is not None and g_low < g_high

    quality = {
        "ticker": "QUALUS",
        "fcf_ev": 9.0,
        "owner_earnings_ev": 9.0,
        "ebit_ev": 12.0,
        "roic": 22.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "fcf_consistency": "4/4",
        "piotroski_score": 8,
        "debt_ebit": 0.5,
        "share_dilution_3y": -0.5,
        "sbc_pct_fcf": 5.0,
        "revenue_cagr_3y": 4.0,
        "op_margin_delta": 0.5,
        "sloan_accruals": -1.0,
        "cash_conversion": 102.0,
    }
    net_cash = {
        "ticker": "NCASH",
        "fcf_ev": 9.0,
        "ebit_ev": 14.0,
        "net_cash_pct_mcap": 35.0,
        "p_tbv": 0.9,
    }
    cannibal = {
        "ticker": "CANN",
        "fcf_ev": 12.0,
        "ebit_ev": 14.0,
        "shareholder_yield": 11.0,
        "share_dilution_3y": -3.0,
        "debt_ebit": 0.8,
    }
    fin = {
        "ticker": "ITUB4.SA",
        "pe": 6.5,
        "roe": 21.0,
        "p_vpa": 1.3,
        "dividend_yield": 8.0,
    }
    for obj in (quality, net_cash, cannibal, fin):
        assess_risk_and_deep_value(obj)

    assert quality["dv_archetype"] == "quality"
    assert net_cash["dv_archetype"] == "net_cash"
    assert cannibal["dv_archetype"] == "cannibal"
    assert fin["dv_archetype"] == "financial"
    assert len(quality["dv_checklist"]) == 6
    assert all(c["passed"] is True for c in quality["dv_checklist"])
    assert quality["implied_fcf_growth"] is not None
    assert quality["data_completeness"] < 100  # missing interest_coverage/current_ratio/altman_z


def test_portfolio_risk_monitoring_and_high_risk_count():
    from app.models import PortfolioPosition
    from app.services.portfolio_service import get_portfolio_summary

    now = datetime.datetime.now()
    ParsedMetricsCache.replace(
        ticker="PFRISK.SA",
        data=json.dumps({
            "ticker": "PFRISK.SA",
            "name": "Risky Co",
            "price": 10.0,
            "fcf_ev": -4.0,
            "debt_ebit": 5.0,
            "ebit_ev": 6.0,
        }),
        last_updated=now,
    ).execute()
    PortfolioPosition.replace(
        ticker="PFRISK.SA",
        market="BR",
        asset_class="br-stocks",
        quantity=100,
        avg_price=12.0,
        updated_at=now,
    ).execute()
    try:
        summary = get_portfolio_summary()
        assert summary["high_risk_count"] >= 1
        pos = next(p for p in summary["positions"] if p["ticker"] == "PFRISK.SA")
        assert pos["risk_tier"] == "high"
        assert "FCF negativo" in pos["risk_flags"]
    finally:
        PortfolioPosition.delete().where(PortfolioPosition.ticker == "PFRISK.SA").execute()
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == "PFRISK.SA").execute()


def test_journal_alerts_target_risk_and_entry():
    now = datetime.datetime.now()
    ParsedMetricsCache.replace(
        ticker="ALRT3.SA",
        data=json.dumps({
            "ticker": "ALRT3.SA",
            "name": "Alert Co",
            "price": 100.0,
            "fcf_ev": -2.0,  # high risk today
            "ebit_ev": 5.0,
        }),
        last_updated=now,
    ).execute()
    ids = []
    try:
        r1 = client.post(
            "/api/journal",
            json={
                "ticker": "ALRT3",
                "market": "BR",
                "status": "active",
                "entry_price": 50.0,
                "target_price": 90.0,
                "entry_risk_tier": "low",
                "thesis": "Active thesis hitting target & deteriorating",
            },
        )
        assert r1.status_code == 200
        e1 = r1.json()
        ids.append(e1["id"])
        codes1 = {a["code"] for a in e1["alerts"]}
        assert "target_hit" in codes1
        assert "risk_deteriorated" in codes1

        r2 = client.post(
            "/api/journal",
            json={
                "ticker": "ALRT3",
                "market": "BR",
                "status": "watching",
                "entry_price": 110.0,  # current 100 <= entry 110 -> entry_reached
                "entry_risk_tier": "high",
                "thesis": "Watching pullback",
            },
        )
        assert r2.status_code == 200
        e2 = r2.json()
        ids.append(e2["id"])
        codes2 = {a["code"] for a in e2["alerts"]}
        assert "entry_reached" in codes2
        assert "risk_deteriorated" not in codes2

        listing = client.get("/api/journal").json()
        assert listing["summary"]["alerts_count"] >= 3
    finally:
        for i in ids:
            client.delete(f"/api/journal/{i}")
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == "ALRT3.SA").execute()


def test_backup_export_and_idempotent_restore():
    from app.models import PortfolioPosition, ThesisEntry

    payload = {
        "positions": [
            {"ticker": "BKP3.SA", "asset_class": "br-stocks", "quantity": 50, "avg_price": 20.0},
        ],
        "theses": [
            {
                "ticker": "BKP3.SA",
                "market": "BR",
                "status": "active",
                "entry_date": "2026-05-01",
                "entry_price": 20.0,
                "target_price": 32.0,
                "thesis": "Backup test thesis",
            }
        ],
    }
    try:
        r1 = client.post("/api/backup/restore", json=payload)
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["restored_positions"] == 1
        assert b1["restored_theses"] == 1
        assert b1["skipped_theses"] == 0

        # Re-import skips duplicate thesis
        r2 = client.post("/api/backup/restore", json=payload)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["restored_theses"] == 0
        assert b2["skipped_theses"] == 1

        exp = client.get("/api/backup")
        assert exp.status_code == 200
        data = exp.json()
        assert any(p["ticker"] == "BKP3.SA" for p in data["positions"])
        assert any(t["ticker"] == "BKP3.SA" and t["thesis"] == "Backup test thesis" for t in data["theses"])
    finally:
        PortfolioPosition.delete().where(PortfolioPosition.ticker == "BKP3.SA").execute()
        ThesisEntry.delete().where(ThesisEntry.ticker == "BKP3.SA").execute()


def test_gross_profitability_extraction():
    from app.providers.yfinance_provider import compute_deep_value_metrics

    # Direct Gross Profit row
    fin = pd.DataFrame({"2025": [420.0]}, index=["Gross Profit"])
    bs = pd.DataFrame({"2025": [1000.0]}, index=["Total Assets"])
    data = {"ticker": "GP1", "price": 50.0, "market_cap": 1000.0}
    compute_deep_value_metrics(data, {"enterpriseValue": 1000.0}, fin, pd.DataFrame(), bs, pd.DataFrame(), pd.DataFrame())
    assert data["gross_profitability"] == 42.0

    # Fallback: Total Revenue - Cost Of Revenue
    fin_fb = pd.DataFrame({"2025": [1000.0, 650.0]}, index=["Total Revenue", "Cost Of Revenue"])
    data_fb = {"ticker": "GP2", "price": 50.0, "market_cap": 1000.0}
    compute_deep_value_metrics(data_fb, {"enterpriseValue": 1000.0}, fin_fb, pd.DataFrame(), bs, pd.DataFrame(), pd.DataFrame())
    assert data_fb["gross_profitability"] == 35.0


def test_quality_value_scores_and_compounder_ranking():
    compounder = {
        "ticker": "DECKX",
        "price": 100.0,
        "roic": 35.0,
        "gross_profitability": 42.0,
        "fcf_ev": 8.5,
        "fcf_ev_3y": 8.0,
        "owner_earnings_ev": 8.2,
        "ebit_ev": 11.5,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "fcf_stability": 0.85,
        "piotroski_score": 8,
        "altman_z": 6.5,
        "debt_ebit": 0.1,
        "interest_coverage": 30.0,
        "cash_conversion": 98.0,
        "sloan_accruals": -2.0,
        "share_dilution_3y": -1.5,
        "sbc_pct_fcf": 6.0,
        "revenue_cagr_3y": 10.0,
        "op_margin_delta": 1.2,
        "shareholder_yield": 5.5,
        "history_4y": [
            {"year": 2025, "operating_margin": 23.1},
            {"year": 2024, "operating_margin": 22.0},
            {"year": 2023, "operating_margin": 21.0},
            {"year": 2022, "operating_margin": 19.0},
        ],
    }
    turnaround = {
        "ticker": "MNTNX",
        "price": 20.0,
        "roic": 22.0,
        "gross_profitability": 18.0,
        "fcf_ev": 10.0,
        "fcf_ev_3y": 9.0,
        "owner_earnings_ev": 9.5,
        "ebit_ev": 12.0,
        "fcf_positive_years": 3,
        "fcf_total_years": 4,
        "fcf_stability": 0.15,
        "piotroski_score": 6,
        "debt_ebit": 1.2,
        "history_4y": [
            {"year": 2025, "operating_margin": 8.3},
            {"year": 2024, "operating_margin": -0.7},
            {"year": 2023, "operating_margin": -26.2},
            {"year": 2022, "operating_margin": -71.0},
        ],
    }
    cyclical = {
        "ticker": "PARRX",
        "price": 30.0,
        "roic": 38.0,
        "gross_profitability": 16.0,
        "fcf_ev": 18.0,
        "fcf_ev_3y": 8.0,
        "owner_earnings_ev": 17.5,
        "ebit_ev": 14.0,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "fcf_stability": 0.2,
        "piotroski_score": 7,
        "debt_ebit": 1.1,
        "history_4y": [
            {"year": 2025, "operating_margin": 6.0},
            {"year": 2024, "operating_margin": 0.5},
            {"year": 2023, "operating_margin": 8.0},
            {"year": 2022, "operating_margin": 2.0},
        ],
    }
    fake_fcf = {
        "ticker": "ALLDX",
        "price": 10.0,
        "roic": 9.0,
        "fcf_ev": 35.0,
        "fcf_ev_3y": 12.0,
        "owner_earnings_ev": 35.0,
        "ebit_ev": 11.0,
        "fcf_positive_years": 3,
        "fcf_total_years": 4,
        "piotroski_score": 6,
        "debt_ebit": 1.4,
        "history_4y": [
            {"year": 2025, "operating_margin": 6.0},
            {"year": 2024, "operating_margin": 5.5},
        ],
    }
    expensive = {
        "ticker": "PGEXP",
        "price": 170.0,
        "roic": 22.0,
        "gross_profitability": 35.0,
        "fcf_ev": 3.5,
        "fcf_ev_3y": 3.5,
        "owner_earnings_ev": 3.4,
        "ebit_ev": 4.9,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "fcf_stability": 0.9,
        "piotroski_score": 7,
        "debt_ebit": 0.9,
        "interest_coverage": 22.0,
        "altman_z": 6.0,
        "history_4y": [
            {"year": 2025, "operating_margin": 22.0},
            {"year": 2024, "operating_margin": 22.5},
            {"year": 2023, "operating_margin": 21.5},
            {"year": 2022, "operating_margin": 21.8},
        ],
    }

    basket = [turnaround, cyclical, fake_fcf, expensive, compounder]
    apply_deep_value_ranking(basket, strategy="quality_value")

    assert compounder["dv_rank"] == 1
    assert compounder["dv_archetype"] == "quality"
    assert compounder["quality_score"] >= 75.0
    assert compounder["qv_score"] > turnaround["qv_score"]
    assert compounder["qv_score"] > cyclical["qv_score"]
    assert compounder["qv_score"] > fake_fcf["qv_score"]
    assert compounder["qv_score"] > expensive["qv_score"]

    assert turnaround["dv_archetype"] != "quality"
    assert cyclical["dv_archetype"] != "quality"
    assert expensive["dv_pass"] is False
    assert expensive["dv_fail_reason"] == "Múltiplo caro (sem prêmio sobre Rf)"


def test_cycle_aware_normalized_fcf_and_quality_garp_floor():
    # Compounder investing in 1y CapEx dip (KEPL3-like)
    dip_comp = {
        "ticker": "KEPLX.SA",
        "roic": 16.5,
        "gross_profitability": 32.0,
        "fcf_ev": 5.4,
        "owner_earnings_ev": 5.4,
        "fcf_ev_3y": 11.0,
        "ebit_ev": 11.6,
        "fcf_positive_years": 4,
        "fcf_total_years": 4,
        "fcf_stability": 0.72,
        "piotroski_score": 8,
        "debt_ebit": 0.2,
        "interest_coverage": 25.0,
        "altman_z": 4.8,
        "cash_conversion": 90.0,
        "sloan_accruals": 0.0,
        "share_dilution_3y": -0.2,
        "revenue_cagr_3y": 6.0,
        "op_margin_delta": 0.4,
        "history_4y": [
            {"year": 2025, "operating_margin": 18.0},
            {"year": 2024, "operating_margin": 17.5},
            {"year": 2023, "operating_margin": 18.2},
            {"year": 2022, "operating_margin": 17.8},
        ],
    }
    assess_risk_and_deep_value(dip_comp)
    assert dip_comp["normalized_fcf_ev"] == 8.2  # 0.5*5.4 + 0.5*11.0
    assert dip_comp["quality_score"] >= 70.0
    assert dip_comp["dv_pass"] is True

    # Cyclical spike pulled down by 3y normalized average
    peak = {
        "ticker": "PEAKX",
        "fcf_ev": 16.0,
        "owner_earnings_ev": 16.0,
        "fcf_ev_3y": 3.0,
        "ebit_ev": 12.0,
        "fcf_positive_years": 3,
        "fcf_total_years": 4,
    }
    assess_risk_and_deep_value(peak)
    assert peak["normalized_fcf_ev"] == 7.55  # 0.35*16.0 + 0.65*3.0
    assert "Pico cíclico (TTM >> 3a)" in peak["risk_flags"]


def test_scanner_quality_value_strategy_and_min_quality_filter():
    now = datetime.datetime.now()
    rows = [
        {
            "ticker": "QVHI3.SA",
            "name": "High Quality BR",
            "price": 25.0,
            "roic": 34.0,
            "gross_profitability": 38.0,
            "fcf_ev": 11.5,
            "fcf_ev_3y": 11.0,
            "owner_earnings_ev": 11.2,
            "ebit_ev": 15.0,
            "fcf_positive_years": 4,
            "fcf_total_years": 4,
            "fcf_stability": 0.85,
            "piotroski_score": 8,
            "debt_ebit": 0.2,
            "interest_coverage": 25.0,
            "altman_z": 5.5,
            "cash_conversion": 100.0,
            "history_4y": [
                {"year": 2025, "operating_margin": 22.0},
                {"year": 2024, "operating_margin": 21.0},
                {"year": 2023, "operating_margin": 20.5},
            ],
        },
        {
            "ticker": "QVLO3.SA",
            "name": "Low Quality BR",
            "price": 5.0,
            "roic": 7.0,
            "fcf_ev": 12.0,
            "fcf_ev_3y": 11.5,
            "owner_earnings_ev": 12.0,
            "ebit_ev": 16.0,
            "fcf_positive_years": 2,
            "fcf_total_years": 4,
            "fcf_stability": 0.1,
            "piotroski_score": 4,
            "debt_ebit": 2.9,
            "history_4y": [
                {"year": 2025, "operating_margin": 3.0},
                {"year": 2024, "operating_margin": -2.0},
            ],
        },
    ]
    for r in rows:
        ParsedMetricsCache.replace(ticker=r["ticker"], data=json.dumps(r), last_updated=now).execute()
    try:
        resp = client.get("/api/scanner/results?market=BR&strategy=quality_value&min_quality_score=70")
        assert resp.status_code == 200
        body = resp.json()
        assert body["strategy"] == "quality_value"
        tks = [it["ticker"] for it in body["items"]]
        assert "QVHI3.SA" in tks
        assert "QVLO3.SA" not in tks

        s_resp = client.get("/api/stocks/br?tickers=QVHI3.SA,QVLO3.SA&strategy=quality_value")
        assert s_resp.status_code == 200
        s_body = s_resp.json()
        ranked = sorted(s_body, key=lambda x: x["dv_rank"])
        assert ranked[0]["ticker"] == "QVHI3.SA"
        assert ranked[0]["qv_score"] is not None
    finally:
        ParsedMetricsCache.delete().where(
            ParsedMetricsCache.ticker.in_(["QVHI3.SA", "QVLO3.SA"])
        ).execute()
