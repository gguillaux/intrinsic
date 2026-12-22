"""
Real Intrinsic Valuation Service.

Fetches live fundamentals & statements from yfinance (with FX normalization
for cross-currency reporters like VALE3/SUZB3) plus live BCB macro rates,
auto-selects the appropriate model:
  - FIIs / REITs            -> Gordon Growth DDM (actual trailing DPS)
  - Banks / Insurers        -> Justified P/B (Residual Income)
  - Operating companies     -> Two-Stage FCFF DCF (EV -> Equity net-debt adj.)
Supports optional user overrides (`model`, `wacc`, `growth`, `terminal_g`).
"""
import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple

import yfinance as yf

from ..config import DEFAULT_NTNB_RATE, DEFAULT_SPREAD
from ..domain.calculations import is_financial_institution
from ..domain.valuation_engine import (
    compute_cost_of_equity,
    compute_dcf_valuation,
    compute_ddm_valuation,
    compute_justified_pb_valuation,
    compute_wacc,
)
from ..providers.bcb_provider import get_macro_rates
from ..providers.yfinance_provider import get_fx_rate, resolve_price

logger = logging.getLogger(__name__)

_US_RF_DEFAULT = 0.045   # US 10Y Treasury baseline (4.5%)
_US_ERP_DEFAULT = 0.055  # Equity Risk Premium (5.5%)
_BR_ERP_DEFAULT = 0.055  # Equity Risk Premium over BRL risk-free

_VALUATION_TTL_SECONDS = 1800.0  # 30 minutes
_VALUATION_CACHE: Dict[Tuple[Any, ...], Tuple[Dict[str, Any], float]] = {}
_VALUATION_LOCK = threading.Lock()


def reset_valuation_cache() -> None:
    """Clears the in-memory valuation TTL cache."""
    with _VALUATION_LOCK:
        _VALUATION_CACHE.clear()


def _is_fii_or_reit(ticker: str, info: Dict[str, Any]) -> bool:
    t = ticker.upper()
    if t.endswith("11.SA"):
        return True
    ind = (info.get("industry") or "").lower()
    sec = (info.get("sector") or "").lower()
    quote_type = (info.get("quoteType") or "").lower()
    if "reit" in ind or "real estate" in sec and "reit" in (info.get("longName") or "").lower():
        return True
    if quote_type == "etf":
        return False
    return "reit" in ind


def _extract_normalized_fcf(yf_ticker: yf.Ticker, fx_rate: float) -> Optional[float]:
    """Computes average of up to 3 most recent positive annual FCFs (normalized to trading currency)."""
    try:
        cf = getattr(yf_ticker, "cashflow", None)
        if cf is not None and hasattr(cf, "index") and "Free Cash Flow" in cf.index:
            vals = [float(v) for v in cf.loc["Free Cash Flow"].dropna().iloc[:3].values]
            pos = [v for v in vals if v > 0]
            if pos:
                return (sum(pos) / len(pos)) * fx_rate
            if vals:
                return vals[0] * fx_rate
    except Exception as e:
        logger.debug("Annual FCF extraction failed: %s", e)
    return None


def _extract_trailing_dps(yf_ticker: yf.Ticker, info: Dict[str, Any], price: float) -> Optional[float]:
    """Resolves trailing 12-month dividend per share in trading currency."""
    div_rate = info.get("trailingAnnualDividendRate") or info.get("dividendRate")
    if div_rate is not None and float(div_rate) > 0:
        return float(div_rate)
    try:
        divs = getattr(yf_ticker, "dividends", None)
        if divs is not None and len(divs) > 0:
            last_yr = divs.last("365D") if hasattr(divs, "last") else divs.tail(12)
            total = float(last_yr.sum())
            if total > 0:
                return total
    except Exception:
        pass
    dy = info.get("dividendYield")
    if dy is not None and float(dy) > 0 and price > 0:
        # yfinance returns dividendYield as percentage (e.g. 8.5) or decimal (0.085)
        dy_f = float(dy)
        dy_dec = dy_f / 100.0 if dy_f > 0.5 else dy_f
        return price * dy_dec
    return None


def _estimate_kd(yf_ticker: yf.Ticker, total_debt: float, rf: float) -> Optional[float]:
    if total_debt <= 0:
        return None
    try:
        fin = getattr(yf_ticker, "financials", None)
        if fin is not None and hasattr(fin, "index") and "Interest Expense" in fin.index:
            vals = fin.loc["Interest Expense"].dropna()
            if len(vals) > 0:
                kd = abs(float(vals.iloc[0])) / total_debt
                if 0.02 <= kd <= 0.30:
                    return kd
    except Exception:
        pass
    return rf + 0.015


def evaluate_ticker(
    ticker: str,
    model: str = "auto",
    wacc_override: Optional[float] = None,
    growth_override: Optional[float] = None,
    terminal_g_override: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Runs a live intrinsic valuation for any BR (.SA) or US ticker.
    Overrides are accepted in percentage points (e.g. `wacc_override=12.5` for 12.5%).
    """
    symbol = ticker.strip().upper()
    chosen_param = (model or "auto").strip().lower()
    cache_key = (symbol, chosen_param, wacc_override, growth_override, terminal_g_override)
    now = time.monotonic()
    with _VALUATION_LOCK:
        cached = _VALUATION_CACHE.get(cache_key)
        if cached and (now - cached[1]) < _VALUATION_TTL_SECONDS:
            return dict(cached[0])

    is_br = symbol.endswith(".SA")
    currency = "BRL" if is_br else "USD"

    yf_ticker = yf.Ticker(symbol)
    info = getattr(yf_ticker, "info", {}) or {}
    fast_info = getattr(yf_ticker, "fast_info", None)
    price = resolve_price(info, fast_info)
    if price is None or price <= 0:
        raise ValueError(f"Could not resolve current market price for {symbol}.")

    # Cross-currency normalization (e.g. VALE3 reporting in USD, trading in BRL)
    fin_curr = info.get("financialCurrency")
    trade_curr = info.get("currency") or currency
    fx_rate = 1.0
    if fin_curr and trade_curr and str(fin_curr).upper() != str(trade_curr).upper():
        fx = get_fx_rate(fin_curr, trade_curr)
        if fx and fx > 0:
            fx_rate = fx

    # Macro inputs
    macro = get_macro_rates() if is_br else None
    if is_br:
        selic_pct = float(macro["selic"]) if macro and macro.get("selic") else 14.25
        rf = selic_pct / 100.0
        default_term_g = 0.045
        statutory_tax = 0.34
        macro_meta = {
            "rf_pct": round(rf * 100.0, 2),
            "rf_source": "BCB Selic" if (macro and not macro.get("is_fallback")) else "Default Selic",
            "as_of": macro.get("as_of") if macro else None,
        }
    else:
        rf = _US_RF_DEFAULT
        default_term_g = 0.025
        statutory_tax = 0.21
        macro_meta = {"rf_pct": round(rf * 100.0, 2), "rf_source": "US 10Y baseline", "as_of": None}

    beta = info.get("beta")
    ke = compute_cost_of_equity(rf=rf, beta=beta, erp=_BR_ERP_DEFAULT if is_br else _US_ERP_DEFAULT)

    market_cap = float(info.get("marketCap") or 0.0)
    total_debt = float(info.get("totalDebt") or 0.0) * fx_rate
    total_cash = float(info.get("totalCash") or 0.0) * fx_rate
    net_debt = total_debt - total_cash
    shares = float(
        info.get("sharesOutstanding")
        or getattr(fast_info, "shares", None)
        or info.get("impliedSharesOutstanding")
        or 0.0
    )
    eps = info.get("trailingEps")
    bvps = info.get("bookValue")
    if bvps is not None:
        bvps = float(bvps) * fx_rate
    dps = _extract_trailing_dps(yf_ticker, info, float(price))

    # Auto model selection
    chosen = (model or "auto").strip().lower()
    if chosen == "auto":
        if _is_fii_or_reit(symbol, info):
            chosen = "ddm"
        elif is_financial_institution({"ticker": symbol, "sector": info.get("sector"), "industry": info.get("industry")}):
            chosen = "justified_pb"
        else:
            chosen = "dcf"

    if chosen == "ddm":
        if not dps or dps <= 0:
            raise ValueError(f"No positive trailing dividend found for {symbol} (required for DDM).")
        default_r = ((DEFAULT_NTNB_RATE + DEFAULT_SPREAD) / 100.0) if is_br else ke
        r = (wacc_override / 100.0) if wacc_override is not None else default_r
        g = (growth_override / 100.0) if growth_override is not None else (0.02 if is_br else 0.025)
        res = compute_ddm_valuation(
            ticker=symbol,
            current_price=float(price),
            annual_dps=dps,
            discount_rate=r,
            dividend_growth=g,
            bvps=bvps,
            currency=currency,
        )
    elif chosen == "justified_pb":
        if not bvps or bvps <= 0:
            raise ValueError(f"No positive Book Value per Share found for {symbol}.")
        raw_roe = info.get("returnOnEquity")
        default_roe = float(raw_roe) if (raw_roe is not None and 0.02 < float(raw_roe) < 0.50) else 0.16
        roe = (growth_override / 100.0) if growth_override is not None else default_roe
        disc_ke = (wacc_override / 100.0) if wacc_override is not None else ke
        term_g = (terminal_g_override / 100.0) if terminal_g_override is not None else default_term_g
        res = compute_justified_pb_valuation(
            ticker=symbol,
            current_price=float(price),
            bvps=bvps,
            roe=roe,
            ke=disc_ke,
            terminal_growth=term_g,
            eps=eps,
            dps=dps,
            currency=currency,
        )
    else:
        base_fcf = _extract_normalized_fcf(yf_ticker, fx_rate)
        if base_fcf is None or base_fcf <= 0:
            raise ValueError(
                f"Normalized Free Cash Flow is missing or negative for {symbol}. Try model=justified_pb or model=ddm."
            )
        if shares <= 0 and market_cap > 0:
            shares = market_cap / float(price)

        kd = _estimate_kd(yf_ticker, total_debt, rf)
        default_wacc = compute_wacc(ke, kd, statutory_tax, market_cap, total_debt)
        rev_g = info.get("revenueGrowth")
        earn_g = info.get("earningsGrowth")
        raw_g = earn_g if (earn_g is not None and -0.10 < float(earn_g) < 0.30) else rev_g
        default_g = max(0.02, min(float(raw_g), 0.20)) if raw_g is not None else (0.07 if is_br else 0.06)

        wacc = (wacc_override / 100.0) if wacc_override is not None else default_wacc
        growth = (growth_override / 100.0) if growth_override is not None else default_g
        term_g = (terminal_g_override / 100.0) if terminal_g_override is not None else default_term_g

        res = compute_dcf_valuation(
            ticker=symbol,
            current_price=float(price),
            base_fcf=base_fcf,
            shares_outstanding=shares,
            net_debt=net_debt,
            wacc=wacc,
            growth_rate=growth,
            terminal_growth=term_g,
            eps=eps,
            bvps=bvps,
            dps=dps,
            currency=currency,
        )

    res["company_name"] = info.get("shortName") or symbol
    res["sector"] = info.get("sector")
    res["industry"] = info.get("industry")
    res["macro"] = macro_meta
    with _VALUATION_LOCK:
        _VALUATION_CACHE[cache_key] = (res, time.monotonic())
    return dict(res)
