"""
SEC EDGAR US News Feed service.

Fetches filings for US watchlist tickers (configured US Stocks + US REITs, or
defaults) via `data.sec.gov/submissions/CIK{cik}.json`, persists them into the
shared `News` table with `market='US'` and `tz='America/New_York'`, and enriches
each row with cached US metrics and raw % US price reactions (16:00 ET cutoff).
"""
import datetime
import json
import logging
from typing import Any, Dict, List, Optional, Set

from ..config import DEFAULT_US_REITS, DEFAULT_US_STOCKS
from ..models import News, ParsedMetricsCache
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


def _build_us_metrics_cache() -> Dict[str, Dict[str, Any]]:
    """Loads exact-ticker cached US payloads from `ParsedMetricsCache`."""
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
    return cache


def _attach_us_metrics(rows: List[Dict[str, Any]]) -> None:
    cache = _build_us_metrics_cache()
    for row in rows:
        t = normalize_us_ticker(row.get("asset") or "")
        payload = cache.get(t)
        row["metrics"] = summarize_metrics(t, payload) if payload else None


def _persist_sec_filings(filings: List[Dict[str, Any]], cutoff_date: datetime.date) -> int:
    """Stores recent SEC filings into `News(market='US')`, skipping duplicates by link."""
    stored = 0
    for f in filings:
        pub_dt: datetime.datetime = f["published_at"]
        if pub_dt.date() < cutoff_date:
            continue
        link = f["link"]
        if News.select().where(News.link == link).exists():
            continue
        category, news_type = classify_sec_filing(
            f["form_type"], items=f.get("items"), description=f.get("description")
        )
        title = f"{f['company']} ({f['ticker']}) - {news_type}"
        is_amendment = f["form_type"].endswith("/A")
        try:
            News.create(
                title=title,
                link=link,
                published_at=pub_dt,
                source="SEC",
                market="US",
                asset=f["ticker"],
                segment=None,
                company=f["company"],
                news_type=news_type,
                category=category,
                instrument="stock",
                is_correction=is_amendment,
                form_type=f["form_type"],
                items=f.get("items"),
                cik=f["cik"],
                accession=f["accession"],
                tz="America/New_York",
            )
            stored += 1
        except Exception as e:
            logger.debug("SEC filing insert skipped (%s): %s", f.get("accession"), e)
    return stored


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
    for t in targets:
        comp = lookup_sec_company(t)
        if not comp:
            continue
        filings = fetch_company_submissions(comp["cik"], comp["ticker"])
        _persist_sec_filings(filings, cutoff_date=persist_cutoff)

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
        query = query.where(News.category.in_(cat_list))

    if explicit_tickers:
        query = query.where(News.asset.in_(explicit_tickers))

    type_filters = [t.lower() for t in _parse_csv(types)]
    fetch_limit = MAX_SEC_LIMIT if type_filters else safe_limit
    rows = list(query.order_by(News.published_at.desc()).limit(fetch_limit).dicts())

    if type_filters:
        rows = [
            r for r in rows
            if any(tf in (r.get("news_type") or "").lower() or tf == (r.get("form_type") or "").lower() for tf in type_filters)
        ][:safe_limit]

    parsed_form4_fetches = 0
    for row in rows:
        row["in_watchlist"] = normalize_us_ticker(row.get("asset") or "") in watch_set
        row["provento"] = None
        row["insider"] = None
        row["linked_adr"] = get_linked_counterpart(row.get("asset") or "", "US")

        if row.get("form_type") in ("4", "4/A") and row.get("cik") and row.get("accession") and parsed_form4_fetches < 12:
            trades = get_or_fetch_form4_trades(
                cik=row["cik"],
                ticker=row.get("asset") or "",
                accession=row["accession"],
                link=row.get("link") or "",
            )
            parsed_form4_fetches += 1
            sig = summarize_form4_signal(trades)
            if sig:
                row["insider"] = sig
                if sig["action"] == "BUY":
                    row["category"] = "insider"
                    if row.get("id"):
                        News.update(category="insider").where(News.id == row["id"]).execute()
                elif sig["action"] == "LARGE_SELL":
                    row["category"] = "insider"
                    if row.get("id"):
                        News.update(category="insider").where(News.id == row["id"]).execute()

    _attach_us_metrics(rows)
    if include_reaction:
        attach_us_price_reactions(rows)
    else:
        for row in rows:
            row["reaction"] = None

    return rows
