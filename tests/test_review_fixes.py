"""
Regression tests for critical review fixes (Phases 1-3).
"""
import concurrent.futures
import datetime
import threading
import time
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from app.database import db, init_db
from app.domain.calculations import (
    calculate_ranking,
    compute_ceiling_price,
    is_br_fii,
)
from app.models import News, ParsedMetricsCache, SecCompany
from app.providers.fundamentus_provider import (
    MIN_SECONDS_BETWEEN_REQUESTS,
    FundamentusProvider,
)
from app.providers.yfinance_provider import YFinanceProvider, compute_ttm_fcf
from app.services import data_service
from app.services.proventos_service import (
    get_us_dividends_calendar,
    reset_us_dividends_cache,
)
from app.services.sec_news_service import fetch_and_store_sec_news
from app.services.valuation_service import _extract_trailing_dps


def test_is_br_fii_excludes_units_and_etfs():
    for non_fii in ("TAEE11.SA", "SANB11.SA", "KLBN11.SA", "BPAC11", "BOVA11.SA", "IVVB11.SA", "PETR4.SA"):
        assert is_br_fii(non_fii) is False, f"{non_fii} should not be classified as FII"

    for fii in ("HGLG11.SA", "MXRF11.SA", "KNRI11"):
        assert is_br_fii(fii) is True, f"{fii} should be classified as FII"

    assert is_br_fii("XXXX11.SA", info={"sector": "Utilities"}) is False
    assert is_br_fii("XXXX11.SA", info={"quoteType": "ETF"}) is False
    assert is_br_fii("XXXX11.SA", info={"sector": "Real Estate"}) is True


def test_us_reit_cache_not_poisoned_by_us_stocks_fetch():
    tk = "OREIT_TEST"
    calls = []

    class FakeProvider:
        name = "fake"
        priority = 1

        def fetch_stock(self, ticker, data, is_us_reit=False, **kwargs):
            calls.append(is_us_reit)
            data["price"] = 55.0
            if is_us_reit:
                data["segmento"] = "Retail"
                data["ffo_cota"] = 4.0
                data["ffo_yield"] = 7.27

        def fetch_reit(self, ticker, data, **kwargs):
            pass

    try:
        with patch.object(data_service, "get_providers", return_value=[FakeProvider()]):
            stock_res = data_service.fetch_stock_metrics(tk, is_us_reit=False)
            assert stock_res.get("ffo_cota") is None

            # Subsequent US REIT request must NOT hit the non-REIT cache entry
            reit_res = data_service.fetch_stock_metrics(tk, is_us_reit=True)
            assert reit_res.get("ffo_cota") == 4.0
            assert reit_res.get("segmento") == "Retail"
            assert reit_res.get("_us_reit_enriched") is True
            assert calls == [False, True]

            # Third US REIT request MUST hit the enriched cache
            reit_res2 = data_service.fetch_stock_metrics(tk, is_us_reit=True)
            assert reit_res2.get("ffo_cota") == 4.0
            assert calls == [False, True]
    finally:
        ParsedMetricsCache.delete().where(ParsedMetricsCache.ticker == tk).execute()


def test_fundamentus_provider_thread_local_sessions_and_rate_limit():
    provider = FundamentusProvider()
    sessions = []
    timestamps = []
    lock = threading.Lock()

    def fake_worker(_):
        sess = provider._get_session()
        with lock:
            sessions.append(id(sess))

        fake_resp = MagicMock()
        fake_resp.content = b"ok"
        fake_resp.raise_for_status = lambda: None

        def fake_get(*args, **kwargs):
            with lock:
                timestamps.append(time.monotonic())
            return fake_resp

        with patch.object(sess, "get", side_effect=fake_get):
            return provider._get("https://example.com")

    barrier = threading.Barrier(2)

    def run_synced(i):
        barrier.wait()
        return fake_worker(i)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(run_synced, [0, 1]))

    assert results == ["ok", "ok"]
    assert len(set(sessions)) == 2, "Each worker thread must receive its own requests.Session"
    assert len(timestamps) == 2
    assert (max(timestamps) - min(timestamps)) >= (MIN_SECONDS_BETWEEN_REQUESTS * 0.8)


def test_sec_news_insider_filter_discovers_unparsed_form4():
    today = datetime.date.today()
    now_dt = datetime.datetime.combine(today, datetime.time(12, 0))
    SecCompany.replace(cik="0000320193", ticker="AAPL_INS", name="Apple Test").execute()
    buy_row = News.create(
        title="Apple Test (AAPL_INS) - Form 4 (Insider)",
        link="https://sec.example.com/form4-buy-1",
        published_at=now_dt,
        source="SEC",
        market="US",
        asset="AAPL_INS",
        company="Apple Test",
        news_type="Form 4 (Insider)",
        category="routine",  # initially unparsed routine
        instrument="stock",
        form_type="4",
        cik="0000320193",
        accession="0000320193-26-000001",
        tz="America/New_York",
    )
    routine_row = News.create(
        title="Apple Test (AAPL_INS) - Form 4 (Insider)",
        link="https://sec.example.com/form4-routine-2",
        published_at=now_dt,
        source="SEC",
        market="US",
        asset="AAPL_INS",
        company="Apple Test",
        news_type="Form 4 (Insider)",
        category="routine",
        instrument="stock",
        form_type="4",
        cik="0000320193",
        accession="0000320193-26-000002",
        tz="America/New_York",
    )

    def fake_form4(cik, ticker, accession, link):
        if accession == "0000320193-26-000001":
            return [{
                "insider_name": "CEO TEST",
                "insider_role": "CEO",
                "transaction_code": "P",
                "shares": 1000.0,
                "price": 200.0,
                "value_usd": 200_000.0,
                "trade_date": today.isoformat(),
                "is_10b5_1": False,
            }]
        return [{
            "insider_name": "DIR TEST",
            "insider_role": "Director",
            "transaction_code": "A",
            "shares": 100.0,
            "price": 0.0,
            "value_usd": None,
            "trade_date": today.isoformat(),
            "is_10b5_1": False,
        }]

    try:
        with (
            patch("app.services.sec_news_service.sync_sec_companies"),
            patch("app.services.sec_news_service.fetch_company_submissions", return_value=[]),
            patch("app.services.sec_news_service.get_or_fetch_form4_trades", side_effect=fake_form4),
        ):
            rows = fetch_and_store_sec_news(
                target_date_str=today.isoformat(),
                tickers="AAPL_INS",
                categories="insider",
                include_reaction=False,
            )
        assert [r["id"] for r in rows] == [buy_row.id]
        assert rows[0]["category"] == "insider"
        assert News.get_by_id(buy_row.id).category == "insider"
        assert News.get_by_id(routine_row.id).category == "routine"
    finally:
        News.delete().where(News.id.in_([buy_row.id, routine_row.id])).execute()
        SecCompany.delete().where(SecCompany.cik == "0000320193").execute()


def test_yfinance_balance_sheet_skips_leading_nan():
    provider = YFinanceProvider()
    fake_tk = MagicMock()
    fake_tk.info = {
        "shortName": "NaN Test Co",
        "currentPrice": 20.0,
        "marketCap": 1000.0,
        "currency": "USD",
        "financialCurrency": "USD",
    }
    fake_tk.fast_info = None
    fake_tk.balance_sheet = pd.DataFrame(
        {
            "2026": [float("nan"), float("nan"), float("nan")],
            "2025": [2000.0, 800.0, 300.0],
        },
        index=["Total Assets", "Current Assets", "Current Liabilities"],
    )
    fake_tk.financials = pd.DataFrame()
    fake_tk.quarterly_financials = pd.DataFrame()
    fake_tk.quarterly_cashflow = pd.DataFrame()
    fake_tk.cashflow = pd.DataFrame()

    data = {"ticker": "NANTEST"}
    with patch("app.providers.yfinance_provider.yf.Ticker", return_value=fake_tk):
        provider.fetch_stock("NANTEST", data)

    assert data["p_a"] == 0.5   # 1000 / 2000
    assert data["p_nwc"] == 2.0  # 1000 / (800 - 300)


def test_compute_ttm_fcf_zero_does_not_fallback_to_annual():
    tc_mock = MagicMock()
    tc_mock.info = {"sharesOutstanding": 100.0}
    tc_mock.fast_info = None
    tc_mock.quarterly_cashflow = pd.DataFrame(
        {"Free Cash Flow": [10.0, -10.0, 5.0, -5.0]}
    ).T
    tc_mock.cashflow = pd.DataFrame({"Free Cash Flow": [500.0]}).T

    data = {"ticker": "ZEROFCF", "price": 50.0}
    compute_ttm_fcf("ZEROFCF", data, tc_mock)
    assert "p_fcf" not in data


def test_extract_trailing_dps_handles_low_percentage_yield():
    fake_tk = MagicMock()
    fake_tk.dividends = pd.Series(dtype=float)
    info = {"dividendYield": 0.45}  # 0.45% (NOT 45%!)
    dps = _extract_trailing_dps(fake_tk, info, price=100.0)
    assert dps == pytest.approx(0.45, rel=1e-6)


def test_ceiling_price_rejects_negative_required_yield():
    assert compute_ceiling_price(price=100.0, dividend_yield=8.0, ntnb_rate=2.0, spread=-5.0) is None


def test_us_reit_ranking_includes_net_cash_reit():
    reits = [
        {"ticker": "CASHREIT", "ffo_yield": 7.0, "p_vpa": 1.0, "debt_ebit": -1.5, "dividend_yield": 5.0},
        {"ticker": "DEBTREIT", "ffo_yield": 7.0, "p_vpa": 1.0, "debt_ebit": 5.0, "dividend_yield": 5.0},
    ]
    ranked = calculate_ranking(reits, "us_reit")
    by_tk = {r["ticker"]: r for r in ranked}
    assert by_tk["CASHREIT"]["final_rank"] == 1
    assert by_tk["DEBTREIT"]["final_rank"] == 2


def test_us_dividends_calendar_uses_ttl_cache_and_force_refresh():
    reset_us_dividends_cache()
    fake_tk = MagicMock()
    fake_tk.info = {"currentPrice": 50.0}
    fake_tk.dividends = pd.Series([0.25], index=pd.DatetimeIndex([pd.Timestamp.now() - pd.Timedelta(days=10)]))

    with patch("yfinance.Ticker", return_value=fake_tk) as mock_cls:
        r1 = get_us_dividends_calendar(["O"], days_back=90)
        r2 = get_us_dividends_calendar(["O"], days_back=90)
        assert mock_cls.call_count == 1
        assert len(r1) == 1 and len(r2) == 1

        get_us_dividends_calendar(["O"], days_back=90, force_refresh=True)
        assert mock_cls.call_count == 2


def test_news_indexes_optimized():
    init_db()
    idx_names = {
        row[0]
        for row in db.execute_sql(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='news'"
        ).fetchall()
    }
    for expected in (
        "news_market_asset_published_at",
        "news_market_published_at",
        "news_sec_form_type",
        "news_sec_cik",
        "news_sec_accession",
        "news_null_category",
    ):
        assert expected in idx_names, f"Missing expected index {expected}"

    for dropped in (
        "news_market",
        "news_asset",
        "news_asset_published_at",
        "news_category",
        "news_form_type",
        "news_cik",
        "news_accession",
    ):
        assert dropped not in idx_names, f"Redundant index {dropped} should be dropped"


def test_compact_expand_links_and_resolve_tz():
    from app.services.news_service import compact_b3_link, expand_news_link, resolve_news_tz

    full = "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail?idNoticia=3346540&agencia=18&dataNoticia=2026-05-05"
    assert compact_b3_link(full) == "b3:3346540"
    assert expand_news_link("b3:3346540", datetime.datetime(2026, 5, 5, 10, 0)) == full
    assert expand_news_link("b3:3346540", "2026-05-05 10:00:00") == full

    sec_url = "https://www.sec.gov/Archives/edgar/data/320193/0001/doc.htm"
    assert compact_b3_link(sec_url) == sec_url
    assert expand_news_link(sec_url, datetime.datetime(2026, 5, 5)) == sec_url

    assert resolve_news_tz("BR", "") == "America/Sao_Paulo"
    assert resolve_news_tz("US", "") == "America/New_York"
    assert resolve_news_tz("BR", "UTC") == "UTC"


def test_prune_and_optimize_database_end_to_end():
    from app.database import optimize_database
    from app.services.news_service import fetch_and_store_news

    old_dt = datetime.datetime.combine(datetime.date.today() - datetime.timedelta(days=120), datetime.time(10, 0))
    today_dt = datetime.datetime.combine(datetime.date.today(), datetime.time(10, 0))
    legacy_today_url = (
        "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail"
        f"?idNoticia=9990001&agencia=18&dataNoticia={today_dt.date().isoformat()}"
    )
    legacy_old_mat_url = (
        "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail"
        f"?idNoticia=9990002&agencia=18&dataNoticia={old_dt.date().isoformat()}"
    )

    created = [
        News.create(
            title="OLD ROUTINE",
            link="b3:9990010",
            published_at=old_dt,
            source="B3",
            market="BR",
            asset="ABCD",
            category="routine",
            tz="America/Sao_Paulo",
        ),
        News.create(
            title="OLD OTHER",
            link="b3:9990011",
            published_at=old_dt,
            source="B3",
            market="BR",
            asset="ABCD",
            category="other",
            tz="America/Sao_Paulo",
        ),
        News.create(
            title="OLD MATERIAL",
            link=legacy_old_mat_url,
            published_at=old_dt,
            source="B3",
            market="BR",
            asset="PETR",
            category="material",
            tz="America/Sao_Paulo",
        ),
        News.create(
            title="OLD PROVENTOS",
            link="b3:9990012",
            published_at=old_dt,
            source="B3",
            market="BR",
            asset="VALE",
            category="proventos",
            tz="America/Sao_Paulo",
        ),
        News.create(
            title="OLD INSIDER",
            link="https://sec.example.com/old-insider",
            published_at=old_dt,
            source="SEC",
            market="US",
            asset="AAPL",
            category="insider",
            tz="America/New_York",
        ),
        News.create(
            title="TODAY ROUTINE (OPT1-NM) - Comunicado ao Mercado",
            link=legacy_today_url,
            published_at=today_dt,
            source="B3",
            market="BR",
            asset="OPT1",
            company="TODAY ROUTINE",
            news_type="Comunicado ao Mercado",
            category="routine",
            tz="America/Sao_Paulo",
        ),
    ]
    ids = [r.id for r in created]

    try:
        summary = optimize_database(retention_days=90, vacuum=True)
        assert summary["pruned_rows"] == 2
        assert summary["compacted_links"] == 2
        assert summary["cleared_tz"] >= 4
        assert summary["db_bytes"] > 0

        remaining_links = {r.link for r in News.select(News.link).where(News.id.in_(ids))}
        assert remaining_links == {
            "b3:9990002",
            "b3:9990012",
            "https://sec.example.com/old-insider",
            "b3:9990001",
        }
        assert all(r.tz == "" for r in News.select(News.tz).where(News.id.in_(ids)))

        # Reading via fetch_and_store_news expands link & resolves tz transparently
        with patch("app.services.news_service._fetch_b3_chunk", return_value=0):
            rows = fetch_and_store_news(
                target_date_str=today_dt.date().isoformat(),
                tickers="OPT1",
                include_reaction=False,
            )
        assert len(rows) == 1
        assert rows[0]["link"] == legacy_today_url
        assert rows[0]["tz"] == "America/Sao_Paulo"
    finally:
        News.delete().where(News.id.in_(ids)).execute()
