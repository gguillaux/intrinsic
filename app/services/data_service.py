import logging
import json
import datetime
import time
import concurrent.futures
from typing import Dict, Any, List, Optional

from ..database import db
from ..models import MetricSnapshot, ParsedMetricsCache
from ..config import DEFAULT_CACHE_HOURS
from ..domain.models import StockMetrics
from ..providers import (
    MetricsProvider,
    YFinanceProvider,
    FundamentusProvider,
    populate_fundamentals,
    compute_ttm_fcf as _compute_ttm_fcf_impl,
)
from .news_enrichment import invalidate_metrics_lookup_cache
from .sec_news_service import invalidate_us_metrics_cache

logger = logging.getLogger(__name__)

METRICS_SCHEMA_VERSION = 3

_cache_hours: int = DEFAULT_CACHE_HOURS
_providers: List[MetricsProvider] = [
    YFinanceProvider(),      # priority 10 — prices, dividend history (Div. CAGR)
    FundamentusProvider(),   # priority 20 — BR FII fundamentals (P/VP, FFO Yield, VP/Cota...)
]


def get_providers() -> List[MetricsProvider]:
    """Returns registered providers sorted by priority."""
    return sorted(_providers, key=lambda p: p.priority)


def register_provider(provider: MetricsProvider) -> None:
    """Allows dynamic registration of alternative providers."""
    _providers.append(provider)


# Backward compatibility aliases
_populate_yfinance_fundamentals = populate_fundamentals
_compute_ttm_fcf = _compute_ttm_fcf_impl


def update_cache_expiration(hours: int) -> None:
    """Updates local service cache expiration hours."""
    global _cache_hours
    _cache_hours = hours


def _get_cache_hours() -> int:
    return _cache_hours


def _is_valid_data(data: Dict[str, Any]) -> bool:
    return data.get("price") is not None and not data.get("_error")


def _init_empty_metrics(ticker: str) -> Dict[str, Any]:
    return StockMetrics(ticker=ticker, name=ticker).to_dict()


# --- Database Cache Helpers ---

def _is_us_reit_cached(cached_data: Dict[str, Any]) -> bool:
    return bool(
        cached_data.get("_us_reit_enriched")
        or cached_data.get("ffo_cota") is not None
        or cached_data.get("segmento")
    )


def _read_from_cache(ticker: str, require_us_reit: bool = False) -> Optional[Dict[str, Any]]:
    """Reads parsed metrics from the database cache if still valid."""
    hours = _get_cache_hours()
    threshold = datetime.datetime.now() - datetime.timedelta(hours=hours)
    cached_record = ParsedMetricsCache.get_or_none(ParsedMetricsCache.ticker == ticker)

    if cached_record and cached_record.last_updated >= threshold:
        try:
            cached_data = json.loads(cached_record.data)
            if _is_valid_data(cached_data):
                if require_us_reit and not _is_us_reit_cached(cached_data):
                    return None
                return cached_data
            if cached_data.get("_error"):
                # Negative cache hit — do not re-request dead/delisted tickers
                return cached_data
        except Exception:
            logger.debug("Failed to deserialize cache for %s, will re-fetch", ticker)
    return None


def _read_many_from_cache(tickers: List[str], require_us_reit: bool = False) -> Dict[str, Dict[str, Any]]:
    """Reads parsed metrics for multiple tickers in a single SQLite IN query."""
    if not tickers:
        return {}
    hours = _get_cache_hours()
    threshold = datetime.datetime.now() - datetime.timedelta(hours=hours)
    results: Dict[str, Dict[str, Any]] = {}
    try:
        records = ParsedMetricsCache.select().where(
            (ParsedMetricsCache.ticker.in_(tickers))
            & (ParsedMetricsCache.last_updated >= threshold)
        )
        for rec in records:
            try:
                cached_data = json.loads(rec.data)
                if _is_valid_data(cached_data):
                    if require_us_reit and not _is_us_reit_cached(cached_data):
                        continue
                    results[rec.ticker] = cached_data
                elif cached_data.get("_error"):
                    results[rec.ticker] = cached_data
            except Exception:
                logger.debug("Failed to deserialize cache for %s, will re-fetch", rec.ticker)
    except Exception as e:
        logger.debug("Batch cache read failed: %s", e)
    return results


def _write_to_cache(ticker: str, data: Dict[str, Any]) -> None:
    """Saves parsed metrics to the database cache (atomic upsert), supporting negative caching."""
    if not _is_valid_data(data):
        payload = {"ticker": ticker, "name": ticker, "_error": True}
    else:
        payload = dict(data)
        payload["_schema_v"] = METRICS_SCHEMA_VERSION
    try:
        with db.connection_context():
            ParsedMetricsCache.replace(
                ticker=ticker,
                data=json.dumps(payload),
                last_updated=datetime.datetime.now()
            ).execute()
            if _is_valid_data(data):
                MetricSnapshot.replace(
                    ticker=ticker,
                    snap_date=datetime.date.today().isoformat(),
                    price=data.get("price"),
                    pe=data.get("pe"),
                    p_vpa=data.get("p_vpa"),
                    dividend_yield=data.get("dividend_yield"),
                    ffo_yield=data.get("ffo_yield"),
                    final_rank=data.get("final_rank"),
                ).execute()
        invalidate_metrics_lookup_cache()
        invalidate_us_metrics_cache()
    except Exception as e:
        logger.error("Cache save failed for %s: %s", ticker, e)


def update_snapshot_ranks(items: List[Dict[str, Any]]) -> None:
    """Batch-updates today's `MetricSnapshot.final_rank` after cross-sectional ranking runs."""
    updates = [
        (float(it["final_rank"]), str(it["ticker"]), datetime.date.today().isoformat())
        for it in items
        if it.get("ticker") and it.get("final_rank") is not None
    ]
    if not updates:
        return
    try:
        with db.connection_context():
            with db.atomic():
                conn = db.connection()
                conn.executemany(
                    "UPDATE metricsnapshot SET final_rank = ? WHERE ticker = ? AND snap_date = ?",
                    updates,
                )
    except Exception as e:
        logger.debug("Snapshot rank update failed: %s", e)


# --- Public API ---

def fetch_stock_metrics(
    ticker: str,
    is_us_reit: bool = False,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetches stock metrics by chaining registered providers in priority order."""
    if not force_refresh:
        cached = _read_from_cache(ticker, require_us_reit=is_us_reit)
        if cached:
            return cached

    start = time.monotonic()
    data = _init_empty_metrics(ticker)
    for provider in get_providers():
        try:
            provider.fetch_stock(ticker, data, is_us_reit=is_us_reit)
        except Exception as e:
            logger.warning("Provider %s failed for stock %s: %s", provider.name, ticker, e)

    if is_us_reit and _is_valid_data(data):
        data["_us_reit_enriched"] = True

    _write_to_cache(ticker, data)
    elapsed = time.monotonic() - start
    logger.info("Fetched stock %s in %.2fs (valid=%s)", ticker, elapsed, data.get("price") is not None)
    return data


def fetch_reit_metrics(ticker: str) -> Dict[str, Any]:
    """Fetches REIT metrics by chaining registered providers in priority order."""
    cached = _read_from_cache(ticker)
    if cached:
        return cached

    start = time.monotonic()
    data = _init_empty_metrics(ticker)
    for provider in get_providers():
        try:
            provider.fetch_reit(ticker, data)
        except Exception as e:
            logger.warning("Provider %s failed for REIT %s: %s", provider.name, ticker, e)

    _write_to_cache(ticker, data)
    elapsed = time.monotonic() - start
    logger.info("Fetched REIT %s in %.2fs (valid=%s)", ticker, elapsed, data.get("price") is not None)
    return data


def fetch_many_stocks(
    tickers: List[str],
    is_us_reit: bool = False,
    max_workers: int = 8,
    fetch_fn = None
) -> List[Dict[str, Any]]:
    """Fetches metrics for multiple stocks concurrently, preserving input order."""
    if not tickers:
        return []

    fn = fetch_fn or fetch_stock_metrics
    results_map: Dict[str, Dict[str, Any]] = _read_many_from_cache(tickers, require_us_reit=is_us_reit)
    uncached: List[str] = [t for t in tickers if t not in results_map]

    if uncached:
        workers = min(max_workers, len(uncached))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_ticker = {
                executor.submit(fn, t, is_us_reit) if fn is fetch_stock_metrics else executor.submit(fn, t): t
                for t in uncached
            }
            for future in concurrent.futures.as_completed(future_to_ticker):
                t = future_to_ticker[future]
                try:
                    res = future.result()
                    if res:
                        results_map[t] = res
                except Exception as e:
                    logger.error("Error fetching stock %s in parallel: %s", t, e)

    valid_results = []
    for t in tickers:
        res = results_map.get(t)
        if res and not res.get("_error") and res.get("price") is not None:
            valid_results.append(dict(res))
    return valid_results


def fetch_many_reits(
    tickers: List[str],
    max_workers: int = 8,
    fetch_fn = None
) -> List[Dict[str, Any]]:
    """Fetches metrics for multiple REITs concurrently, preserving input order."""
    if not tickers:
        return []

    fn = fetch_fn or fetch_reit_metrics
    results_map: Dict[str, Dict[str, Any]] = _read_many_from_cache(tickers)
    uncached: List[str] = [t for t in tickers if t not in results_map]

    if uncached:
        workers = min(max_workers, len(uncached))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_ticker = {
                executor.submit(fn, t): t
                for t in uncached
            }
            for future in concurrent.futures.as_completed(future_to_ticker):
                t = future_to_ticker[future]
                try:
                    res = future.result()
                    if res:
                        results_map[t] = res
                except Exception as e:
                    logger.error("Error fetching REIT %s in parallel: %s", t, e)

    valid_results = []
    for t in tickers:
        res = results_map.get(t)
        if res and not res.get("_error") and res.get("price") is not None:
            valid_results.append(dict(res))
    return valid_results

