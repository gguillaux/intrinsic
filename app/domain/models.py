"""
Domain models for financial metrics.
"""
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any, List

@dataclass
class StockMetrics:
    ticker: str
    name: str = ""
    sector: Optional[str] = None
    industry: Optional[str] = None
    price: Optional[float] = None
    market_cap: Optional[float] = None
    p_s: Optional[float] = None
    p_fcf: Optional[float] = None
    pe: Optional[float] = None
    p_a: Optional[float] = None
    p_nwc: Optional[float] = None
    eps: Optional[float] = None
    debt_ebit: Optional[float] = None
    roic: Optional[float] = None
    roa: Optional[float] = None
    roe: Optional[float] = None
    net_margin: Optional[float] = None
    peg: Optional[float] = None
    eps_cagr: Optional[float] = None        # Annual EPS compound growth rate (3y/2y), %
    peg_source: Optional[str] = None        # 'computed' or 'yahoo'
    peg_reason: Optional[str] = None        # Reason if PEG is None (e.g. 'non_positive_growth', 'insufficient_history')
    peg_yahoo: Optional[float] = None       # Raw Yahoo pegRatio (kept for fallback/comparison)
    dividend_yield: Optional[float] = None
    p_vpa: Optional[float] = None
    min_52w: Optional[float] = None
    max_52w: Optional[float] = None
    val_12m: Optional[float] = None
    # FII-specific (Fundamentus)
    segmento: Optional[str] = None
    vp_cota: Optional[float] = None
    ffo_yield: Optional[float] = None
    ffo_cota: Optional[float] = None
    p_ffo: Optional[float] = None
    ffo_payout: Optional[float] = None      # Rend. distribuído / FFO (12m), %
    liquidez: Optional[float] = None        # Average daily traded volume (R$, 2 months)
    cap_rate: Optional[float] = None
    vacancia: Optional[float] = None
    caixa: Optional[float] = None           # Cash as % of total assets
    dy_cagr: Optional[float] = None         # Dividend-per-share CAGR 3y, %
    # Earnings Yield & Magic Formula (Greenblatt)
    earnings_yield: Optional[float] = None   # EPS / price, %
    ebit_ev: Optional[float] = None          # EBIT / Enterprise Value, %
    roc_gb: Optional[float] = None           # EBIT / (NWC + Net PPE), % (Greenblatt ROC)
    magic_rank_ey: Optional[int] = None      # Cross-sectional rank on EBIT/EV (1 = best)
    magic_rank_roc: Optional[int] = None     # Cross-sectional rank on ROC (1 = best)
    magic_score: Optional[int] = None        # magic_rank_ey + magic_rank_roc
    magic_rank: Optional[int] = None         # Final Magic Formula rank (1 = best)
    magic_pct_ey: Optional[float] = None     # Percentile rank on EBIT/EV (0-100, 100 = best)
    magic_pct_roc: Optional[float] = None    # Percentile rank on ROC (0-100, 100 = best)
    magic_pct_score: Optional[float] = None  # Normalized composite average (magic_pct_ey + magic_pct_roc) / 2
    magic_variant: Optional[str] = None    # 'classic' or 'financial'
    fx_rate: Optional[float] = None          # Exchange rate used for cross-currency normalization
    fx_pair: Optional[str] = None          # e.g. 'USD→BRL'
    # Computed / ranking fields
    total_return_12m: Optional[float] = None
    rank_score: Optional[float] = None
    final_rank: Optional[int] = None
    ceiling_price: Optional[float] = None
    volatility_1y: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    # Quality / Anti-value-trap & peer/type classification
    altman_z: Optional[float] = None
    cash_conversion: Optional[float] = None  # FCF / Net Income (%)
    piotroski_score: Optional[int] = None    # 0..9
    sector_rank: Optional[int] = None
    sector_rank_score: Optional[float] = None
    fii_type: Optional[str] = None           # 'tijolo' | 'papel' | 'fof' | 'hibrido'
    # Deep Value, Cash Generation & Risk Engine
    fcf_ev: Optional[float] = None           # TTM FCF / EV (%)
    fcf_ev_3y: Optional[float] = None        # 3y average annual FCF / EV (%)
    fcf_consistency: Optional[str] = None    # e.g. '4/4'
    fcf_positive_years: Optional[int] = None
    fcf_total_years: Optional[int] = None
    sbc_pct_fcf: Optional[float] = None      # Stock-based compensation / FCF (%)
    owner_earnings_ev: Optional[float] = None  # (FCF - SBC) / EV (%)
    shareholder_yield: Optional[float] = None  # (Dividends + Net Buybacks) / Market Cap (%)
    share_dilution_3y: Optional[float] = None  # Annualized share count change (%), negative = buybacks
    interest_coverage: Optional[float] = None  # EBIT / |Interest Expense|
    current_ratio: Optional[float] = None    # Current Assets / Current Liabilities
    p_tbv: Optional[float] = None            # Price / Tangible Book Value
    net_cash_pct_mcap: Optional[float] = None  # (Cash - Debt) / Market Cap (%)
    risk_tier: Optional[str] = None          # 'low' | 'moderate' | 'high'
    risk_flags: Optional[List[str]] = None
    dv_pass: Optional[bool] = None
    dv_rank: Optional[int] = None
    dv_score: Optional[float] = None
    history_4y: Optional[List[Dict[str, Any]]] = None
    # Liquidity, capex quality, FCF stability, refinancing & earnings quality
    adtv: Optional[float] = None             # Avg daily trading volume (trading currency)
    capex_to_da: Optional[float] = None      # |CapEx| / D&A
    fcf_stability: Optional[float] = None    # min(3y annual FCF) / avg(3y annual FCF)
    st_debt_to_cash: Optional[float] = None  # Short-term debt / Cash
    sloan_accruals: Optional[float] = None   # (Net Income - OCF) / Total Assets (%)
    # P0/P1/P2 Deep Value validation, melting-ice-cube, archetype & checklist
    revenue_cagr_3y: Optional[float] = None  # Annualized 2-3y revenue growth (%)
    op_margin_delta: Optional[float] = None  # Latest annual op margin minus prior avg (pp)
    data_completeness: Optional[int] = None  # 0..100%
    dv_archetype: Optional[str] = None       # 'quality'|'net_cash'|'cannibal'|'financial'|'deep_value'
    implied_fcf_growth: Optional[float] = None  # Lightweight Reverse DCF 5y FCF CAGR (%)
    dv_fail_reason: Optional[str] = None
    dv_checklist: Optional[List[Dict[str, Any]]] = None
    # Quality on Sale / Novy-Marx & Quality × Value scoring
    gross_profitability: Optional[float] = None  # Gross Profit / Total Assets (%)
    margin_4y_avg: Optional[float] = None        # 4y average operating margin (%)
    margin_4y_min: Optional[float] = None        # Worst operating margin in 4y history (%)
    margin_stability: Optional[float] = None     # 4y operating margin stability (0..1)
    margin_positive_years: Optional[int] = None  # Years with positive operating margin in 4y history
    normalized_fcf_ev: Optional[float] = None    # Cycle-aware winsorized FCF/EV (%)
    quality_score: Optional[float] = None        # Transparent business quality score (0..100)
    value_score: Optional[float] = None          # Transparent valuation cheapness score (0..100)
    qv_score: Optional[float] = None             # Geometric Quality × Value composite (0..100)

    def to_dict(self) -> Dict[str, Any]:
        """Convert dataclass to standard metrics dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StockMetrics":
        """Instantiate StockMetrics from dictionary, ignoring unexpected keys."""
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)
