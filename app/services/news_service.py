import datetime
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import IndexComposition, News, NewsFetchLog
from .news_classifier import classify_category, classify_instrument, extract_ticker_root
from .news_enrichment import attach_metrics_context
from .news_parser import learn_aliases, parse_headline
from .proventos_service import attach_proventos_to_news
from .reaction_service import (
    _fetch_closes_batch,
    _resolve_candidate_tickers,
    attach_price_reactions,
)

logger = logging.getLogger(__name__)

_aliases_bootstrapped = False
_backfill_completed = False
_ALIAS_BOOTSTRAP_LIMIT = 5000
_TODAY_FETCH_COOLDOWN_SECONDS = 60.0
_today_fetch_lock = threading.Lock()
_last_today_fetch_ts: float = 0.0
_BATCH_INSERT_SIZE = 500
MAX_FETCH_CHUNK_DAYS = 7
MAX_NEWS_LIMIT = 500
DEFAULT_NEWS_LIMIT = 200
DEFAULT_ROUTINE_RETENTION_DAYS = 90

_B3_DETAIL_BASE = "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail"
_B3_LINK_RE = re.compile(
    r"^https://sistemasweb\.b3\.com\.br/PlantaoNoticias/Noticias/Detail"
    r"\?idNoticia=(\d+)&agencia=18&dataNoticia=(\d{4}-\d{2}-\d{2})$"
)


def compact_b3_link(link: str) -> str:
    """Stores B3 Plantão detail URLs as compact `b3:<idNoticia>` tokens (~90% smaller)."""
    if not link:
        return ""
    m = _B3_LINK_RE.match(link.strip())
    if m:
        return f"b3:{m.group(1)}"
    return link


def expand_news_link(link: Optional[str], published_at: Any = None) -> str:
    """Expands compact `b3:<idNoticia>` tokens back to full B3 Plantão detail URLs."""
    if not link:
        return ""
    if link.startswith("b3:"):
        rest = link[3:]
        if ":" in rest:
            id_noticia, date_str = rest.split(":", 1)
        elif isinstance(published_at, datetime.datetime):
            id_noticia, date_str = rest, published_at.strftime("%Y-%m-%d")
        elif isinstance(published_at, datetime.date):
            id_noticia, date_str = rest, published_at.isoformat()
        elif isinstance(published_at, str) and len(published_at) >= 10:
            id_noticia, date_str = rest, published_at[:10]
        else:
            id_noticia, date_str = rest, datetime.date.today().isoformat()
        return f"{_B3_DETAIL_BASE}?idNoticia={id_noticia}&agencia=18&dataNoticia={date_str}"
    return link


def resolve_news_tz(market: Optional[str], tz: Optional[str] = None) -> str:
    """Resolves timezone implicitly from `market` when not explicitly stored."""
    if tz:
        return tz
    return "America/New_York" if (market or "").strip().upper() == "US" else "America/Sao_Paulo"


def prune_old_routine_news(retention_days: int = DEFAULT_ROUTINE_RETENTION_DAYS) -> int:
    """
    Deletes low-signal `routine` and `other` filings older than `retention_days`.
    Preserves 100% of `material`, `proventos`, and `insider` filings.
    """
    safe_days = max(1, int(retention_days))
    cutoff_dt = datetime.datetime.combine(
        datetime.date.today() - datetime.timedelta(days=safe_days),
        datetime.time.min,
    )
    deleted = (
        News.delete()
        .where((News.category.in_(["routine", "other"])) & (News.published_at < cutoff_dt))
        .execute()
    )
    if deleted:
        logger.info("Pruned %d routine/other news rows older than %d days", deleted, safe_days)
    return int(deleted)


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
    """Bootstraps name->ticker aliases once from the most recent 5,000 BR headlines."""
    global _aliases_bootstrapped
    if _aliases_bootstrapped:
        return False
    try:
        recent_titles = (
            News.select(News.title)
            .where(News.market == "BR")
            .order_by(News.published_at.desc())
            .limit(_ALIAS_BOOTSTRAP_LIMIT)
            .iterator()
        )
        learn_aliases(r.title for r in recent_titles)
        _aliases_bootstrapped = True
        return True
    except Exception as e:
        logger.warning("Alias refresh failed: %s", e)
    return False


def reset_news_runtime_state() -> None:
    """Test helper to reset one-shot alias/backfill flags and today cooldown."""
    global _aliases_bootstrapped, _backfill_completed, _last_today_fetch_ts
    _aliases_bootstrapped = False
    _backfill_completed = False
    with _today_fetch_lock:
        _last_today_fetch_ts = 0.0


def backfill_parsed_news(recheck_missing_assets: bool = False, limit: int = 5000) -> int:
    """Populates persisted parsed columns in fast batches for legacy rows missing them."""
    global _backfill_completed
    if _backfill_completed and not recheck_missing_assets:
        return 0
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
            _backfill_completed = True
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
        _backfill_completed = True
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

    candidates: List[Dict[str, Any]] = []
    for item in data:
        msg = item.get("NwsMsg", {})
        if "id" in msg and "headline" in msg:
            id_noticia = msg["id"]
            title = msg["headline"]
            dt = msg.get("dateTime", "")
            date_param = dt[:10] if dt else end_str
            compact_link = f"b3:{id_noticia}"
            legacy_link = (
                f"{_B3_DETAIL_BASE}"
                f"?idNoticia={id_noticia}&agencia=18&dataNoticia={date_param}"
            )
            try:
                pub_dt = (
                    datetime.datetime.strptime(dt, "%Y-%m-%d %H:%M:%S")
                    if dt
                    else datetime.datetime.now()
                )
            except ValueError:
                pub_dt = datetime.datetime.now()

            meta = _enrich_title(title)
            candidates.append({
                "title": title,
                "link": compact_link,
                "_legacy_link": legacy_link,
                "published_at": pub_dt,
                "source": "B3",
                "market": "BR",
                "asset": meta["asset"],
                "segment": meta["segment"],
                "company": meta["company"],
                "news_type": meta["news_type"],
                "category": meta["category"],
                "instrument": meta["instrument"],
                "is_correction": meta["is_correction"],
                "tz": "",
            })

    if candidates:
        all_links = []
        for c in candidates:
            all_links.append(c["link"])
            all_links.append(c["_legacy_link"])
        existing_links = set()
        for i in range(0, len(all_links), _BATCH_INSERT_SIZE):
            batch_links = all_links[i : i + _BATCH_INSERT_SIZE]
            for r in News.select(News.link).where(News.link.in_(batch_links)):
                existing_links.add(r.link)

        seen_new = set()
        new_records: List[Dict[str, Any]] = []
        for c in candidates:
            lk = c["link"]
            legacy_lk = c.pop("_legacy_link")
            if lk not in existing_links and legacy_lk not in existing_links and lk not in seen_new:
                seen_new.add(lk)
                new_records.append(c)

        if new_records:
            with db.atomic():
                for i in range(0, len(new_records), _BATCH_INSERT_SIZE):
                    News.insert_many(new_records[i : i + _BATCH_INSERT_SIZE]).on_conflict_ignore().execute()
            new_count = len(new_records)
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

    global _last_today_fetch_ts
    logged = _get_logged_dates(start_date, end_date)
    chunks = compute_fetch_chunks(start_date, end_date, logged, today=today)
    for chunk_start, chunk_end in chunks:
        is_today_only = chunk_start == today and chunk_end == today
        if is_today_only:
            now_mono = time.monotonic()
            with _today_fetch_lock:
                if _last_today_fetch_ts > 0 and (now_mono - _last_today_fetch_ts) < _TODAY_FETCH_COOLDOWN_SECONDS:
                    logger.debug("Skipping B3 today fetch (cooldown active)")
                    continue
        try:
            _fetch_b3_chunk(chunk_start, chunk_end)
            _mark_dates_fetched(chunk_start, chunk_end, today=today)
            if chunk_end >= today:
                with _today_fetch_lock:
                    _last_today_fetch_ts = time.monotonic()
        except Exception as e:
            logger.error("Failed to fetch news chunk %s..%s: %s", chunk_start, chunk_end, e)

    refreshed = _refresh_aliases()
    backfill_parsed_news(recheck_missing_assets=refreshed)

    from_dt = datetime.datetime.combine(start_date, datetime.time.min)
    to_dt = datetime.datetime.combine(end_date, datetime.time.max)
    safe_limit = max(1, min(int(limit or DEFAULT_NEWS_LIMIT), MAX_NEWS_LIMIT))

    query = News.select().where(
        (News.market == "BR") & (News.published_at >= from_dt) & (News.published_at <= to_dt)
    )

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
        row["link"] = expand_news_link(row.get("link"), row.get("published_at"))
        row["tz"] = resolve_news_tz(row.get("market"), row.get("tz"))
        asset_root = extract_ticker_root(row.get("asset") or "")
        row["in_watchlist"] = bool(asset_root and asset_root in watchlist_roots)

    attach_metrics_context(rows, watchlist_tickers=watchlist_tickers)
    attach_proventos_to_news(rows)
    if include_reaction:
        attach_price_reactions(rows, watchlist_tickers=watchlist_tickers)
    else:
        for row in rows:
            row["reaction"] = None
    return rows


def compute_ticker_news_stats(
    rows: List[Dict[str, Any]],
    days: int = 90,
    today: Optional[datetime.date] = None,
) -> Dict[str, Any]:
    """
    Computes category counts, 7-day vs. 90-day weekly average, and a
    `filing_burst` flag (True when last 7 days have >= 3 filings AND >= 3x the
    prior weekly average).
    """
    ref_today = today or datetime.date.today()
    cutoff_7d = ref_today - datetime.timedelta(days=6)

    by_category = {"material": 0, "proventos": 0, "routine": 0, "other": 0}
    last_7d_count = 0

    for row in rows:
        cat = row.get("category") or "other"
        by_category[cat] = by_category.get(cat, 0) + 1
        pub = row.get("published_at")
        pub_date: Optional[datetime.date] = None
        if isinstance(pub, datetime.datetime):
            pub_date = pub.date()
        elif isinstance(pub, str) and len(pub) >= 10:
            pub_date = _parse_date_str(pub[:10])
        if pub_date and pub_date >= cutoff_7d:
            last_7d_count += 1

    total = len(rows)
    total_weeks = max(days / 7.0, 1.0)
    weekly_avg = round(total / total_weeks, 2)

    prior_count = total - last_7d_count
    prior_weeks = max((days - 7) / 7.0, 1.0)
    prior_weekly_avg = prior_count / prior_weeks
    filing_burst = last_7d_count >= 3 and (
        prior_weekly_avg == 0 or last_7d_count >= 3.0 * prior_weekly_avg
    )

    return {
        "total": total,
        "by_category": by_category,
        "last_7d_count": last_7d_count,
        "weekly_avg": weekly_avg,
        "filing_burst": filing_burst,
    }


def get_ticker_news_history(
    root: str,
    days: int = 90,
    market: str = "BR",
    fetch_prices_fn=_fetch_closes_batch,
) -> Dict[str, Any]:
    """
    Returns the last `days` of filings for a ticker (B3 4-char root or US ticker)
    along with category stats, filing-burst flag, cached metrics, and a daily
    price sparkline.
    """
    mkt = (market or "BR").strip().upper()
    norm_root = (root or "").strip().upper().replace(".", "-") if mkt == "US" else extract_ticker_root(root)
    safe_days = max(7, min(int(days or 90), 365))
    today = datetime.date.today()
    start_date = today - datetime.timedelta(days=safe_days)
    start_dt = datetime.datetime.combine(start_date, datetime.time.min)

    if mkt == "BR":
        backfill_parsed_news(limit=2000)

    rows = list(
        News.select()
        .where((News.market == mkt) & (News.asset == norm_root) & (News.published_at >= start_dt))
        .order_by(News.published_at.desc())
        .limit(200)
        .dicts()
    )
    if mkt == "BR":
        for row in rows:
            if row.get("category") is None:
                row.update(_enrich_title(row.get("title", "")))
            row["link"] = expand_news_link(row.get("link"), row.get("published_at"))
            row["tz"] = resolve_news_tz(row.get("market"), row.get("tz"))
        attach_metrics_context(rows)
    else:
        for row in rows:
            row["tz"] = resolve_news_tz(row.get("market"), row.get("tz"))
        from .sec_news_service import _attach_us_metrics
        _attach_us_metrics(rows)

    stats = compute_ticker_news_stats(rows, days=safe_days, today=today)

    metrics = rows[0].get("metrics") if rows else None
    instrument = rows[0].get("instrument") if rows else "stock"
    if mkt == "US":
        candidates = [norm_root] if norm_root else []
    else:
        sample_row = {"asset": norm_root, "instrument": instrument, "metrics": metrics}
        candidates = _resolve_candidate_tickers(sample_row, {})

    resolved_ticker: Optional[str] = metrics.get("ticker") if isinstance(metrics, dict) else None
    prices: List[Dict[str, Any]] = []
    if candidates:
        batch = fetch_prices_fn(candidates, start_date, today + datetime.timedelta(days=1))
        best_closes: Dict[datetime.date, float] = {}
        best_vol = -1.0
        for cand in candidates:
            entry = batch.get(cand)
            if not entry:
                continue
            closes, avg_vol = entry if isinstance(entry, tuple) else (entry, 0.0)
            if closes and avg_vol > best_vol:
                best_vol = avg_vol
                best_closes = closes
                resolved_ticker = cand
        prices = [
            {"date": d.isoformat(), "close": round(p, 2)}
            for d, p in sorted(best_closes.items())
        ]

    from .sec_insider_service import get_linked_counterpart, get_ticker_insider_summary

    linked_adr = get_linked_counterpart(norm_root, mkt)
    linked_count = 0
    if linked_adr:
        linked_count = (
            News.select()
            .where(
                (News.market == linked_adr["market"])
                & (News.asset == linked_adr["ticker"])
                & (News.published_at >= start_dt)
            )
            .count()
        )
        linked_adr = {**linked_adr, "filings_count": linked_count}

    insider_summary = get_ticker_insider_summary(norm_root, days=safe_days) if mkt == "US" else None

    return {
        "root": norm_root,
        "ticker": resolved_ticker,
        "market": mkt,
        "instrument": instrument,
        "days": safe_days,
        "metrics": metrics,
        "prices": prices,
        "items": rows,
        "linked_adr": linked_adr,
        "insider_summary": insider_summary,
        **stats,
    }
