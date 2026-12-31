"""
SEC EDGAR US News Feed service.

Fetches filings for US watchlist tickers (configured US Stocks + US REITs, or
defaults) via `data.sec.gov/submissions/CIK{cik}.json`, persists them into the
shared `News` table with `market='US'` and `tz='America/New_York'`, and enriches
each row with cached US metrics and raw % US price reactions (16:00 ET cutoff).
"""
import concurrent.futures
import datetime
import json
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Set

from ..config import DEFAULT_US_REITS, DEFAULT_US_STOCKS
from ..database import db
from ..models import News, ParsedMetricsCache, SecCompany
from ..providers.sec_provider import (
    fetch_company_submissions,
    lookup_sec_company,
    normalize_us_ticker,
    sync_sec_companies,
)
from .news_enrichment import summarize_metrics
from .reaction_service import attach_us_price_reactions
from .sec_classifier import classify_sec_filing
from .sec_insider_service import (
    get_linked_counterpart,
    get_or_fetch_form4_trades,
    summarize_form4_signal,
)

logger = logging.getLogger(__name__)

MAX_SEC_LIMIT = 500
DEFAULT_SEC_LIMIT = 200
MAX_WATCHLIST_COMPANIES = 25


def _parse_date_str(val: Optional[str]) -> Optional[datetime.date]:
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(val.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _parse_csv(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


_US_METRICS_CACHE_TTL = 60.0
_US_METRICS_LOCK = threading.Lock()
_US_METRICS_CACHE: Optional[Dict[str, Dict[str, Any]]] = None
_US_METRICS_CACHED_AT: float = 0.0


def invalidate_us_metrics_cache() -> None:
    """Invalidates the short-TTL in-memory US metrics cache."""
    global _US_METRICS_CACHE, _US_METRICS_CACHED_AT
    with _US_METRICS_LOCK:
        _US_METRICS_CACHE = None
        _US_METRICS_CACHED_AT = 0.0


def _build_us_metrics_cache() -> Dict[str, Dict[str, Any]]:
    """Loads exact-ticker cached US payloads from `ParsedMetricsCache` (60s in-memory TTL)."""
    global _US_METRICS_CACHE, _US_METRICS_CACHED_AT
    now = time.monotonic()
    with _US_METRICS_LOCK:
        if _US_METRICS_CACHE is not None and (now - _US_METRICS_CACHED_AT) < _US_METRICS_CACHE_TTL:
            return _US_METRICS_CACHE

    cache: Dict[str, Dict[str, Any]] = {}
    try:
        for rec in ParsedMetricsCache.select(ParsedMetricsCache.ticker, ParsedMetricsCache.data).iterator():
            t = (rec.ticker or "").upper()
            if not t or t.startswith("__") or t.endswith(".SA"):
                continue
            try:
                payload = json.loads(rec.data)
            except Exception:
                continue
            if isinstance(payload, dict) and not payload.get("_error") and payload.get("price") is not None:
                cache[normalize_us_ticker(t)] = payload
    except Exception as e:
        logger.debug("US metrics cache read skipped: %s", e)

    with _US_METRICS_LOCK:
        _US_METRICS_CACHE = cache
        _US_METRICS_CACHED_AT = time.monotonic()
    return cache


def _attach_us_metrics(rows: List[Dict[str, Any]]) -> None:
    cache = _build_us_metrics_cache()
    for row in rows:
        t = normalize_us_ticker(row.get("asset") or "")
        payload = cache.get(t)
        row["metrics"] = summarize_metrics(t, payload) if payload else None


_BATCH_INSERT_SIZE = 500


def _persist_sec_filings(filings: List[Dict[str, Any]], cutoff_date: datetime.date) -> int:
    """Batch-stores recent SEC filings into `News(market='US')`, skipping duplicates by link."""
    candidates: List[Dict[str, Any]] = []
    for f in filings:
        pub_dt: datetime.datetime = f["published_at"]
        if pub_dt.date() < cutoff_date:
            continue
        category, news_type = classify_sec_filing(
            f["form_type"], items=f.get("items"), description=f.get("description")
        )
        title = f"{f['company']} ({f['ticker']}) - {news_type}"
        is_amendment = f["form_type"].endswith("/A")
        candidates.append({
            "title": title,
            "link": f["link"],
            "published_at": pub_dt,
            "source": "SEC",
            "market": "US",
            "asset": f["ticker"],
            "segment": None,
            "company": f["company"],
            "news_type": news_type,
            "category": category,
            "instrument": "stock",
            "is_correction": is_amendment,
            "form_type": f["form_type"],
            "items": f.get("items"),
            "cik": f["cik"],
            "accession": f["accession"],
            "tz": "",
        })

    if not candidates:
        return 0

    links = [c["link"] for c in candidates]
    existing_links = set()
    for i in range(0, len(links), _BATCH_INSERT_SIZE):
        batch_links = links[i : i + _BATCH_INSERT_SIZE]
        for r in News.select(News.link).where(News.link.in_(batch_links)):
            existing_links.add(r.link)

    seen_new = set()
    new_records: List[Dict[str, Any]] = []
    for c in candidates:
        lk = c["link"]
        if lk not in existing_links and lk not in seen_new:
            seen_new.add(lk)
            new_records.append(c)

    if not new_records:
        return 0

    try:
        with db.atomic():
            for i in range(0, len(new_records), _BATCH_INSERT_SIZE):
                News.insert_many(new_records[i : i + _BATCH_INSERT_SIZE]).on_conflict_ignore().execute()
        return len(new_records)
    except Exception as e:
        logger.debug("SEC batch filing insert failed: %s", e)
        return 0


def fetch_and_store_sec_news(
    target_date_str: Optional[str] = None,
    watch: Optional[str] = None,
    from_date_str: Optional[str] = None,
    to_date_str: Optional[str] = None,
    categories: Optional[str] = None,
    types: Optional[str] = None,
    tickers: Optional[str] = None,
    include_reaction: bool = True,
    limit: int = DEFAULT_SEC_LIMIT,
) -> List[Dict[str, Any]]:
    """
    Fetches SEC EDGAR filings for US watchlist tickers (or defaults), persists
    new filings into `News(market='US')`, and returns filtered, enriched rows.
    """
    today = datetime.date.today()
    parsed_from = _parse_date_str(from_date_str)
    parsed_to = _parse_date_str(to_date_str)
    parsed_single = _parse_date_str(target_date_str)

    if parsed_from or parsed_to:
        start_date = parsed_from or parsed_to or today
        end_date = parsed_to or parsed_from or today
    elif parsed_single:
        start_date = parsed_single
        end_date = parsed_single
    else:
        # Default to last 7 days for SEC watchlist so the feed is immediately useful
        end_date = today
        start_date = today - datetime.timedelta(days=6)

    if start_date > end_date:
        start_date, end_date = end_date, start_date

    watch_list = [normalize_us_ticker(t) for t in _parse_csv(watch)]
    if not watch_list:
        watch_list = [normalize_us_ticker(t) for t in (DEFAULT_US_STOCKS + DEFAULT_US_REITS)]
    watch_set: Set[str] = set(watch_list)

    explicit_tickers = [normalize_us_ticker(t) for t in _parse_csv(tickers)]
    targets = explicit_tickers if explicit_tickers else watch_list
    targets = list(dict.fromkeys(targets))[:MAX_WATCHLIST_COMPANIES]

    sync_sec_companies()
    persist_cutoff = min(start_date, today - datetime.timedelta(days=90))

    # Resolve all target tickers in a single DB query (with dashed-ticker fallback)
    found_by_ticker: Dict[str, Dict[str, str]] = {}
    if targets:
        try:
            for row in SecCompany.select().where(SecCompany.ticker.in_(targets)):
                found_by_ticker[row.ticker] = {"cik": row.cik, "ticker": row.ticker, "name": row.name}
        except Exception as e:
            logger.debug("Batch SecCompany lookup failed: %s", e)

    resolved: List[Dict[str, str]] = []
    for t in targets:
        comp = found_by_ticker.get(t)
        if not comp and "-" in t:
            comp = lookup_sec_company(t)
        if comp:
            resolved.append(comp)

    all_filings: List[Dict[str, Any]] = []
    if resolved:
        workers = min(4, len(resolved))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(fetch_company_submissions, comp["cik"], comp["ticker"])
                for comp in resolved
            ]
            for fut in concurrent.futures.as_completed(futures):
                try:
                    all_filings.extend(fut.result() or [])
                except Exception as e:
                    logger.debug("SEC submission worker failed: %s", e)

    if all_filings:
        _persist_sec_filings(all_filings, cutoff_date=persist_cutoff)

    from_dt = datetime.datetime.combine(start_date, datetime.time.min)
    to_dt = datetime.datetime.combine(end_date, datetime.time.max)
    safe_limit = max(1, min(int(limit or DEFAULT_SEC_LIMIT), MAX_SEC_LIMIT))

    query = News.select().where(
        (News.market == "US")
        & (News.published_at >= from_dt)
        & (News.published_at <= to_dt)
    )

    cat_list = [c.lower() for c in _parse_csv(categories)]
    if cat_list:
        cat_cond = News.category.in_(cat_list)
        if "insider" in cat_list:
            cat_cond = cat_cond | (
                News.form_type.in_(["4", "4/A"]) & (News.category == "routine")
            )
        query = query.where(cat_cond)

    if explicit_tickers:
        query = query.where(News.asset.in_(explicit_tickers))

    type_filters = [t.lower() for t in _parse_csv(types)]
    fetch_limit = MAX_SEC_LIMIT if (type_filters or (cat_list and "insider" in cat_list)) else safe_limit
    rows = list(query.order_by(News.published_at.desc()).limit(fetch_limit).dicts())

    if type_filters:
        rows = [
            r for r in rows
            if any(tf in (r.get("news_type") or "").lower() or tf == (r.get("form_type") or "").lower() for tf in type_filters)
        ][:safe_limit]

    from .news_service import resolve_news_tz

    form4_candidates: List[Dict[str, Any]] = []
    for row in rows:
        row["tz"] = resolve_news_tz(row.get("market"), row.get("tz"))
        row["in_watchlist"] = normalize_us_ticker(row.get("asset") or "") in watch_set
        row["provento"] = None
        row["insider"] = None
        row["linked_adr"] = get_linked_counterpart(row.get("asset") or "", "US")
        if row.get("form_type") in ("4", "4/A") and row.get("cik") and row.get("accession") and len(form4_candidates) < 12:
            form4_candidates.append(row)

    trades_by_accession: Dict[str, List[Dict[str, Any]]] = {}
    if form4_candidates:
        workers = min(4, len(form4_candidates))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            fut_map = {
                executor.submit(
                    get_or_fetch_form4_trades,
                    row["cik"],
                    row.get("asset") or "",
                    row["accession"],
                    row.get("link") or "",
                ): row["accession"]
                for row in form4_candidates
            }
            for fut in concurrent.futures.as_completed(fut_map):
                acc = fut_map[fut]
                try:
                    trades_by_accession[acc] = fut.result() or []
                except Exception as e:
                    logger.debug("Form 4 worker failed for %s: %s", acc, e)

    promote_ids: List[int] = []
    for row in form4_candidates:
        trades = trades_by_accession.get(row["accession"]) or []
        sig = summarize_form4_signal(trades)
        if sig:
            row["insider"] = sig
            if sig["action"] in ("BUY", "LARGE_SELL"):
                row["category"] = "insider"
                if row.get("id"):
                    promote_ids.append(row["id"])

    if promote_ids:
        News.update(category="insider").where(News.id.in_(promote_ids)).execute()

    if cat_list and "insider" in cat_list:
        rows = [r for r in rows if (r.get("category") or "other") in cat_list][:safe_limit]

    _attach_us_metrics(rows)
    if include_reaction:
        attach_us_price_reactions(rows)
    else:
        for row in rows:
            row["reaction"] = None

    return rows
