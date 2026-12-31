"""
Raw % price reaction calculation for Market News filings.

Computes the stock/FII price move from the close before a filing to the next
trading day's close (or current price for same-day filings).

Supports ANY historical date by fetching a tight [min_date - 7d, max_date + 7d]
window in a single batched `yf.download` call (cached 1h in memory). When an
uncached stock's share class isn't known, fetches both `<ROOT>4.SA` and
`<ROOT>3.SA` and selects the more liquid one by trading volume.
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
_WINDOW_PAD_DAYS = 7
_CACHE_TTL_SECONDS = 3600.0
_PRICE_CACHE_MAX = 1024
_MAX_SPECULATIVE_ROOTS = 25
# Cache key: (ticker, start_iso, end_iso) -> ((closes_by_date, avg_volume), timestamp)
_PRICE_CACHE: Dict[Tuple[str, str, str], Tuple[Tuple[Dict[datetime.date, float], float], float]] = {}
_CACHE_LOCK = threading.Lock()


def _prune_price_cache(now: float) -> None:
    expired = [k for k, (_, ts) in _PRICE_CACHE.items() if (now - ts) >= _CACHE_TTL_SECONDS]
    for k in expired:
        _PRICE_CACHE.pop(k, None)
    if len(_PRICE_CACHE) > _PRICE_CACHE_MAX:
        overflow = len(_PRICE_CACHE) - _PRICE_CACHE_MAX
        oldest = sorted(_PRICE_CACHE.keys(), key=lambda k: _PRICE_CACHE[k][1])[:overflow]
        for k in oldest:
            _PRICE_CACHE.pop(k, None)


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
    market_close_hour: int = MARKET_CLOSE_HOUR,
) -> Optional[Dict[str, Any]]:
    """
    Pure raw % price reaction calculator.

    Rules:
      - If filing is on a trading day AFTER `market_close_hour` (17:00 BRT for B3,
        16:00 ET for US), `before_date` is that same trading day; otherwise
        `before_date` is the last trading day strictly before `published_at.date()`.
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
    after_close = pub_dt.hour >= market_close_hour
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


def _resolve_candidate_tickers(row: Dict[str, Any], watch_by_root: Dict[str, str]) -> List[str]:
    """
    Returns ordered candidate `.SA` tickers for a news row (skips BDR/ETF/CRI).
    If the exact share class is known (cache or watchlist), returns `[ticker]`.
    For unknown/uncached tickers, only speculatively probes `4.SA`/`3.SA` (or
    `11.SA` for FIIs) on material/proventos filings to avoid hammering Yahoo
    with hundreds of routine BDR/ETF/illiquid symbols.
    """
    if row.get("instrument") in ("bdr", "etf", "cri_cra"):
        return []
    metrics = row.get("metrics")
    if isinstance(metrics, dict) and metrics.get("ticker"):
        t = str(metrics["ticker"]).upper()
        return [t if t.endswith(".SA") else f"{t}.SA"]

    root = extract_ticker_root(row.get("asset") or "")
    if not root or len(root) != 4:
        return []
    if root in watch_by_root:
        t = watch_by_root[root]
        return [t if t.endswith(".SA") else f"{t}.SA"]

    # Skip speculative lookups on routine/other uncached filings (mostly BDR/ETF noise)
    cat = row.get("category")
    if cat is not None and cat not in ("material", "proventos"):
        return []

    if row.get("instrument") == "fii":
        return [f"{root}11.SA"]
    return [f"{root}4.SA", f"{root}3.SA"]


def _extract_series_and_volume(df: Any, tickers: List[str]) -> Dict[str, Tuple[Dict[datetime.date, float], float]]:
    fetched: Dict[str, Tuple[Dict[datetime.date, float], float]] = {t: ({}, 0.0) for t in tickers}
    if df is None or df.empty:
        return fetched
    try:
        close_df = df["Close"] if "Close" in df else df
        vol_df = df["Volume"] if "Volume" in df else None

        if len(tickers) == 1 and not hasattr(close_df, "columns"):
            t = tickers[0]
            closes = {idx.date(): float(val) for idx, val in close_df.dropna().items() if float(val) > 0}
            avg_vol = float(vol_df.dropna().mean()) if (vol_df is not None and not vol_df.dropna().empty) else 0.0
            fetched[t] = (closes, avg_vol)
        elif hasattr(close_df, "columns"):
            for t in tickers:
                if t in close_df.columns:
                    closes = {idx.date(): float(val) for idx, val in close_df[t].dropna().items() if float(val) > 0}
                    avg_vol = 0.0
                    if vol_df is not None and hasattr(vol_df, "columns") and t in vol_df.columns:
                        vs = vol_df[t].dropna()
                        if not vs.empty:
                            avg_vol = float(vs.mean())
                    fetched[t] = (closes, avg_vol)
    except Exception as e:
        logger.debug("Failed to parse reaction download frame: %s", e)
    return fetched


def _fetch_closes_batch(
    tickers: List[str],
    start_date: datetime.date,
    end_date: datetime.date,
) -> Dict[str, Tuple[Dict[datetime.date, float], float]]:
    """Fetches daily closes + average volume for `[start_date, end_date]` in one batch."""
    now = time.time()
    start_iso = start_date.isoformat()
    end_iso = end_date.isoformat()
    result: Dict[str, Tuple[Dict[datetime.date, float], float]] = {}
    to_fetch: List[str] = []

    with _CACHE_LOCK:
        for t in tickers:
            key = (t, start_iso, end_iso)
            cached = _PRICE_CACHE.get(key)
            if cached and (now - cached[1]) < _CACHE_TTL_SECONDS:
                result[t] = cached[0]
            else:
                to_fetch.append(t)

    if not to_fetch:
        return result

    yf_logger = logging.getLogger("yfinance")
    prev_level = yf_logger.level
    yf_logger.setLevel(logging.CRITICAL)
    try:
        df = yf.download(
            to_fetch,
            start=start_iso,
            end=end_iso,
            progress=False,
            auto_adjust=False,
            threads=True,
        )
    except Exception as e:
        logger.warning("Batched reaction price download failed: %s", e)
        return result
    finally:
        yf_logger.setLevel(prev_level)

    fetched = _extract_series_and_volume(df, to_fetch)
    with _CACHE_LOCK:
        for t, entry in fetched.items():
            _PRICE_CACHE[(t, start_iso, end_iso)] = (entry, now)
            result[t] = entry
        _prune_price_cache(now)

    return result


def attach_price_reactions(
    rows: List[Dict[str, Any]],
    watchlist_tickers: Optional[List[str]] = None,
    fetch_fn=_fetch_closes_batch,
) -> None:
    """In-place attaches `reaction` ({pct, is_live, ticker} or None) to each news row."""
    watch_by_root: Dict[str, str] = {}
    for raw in watchlist_tickers or []:
        t = raw.strip().upper()
        r = extract_ticker_root(t)
        if r and r not in watch_by_root:
            watch_by_root[r] = t

    row_candidates: List[List[str]] = []
    unique_tickers: Set[str] = set()
    pub_dates: List[datetime.date] = []

    speculative_roots: Set[str] = set()
    for row in rows:
        pub_dt = _parse_published_dt(row.get("published_at"))
        cands = _resolve_candidate_tickers(row, watch_by_root) if pub_dt is not None else []
        if len(cands) > 1:
            root = extract_ticker_root(row.get("asset") or "")
            if root not in speculative_roots and len(speculative_roots) >= _MAX_SPECULATIVE_ROOTS:
                cands = []
            elif root:
                speculative_roots.add(root)
        row_candidates.append(cands)
        if cands and pub_dt is not None:
            pub_dates.append(pub_dt.date())
            unique_tickers.update(cands)

    if not unique_tickers or not pub_dates:
        for row in rows:
            row["reaction"] = None
        return

    today = datetime.date.today()
    start_date = min(pub_dates) - datetime.timedelta(days=_WINDOW_PAD_DAYS)
    end_date = min(max(pub_dates) + datetime.timedelta(days=_WINDOW_PAD_DAYS), today + datetime.timedelta(days=1))

    batch_data = fetch_fn(sorted(unique_tickers), start_date, end_date)

    for row, cands in zip(rows, row_candidates):
        if not cands:
            row["reaction"] = None
            continue
        metrics = row.get("metrics") or {}
        best_ticker: Optional[str] = None
        best_reaction: Optional[Dict[str, Any]] = None
        best_vol = -1.0

        for ticker in cands:
            entry = batch_data.get(ticker)
            if not entry:
                continue
            closes, avg_vol = entry if isinstance(entry, tuple) else (entry, 0.0)
            reaction = compute_price_reaction(
                closes,
                row.get("published_at"),
                current_price=metrics.get("price"),
            )
            if reaction is not None and avg_vol > best_vol:
                best_vol = avg_vol
                best_ticker = ticker
                best_reaction = reaction

        if best_reaction is not None and best_ticker is not None:
            best_reaction["ticker"] = best_ticker
            row["reaction"] = best_reaction
        else:
            row["reaction"] = None


def attach_us_price_reactions(
    rows: List[Dict[str, Any]],
    fetch_fn=_fetch_closes_batch,
) -> None:
    """In-place attaches raw % US price reactions (16:00 ET cutoff, no `.SA` suffix)."""
    row_tickers: List[Optional[str]] = []
    unique_tickers: Set[str] = set()
    pub_dates: List[datetime.date] = []

    for row in rows:
        pub_dt = _parse_published_dt(row.get("published_at"))
        asset = (row.get("asset") or "").strip().upper()
        if pub_dt is None or not asset:
            row_tickers.append(None)
            continue
        yf_sym = asset.replace(".", "-")
        row_tickers.append(yf_sym)
        unique_tickers.add(yf_sym)
        pub_dates.append(pub_dt.date())

    if not unique_tickers or not pub_dates:
        for row in rows:
            row["reaction"] = None
        return

    today = datetime.date.today()
    start_date = min(pub_dates) - datetime.timedelta(days=_WINDOW_PAD_DAYS)
    end_date = min(max(pub_dates) + datetime.timedelta(days=_WINDOW_PAD_DAYS), today + datetime.timedelta(days=1))
    batch_data = fetch_fn(sorted(unique_tickers), start_date, end_date)

    for row, ticker in zip(rows, row_tickers):
        if not ticker:
            row["reaction"] = None
            continue
        entry = batch_data.get(ticker)
        if not entry:
            row["reaction"] = None
            continue
        closes = entry[0] if isinstance(entry, tuple) else entry
        metrics = row.get("metrics") or {}
        reaction = compute_price_reaction(
            closes,
            row.get("published_at"),
            current_price=metrics.get("price"),
            market_close_hour=16,  # US NYSE/Nasdaq close (16:00 ET)
        )
        if reaction is not None:
            reaction["ticker"] = ticker
        row["reaction"] = reaction


def reset_reaction_cache() -> None:
    """Test helper."""
    with _CACHE_LOCK:
        _PRICE_CACHE.clear()
