"""
Domain Calculations — Pure financial formulas.

All functions in this module are pure: they take inputs and return outputs
with no side effects, no API calls, no database access. This makes them
trivially testable and completely framework-independent.
"""
import math
import re
from typing import List, Dict, Any, Optional, Tuple


# --- PEG Ratio & EPS Growth ---

def compute_eps_cagr(eps_series: List[float], min_years: int = 2) -> Optional[float]:
    """
    Computes compound annual growth rate (CAGR) of EPS across annual periods.

    Args:
        eps_series: List of annual diluted EPS values, sorted chronologically (oldest to newest).
        min_years: Minimum span of years required (default 2, meaning at least 3 annual points).

    Returns:
        Annualized growth rate in percentage (e.g. 15.5 for 15.5%), or None if
        growth cannot be computed (insufficient points, non-positive start/end).
    """
    if not eps_series or len(eps_series) < (min_years + 1):
        return None

    # CAGR is only meaningful over positive earnings
    if any(v <= 0 for v in eps_series):
        return None

    first = eps_series[0]
    last = eps_series[-1]

    years = len(eps_series) - 1
    cagr = ((last / first) ** (1.0 / years) - 1.0) * 100.0
    return round(cagr, 2)


def compute_peg(pe: Optional[float], growth_pct: Optional[float]) -> Tuple[Optional[float], Optional[str]]:
    """
    Computes Peter Lynch PEG ratio = (P/E) / EPS Growth Rate (%).

    Args:
        pe: Trailing Price-to-Earnings ratio.
        growth_pct: Annual EPS growth rate in percent (e.g. 15.0 for 15%).

    Returns:
        Tuple of (peg_ratio, reason_if_none).
    """
    if pe is None or pe <= 0:
        return None, "negative_or_missing_pe"
    if growth_pct is None:
        return None, "insufficient_history"
    if growth_pct <= 0:
        return None, "non_positive_growth"
    if growth_pct < 0.5:
        return None, "growth_near_zero"

    peg = min(round(pe / growth_pct, 2), 50.0)
    return peg, None


# --- ROIC (Return on Invested Capital) ---

def compute_roic(
    ebit: Optional[float],
    tax_rate: Optional[float],
    total_debt: Optional[float],
    equity: Optional[float],
    cash: Optional[float] = 0.0,
    statutory_tax_rate: float = 0.25,
) -> Optional[float]:
    """
    Computes Return on Invested Capital (ROIC) as a percentage.

    Formula:
        NOPAT = EBIT * (1 - effective_tax_rate)
        Invested Capital = Total Debt + Stockholders' Equity - Cash
        ROIC (%) = (NOPAT / Invested Capital) * 100

    Falls back to `statutory_tax_rate` when `tax_rate` is missing or outside [0, 0.60].
    Returns None when required inputs are missing or Invested Capital <= 0.
    """
    if ebit is None or total_debt is None or equity is None:
        return None

    if tax_rate is not None and 0.0 <= tax_rate <= 0.60:
        eff_tax = tax_rate
    else:
        eff_tax = statutory_tax_rate

    nopat = float(ebit) * (1.0 - float(eff_tax))
    invested_capital = float(total_debt) + float(equity) - float(cash or 0.0)
    if invested_capital <= 0:
        return None

    return round((nopat / invested_capital) * 100.0, 2)


# --- Altman Z-Score ---

def compute_altman_z(
    working_capital: Optional[float],
    retained_earnings: Optional[float],
    ebit: Optional[float],
    market_cap: Optional[float],
    total_liabilities: Optional[float],
    revenue: Optional[float],
    total_assets: Optional[float],
) -> Optional[float]:
    """
    Computes the classic Altman Z-Score for public manufacturing/operating firms:
        Z = 1.2*X1 + 1.4*X2 + 3.3*X3 + 0.6*X4 + 1.0*X5
    Returns None if total_assets <= 0 or required inputs are missing.
    """
    if total_assets is None or total_assets <= 0:
        return None
    if any(v is None for v in (working_capital, retained_earnings, ebit, market_cap, total_liabilities, revenue)):
        return None
    ta = float(total_assets)
    x1 = float(working_capital) / ta
    x2 = float(retained_earnings) / ta
    x3 = float(ebit) / ta
    x4 = (float(market_cap) / float(total_liabilities)) if float(total_liabilities) > 0 else 0.0
    x5 = float(revenue) / ta
    return round(1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5, 2)


# --- Quality & Anti-Value-Trap Metrics ---

def compute_cash_conversion(
    fcf: Optional[float],
    net_income: Optional[float],
) -> Optional[float]:
    """
    Cash Conversion Ratio = (Free Cash Flow / Net Income) * 100 (%).
    Returns None when net_income is missing or non-positive.
    """
    if fcf is None or net_income is None or net_income <= 0:
        return None
    return round((float(fcf) / float(net_income)) * 100.0, 1)


def _df_pair(df: Any, keys: Tuple[str, ...]) -> Tuple[Optional[float], Optional[float]]:
    """Returns (current, prior) annual float values for the first matching row key."""
    if df is None or not hasattr(df, "index") or not hasattr(df, "columns") or len(df.columns) < 2:
        return None, None
    for key in keys:
        if key in df.index:
            vals = df.loc[key].dropna()
            if len(vals) >= 2:
                try:
                    return float(vals.iloc[0]), float(vals.iloc[1])
                except (ValueError, TypeError):
                    continue
    return None, None


def compute_piotroski_f_score(
    financials: Any,
    balance_sheet: Any,
    cashflow: Any,
) -> Optional[int]:
    """
    Computes the 9-point Piotroski F-Score (0..9) from 2-year annual DataFrames.
    Returns None if fewer than 5 of the 9 criteria can be evaluated.
    """
    if (
        financials is None
        or balance_sheet is None
        or cashflow is None
        or not hasattr(financials, "columns")
        or not hasattr(balance_sheet, "columns")
        or len(financials.columns) < 2
        or len(balance_sheet.columns) < 2
    ):
        return None

    ni_cur, ni_prev = _df_pair(financials, ("Net Income Common Stockholders", "Net Income"))
    rev_cur, rev_prev = _df_pair(financials, ("Total Revenue", "Operating Revenue"))
    gp_cur, gp_prev = _df_pair(financials, ("Gross Profit",))
    ta_cur, ta_prev = _df_pair(balance_sheet, ("Total Assets",))
    ltd_cur, ltd_prev = _df_pair(balance_sheet, ("Long Term Debt", "Long Term Debt And Capital Lease Obligation"))
    ca_cur, ca_prev = _df_pair(balance_sheet, ("Current Assets",))
    cl_cur, cl_prev = _df_pair(balance_sheet, ("Current Liabilities",))
    sh_cur, sh_prev = _df_pair(
        balance_sheet, ("Ordinary Shares Number", "Share Issued")
    )
    if sh_cur is None:
        sh_cur, sh_prev = _df_pair(financials, ("Diluted Average Shares", "Basic Average Shares"))
    ocf_cur, _ = _df_pair(
        cashflow,
        ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"),
    )

    score = 0
    evaluated = 0

    roa_cur = (ni_cur / ta_cur) if (ni_cur is not None and ta_cur and ta_cur > 0) else None
    roa_prev = (ni_prev / ta_prev) if (ni_prev is not None and ta_prev and ta_prev > 0) else None

    # 1. ROA > 0
    if roa_cur is not None:
        evaluated += 1
        if roa_cur > 0:
            score += 1
    # 2. OCF > 0
    if ocf_cur is not None:
        evaluated += 1
        if ocf_cur > 0:
            score += 1
    # 3. Delta ROA > 0
    if roa_cur is not None and roa_prev is not None:
        evaluated += 1
        if roa_cur > roa_prev:
            score += 1
    # 4. Accruals: OCF > Net Income
    if ocf_cur is not None and ni_cur is not None:
        evaluated += 1
        if ocf_cur > ni_cur:
            score += 1
    # 5. Lower long-term leverage
    if ltd_cur is not None and ltd_prev is not None and ta_cur and ta_prev and ta_cur > 0 and ta_prev > 0:
        evaluated += 1
        if (ltd_cur / ta_cur) <= (ltd_prev / ta_prev):
            score += 1
    # 6. Higher current ratio
    if ca_cur is not None and cl_cur and cl_cur > 0 and ca_prev is not None and cl_prev and cl_prev > 0:
        evaluated += 1
        if (ca_cur / cl_cur) > (ca_prev / cl_prev):
            score += 1
    # 7. No share dilution
    if sh_cur is not None and sh_prev is not None and sh_prev > 0:
        evaluated += 1
        if sh_cur <= sh_prev * 1.005:
            score += 1
    # 8. Higher gross margin
    if gp_cur is not None and gp_prev is not None and rev_cur and rev_prev and rev_cur > 0 and rev_prev > 0:
        evaluated += 1
        if (gp_cur / rev_cur) > (gp_prev / rev_prev):
            score += 1
    # 9. Higher asset turnover
    if rev_cur is not None and rev_prev is not None and ta_cur and ta_prev and ta_cur > 0 and ta_prev > 0:
        evaluated += 1
        if (rev_cur / ta_cur) > (rev_prev / ta_prev):
            score += 1

    if evaluated < 5:
        return None
    return score


def classify_fii_type(item: Dict[str, Any]) -> str:
    """
    Classifies a Brazilian FII into 'papel' | 'fof' | 'hibrido' | 'tijolo'
    from Fundamentus `segmento` and fund `name`.
    """
    text = f"{item.get('segmento') or ''} {item.get('name') or ''}".lower()
    if any(k in text for k in ("fof", "fundo de fundos", "cotas de fi")):
        return "fof"
    if any(k in text for k in ("títulos e val", "titulos e val", "papel", "recebív", "recebiv", "cri", "crédito", "credito", "renda fixa")):
        return "papel"
    if any(k in text for k in ("híbrid", "hibrid", "multiestrat", "misto")):
        return "hibrido"
    return "tijolo"


def calculate_sector_ranking(
    data: List[Dict[str, Any]],
    asset_type: str = "stock",
) -> List[Dict[str, Any]]:
    """
    Assigns peer-relative `sector_rank` and `sector_rank_score` within each `sector`
    without modifying the global `final_rank` / `rank_score`.
    """
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in data:
        item["sector_rank"] = None
        item["sector_rank_score"] = None
        sector = (item.get("sector") or "").strip()
        if not sector:
            continue
        groups.setdefault(sector.lower(), []).append(item)

    for items in groups.values():
        if len(items) == 1:
            items[0]["sector_rank"] = 1
            items[0]["sector_rank_score"] = items[0].get("rank_score")
            continue
        clones = [dict(it) for it in items]
        calculate_ranking(clones, asset_type)
        for orig, clone in zip(items, clones):
            orig["sector_rank"] = clone.get("final_rank")
            orig["sector_rank_score"] = clone.get("rank_score")

    return data


# --- Ceiling Price (Preço Teto) ---

def compute_ceiling_price(
    price: Optional[float],
    dividend_yield: Optional[float],
    ntnb_rate: float,
    spread: float
) -> Optional[float]:
    """
    Computes the ceiling price for a FII based on the Gordon Growth Model variant.

    Formula: ceiling = (price × dividend_yield) / (ntnb_rate + spread)

    Args:
        price: Current market price.
        dividend_yield: Current dividend yield (as percentage, e.g. 8.5).
        ntnb_rate: NTN-B 10Y coupon rate (as percentage, e.g. 6.0).
        spread: Premium spread over NTN-B (as percentage, e.g. 4.0).

    Returns:
        The ceiling price, or None if inputs are insufficient.
    """
    required_yield = ntnb_rate + spread
    if required_yield <= 0 or price is None or dividend_yield is None:
        return None
    return (price * dividend_yield) / required_yield


# --- Total Return ---

def compute_total_return_12m(
    val_12m: Optional[float],
    dividend_yield: Optional[float]
) -> Optional[float]:
    """
    12-month total return of a FII holder (%): price change + distributions yield.

    Returns None when the price change is unknown. A missing DY counts as 0.
    """
    if val_12m is None:
        return None
    return round(val_12m + (dividend_yield or 0.0), 2)


# --- Volatility & Sharpe Ratio (Daily Total Returns) ---

def compute_annualized_volatility(
    daily_closes: List[float],
    daily_dividends: Optional[List[float]] = None,
    min_obs: int = 200,
    trading_days: int = 252,
) -> Optional[float]:
    """
    Computes annualized volatility (%) from daily total-return log returns.

    For each day t >= 1:
        r_t = ln((P_t + D_t) / P_{t-1})
    Annualized volatility (%) = sample_std(r) * sqrt(trading_days) * 100.

    Returns None if fewer than `min_obs` valid price observations are provided
    or if volatility is zero.
    """
    if not daily_closes or len(daily_closes) < min_obs:
        return None

    divs = daily_dividends if (daily_dividends and len(daily_dividends) == len(daily_closes)) else [0.0] * len(daily_closes)

    log_returns: List[float] = []
    for i in range(1, len(daily_closes)):
        prev_p = daily_closes[i - 1]
        curr_p = daily_closes[i]
        div = divs[i] or 0.0
        if prev_p and prev_p > 0 and curr_p and (curr_p + div) > 0:
            log_returns.append(math.log((curr_p + div) / prev_p))

    if len(log_returns) < (min_obs - 1):
        return None

    n = len(log_returns)
    mean_r = sum(log_returns) / n
    variance = sum((r - mean_r) ** 2 for r in log_returns) / (n - 1)
    if variance <= 0:
        return None

    ann_vol_pct = math.sqrt(variance) * math.sqrt(trading_days) * 100.0
    return round(ann_vol_pct, 4)


def compute_sharpe_from_returns(
    daily_closes: List[float],
    daily_dividends: Optional[List[float]] = None,
    rf_annual_pct: float = 10.5,
    annual_return_pct: Optional[float] = None,
    min_obs: int = 200,
    trading_days: int = 252,
) -> Optional[float]:
    """
    Computes the Sharpe Ratio from daily total-return series:
        Sharpe = (AnnualReturn - RiskFreeRate) / AnnualizedVolatility

    If `annual_return_pct` is omitted, it is computed directly from the compounded
    daily total-return series (annualized to `trading_days`).
    """
    vol_pct = compute_annualized_volatility(
        daily_closes, daily_dividends=daily_dividends, min_obs=min_obs, trading_days=trading_days
    )
    if vol_pct is None or vol_pct <= 0:
        return None

    if annual_return_pct is None:
        divs = daily_dividends if (daily_dividends and len(daily_dividends) == len(daily_closes)) else [0.0] * len(daily_closes)
        cum_log = 0.0
        count = 0
        for i in range(1, len(daily_closes)):
            prev_p = daily_closes[i - 1]
            curr_p = daily_closes[i]
            div = divs[i] or 0.0
            if prev_p and prev_p > 0 and curr_p and (curr_p + div) > 0:
                cum_log += math.log((curr_p + div) / prev_p)
                count += 1
        if count == 0:
            return None
        annual_return_pct = (math.exp(cum_log * (trading_days / count)) - 1.0) * 100.0

    return round((annual_return_pct - rf_annual_pct) / vol_pct, 4)


def compute_sharpe_ratio(
    min_52w: Optional[float],
    max_52w: Optional[float],
    annual_return: Optional[float] = None,
    selic_rate: float = 10.5,
    **kwargs: Any
) -> Optional[float]:
    """
    Computes the Sharpe Ratio using Parkinson's High-Low volatility estimator.

    Parkinson Volatility = (1 / (2 × sqrt(ln2))) × ln(High / Low)
    Sharpe = (Return - RiskFreeRate) / Volatility

    Args:
        min_52w: 52-week low price.
        max_52w: 52-week high price.
        annual_return: Annual return (as percentage, e.g. 12.5). For FIIs this is
            the 12-month total return (price change + dividend yield).
        selic_rate: Selic rate (as percentage, e.g. 10.5).

    Returns:
        The Sharpe Ratio, or None if inputs are insufficient.
    """
    if annual_return is None and "val_cagr" in kwargs:
        annual_return = kwargs["val_cagr"]

    if not min_52w or not max_52w or min_52w <= 0 or annual_return is None:
        return None

    ln_hl = math.log(max_52w / min_52w)
    parkinson_volatility = (1 / (2 * math.sqrt(math.log(2)))) * ln_hl

    if parkinson_volatility <= 0:
        return None

    return_decimal = annual_return / 100
    selic_decimal = selic_rate / 100

    return (return_decimal - selic_decimal) / parkinson_volatility


KNOWN_BR_NON_FII_11 = frozenset({
    # B3 Units (equities, not FIIs)
    "TAEE11", "SANB11", "KLBN11", "BPAC11", "ENGI11", "ALUP11",
    "SAPR11", "BRBI11", "IGTI11", "SULA11", "TIET11", "RNEW11",
    # Major B3 ETFs
    "BOVA11", "IVVB11", "SMAL11", "HASH11", "DIVO11", "BOVV11",
    "IMAB11", "IRFM11", "FIXA11", "LFTS11", "GOLD11", "QBTC11",
    "NASD11", "SPXI11", "WRLD11", "TECK11", "FIND11", "MATB11",
    "PIBB11", "B5P211",
})


def is_br_fii(ticker: str, info: Optional[Dict[str, Any]] = None) -> bool:
    """
    Returns True when a Brazilian `*11` ticker is likely a FII/Fiagro/FI-Infra,
    excluding known B3 Units and ETFs (and non-Real-Estate equities when `info` is available).
    """
    clean = (ticker or "").strip().upper().removesuffix(".SA")
    if not clean.endswith("11"):
        return False
    if clean in KNOWN_BR_NON_FII_11:
        return False
    if info:
        quote_type = (info.get("quoteType") or "").upper()
        if quote_type == "ETF":
            return False
        sector = (info.get("sector") or "").strip().lower()
        if sector and "real estate" not in sector:
            return False
    return True


NON_FINANCIAL_OPERATING_PREFIXES = (
    "HAPV", "RDOR", "FLRY", "QUAL", "ODPV", "ONCO", "MATD", "DASA",
)


def is_financial_institution(item: Dict[str, Any]) -> bool:
    """Identifies banks, insurers and financial service companies where debt/EBIT and P/FCF are not applicable."""
    ticker = (item.get("ticker") or "").upper().replace(".SA", "")
    # Healthcare operators are misclassified as "Insurance - Life" on Yahoo Finance
    if any(ticker.startswith(p) for p in NON_FINANCIAL_OPERATING_PREFIXES):
        return False

    industry = (item.get("industry") or "").lower()
    sector = (item.get("sector") or "").lower()
    segmento = (item.get("segmento") or "").lower()

    if any(k in industry for k in ("bank", "insurance", "capital markets", "credit services", "financial conglomerates", "asset management")):
        return True
    if any(k in sector for k in ("financial", "bank", "insurance")):
        return True
    if any(k in segmento for k in ("banco", "financeiro", "segurador", "previdência")):
        return True
    financial_prefixes = (
        "ITUB", "BBDC", "BBAS", "SANB", "BPAC", "BRSR", "BRBI", "ABCB", "BMGB",
        "BBSE", "CXSE", "PSSA", "WIZC", "IRBR", "SAUD", "B3SA", "ITSA", "BRAP"
    )
    if any(ticker.startswith(b) for b in financial_prefixes):
        return True
    return False


# --- Ranking Algorithm ---

# Default ranking weights for stocks (balanced across Valuation 40%, Quality 32%, Solvency 15%, Yield 13%)
# Sum of weights = 1.00
STOCK_RANKING_INDICATORS = [
    {"key": "peg",            "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.10, "neutral_if_missing": True},
    {"key": "p_fcf",          "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.08, "neutral_for_financials": True},
    {"key": "pe",             "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.08},
    {"key": "ebit_ev",        "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.10},
    {"key": "p_a",            "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.04, "neutral_if_missing": True},
    {"key": "debt_ebit",      "filter": lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v), "asc": True,  "weight": 0.15, "neutral_for_financials": True},
    {"key": "roic",           "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.12, "neutral_for_financials": True},
    {"key": "roe",            "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.10},
    {"key": "net_margin",     "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.10},
    {"key": "dividend_yield", "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.13},
]

# FII ranking: recurring cash generation (FFO Yield) leads, followed by P/VP, Sharpe, Dividend Growth, Vacancy, and DY.
# Sum of weights = 1.00
FII_RANKING_INDICATORS = [
    {"key": "ffo_yield",      "filter": lambda v: v is not None and v > 0,            "asc": False, "weight": 0.25},
    {"key": "p_vpa",          "filter": lambda v: v is not None and v > 0,            "asc": True,  "weight": 0.20},
    {"key": "sharpe_ratio",   "filter": lambda v: v is not None,                      "asc": False, "weight": 0.15},
    {"key": "dy_cagr",        "filter": lambda v: v is not None,                      "asc": False, "weight": 0.15},
    {"key": "vacancia",       "filter": lambda v: v is not None and v >= 0,           "asc": True,  "weight": 0.15, "neutral_if_missing": True},
    {"key": "dividend_yield", "filter": lambda v: v is not None and v > 0,            "asc": False, "weight": 0.10},
]

def compute_us_reit_ffo_metrics(
    price: Optional[float],
    shares: Optional[float],
    net_income: Optional[float],
    depreciation_amortization: Optional[float],
    annual_dps: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """
    Approximates FFO-based valuation metrics for US REITs using:
        FFO ≈ Net Income + Depreciation & Amortization

    Returns dict with keys: ffo_cota, p_ffo, ffo_yield, ffo_payout.
    """
    empty: Dict[str, Optional[float]] = {
        "ffo_cota": None,
        "p_ffo": None,
        "ffo_yield": None,
        "ffo_payout": None,
    }
    if (
        price is None
        or shares is None
        or net_income is None
        or price <= 0
        or shares <= 0
    ):
        return empty

    ffo = float(net_income) + float(depreciation_amortization or 0.0)
    ffo_per_share = ffo / float(shares)
    result: Dict[str, Optional[float]] = {
        "ffo_cota": round(ffo_per_share, 4),
        "p_ffo": None,
        "ffo_yield": None,
        "ffo_payout": None,
    }

    if ffo_per_share > 0:
        result["p_ffo"] = round(float(price) / ffo_per_share, 2)
        result["ffo_yield"] = round((ffo_per_share / float(price)) * 100.0, 2)
        if annual_dps is not None and annual_dps > 0:
            result["ffo_payout"] = round((float(annual_dps) / ffo_per_share) * 100.0, 1)

    return result


# US REIT ranking indicators:
# Balanced across cash generation (FFO Yield, P/FCF), valuation (P/VP, P/A),
# balance-sheet safety (Net Debt/EBITDA, FFO Payout), dividend growth (DY CAGR),
# and income (Dividend Yield uncapped — yield traps are flagged visually).
# Sum of weights = 1.00
US_REIT_RANKING_INDICATORS = [
    {"key": "ffo_yield",      "filter": lambda v: v is not None and v > 0,                                                   "asc": False, "weight": 0.25, "neutral_if_missing": True},
    {"key": "p_fcf",          "filter": lambda v: v is not None and v > 0,                                                   "asc": True,  "weight": 0.10, "neutral_if_missing": True},
    {"key": "p_vpa",          "filter": lambda v: v is not None and v > 0,                                                   "asc": True,  "weight": 0.15},
    {"key": "p_a",            "filter": lambda v: v is not None and v > 0,                                                   "asc": True,  "weight": 0.05, "neutral_if_missing": True},
    {"key": "debt_ebit",      "filter": lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v), "asc": True,  "weight": 0.15, "neutral_if_missing": True},
    {"key": "ffo_payout",     "filter": lambda v: v is not None and 0 < v <= 150,                                            "asc": True,  "weight": 0.10, "neutral_if_missing": True},
    {"key": "dy_cagr",        "filter": lambda v: v is not None,                                                             "asc": False, "weight": 0.10, "neutral_if_missing": True},
    {"key": "dividend_yield", "filter": lambda v: v is not None and v > 0,                                                   "asc": False, "weight": 0.10},
]

# FIIs trading less than this (R$/day, 2-month average) are shown but not ranked.
FII_MIN_DAILY_LIQUIDITY = 500_000


# Deep Value + Cash Generation + Safety ranking (Sum of weights = 1.00)
DEEP_VALUE_RANKING_INDICATORS = [
    {"key": "_dv_cash_yield",    "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.30, "neutral_for_financials": True},
    {"key": "fcf_ev_3y",         "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.15, "neutral_for_financials": True, "neutral_if_missing": True},
    {"key": "ebit_ev",           "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.20, "neutral_for_financials": True},
    {"key": "roic",              "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.12, "neutral_for_financials": True},
    {"key": "shareholder_yield", "filter": lambda v: v is not None,                                                       "asc": False, "weight": 0.10, "neutral_if_missing": True},
    {"key": "piotroski_score",   "filter": lambda v: v is not None and isinstance(v, (int, float)),                       "asc": False, "weight": 0.08, "neutral_for_financials": True, "neutral_if_missing": True},
    {"key": "debt_ebit",         "filter": lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v),  "asc": True,  "weight": 0.05, "neutral_for_financials": True},
]

# Acquirer's Multiple + Net Cash + Tangible Book ranking (Sum of weights = 1.00)
ACQUIRER_NET_CASH_INDICATORS = [
    {"key": "ebit_ev",           "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.35, "neutral_for_financials": True},
    {"key": "_dv_cash_yield",    "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.25, "neutral_for_financials": True},
    {"key": "net_cash_pct_mcap", "filter": lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v),  "asc": False, "weight": 0.20, "neutral_for_financials": True, "neutral_if_missing": True},
    {"key": "p_tbv",             "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.10, "neutral_if_missing": True},
    {"key": "piotroski_score",   "filter": lambda v: v is not None and isinstance(v, (int, float)),                       "asc": False, "weight": 0.10, "neutral_for_financials": True, "neutral_if_missing": True},
]

# Banks, Insurers & Financial Holdings Deep Value ranking (Sum of weights = 1.00)
FINANCIAL_DEEP_VALUE_INDICATORS = [
    {"key": "earnings_yield",    "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.35},
    {"key": "roe",               "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.30},
    {"key": "p_vpa",             "filter": lambda v: v is not None and v > 0,                                             "asc": True,  "weight": 0.20, "neutral_if_missing": True},
    {"key": "dividend_yield",    "filter": lambda v: v is not None and v > 0,                                             "asc": False, "weight": 0.15, "neutral_if_missing": True},
]


def dedupe_br_share_classes(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Deduplicates B3 ON/PN/Unit share classes sharing a 4-letter root, keeping
    the class with highest ADTV (then market cap, then PN/Unit preference).
    Non-`.SA` tickers are preserved as-is.
    """
    passthrough: List[Dict[str, Any]] = []
    groups: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for it in items:
        tk = str(it.get("ticker") or "").strip().upper()
        if not tk.endswith(".SA"):
            passthrough.append(it)
            continue
        clean = tk.removesuffix(".SA")
        m = re.match(r"^([A-Z]{4})\d+", clean)
        if not m:
            passthrough.append(it)
            continue
        groups.setdefault(m.group(1), []).append((clean, it))

    best: List[Dict[str, Any]] = []
    for entries in groups.values():
        entries.sort(
            key=lambda pair: (
                float(pair[1].get("adtv") or 0.0),
                float(pair[1].get("market_cap") or 0.0),
                1 if pair[0].endswith(("4", "11")) else 0,
            ),
            reverse=True,
        )
        best.append(entries[0][1])
    return passthrough + best


def compute_implied_fcf_growth_from_yield(
    cash_yield_pct: Optional[float],
    is_br: bool = False,
    years: int = 5,
) -> Optional[float]:
    """
    Lightweight Reverse DCF using only `EV / FCF = 100 / cash_yield_pct`.
    Returns the implied 5-year FCF CAGR (%) with linear fade to terminal g,
    or None if yield is non-positive or outside [-25%, +50%].
    """
    if cash_yield_pct is None or not math.isfinite(cash_yield_pct) or cash_yield_pct <= 0:
        return None
    target_mult = 100.0 / float(cash_yield_pct)
    wacc = 0.145 if is_br else 0.095
    term_g = 0.045 if is_br else 0.025

    def _ev_mult(g: float) -> float:
        pv = 0.0
        fcf = 1.0
        for yr in range(1, years + 1):
            g_yr = g + (term_g - g) * ((yr - 1) / max(years - 1, 1))
            fcf *= (1.0 + g_yr)
            pv += fcf / ((1.0 + wacc) ** yr)
        tv = (fcf * (1.0 + term_g)) / (wacc - term_g)
        return pv + tv / ((1.0 + wacc) ** years)

    low, high = -0.45, 0.50
    if target_mult < _ev_mult(low) or target_mult > _ev_mult(high):
        return None
    for _ in range(36):
        mid = (low + high) / 2.0
        if _ev_mult(mid) < target_mult:
            low = mid
        else:
            high = mid
    return round(((low + high) / 2.0) * 100.0, 1)


def _winsorize_cash_yield(
    cash_val: Optional[float],
    ebit_ev: Optional[float],
) -> Optional[float]:
    """Caps anomalous cash yields (>2x EBIT/EV and >25%) at conservative after-tax EBIT (0.75x)."""
    if cash_val is None or ebit_ev is None or ebit_ev <= 0:
        return cash_val
    if cash_val > max(ebit_ev * 2.0, 25.0):
        return round(ebit_ev * 0.75, 2)
    return cash_val


def _clamp_score(val: Optional[float], lo: float, hi: float) -> Optional[float]:
    """Linearly maps `val` from [lo, hi] to [0, 100], clamped. Supports lo > hi (lower is better)."""
    if val is None or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    if lo == hi:
        return 50.0
    ratio = (float(val) - lo) / (hi - lo)
    return max(0.0, min(100.0, ratio * 100.0))


def _weighted_avg(components: List[Tuple[Optional[float], float]]) -> Optional[float]:
    """Weighted average re-normalized across non-None components."""
    num = 0.0
    den = 0.0
    for score, weight in components:
        if score is not None and math.isfinite(score) and weight > 0:
            num += float(score) * float(weight)
            den += float(weight)
    if den <= 0:
        return None
    return round(num / den, 1)


def assess_risk_and_deep_value(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Evaluates value-trap, accounting, solvency, and valuation-floor checks;
    assigns `risk_tier`, `dv_pass`, `dv_fail_reason`, `dv_archetype`,
    `implied_fcf_growth`, `data_completeness`, 4y margin durability metrics,
    cycle-aware `normalized_fcf_ev`, transparent `quality_score`, `value_score`,
    geometric `qv_score`, and a 6/6 `dv_checklist`.
    """
    is_fin = is_financial_institution(item)
    flags: List[str] = []

    fcf_ev = item.get("fcf_ev")
    fcf_ev_3y = item.get("fcf_ev_3y")
    oe_ev = item.get("owner_earnings_ev")
    ebit_ev = item.get("ebit_ev")
    roic = item.get("roic")
    roe = item.get("roe")
    net_margin = item.get("net_margin")
    gross_prof = item.get("gross_profitability")
    sh_yld = item.get("shareholder_yield")
    fcf_pos = item.get("fcf_positive_years")
    fcf_total = item.get("fcf_total_years")
    sbc_pct = item.get("sbc_pct_fcf")
    ic = item.get("interest_coverage")
    debt_ebit = item.get("debt_ebit")
    cr = item.get("current_ratio")
    dilution = item.get("share_dilution_3y")
    altman_z = item.get("altman_z")
    piotroski = item.get("piotroski_score")
    cash_conv = item.get("cash_conversion")
    capex_to_da = item.get("capex_to_da")
    fcf_stability = item.get("fcf_stability")
    st_debt_to_cash = item.get("st_debt_to_cash")
    sloan_accruals = item.get("sloan_accruals")
    rev_cagr = item.get("revenue_cagr_3y")
    op_margin_delta = item.get("op_margin_delta")
    net_cash_pct = item.get("net_cash_pct_mcap")
    p_tbv = item.get("p_tbv")
    adtv = item.get("adtv")
    is_br = str(item.get("ticker") or "").upper().endswith(".SA")

    negligible_debt = debt_ebit is not None and isinstance(debt_ebit, (int, float)) and math.isfinite(debt_ebit) and debt_ebit <= 0.5
    fake_fcf_anomaly = False
    non_organic_sh_yld = False

    if not is_fin:
        if (fcf_total or 0) >= 3 and (fcf_pos or 0) < 3:
            flags.append("FCF inconsistente")
        if fcf_ev is not None and fcf_ev <= 0:
            flags.append("FCF negativo")
        if (
            (fcf_ev is not None and ebit_ev is not None and ebit_ev > 0 and fcf_ev > max(ebit_ev * 2.0, 25.0))
            or (cash_conv is not None and cash_conv > 250.0 and (fcf_ev or 0) > 25.0)
        ):
            fake_fcf_anomaly = True
            flags.append("FCF anômalo (>2x EBIT)")
        if (
            sh_yld is not None
            and fcf_ev is not None
            and sh_yld > 15.0
            and sh_yld > max(fcf_ev * 1.3, 0.0)
        ):
            non_organic_sh_yld = True
            flags.append("Distribuição > FCF (dívida/extra)")
        if sbc_pct is not None and sbc_pct > 40.0:
            flags.append("SBC > 40% do FCF")
        if (
            fcf_ev is not None
            and fcf_ev_3y is not None
            and fcf_ev > 0
            and fcf_ev_3y > 0
            and fcf_ev > fcf_ev_3y * 1.8
        ):
            flags.append("Pico cíclico (TTM >> 3a)")
        if ic is not None and ic < 4.0 and not negligible_debt:
            flags.append("Cobertura de juros <4x")
        if debt_ebit is not None and isinstance(debt_ebit, (int, float)) and math.isfinite(debt_ebit) and debt_ebit > 2.5:
            flags.append("Alavancagem >2.5x")
        if cr is not None and cr < 1.1:
            cr_stress = (
                (debt_ebit is not None and isinstance(debt_ebit, (int, float)) and math.isfinite(debt_ebit) and debt_ebit > 1.5)
                or (ic is not None and ic < 5.0 and not negligible_debt)
                or (st_debt_to_cash is not None and st_debt_to_cash > 1.0)
                or (debt_ebit is None and ic is None and st_debt_to_cash is None)
            )
            if cr_stress:
                flags.append("Liquidez corrente <1.1x")
        if altman_z is not None and altman_z < 1.8:
            flags.append("Altman Z <1.8")
        if piotroski is not None and piotroski < 5:
            flags.append("Piotroski <5/9")
        if cash_conv is not None and cash_conv < 60.0:
            flags.append("Cash conversion <60%")
        if capex_to_da is not None and capex_to_da < 0.7:
            flags.append("Subinvestimento (CapEx < D&A)")
        if fcf_stability is not None and fcf_stability < 0.25:
            flags.append("FCF volátil (mín << média)")
        if st_debt_to_cash is not None and st_debt_to_cash > 1.0 and (debt_ebit or 0) > 1.0:
            flags.append("Risco refinanciamento (CP > Caixa)")
        if sloan_accruals is not None and sloan_accruals > 10.0:
            flags.append("Accruals elevados (>10%)")
        if rev_cagr is not None and rev_cagr < -5.0:
            flags.append("Receita em queda (<-5%/ano)")
        if op_margin_delta is not None and op_margin_delta < -4.0:
            flags.append("Margem em compressão (<-4pp)")

    if dilution is not None and dilution > 2.0:
        flags.append("Diluição >2%/ano")

    min_adtv_threshold = 500_000.0 if is_br else 1_000_000.0
    if adtv is not None and adtv < min_adtv_threshold:
        flags.append("Baixa liquidez")

    severe_distress = not is_fin and (
        (altman_z is not None and altman_z < 1.8)
        or (ic is not None and ic < 2.0 and not negligible_debt)
        or (debt_ebit is not None and isinstance(debt_ebit, (int, float)) and math.isfinite(debt_ebit) and debt_ebit > 4.0)
        or (fcf_ev is not None and fcf_ev <= 0)
        or (piotroski is not None and piotroski <= 3)
    )

    if len(flags) >= 3 or severe_distress:
        risk_tier = "high"
    elif len(flags) == 0:
        risk_tier = "low"
    else:
        risk_tier = "moderate"

    # 1. 4-year operating margin durability (computed immediately from cached history_4y)
    hist_4y = item.get("history_4y") or []
    margins = [
        float(r["operating_margin"])
        for r in hist_4y
        if isinstance(r, dict) and r.get("operating_margin") is not None and math.isfinite(float(r["operating_margin"]))
    ]
    margin_4y_avg: Optional[float] = None
    margin_4y_min: Optional[float] = None
    margin_stability: Optional[float] = None
    margin_positive_years: Optional[int] = None
    if margins:
        margin_4y_avg = round(sum(margins) / len(margins), 1)
        margin_4y_min = round(min(margins), 1)
        margin_positive_years = sum(1 for m in margins if m > 0)
        if len(margins) >= 2 and margin_4y_avg > 0:
            std = math.sqrt(sum((m - margin_4y_avg) ** 2 for m in margins) / len(margins))
            margin_stability = round(max(0.0, min(1.0, 1.0 - (std / max(margin_4y_avg, 1.0)))), 2)
            if margin_4y_min < 0:
                margin_stability = min(margin_stability, 0.25)
        elif len(margins) >= 2:
            margin_stability = 0.0

    # Data completeness score (0..100%)
    if is_fin:
        core_keys = ("pe", "roe", "p_vpa", "dividend_yield")
    else:
        core_keys = (
            "fcf_ev", "fcf_ev_3y", "ebit_ev", "roic", "debt_ebit",
            "interest_coverage", "current_ratio", "piotroski_score", "altman_z", "cash_conversion",
        )
    present_core = sum(1 for k in core_keys if item.get(k) is not None)
    data_completeness = round((present_core / len(core_keys)) * 100)

    # 2. Cycle-aware winsorized FCF/EV (conservative on peaks, fair on 1y CapEx dips)
    normalized_fcf_ev: Optional[float] = None
    if not is_fin:
        raw_ttm = oe_ev if oe_ev is not None else fcf_ev
        eff_ttm = _winsorize_cash_yield(raw_ttm, ebit_ev)
        eff_3y = _winsorize_cash_yield(fcf_ev_3y, ebit_ev)
        if eff_ttm is not None and eff_3y is not None:
            if eff_ttm > eff_3y and eff_3y > 0:
                normalized_fcf_ev = round(0.35 * eff_ttm + 0.65 * eff_3y, 2)
            elif eff_ttm < eff_3y and (fcf_pos or 0) >= 3 and eff_ttm > 0:
                normalized_fcf_ev = round(0.50 * eff_ttm + 0.50 * eff_3y, 2)
            else:
                normalized_fcf_ev = round(eff_ttm, 2)
        else:
            cand = eff_ttm if eff_ttm is not None else eff_3y
            normalized_fcf_ev = round(cand, 2) if cand is not None else None

    eff_cash = normalized_fcf_ev
    implied_g = compute_implied_fcf_growth_from_yield(eff_cash, is_br=is_br) if not is_fin else None

    # 3. Transparent Quality Score (0..100)
    quality_score: Optional[float] = None
    if is_fin:
        quality_score = _weighted_avg([
            (_clamp_score(roe, 8.0, 22.0), 45.0),
            (_clamp_score(net_margin, 8.0, 28.0), 20.0),
            (_clamp_score(rev_cagr, -5.0, 15.0), 15.0),
            (_clamp_score(dilution, 3.0, -1.5), 20.0),
        ])
    else:
        wacc_base = 13.0 if is_br else 9.0
        roic_spread_s = (
            _clamp_score(min(float(roic), 50.0) - wacc_base, -5.0, 25.0)
            if (roic is not None and isinstance(roic, (int, float)) and math.isfinite(roic))
            else None
        )
        gp_s = _clamp_score(gross_prof, 10.0, 50.0)

        if margins:
            m_avg_s = _clamp_score(margin_4y_avg, 3.0, 25.0)
            m_min_s = _clamp_score(margin_4y_min, 0.0, 15.0)
            m_stab_s = (margin_stability * 100.0) if margin_stability is not None else m_avg_s
            margin_comp = _weighted_avg([(m_avg_s, 0.35), (m_min_s, 0.35), (m_stab_s, 0.30)])
            if margin_comp is not None and margin_4y_min is not None and margin_4y_min < 0:
                margin_comp = round(margin_comp * 0.4, 1)
            margin_weight = 18.0
        else:
            margin_comp = _clamp_score(net_margin, 2.0, 22.0)
            margin_weight = 12.0

        fcf_comp: Optional[float] = None
        if (fcf_total or 0) >= 2:
            pos_pts = ((fcf_pos or 0) / float(fcf_total)) * 100.0
            stab_pts = _clamp_score(fcf_stability, 0.0, 0.85)
            fcf_comp = _weighted_avg([(pos_pts, 0.60), (stab_pts, 0.40)])

        pio_s = _clamp_score(piotroski, 2.0, 8.5)
        bal_s = _weighted_avg([
            (_clamp_score(debt_ebit, 3.5, 0.0), 1.0),
            (100.0 if negligible_debt else _clamp_score(ic, 2.0, 15.0), 1.0),
            (_clamp_score(altman_z, 1.5, 4.5), 1.0),
        ])

        cc_s: Optional[float] = None
        if cash_conv is not None and isinstance(cash_conv, (int, float)) and math.isfinite(cash_conv):
            if cash_conv <= 160.0:
                cc_s = _clamp_score(cash_conv, 30.0, 100.0)
            else:
                over_s = _clamp_score(cash_conv, 280.0, 160.0)
                cc_s = (over_s * 0.6 + 40.0) if over_s is not None else None

        acct_cap_s = _weighted_avg([
            (cc_s, 1.0),
            (_clamp_score(sloan_accruals, 12.0, -4.0), 1.0),
            (_clamp_score(dilution, 4.0, -2.5), 1.0),
            (_clamp_score(sbc_pct, 45.0, 0.0), 1.0),
            (_clamp_score(rev_cagr, -8.0, 14.0), 1.0),
            (_clamp_score(op_margin_delta, -6.0, 4.0), 1.0),
        ])

        quality_score = _weighted_avg([
            (roic_spread_s, 22.0),
            (gp_s, 12.0),
            (margin_comp, margin_weight),
            (fcf_comp, 14.0),
            (pio_s, 10.0),
            (bal_s, 12.0),
            (acct_cap_s, 12.0),
        ])
        if quality_score is not None:
            penalty = 0.0
            if fake_fcf_anomaly:
                penalty += 18.0
            if "Pico cíclico (TTM >> 3a)" in flags:
                penalty += 12.0
            if "FCF volátil (mín << média)" in flags:
                penalty += 8.0
            if "Margem em compressão (<-4pp)" in flags:
                penalty += 8.0
            if "Receita em queda (<-5%/ano)" in flags:
                penalty += 8.0
            quality_score = round(max(0.0, min(100.0, quality_score - penalty)), 1)
            if severe_distress:
                quality_score = min(quality_score, 30.0)

    # 4. Valuation floor (spread over risk-free rate, fair 2pp relief for clean elite compounders)
    dv_fail_reason: Optional[str] = None
    ey_val: Optional[float] = None
    if is_fin:
        ey_val = item.get("earnings_yield")
        if ey_val is None and (item.get("pe") or 0) > 0:
            ey_val = round(100.0 / float(item["pe"]), 2)
        ey_floor = 12.0 if is_br else 9.0
        pvpa = item.get("p_vpa")
        has_basics = (item.get("pe") or 0) > 0 and (roe or 0) >= 12.0
        meets_floor = (ey_val or 0.0) >= ey_floor and (pvpa is None or pvpa <= 1.8)
        dv_pass = risk_tier in ("low", "moderate") and has_basics and meets_floor
        if not dv_pass:
            if risk_tier == "high":
                dv_fail_reason = "Risco alto"
            elif has_basics and not meets_floor:
                dv_fail_reason = "Múltiplo caro (sem prêmio sobre Rf)"
            else:
                dv_fail_reason = "Dados insuficientes"
    else:
        fcf_floor = 10.0 if is_br else 7.0
        ebit_floor = 13.0 if is_br else 10.0
        if (
            (quality_score or 0.0) >= 70.0
            and risk_tier == "low"
            and (roic or 0.0) >= 15.0
            and not fake_fcf_anomaly
        ):
            fcf_floor -= 2.0
            ebit_floor -= 2.0
        has_basics = (eff_cash is not None and eff_cash > 0) and ((ebit_ev or 0) > 0)
        meets_floor = ((eff_cash or 0.0) >= fcf_floor) or ((ebit_ev or 0.0) >= ebit_floor)
        dv_pass = risk_tier in ("low", "moderate") and has_basics and meets_floor
        if not dv_pass:
            if risk_tier == "high":
                dv_fail_reason = "Risco alto"
            elif has_basics and not meets_floor:
                dv_fail_reason = "Múltiplo caro (sem prêmio sobre Rf)"
            else:
                dv_fail_reason = "Dados insuficientes"

    # 5. Transparent Value Score (0..100) & geometric Q×V Score (0..100)
    value_score: Optional[float] = None
    if is_fin:
        br_s = 3.0 if is_br else 0.0
        dy_hi = 12.0 if is_br else 10.0
        value_score = _weighted_avg([
            (_clamp_score(ey_val, 6.0 + br_s, 18.0 + br_s), 45.0),
            (_clamp_score(item.get("p_vpa"), 2.4, 0.7), 35.0),
            (_clamp_score(item.get("dividend_yield"), 2.0, dy_hi), 20.0),
        ])
    else:
        br_shift = 3.0 if is_br else 0.0
        org_sh_yld = (
            min(float(sh_yld), max(0.0, float(normalized_fcf_ev or 0.0)))
            if (non_organic_sh_yld and sh_yld is not None)
            else sh_yld
        )
        nc_s = _clamp_score(net_cash_pct, -30.0, 35.0)
        tbv_s = _clamp_score(p_tbv, 4.0, 0.8) if (p_tbv is not None and p_tbv > 0) else None
        asset_cands = [s for s in (nc_s, tbv_s) if s is not None]
        asset_cushion = max(asset_cands) if asset_cands else None
        value_score = _weighted_avg([
            (_clamp_score(normalized_fcf_ev, 3.0 + br_shift, 15.0 + br_shift), 35.0),
            (_clamp_score(ebit_ev, 5.0 + br_shift, 20.0 + br_shift), 30.0),
            (_clamp_score(implied_g, 15.0, -5.0), 20.0),
            (_clamp_score(org_sh_yld, 0.0, 10.0 + br_shift * 0.5), 10.0),
            (asset_cushion, 5.0),
        ])

    qv_score: Optional[float] = None
    if quality_score is not None and value_score is not None:
        qv_score = round((max(0.0, quality_score) ** 0.55) * (max(0.0, value_score) ** 0.45), 1)

    # 6. Deep Value Archetype tag (stricter Quality on Sale gate)
    archetype: Optional[str] = None
    if dv_pass:
        margin_ok = (not margins) or (
            margin_4y_min is not None
            and margin_4y_min >= 5.0
            and margin_4y_avg is not None
            and margin_4y_avg >= 8.0
            and margin_positive_years == len(margins)
        )
        quality_clean = (
            not fake_fcf_anomaly
            and "Pico cíclico (TTM >> 3a)" not in flags
            and "FCF volátil (mín << média)" not in flags
        )
        if is_fin:
            archetype = "financial"
        elif (net_cash_pct or 0.0) >= 25.0 and (p_tbv is None or p_tbv <= 1.2):
            archetype = "net_cash"
        elif (sh_yld or 0.0) >= 8.0 and not non_organic_sh_yld and (dilution is not None and dilution <= -1.0) and (debt_ebit is None or debt_ebit <= 1.5):
            archetype = "cannibal"
        elif (
            (quality_score or 0.0) >= 65.0
            and (roic or 0.0) >= 15.0
            and (fcf_pos or 0) >= 3
            and (piotroski is None or piotroski >= 6)
            and margin_ok
            and quality_clean
        ):
            archetype = "quality"
        else:
            archetype = "deep_value"

    # 6/6 Pre-Buy Checklist
    def _chk(label: str, cond: Optional[bool], detail: str) -> Dict[str, Any]:
        return {"label": label, "passed": cond, "detail": detail}

    if is_fin:
        c1 = _chk("Rentabilidade (ROE ≥12%)", (roe or 0) >= 12.0 if roe is not None else None, f"ROE {roe}%" if roe is not None else "N/D")
        c2 = _chk("Sem diluição (>2%/a)", dilution <= 2.0 if dilution is not None else None, f"{dilution:.2f}%/ano" if dilution is not None else "N/D")
        c3 = _chk("P/VP razoável (≤1.8x)", item["p_vpa"] <= 1.8 if item.get("p_vpa") is not None else None, f"P/VP {item.get('p_vpa')}" if item.get("p_vpa") is not None else "N/D")
        c4 = _chk("Liquidez adequada", adtv >= min_adtv_threshold if adtv is not None else None, f"ADTV {adtv:,.0f}" if adtv is not None else "N/D")
        c5 = _chk("Receita estável/crescente", rev_cagr >= -5.0 if rev_cagr is not None else None, f"{rev_cagr:.1f}%/ano" if rev_cagr is not None else "N/D")
        c6 = _chk("Preço com prêmio s/ Rf", meets_floor, f"E/P ≥ {12 if is_br else 9}%")
    else:
        c1 = _chk(
            "Caixa recorrente (3a+)",
            (fcf_pos >= 3 and not fake_fcf_anomaly) if (fcf_total or 0) >= 3 else (eff_cash > 0 if eff_cash is not None else None),
            f"{item.get('fcf_consistency') or '-'}" + (" (anômalo)" if fake_fcf_anomaly else ""),
        )
        c2 = _chk(
            "Orgânico / sem diluição",
            ((dilution is None or dilution <= 2.0) and (sbc_pct is None or sbc_pct <= 40.0) and not non_organic_sh_yld)
            if any(v is not None for v in (dilution, sbc_pct, sh_yld)) else None,
            f"Dil. {dilution if dilution is not None else '-'}% · SBC {sbc_pct if sbc_pct is not None else '-'}%",
        )
        c3 = _chk(
            "Balanço sólido",
            not severe_distress and (debt_ebit is None or debt_ebit <= 2.5) and (ic is None or ic >= 4.0 or negligible_debt),
            f"Dív/EBITDA {debt_ebit if debt_ebit is not None else '-'}x · Cob. {ic if ic is not None else '-'}x",
        )
        c4 = _chk(
            "Receita & margem estáveis",
            ((rev_cagr is None or rev_cagr >= -5.0) and (op_margin_delta is None or op_margin_delta >= -4.0))
            if (rev_cagr is not None or op_margin_delta is not None) else None,
            f"Rev {rev_cagr if rev_cagr is not None else '-'}% · ΔMrg {op_margin_delta if op_margin_delta is not None else '-'}pp",
        )
        c5 = _chk(
            "Contabilidade limpa",
            ((piotroski is None or piotroski >= 5) and (sloan_accruals is None or sloan_accruals <= 10.0) and (cash_conv is None or cash_conv >= 60.0))
            if any(v is not None for v in (piotroski, sloan_accruals, cash_conv)) else None,
            f"F {piotroski if piotroski is not None else '-'}/9 · Sloan {sloan_accruals if sloan_accruals is not None else '-'}%",
        )
        c6 = _chk(
            "Preço com margem s/ Rf",
            meets_floor,
            f"FCF Norm {eff_cash if eff_cash is not None else '-'}% · EBIT/EV {ebit_ev if ebit_ev is not None else '-'}%",
        )

    item["risk_flags"] = flags
    item["risk_tier"] = risk_tier
    item["dv_pass"] = bool(dv_pass)
    item["dv_fail_reason"] = dv_fail_reason
    item["dv_archetype"] = archetype
    item["implied_fcf_growth"] = implied_g
    item["data_completeness"] = data_completeness
    item["dv_checklist"] = [c1, c2, c3, c4, c5, c6]
    item["margin_4y_avg"] = margin_4y_avg
    item["margin_4y_min"] = margin_4y_min
    item["margin_stability"] = margin_stability
    item["margin_positive_years"] = margin_positive_years
    item["normalized_fcf_ev"] = normalized_fcf_ev
    item["quality_score"] = quality_score
    item["value_score"] = value_score
    item["qv_score"] = qv_score
    return item


def _score_indicators(data: List[Dict[str, Any]], indicators: List[Dict[str, Any]]) -> None:
    """Computes position-based weighted `rank_score` in place on `data`."""
    for item in data:
        item['rank_score'] = 0.0

    for indicator in indicators:
        key = indicator['key']
        valid_items = []
        invalid_items = []
        neutral_items = []

        for item in data:
            if indicator.get('neutral_for_financials') and is_financial_institution(item):
                neutral_items.append(item)
                continue

            value = item.get(key)
            if value is not None and indicator['filter'](value):
                valid_items.append(item)
            else:
                if indicator.get('neutral_if_missing', False):
                    neutral_items.append(item)
                else:
                    invalid_items.append(item)

        valid_items.sort(key=lambda x: x.get(key, 0), reverse=not indicator['asc'])

        i = 0
        n_valid = len(valid_items)
        while i < n_valid:
            j = i
            val_i = valid_items[i].get(key)
            while j < n_valid and valid_items[j].get(key) == val_i:
                j += 1
            avg_rank = ((i + 1) + j) / 2.0
            for k in range(i, j):
                valid_items[k]['rank_score'] += avg_rank * indicator['weight']
            i = j

        neutral_score = ((len(valid_items) + 1) / 2.0) * indicator['weight']
        for item in neutral_items:
            item['rank_score'] += neutral_score

        penalty = (len(valid_items) + 1) * indicator['weight']
        for item in invalid_items:
            item['rank_score'] += penalty


def calculate_ranking(data: List[Dict[str, Any]], asset_type: str) -> List[Dict[str, Any]]:
    """
    Applies a multi-indicator ranking algorithm to a list of asset metrics.

    Each indicator sorts the assets and assigns position-based scores multiplied
    by the indicator's weight. Lower total score = better rank.

    Args:
        data: List of metric dictionaries.
        asset_type: 'stock', 'reit', or 'us_reit'.

    Returns:
        The same list with 'rank_score' and 'final_rank' fields populated.
    """
    if asset_type in ('stock', 'stocks'):
        indicators = STOCK_RANKING_INDICATORS
    elif asset_type in ('reit', 'fiis', 'br_fii'):
        indicators = FII_RANKING_INDICATORS
    elif asset_type in ('us_reit', 'us_reits'):
        indicators = US_REIT_RANKING_INDICATORS
    else:
        return data

    _score_indicators(data, indicators)

    # Assign final ranks with deterministic tie-breaking
    sorted_by_score = sorted(
        data,
        key=lambda x: (
            x.get('rank_score') if x.get('rank_score') is not None else float('inf'),
            -(x.get('ebit_ev') or x.get('ffo_yield') or x.get('dividend_yield') or 0.0),
            x.get('ticker', '')
        )
    )
    for position, item in enumerate(sorted_by_score):
        item['final_rank'] = position + 1
        item['rank_score'] = round(item['rank_score'], 2)

    return data


def apply_deep_value_ranking(
    data: List[Dict[str, Any]],
    strategy: str = "deep_value",
) -> List[Dict[str, Any]]:
    """
    Assesses risk/value-trap flags, computes Quality/Value/Q×V scores, and sets
    `dv_rank` / `dv_score` without mutating `final_rank` or `rank_score`.

    Supported strategies: 'deep_value', 'acquirer', 'quality_value'.
    Passing (`dv_pass=True`) items are ranked 1..K, followed by non-passing items K+1..N.
    """
    if not data:
        return data

    eff_strategy = (strategy or "deep_value").strip().lower()
    if eff_strategy not in ("deep_value", "acquirer", "quality_value"):
        eff_strategy = "deep_value"

    for item in data:
        assess_risk_and_deep_value(item)
        item["dv_rank"] = None
        item["dv_score"] = None

    if eff_strategy == "quality_value":
        def _qv_sort_key(it: Dict[str, Any]):
            qv = float(it["qv_score"]) if it.get("qv_score") is not None else -1.0
            qs = float(it["quality_score"]) if it.get("quality_score") is not None else -1.0
            tie = (
                it.get("normalized_fcf_ev")
                or it.get("ebit_ev")
                or it.get("earnings_yield")
                or (100.0 / it["pe"] if it.get("pe") and it["pe"] > 0 else 0.0)
                or 0.0
            )
            return (-qv, -qs, -float(tie), it.get("ticker", ""))

        tier1 = sorted(
            [it for it in data if it.get("dv_pass") is True and (it.get("quality_score") or 0.0) >= 60.0],
            key=_qv_sort_key,
        )
        tier2 = sorted(
            [it for it in data if it.get("dv_pass") is True and (it.get("quality_score") or 0.0) < 60.0],
            key=_qv_sort_key,
        )
        tier3 = sorted(
            [it for it in data if it.get("dv_pass") is not True],
            key=_qv_sort_key,
        )
        for idx, orig in enumerate(tier1 + tier2 + tier3):
            orig["dv_rank"] = idx + 1
            qv_val = float(orig["qv_score"]) if orig.get("qv_score") is not None else 0.0
            orig["dv_score"] = round(max(0.0, min(100.0, 100.0 - qv_val)), 2)
        return data

    indicators = (
        ACQUIRER_NET_CASH_INDICATORS
        if eff_strategy == "acquirer"
        else DEEP_VALUE_RANKING_INDICATORS
    )

    def _rank_subset(items: List[Dict[str, Any]], start_rank: int) -> None:
        if not items:
            return

        non_fin = [it for it in items if not is_financial_institution(it)]
        fin_grp = [it for it in items if is_financial_institution(it)]

        def _score_subgroup(sub: List[Dict[str, Any]], sub_indicators: List[Dict[str, Any]], is_financial: bool):
            if not sub:
                return []
            clones: List[Dict[str, Any]] = []
            for it in sub:
                c = dict(it)
                if is_financial:
                    if c.get("earnings_yield") is None and c.get("pe") and c["pe"] > 0:
                        c["earnings_yield"] = round(100.0 / float(c["pe"]), 2)
                else:
                    norm_cy = it.get("normalized_fcf_ev")
                    oe = it.get("owner_earnings_ev")
                    f3 = it.get("fcf_ev_3y")
                    f1 = it.get("fcf_ev")
                    ebit_ev_val = it.get("ebit_ev")
                    if norm_cy is not None:
                        cy = norm_cy
                    else:
                        raw_cy = oe if oe is not None else (f3 if f3 is not None else f1)
                        cy = _winsorize_cash_yield(raw_cy, ebit_ev_val)
                    c["_dv_cash_yield"] = cy
                    if f3 is not None:
                        c["fcf_ev_3y"] = _winsorize_cash_yield(f3, ebit_ev_val)
                    if c.get("roic") is not None and isinstance(c["roic"], (int, float)) and math.isfinite(c["roic"]):
                        c["roic"] = min(float(c["roic"]), 60.0)
                    # Cap debt-funded / extraordinary shareholder yield at organic cash yield
                    sh_val = c.get("shareholder_yield")
                    if sh_val is not None and sh_val > 15.0 and sh_val > max((f1 or 0.0) * 1.3, 0.0):
                        c["shareholder_yield"] = round(max(0.0, cy or 0.0), 2)
                clones.append(c)
            _score_indicators(clones, sub_indicators)
            n = len(sub)
            out = []
            for orig, clone in zip(sub, clones):
                raw_score = float(clone.get("rank_score") or 0.0)
                # Normalize subgroup score into [0, 100] (0 = best, 100 = worst)
                norm_score = ((raw_score - 1.0) / (n - 1)) * 100.0 if n > 1 else 0.0
                norm_score = max(0.0, min(100.0, norm_score))
                tie_metric = (
                    (orig.get("earnings_yield") or (100.0 / orig["pe"] if orig.get("pe") and orig["pe"] > 0 else 0.0))
                    if is_financial
                    else (orig.get("normalized_fcf_ev") or orig.get("owner_earnings_ev") or orig.get("fcf_ev_3y") or orig.get("fcf_ev") or orig.get("ebit_ev") or 0.0)
                )
                out.append((orig, norm_score, raw_score, tie_metric))
            return out

        scored = _score_subgroup(non_fin, indicators, False) + _score_subgroup(
            fin_grp, FINANCIAL_DEEP_VALUE_INDICATORS, True
        )
        scored.sort(
            key=lambda p: (
                round(p[1], 4),
                -float(p[3] or 0.0),
                p[0].get("ticker", ""),
            )
        )
        for idx, (orig, norm_score, _raw_score, _tie) in enumerate(scored):
            orig["dv_rank"] = start_rank + idx
            orig["dv_score"] = round(norm_score, 2)

    passing = [it for it in data if it.get("dv_pass") is True]
    failing = [it for it in data if it.get("dv_pass") is not True]
    _rank_subset(passing, 1)
    _rank_subset(failing, len(passing) + 1)
    return data


def enrich_fii_metrics(
    data: List[Dict[str, Any]],
    ntnb_rate: float = 6.0,
    spread: float = 4.0,
    selic_rate: float = 10.5,
    min_liquidity: float = FII_MIN_DAILY_LIQUIDITY,
) -> List[Dict[str, Any]]:
    """
    Enriches FII metric dicts with computed fields (ceiling_price,
    total_return_12m, sharpe_ratio) and then applies ranking.

    FIIs with known daily liquidity below `min_liquidity` are kept in the
    output but excluded from the ranking (final_rank/rank_score = None).

    Args:
        data: List of FII metric dictionaries.
        ntnb_rate: NTN-B coupon rate (%).
        spread: Premium spread (%).
        selic_rate: Selic rate (%).
        min_liquidity: Minimum average daily traded volume (R$) to be ranked.

    Returns:
        The enriched and ranked list.
    """
    for item in data:
        item['fii_type'] = classify_fii_type(item)
        item['ceiling_price'] = compute_ceiling_price(
            item.get('price'), item.get('dividend_yield'), ntnb_rate, spread
        )
        item['total_return_12m'] = compute_total_return_12m(
            item.get('val_12m'), item.get('dividend_yield')
        )
        vol_1y = item.get('volatility_1y')
        if vol_1y is not None and vol_1y > 0 and item['total_return_12m'] is not None:
            item['sharpe_ratio'] = round((item['total_return_12m'] - selic_rate) / vol_1y, 4)
        else:
            item['sharpe_ratio'] = compute_sharpe_ratio(
                item.get('min_52w'), item.get('max_52w'), item['total_return_12m'], selic_rate
            )

    def is_liquid(item: Dict[str, Any]) -> bool:
        liquidity = item.get('liquidez')
        return liquidity is None or liquidity >= min_liquidity

    rankable = [item for item in data if is_liquid(item)]
    calculate_ranking(rankable, 'reit')
    for item in data:
        if not is_liquid(item):
            item['rank_score'] = None
            item['final_rank'] = None
    return data


def apply_magic_formula(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Computes cross-sectional Joel Greenblatt Magic Formula ranking for a list of stocks,
    supporting both standard industrial companies and a financial institution variant.

    1. Classic Variant (Industrials / Services):
       - Yield metric: EBIT / Enterprise Value (ebit_ev > 0)
       - Quality metric: Return on Capital (roc_gb > 0 = EBIT / (NWC + Net PPE))
       - Assigned magic_variant = 'classic'

    2. Financial Variant (Banks, Insurers, Financial Services):
       - As EV and NWC are economically distorted for financial firms, uses:
         - Yield metric: Earnings Yield (EPS / Price = 1 / P/E, > 0)
         - Quality metric: Return on Equity (ROE, > 0)
       - Assigned magic_variant = 'financial'

    3. Unified Ranking:
       - Ranks within respective peer group to obtain percentile scores (0 to 100).
       - Merges both groups by composite percentile score (magic_pct_score descending).
       - Assigns unified 1..N magic_rank across all eligible stocks.
    """
    for item in data:
        item['magic_rank_ey'] = None
        item['magic_rank_roc'] = None
        item['magic_score'] = None
        item['magic_rank'] = None
        item['magic_pct_ey'] = None
        item['magic_pct_roc'] = None
        item['magic_pct_score'] = None
        item['magic_variant'] = None

    classic_group: List[Tuple[Dict[str, Any], float, float]] = []
    financial_group: List[Tuple[Dict[str, Any], float, float]] = []

    for item in data:
        if is_financial_institution(item):
            ey = item.get('earnings_yield')
            if ey is None and item.get('pe') is not None and item.get('pe') > 0:
                ey = round(100.0 / float(item['pe']), 2)
            qual = item.get('roe')
            if ey is not None and ey > 0 and qual is not None and qual > 0:
                financial_group.append((item, float(ey), float(qual)))
        else:
            ey = item.get('ebit_ev')
            qual = item.get('roc_gb')
            if ey is not None and ey > 0 and qual is not None and qual > 0:
                classic_group.append((item, float(ey), float(qual)))

    if not classic_group and not financial_group:
        return data

    def _rank_group(group: List[Tuple[Dict[str, Any], float, float]], variant_name: str) -> None:
        n = len(group)
        # Rank by Yield descending
        sorted_ey = sorted(group, key=lambda x: x[1], reverse=True)
        curr_rank = 1
        for i, (item, ey, qual) in enumerate(sorted_ey):
            if i > 0 and ey < sorted_ey[i - 1][1]:
                curr_rank = i + 1
            item['magic_rank_ey'] = curr_rank

        # Rank by Quality descending
        sorted_qual = sorted(group, key=lambda x: x[2], reverse=True)
        curr_rank = 1
        for i, (item, ey, qual) in enumerate(sorted_qual):
            if i > 0 and qual < sorted_qual[i - 1][2]:
                curr_rank = i + 1
            item['magic_rank_roc'] = curr_rank

        for item, ey, qual in group:
            item['magic_variant'] = variant_name
            item['magic_score'] = item['magic_rank_ey'] + item['magic_rank_roc']
            if n > 1:
                pct_ey_raw = 100.0 * (1.0 - (item['magic_rank_ey'] - 1) / (n - 1))
                pct_qual_raw = 100.0 * (1.0 - (item['magic_rank_roc'] - 1) / (n - 1))
            else:
                pct_ey_raw = 100.0
                pct_qual_raw = 100.0
            item['magic_pct_ey'] = round(pct_ey_raw, 1)
            item['magic_pct_roc'] = round(pct_qual_raw, 1)
            item['magic_pct_score'] = round((pct_ey_raw + pct_qual_raw) / 2.0, 1)
            item['_magic_ey_val'] = ey
            item['_magic_qual_val'] = qual

    if classic_group:
        _rank_group(classic_group, 'classic')
    if financial_group:
        _rank_group(financial_group, 'financial')

    all_eligible = [t[0] for t in classic_group] + [t[0] for t in financial_group]

    # Sort unified list: higher magic_pct_score is better.
    # Ties broken by: higher magic_pct_ey, then higher raw yield value, then higher raw quality value
    sorted_final = sorted(
        all_eligible,
        key=lambda x: (
            -(x.get('magic_pct_score') or 0),
            -(x.get('magic_pct_ey') or 0),
            -(x.get('_magic_ey_val') or 0),
            -(x.get('_magic_qual_val') or 0),
        )
    )

    curr_rank = 1
    for i, item in enumerate(sorted_final):
        if i > 0 and (
            item.get('magic_pct_score'),
            item.get('magic_pct_ey'),
            item.get('_magic_ey_val'),
            item.get('_magic_qual_val'),
        ) != (
            sorted_final[i - 1].get('magic_pct_score'),
            sorted_final[i - 1].get('magic_pct_ey'),
            sorted_final[i - 1].get('_magic_ey_val'),
            sorted_final[i - 1].get('_magic_qual_val'),
        ):
            curr_rank = i + 1
        item['magic_rank'] = curr_rank

    for item in all_eligible:
        item.pop('_magic_ey_val', None)
        item.pop('_magic_qual_val', None)

    return data

