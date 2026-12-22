"""Tests for domain calculation functions — pure logic, no mocks needed."""
import pytest
from app.domain.calculations import (
    compute_altman_z,
    compute_ceiling_price,
    compute_sharpe_ratio,
    compute_total_return_12m,
    calculate_ranking,
    enrich_fii_metrics,
    apply_magic_formula,
    compute_eps_cagr,
    compute_peg,
    is_financial_institution,
    STOCK_RANKING_INDICATORS,
    FII_RANKING_INDICATORS,
    US_REIT_RANKING_INDICATORS,
    FII_MIN_DAILY_LIQUIDITY,
)


class TestCeilingPrice:
    def test_basic_calculation(self):
        result = compute_ceiling_price(price=100.0, dividend_yield=8.0, ntnb_rate=6.0, spread=4.0)
        assert result == pytest.approx(80.0)  # (100 * 8) / (6 + 4) = 80

    def test_high_yield_above_ceiling(self):
        result = compute_ceiling_price(price=50.0, dividend_yield=12.0, ntnb_rate=5.0, spread=3.0)
        assert result == pytest.approx(75.0)  # (50 * 12) / 8 = 75 → price < ceiling

    def test_none_price_returns_none(self):
        assert compute_ceiling_price(price=None, dividend_yield=8.0, ntnb_rate=6.0, spread=4.0) is None

    def test_none_dy_returns_none(self):
        assert compute_ceiling_price(price=100.0, dividend_yield=None, ntnb_rate=6.0, spread=4.0) is None

    def test_zero_denominator_returns_none(self):
        assert compute_ceiling_price(price=100.0, dividend_yield=8.0, ntnb_rate=0.0, spread=0.0) is None


class TestTotalReturn:
    def test_basic_total_return(self):
        # 12m price appreciation 5.5% + dividend yield 8.5% = 14.0%
        assert compute_total_return_12m(val_12m=5.5, dividend_yield=8.5) == 14.0

    def test_negative_price_return(self):
        # Price dropped -10%, but DY was 8% -> net -2%
        assert compute_total_return_12m(val_12m=-10.0, dividend_yield=8.0) == -2.0

    def test_none_val_returns_none(self):
        assert compute_total_return_12m(val_12m=None, dividend_yield=8.0) is None

    def test_none_dy_treated_as_zero(self):
        assert compute_total_return_12m(val_12m=5.0, dividend_yield=None) == 5.0


class TestSharpeRatio:
    def test_basic_positive_sharpe(self):
        result = compute_sharpe_ratio(min_52w=80.0, max_52w=120.0, annual_return=20.0, selic_rate=10.0)
        assert result is not None
        assert result > 0  # 20% return vs 10% risk-free → positive

    def test_negative_sharpe(self):
        result = compute_sharpe_ratio(min_52w=80.0, max_52w=120.0, annual_return=5.0, selic_rate=10.0)
        assert result is not None
        assert result < 0  # 5% return vs 10% risk-free → negative

    def test_val_cagr_backward_compatibility(self):
        result = compute_sharpe_ratio(min_52w=80.0, max_52w=120.0, val_cagr=20.0, selic_rate=10.0)
        assert result is not None
        assert result > 0

    def test_none_min_returns_none(self):
        assert compute_sharpe_ratio(min_52w=None, max_52w=120.0, annual_return=20.0, selic_rate=10.0) is None

    def test_zero_min_returns_none(self):
        assert compute_sharpe_ratio(min_52w=0.0, max_52w=120.0, annual_return=20.0, selic_rate=10.0) is None

    def test_none_annual_return_returns_none(self):
        assert compute_sharpe_ratio(min_52w=80.0, max_52w=120.0, annual_return=None, selic_rate=10.0) is None


class TestRanking:
    def _make_stocks(self):
        return [
            {"ticker": "A", "peg": 0.5, "p_fcf": 10, "pe": 8, "eps": 5, "debt_ebit": 2, "roic": 20, "roe": 25, "net_margin": 15, "dividend_yield": 6},
            {"ticker": "B", "peg": 0.8, "p_fcf": 15, "pe": 12, "eps": 3, "debt_ebit": 4, "roic": 15, "roe": 18, "net_margin": 10, "dividend_yield": 4},
            {"ticker": "C", "peg": 0.3, "p_fcf": 8,  "pe": 6,  "eps": 7, "debt_ebit": 1, "roic": 25, "roe": 30, "net_margin": 20, "dividend_yield": 8},
        ]

    def test_stock_ranking_assigns_all_fields(self):
        data = self._make_stocks()
        result = calculate_ranking(data, 'stock')
        for item in result:
            assert 'rank_score' in item
            assert 'final_rank' in item

    def test_best_stock_gets_rank_1(self):
        data = self._make_stocks()
        result = calculate_ranking(data, 'stock')
        ranked = {item['ticker']: item['final_rank'] for item in result}
        # Stock C has best values across all indicators
        assert ranked['C'] == 1

    def test_fii_ranking_prioritizes_ffo_and_pvp(self):
        fiis = [
            {"ticker": "FII_EXPENSIVE", "ffo_yield": 5.0, "p_vpa": 1.3, "sharpe_ratio": 0.1, "dy_cagr": 2.0, "dividend_yield": 6.0},
            {"ticker": "FII_VALUE",     "ffo_yield": 11.0, "p_vpa": 0.85, "sharpe_ratio": 0.8, "dy_cagr": 8.0, "dividend_yield": 10.0},
        ]
        result = calculate_ranking(fiis, 'reit')
        ranked = {item['ticker']: item['final_rank'] for item in result}
        assert ranked["FII_VALUE"] == 1
        assert ranked["FII_EXPENSIVE"] == 2

    def test_ranking_handles_null_values(self):
        data = [
            {"ticker": "X", "peg": None, "p_fcf": None, "pe": None, "eps": None, "debt_ebit": None, "roic": None, "roe": None, "net_margin": None, "dividend_yield": None},
            {"ticker": "Y", "peg": 0.5, "p_fcf": 10, "pe": 8, "eps": 5, "debt_ebit": 2, "roic": 20, "roe": 25, "net_margin": 15, "dividend_yield": 6},
        ]
        result = calculate_ranking(data, 'stock')
        ranked = {item['ticker']: item['final_rank'] for item in result}
        assert ranked['Y'] == 1  # X gets penalized for all nulls
        assert ranked['X'] == 2

    def test_unknown_type_returns_unchanged(self):
        data = [{"ticker": "A"}]
        result = calculate_ranking(data, 'unknown')
        assert result == data


class TestEnrichFiiMetrics:
    def test_enrichment_adds_computed_fields(self):
        data = [
            {
                "ticker": "FII1", "price": 100.0, "dividend_yield": 8.0,
                "val_12m": 5.0, "min_52w": 80.0, "max_52w": 120.0,
                "p_vpa": 0.9, "ffo_yield": 7.5, "dy_cagr": 5.0, "liquidez": 2_000_000.0
            },
            {
                "ticker": "FII2", "price": 50.0, "dividend_yield": 10.0,
                "val_12m": -2.0, "min_52w": 40.0, "max_52w": 60.0,
                "p_vpa": 1.1, "ffo_yield": 9.0, "dy_cagr": 8.0, "liquidez": 1_500_000.0
            },
        ]
        result = enrich_fii_metrics(data, ntnb_rate=6.0, spread=4.0, selic_rate=10.5)
        for item in result:
            assert 'ceiling_price' in item
            assert 'total_return_12m' in item
            assert 'sharpe_ratio' in item
            assert 'final_rank' in item
            assert item['ceiling_price'] is not None
            assert item['total_return_12m'] is not None
            assert item['sharpe_ratio'] is not None
            assert item['final_rank'] is not None

    def test_illiquid_fii_is_excluded_from_ranking(self):
        data = [
            {
                "ticker": "LIQUID", "price": 100.0, "dividend_yield": 9.0,
                "val_12m": 6.0, "min_52w": 90.0, "max_52w": 110.0,
                "p_vpa": 0.95, "ffo_yield": 8.5, "dy_cagr": 6.0, "liquidez": 1_000_000.0
            },
            {
                "ticker": "ILLIQUID", "price": 80.0, "dividend_yield": 12.0,
                "val_12m": 20.0, "min_52w": 70.0, "max_52w": 90.0,
                "p_vpa": 0.80, "ffo_yield": 11.0, "dy_cagr": 10.0, "liquidez": 50_000.0 # < 500k threshold
            },
        ]
        result = enrich_fii_metrics(data, ntnb_rate=6.0, spread=4.0, selic_rate=10.5)
        by_ticker = {item['ticker']: item for item in result}
        assert by_ticker["LIQUID"]["final_rank"] == 1
        assert by_ticker["ILLIQUID"]["final_rank"] is None
        assert by_ticker["ILLIQUID"]["rank_score"] is None


class TestApplyMagicFormula:
    def test_basic_magic_formula_ranking(self):
        # 4 tickers:
        # A: ebit_ev = 12.0, roc_gb = 40.0 -> rank_ey = 1, rank_roc = 2 -> score = 3
        # B: ebit_ev = 8.0,  roc_gb = 50.0 -> rank_ey = 3, rank_roc = 1 -> score = 4
        # C: ebit_ev = 10.0, roc_gb = 30.0 -> rank_ey = 2, rank_roc = 3 -> score = 5
        # D: ebit_ev = 5.0,  roc_gb = 20.0 -> rank_ey = 4, rank_roc = 4 -> score = 8
        stocks = [
            {"ticker": "D", "ebit_ev": 5.0, "roc_gb": 20.0},
            {"ticker": "A", "ebit_ev": 12.0, "roc_gb": 40.0},
            {"ticker": "C", "ebit_ev": 10.0, "roc_gb": 30.0},
            {"ticker": "B", "ebit_ev": 8.0, "roc_gb": 50.0},
        ]
        res = apply_magic_formula(stocks)
        by_ticker = {item["ticker"]: item for item in res}

        assert by_ticker["A"]["magic_rank_ey"] == 1
        assert by_ticker["A"]["magic_rank_roc"] == 2
        assert by_ticker["A"]["magic_score"] == 3
        assert by_ticker["A"]["magic_rank"] == 1
        assert by_ticker["A"]["magic_pct_ey"] == 100.0
        assert by_ticker["A"]["magic_pct_roc"] == 66.7
        assert by_ticker["A"]["magic_pct_score"] == 83.3

        assert by_ticker["B"]["magic_rank_ey"] == 3
        assert by_ticker["B"]["magic_rank_roc"] == 1
        assert by_ticker["B"]["magic_score"] == 4
        assert by_ticker["B"]["magic_rank"] == 2
        assert by_ticker["B"]["magic_pct_ey"] == 33.3
        assert by_ticker["B"]["magic_pct_roc"] == 100.0
        assert by_ticker["B"]["magic_pct_score"] == 66.7

        assert by_ticker["C"]["magic_rank_ey"] == 2
        assert by_ticker["C"]["magic_rank_roc"] == 3
        assert by_ticker["C"]["magic_score"] == 5
        assert by_ticker["C"]["magic_rank"] == 3
        assert by_ticker["C"]["magic_pct_ey"] == 66.7
        assert by_ticker["C"]["magic_pct_roc"] == 33.3
        assert by_ticker["C"]["magic_pct_score"] == 50.0

        assert by_ticker["D"]["magic_rank_ey"] == 4
        assert by_ticker["D"]["magic_rank_roc"] == 4
        assert by_ticker["D"]["magic_score"] == 8
        assert by_ticker["D"]["magic_rank"] == 4
        assert by_ticker["D"]["magic_pct_ey"] == 0.0
        assert by_ticker["D"]["magic_pct_roc"] == 0.0
        assert by_ticker["D"]["magic_pct_score"] == 0.0

    def test_ineligible_financials_and_negative_values(self):
        stocks = [
            {"ticker": "NORMAL", "ebit_ev": 10.0, "roc_gb": 25.0},
            {"ticker": "BANK", "ebit_ev": 12.0, "roc_gb": None},       # Financials: missing ROC
            {"ticker": "LOSS", "ebit_ev": -2.0, "roc_gb": -5.0},       # Loss-maker: negative values
            {"ticker": "NO_EV", "ebit_ev": None, "roc_gb": 30.0},      # Missing EV
        ]
        res = apply_magic_formula(stocks)
        by_ticker = {item["ticker"]: item for item in res}

        assert by_ticker["NORMAL"]["magic_rank"] == 1
        assert by_ticker["NORMAL"]["magic_pct_score"] == 100.0  # Single eligible stock
        assert by_ticker["BANK"]["magic_rank"] is None
        assert by_ticker["BANK"]["magic_score"] is None
        assert by_ticker["BANK"]["magic_pct_score"] is None
        assert by_ticker["LOSS"]["magic_rank"] is None
        assert by_ticker["LOSS"]["magic_pct_score"] is None
        assert by_ticker["NO_EV"]["magic_rank"] is None
        assert by_ticker["NO_EV"]["magic_pct_score"] is None

    def test_single_eligible_stock(self):
        stocks = [{"ticker": "SOLO", "ebit_ev": 15.0, "roc_gb": 30.0}]
        res = apply_magic_formula(stocks)
        assert res[0]["magic_rank"] == 1
        assert res[0]["magic_pct_ey"] == 100.0
        assert res[0]["magic_pct_roc"] == 100.0
        assert res[0]["magic_pct_score"] == 100.0

    def test_financial_institutions_use_ep_and_roe_in_magic_formula(self):
        banks = [
            {"ticker": "ITUB4", "industry": "Banks - Diversified", "pe": 6.0, "roe": 22.0},  # ey = 100/6 = 16.67
            {"ticker": "BBDC4", "sector": "Financial Services", "earnings_yield": 12.0, "roe": 15.0},
        ]
        res = apply_magic_formula(banks)
        by_ticker = {item["ticker"]: item for item in res}

        assert by_ticker["ITUB4"]["magic_variant"] == "financial"
        assert by_ticker["ITUB4"]["magic_rank"] == 1
        assert by_ticker["ITUB4"]["magic_pct_score"] == 100.0

        assert by_ticker["BBDC4"]["magic_variant"] == "financial"
        assert by_ticker["BBDC4"]["magic_rank"] == 2
        assert by_ticker["BBDC4"]["magic_pct_score"] == 0.0

    def test_mixed_classic_and_financial_unified_ranking(self):
        stocks = [
            # Classic
            {"ticker": "IND_A", "ebit_ev": 15.0, "roc_gb": 40.0},  # Top classic (pct: 100, 100 -> 100)
            {"ticker": "IND_B", "ebit_ev": 8.0, "roc_gb": 20.0},   # Bottom classic (pct: 0, 0 -> 0)
            # Financials
            {"ticker": "ITUB4", "industry": "Banks", "earnings_yield": 18.0, "roe": 22.0}, # Top bank (pct: 100, 100 -> 100)
            {"ticker": "BBDC4", "industry": "Banks", "earnings_yield": 10.0, "roe": 14.0}, # Bottom bank (pct: 0, 0 -> 0)
            # Ineligible
            {"ticker": "BAD_BANK", "industry": "Banks", "earnings_yield": None, "roe": 10.0},
        ]
        res = apply_magic_formula(stocks)
        by_ticker = {item["ticker"]: item for item in res}

        # Check variants
        assert by_ticker["IND_A"]["magic_variant"] == "classic"
        assert by_ticker["IND_B"]["magic_variant"] == "classic"
        assert by_ticker["ITUB4"]["magic_variant"] == "financial"
        assert by_ticker["BBDC4"]["magic_variant"] == "financial"
        assert by_ticker["BAD_BANK"]["magic_variant"] is None
        assert by_ticker["BAD_BANK"]["magic_rank"] is None

        # Ranks must be 1..4 without gaps or duplicates
        ranks = sorted([by_ticker[t]["magic_rank"] for t in ["IND_A", "IND_B", "ITUB4", "BBDC4"]])
        assert ranks == [1, 2, 3, 4]

    def test_tie_breaking_by_earnings_yield(self):
        # Tie in magic_score (score = 3):
        # T1: EY rank 1 (15%), ROC rank 2 (20%) -> score 3
        # T2: EY rank 2 (10%), ROC rank 1 (30%) -> score 3
        # Tie-breaker prioritizes higher ebit_ev (T1 should get rank 1, T2 rank 2)
        stocks = [
            {"ticker": "T2", "ebit_ev": 10.0, "roc_gb": 30.0},
            {"ticker": "T1", "ebit_ev": 15.0, "roc_gb": 20.0},
        ]
        res = apply_magic_formula(stocks)
        by_ticker = {item["ticker"]: item for item in res}
        assert by_ticker["T1"]["magic_score"] == 3
        assert by_ticker["T2"]["magic_score"] == 3
        assert by_ticker["T1"]["magic_rank"] == 1
        assert by_ticker["T2"]["magic_rank"] == 2
        assert by_ticker["T1"]["magic_pct_score"] == 50.0
        assert by_ticker["T2"]["magic_pct_score"] == 50.0



class TestComputeEpsCagr:
    def test_normal_3_year_cagr(self):
        # 3-year growth from 1.0 to 1.728 (20% annualized: 1.0 * 1.2^3 = 1.728)
        # 4 points: [year0, year1, year2, year3]
        eps_series = [1.0, 1.2, 1.44, 1.728]
        cagr = compute_eps_cagr(eps_series, min_years=2)
        assert cagr is not None
        assert pytest.approx(cagr, 0.01) == 20.0

    def test_2_year_cagr(self):
        # 3 points: [year0, year1, year2] -> 2 years elapsed
        # 1.0 to 1.21 (10% annualized)
        eps_series = [1.0, 1.1, 1.21]
        cagr = compute_eps_cagr(eps_series, min_years=2)
        assert cagr is not None
        assert pytest.approx(cagr, 0.01) == 10.0

    def test_insufficient_points_returns_none(self):
        assert compute_eps_cagr([1.0], min_years=2) is None
        assert compute_eps_cagr([], min_years=2) is None

    def test_negative_or_zero_endpoints_return_none(self):
        # Negative start
        assert compute_eps_cagr([-1.0, 0.5, 1.0, 1.5], min_years=2) is None
        # Zero start
        assert compute_eps_cagr([0.0, 0.5, 1.0, 1.5], min_years=2) is None
        # Negative end
        assert compute_eps_cagr([1.0, 1.5, 2.0, -0.5], min_years=2) is None

    def test_sign_change_returns_none(self):
        # Dip into negative during the window
        assert compute_eps_cagr([1.0, -0.2, 1.5, 2.0], min_years=2) is None

    def test_negative_cagr(self):
        # eps drops from 2.0 to 1.0 over 2 years (3 points)
        # cagr = (1.0 / 2.0)^(1/2) - 1 = sqrt(0.5) - 1 = -29.29%
        eps_series = [2.0, 1.5, 1.0]
        cagr = compute_eps_cagr(eps_series, min_years=2)
        assert cagr is not None
        assert cagr < 0
        assert pytest.approx(cagr, 0.01) == -29.29


class TestComputePeg:
    def test_normal_peg(self):
        peg, reason = compute_peg(pe=15.0, growth_pct=15.0)
        assert peg == pytest.approx(1.0)
        assert reason is None

    def test_negative_or_missing_pe(self):
        peg, reason = compute_peg(pe=-10.0, growth_pct=15.0)
        assert peg is None
        assert reason == 'negative_or_missing_pe'

        peg, reason = compute_peg(pe=0.0, growth_pct=15.0)
        assert peg is None
        assert reason == 'negative_or_missing_pe'

        peg, reason = compute_peg(pe=None, growth_pct=15.0)
        assert peg is None
        assert reason == 'negative_or_missing_pe'

    def test_non_positive_growth(self):
        peg, reason = compute_peg(pe=15.0, growth_pct=-5.0)
        assert peg is None
        assert reason == 'non_positive_growth'

        peg, reason = compute_peg(pe=15.0, growth_pct=0.0)
        assert peg is None
        assert reason == 'non_positive_growth'

    def test_growth_near_zero(self):
        peg, reason = compute_peg(pe=15.0, growth_pct=0.3)
        assert peg is None
        assert reason == 'growth_near_zero'

    def test_cap_at_50(self):
        # pe=60, growth=1% -> raw 60 -> capped at 50.0
        peg, reason = compute_peg(pe=60.0, growth_pct=1.0)
        assert peg == 50.0
        assert reason is None


class TestRankingNeutralPeg:
    def test_neutral_peg_does_not_penalize_with_n_plus_one(self):
        # 3 stocks:
        # S1 has peg=0.5 (rank 1)
        # S2 has peg=1.5 (rank 2)
        # S3 has peg=None (neutral: gets midpoint (2+1)/2 = 1.5)
        # Leaving other indicators None isolates the test: all 3 get identical penalties for other indicators.
        stocks = [
            {"ticker": "S1", "peg": 0.5},
            {"ticker": "S2", "peg": 1.5},
            {"ticker": "S3", "peg": None},
        ]
        result = calculate_ranking(stocks, 'stock')
        by_ticker = {item['ticker']: item for item in result}

        # For the 8 other indicators (all missing), each stock gets penalty (0 + 1) * 1.0 = 1.0 -> 8.0 pts.
        # For PEG:
        # S1: position 1 * 1.0 = 1.0 -> total 9.0
        # S3: midpoint (2 + 1) / 2 * 1.0 = 1.5 -> total 9.5
        # S2: position 2 * 1.0 = 2.0 -> total 10.0
        assert by_ticker['S1']['rank_score'] < by_ticker['S3']['rank_score']
        assert by_ticker['S3']['rank_score'] < by_ticker['S2']['rank_score']
        assert by_ticker['S1']['final_rank'] == 1
        assert by_ticker['S3']['final_rank'] == 2
        assert by_ticker['S2']['final_rank'] == 3


class TestEnhancedRanking:
    def test_indicator_weights_sum_to_one(self):
        stock_sum = sum(ind["weight"] for ind in STOCK_RANKING_INDICATORS)
        fii_sum = sum(ind["weight"] for ind in FII_RANKING_INDICATORS)
        us_reit_sum = sum(ind["weight"] for ind in US_REIT_RANKING_INDICATORS)
        assert stock_sum == pytest.approx(1.0)
        assert fii_sum == pytest.approx(1.0)
        assert us_reit_sum == pytest.approx(1.0)

    def test_debt_ebit_net_cash_ranks_better_than_high_debt(self):
        # S_CASH has net cash (debt_ebit = -2.0)
        # S_LOW has low debt (debt_ebit = 0.5)
        # S_HIGH has high debt (debt_ebit = 4.0)
        stocks = [
            {"ticker": "S_HIGH", "debt_ebit": 4.0, "pe": 10.0},
            {"ticker": "S_CASH", "debt_ebit": -2.0, "pe": 10.0},
            {"ticker": "S_LOW", "debt_ebit": 0.5, "pe": 10.0},
        ]
        result = calculate_ranking(stocks, 'stock')
        by_ticker = {item['ticker']: item for item in result}
        assert by_ticker["S_CASH"]["final_rank"] == 1
        assert by_ticker["S_LOW"]["final_rank"] == 2
        assert by_ticker["S_HIGH"]["final_rank"] == 3

    def test_financial_institutions_neutral_for_debt_and_fcf(self):
        # Bank B has no debt_ebit and no p_fcf because it is a bank
        # Company NonFin has no debt_ebit and no p_fcf because it is missing data
        # Both have identical pe = 8.0
        stocks = [
            {"ticker": "ITUB4.SA", "sector": "Financial Services", "pe": 8.0, "debt_ebit": None, "p_fcf": None},
            {"ticker": "INDUS", "sector": "Technology", "pe": 8.0, "debt_ebit": None, "p_fcf": None},
        ]
        result = calculate_ranking(stocks, 'stock')
        by_ticker = {item['ticker']: item for item in result}
        # ITUB4 should get neutral scores for debt_ebit and p_fcf, while INDUS gets penalties
        assert by_ticker["ITUB4.SA"]["rank_score"] < by_ticker["INDUS"]["rank_score"]
        assert by_ticker["ITUB4.SA"]["final_rank"] == 1
        assert by_ticker["INDUS"]["final_rank"] == 2

    def test_eps_not_in_ranking_and_ebit_ev_influences_ranking(self):
        # Two stocks with identical fundamentals except EPS: rank should NOT change based on EPS
        stocks_eps = [
            {"ticker": "HIGH_EPS", "eps": 1000.0, "pe": 10.0, "ebit_ev": 10.0},
            {"ticker": "LOW_EPS", "eps": 0.05, "pe": 10.0, "ebit_ev": 10.0},
        ]
        result_eps = calculate_ranking(stocks_eps, 'stock')
        by_eps = {item['ticker']: item for item in result_eps}
        assert by_eps["HIGH_EPS"]["rank_score"] == by_eps["LOW_EPS"]["rank_score"]

        # But differing ebit_ev DOES influence the rank (higher EBIT/EV is better)
        stocks_ey = [
            {"ticker": "HIGH_EY", "pe": 10.0, "ebit_ev": 20.0},
            {"ticker": "LOW_EY", "pe": 10.0, "ebit_ev": 5.0},
        ]
        result_ey = calculate_ranking(stocks_ey, 'stock')
        by_ey = {item['ticker']: item for item in result_ey}
        assert by_ey["HIGH_EY"]["final_rank"] == 1
        assert by_ey["LOW_EY"]["final_rank"] == 2

    def test_fii_vacancy_influences_ranking_and_neutral_when_missing(self):
        # FII_LOW_VAC (0% vacancy) should beat FII_HIGH_VAC (25% vacancy)
        # FII_PAPER (None vacancy) should get neutral score, beating HIGH_VAC
        fiis = [
            {"ticker": "FII_HIGH_VAC", "ffo_yield": 8.0, "vacancia": 25.0},
            {"ticker": "FII_LOW_VAC", "ffo_yield": 8.0, "vacancia": 0.0},
            {"ticker": "FII_PAPER", "ffo_yield": 8.0, "vacancia": None},
        ]
        result = calculate_ranking(fiis, 'reit')
        by_ticker = {item['ticker']: item for item in result}
        assert by_ticker["FII_LOW_VAC"]["final_rank"] == 1
        assert by_ticker["FII_PAPER"]["final_rank"] == 2
        assert by_ticker["FII_HIGH_VAC"]["final_rank"] == 3

    def test_us_reit_ranking(self):
        reits = [
            {"ticker": "REIT_VALUE", "p_vpa": 0.9, "p_a": 0.6, "dividend_yield": 7.0},
            {"ticker": "REIT_EXPENSIVE", "p_vpa": 3.0, "p_a": 2.0, "dividend_yield": 2.5},
        ]
        result = calculate_ranking(reits, 'us_reit')
        by_ticker = {item['ticker']: item for item in result}
        assert by_ticker["REIT_VALUE"]["final_rank"] == 1
        assert by_ticker["REIT_EXPENSIVE"]["final_rank"] == 2

    def test_ranking_contract_and_column_coverage(self):
        """
        Architecture contract test:
        Ensures that every metric indicator in the ranking is a known attribute of StockMetrics,
        has a strictly positive weight, a valid boolean direction ('asc'), and an executable filter.
        """
        from app.domain.models import StockMetrics
        valid_fields = set(StockMetrics.__dataclass_fields__.keys())

        for name, indicators in [
            ("STOCK", STOCK_RANKING_INDICATORS),
            ("FII", FII_RANKING_INDICATORS),
            ("US_REIT", US_REIT_RANKING_INDICATORS),
        ]:
            assert sum(ind["weight"] for ind in indicators) == pytest.approx(1.0)
            for ind in indicators:
                assert ind["key"] in valid_fields, f"Indicator {ind['key']} in {name} is not on StockMetrics"
                assert ind["weight"] > 0
                assert isinstance(ind["asc"], bool)
                assert callable(ind["filter"])






class TestAltmanZScore:
    def test_standard_altman_z(self):
        # X1=0.2, X2=0.3, X3=0.15, X4=2.0, X5=1.0 -> 0.24 + 0.42 + 0.495 + 1.2 + 1.0 = 3.355 -> 3.36
        z = compute_altman_z(
            working_capital=200,
            retained_earnings=300,
            ebit=150,
            market_cap=1000,
            total_liabilities=500,
            revenue=1000,
            total_assets=1000,
        )
        assert z == 3.35

    def test_missing_or_zero_assets_returns_none(self):
        assert compute_altman_z(100, 100, 50, 500, 200, 300, 0) is None
        assert compute_altman_z(None, 100, 50, 500, 200, 300, 1000) is None
