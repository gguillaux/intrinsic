"""
YFinance data provider strategy implementation.
"""
import logging
import os
import re
import threading
import time
from typing import Dict, Any, Optional, List, Tuple

import pandas as pd
import yfinance as yf

from .base import MetricsProvider
from ..domain.calculations import (
    compute_altman_z,
    compute_annualized_volatility,
    compute_cash_conversion,
    compute_eps_cagr,
    compute_peg,
    compute_piotroski_f_score,
    compute_roic,
    compute_us_reit_ffo_metrics,
    is_financial_institution,
)

logger = logging.getLogger(__name__)


def resolve_price(info: Dict[str, Any], fast_info: Any = None) -> Optional[float]:
    """Resolves current asset price from fast_info or info dictionary."""
    if fast_info and hasattr(fast_info, 'last_price') and fast_info.last_price is not None:
        return fast_info.last_price
    return info.get("currentPrice", info.get("regularMarketPrice"))


def populate_fundamentals(data: Dict[str, Any], info: Dict[str, Any]) -> None:
    """Populates fundamental ratios and margins from yfinance info dictionary.

    yfinance returns ratios/margins as decimals (e.g. 0.15 = 15%),
    so percentage fields are multiplied by 100 to match internal format.
    """
    sector = info.get('sector')
    if sector:
        data['sector'] = sector

    industry = info.get('industry')
    if industry:
        data['industry'] = industry

    eps = info.get('trailingEps')
    if eps is not None:
        data['eps'] = round(float(eps), 2)
        price = data.get('price') or resolve_price(info)
        if price and price > 0:
            data['earnings_yield'] = round((float(eps) / float(price)) * 100, 2)

    pe = info.get('trailingPE')
    if pe is not None:
        data['pe'] = round(float(pe), 2)

    peg = info.get('pegRatio')
    if peg is not None:
        try:
            yahoo_peg = round(float(peg), 2)
            data['peg_yahoo'] = yahoo_peg
            if 0 < yahoo_peg <= 50.0:
                data['peg'] = yahoo_peg
                data['peg_source'] = 'yahoo'
        except (ValueError, TypeError):
            pass

    dy = info.get('dividendYield')
    if dy is not None:
        data['dividend_yield'] = round(float(dy), 2)

    pvpa = info.get('priceToBook')
    if pvpa is not None:
        data['p_vpa'] = round(float(pvpa), 4)

    total_debt = info.get('totalDebt')
    ebitda = info.get('ebitda')
    if total_debt is not None and ebitda and ebitda > 0:
        total_cash = info.get('totalCash', 0) or 0
        net_debt = float(total_debt) - float(total_cash)
        data['debt_ebit'] = round(net_debt / float(ebitda), 2)

    roe = info.get('returnOnEquity')
    if roe is not None:
        data['roe'] = round(float(roe) * 100, 2)

    roa = info.get('returnOnAssets')
    if roa is not None:
        data['roa'] = round(float(roa) * 100, 2)

    margin = info.get('profitMargins')
    if margin is not None:
        data['net_margin'] = round(float(margin) * 100, 2)


def extract_annual_eps(financials: Any) -> List[float]:
    """Extracts chronological annual EPS series (oldest -> newest) from financials DataFrame."""
    if financials is None or not hasattr(financials, "index") or not hasattr(financials, "columns") or len(financials.columns) == 0:
        return []

    # 1. Try standard Diluted EPS / Basic EPS line items
    for key in ("Diluted EPS", "Basic EPS"):
        if key in financials.index:
            try:
                row = financials.loc[key].dropna()
                if not row.empty and len(row) >= 2:
                    row_sorted = row.sort_index()
                    return [float(v) for v in row_sorted.values]
            except Exception:
                pass

    # 2. Fallback: Net income / shares outstanding
    net_income_keys = ("Net Income Common Stockholders", "Diluted NI Availto Com Stock", "Net Income")
    shares_keys = ("Diluted Average Shares", "Basic Average Shares", "Ordinary Shares Number")

    ni_key = next((k for k in net_income_keys if k in financials.index), None)
    sh_key = next((k for k in shares_keys if k in financials.index), None)
    if ni_key and sh_key:
        try:
            ni_row = financials.loc[ni_key].dropna()
            sh_row = financials.loc[sh_key].dropna()
            common_cols = sorted(set(ni_row.index).intersection(set(sh_row.index)))
            eps_vals = []
            for col in common_cols:
                sh_val = float(sh_row[col])
                if sh_val > 0:
                    eps_vals.append(float(ni_row[col]) / sh_val)
            if len(eps_vals) >= 2:
                return eps_vals
        except Exception:
            pass

    return []


def resolve_peg(data: Dict[str, Any], financials: Any, info: Dict[str, Any]) -> None:
    """
    Resolves PEG ratio by computing it in-house from annual EPS CAGR,
    falling back to Yahoo's analyst-estimate pegRatio if in-house calculation is not possible.
    """
    pe = data.get("pe")
    yahoo_peg = data.get("peg_yahoo")
    if yahoo_peg is None:
        raw_peg = info.get("pegRatio")
        if raw_peg is not None:
            try:
                yahoo_peg = round(float(raw_peg), 2)
                data["peg_yahoo"] = yahoo_peg
            except (ValueError, TypeError):
                pass

    eps_series = extract_annual_eps(financials)
    # Prefer 3-year CAGR (needs >= 4 points), fallback to 2-year CAGR (needs >= 3 points)
    eps_cagr = compute_eps_cagr(eps_series, min_years=3)
    if eps_cagr is None:
        eps_cagr = compute_eps_cagr(eps_series, min_years=2)

    if eps_cagr is not None:
        data["eps_cagr"] = eps_cagr

    computed_peg, reason = compute_peg(pe, eps_cagr)
    if computed_peg is not None:
        data["peg"] = computed_peg
        data["peg_source"] = "computed"
        data["peg_reason"] = None
        return

    # Fallback to Yahoo if in-house PEG could not be computed
    if yahoo_peg is not None and yahoo_peg > 0 and yahoo_peg <= 50.0:
        data["peg"] = yahoo_peg
        data["peg_source"] = "yahoo"
        data["peg_reason"] = None
        return

    # Neither is available
    data["peg"] = None
    data["peg_source"] = None
    data["peg_reason"] = reason or "insufficient_history"


_FX_CACHE: Dict[str, Tuple[float, float]] = {}
_FX_LOCK = threading.Lock()
_FX_TTL = 3600.0  # 1 hour

_US_RF_CACHE: Optional[Tuple[Tuple[float, str], float]] = None
_US_RF_LOCK = threading.Lock()
_US_RF_TTL = 86400.0  # 24 hours


def reset_us_rf_cache() -> None:
    """Test helper to clear the cached US 10Y Treasury yield."""
    global _US_RF_CACHE
    with _US_RF_LOCK:
        _US_RF_CACHE = None


def get_us_treasury_10y(default: float = 0.045) -> Tuple[float, str]:
    """Fetches live US 10Y Treasury yield (`^TNX`) cached 24h; returns (decimal, source_label)."""
    global _US_RF_CACHE
    if os.getenv("INTRINSIC_DISABLE_LIVE_RF", "").strip().lower() in ("1", "true", "yes"):
        return default, "US 10Y baseline"

    now = time.time()
    with _US_RF_LOCK:
        if _US_RF_CACHE is not None and (now - _US_RF_CACHE[1]) < _US_RF_TTL:
            return _US_RF_CACHE[0]

    try:
        hist = yf.Ticker("^TNX").history(period="5d")
        if hist is not None and not hist.empty and "Close" in hist:
            closes = hist["Close"].dropna()
            if not closes.empty:
                yld = float(closes.iloc[-1]) / 100.0
                if 0.01 <= yld <= 0.12:
                    res = (round(yld, 4), "US 10Y (^TNX)")
                    with _US_RF_LOCK:
                        _US_RF_CACHE = (res, now)
                    return res
    except Exception as e:
        logger.debug("US 10Y (^TNX) fetch failed: %s", e)

    return default, "US 10Y baseline"


def _resolve_fx_rate(info: Dict[str, Any]) -> Tuple[float, bool, Optional[str]]:
    """Returns (fx_rate, fx_mismatch, fx_pair) converting financialCurrency -> trading currency."""
    fin_curr = info.get("financialCurrency")
    curr = info.get("currency")
    if fin_curr and curr and str(fin_curr).upper() != str(curr).upper():
        fx = get_fx_rate(fin_curr, curr)
        pair = f"{str(fin_curr).upper()}→{str(curr).upper()}"
        if fx is not None and fx > 0:
            return fx, False, pair
        return 1.0, True, pair
    return 1.0, False, None


def get_fx_rate(from_curr: Optional[str], to_curr: Optional[str]) -> Optional[float]:
    """
    Fetches the latest spot exchange rate from yfinance (e.g. USDBRL=X).
    Returns 1.0 if currencies match. Cached for 1 hour with thread-safe locking.
    """
    if not from_curr or not to_curr:
        return None
    fc = from_curr.strip().upper()
    tc = to_curr.strip().upper()
    if fc == tc:
        return 1.0

    pair = f"{fc}{tc}"
    now = time.time()
    with _FX_LOCK:
        if pair in _FX_CACHE:
            rate, ts = _FX_CACHE[pair]
            if now - ts < _FX_TTL:
                return rate

    symbol = f"{pair}=X"
    try:
        yf_ticker = yf.Ticker(symbol)
        hist = yf_ticker.history(period="5d")
        if hist is not None and not hist.empty:
            closes = hist["Close"].dropna()
            if not closes.empty:
                rate = round(float(closes.iloc[-1]), 4)
                with _FX_LOCK:
                    _FX_CACHE[pair] = (rate, now)
                return rate
    except Exception as e:
        logger.warning("Failed to fetch FX rate for %s: %s", symbol, e)

    return None


def compute_ttm_fcf(
    ticker: str,
    data: Dict[str, Any],
    yf_ticker: yf.Ticker,
    qcf: Any = None,
    acf: Any = None,
    fx_info: Optional[Tuple[float, bool, Optional[str]]] = None,
) -> None:
    """Computes trailing twelve months Price / Free Cash Flow (P/FCF) with FX normalization."""
    try:
        info = getattr(yf_ticker, "info", {})
        fast_info = getattr(yf_ticker, "fast_info", None)
        market_cap = data.get("market_cap") or info.get("marketCap")
        shares = (
            info.get('impliedSharesOutstanding')
            or info.get('sharesOutstanding')
            or getattr(fast_info, 'shares', None)
        )
        price = data.get("price")

        ttm_fcf = None
        quarterly_cashflow = qcf if qcf is not None else getattr(yf_ticker, "quarterly_cashflow", None)
        if hasattr(quarterly_cashflow, "index") and 'Free Cash Flow' in quarterly_cashflow.index:
            fcf_quarterly = quarterly_cashflow.loc['Free Cash Flow'].dropna()
            if len(fcf_quarterly) >= 4:
                ttm_fcf = sum(fcf_quarterly.iloc[:4].values)

        if ttm_fcf is None:
            annual_cashflow = acf if acf is not None else getattr(yf_ticker, "cashflow", None)
            if hasattr(annual_cashflow, "index") and 'Free Cash Flow' in annual_cashflow.index:
                fcf_annual = annual_cashflow.loc['Free Cash Flow'].dropna()
                if len(fcf_annual) > 0:
                    ttm_fcf = fcf_annual.iloc[0]

        if ttm_fcf is not None and ttm_fcf != 0:
            fx_rate, fx_mismatch, fx_pair = fx_info if fx_info is not None else _resolve_fx_rate(info)
            if fx_mismatch:
                return
            if fx_pair:
                data["fx_rate"] = fx_rate
                data["fx_pair"] = fx_pair

            fcf_trading = float(ttm_fcf) * fx_rate
            # Prefer market_cap / total FCF to avoid ON/PN dual-class share-count distortions on B3
            if market_cap and float(market_cap) > 0:
                data["p_fcf"] = round(float(market_cap) / fcf_trading, 2)
            elif price and shares and float(shares) > 0:
                fcf_per_share = fcf_trading / float(shares)
                if fcf_per_share != 0:
                    data["p_fcf"] = round(float(price) / fcf_per_share, 2)
    except Exception as e:
        logger.warning("TTM P/FCF calculation failed for %s: %s", ticker, e)


def _first_valid_from_df(df: Any, keys: Tuple[str, ...]) -> Optional[float]:
    """Returns the most recent non-null float value for the first matching row key."""
    if df is None or not hasattr(df, "index") or not hasattr(df, "columns") or len(df.columns) == 0:
        return None
    for key in keys:
        if key in df.index:
            vals = df.loc[key].dropna()
            if len(vals) > 0:
                try:
                    return float(vals.iloc[0])
                except (ValueError, TypeError):
                    continue
    return None


def _extract_ebit(financials: Any, quarterly_financials: Any) -> Optional[float]:
    """Extracts TTM EBIT (sum of 4 quarters) or falls back to latest annual EBIT."""
    for df, is_quarterly in [(quarterly_financials, True), (financials, False)]:
        if df is not None and hasattr(df, "index") and hasattr(df, "columns") and len(df.columns) > 0:
            for row_name in ("EBIT", "Operating Income", "Total Operating Income As Reported"):
                if row_name in df.index:
                    vals = df.loc[row_name].dropna()
                    if is_quarterly and len(vals) >= 4:
                        return float(sum(vals.iloc[:4]))
                    if not is_quarterly and len(vals) > 0:
                        return float(vals.iloc[0])
    return None


def compute_stock_roic(
    ticker: str,
    data: Dict[str, Any],
    info: Dict[str, Any],
    financials: Any,
    quarterly_financials: Any,
    balance_sheet: Any,
) -> Optional[float]:
    """
    Computes real ROIC = NOPAT / (Total Debt + Equity - Cash) from financial statements.
    Returns None for financial institutions (banks/insurers) or when data is unavailable.
    """
    if is_financial_institution(data):
        return None

    ebit = _extract_ebit(financials, quarterly_financials)
    if ebit is None:
        return None

    # Effective tax rate from annual financials
    tax_rate = _first_valid_from_df(financials, ("Tax Rate For Calcs",))
    if tax_rate is None:
        tax_prov = _first_valid_from_df(financials, ("Tax Provision",))
        pretax = _first_valid_from_df(financials, ("Pretax Income",))
        if tax_prov is not None and pretax is not None and pretax > 0:
            tax_rate = tax_prov / pretax

    total_debt = _first_valid_from_df(balance_sheet, ("Total Debt",))
    if total_debt is None and info.get("totalDebt") is not None:
        total_debt = float(info["totalDebt"])

    equity = _first_valid_from_df(
        balance_sheet,
        ("Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"),
    )

    cash = _first_valid_from_df(
        balance_sheet,
        ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"),
    )
    if cash is None:
        cash = float(info.get("totalCash", 0) or 0)

    statutory = 0.34 if ticker.upper().endswith(".SA") else 0.21
    return compute_roic(
        ebit=ebit,
        tax_rate=tax_rate,
        total_debt=total_debt,
        equity=equity,
        cash=cash,
        statutory_tax_rate=statutory,
    )


def compute_magic_formula_inputs(
    info: Dict[str, Any],
    financials: Any,
    quarterly_financials: Any,
    balance_sheet: Any,
    fx_info: Optional[Tuple[float, bool, Optional[str]]] = None,
) -> Dict[str, Any]:
    """
    Computes Greenblatt Magic Formula raw input ratios:
      - ebit_ev: EBIT / Enterprise Value (%)
      - roc_gb: EBIT / (Working Capital + Net PPE) (%)

    Returns dict with 'ebit_ev', 'roc_gb', 'fx_rate', 'fx_pair'.
    """
    result: Dict[str, Any] = {"ebit_ev": None, "roc_gb": None, "fx_rate": None, "fx_pair": None}

    # 1. Currency normalization
    if fx_info is not None:
        fx_rate, fx_mismatch, fx_pair = fx_info
        if fx_pair and not fx_mismatch:
            result["fx_rate"] = fx_rate
            result["fx_pair"] = fx_pair
    else:
        fin_curr = info.get("financialCurrency")
        curr = info.get("currency")
        fx_rate = 1.0
        fx_mismatch = False
        if fin_curr and curr and str(fin_curr).upper() != str(curr).upper():
            fx = get_fx_rate(fin_curr, curr)
            if fx is not None and fx > 0:
                fx_rate = fx
                result["fx_rate"] = fx
                result["fx_pair"] = f"{str(fin_curr).upper()}→{str(curr).upper()}"
            else:
                # FX rate unavailable — cannot safely normalize EBIT/EV
                fx_mismatch = True

    # 2. Extract EBIT (TTM sum of 4 quarters or fallback to latest annual)
    ebit = None
    for df, is_quarterly in [(quarterly_financials, True), (financials, False)]:
        if df is not None and hasattr(df, "index") and hasattr(df, "columns") and len(df.columns) > 0:
            for row_name in ["EBIT", "Operating Income", "Total Operating Income As Reported"]:
                if row_name in df.index:
                    vals = df.loc[row_name].dropna()
                    if is_quarterly and len(vals) >= 4:
                        ebit = float(sum(vals.iloc[:4]))
                        break
                    elif not is_quarterly and len(vals) > 0:
                        ebit = float(vals.iloc[0])
                        break
            if ebit is not None:
                break

    if ebit is None:
        return result

    # 3. Enterprise Value (EV)
    ev = info.get("enterpriseValue")
    if ev is None and not fx_mismatch:
        mcap = info.get("marketCap")
        if mcap:
            debt = float(info.get("totalDebt", 0) or 0) * fx_rate
            cash = float(info.get("totalCash", 0) or 0) * fx_rate
            ev = float(mcap) + debt - cash

    if not fx_mismatch and ev is not None and ev > 0:
        ebit_trading = ebit * fx_rate
        result["ebit_ev"] = round((ebit_trading / float(ev)) * 100, 2)

    # 4. Return on Capital (ROC) = EBIT / (NWC + Net PPE)
    nwc = None
    ppe = None
    if balance_sheet is not None and hasattr(balance_sheet, "index") and hasattr(balance_sheet, "columns") and len(balance_sheet.columns) > 0:
        # Net Working Capital
        if "Working Capital" in balance_sheet.index:
            wcs = balance_sheet.loc["Working Capital"].dropna()
            if len(wcs) > 0:
                nwc = float(wcs.iloc[0])
        elif "Current Assets" in balance_sheet.index and "Current Liabilities" in balance_sheet.index:
            ca = balance_sheet.loc["Current Assets"].dropna()
            cl = balance_sheet.loc["Current Liabilities"].dropna()
            if len(ca) > 0 and len(cl) > 0:
                nwc = float(ca.iloc[0]) - float(cl.iloc[0])

        # Net PPE
        if "Net PPE" in balance_sheet.index:
            ppes = balance_sheet.loc["Net PPE"].dropna()
            if len(ppes) > 0:
                ppe = float(ppes.iloc[0])
        elif "Gross PPE" in balance_sheet.index and "Accumulated Depreciation" in balance_sheet.index:
            gppe = balance_sheet.loc["Gross PPE"].dropna()
            dep = balance_sheet.loc["Accumulated Depreciation"].dropna()
            if len(gppe) > 0 and len(dep) > 0:
                ppe = float(gppe.iloc[0]) - abs(float(dep.iloc[0]))

    if nwc is not None and ppe is not None:
        invested_capital = nwc + ppe
        if invested_capital > 0:
            result["roc_gb"] = round((ebit / invested_capital) * 100, 2)

    return result


def _series_by_year(df: Any, keys: Tuple[str, ...]) -> Dict[int, float]:
    """Extracts {year: float} for the first matching row key from an annual DataFrame."""
    if df is None or not hasattr(df, "index") or not hasattr(df, "columns") or len(df.columns) == 0:
        return {}
    for key in keys:
        if key in df.index:
            out: Dict[int, float] = {}
            row = df.loc[key]
            for col in df.columns:
                val = row.get(col) if hasattr(row, "get") else None
                if val is None or pd.isna(val):
                    continue
                try:
                    yr = int(col.year) if hasattr(col, "year") else int(str(col)[:4])
                    out[yr] = float(val)
                except (ValueError, TypeError):
                    continue
            if out:
                return out
    return {}


def compute_deep_value_metrics(
    data: Dict[str, Any],
    info: Dict[str, Any],
    fin: Any,
    qf: Any,
    bs: Any,
    acf: Any,
    qcf: Any,
    fx_rate: float = 1.0,
    fx_mismatch: bool = False,
) -> Dict[str, Any]:
    """
    Computes cash-generation, durability, shareholder-return, solvency, asset-backing,
    and 4-year audit history metrics on `data` in place (currency-safe via `fx_rate`).
    """
    mcap_raw = data.get("market_cap") or info.get("marketCap")
    mcap = float(mcap_raw) if (mcap_raw is not None and float(mcap_raw) > 0) else None

    # Enterprise Value (EV) in trading currency
    ev_raw = info.get("enterpriseValue")
    ev: Optional[float] = float(ev_raw) if (ev_raw is not None and float(ev_raw) > 0) else None
    if ev is None and not fx_mismatch and mcap is not None:
        debt_info = float(info.get("totalDebt", 0) or 0) * fx_rate
        cash_info = float(info.get("totalCash", 0) or 0) * fx_rate
        cand_ev = mcap + debt_info - cash_info
        if cand_ev > 0:
            ev = cand_ev

    # 1. Free Cash Flow (TTM + up to 4y annual history)
    ttm_fcf = _extract_ttm_or_annual(qcf, acf, ["Free Cash Flow"])
    fcf_by_yr = _series_by_year(acf, ("Free Cash Flow",))
    sorted_fcf_yrs = sorted(fcf_by_yr.keys(), reverse=True)[:4]
    if sorted_fcf_yrs:
        fcf_vals_4 = [fcf_by_yr[y] for y in sorted_fcf_yrs]
        pos_yrs = sum(1 for v in fcf_vals_4 if v > 0)
        tot_yrs = len(fcf_vals_4)
        data["fcf_positive_years"] = pos_yrs
        data["fcf_total_years"] = tot_yrs
        data["fcf_consistency"] = f"{pos_yrs}/{tot_yrs}"
        if not fx_mismatch and ev is not None and ev > 0 and tot_yrs >= 2:
            avg_3y = sum(fcf_vals_4[:3]) / len(fcf_vals_4[:3])
            data["fcf_ev_3y"] = round(((avg_3y * fx_rate) / ev) * 100.0, 2)

    if not fx_mismatch and ev is not None and ev > 0 and ttm_fcf is not None:
        data["fcf_ev"] = round(((ttm_fcf * fx_rate) / ev) * 100.0, 2)

    # 2. Stock-Based Compensation & Owner Earnings Yield
    sbc = _extract_ttm_or_annual(
        qcf, acf, ["Stock Based Compensation", "Stock Based Compensation And Other"]
    )
    if sbc is not None and ttm_fcf is not None and ttm_fcf > 0:
        data["sbc_pct_fcf"] = round((max(0.0, sbc) / ttm_fcf) * 100.0, 1)

    if not fx_mismatch and ev is not None and ev > 0 and ttm_fcf is not None:
        oe_raw = ttm_fcf - max(0.0, sbc or 0.0)
        data["owner_earnings_ev"] = round(((oe_raw * fx_rate) / ev) * 100.0, 2)

    # 3. Annual share count series -> 3y dilution CAGR (negative = net buybacks)
    shares_by_yr = _series_by_year(bs, ("Ordinary Shares Number", "Share Issued"))
    if not shares_by_yr:
        shares_by_yr = _series_by_year(fin, ("Diluted Average Shares", "Basic Average Shares"))
    if len(shares_by_yr) >= 2:
        sh_yrs_asc = sorted(shares_by_yr.keys())[-4:]
        sh_old = shares_by_yr[sh_yrs_asc[0]]
        sh_new = shares_by_yr[sh_yrs_asc[-1]]
        span = sh_yrs_asc[-1] - sh_yrs_asc[0]
        if span >= 1 and sh_old > 0 and sh_new > 0:
            data["share_dilution_3y"] = round(((sh_new / sh_old) ** (1.0 / span) - 1.0) * 100.0, 2)

    # 4. Shareholder Yield = Dividend Yield + Net Buyback Yield
    if not fx_mismatch and mcap is not None:
        div_paid = _extract_ttm_or_annual(
            qcf, acf, ["Cash Dividends Paid", "Common Stock Dividend Paid", "Dividends Paid"]
        )
        div_yld_pct: Optional[float] = None
        if div_paid is not None:
            div_yld_pct = (abs(div_paid) * fx_rate / mcap) * 100.0
        elif data.get("dividend_yield") is not None and data["dividend_yield"] >= 0:
            div_yld_pct = float(data["dividend_yield"])

        net_issuance = _extract_ttm_or_annual(qcf, acf, ["Net Common Stock Issuance"])
        buyback_yld_pct: Optional[float] = None
        if net_issuance is not None:
            buyback_yld_pct = ((-net_issuance) * fx_rate / mcap) * 100.0
        else:
            repurch = _extract_ttm_or_annual(
                qcf, acf, ["Repurchase Of Capital Stock", "Common Stock Payments"]
            )
            issuance = _extract_ttm_or_annual(
                qcf, acf, ["Issuance Of Capital Stock", "Common Stock Issuance", "Proceeds From Stock Option Exercised"]
            )
            if repurch is not None or issuance is not None:
                net_buyback = abs(repurch or 0.0) - max(0.0, issuance or 0.0)
                buyback_yld_pct = (net_buyback * fx_rate / mcap) * 100.0

        if div_yld_pct is not None or buyback_yld_pct is not None:
            data["shareholder_yield"] = round((div_yld_pct or 0.0) + (buyback_yld_pct or 0.0), 2)

    # 5. Solvency: Net Interest Coverage & Current Ratio
    ebit_ttm = _extract_ebit(fin, qf)
    int_exp = _extract_ttm_or_annual(
        qf, fin, ["Interest Expense", "Interest Expense Non Operating"]
    )
    int_inc = _extract_ttm_or_annual(
        qf, fin, ["Interest Income", "Interest Income Non Operating"]
    )
    if ebit_ttm is not None and int_exp is not None and abs(int_exp) > 0:
        net_int = abs(int_exp) - max(0.0, int_inc or 0.0)
        if net_int <= 0 and ebit_ttm > 0:
            data["interest_coverage"] = 99.0
        elif net_int > 0:
            data["interest_coverage"] = round(ebit_ttm / net_int, 2)

    ca_latest = _first_valid_from_df(bs, ("Current Assets",))
    cl_latest = _first_valid_from_df(bs, ("Current Liabilities",))
    if ca_latest is not None and cl_latest is not None and cl_latest > 0:
        data["current_ratio"] = round(ca_latest / cl_latest, 2)

    # 6. Asset backing: Price / Tangible Book Value & Net Cash % Market Cap
    if not fx_mismatch and mcap is not None:
        tbv = _first_valid_from_df(bs, ("Tangible Book Value",))
        if tbv is None:
            eq_val = _first_valid_from_df(
                bs, ("Stockholders Equity", "Common Stock Equity")
            )
            if eq_val is not None:
                gw_intang = _first_valid_from_df(
                    bs, ("Goodwill And Other Intangible Assets",)
                )
                if gw_intang is None:
                    gw = _first_valid_from_df(bs, ("Goodwill",)) or 0.0
                    intang = _first_valid_from_df(bs, ("Other Intangible Assets",)) or 0.0
                    gw_intang = gw + intang
                tbv = eq_val - (gw_intang or 0.0)
        if tbv is not None and tbv > 0:
            data["p_tbv"] = round(mcap / (tbv * fx_rate), 2)

        cash_latest = _first_valid_from_df(
            bs, ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
        )
        if cash_latest is None and info.get("totalCash") is not None:
            cash_latest = float(info["totalCash"])
        debt_latest = _first_valid_from_df(bs, ("Total Debt",))
        if debt_latest is None and info.get("totalDebt") is not None:
            debt_latest = float(info["totalDebt"])
        if cash_latest is not None and debt_latest is not None:
            data["net_cash_pct_mcap"] = round(((cash_latest - debt_latest) * fx_rate / mcap) * 100.0, 2)

    # 7. 4-Year Audit History (newest first)
    rev_by_yr = _series_by_year(fin, ("Total Revenue", "Operating Revenue"))
    opinc_by_yr = _series_by_year(fin, ("Operating Income", "EBIT", "Total Operating Income As Reported"))
    sbc_by_yr = _series_by_year(acf, ("Stock Based Compensation", "Stock Based Compensation And Other"))
    debt_by_yr = _series_by_year(bs, ("Total Debt",))
    cash_by_yr = _series_by_year(
        bs, ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    )

    all_years = sorted(
        set(rev_by_yr) | set(fcf_by_yr) | set(debt_by_yr) | set(shares_by_yr),
        reverse=True,
    )[:4]
    if all_years:
        scale = fx_rate if not fx_mismatch else 1.0
        history_rows: List[Dict[str, Any]] = []
        for yr in all_years:
            rev = rev_by_yr.get(yr)
            opinc = opinc_by_yr.get(yr)
            fcf_y = fcf_by_yr.get(yr)
            sbc_y = sbc_by_yr.get(yr)
            d_y = debt_by_yr.get(yr)
            c_y = cash_by_yr.get(yr)
            sh_y = shares_by_yr.get(yr)
            op_margin = round((opinc / rev) * 100.0, 1) if (opinc is not None and rev is not None and rev > 0) else None
            net_debt_y = ((d_y - (c_y or 0.0)) * scale) if d_y is not None else None
            history_rows.append({
                "year": yr,
                "revenue": round(rev * scale, 2) if rev is not None else None,
                "operating_margin": op_margin,
                "fcf": round(fcf_y * scale, 2) if fcf_y is not None else None,
                "sbc": round(sbc_y * scale, 2) if sbc_y is not None else None,
                "net_debt": round(net_debt_y, 2) if net_debt_y is not None else None,
                "shares": round(sh_y, 0) if sh_y is not None else None,
            })
        data["history_4y"] = history_rows
        margins = [r["operating_margin"] for r in history_rows if r.get("operating_margin") is not None]
        if len(margins) >= 2:
            prior_avg = sum(margins[1:]) / len(margins[1:])
            data["op_margin_delta"] = round(margins[0] - prior_avg, 1)

    if len(rev_by_yr) >= 2:
        rev_yrs_asc = sorted(rev_by_yr.keys())[-4:]
        rev_old = rev_by_yr[rev_yrs_asc[0]]
        rev_new = rev_by_yr[rev_yrs_asc[-1]]
        rev_span = rev_yrs_asc[-1] - rev_yrs_asc[0]
        if rev_span >= 2 and rev_old > 0 and rev_new > 0:
            data["revenue_cagr_3y"] = round(((rev_new / rev_old) ** (1.0 / rev_span) - 1.0) * 100.0, 2)

    # 8. Liquidity (ADTV), FCF stability, CapEx/D&A, Refinancing risk & Sloan Accruals
    avg_vol = info.get("averageDailyVolume10Day") or info.get("averageVolume")
    price_val = data.get("price") or resolve_price(info)
    if avg_vol is not None and price_val is not None:
        try:
            av = float(avg_vol)
            pr = float(price_val)
            if av > 0 and pr > 0:
                data["adtv"] = round(av * pr, 0)
        except (ValueError, TypeError):
            pass

    if sorted_fcf_yrs:
        fcf_vals_3 = [fcf_by_yr[y] for y in sorted_fcf_yrs[:3]]
        if len(fcf_vals_3) >= 3:
            avg3 = sum(fcf_vals_3) / 3.0
            if avg3 > 0:
                data["fcf_stability"] = round(min(fcf_vals_3) / avg3, 2)

    capex_by_yr = _series_by_year(acf, ("Capital Expenditure", "Capital Expenditures"))
    da_by_yr = _series_by_year(
        acf, ("Depreciation And Amortization", "Depreciation Amortization Depletion", "Depreciation")
    )
    if not da_by_yr:
        da_by_yr = _series_by_year(
            fin, ("Depreciation And Amortization", "Depreciation Amortization Depletion", "Reconciled Depreciation")
        )
    common_cd_yrs = sorted(set(capex_by_yr) & set(da_by_yr), reverse=True)[:2]
    if common_cd_yrs:
        capex_sum = sum(abs(capex_by_yr[y]) for y in common_cd_yrs)
        da_sum = sum(abs(da_by_yr[y]) for y in common_cd_yrs)
        if da_sum > 0:
            data["capex_to_da"] = round(capex_sum / da_sum, 2)

    st_debt = _first_valid_from_df(bs, ("Current Debt", "Current Debt And Capital Lease Obligation"))
    cash_bal = _first_valid_from_df(
        bs, ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    )
    if cash_bal is None and info.get("totalCash") is not None:
        cash_bal = float(info["totalCash"])
    if st_debt is not None and cash_bal is not None and cash_bal > 0:
        data["st_debt_to_cash"] = round(max(0.0, st_debt) / cash_bal, 2)

    ni_ann = _first_valid_from_df(fin, ("Net Income Common Stockholders", "Net Income"))
    ocf_ann = _first_valid_from_df(
        acf, ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities")
    )
    ta_ann = _first_valid_from_df(bs, ("Total Assets",))
    if ni_ann is not None and ocf_ann is not None and ta_ann is not None and ta_ann > 0:
        data["sloan_accruals"] = round(((ni_ann - ocf_ann) / ta_ann) * 100.0, 2)

    # Novy-Marx Gross Profitability = Gross Profit / Total Assets (currency-neutral)
    gross_profit = _extract_ttm_or_annual(qf, fin, ["Gross Profit"])
    if gross_profit is None:
        rev_gp = _extract_ttm_or_annual(qf, fin, ["Total Revenue", "Operating Revenue"])
        cor_gp = _extract_ttm_or_annual(qf, fin, ["Cost Of Revenue", "Reconciled Cost Of Revenue"])
        if rev_gp is not None and cor_gp is not None:
            gross_profit = rev_gp - abs(cor_gp)
    if gross_profit is not None and ta_ann is not None and ta_ann > 0:
        data["gross_profitability"] = round((gross_profit / ta_ann) * 100.0, 2)

    return data


class YFinanceProvider(MetricsProvider):
    """Primary data provider using yfinance."""

    @property
    def name(self) -> str:
        return "yfinance"

    @property
    def priority(self) -> int:
        return 10

    def fetch_stock(self, ticker: str, data: Dict[str, Any], **kwargs) -> None:
        try:
            yf_ticker = yf.Ticker(ticker)
            info = getattr(yf_ticker, "info", {})
            fast_info = getattr(yf_ticker, "fast_info", None)

            price = resolve_price(info, fast_info)
            if price is not None:
                data["price"] = price

            data["name"] = info.get("shortName", ticker)

            market_cap = info.get('marketCap')
            data["market_cap"] = market_cap
            ps_ratio = info.get('priceToSalesTrailing12Months')
            if ps_ratio is not None:
                data["p_s"] = round(float(ps_ratio), 2)

            # Resolve FX once for consistent cross-currency normalization (e.g. VALE3/PETR4)
            fx_rate, fx_mismatch, fx_pair = _resolve_fx_rate(info)
            if fx_pair and not fx_mismatch:
                data["fx_rate"] = fx_rate
                data["fx_pair"] = fx_pair

            # P/A and P/NWC calculation (normalized to trading currency)
            bs = None
            try:
                bs = getattr(yf_ticker, "balance_sheet", None)
                if not fx_mismatch and bs is not None and hasattr(bs, 'index') and hasattr(bs, 'columns') and len(bs.columns) > 0:
                    total_assets = _first_valid_from_df(bs, ('Total Assets',))
                    if market_cap and total_assets and total_assets > 0:
                        data["p_a"] = round(float(market_cap / (total_assets * fx_rate)), 2)

                    current_assets = _first_valid_from_df(bs, ('Current Assets',))
                    current_liabilities = _first_valid_from_df(bs, ('Current Liabilities',))

                    if current_assets is not None and current_liabilities is not None:
                        nwc = (current_assets - current_liabilities) * fx_rate
                        if market_cap and nwc > 0:
                            data["p_nwc"] = round(float(market_cap / nwc), 2)
            except Exception as e:
                logger.warning("P/A or P/NWC calculation failed for %s: %s", ticker, e)

            # Core fundamentals
            populate_fundamentals(data, info)

            # Hoist cashflow statements once for P/FCF, Deep Value, quality scores & US REITs
            acf = None
            qcf = None
            try:
                acf = getattr(yf_ticker, "cashflow", None)
            except Exception as e:
                logger.debug("Failed to fetch annual cashflow for %s: %s", ticker, e)
            try:
                qcf = getattr(yf_ticker, "quarterly_cashflow", None)
            except Exception as e:
                logger.debug("Failed to fetch quarterly cashflow for %s: %s", ticker, e)

            # P/FCF (reuses hoisted cashflows & FX)
            fx_info = (fx_rate, fx_mismatch, fx_pair)
            compute_ttm_fcf(ticker, data, yf_ticker, qcf=qcf, acf=acf, fx_info=fx_info)

            # Annual financials: fetched once and shared between PEG, Magic Formula, and quality scores
            fin = None
            try:
                fin = getattr(yf_ticker, "financials", None)
            except Exception as e:
                logger.warning("Failed to fetch annual financials for %s: %s", ticker, e)

            # Resolve in-house / fallback PEG ratio
            resolve_peg(data, fin, info)

            # Magic Formula inputs (EBIT/EV and Greenblatt ROC) + Real ROIC + Quality scores
            qf = None
            try:
                qf = getattr(yf_ticker, "quarterly_financials", None)
                roic_val = compute_stock_roic(ticker, data, info, fin, qf, bs)
                if roic_val is not None:
                    data["roic"] = roic_val

                mf_inputs = compute_magic_formula_inputs(info, fin, qf, bs, fx_info=fx_info)
                if mf_inputs.get("ebit_ev") is not None:
                    data["ebit_ev"] = mf_inputs["ebit_ev"]
                if mf_inputs.get("roc_gb") is not None:
                    data["roc_gb"] = mf_inputs["roc_gb"]
                if mf_inputs.get("fx_rate") is not None:
                    data["fx_rate"] = mf_inputs["fx_rate"]
                if mf_inputs.get("fx_pair") is not None:
                    data["fx_pair"] = mf_inputs["fx_pair"]
            except Exception as e:
                logger.warning("Magic Formula calculation failed for %s: %s", ticker, e)

            # Deep Value, cash-generation, solvency, asset-backing & 4Y audit history
            try:
                compute_deep_value_metrics(data, info, fin, qf, bs, acf, qcf, fx_rate, fx_mismatch)
            except Exception as e:
                logger.debug("Deep Value metrics skipped for %s: %s", ticker, e)

            # Anti-value-trap quality scores (Altman Z, Cash Conversion, Piotroski F-Score)
            if not is_financial_institution(data):
                try:
                    fcf_ann = _first_valid_from_df(acf, ("Free Cash Flow",))
                    ni_ann = _first_valid_from_df(fin, ("Net Income Common Stockholders", "Net Income"))
                    cc = compute_cash_conversion(fcf_ann, ni_ann)
                    if cc is not None:
                        data["cash_conversion"] = cc

                    f_score = compute_piotroski_f_score(fin, bs, acf)
                    if f_score is not None:
                        data["piotroski_score"] = f_score

                    if not fx_mismatch and market_cap:
                        ca = _first_valid_from_df(bs, ("Current Assets",))
                        cl = _first_valid_from_df(bs, ("Current Liabilities",))
                        wc = (ca - cl) * fx_rate if (ca is not None and cl is not None) else None
                        re_val = _first_valid_from_df(bs, ("Retained Earnings",))
                        ebit_val = _first_valid_from_df(fin, ("EBIT", "Operating Income"))
                        tl_val = _first_valid_from_df(bs, ("Total Liabilities Net Minority Interest", "Total Liabilities"))
                        rev_val = _first_valid_from_df(fin, ("Total Revenue", "Operating Revenue"))
                        ta_val = _first_valid_from_df(bs, ("Total Assets",))
                        z = compute_altman_z(
                            working_capital=wc,
                            retained_earnings=(re_val * fx_rate) if re_val is not None else None,
                            ebit=(ebit_val * fx_rate) if ebit_val is not None else None,
                            market_cap=float(market_cap),
                            total_liabilities=(tl_val * fx_rate) if tl_val is not None else None,
                            revenue=(rev_val * fx_rate) if rev_val is not None else None,
                            total_assets=(ta_val * fx_rate) if ta_val is not None else None,
                        )
                        if z is not None:
                            data["altman_z"] = z
                except Exception as e:
                    logger.debug("Quality scores calculation skipped for %s: %s", ticker, e)

            if kwargs.get("is_us_reit"):
                populate_us_reit_metrics(ticker, data, yf_ticker, info, fin, qf, acf=acf, qcf=qcf)

        except Exception as e:
            logger.error("YFinanceProvider.fetch_stock failed for %s: %s", ticker, e)

    def fetch_reit(self, ticker: str, data: Dict[str, Any], **kwargs) -> None:
        try:
            yf_ticker = yf.Ticker(ticker)
            info = getattr(yf_ticker, "info", {})
            fast_info = getattr(yf_ticker, "fast_info", None)

            price = resolve_price(info, fast_info)
            if price is not None:
                data["price"] = price

            data["name"] = info.get("shortName", ticker)

            dy = info.get("dividendYield")
            if dy is not None:
                data["dividend_yield"] = float(dy)

            ptb = info.get("priceToBook")
            if ptb is not None:
                data["p_vpa"] = round(float(ptb), 4)

            bv = info.get("bookValue")
            if bv is not None:
                data["vp_cota"] = float(bv)

            # 52w range, 12M change, and daily annualized volatility from a CLEANED price series:
            # Yahoo's B3 FII data often contains zero/corrupted ticks.
            try:
                hist = yf_ticker.history(period="1y", auto_adjust=False)
                closes = clean_price_series(hist["Close"]) if hist is not None and not hist.empty else None
                if closes is not None and len(closes) >= 2:
                    data["min_52w"] = round(float(closes.min()), 2)
                    data["max_52w"] = round(float(closes.max()), 2)
                    first_close, last_close = float(closes.iloc[0]), float(closes.iloc[-1])
                    if first_close > 0:
                        data["val_12m"] = round(((last_close - first_close) / first_close) * 100, 2)
                    # Daily total-return annualized volatility (%) for real Sharpe ratio
                    if "Dividends" in hist.columns:
                        aligned_divs = hist["Dividends"].reindex(closes.index).fillna(0.0).tolist()
                    else:
                        aligned_divs = None
                    vol_1y = compute_annualized_volatility(
                        [float(v) for v in closes.tolist()],
                        daily_dividends=[float(d) for d in aligned_divs] if aligned_divs is not None else None,
                    )
                    if vol_1y is not None:
                        data["volatility_1y"] = vol_1y
            except Exception as e:
                logger.debug("Price history failed for %s: %s", ticker, e)

            # Dividend-per-share growth (3y CAGR of trailing-12-month distributions)
            try:
                cagr = compute_dividend_cagr(yf_ticker.dividends, years=3)
                if cagr is not None:
                    data["dy_cagr"] = cagr
            except Exception as e:
                logger.debug("Dividend CAGR failed for %s: %s", ticker, e)

        except Exception as e:
            logger.error("YFinanceProvider.fetch_reit failed for %s: %s", ticker, e)


def _extract_ttm_or_annual(
    quarterly_df: Any, annual_df: Any, row_names: List[str]
) -> Optional[float]:
    """Sums the 4 most recent quarters for the first matching row, else latest annual value."""
    if quarterly_df is not None and hasattr(quarterly_df, "index") and hasattr(quarterly_df, "columns") and len(quarterly_df.columns) > 0:
        for row_name in row_names:
            if row_name in quarterly_df.index:
                vals = quarterly_df.loc[row_name].dropna()
                if len(vals) >= 4:
                    return float(vals.iloc[:4].sum())
    if annual_df is not None and hasattr(annual_df, "index") and hasattr(annual_df, "columns") and len(annual_df.columns) > 0:
        for row_name in row_names:
            if row_name in annual_df.index:
                vals = annual_df.loc[row_name].dropna()
                if len(vals) > 0:
                    return float(vals.iloc[0])
    return None


def populate_us_reit_metrics(
    ticker: str,
    data: Dict[str, Any],
    yf_ticker: Any,
    info: Dict[str, Any],
    fin: Any,
    qf: Any,
    acf: Any = None,
    qcf: Any = None,
) -> None:
    """Enriches US REIT stock metrics with segment, 52W range, DY CAGR, and FFO approximations."""
    try:
        raw_industry = info.get("industry") or ""
        if raw_industry:
            seg = re.sub(r"^reit\s*[-—–]\s*", "", raw_industry.strip(), flags=re.IGNORECASE).strip()
            if seg:
                data["segmento"] = seg

        low_52w = info.get("fiftyTwoWeekLow")
        if low_52w is not None:
            data["min_52w"] = round(float(low_52w), 2)
        high_52w = info.get("fiftyTwoWeekHigh")
        if high_52w is not None:
            data["max_52w"] = round(float(high_52w), 2)
        change_52w = info.get("52WeekChange")
        if change_52w is not None:
            data["val_12m"] = round(float(change_52w) * 100.0, 2)

        try:
            cagr = compute_dividend_cagr(getattr(yf_ticker, "dividends", None), years=3)
            if cagr is not None:
                data["dy_cagr"] = cagr
        except Exception as e:
            logger.debug("US REIT dividend CAGR failed for %s: %s", ticker, e)

        price = data.get("price")
        fast_info = getattr(yf_ticker, "fast_info", None)
        shares = (
            info.get("sharesOutstanding")
            or getattr(fast_info, "shares", None)
            or info.get("impliedSharesOutstanding")
        )

        net_income = _extract_ttm_or_annual(
            qf, fin, ["Net Income Common Stockholders", "Net Income"]
        )
        if qcf is None:
            try:
                qcf = getattr(yf_ticker, "quarterly_cashflow", None)
            except Exception:
                pass
        if acf is None:
            try:
                acf = getattr(yf_ticker, "cashflow", None)
            except Exception:
                pass

        da_rows = [
            "Depreciation And Amortization",
            "Depreciation Amortization Depletion",
            "Depreciation",
        ]
        da_val = _extract_ttm_or_annual(qcf, acf, da_rows)
        if da_val is None:
            da_val = _extract_ttm_or_annual(qf, fin, da_rows)

        annual_dps = info.get("trailingAnnualDividendRate") or info.get("dividendRate")
        if (annual_dps is None or annual_dps <= 0) and price and data.get("dividend_yield"):
            annual_dps = float(price) * (float(data["dividend_yield"]) / 100.0)

        ffo_metrics = compute_us_reit_ffo_metrics(
            price=float(price) if price is not None else None,
            shares=float(shares) if shares is not None else None,
            net_income=net_income,
            depreciation_amortization=da_val,
            annual_dps=float(annual_dps) if annual_dps is not None else None,
        )
        for k, v in ffo_metrics.items():
            if v is not None:
                data[k] = v
    except Exception as e:
        logger.warning("US REIT enrichment failed for %s: %s", ticker, e)


def clean_price_series(closes: "pd.Series") -> Optional["pd.Series"]:
    """Drops non-positive closes and spikes deviating >50% from the rolling median."""
    if closes is None:
        return None
    s = closes.dropna()
    s = s[s > 0]
    if len(s) < 3:
        return s
    median = s.rolling(window=11, center=True, min_periods=1).median()
    ratio = s / median
    return s[(ratio > 0.5) & (ratio < 1.5)]


def compute_dividend_cagr(
    dividends: "pd.Series", years: int = 3, now: Optional[pd.Timestamp] = None
) -> Optional[float]:
    """
    CAGR (%) of trailing-12-month dividends per share: TTM today vs TTM `years` ago.

    Returns None when history is insufficient or the base period paid nothing.
    """
    if dividends is None or len(dividends) == 0:
        return None
    s = dividends.dropna()
    s = s[s > 0]
    if s.empty:
        return None

    end = now if now is not None else pd.Timestamp.now(tz=s.index.tz)
    one_year = pd.DateOffset(years=1)
    past_end = end - pd.DateOffset(years=years)

    if s.index.min() > past_end - one_year + pd.DateOffset(months=1):
        return None  # not enough history

    ttm_now = float(s[(s.index > end - one_year) & (s.index <= end)].sum())
    ttm_past = float(s[(s.index > past_end - one_year) & (s.index <= past_end)].sum())
    if ttm_past <= 0 or ttm_now <= 0:
        return None
    return round(((ttm_now / ttm_past) ** (1 / years) - 1) * 100, 2)

