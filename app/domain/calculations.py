"""
Domain Calculations — Pure financial formulas.

All functions in this module are pure: they take inputs and return outputs
with no side effects, no API calls, no database access. This makes them
trivially testable and completely framework-independent.
"""
import math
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
    if required_yield == 0 or price is None or dividend_yield is None:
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


def is_financial_institution(item: Dict[str, Any]) -> bool:
    """Identifies banks, insurers and financial service companies where debt/EBIT and P/FCF are not applicable."""
    industry = (item.get("industry") or "").lower()
    sector = (item.get("sector") or "").lower()
    segmento = (item.get("segmento") or "").lower()
    ticker = (item.get("ticker") or "").upper().replace(".SA", "")

    if any(k in industry for k in ("bank", "insurance", "capital markets", "credit services", "financial conglomerates", "asset management")):
        return True
    if any(k in sector for k in ("financial", "bank", "insurance")):
        return True
    if any(k in segmento for k in ("banco", "financeiro", "segurador", "previdência")):
        return True
    financial_prefixes = (
        "ITUB", "BBDC", "BBAS", "SANB", "BPAC", "BRSR", "BRBI", "ABCB", "BMGB",
        "BBSE", "CXSE", "PSSA", "WIZC", "IRBR", "SAUD", "B3SA"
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
    {"key": "debt_ebit",      "filter": lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v) and v >= 0, "asc": True,  "weight": 0.15, "neutral_if_missing": True},
    {"key": "ffo_payout",     "filter": lambda v: v is not None and 0 < v <= 150,                                            "asc": True,  "weight": 0.10, "neutral_if_missing": True},
    {"key": "dy_cagr",        "filter": lambda v: v is not None,                                                             "asc": False, "weight": 0.10, "neutral_if_missing": True},
    {"key": "dividend_yield", "filter": lambda v: v is not None and v > 0,                                                   "asc": False, "weight": 0.10},
]

# FIIs trading less than this (R$/day, 2-month average) are shown but not ranked.
FII_MIN_DAILY_LIQUIDITY = 500_000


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

    # Initialize scores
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

        # Sort valid items by indicator value
        valid_items.sort(key=lambda x: x.get(key, 0), reverse=not indicator['asc'])

        # Assign position-based scores with fair average rank for ties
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

        # Impute neutral midpoint rank for neutral items
        neutral_score = ((len(valid_items) + 1) / 2.0) * indicator['weight']
        for item in neutral_items:
            item['rank_score'] += neutral_score

        # Penalty for invalid items
        penalty = (len(valid_items) + 1) * indicator['weight']
        for item in invalid_items:
            item['rank_score'] += penalty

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

