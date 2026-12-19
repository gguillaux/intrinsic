"""
Raw % price reaction calculation for Market News filings.

Computes the stock/FII price move from the close before a filing to the next
trading day's close (or current price for same-day filings). Uses a 1-hour
in-memory cache per ticker and a single batched `yf.download` call per request.
"""
import datetime
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import yfinance as yf

from .news_classifier import extract_ticker_root

logger = logging.getLogger(__name__)

MARKET_CLOSE_HOUR = 17  # B3 regular session close (BRT)
MAX_REACTION_AGE_DAYS = 30
_CACHE_TTL_SECONDS = 3600.0
_PRICE_CACHE: Dict[str, Tuple[Dict[datetime.date, float], float]] = {}
_CACHE_LOCK = threading.Lock()


def _parse_published_dt(published_at: Any) -> Optional[datetime.datetime]:
    if isinstance(published_at, datetime.datetime):
        return published_at
    if isinstance(published_at, str) and published_at:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.datetime.strptime(published_at[:19], fmt)
            except ValueError:
                continue
    return None


def compute_price_reaction(
    closes_by_date: Dict[datetime.date, float],
    published_at: Any,
    current_price: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Pure raw % price reaction calculator.

    Rules:
      - If filing is on a trading day AFTER 17:00 BRT, `before_date` is that
        same trading day; otherwise `before_date` is the last trading day
        strictly before `published_at.date()`.
      - `after_date` is the first trading day strictly after `before_date`.
      - If no `after_date` exists yet (same-day filing) and `current_price` is
        available, computes the live % move and marks `is_live=True`.
    """
    if not closes_by_date:
        return None
    pub_dt = _parse_published_dt(published_at)
    if pub_dt is None:
        return None

    pub_date = pub_dt.date()
    after_close = pub_dt.hour >= MARKET_CLOSE_HOUR
    dates = sorted(d for d, p in closes_by_date.items() if p is not None and p > 0)
    if not dates:
        return None

    if after_close and pub_date in closes_by_date and closes_by_date[pub_date] > 0:
        before_date = pub_date
    else:
        prior = [d for d in dates if d < pub_date]
        if not prior:
            return None
        before_date = prior[-1]

    before_price = closes_by_date[before_date]
    if before_price <= 0:
        return None

    later = [d for d in dates if d > before_date]
    if later:
        after_price = closes_by_date[later[0]]
        pct = ((after_price / before_price) - 1.0) * 100.0
        return {"pct": round(pct, 2), "is_live": False}

    if current_price is not None and current_price > 0:
        pct = ((float(current_price) / before_price) - 1.0) * 100.0
        return {"pct": round(pct, 2), "is_live": True}

    return None


def _resolve_sa_ticker(row: Dict[str, Any], watch_by_root: Dict[str, str]) -> Optional[str]:
    """Resolves a Yahoo Finance `.SA` ticker for a news row (skips BDR/ETF/CRI)."""
    if row.get("instrument") in ("bdr", "etf", "cri_cra"):
        return None
    metrics = row.get("metrics")
    if isinstance(metrics, dict) and metrics.get("ticker"):
        t = str(metrics["ticker"]).upper()
        return t if t.endswith(".SA") else f"{t}.SA"

    root = extract_ticker_root(row.get("asset") or "")
    if not root or len(root) != 4:
        return None
    if root in watch_by_root:
        t = watch_by_root[root]
        return t if t.endswith(".SA") else f"{t}.SA"
    if row.get("instrument") == "fii":
        return f"{root}11.SA"
    return f"{root}3.SA"


def _fetch_closes_batch(tickers: List[str]) -> Dict[str, Dict[datetime.date, float]]:
    """Fetches 1 month of daily closes for uncached tickers in one yfinance batch."""
    now = time.time()
    result: Dict[str, Dict[datetime.date, float]] = {}
    to_fetch: List[str] = []

    with _CACHE_LOCK:
        for t in tickers:
            cached = _PRICE_CACHE.get(t)
            if cached and (now - cached[1]) < _CACHE_TTL_SECONDS:
                result[t] = cached[0]
            else:
                to_fetch.append(t)

    if not to_fetch:
        return result

    try:
        df = yf.download(
            to_fetch,
            period="1mo",
            progress=False,
            auto_adjust=False,
            threads=True,
        )
    except Exception as e:
        logger.warning("Batched reaction price download failed: %s", e)
        return result

    fetched: Dict[str, Dict[datetime.date, float]] = {t: {} for t in to_fetch}
    if df is not None and not df.empty:
        try:
            close_df = df["Close"] if "Close" in df else df
            if len(to_fetch) == 1 and not hasattr(close_df, "columns"):
                t = to_fetch[0]
                for idx, val in close_df.dropna().items():
                    fetched[t][idx.date()] = float(val)
            elif hasattr(close_df, "columns"):
                for t in to_fetch:
                    if t in close_df.columns:
                        for idx, val in close_df[t].dropna().items():
                            fetched[t][idx.date()] = float(val)
        except Exception as e:
            logger.debug("Failed to parse reaction download frame: %s", e)

    with _CACHE_LOCK:
        for t, series in fetched.items():
            _PRICE_CACHE[t] = (series, now)
            result[t] = series

    return result


def attach_price_reactions(
    rows: List[Dict[str, Any]],
    watchlist_tickers: Optional[List[str]] = None,
    fetch_fn=_fetch_closes_batch,
) -> None:
    """In-place attaches `reaction` ({pct, is_live, ticker} or None) to each news row."""
    today = datetime.date.today()
    watch_by_root: Dict[str, str] = {}
    for raw in watchlist_tickers or []:
        t = raw.strip().upper()
        r = extract_ticker_root(t)
        if r and r not in watch_by_root:
            watch_by_root[r] = t

    row_tickers: List[Optional[str]] = []
    unique_tickers: Set[str] = set()
    for row in rows:
        pub_dt = _parse_published_dt(row.get("published_at"))
        if pub_dt is None or (today - pub_dt.date()).days > MAX_REACTION_AGE_DAYS:
            row_tickers.append(None)
            continue
        t = _resolve_sa_ticker(row, watch_by_root)
        row_tickers.append(t)
        if t:
            unique_tickers.add(t)

    closes_map = fetch_fn(sorted(unique_tickers)) if unique_tickers else {}

    for row, ticker in zip(rows, row_tickers):
        if not ticker:
            row["reaction"] = None
            continue
        metrics = row.get("metrics") or {}
        reaction = compute_price_reaction(
            closes_map.get(ticker, {}),
            row.get("published_at"),
            current_price=metrics.get("price"),
        )
        if reaction is not None:
            reaction["ticker"] = ticker
        row["reaction"] = reaction


def reset_reaction_cache() -> None:
    """Test helper."""
    with _CACHE_LOCK:
        _PRICE_CACHE.clear()
