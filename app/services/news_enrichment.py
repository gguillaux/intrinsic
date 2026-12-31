"""
Fast, zero-network metrics context lookup for Market News rows.

Reads cached fundamentals from `ParsedMetricsCache` in a single query and maps
4-char B3 ticker roots (e.g. 'PETR') to the best matching share class
(e.g. 'PETR4.SA') and a compact metrics summary.
"""
import json
import logging
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..models import ParsedMetricsCache
from .news_classifier import extract_ticker_root

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 60.0
_CACHE_LOCK = threading.Lock()
_CACHED_BY_ROOT: Optional[Dict[str, List[Tuple[str, Dict[str, Any]]]]] = None
_CACHED_AT: float = 0.0


def invalidate_metrics_lookup_cache() -> None:
    """Invalidates the short-TTL in-memory ParsedMetricsCache lookup map."""
    global _CACHED_BY_ROOT, _CACHED_AT
    with _CACHE_LOCK:
        _CACHED_BY_ROOT = None
        _CACHED_AT = 0.0

# Preferred share-class suffix order when disambiguating stocks vs FIIs
_STOCK_SUFFIX_ORDER = ("4", "3", "11", "5", "6")
_FII_SUFFIX_ORDER = ("11", "3", "4")


def _suffix_rank(ticker: str, instrument: Optional[str]) -> int:
    clean = ticker.upper().removesuffix(".SA")
    order = _FII_SUFFIX_ORDER if instrument == "fii" else _STOCK_SUFFIX_ORDER
    for idx, suf in enumerate(order):
        if len(clean) > 4 and clean.endswith(suf):
            return idx
    return len(order)


def build_cache_by_root() -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
    """
    Loads all valid cached ticker payloads from `ParsedMetricsCache` grouped by
    4-char uppercase root. Cached in memory for 60s and invalidated on writes.
    """
    global _CACHED_BY_ROOT, _CACHED_AT
    now = time.monotonic()
    with _CACHE_LOCK:
        if _CACHED_BY_ROOT is not None and (now - _CACHED_AT) < _CACHE_TTL_SECONDS:
            return _CACHED_BY_ROOT

    by_root: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    try:
        for rec in ParsedMetricsCache.select(ParsedMetricsCache.ticker, ParsedMetricsCache.data).iterator():
            ticker = (rec.ticker or "").upper()
            if not ticker or ticker.startswith("__"):
                continue
            try:
                payload = json.loads(rec.data)
            except Exception:
                continue
            if not isinstance(payload, dict) or payload.get("_error") or payload.get("price") is None:
                continue
            root = extract_ticker_root(ticker)
            if root:
                by_root.setdefault(root, []).append((ticker, payload))
    except Exception as e:
        logger.debug("Metrics cache lookup skipped: %s", e)

    with _CACHE_LOCK:
        _CACHED_BY_ROOT = by_root
        _CACHED_AT = time.monotonic()
    return by_root


def pick_best_cached_ticker(
    root: str,
    by_root: Dict[str, List[Tuple[str, Dict[str, Any]]]],
    watchlist_tickers: Optional[Set[str]] = None,
    instrument: Optional[str] = None,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """
    Selects the best cached (ticker, payload) for a 4-char root.
    Preference order:
      1. Explicitly in the user's watchlist tickers
      2. Preferred share-class suffix (11 for FIIs; 4 -> 3 -> 11 for stocks)
      3. Higher liquidity / market cap
    """
    candidates = by_root.get(root)
    if not candidates:
        return None
    watch_upper = {t.upper() for t in (watchlist_tickers or set())}

    def sort_key(entry: Tuple[str, Dict[str, Any]]):
        t, p = entry
        in_watch = 0 if (t in watch_upper or t.removesuffix(".SA") in watch_upper) else 1
        s_rank = _suffix_rank(t, instrument)
        size = -(float(p.get("liquidez") or p.get("market_cap") or 0))
        return (in_watch, s_rank, size, t)

    return min(candidates, key=sort_key)


def summarize_metrics(ticker: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts the compact metrics context dict attached to a news row."""
    return {
        "ticker": ticker,
        "price": payload.get("price"),
        "pe": payload.get("pe"),
        "p_vpa": payload.get("p_vpa"),
        "dividend_yield": payload.get("dividend_yield"),
        "final_rank": payload.get("final_rank"),
        "magic_rank": payload.get("magic_rank"),
        "roic": payload.get("roic"),
    }


def attach_metrics_context(
    rows: List[Dict[str, Any]],
    watchlist_tickers: Optional[Iterable[str]] = None,
    by_root: Optional[Dict[str, List[Tuple[str, Dict[str, Any]]]]] = None,
) -> None:
    """In-place attaches `metrics` (compact dict or None) to each news row."""
    cache_map = by_root if by_root is not None else build_cache_by_root()
    watch_set = {t.strip().upper() for t in (watchlist_tickers or []) if t and t.strip()}
    for row in rows:
        root = extract_ticker_root(row.get("asset") or "")
        if not root:
            row["metrics"] = None
            continue
        match = pick_best_cached_ticker(root, cache_map, watch_set, row.get("instrument"))
        if match:
            ticker, payload = match
            row["metrics"] = summarize_metrics(ticker, payload)
        else:
            row["metrics"] = None
