"""
Portfolio Mode & Daily Metric Snapshot History Service.

Stores optional position sizes (`quantity`, `avg_price`) locally in SQLite
(`PortfolioPosition`) and aggregates live cached metrics into:
  - Unrealized P&L & Yield on Cost (YoC)
  - Projected annual dividend income (BRL & USD consolidated)
  - Currency (BRL vs. USD), asset-class, and sector/segment allocations
Also exposes chronological `MetricSnapshot` history per ticker.
"""
import datetime
import json
import logging
from typing import Any, Dict, List, Optional

from ..domain.calculations import assess_risk_and_deep_value, is_br_fii
from ..models import MetricSnapshot, ParsedMetricsCache, PortfolioPosition
from ..providers.yfinance_provider import get_fx_rate

logger = logging.getLogger(__name__)

_VALID_ASSET_CLASSES = {"br-stocks", "us-stocks", "br-fiis", "us-reits"}
_FALLBACK_USD_BRL = 5.50


def _normalize_position_ticker(ticker: str, asset_class: Optional[str]) -> tuple[str, str, str]:
    raw = (ticker or "").strip().upper()
    if not raw:
        raise ValueError("Ticker is required.")

    cls = (asset_class or "").strip().lower()
    if cls not in _VALID_ASSET_CLASSES:
        if raw.endswith(".SA"):
            cls = "br-fiis" if is_br_fii(raw) else "br-stocks"
        elif raw[-1:].isdigit() and len(raw) >= 5:
            cls = "br-fiis" if is_br_fii(raw) else "br-stocks"
        else:
            cls = "us-stocks"

    is_br = cls in ("br-stocks", "br-fiis")
    market = "BR" if is_br else "US"
    norm_ticker = raw if (not is_br or raw.endswith(".SA")) else f"{raw}.SA"
    if not is_br:
        norm_ticker = norm_ticker.replace(".", "-")
    return norm_ticker, market, cls


def upsert_position(
    ticker: str,
    quantity: float,
    avg_price: float,
    asset_class: Optional[str] = None,
) -> Dict[str, Any]:
    """Creates or updates a portfolio position."""
    if quantity is None or float(quantity) <= 0:
        raise ValueError("Quantity must be greater than 0.")
    if avg_price is None or float(avg_price) < 0:
        raise ValueError("Average price must be >= 0.")

    norm_ticker, market, cls = _normalize_position_ticker(ticker, asset_class)
    now = datetime.datetime.now()
    PortfolioPosition.replace(
        ticker=norm_ticker,
        market=market,
        asset_class=cls,
        quantity=float(quantity),
        avg_price=float(avg_price),
        updated_at=now,
    ).execute()
    return {
        "ticker": norm_ticker,
        "market": market,
        "asset_class": cls,
        "quantity": float(quantity),
        "avg_price": float(avg_price),
        "updated_at": now.isoformat(),
    }


def delete_position(ticker: str) -> bool:
    """Deletes a portfolio position by ticker (with or without `.SA`)."""
    raw = (ticker or "").strip().upper()
    candidates = [raw]
    if not raw.endswith(".SA"):
        candidates.append(f"{raw}.SA")
    else:
        candidates.append(raw.removesuffix(".SA"))
    deleted = PortfolioPosition.delete().where(PortfolioPosition.ticker.in_(candidates)).execute()
    return deleted > 0


def get_portfolio_summary() -> Dict[str, Any]:
    """Computes consolidated portfolio metrics from SQLite positions and cached prices."""
    positions = list(PortfolioPosition.select().order_by(PortfolioPosition.ticker.asc()))
    if not positions:
        return {
            "positions": [],
            "fx_usd_brl": _FALLBACK_USD_BRL,
            "total_brl": 0.0,
            "total_usd": 0.0,
            "consolidated_brl": 0.0,
            "total_cost_brl": 0.0,
            "total_pnl_brl": 0.0,
            "total_pnl_pct": 0.0,
            "weighted_yoc_pct": 0.0,
            "projected_annual_income_brl": 0.0,
            "high_risk_count": 0,
            "by_class": {},
            "by_sector": {},
        }

    tickers = [p.ticker for p in positions]
    cache_map: Dict[str, Dict[str, Any]] = {}
    for rec in ParsedMetricsCache.select().where(ParsedMetricsCache.ticker.in_(tickers)):
        try:
            payload = json.loads(rec.data)
            if isinstance(payload, dict) and not payload.get("_error"):
                cache_map[rec.ticker] = payload
        except Exception:
            continue

    fx = get_fx_rate("USD", "BRL")
    fx_usd_brl = float(fx) if (fx and fx > 0) else _FALLBACK_USD_BRL

    out_positions: List[Dict[str, Any]] = []
    total_brl = 0.0
    total_usd = 0.0
    total_cost_brl = 0.0
    projected_income_brl = 0.0
    by_class: Dict[str, float] = {}
    by_sector: Dict[str, float] = {}

    for pos in positions:
        m = cache_map.get(pos.ticker) or {}
        curr_price = m.get("price")
        dy_pct = m.get("dividend_yield")
        is_us = pos.market == "US"
        fx_mult = fx_usd_brl if is_us else 1.0

        cost_basis = pos.quantity * pos.avg_price
        eff_price = float(curr_price) if (curr_price is not None and curr_price > 0) else pos.avg_price
        mkt_val = pos.quantity * eff_price
        pnl = mkt_val - cost_basis
        pnl_pct = (pnl / cost_basis * 100.0) if cost_basis > 0 else 0.0

        annual_dps = (eff_price * (float(dy_pct) / 100.0)) if (dy_pct is not None and float(dy_pct) > 0) else 0.0
        proj_income = pos.quantity * annual_dps
        yoc_pct = (annual_dps / pos.avg_price * 100.0) if (pos.avg_price > 0 and annual_dps > 0) else None

        mkt_val_brl = mkt_val * fx_mult
        cost_brl = cost_basis * fx_mult
        proj_inc_brl = proj_income * fx_mult

        if is_us:
            total_usd += mkt_val
        else:
            total_brl += mkt_val
        total_cost_brl += cost_brl
        projected_income_brl += proj_inc_brl

        by_class[pos.asset_class] = round(by_class.get(pos.asset_class, 0.0) + mkt_val_brl, 2)
        sector_label = (m.get("segmento") or m.get("sector") or "Other").strip()
        by_sector[sector_label] = round(by_sector.get(sector_label, 0.0) + mkt_val_brl, 2)

        risk_tier: Optional[str] = None
        risk_flags: List[str] = []
        fcf_ev: Optional[float] = None
        dv_pass: Optional[bool] = None
        dv_archetype: Optional[str] = None
        if pos.asset_class in ("br-stocks", "us-stocks") and m.get("price") is not None:
            dv_copy = assess_risk_and_deep_value(dict(m))
            risk_tier = dv_copy.get("risk_tier")
            risk_flags = dv_copy.get("risk_flags") or []
            fcf_ev = dv_copy.get("fcf_ev")
            dv_pass = dv_copy.get("dv_pass")
            dv_archetype = dv_copy.get("dv_archetype")

        out_positions.append({
            "ticker": pos.ticker,
            "name": m.get("name") or pos.ticker,
            "market": pos.market,
            "asset_class": pos.asset_class,
            "currency": "USD" if is_us else "BRL",
            "quantity": pos.quantity,
            "avg_price": round(pos.avg_price, 4),
            "current_price": round(eff_price, 4) if curr_price is not None else None,
            "cost_basis": round(cost_basis, 2),
            "market_value": round(mkt_val, 2),
            "market_value_brl": round(mkt_val_brl, 2),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "dividend_yield": dy_pct,
            "yield_on_cost_pct": round(yoc_pct, 2) if yoc_pct is not None else None,
            "projected_annual_income": round(proj_income, 2),
            "sector": sector_label,
            "risk_tier": risk_tier,
            "risk_flags": risk_flags,
            "fcf_ev": fcf_ev,
            "dv_pass": dv_pass,
            "dv_archetype": dv_archetype,
        })

    consolidated_brl = total_brl + total_usd * fx_usd_brl
    total_pnl_brl = consolidated_brl - total_cost_brl
    total_pnl_pct = (total_pnl_brl / total_cost_brl * 100.0) if total_cost_brl > 0 else 0.0
    weighted_yoc_pct = (projected_income_brl / total_cost_brl * 100.0) if total_cost_brl > 0 else 0.0
    high_risk_count = sum(1 for p in out_positions if p.get("risk_tier") == "high")

    return {
        "positions": out_positions,
        "fx_usd_brl": round(fx_usd_brl, 4),
        "total_brl": round(total_brl, 2),
        "total_usd": round(total_usd, 2),
        "consolidated_brl": round(consolidated_brl, 2),
        "total_cost_brl": round(total_cost_brl, 2),
        "total_pnl_brl": round(total_pnl_brl, 2),
        "total_pnl_pct": round(total_pnl_pct, 2),
        "weighted_yoc_pct": round(weighted_yoc_pct, 2),
        "projected_annual_income_brl": round(projected_income_brl, 2),
        "high_risk_count": high_risk_count,
        "by_class": by_class,
        "by_sector": by_sector,
    }


def get_ticker_metric_history(ticker: str, days: int = 180) -> List[Dict[str, Any]]:
    """Returns chronological daily `MetricSnapshot` rows for a ticker."""
    raw = (ticker or "").strip().upper()
    candidates = [raw]
    if not raw.endswith(".SA"):
        candidates.append(f"{raw}.SA")
    safe_days = max(7, min(int(days or 180), 730))
    cutoff = (datetime.date.today() - datetime.timedelta(days=safe_days)).isoformat()
    rows = (
        MetricSnapshot.select()
        .where((MetricSnapshot.ticker.in_(candidates)) & (MetricSnapshot.snap_date >= cutoff))
        .order_by(MetricSnapshot.snap_date.asc())
        .dicts()
    )
    return list(rows)
