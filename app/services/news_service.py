import datetime
import logging
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import requests

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import IndexComposition, News, NewsFetchLog
from .news_classifier import classify_category, classify_instrument, extract_ticker_root
from .news_enrichment import attach_metrics_context
from .news_parser import learn_aliases, parse_headline
from .reaction_service import attach_price_reactions

logger = logging.getLogger(__name__)

_alias_count = -1
MAX_FETCH_CHUNK_DAYS = 7
MAX_NEWS_LIMIT = 500
DEFAULT_NEWS_LIMIT = 200


def _enrich_title(title: str) -> Dict[str, Any]:
    """Parses and classifies a B3 headline into DB-ready metadata fields."""
    parsed = parse_headline(title)
    category = classify_category(parsed.get("news_type"), title)
    instrument = classify_instrument(parsed.get("asset"), title)
    return {
        "asset": parsed.get("asset"),
        "segment": parsed.get("segment"),
        "company": parsed.get("company"),
        "news_type": parsed.get("news_type"),
        "category": category,
        "instrument": instrument,
        "is_correction": bool(parsed.get("is_correction")),
        "asset_source": parsed.get("asset_source"),
    }


def _refresh_aliases() -> bool:
    """Re-learns name->ticker aliases from stored headlines when new rows exist."""
    global _alias_count
    try:
        count = News.select().count()
        if count != _alias_count:
            learn_aliases(r.title for r in News.select(News.title).iterator())
            _alias_count = count
            return True
    except Exception as e:
        logger.warning("Alias refresh failed: %s", e)
    return False


def backfill_parsed_news(recheck_missing_assets: bool = False, limit: int = 5000) -> int:
    """Populates persisted parsed columns in fast batches for legacy rows missing them."""
    updated = 0
    try:
        condition = News.category.is_null(True)
        if recheck_missing_assets:
            condition = condition | News.asset.is_null(True)
        pending = list(
            News.select(News.id, News.title, News.asset, News.category)
            .where(condition)
            .order_by(News.published_at.desc())
            .limit(limit)
        )
        if not pending:
            return 0
        params = []
        for row in pending:
            meta = _enrich_title(row.title)
            if row.category is None or (row.asset is None and meta["asset"] is not None):
                params.append((
                    meta["asset"],
                    meta["segment"],
                    meta["company"],
                    meta["news_type"],
                    meta["category"],
                    meta["instrument"],
                    1 if meta["is_correction"] else 0,
                    row.id,
                ))
        if params:
            with db.atomic():
                db.connection().executemany(
                    "UPDATE news SET asset=?, segment=?, company=?, news_type=?, "
                    "category=?, instrument=?, is_correction=? WHERE id=?",
                    params,
                )
            updated = len(params)
            logger.info("Backfilled parsed metadata for %d news rows", updated)
    except Exception as e:
        logger.warning("News backfill skipped: %s", e)
    return updated


def get_watchlist_tickers(watch: Optional[str] = None, index: Optional[str] = None) -> List[str]:
    """Returns full tickers from configured `watch` list + active `index` composition."""
    tickers: List[str] = []
    if watch:
        for raw in watch.split(","):
            t = raw.strip().upper()
            if t:
                tickers.append(t)
    if index:
        try:
            for item in IndexComposition.select().where(IndexComposition.index_name == index.upper()):
                if item.ticker:
                    tickers.append(item.ticker.strip().upper())
        except Exception as e:
            logger.debug("Watchlist index lookup failed for %s: %s", index, e)
    return tickers


def get_watchlist_roots(watch: Optional[str] = None, index: Optional[str] = None) -> Set[str]:
    """Builds the set of 4-char B3 ticker roots in the user's watchlist."""
    return {
        root for root in (extract_ticker_root(t) for t in get_watchlist_tickers(watch, index)) if root
    }


def _parse_date_str(val: Optional[str]) -> Optional[datetime.date]:
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(val.strip(), fmt).date()
        except ValueError:
            continue
    return None


def compute_fetch_chunks(
    start_date: datetime.date,
    end_date: datetime.date,
    fetched_dates: Set[str],
    today: Optional[datetime.date] = None,
    max_chunk_days: int = MAX_FETCH_CHUNK_DAYS,
) -> List[Tuple[datetime.date, datetime.date]]:
    """
    Splits un-fetched days in [start_date, end_date] into contiguous chunks of
    at most `max_chunk_days` days. Past days already in `fetched_dates` are
    skipped; `today` (and any future date) is always included so live news arrives.
    """
    if start_date > end_date:
        start_date, end_date = end_date, start_date
    ref_today = today or datetime.date.today()

    needed: List[datetime.date] = []
    cur = start_date
    while cur <= end_date:
        if cur >= ref_today or cur.isoformat() not in fetched_dates:
            needed.append(cur)
        cur += datetime.timedelta(days=1)

    if not needed:
        return []

    chunks: List[Tuple[datetime.date, datetime.date]] = []
    chunk_start = needed[0]
    prev = needed[0]
    for d in needed[1:]:
        span_days = (d - chunk_start).days + 1
        if (d - prev).days > 1 or span_days > max_chunk_days:
            chunks.append((chunk_start, prev))
            chunk_start = d
        prev = d
    chunks.append((chunk_start, prev))
    return chunks


def _get_logged_dates(start_date: datetime.date, end_date: datetime.date) -> Set[str]:
    try:
        rows = NewsFetchLog.select(NewsFetchLog.fetch_date).where(
            (NewsFetchLog.fetch_date >= start_date.isoformat())
            & (NewsFetchLog.fetch_date <= end_date.isoformat())
        )
        return {r.fetch_date for r in rows}
    except Exception as e:
        logger.debug("NewsFetchLog read skipped: %s", e)
        return set()


def _mark_dates_fetched(start_date: datetime.date, end_date: datetime.date, today: datetime.date) -> None:
    """Logs completed past dates (< today) in `NewsFetchLog` so they aren't re-fetched."""
    now = datetime.datetime.now()
    records = []
    cur = start_date
    while cur <= end_date:
        if cur < today:
            records.append({"fetch_date": cur.isoformat(), "fetched_at": now})
        cur += datetime.timedelta(days=1)
    if not records:
        return
    try:
        with db.atomic():
            NewsFetchLog.insert_many(records).on_conflict_ignore().execute()
    except Exception as e:
        logger.debug("NewsFetchLog write skipped: %s", e)


def _fetch_b3_chunk(chunk_start: datetime.date, chunk_end: datetime.date) -> int:
    """Fetches a single <=7-day window from B3 Plantão de Notícias and persists new rows."""
    start_str = chunk_start.isoformat()
    end_str = chunk_end.isoformat()
    url = (
        "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/ListarTitulosNoticias"
        f"?agencia=18&palavra=&dataInicial={start_str}&dataFinal={end_str}"
    )
    headers = {"User-Agent": "Mozilla/5.0"}
    new_count = 0
    response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
    if response.status_code != 200:
        return 0

    data = response.json()
    new_titles = [
        item.get("NwsMsg", {}).get("headline", "")
        for item in data
        if "headline" in item.get("NwsMsg", {})
    ]
    learn_aliases(new_titles)

    for item in data:
        msg = item.get("NwsMsg", {})
        if "id" in msg and "headline" in msg:
            id_noticia = msg["id"]
            title = msg["headline"]
            dt = msg.get("dateTime", "")
            date_param = dt[:10] if dt else end_str
            full_link = (
                "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail"
                f"?idNoticia={id_noticia}&agencia=18&dataNoticia={date_param}"
            )
            if not News.select().where(News.link == full_link).exists():
                try:
                    pub_dt = (
                        datetime.datetime.strptime(dt, "%Y-%m-%d %H:%M:%S")
                        if dt
                        else datetime.datetime.now()
                    )
                except ValueError:
                    pub_dt = datetime.datetime.now()

                meta = _enrich_title(title)
                News.create(
                    title=title,
                    link=full_link,
                    published_at=pub_dt,
                    source="B3",
                    asset=meta["asset"],
                    segment=meta["segment"],
                    company=meta["company"],
                    news_type=meta["news_type"],
                    category=meta["category"],
                    instrument=meta["instrument"],
                    is_correction=meta["is_correction"],
                )
                new_count += 1
    logger.info("Stored %d new news items for %s..%s", new_count, start_str, end_str)
    return new_count


def _parse_csv_param(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def fetch_and_store_news(
    target_date_str: Optional[str] = None,
    watch: Optional[str] = None,
    index: Optional[str] = None,
    include_reaction: bool = True,
    from_date_str: Optional[str] = None,
    to_date_str: Optional[str] = None,
    categories: Optional[str] = None,
    types: Optional[str] = None,
    tickers: Optional[str] = None,
    limit: int = DEFAULT_NEWS_LIMIT,
) -> List[Dict[str, Any]]:
    """
    Fetches B3 Plantão de Notícias for a single date or date range [from, to],
    skipping past dates already recorded in `NewsFetchLog`, persists parsed &
    classified fields, and returns filtered & enriched rows.
    """
    today = datetime.date.today()
    parsed_from = _parse_date_str(from_date_str)
    parsed_to = _parse_date_str(to_date_str)
    parsed_single = _parse_date_str(target_date_str)

    if parsed_from or parsed_to:
        start_date = parsed_from or parsed_to or today
        end_date = parsed_to or parsed_from or today
    else:
        target = parsed_single or today
        start_date = target
        end_date = target

    if start_date > end_date:
        start_date, end_date = end_date, start_date

    # Cap range at 90 days to protect B3 endpoint from accidental multi-year fetches
    if (end_date - start_date).days > 90:
        start_date = end_date - datetime.timedelta(days=90)

    logged = _get_logged_dates(start_date, end_date)
    chunks = compute_fetch_chunks(start_date, end_date, logged, today=today)
    for chunk_start, chunk_end in chunks:
        try:
            _fetch_b3_chunk(chunk_start, chunk_end)
            _mark_dates_fetched(chunk_start, chunk_end, today=today)
        except Exception as e:
            logger.error("Failed to fetch news chunk %s..%s: %s", chunk_start, chunk_end, e)

    refreshed = _refresh_aliases()
    backfill_parsed_news(recheck_missing_assets=refreshed)

    from_dt = datetime.datetime.combine(start_date, datetime.time.min)
    to_dt = datetime.datetime.combine(end_date, datetime.time.max)
    safe_limit = max(1, min(int(limit or DEFAULT_NEWS_LIMIT), MAX_NEWS_LIMIT))

    query = News.select().where((News.published_at >= from_dt) & (News.published_at <= to_dt))

    cat_list = [c.lower() for c in _parse_csv_param(categories)]
    if cat_list:
        query = query.where(News.category.in_(cat_list))

    ticker_roots = [extract_ticker_root(t) for t in _parse_csv_param(tickers)]
    ticker_roots = [r for r in ticker_roots if r]
    if ticker_roots:
        query = query.where(News.asset.in_(ticker_roots))

    type_filters = [t.lower() for t in _parse_csv_param(types)]
    # When filtering by announcement type substrings, fetch a wider slice before filtering
    fetch_limit = MAX_NEWS_LIMIT if type_filters else safe_limit
    rows = list(query.order_by(News.published_at.desc()).limit(fetch_limit).dicts())

    if type_filters:
        filtered_rows = []
        for row in rows:
            nt = (row.get("news_type") or "").lower()
            if any(tf in nt for tf in type_filters):
                filtered_rows.append(row)
        rows = filtered_rows[:safe_limit]

    watchlist_tickers = get_watchlist_tickers(watch=watch, index=index)
    watchlist_roots = {
        root for root in (extract_ticker_root(t) for t in watchlist_tickers) if root
    }

    for row in rows:
        if row.get("category") is None:
            row.update(_enrich_title(row.get("title", "")))
        asset_root = extract_ticker_root(row.get("asset") or "")
        row["in_watchlist"] = bool(asset_root and asset_root in watchlist_roots)

    attach_metrics_context(rows, watchlist_tickers=watchlist_tickers)
    if include_reaction:
        attach_price_reactions(rows, watchlist_tickers=watchlist_tickers)
    else:
        for row in rows:
            row["reaction"] = None
    return rows
