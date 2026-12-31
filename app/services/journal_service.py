"""
Conviction Thesis Journal service.

Stores pre-buy Deep Value theses (`ThesisEntry`) with entry metrics, catalysts,
kill switches, and outcome notes, enriching each row with live cached price,
return since entry, days held, upside to target, and overall win-rate stats.
"""
from __future__ import annotations

import datetime
import json
import logging
from typing import Any, Dict, List, Optional

from ..domain.calculations import assess_risk_and_deep_value
from ..models import ParsedMetricsCache, ThesisEntry

logger = logging.getLogger(__name__)

VALID_STATUSES = {"active", "watching", "closed_win", "closed_loss"}


def _normalize_ticker_and_market(ticker: str, market: Optional[str]) -> tuple[str, str]:
    raw = (ticker or "").strip().upper()
    if not raw:
        raise ValueError("Ticker is required.")
    mkt = (market or "").strip().upper()
    if mkt not in ("BR", "US"):
        mkt = "BR" if (raw.endswith(".SA") or (len(raw) >= 5 and raw[-1].isdigit())) else "US"
    if mkt == "BR" and not raw.endswith(".SA"):
        raw = f"{raw}.SA"
    return raw, mkt


def _load_cache_map(tickers: List[str]) -> Dict[str, Dict[str, Any]]:
    if not tickers:
        return {}
    candidates = set()
    for t in tickers:
        candidates.add(t)
        if t.endswith(".SA"):
            candidates.add(t.removesuffix(".SA"))
        else:
            candidates.add(f"{t}.SA")

    out: Dict[str, Dict[str, Any]] = {}
    for rec in ParsedMetricsCache.select().where(ParsedMetricsCache.ticker.in_(list(candidates))):
        try:
            payload = json.loads(rec.data)
            if isinstance(payload, dict) and not payload.get("_error"):
                out[rec.ticker.upper()] = payload
        except Exception:
            continue
    return out


def _enrich_entry(entry: ThesisEntry, cache_map: Dict[str, Dict[str, Any]], today: datetime.date) -> Dict[str, Any]:
    ticker = (entry.ticker or "").upper()
    m = cache_map.get(ticker) or cache_map.get(ticker.removesuffix(".SA")) or cache_map.get(f"{ticker}.SA") or {}
    curr_price = m.get("price")
    entry_price = entry.entry_price
    target_price = entry.target_price
    exit_price = entry.exit_price
    exit_date = entry.exit_date
    is_closed = entry.status in ("closed_win", "closed_loss")

    ref_price = exit_price if (is_closed and exit_price is not None and exit_price > 0) else curr_price

    return_pct: Optional[float] = None
    if ref_price is not None and entry_price is not None and entry_price > 0:
        return_pct = round(((float(ref_price) - float(entry_price)) / float(entry_price)) * 100.0, 2)

    upside_to_target_pct: Optional[float] = None
    if not is_closed and curr_price is not None and curr_price > 0 and target_price is not None and target_price > 0:
        upside_to_target_pct = round(((float(target_price) - float(curr_price)) / float(curr_price)) * 100.0, 2)

    days_held: Optional[int] = None
    if entry.entry_date:
        try:
            dt_start = datetime.date.fromisoformat(str(entry.entry_date)[:10])
            dt_end = today
            if is_closed and exit_date:
                try:
                    dt_end = datetime.date.fromisoformat(str(exit_date)[:10])
                except ValueError:
                    dt_end = today
            days_held = max(0, (dt_end - dt_start).days)
        except ValueError:
            days_held = None

    current_risk_tier: Optional[str] = None
    current_risk_flags: List[str] = []
    if m.get("price") is not None:
        dv_now = assess_risk_and_deep_value(dict(m))
        current_risk_tier = dv_now.get("risk_tier")
        current_risk_flags = dv_now.get("risk_flags") or []

    alerts: List[Dict[str, str]] = []
    if (
        entry.status == "active"
        and curr_price is not None
        and target_price is not None
        and target_price > 0
        and float(curr_price) >= float(target_price)
    ):
        alerts.append({"code": "target_hit", "label": "🎯 Alvo atingido"})
    if (
        entry.status in ("active", "watching")
        and current_risk_tier == "high"
        and (entry.entry_risk_tier in ("low", "moderate") or entry.entry_risk_tier is None)
    ):
        alerts.append({"code": "risk_deteriorated", "label": "⚠️ Risco deteriorou"})
    if (
        entry.status == "watching"
        and curr_price is not None
        and entry_price is not None
        and entry_price > 0
        and float(curr_price) <= float(entry_price)
    ):
        alerts.append({"code": "entry_reached", "label": "🟢 Ponto de compra"})

    return {
        "id": entry.id,
        "ticker": ticker,
        "name": m.get("name") or ticker,
        "market": entry.market,
        "status": entry.status,
        "entry_date": entry.entry_date,
        "entry_price": entry.entry_price,
        "current_price": round(float(curr_price), 4) if curr_price is not None else None,
        "target_price": entry.target_price,
        "exit_price": entry.exit_price,
        "exit_date": entry.exit_date,
        "entry_fcf_ev": entry.entry_fcf_ev,
        "entry_piotroski": entry.entry_piotroski,
        "entry_risk_tier": entry.entry_risk_tier,
        "current_risk_tier": current_risk_tier,
        "current_risk_flags": current_risk_flags,
        "alerts": alerts,
        "return_pct": return_pct,
        "upside_to_target_pct": upside_to_target_pct,
        "days_held": days_held,
        "thesis": entry.thesis or "",
        "catalyst": entry.catalyst or "",
        "kill_switches": entry.kill_switches or "",
        "outcome_notes": entry.outcome_notes or "",
        "updated_at": entry.updated_at.isoformat() if hasattr(entry.updated_at, "isoformat") else str(entry.updated_at),
    }


def create_or_update_thesis(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Creates a new thesis entry or updates an existing one by `id`."""
    entry_id = payload.get("id")
    status = str(payload.get("status") or "active").strip().lower()
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Expected one of {sorted(VALID_STATUSES)}.")

    now = datetime.datetime.now()
    if entry_id is not None:
        entry = ThesisEntry.get_or_none(ThesisEntry.id == int(entry_id))
        if entry is None:
            raise ValueError(f"Thesis entry {entry_id} not found.")
        if payload.get("ticker"):
            ticker, market = _normalize_ticker_and_market(payload["ticker"], payload.get("market") or entry.market)
            entry.ticker = ticker
            entry.market = market
        elif payload.get("market") in ("BR", "US"):
            entry.market = payload["market"]
        entry.status = status
        if payload.get("entry_date"):
            entry.entry_date = str(payload["entry_date"])[:10]
        for fld in ("entry_price", "target_price", "exit_price", "entry_fcf_ev"):
            if fld in payload:
                entry.__setattr__(fld, float(payload[fld]) if payload[fld] is not None else None)
        if "exit_date" in payload:
            entry.exit_date = str(payload["exit_date"])[:10] if payload["exit_date"] else None
        if "entry_piotroski" in payload:
            entry.entry_piotroski = int(payload["entry_piotroski"]) if payload["entry_piotroski"] is not None else None
        if "entry_risk_tier" in payload:
            entry.entry_risk_tier = payload["entry_risk_tier"]
        for fld in ("thesis", "catalyst", "kill_switches", "outcome_notes"):
            if fld in payload and payload[fld] is not None:
                entry.__setattr__(fld, str(payload[fld]))
        entry.updated_at = now
        entry.save()
    else:
        ticker, market = _normalize_ticker_and_market(payload.get("ticker", ""), payload.get("market"))
        cache_map = _load_cache_map([ticker])
        m = cache_map.get(ticker) or cache_map.get(ticker.removesuffix(".SA")) or {}

        entry_date = str(payload.get("entry_date") or datetime.date.today().isoformat())[:10]
        entry_price = payload.get("entry_price")
        if entry_price is None and m.get("price") is not None:
            entry_price = float(m["price"])
        entry_fcf_ev = payload.get("entry_fcf_ev")
        if entry_fcf_ev is None:
            entry_fcf_ev = m.get("fcf_ev") if m.get("fcf_ev") is not None else m.get("fcf_ev_3y")
        entry_piotroski = payload.get("entry_piotroski")
        if entry_piotroski is None and m.get("piotroski_score") is not None:
            entry_piotroski = int(m["piotroski_score"])
        entry_risk_tier = payload.get("entry_risk_tier") or m.get("risk_tier")
        if not entry_risk_tier and m.get("price") is not None:
            entry_risk_tier = assess_risk_and_deep_value(dict(m)).get("risk_tier")

        exit_price_val = payload.get("exit_price")
        exit_date_val = str(payload["exit_date"])[:10] if payload.get("exit_date") else None

        entry = ThesisEntry.create(
            ticker=ticker,
            market=market,
            status=status,
            entry_date=entry_date,
            entry_price=float(entry_price) if entry_price is not None else None,
            target_price=float(payload["target_price"]) if payload.get("target_price") is not None else None,
            exit_price=float(exit_price_val) if exit_price_val is not None else None,
            exit_date=exit_date_val,
            entry_fcf_ev=float(entry_fcf_ev) if entry_fcf_ev is not None else None,
            entry_piotroski=int(entry_piotroski) if entry_piotroski is not None else None,
            entry_risk_tier=entry_risk_tier,
            thesis=str(payload.get("thesis") or ""),
            catalyst=str(payload.get("catalyst") or ""),
            kill_switches=str(payload.get("kill_switches") or ""),
            outcome_notes=str(payload.get("outcome_notes") or ""),
            updated_at=now,
        )

    cache_map = _load_cache_map([entry.ticker])
    return _enrich_entry(entry, cache_map, datetime.date.today())


def delete_thesis(entry_id: int) -> bool:
    """Deletes a thesis entry by ID."""
    return ThesisEntry.delete().where(ThesisEntry.id == int(entry_id)).execute() > 0


def list_theses(status: Optional[str] = None) -> Dict[str, Any]:
    """Lists thesis entries with live return/days enrichment and summary statistics."""
    q = ThesisEntry.select().order_by(ThesisEntry.updated_at.desc(), ThesisEntry.id.desc())
    if status and status.strip().lower() in VALID_STATUSES:
        q = q.where(ThesisEntry.status == status.strip().lower())

    rows = list(q)
    cache_map = _load_cache_map([r.ticker for r in rows])
    today = datetime.date.today()
    entries = [_enrich_entry(r, cache_map, today) for r in rows]

    closed_win = sum(1 for e in entries if e["status"] == "closed_win")
    closed_loss = sum(1 for e in entries if e["status"] == "closed_loss")
    active_count = sum(1 for e in entries if e["status"] == "active")
    watching_count = sum(1 for e in entries if e["status"] == "watching")

    returns = [e["return_pct"] for e in entries if e["return_pct"] is not None]
    avg_return_pct = round(sum(returns) / len(returns), 2) if returns else None

    if (closed_win + closed_loss) > 0:
        win_rate_pct: Optional[float] = round((closed_win / (closed_win + closed_loss)) * 100.0, 1)
    elif returns:
        win_rate_pct = round((sum(1 for r in returns if r > 0) / len(returns)) * 100.0, 1)
    else:
        win_rate_pct = None

    return {
        "entries": entries,
        "summary": {
            "total": len(entries),
            "active": active_count,
            "watching": watching_count,
            "closed_win": closed_win,
            "closed_loss": closed_loss,
            "win_rate_pct": win_rate_pct,
            "avg_return_pct": avg_return_pct,
            "alerts_count": sum(len(e.get("alerts") or []) for e in entries),
        },
    }
