"""
Pure Intrinsic Valuation Engine.

All functions in this module are pure and deterministic (fixed RNG seed for
Monte Carlo), with zero network or database access:
  - CAPM Cost of Equity (with Blume-adjusted beta) & WACC
  - Two-Stage FCFF DCF with EV -> Equity net-debt conversion, guardrails,
    vectorized Monte Carlo (growth + WACC), and 2D WACC x g sensitivity table
  - Justified P/B (Residual Income) for Banks & Insurers
  - Gordon Growth DDM for FIIs & REITs (using actual trailing DPS)
  - Graham Number & Bazin Ceiling Price cross-checks
"""
import math
from typing import Any, Dict, List, Optional

import numpy as np


# --- CAPM & WACC ---

def compute_blume_beta(raw_beta: Optional[float]) -> float:
    """Blume-adjusted beta = 0.67 * raw_beta + 0.33, clamped to [0.4, 2.5]."""
    if raw_beta is None or not math.isfinite(raw_beta) or raw_beta <= 0:
        return 1.0
    blume = 0.67 * float(raw_beta) + 0.33
    return round(max(0.4, min(blume, 2.5)), 3)


def compute_cost_of_equity(
    rf: float,
    beta: Optional[float],
    erp: float = 0.055,
    crp: float = 0.0,
) -> float:
    """CAPM Cost of Equity (decimal): Ke = Rf + beta_blume * ERP + CRP."""
    adj_beta = compute_blume_beta(beta)
    return round(rf + adj_beta * erp + crp, 4)


def compute_wacc(
    ke: float,
    kd: Optional[float],
    tax_rate: float,
    market_cap: Optional[float],
    total_debt: Optional[float],
) -> float:
    """
    Weighted Average Cost of Capital (decimal).
    Falls back to Ke when debt or market cap is missing/zero.
    """
    e = float(market_cap or 0.0)
    d = max(0.0, float(total_debt or 0.0))
    if e <= 0 or d <= 0:
        return round(max(0.06, min(ke, 0.25)), 4)

    eff_kd = kd if (kd is not None and 0.02 <= kd <= 0.30) else max(ke - 0.02, 0.04)
    eff_tax = tax_rate if (0.0 <= tax_rate <= 0.60) else 0.25
    total_cap = e + d
    wacc = (e / total_cap) * ke + (d / total_cap) * eff_kd * (1.0 - eff_tax)
    return round(max(0.06, min(wacc, 0.25)), 4)


# --- Cross-checks ---

def compute_graham_number(eps: Optional[float], bvps: Optional[float]) -> Optional[float]:
    """Benjamin Graham Number = sqrt(22.5 * EPS * BVPS). Returns None if <= 0."""
    if eps is None or bvps is None or eps <= 0 or bvps <= 0:
        return None
    return round(math.sqrt(22.5 * float(eps) * float(bvps)), 2)


def compute_bazin_price(dps: Optional[float], min_yield: float = 0.06) -> Optional[float]:
    """Décio Bazin Ceiling Price = Trailing Annual DPS / 6%."""
    if dps is None or dps <= 0 or min_yield <= 0:
        return None
    return round(float(dps) / min_yield, 2)


def _margin_of_safety(intrinsic_value: float, current_price: float) -> float:
    """Upside / Margin of Safety (%) relative to current market price."""
    if current_price <= 0:
        return 0.0
    return round(((intrinsic_value - current_price) / current_price) * 100.0, 2)


# --- Two-Stage FCFF DCF ---

def _dcf_per_share_deterministic(
    base_fcf: float,
    growth_rate: float,
    terminal_growth: float,
    wacc: float,
    net_debt: float,
    minority_interest: float,
    shares_outstanding: float,
    years: int = 5,
) -> Dict[str, float]:
    """Single deterministic two-stage FCFF DCF with linear growth fade and EV -> Equity."""
    if wacc - terminal_growth < 0.01 or shares_outstanding <= 0:
        raise ValueError("WACC must exceed terminal growth by at least 1.0pp and shares must be > 0.")

    pv_fcfs = 0.0
    fcf = base_fcf
    for yr in range(1, years + 1):
        # Linearly fade explicit growth toward terminal growth by year `years`
        g_yr = growth_rate + (terminal_growth - growth_rate) * ((yr - 1) / max(years - 1, 1))
        fcf = fcf * (1.0 + g_yr)
        pv_fcfs += fcf / ((1.0 + wacc) ** yr)

    terminal_val = (fcf * (1.0 + terminal_growth)) / (wacc - terminal_growth)
    pv_tv = terminal_val / ((1.0 + wacc) ** years)
    enterprise_value = pv_fcfs + pv_tv
    equity_value = enterprise_value - net_debt - minority_interest
    per_share = max(0.0, equity_value / shares_outstanding)
    tv_share = (pv_tv / enterprise_value) if enterprise_value > 0 else 0.0
    return {
        "enterprise_value": enterprise_value,
        "equity_value": equity_value,
        "per_share": per_share,
        "tv_share": tv_share,
    }


def compute_reverse_dcf_growth(
    current_price: float,
    base_fcf: float,
    terminal_growth: float,
    wacc: float,
    net_debt: float,
    minority_interest: float,
    shares_outstanding: float,
    years: int = 5,
) -> Optional[float]:
    """
    Reverse DCF via binary search: returns the implied 5-year FCF CAGR (%)
    for which the deterministic DCF fair value equals `current_price`.
    """
    if current_price <= 0 or base_fcf <= 0 or shares_outstanding <= 0 or wacc - terminal_growth < 0.01:
        return None
    low, high = -0.30, 0.80
    val_low = _dcf_per_share_deterministic(
        base_fcf, low, terminal_growth, wacc, net_debt, minority_interest, shares_outstanding, years
    )["per_share"]
    val_high = _dcf_per_share_deterministic(
        base_fcf, high, terminal_growth, wacc, net_debt, minority_interest, shares_outstanding, years
    )["per_share"]
    if current_price < val_low or current_price > val_high:
        return None

    for _ in range(40):
        mid = (low + high) / 2.0
        pv = _dcf_per_share_deterministic(
            base_fcf, mid, terminal_growth, wacc, net_debt, minority_interest, shares_outstanding, years
        )["per_share"]
        if pv < current_price:
            low = mid
        else:
            high = mid
    return round(((low + high) / 2.0) * 100.0, 2)


def compute_dcf_valuation(
    ticker: str,
    current_price: float,
    base_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    wacc: float,
    growth_rate: float,
    terminal_growth: float,
    minority_interest: float = 0.0,
    years: int = 5,
    iterations: int = 2000,
    eps: Optional[float] = None,
    bvps: Optional[float] = None,
    dps: Optional[float] = None,
    currency: str = "BRL",
) -> Dict[str, Any]:
    """
    Two-stage FCFF DCF with EV -> Equity conversion, vectorized Monte Carlo
    (varying growth and WACC), guardrails, and a 2D WACC x terminal_g table.
    """
    if base_fcf <= 0:
        raise ValueError(f"Non-positive normalized FCF ({base_fcf:.2f}); DCF is not applicable.")
    if wacc - terminal_growth < 0.01:
        raise ValueError(
            f"Spread (WACC {wacc*100:.1f}% - g {terminal_growth*100:.1f}%) must be at least 1.0pp."
        )
    if shares_outstanding <= 0:
        raise ValueError("Shares outstanding must be positive.")

    det = _dcf_per_share_deterministic(
        base_fcf=base_fcf,
        growth_rate=growth_rate,
        terminal_growth=terminal_growth,
        wacc=wacc,
        net_debt=net_debt,
        minority_interest=minority_interest,
        shares_outstanding=shares_outstanding,
        years=years,
    )

    warnings: List[str] = []
    if det["tv_share"] > 0.75:
        warnings.append(
            f"Terminal value represents {det['tv_share']*100:.1f}% of Enterprise Value (>75% threshold)."
        )
    if det["equity_value"] <= 0:
        warnings.append("Net debt exceeds discounted Enterprise Value (implied equity value <= 0).")

    # Vectorized Monte Carlo (deterministic seed for reproducibility)
    rng = np.random.default_rng(42)
    g_draws = rng.normal(growth_rate, max(abs(growth_rate) * 0.25, 0.015), iterations)
    w_draws = rng.normal(wacc, 0.01, iterations)
    w_draws = np.maximum(w_draws, terminal_growth + 0.015)

    fcf_arr = np.full(iterations, float(base_fcf))
    pv_fcfs = np.zeros(iterations)
    for yr in range(1, years + 1):
        fade = (yr - 1) / max(years - 1, 1)
        g_yr = g_draws + (terminal_growth - g_draws) * fade
        fcf_arr = fcf_arr * (1.0 + g_yr)
        pv_fcfs += fcf_arr / ((1.0 + w_draws) ** yr)

    tv_arr = (fcf_arr * (1.0 + terminal_growth)) / (w_draws - terminal_growth)
    pv_tv = tv_arr / ((1.0 + w_draws) ** years)
    eq_arr = np.maximum(0.0, (pv_fcfs + pv_tv) - net_debt - minority_interest)
    ps_arr = eq_arr / shares_outstanding

    bear_val = round(float(np.percentile(ps_arr, 20)), 2)
    base_val = round(det["per_share"], 2)
    bull_val = round(float(np.percentile(ps_arr, 80)), 2)

    # 2D Sensitivity Table: WACC rows x terminal_g columns
    wacc_steps = [round(wacc + d, 4) for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
    g_steps = [round(max(0.005, terminal_growth + d), 4) for d in (-0.01, -0.005, 0.0, 0.005, 0.01)]
    sens_rows = []
    for w_val in wacc_steps:
        cells = []
        for g_val in g_steps:
            if w_val - g_val < 0.01:
                cells.append(None)
            else:
                cell_det = _dcf_per_share_deterministic(
                    base_fcf, growth_rate, g_val, w_val, net_debt, minority_interest, shares_outstanding, years
                )
                cells.append(round(cell_det["per_share"], 2))
        sens_rows.append({"label": f"{w_val*100:.1f}%", "values": cells})

    implied_growth = compute_reverse_dcf_growth(
        current_price=current_price,
        base_fcf=base_fcf,
        terminal_growth=terminal_growth,
        wacc=wacc,
        net_debt=net_debt,
        minority_interest=minority_interest,
        shares_outstanding=shares_outstanding,
        years=years,
    )

    return {
        "ticker": ticker,
        "model": "dcf",
        "model_label": "Two-Stage FCFF DCF",
        "currency": currency,
        "current_price": round(current_price, 2),
        "fair_value_bear": bear_val,
        "fair_value_base": base_val,
        "fair_value_bull": bull_val,
        "margin_of_safety_pct": _margin_of_safety(base_val, current_price),
        "implied_growth_pct": implied_growth,
        "tv_share_pct": round(det["tv_share"] * 100.0, 1),
        "warnings": warnings,
        "assumptions": {
            "wacc_pct": round(wacc * 100.0, 2),
            "growth_pct": round(growth_rate * 100.0, 2),
            "terminal_g_pct": round(terminal_growth * 100.0, 2),
            "base_fcf": round(base_fcf, 2),
            "net_debt": round(net_debt, 2),
            "shares_outstanding": round(shares_outstanding, 0),
        },
        "cross_checks": {
            "graham_number": compute_graham_number(eps, bvps),
            "bazin_price": compute_bazin_price(dps),
        },
        "sensitivity": {
            "row_label": "WACC",
            "col_label": "Terminal g",
            "col_headers": [f"{g*100:.1f}%" for g in g_steps],
            "rows": sens_rows,
        },
    }


# --- Justified P/B (Residual Income) for Banks & Insurers ---

def compute_justified_pb_valuation(
    ticker: str,
    current_price: float,
    bvps: float,
    roe: float,
    ke: float,
    terminal_growth: float,
    eps: Optional[float] = None,
    dps: Optional[float] = None,
    currency: str = "BRL",
) -> Dict[str, Any]:
    """
    Justified Price-to-Book model for financial institutions:
        P/B* = (ROE - g) / (Ke - g)
        Fair Value = P/B* * BVPS
    """
    if bvps <= 0:
        raise ValueError("Book Value per Share must be positive for Justified P/B.")
    if ke - terminal_growth < 0.01:
        raise ValueError("Cost of equity (Ke) must exceed terminal growth by at least 1.0pp.")

    def _fv(r: float, k: float) -> Optional[float]:
        if k - terminal_growth < 0.01:
            return None
        pb = max(0.0, (r - terminal_growth) / (k - terminal_growth))
        return round(pb * bvps, 2)

    base_val = _fv(roe, ke) or 0.0
    bear_val = _fv(max(0.04, roe - 0.025), ke + 0.01) or 0.0
    bull_val = _fv(roe + 0.025, max(terminal_growth + 0.015, ke - 0.01)) or 0.0

    ke_steps = [round(ke + d, 4) for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
    roe_steps = [round(max(0.04, roe + d), 4) for d in (-0.04, -0.02, 0.0, 0.02, 0.04)]
    sens_rows = [
        {"label": f"{k*100:.1f}%", "values": [_fv(r, k) for r in roe_steps]}
        for k in ke_steps
    ]

    return {
        "ticker": ticker,
        "model": "justified_pb",
        "model_label": "Justified P/B (Banks / Financials)",
        "currency": currency,
        "current_price": round(current_price, 2),
        "fair_value_bear": bear_val,
        "fair_value_base": base_val,
        "fair_value_bull": bull_val,
        "margin_of_safety_pct": _margin_of_safety(base_val, current_price),
        "tv_share_pct": None,
        "warnings": [],
        "assumptions": {
            "wacc_pct": round(ke * 100.0, 2),
            "growth_pct": round(roe * 100.0, 2),
            "terminal_g_pct": round(terminal_growth * 100.0, 2),
            "bvps": round(bvps, 2),
            "justified_pb": round((roe - terminal_growth) / (ke - terminal_growth), 2),
        },
        "cross_checks": {
            "graham_number": compute_graham_number(eps, bvps),
            "bazin_price": compute_bazin_price(dps),
        },
        "sensitivity": {
            "row_label": "Cost of Equity (Ke)",
            "col_label": "ROE",
            "col_headers": [f"{r*100:.1f}%" for r in roe_steps],
            "rows": sens_rows,
        },
    }


# --- Gordon Growth DDM for FIIs & REITs ---

def compute_ddm_valuation(
    ticker: str,
    current_price: float,
    annual_dps: float,
    discount_rate: float,
    dividend_growth: float,
    bvps: Optional[float] = None,
    currency: str = "BRL",
) -> Dict[str, Any]:
    """
    Gordon Growth Dividend Discount Model for FIIs & REITs:
        Fair Value = DPS * (1 + g) / (r - g)
    """
    if annual_dps <= 0:
        raise ValueError("Annual dividend per share must be positive for DDM.")
    if discount_rate - dividend_growth < 0.01:
        raise ValueError("Discount rate must exceed dividend growth by at least 1.0pp.")

    def _fv(r: float, g: float) -> Optional[float]:
        if r - g < 0.01:
            return None
        return round((annual_dps * (1.0 + g)) / (r - g), 2)

    base_val = _fv(discount_rate, dividend_growth) or 0.0
    bear_val = _fv(discount_rate + 0.015, max(0.0, dividend_growth - 0.01)) or 0.0
    bull_val = _fv(max(dividend_growth + 0.015, discount_rate - 0.015), dividend_growth + 0.01) or 0.0

    r_steps = [round(discount_rate + d, 4) for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
    g_steps = [round(max(0.0, dividend_growth + d), 4) for d in (-0.01, -0.005, 0.0, 0.005, 0.01)]
    sens_rows = [
        {"label": f"{r*100:.1f}%", "values": [_fv(r, g) for g in g_steps]}
        for r in r_steps
    ]

    return {
        "ticker": ticker,
        "model": "ddm",
        "model_label": "Gordon Growth DDM (FIIs / REITs)",
        "currency": currency,
        "current_price": round(current_price, 2),
        "fair_value_bear": bear_val,
        "fair_value_base": base_val,
        "fair_value_bull": bull_val,
        "margin_of_safety_pct": _margin_of_safety(base_val, current_price),
        "tv_share_pct": None,
        "warnings": [],
        "assumptions": {
            "wacc_pct": round(discount_rate * 100.0, 2),
            "growth_pct": round(dividend_growth * 100.0, 2),
            "terminal_g_pct": round(dividend_growth * 100.0, 2),
            "annual_dps": round(annual_dps, 4),
            "bvps": round(bvps, 2) if bvps else None,
        },
        "cross_checks": {
            "graham_number": None,
            "bazin_price": compute_bazin_price(annual_dps),
        },
        "sensitivity": {
            "row_label": "Discount Rate",
            "col_label": "Div Growth (g)",
            "col_headers": [f"{g*100:.1f}%" for g in g_steps],
            "rows": sens_rows,
        },
    }
