"""
Unit tests for Track B (Finance Core):
  - Real B3 index portfolio JSON parser
  - CAPM / Blume beta / WACC
  - Two-Stage FCFF DCF (EV -> Equity net debt, WACC-g guardrail, TV warning, 2D sensitivity)
  - Justified P/B for banks
  - Gordon DDM for FIIs / REITs
  - Graham Number & Bazin Ceiling cross-checks
  - GET /api/valuation/{ticker} endpoint
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.domain.valuation_engine import (
    compute_bazin_price,
    compute_blume_beta,
    compute_cost_of_equity,
    compute_dcf_valuation,
    compute_ddm_valuation,
    compute_graham_number,
    compute_justified_pb_valuation,
    compute_wacc,
)
from app.main import app
from app.services.index_service import parse_b3_portfolio_results


class TestB3IndexParser:
    def test_parses_br_weights_and_deduplicates(self):
        raw = [
            {"cod": "VALE3", "part": "12,345"},
            {"cod": "ITUB4", "part": "8,100"},
            {"cod": "VALE3", "part": "12,345"},
            {"cod": "", "part": "1,000"},
        ]
        parsed = parse_b3_portfolio_results(raw)
        assert parsed == [("VALE3.SA", 12.345), ("ITUB4.SA", 8.1)]


class TestCapmAndCrossChecks:
    def test_blume_beta_and_capm(self):
        assert compute_blume_beta(1.0) == 1.0
        assert compute_blume_beta(1.5) == 1.335
        assert compute_blume_beta(None) == 1.0
        ke = compute_cost_of_equity(rf=0.045, beta=1.0, erp=0.055)
        assert ke == 0.10

    def test_wacc_weights_equity_and_after_tax_debt(self):
        # E=800, D=200, Ke=12%, Kd=8%, tax=25% -> 0.8*0.12 + 0.2*0.08*0.75 = 0.096 + 0.012 = 0.108
        assert compute_wacc(ke=0.12, kd=0.08, tax_rate=0.25, market_cap=800, total_debt=200) == 0.108

    def test_graham_and_bazin(self):
        # sqrt(22.5 * 4 * 10) = sqrt(900) = 30.0
        assert compute_graham_number(eps=4.0, bvps=10.0) == 30.0
        assert compute_graham_number(eps=-2.0, bvps=10.0) is None
        assert compute_bazin_price(dps=1.20) == 20.0


class TestRealValuationModels:
    def test_dcf_subtracts_net_debt_and_builds_sensitivity(self):
        no_debt = compute_dcf_valuation(
            ticker="TEST",
            current_price=20.0,
            base_fcf=100.0,
            shares_outstanding=100.0,
            net_debt=0.0,
            wacc=0.10,
            growth_rate=0.08,
            terminal_growth=0.03,
        )
        with_debt = compute_dcf_valuation(
            ticker="TEST",
            current_price=20.0,
            base_fcf=100.0,
            shares_outstanding=100.0,
            net_debt=500.0,  # $5/share net debt
            wacc=0.10,
            growth_rate=0.08,
            terminal_growth=0.03,
        )
        assert no_debt["fair_value_base"] - with_debt["fair_value_base"] == pytest.approx(5.0, abs=0.05)
        assert no_debt["fair_value_bear"] < no_debt["fair_value_base"] < no_debt["fair_value_bull"]
        assert len(no_debt["sensitivity"]["rows"]) == 5
        assert len(no_debt["sensitivity"]["col_headers"]) == 5

    def test_dcf_guardrail_rejects_narrow_wacc_minus_g(self):
        with pytest.raises(ValueError, match="at least 1.0pp"):
            compute_dcf_valuation(
                ticker="TEST",
                current_price=10.0,
                base_fcf=100.0,
                shares_outstanding=100.0,
                net_debt=0.0,
                wacc=0.04,
                growth_rate=0.05,
                terminal_growth=0.035,
            )

    def test_justified_pb_for_banks(self):
        # ROE=20%, Ke=14%, g=4% -> P/B* = 16/10 = 1.6x; BVPS=20 -> FV = 32.0
        res = compute_justified_pb_valuation(
            ticker="ITUB4.SA",
            current_price=30.0,
            bvps=20.0,
            roe=0.20,
            ke=0.14,
            terminal_growth=0.04,
        )
        assert res["model"] == "justified_pb"
        assert res["fair_value_base"] == 32.0
        assert res["assumptions"]["justified_pb"] == 1.6

    def test_ddm_for_fiis_uses_actual_dps(self):
        # DPS=12.0, g=2%, r=10% -> 12 * 1.02 / 0.08 = 153.0
        res = compute_ddm_valuation(
            ticker="HGLG11.SA",
            current_price=150.0,
            annual_dps=12.0,
            discount_rate=0.10,
            dividend_growth=0.02,
        )
        assert res["model"] == "ddm"
        assert res["fair_value_base"] == 153.0
        assert res["margin_of_safety_pct"] == 2.0


@patch("app.api.routes.evaluate_ticker")
def test_valuation_endpoint_forwards_overrides(mock_eval):
    mock_eval.return_value = {
        "ticker": "WEGE3.SA",
        "model": "dcf",
        "fair_value_base": 52.4,
        "current_price": 45.0,
        "margin_of_safety_pct": 16.44,
    }
    client = TestClient(app)
    resp = client.get("/api/valuation/WEGE3.SA?model=dcf&wacc=12.5&growth=10.0&terminal_g=4.5")
    assert resp.status_code == 200
    mock_eval.assert_called_once_with(
        ticker="WEGE3.SA",
        model="dcf",
        wacc_override=12.5,
        growth_override=10.0,
        terminal_g_override=4.5,
    )
    assert resp.json()["fair_value_base"] == 52.4
