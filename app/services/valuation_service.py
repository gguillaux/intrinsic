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
from ..domain.calculations import is_br_fii, is_financial_institution
from ..domain.valuation_engine import (
    compute_cost_of_equity,
    compute_dcf_valuation,
    compute_ddm_valuation,
    compute_justified_pb_valuation,
    compute_wacc,
)
from ..providers.bcb_provider import get_macro_rates
from ..providers.yfinance_provider import get_fx_rate, get_us_treasury_10y, resolve_price

logger = logging.getLogger(__name__)

_US_RF_DEFAULT = 0.045   # US 10Y Treasury baseline (4.5%)
_US_ERP_DEFAULT = 0.055  # Equity Risk Premium (5.5%)
_BR_ERP_DEFAULT = 0.055  # Equity Risk Premium over BRL risk-free

_VALUATION_TTL_SECONDS = 1800.0  # 30 minutes
_VALUATION_CACHE_MAX = 256
_VALUATION_CACHE: Dict[Tuple[Any, ...], Tuple[Dict[str, Any], float]] = {}
_VALUATION_LOCK = threading.Lock()


def _prune_valuation_cache(now: float) -> None:
    expired = [k for k, (_, ts) in _VALUATION_CACHE.items() if (now - ts) >= _VALUATION_TTL_SECONDS]
    for k in expired:
        _VALUATION_CACHE.pop(k, None)
    if len(_VALUATION_CACHE) >= _VALUATION_CACHE_MAX:
        overflow = len(_VALUATION_CACHE) - _VALUATION_CACHE_MAX + 1
        oldest = sorted(_VALUATION_CACHE.keys(), key=lambda k: _VALUATION_CACHE[k][1])[:overflow]
        for k in oldest:
            _VALUATION_CACHE.pop(k, None)


def reset_valuation_cache() -> None:
    """Clears the in-memory valuation TTL cache."""
    with _VALUATION_LOCK:
        _VALUATION_CACHE.clear()


def _is_fii_or_reit(ticker: str, info: Dict[str, Any]) -> bool:
    t = ticker.upper()
    if t.endswith(".SA"):
        return is_br_fii(t, info=info)
    ind = (info.get("industry") or "").lower()
    sec = (info.get("sector") or "").lower()
    quote_type = (info.get("quoteType") or "").lower()
    if quote_type == "etf":
        return False
    if "reit" in ind or ("real estate" in sec and "reit" in (info.get("longName") or "").lower()):
        return True
    return "reit" in ind


def _extract_normalized_fcff(
    yf_ticker: yf.Ticker,
    fx_rate: float,
    tax_rate: float = 0.25,
) -> Optional[float]:
    """
    Computes average of up to 3 most recent positive annual unlevered FCFF values:
        FCFF = (OCF - CapEx) + |Interest Expense| * (1 - tax_rate)
    Normalized to trading currency via `fx_rate`.
    """
    try:
        cf = getattr(yf_ticker, "cashflow", None)
        if cf is None or not hasattr(cf, "index") or "Free Cash Flow" not in cf.index:
            return None
        fcf_series = cf.loc["Free Cash Flow"].dropna().iloc[:3]
        if fcf_series.empty:
            return None

        fin = getattr(yf_ticker, "financials", None)
        int_series = None
        if fin is not None and hasattr(fin, "index") and "Interest Expense" in fin.index:
            int_series = fin.loc["Interest Expense"].dropna()

        eff_tax = tax_rate if 0.0 <= tax_rate <= 0.60 else 0.25
        vals = []
        for col, raw_fcf in fcf_series.items():
            fcff = float(raw_fcf)
            if int_series is not None and col in int_series.index:
                fcff += abs(float(int_series[col])) * (1.0 - eff_tax)
            elif int_series is not None and len(int_series) > 0:
                fcff += abs(float(int_series.iloc[0])) * (1.0 - eff_tax)
            vals.append(fcff)

        if vals:
            # True arithmetic average including negative cash-burn years (no cherry-picking)
            return (sum(vals) / len(vals)) * fx_rate
    except Exception as e:
        logger.debug("Annual FCFF extraction failed: %s", e)
    return None


def _extract_normalized_fcf(yf_ticker: yf.Ticker, fx_rate: float) -> Optional[float]:
    return _extract_normalized_fcff(yf_ticker, fx_rate=fx_rate)


def _extract_minority_interest(yf_ticker: yf.Ticker, fx_rate: float) -> float:
    try:
        bs = getattr(yf_ticker, "balance_sheet", None)
        if bs is not None and hasattr(bs, "index") and "Minority Interest" in bs.index:
            vals = bs.loc["Minority Interest"].dropna()
            if len(vals) > 0:
                return max(0.0, float(vals.iloc[0]) * fx_rate)
    except Exception as e:
        logger.debug("Minority interest extraction failed: %s", e)
    return 0.0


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
        # yfinance returns dividendYield as percentage (e.g. 8.5 for 8.5%, 0.45 for 0.45%)
        dy_dec = float(dy) / 100.0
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
    ntnb_override: Optional[float] = None,
    spread_override: Optional[float] = None,
    selic_override: Optional[float] = None,
    ipca_override: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Runs a live intrinsic valuation for any BR (.SA) or US ticker.
    Overrides are accepted in percentage points (e.g. `wacc_override=12.5` for 12.5%).
    """
    symbol = ticker.strip().upper()
    chosen_param = (model or "auto").strip().lower()
    cache_key = (
        symbol, chosen_param, wacc_override, growth_override, terminal_g_override,
        ntnb_override, spread_override, selic_override, ipca_override,
    )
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
        if selic_override is not None:
            selic_pct = float(selic_override)
            rf_source = "Custom Selic"
        elif macro and macro.get("selic"):
            selic_pct = float(macro["selic"])
            rf_source = "BCB Selic" if not macro.get("is_fallback") else "Default Selic"
        else:
            selic_pct = 14.25
            rf_source = "Default Selic"
        rf = selic_pct / 100.0
        eff_ipca = ipca_override if ipca_override is not None else (macro.get("ipca_12m") if macro else None)
        default_term_g = (
            round(max(0.03, min(float(eff_ipca) / 100.0, 0.065)), 4)
            if eff_ipca is not None
            else 0.045
        )
        statutory_tax = 0.34
        macro_meta = {
            "rf_pct": round(rf * 100.0, 2),
            "rf_source": rf_source,
            "as_of": macro.get("as_of") if macro else None,
        }
    else:
        rf, rf_source = get_us_treasury_10y(default=_US_RF_DEFAULT)
        default_term_g = 0.025
        statutory_tax = 0.21
        macro_meta = {"rf_pct": round(rf * 100.0, 2), "rf_source": rf_source, "as_of": None}

    beta = info.get("beta")
    ke = compute_cost_of_equity(rf=rf, beta=beta, erp=_BR_ERP_DEFAULT if is_br else _US_ERP_DEFAULT)

    market_cap = float(info.get("marketCap") or 0.0)
    total_debt = float(info.get("totalDebt") or 0.0) * fx_rate
    total_cash = float(info.get("totalCash") or 0.0) * fx_rate
    net_debt = total_debt - total_cash
    shares = float(
        info.get("impliedSharesOutstanding")
        or info.get("sharesOutstanding")
        or getattr(fast_info, "shares", None)
        or 0.0
    )
    # Guard against B3 ON/PN/Unit single-class share count distortions
    if market_cap > 0 and float(price) > 0:
        if shares <= 0 or abs((shares * float(price)) / market_cap - 1.0) > 0.15:
            shares = market_cap / float(price)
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
        eff_ntnb = float(ntnb_override) if ntnb_override is not None else DEFAULT_NTNB_RATE
        eff_spread = float(spread_override) if spread_override is not None else DEFAULT_SPREAD
        default_r = ((eff_ntnb + eff_spread) / 100.0) if is_br else ke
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
        base_fcf = _extract_normalized_fcff(yf_ticker, fx_rate=fx_rate, tax_rate=statutory_tax)
        if base_fcf is None or base_fcf <= 0:
            raise ValueError(
                f"Normalized Free Cash Flow is missing or negative for {symbol}. Try model=justified_pb or model=ddm."
            )
        if shares <= 0 and market_cap > 0:
            shares = market_cap / float(price)

        minority_interest = _extract_minority_interest(yf_ticker, fx_rate)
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
            minority_interest=minority_interest,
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
        _prune_valuation_cache(time.monotonic())
        _VALUATION_CACHE[cache_key] = (res, time.monotonic())
    return dict(res)
