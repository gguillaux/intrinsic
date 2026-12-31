import datetime
import hmac
import logging
import os
import re
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..services.data_service import (
    fetch_stock_metrics,
    fetch_reit_metrics,
    fetch_many_stocks,
    fetch_many_reits,
    update_cache_expiration,
    update_snapshot_ranks,
)
from ..domain.calculations import (
    apply_deep_value_ranking,
    calculate_ranking,
    calculate_sector_ranking,
    enrich_fii_metrics,
    apply_magic_formula,
    is_br_fii,
)
from ..providers.bcb_provider import get_macro_rates
from ..services.index_service import fetch_and_store_indices, get_index_composition
from ..services.us_index_service import US_INDEX_REGISTRY, get_us_index_composition, is_us_index
from ..services.news_service import (
    fetch_and_store_news,
    get_ticker_news_history,
    get_watchlist_tickers,
)
from ..services.news_enrichment import invalidate_metrics_lookup_cache
from ..services.portfolio_service import (
    delete_position,
    get_portfolio_summary,
    get_ticker_metric_history,
    upsert_position,
)
from ..services.scanner_service import (
    get_scan_status,
    query_cached_deep_value,
    start_scan,
)
from ..services.journal_service import (
    create_or_update_thesis,
    delete_thesis,
    list_theses,
)
from ..services.proventos_service import (
    get_proventos_calendar,
    get_us_dividends_calendar,
    reset_us_dividends_cache,
)
from ..services.sec_news_service import fetch_and_store_sec_news, invalidate_us_metrics_cache
from ..services.valuation_service import evaluate_ticker, reset_valuation_cache
from ..models import ParsedMetricsCache, PortfolioPosition, ThesisEntry

logger = logging.getLogger(__name__)
router = APIRouter()

_TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,12}$")
MAX_TICKERS_PER_REQUEST = 150


def require_admin_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """
    Protects mutating/expensive endpoints when `ADMIN_API_KEY` is configured in env.
    No-op in local dev when `ADMIN_API_KEY` is unset.
    """
    expected = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key.")

# --- Real Intrinsic Valuation Endpoint ---
@router.get("/valuation/{ticker}")
def get_valuation(
    ticker: str,
    model: str = "auto",
    wacc: Optional[float] = None,
    growth: Optional[float] = None,
    terminal_g: Optional[float] = None,
    ntnb: Optional[float] = None,
    spread: Optional[float] = None,
    selic: Optional[float] = None,
    ipca: Optional[float] = None,
):
    """
    Evaluates the intrinsic value of any BR (.SA) or US ticker using real
    yfinance financials, live BCB/Treasury macro rates, and auto-selected valuation
    strategy (Two-Stage FCFF DCF + Reverse DCF, Justified P/B for banks, or Gordon DDM for FIIs/REITs).
    """
    try:
        kwargs: Dict[str, Any] = {
            "ticker": ticker,
            "model": model,
            "wacc_override": wacc,
            "growth_override": growth,
            "terminal_g_override": terminal_g,
        }
        if ntnb is not None:
            kwargs["ntnb_override"] = ntnb
        if spread is not None:
            kwargs["spread_override"] = spread
        if selic is not None:
            kwargs["selic_override"] = selic
        if ipca is not None:
            kwargs["ipca_override"] = ipca
        return evaluate_ticker(**kwargs)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error("Valuation failed for %s: %s", ticker, e)
        raise HTTPException(status_code=500, detail="Internal valuation error.")

# --- LEGACY Endpoints for Frontend Table Views ---

def parse_tickers(tickers: Optional[str]) -> List[str]:
    if not tickers:
        return []
    result: List[str] = []
    seen = set()
    for raw in tickers.split(","):
        t = raw.strip().upper()
        if t and _TICKER_RE.match(t) and t not in seen:
            seen.add(t)
            result.append(t)
            if len(result) >= MAX_TICKERS_PER_REQUEST:
                break
    return result

@router.get("/stocks/br")
def get_br_stocks(
    tickers: Optional[str] = None,
    index: Optional[str] = "IBOV",
    strategy: str = "deep_value",
):
    asset_list = parse_tickers(tickers)
    if not asset_list and index:
        composition = get_index_composition(index)
        asset_list = [c["ticker"] for c in composition]

    if not asset_list:
        asset_list = ["VALE3.SA", "PETR4.SA", "ITUB4.SA"] # Default fallback

    formatted = [t if t.endswith(".SA") else f"{t}.SA" for t in asset_list]
    results = fetch_many_stocks(formatted, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    ranked = calculate_ranking(results, 'stock')
    update_snapshot_ranks(ranked)
    calculate_sector_ranking(ranked, 'stock')
    return apply_deep_value_ranking(
        ranked,
        strategy=strategy if strategy in ("acquirer", "quality_value") else "deep_value",
    )

@router.get("/stocks/us")
def get_us_stocks(
    tickers: Optional[str] = None,
    index: Optional[str] = None,
    top: int = 100,
    strategy: str = "deep_value",
):
    asset_list = parse_tickers(tickers)
    if not asset_list and index and is_us_index(index):
        comp = get_us_index_composition(index)
        safe_top = max(1, min(int(top or 100), MAX_TICKERS_PER_REQUEST))
        asset_list = [c["ticker"] for c in comp[:safe_top]]
    if not asset_list:
        asset_list = ["AAPL", "MSFT", "GOOGL"]

    results = fetch_many_stocks(asset_list, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    ranked = calculate_ranking(results, 'stock')
    update_snapshot_ranks(ranked)
    calculate_sector_ranking(ranked, 'stock')
    return apply_deep_value_ranking(
        ranked,
        strategy=strategy if strategy in ("acquirer", "quality_value") else "deep_value",
    )

@router.get("/macro")
def get_macro():
    """Returns live Brazilian macro rates (Selic, CDI, IPCA 12m) from BCB SGS."""
    return get_macro_rates()

@router.get("/indices/{name}")
def get_index_details(
    name: str,
    refresh: bool = False,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """Returns real B3 or US index constituents, weights, target tab, and last_updated."""
    idx_upper = (name or "IBOV").strip().upper()
    if refresh:
        require_admin_key(x_api_key)

    if is_us_index(idx_upper):
        records = get_us_index_composition(idx_upper, force_refresh=refresh)
        meta = US_INDEX_REGISTRY[idx_upper]
        target_tab = meta["target_tab"]
        market = "US"
    else:
        if refresh:
            fetch_and_store_indices(force=True)
        records = get_index_composition(idx_upper)
        target_tab = "br-fiis" if idx_upper == "IFIX" else "br-stocks"
        market = "BR"

    last_updated = None
    if records and records[0].get("last_updated") is not None:
        lu = records[0]["last_updated"]
        last_updated = lu.isoformat() if hasattr(lu, "isoformat") else str(lu)

    return {
        "index": idx_upper,
        "market": market,
        "target_tab": target_tab,
        "count": len(records),
        "last_updated": last_updated,
        "constituents": [
            {"ticker": r["ticker"], "weight": r["weight"]}
            for r in records
        ],
    }


@router.get("/fiis/br")
def get_br_fiis(
    tickers: Optional[str] = None,
    index: Optional[str] = None,
    ntnb: float = 6.0,
    spread: float = 4.0,
    selic: Optional[float] = None,
):
    asset_list = parse_tickers(tickers)
    if not asset_list and index:
        composition = get_index_composition(index)
        asset_list = [c["ticker"] for c in composition]
    if not asset_list:
        asset_list = ["HGLG11.SA", "MXRF11.SA", "KNRI11.SA"]

    effective_selic = selic if selic is not None else get_macro_rates()["selic"]
    formatted = [t if t.endswith(".SA") else f"{t}.SA" for t in asset_list]
    results = fetch_many_reits(formatted, fetch_fn=fetch_reit_metrics)
    ranked = enrich_fii_metrics(results, ntnb_rate=ntnb, spread=spread, selic_rate=effective_selic)
    update_snapshot_ranks(ranked)
    return ranked

@router.get("/reits/us")
def get_us_reits(tickers: Optional[str] = None, index: Optional[str] = None, top: int = 100):
    asset_list = parse_tickers(tickers)
    if not asset_list and index and is_us_index(index):
        comp = get_us_index_composition(index)
        safe_top = max(1, min(int(top or 100), MAX_TICKERS_PER_REQUEST))
        asset_list = [c["ticker"] for c in comp[:safe_top]]
    if not asset_list:
        asset_list = ["O", "AMT", "PLD"]

    results = fetch_many_stocks(asset_list, is_us_reit=True, fetch_fn=fetch_stock_metrics)
    ranked = calculate_ranking(results, 'us_reit')
    update_snapshot_ranks(ranked)
    return ranked

@router.get("/news")
def get_news(
    market: str = "BR",
    date: Optional[str] = None,
    from_date: Optional[str] = Query(default=None, alias="from"),
    to_date: Optional[str] = Query(default=None, alias="to"),
    categories: Optional[str] = None,
    types: Optional[str] = None,
    tickers: Optional[str] = None,
    watch: Optional[str] = None,
    index: Optional[str] = None,
    include_reaction: bool = True,
    limit: int = 200,
):
    if (market or "BR").strip().upper() == "US":
        return fetch_and_store_sec_news(
            target_date_str=date,
            watch=watch,
            from_date_str=from_date,
            to_date_str=to_date,
            categories=categories,
            types=types,
            tickers=tickers,
            include_reaction=include_reaction,
            limit=limit,
        )
    return fetch_and_store_news(
        target_date_str=date,
        watch=watch,
        index=index,
        include_reaction=include_reaction,
        from_date_str=from_date,
        to_date_str=to_date,
        categories=categories,
        types=types,
        tickers=tickers,
        limit=limit,
    )


@router.get("/news/new")
def get_new_news_alerts(
    market: str = "BR",
    since_id: int = 0,
    watch: Optional[str] = None,
    index: Optional[str] = None,
    categories: str = "material",
):
    """
    Lightweight polling endpoint for browser notifications (supports both BR & US).
    """
    today_iso = datetime.date.today().isoformat()
    if (market or "BR").strip().upper() == "US":
        rows = fetch_and_store_sec_news(
            target_date_str=today_iso,
            watch=watch,
            include_reaction=False,
            limit=100,
        )
    else:
        rows = fetch_and_store_news(
            target_date_str=today_iso,
            watch=watch,
            index=index,
            include_reaction=False,
            limit=100,
        )
    latest_id = max((int(r["id"]) for r in rows if r.get("id") is not None), default=since_id)
    cat_set = {c.strip().lower() for c in categories.split(",") if c.strip()}

    alerts = []
    if since_id > 0:
        for r in rows:
            rid = int(r.get("id") or 0)
            if rid <= since_id:
                continue
            if not r.get("in_watchlist"):
                continue
            if cat_set and (r.get("category") or "other") not in cat_set:
                continue
            alerts.append(r)

    return {"latest_id": latest_id, "items": alerts}


@router.get("/news/proventos")
def get_news_proventos_calendar(
    market: str = "BR",
    watch: Optional[str] = None,
    index: Optional[str] = None,
    days_back: int = 30,
    refresh: bool = False,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """Returns upcoming & recent dividends/proventos for BR (Fundamentus) or US (yfinance, 30% withholding)."""
    if refresh:
        require_admin_key(x_api_key)
    if (market or "BR").strip().upper() == "US":
        from ..config import DEFAULT_US_REITS, DEFAULT_US_STOCKS
        us_tickers = [t.strip().upper() for t in (watch or "").split(",") if t.strip()]
        if not us_tickers:
            us_tickers = list(DEFAULT_US_STOCKS) + list(DEFAULT_US_REITS)
        return get_us_dividends_calendar(
            tickers=us_tickers,
            days_back=max(days_back, 90),
            force_refresh=refresh,
        )
    tickers = get_watchlist_tickers(watch=watch, index=index)
    return get_proventos_calendar(tickers=tickers, days_back=days_back, force_refresh=refresh)


@router.get("/news/ticker/{root}")
def get_news_ticker_history(root: str, days: int = 90, market: str = "BR"):
    """Returns 90-day filing history, burst stats, and price sparkline for a ticker."""
    return get_ticker_news_history(root=root, days=days, market=market)


class NewsEnrichRequest(BaseModel):
    tickers: List[str]
    market: str = "BR"


@router.post("/news/enrich", dependencies=[Depends(require_admin_key)])
def enrich_news_tickers(req: NewsEnrichRequest):
    """On-demand fetches and caches fundamentals for uncached tickers shown in the News tab."""
    is_us = (req.market or "BR").strip().upper() == "US"
    cleaned = []
    seen = set()
    for raw in req.tickers:
        t = raw.strip().upper()
        if not t or not _TICKER_RE.match(t):
            continue
        if not is_us and not t.endswith(".SA"):
            t = f"{t}.SA"
        if t not in seen:
            seen.add(t)
            cleaned.append(t)
    cleaned = cleaned[:25]

    if is_us:
        if cleaned:
            fetch_many_stocks(cleaned, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    else:
        fiis = [t for t in cleaned if is_br_fii(t)]
        stocks = [t for t in cleaned if not is_br_fii(t)]
        if stocks:
            fetch_many_stocks(stocks, is_us_reit=False, fetch_fn=fetch_stock_metrics)
        if fiis:
            fetch_many_reits(fiis, fetch_fn=fetch_reit_metrics)

    return {"status": "ok", "fetched": len(cleaned), "tickers": cleaned}

class CacheConfigRequest(BaseModel):
    hours: int = Field(..., ge=1, le=720)

@router.post("/cache/config", dependencies=[Depends(require_admin_key)])
def update_cache_config(req: CacheConfigRequest):
    update_cache_expiration(req.hours)
    return {"status": "success", "cache_hours": req.hours}

@router.post("/cache/clear", dependencies=[Depends(require_admin_key)])
def clear_cache():
    ParsedMetricsCache.delete().execute()
    reset_valuation_cache()
    reset_us_dividends_cache()
    invalidate_metrics_lookup_cache()
    invalidate_us_metrics_cache()
    return {"status": "success", "message": "Cache cleared"}


# --- Portfolio Mode & Daily Metric Snapshots ---

class PortfolioPositionRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16)
    quantity: float = Field(..., gt=0)
    avg_price: float = Field(..., ge=0)
    asset_class: Optional[Literal["br-stocks", "us-stocks", "br-fiis", "us-reits"]] = None


@router.get("/portfolio")
def get_portfolio():
    """Returns consolidated portfolio positions, P&L, YoC, projected income, and allocations."""
    return get_portfolio_summary()


@router.post("/portfolio", dependencies=[Depends(require_admin_key)])
def save_portfolio_position(req: PortfolioPositionRequest):
    """Creates or updates a position in the local SQLite portfolio."""
    try:
        return upsert_position(
            ticker=req.ticker,
            quantity=req.quantity,
            avg_price=req.avg_price,
            asset_class=req.asset_class,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/portfolio/{ticker}", dependencies=[Depends(require_admin_key)])
def remove_portfolio_position(ticker: str):
    """Deletes a portfolio position by ticker."""
    removed = delete_position(ticker)
    if not removed:
        raise HTTPException(status_code=404, detail="Position not found.")
    return {"status": "deleted", "ticker": ticker.upper()}


@router.get("/history/{ticker}")
def get_metric_history(ticker: str, days: int = 180):
    """Returns daily historical valuation snapshots for a ticker."""
    return {"ticker": ticker.upper(), "snapshots": get_ticker_metric_history(ticker, days=days)}


# --- Documentation Endpoint ---

@router.get("/readme", response_class=PlainTextResponse)
def get_readme():
    """Serves the raw README.md content for the About App tab."""
    readme_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "README.md")
    try:
        with open(readme_path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return PlainTextResponse("README.md not found.", status_code=404)


# --- Deep Value Wide-Universe Scanner Endpoints ---

class ScannerStartRequest(BaseModel):
    market: str = "BR"
    index: Optional[str] = None
    force: bool = False


@router.post("/scanner/start", dependencies=[Depends(require_admin_key)])
def scanner_start(req: ScannerStartRequest):
    """Starts a background scan over a B3 or US index universe (1 concurrent scan)."""
    try:
        return start_scan(market=req.market, index_name=req.index, force=req.force)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/scanner/status")
def scanner_status():
    """Returns progress and state of the wide-universe background scanner."""
    return get_scan_status()


@router.get("/scanner/results")
def scanner_results(
    market: str = "BR",
    index: Optional[str] = None,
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
):
    """Queries all cached stock rows with Deep Value screening and risk filters."""
    return query_cached_deep_value(
        market=market,
        index_name=index,
        strategy=strategy,
        only_passing=only_passing,
        max_risk=max_risk,
        min_fcf_ev=min_fcf_ev,
        min_piotroski=min_piotroski,
        min_adtv=min_adtv,
        min_quality_score=min_quality_score,
        dedupe_classes=dedupe_classes,
        archetype=archetype,
        limit=limit,
    )


# --- Conviction Thesis Journal Endpoints ---

class ThesisRequest(BaseModel):
    id: Optional[int] = None
    ticker: str = Field(..., min_length=1, max_length=20)
    market: Optional[str] = None
    status: str = "active"
    entry_date: Optional[str] = None
    entry_price: Optional[float] = None
    target_price: Optional[float] = None
    exit_price: Optional[float] = None
    exit_date: Optional[str] = None
    entry_fcf_ev: Optional[float] = None
    entry_piotroski: Optional[int] = None
    entry_risk_tier: Optional[str] = None
    thesis: str = Field(default="", max_length=4000)
    catalyst: str = Field(default="", max_length=2000)
    kill_switches: str = Field(default="", max_length=2000)
    outcome_notes: str = Field(default="", max_length=2000)


@router.get("/journal")
def journal_list(status: Optional[str] = None):
    """Lists saved conviction theses enriched with live cached return and win-rate stats."""
    return list_theses(status=status)


@router.post("/journal", dependencies=[Depends(require_admin_key)])
def journal_upsert(req: ThesisRequest):
    """Creates or updates a Deep Value conviction thesis entry."""
    try:
        return create_or_update_thesis(req.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/journal/{entry_id}", dependencies=[Depends(require_admin_key)])
def journal_delete(entry_id: int):
    """Deletes a conviction thesis entry by ID."""
    if not delete_thesis(entry_id):
        raise HTTPException(status_code=404, detail="Thesis entry not found.")
    return {"deleted": True, "id": entry_id}


# --- Local Backup & Restore Endpoints (Portfolio + Thesis Journal) ---

class BackupRestoreRequest(BaseModel):
    positions: List[Dict[str, Any]] = Field(default_factory=list)
    theses: List[Dict[str, Any]] = Field(default_factory=list)


@router.get("/backup")
def export_backup():
    """Exports local SQLite portfolio positions and thesis journal entries as JSON."""
    positions = [
        {
            "ticker": p.ticker,
            "market": p.market,
            "asset_class": p.asset_class,
            "quantity": p.quantity,
            "avg_price": p.avg_price,
        }
        for p in PortfolioPosition.select().order_by(PortfolioPosition.ticker.asc())
    ]
    theses = [
        {
            "ticker": t.ticker,
            "market": t.market,
            "status": t.status,
            "entry_date": t.entry_date,
            "entry_price": t.entry_price,
            "target_price": t.target_price,
            "exit_price": t.exit_price,
            "exit_date": t.exit_date,
            "entry_fcf_ev": t.entry_fcf_ev,
            "entry_piotroski": t.entry_piotroski,
            "entry_risk_tier": t.entry_risk_tier,
            "thesis": t.thesis or "",
            "catalyst": t.catalyst or "",
            "kill_switches": t.kill_switches or "",
            "outcome_notes": t.outcome_notes or "",
        }
        for t in ThesisEntry.select().order_by(ThesisEntry.id.asc())
    ]
    return {
        "version": 1,
        "exported_at": datetime.datetime.now().isoformat(),
        "positions": positions,
        "theses": theses,
    }


@router.post("/backup/restore", dependencies=[Depends(require_admin_key)])
def restore_backup(req: BackupRestoreRequest):
    """Restores portfolio positions (upsert) and thesis entries (deduplicated)."""
    restored_positions = 0
    for pos in req.positions:
        try:
            tk = pos.get("ticker")
            qty = pos.get("quantity")
            avg = pos.get("avg_price")
            if tk and qty is not None and avg is not None:
                upsert_position(
                    ticker=str(tk),
                    quantity=float(qty),
                    avg_price=float(avg),
                    asset_class=pos.get("asset_class"),
                )
                restored_positions += 1
        except (ValueError, TypeError):
            continue

    existing_keys = {
        (t.ticker.upper(), str(t.entry_date or ""), str(t.status or ""), str(t.thesis or ""))
        for t in ThesisEntry.select()
    }
    restored_theses = 0
    skipped_theses = 0
    for th in req.theses:
        try:
            tk_raw = str(th.get("ticker") or "").strip().upper()
            if not tk_raw:
                continue
            mkt = str(th.get("market") or "").strip().upper()
            if mkt not in ("BR", "US"):
                mkt = "BR" if (tk_raw.endswith(".SA") or (len(tk_raw) >= 5 and tk_raw[-1].isdigit())) else "US"
            norm_tk = tk_raw if (mkt != "BR" or tk_raw.endswith(".SA")) else f"{tk_raw}.SA"
            sig = (norm_tk, str(th.get("entry_date") or ""), str(th.get("status") or "active"), str(th.get("thesis") or ""))
            if sig in existing_keys:
                skipped_theses += 1
                continue
            payload = {k: v for k, v in th.items() if k != "id"}
            create_or_update_thesis(payload)
            existing_keys.add(sig)
            restored_theses += 1
        except (ValueError, TypeError):
            continue

    return {
        "restored_positions": restored_positions,
        "restored_theses": restored_theses,
        "skipped_theses": skipped_theses,
    }
