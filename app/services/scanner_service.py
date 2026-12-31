"""
Wide-universe background Deep Value scanner and instant cache query engine.

Scans B3/US index universes (beyond the 100-ticker UI cap) in a single
low-concurrency background worker (`max_workers=4`), populating
`ParsedMetricsCache` and `MetricSnapshot`, and queries all cached rows
with Deep Value risk filtering and strategy ranking.
"""
from __future__ import annotations

import concurrent.futures
import datetime
import json
import logging
import threading
from typing import Any, Dict, List, Optional

from ..domain.calculations import (
    apply_deep_value_ranking,
    apply_magic_formula,
    calculate_ranking,
    calculate_sector_ranking,
    dedupe_br_share_classes,
    is_br_fii,
)
from ..models import ParsedMetricsCache
from .data_service import METRICS_SCHEMA_VERSION, _read_many_from_cache, fetch_stock_metrics
from .index_service import get_index_composition
from .us_index_service import get_us_index_composition, is_us_index

logger = logging.getLogger(__name__)

_SCAN_WORKERS = 4
_scan_lock = threading.Lock()
_scan_state: Dict[str, Any] = {
    "running": False,
    "market": None,
    "index": None,
    "total": 0,
    "processed": 0,
    "succeeded": 0,
    "failed": 0,
    "started_at": None,
    "finished_at": None,
    "error": None,
}


def get_scan_status() -> Dict[str, Any]:
    """Returns a thread-safe snapshot of the current/last background scan."""
    with _scan_lock:
        return dict(_scan_state)


def _normalize_ticker(ticker: str, market: str) -> str:
    t = (ticker or "").strip().upper()
    if market == "BR" and t and not t.endswith(".SA"):
        return f"{t}.SA"
    return t


def _resolve_universe(market: str, index_name: Optional[str]) -> tuple[str, str, List[str]]:
    mkt = (market or "BR").strip().upper()
    idx = (index_name or "").strip().upper()

    if idx and is_us_index(idx):
        mkt = "US"
    elif not idx:
        idx = "SP500" if mkt == "US" else "IBOV"

    if mkt == "US":
        comp = get_us_index_composition(idx)
    else:
        mkt = "BR"
        comp = get_index_composition(idx)

    seen = set()
    tickers: List[str] = []
    for row in comp:
        raw = row.get("ticker", "")
        norm = _normalize_ticker(raw, mkt)
        if not norm or norm in seen:
            continue
        if mkt == "BR" and is_br_fii(norm):
            continue
        seen.add(norm)
        tickers.append(norm)
    return mkt, idx, tickers


def _run_scan_worker(market: str, index_name: str, tickers: List[str], force: bool = False) -> None:
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=_SCAN_WORKERS) as executor:
            futures = {executor.submit(fetch_stock_metrics, t, False, force): t for t in tickers}
            for fut in concurrent.futures.as_completed(futures):
                ticker = futures[fut]
                ok = False
                try:
                    res = fut.result()
                    ok = isinstance(res, dict) and res.get("price") is not None and not res.get("_error")
                except Exception as e:
                    logger.debug("Scanner fetch failed for %s: %s", ticker, e)
                with _scan_lock:
                    _scan_state["processed"] += 1
                    if ok:
                        _scan_state["succeeded"] += 1
                    else:
                        _scan_state["failed"] += 1
    except Exception as e:
        logger.error("Scanner background worker crashed (%s/%s): %s", market, index_name, e)
        with _scan_lock:
            _scan_state["error"] = str(e)
    finally:
        with _scan_lock:
            _scan_state["running"] = False
            _scan_state["finished_at"] = datetime.datetime.now().isoformat()


def start_scan(
    market: str = "BR",
    index_name: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Launches a background scan over an index universe (max 1 concurrent scan).
    Already-cached valid tickers are skipped unless `force=True`.
    """
    with _scan_lock:
        if _scan_state["running"]:
            snap = dict(_scan_state)
            snap["already_running"] = True
            return snap

    mkt, idx, universe = _resolve_universe(market, index_name)
    if not universe:
        raise ValueError(f"No constituents found for index '{idx}' ({mkt}).")

    if force:
        targets = universe
        skipped_cached = 0
    else:
        cached = _read_many_from_cache(universe, require_us_reit=False)
        targets = [
            t for t in universe
            if t not in cached or (cached[t].get("_schema_v") or 1) < METRICS_SCHEMA_VERSION
        ]
        skipped_cached = len(universe) - len(targets)

    now_iso = datetime.datetime.now().isoformat()
    with _scan_lock:
        if _scan_state["running"]:
            snap = dict(_scan_state)
            snap["already_running"] = True
            return snap
        _scan_state.update({
            "running": bool(targets),
            "market": mkt,
            "index": idx,
            "total": len(universe),
            "processed": skipped_cached,
            "succeeded": skipped_cached,
            "failed": 0,
            "started_at": now_iso,
            "finished_at": None if targets else now_iso,
            "error": None,
        })
        snap = dict(_scan_state)

    if targets:
        worker = threading.Thread(
            target=_run_scan_worker,
            args=(mkt, idx, targets, bool(force)),
            name=f"dv-scanner-{mkt}-{idx}",
            daemon=True,
        )
        worker.start()

    return snap


def _normalize_strategy(strategy: Optional[str]) -> str:
    s = (strategy or "deep_value").strip().lower()
    if s in ("acquirer", "quality_value"):
        return s
    return "deep_value"


def query_cached_deep_value(
    market: str = "BR",
    index_name: Optional[str] = None,
    strategy: str = "deep_value",
    only_passing: bool = False,
    max_risk: Optional[str] = None,
    min_fcf_ev: Optional[float] = None,
    min_piotroski: Optional[int] = None,
    min_adtv: Optional[float] = None,
    min_quality_score: Optional[float] = None,
    dedupe_classes: bool = True,
    archetype: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """
    Queries ALL matching valid `ParsedMetricsCache` stock rows (no 100-ticker cap),
    pushing market/index filtering into SQL, runs Magic Formula + default/sector ranking
    + Deep Value ranking, applies filters, and returns sorted results with summary counts.
    """
    mkt = (market or "BR").strip().upper()
    idx = (index_name or "").strip().upper() or None
    if idx and is_us_index(idx):
        mkt = "US"
    if mkt not in ("BR", "US"):
        mkt = "BR"

    allowed_tickers: Optional[set[str]] = None
    if idx:
        comp = get_us_index_composition(idx) if mkt == "US" else get_index_composition(idx)
        if comp:
            allowed_tickers = {_normalize_ticker(r.get("ticker", ""), mkt) for r in comp if r.get("ticker")}

    if allowed_tickers is not None:
        query = ParsedMetricsCache.select().where(ParsedMetricsCache.ticker.in_(list(allowed_tickers)))
    elif mkt == "BR":
        query = ParsedMetricsCache.select().where(ParsedMetricsCache.ticker.endswith(".SA"))
    else:
        query = ParsedMetricsCache.select().where(~ParsedMetricsCache.ticker.endswith(".SA"))

    items: List[Dict[str, Any]] = []
    for rec in query:
        ticker = (rec.ticker or "").strip().upper()
        if not ticker:
            continue
        is_br = ticker.endswith(".SA")
        if mkt == "BR" and (not is_br or is_br_fii(ticker)):
            continue
        if mkt == "US" and is_br:
            continue
        try:
            payload = json.loads(rec.data)
        except Exception:
            continue
        if not isinstance(payload, dict) or payload.get("_error") or payload.get("price") is None:
            continue
        if mkt == "US":
            if (
                payload.get("_us_reit_enriched")
                or "reit" in str(payload.get("industry") or "").lower()
                or "reit" in str(payload.get("segmento") or "").lower()
            ):
                continue
        payload.setdefault("ticker", ticker)
        items.append(payload)

    if not items:
        return {
            "items": [],
            "market": mkt,
            "index": idx,
            "strategy": _normalize_strategy(strategy),
            "total_scanned": 0,
            "passing_count": 0,
            "returned_count": 0,
            "stale_schema_count": 0,
        }

    stale_schema_count = sum(1 for it in items if (it.get("_schema_v") or 1) < METRICS_SCHEMA_VERSION)
    if dedupe_classes and mkt == "BR":
        items = dedupe_br_share_classes(items)

    eff_strategy = _normalize_strategy(strategy)
    apply_magic_formula(items)
    calculate_ranking(items, "stock")
    calculate_sector_ranking(items, "stock")
    apply_deep_value_ranking(items, strategy=eff_strategy)

    total_scanned = len(items)
    passing_count = sum(1 for it in items if it.get("dv_pass") is True)

    allowed_tiers: Optional[set[str]] = None
    if max_risk:
        mr = max_risk.strip().lower()
        if mr == "low":
            allowed_tiers = {"low"}
        elif mr == "moderate":
            allowed_tiers = {"low", "moderate"}
        elif mr == "high":
            allowed_tiers = {"low", "moderate", "high"}

    filtered: List[Dict[str, Any]] = []
    for it in items:
        if only_passing and it.get("dv_pass") is not True:
            continue
        if allowed_tiers is not None and it.get("risk_tier") not in allowed_tiers:
            continue
        if min_fcf_ev is not None:
            cand_fcf = it.get("fcf_ev") if it.get("fcf_ev") is not None else it.get("fcf_ev_3y")
            if cand_fcf is None or cand_fcf < float(min_fcf_ev):
                continue
        if min_piotroski is not None:
            pio = it.get("piotroski_score")
            if pio is None or pio < int(min_piotroski):
                continue
        if min_adtv is not None:
            adtv_val = it.get("adtv")
            if adtv_val is None or adtv_val < float(min_adtv):
                continue
        if min_quality_score is not None:
            qs_val = it.get("quality_score")
            if qs_val is None or qs_val < float(min_quality_score):
                continue
        if archetype and str(it.get("dv_archetype") or "") != archetype.strip().lower():
            continue
        filtered.append(it)

    filtered.sort(
        key=lambda x: (
            x.get("dv_rank") if x.get("dv_rank") is not None else 10**9,
            x.get("final_rank") if x.get("final_rank") is not None else 10**9,
            x.get("ticker", ""),
        )
    )

    safe_limit = max(1, min(int(limit or 100), 500))
    sliced = filtered[:safe_limit]

    return {
        "items": sliced,
        "market": mkt,
        "index": idx,
        "strategy": eff_strategy,
        "total_scanned": total_scanned,
        "passing_count": passing_count,
        "returned_count": len(sliced),
        "stale_schema_count": stale_schema_count,
    }
