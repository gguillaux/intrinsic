import datetime
import logging
from typing import Any, Dict, List, Optional, Set

import requests

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import IndexComposition, News
from .news_classifier import classify_category, classify_instrument, extract_ticker_root
from .news_enrichment import attach_metrics_context
from .news_parser import learn_aliases, parse_headline
from .reaction_service import attach_price_reactions

logger = logging.getLogger(__name__)

_alias_count = -1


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
    """Re-learns name->ticker aliases from stored headlines when new rows exist.
    Returns True if the alias table was refreshed.
    """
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
    """
    Builds the set of 4-char B3 ticker roots in the user's watchlist:
    configured tickers (`watch`) + active index composition (`index`).
    """
    return {
        root for root in (extract_ticker_root(t) for t in get_watchlist_tickers(watch, index)) if root
    }


def fetch_and_store_news(
    target_date_str: Optional[str] = None,
    watch: Optional[str] = None,
    index: Optional[str] = None,
    include_reaction: bool = True,
) -> List[Dict[str, Any]]:
    """
    Fetches B3 Plantão de Notícias for a specific date, persists parsed/classified
    fields, and returns enriched rows with `in_watchlist` flag.
    """
    try:
        if target_date_str:
            target_date = datetime.datetime.strptime(target_date_str, "%Y-%m-%d").date()
        else:
            target_date = datetime.date.today()
    except ValueError:
        target_date = datetime.date.today()

    start_date = target_date - datetime.timedelta(days=3)
    endDateStr = target_date.strftime("%Y-%m-%d")
    startDateStr = start_date.strftime("%Y-%m-%d")

    url = (
        "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/ListarTitulosNoticias"
        f"?agencia=18&palavra=&dataInicial={startDateStr}&dataFinal={endDateStr}"
    )

    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            data = response.json()
            new_titles = [
                item.get("NwsMsg", {}).get("headline", "")
                for item in data
                if "headline" in item.get("NwsMsg", {})
            ]
            learn_aliases(new_titles)

            new_count = 0
            for item in data:
                msg = item.get("NwsMsg", {})
                if "id" in msg and "headline" in msg:
                    id_noticia = msg["id"]
                    title = msg["headline"]
                    dt = msg.get("dateTime", "")
                    date_param = dt[:10] if dt else endDateStr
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
            logger.info("Stored %d new news items for %s", new_count, endDateStr)
    except Exception as e:
        logger.error("Failed to fetch news: %s", e)

    refreshed = _refresh_aliases()
    backfill_parsed_news(recheck_missing_assets=refreshed)

    watchlist_tickers = get_watchlist_tickers(watch=watch, index=index)
    watchlist_roots = {
        root for root in (extract_ticker_root(t) for t in watchlist_tickers) if root
    }
    like_str = f"{endDateStr}%"
    rows = list(
        News.select()
        .where(News.published_at ** like_str)
        .order_by(News.published_at.desc())
        .limit(50)
        .dicts()
    )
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
