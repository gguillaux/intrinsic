import datetime
import os
import logging
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from ..adapters.factories import DataProviderFactory, ValuationEngineFactory
from ..core.entities import Stock
from ..use_cases.diligence import CalculateZScoreUseCase, ROICCalculator

# Legacy imports for frontend table views
from ..services.data_service import (
    fetch_stock_metrics,
    fetch_reit_metrics,
    fetch_many_stocks,
    fetch_many_reits,
    update_cache_expiration,
)
from ..domain.calculations import calculate_ranking, enrich_fii_metrics, apply_magic_formula
from ..providers.bcb_provider import get_macro_rates
from ..services.index_service import get_index_composition
from ..services.news_service import (
    fetch_and_store_news,
    get_ticker_news_history,
    get_watchlist_tickers,
)
from ..services.proventos_service import get_proventos_calendar
from ..services.sec_news_service import fetch_and_store_sec_news
from ..models import ParsedMetricsCache

logger = logging.getLogger(__name__)
router = APIRouter()

# --- NEW Clean Architecture Endpoint ---
@router.get("/valuation/{ticker}")
async def get_valuation(ticker: str, sector: str = "Industrial"):
    """
    Evaluates the intrinsic value of a given ticker using the appropriate 
    data provider (US vs BR) and strategy (DCF vs DDM).
    """
    try:
        ticker = ticker.upper()
        
        # 1. Instantiate Providers
        fund_provider = DataProviderFactory.get_fundamentals_provider(ticker)
        price_provider = DataProviderFactory.get_pricing_provider()
        
        # 2. Fetch Data
        pricing_data = price_provider.fetch_realtime_pricing(ticker)
        statements = fund_provider.fetch_fundamentals(ticker)
        
        if not statements:
            raise HTTPException(status_code=404, detail="No financial statements found.")
            
        latest_statement = statements[-1]
            
        # 3. Assemble Domain Entity
        stock = Stock(
            ticker=ticker,
            exchange="B3" if ticker.endswith(".SA") else "US",
            sector=sector,
            current_price=pricing_data.get('current_price', 0.0),
            beta=pricing_data.get('beta', 1.0),
            market_cap=pricing_data.get('market_cap', 0.0),
            historical_statements=statements
        )
        
        # 4. Solvency Diagnostics
        z_score = CalculateZScoreUseCase.execute(latest_statement, stock.market_cap)
        roic = ROICCalculator.execute(latest_statement)
        is_distressed = z_score < 1.8 if z_score > 0 else False
        
        # 5. Execute Valuation Strategy
        strategy = ValuationEngineFactory.get_strategy(stock.sector, stock.exchange)
        result = strategy.calculate_intrinsic_value(stock)
        
        # Enrich result with diagnostics
        result.z_score = z_score
        result.roic_3yr_avg = roic
        result.is_distressed = is_distressed
        
        return result.model_dump()
        
    except Exception as e:
        logger.error(f"Valuation failed for {ticker}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# --- LEGACY Endpoints for Frontend Table Views ---

def parse_tickers(tickers: str) -> List[str]:
    if not tickers:
        return []
    return [t.strip().upper() for t in tickers.split(",") if t.strip()]

@router.get("/stocks/br")
def get_br_stocks(tickers: Optional[str] = None, index: Optional[str] = "IBOV"):
    asset_list = parse_tickers(tickers)
    if not asset_list and index:
        composition = get_index_composition(index)
        asset_list = [c["ticker"] for c in composition]
    
    if not asset_list:
        asset_list = ["VALE3.SA", "PETR4.SA", "ITUB4.SA"] # Default fallback
        
    formatted = [t if t.endswith(".SA") else f"{t}.SA" for t in asset_list]
    results = fetch_many_stocks(formatted, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    return calculate_ranking(results, 'stock')

@router.get("/stocks/us")
def get_us_stocks(tickers: Optional[str] = None):
    asset_list = parse_tickers(tickers)
    if not asset_list:
        asset_list = ["AAPL", "MSFT", "GOOGL"]
        
    results = fetch_many_stocks(asset_list, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    return calculate_ranking(results, 'stock')

@router.get("/macro")
def get_macro():
    """Returns live Brazilian macro rates (Selic, CDI, IPCA 12m) from BCB SGS."""
    return get_macro_rates()

@router.get("/fiis/br")
def get_br_fiis(
    tickers: Optional[str] = None,
    ntnb: float = 6.0,
    spread: float = 4.0,
    selic: Optional[float] = None
):
    asset_list = parse_tickers(tickers)
    if not asset_list:
        asset_list = ["HGLG11.SA", "MXRF11.SA", "KNRI11.SA"]

    effective_selic = selic if selic is not None else get_macro_rates()["selic"]
    formatted = [t if t.endswith(".SA") else f"{t}.SA" for t in asset_list]
    results = fetch_many_reits(formatted, fetch_fn=fetch_reit_metrics)
    return enrich_fii_metrics(results, ntnb_rate=ntnb, spread=spread, selic_rate=effective_selic)

@router.get("/reits/us")
def get_us_reits(tickers: Optional[str] = None):
    asset_list = parse_tickers(tickers)
    if not asset_list:
        asset_list = ["O", "AMT", "PLD"]
        
    results = fetch_many_stocks(asset_list, is_us_reit=True, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    return calculate_ranking(results, 'us_reit')

@router.get("/news")
async def get_news(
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
    watch: Optional[str] = None,
    index: Optional[str] = None,
    days_back: int = 30,
    refresh: bool = False,
):
    """Returns upcoming & recent proventos (Dividends, JCP, FII Rendimentos) for watchlist tickers."""
    tickers = get_watchlist_tickers(watch=watch, index=index)
    return get_proventos_calendar(tickers=tickers, days_back=days_back, force_refresh=refresh)


@router.get("/news/ticker/{root}")
def get_news_ticker_history(root: str, days: int = 90, market: str = "BR"):
    """Returns 90-day filing history, burst stats, and price sparkline for a ticker."""
    return get_ticker_news_history(root=root, days=days, market=market)


class NewsEnrichRequest(BaseModel):
    tickers: List[str]
    market: str = "BR"


@router.post("/news/enrich")
def enrich_news_tickers(req: NewsEnrichRequest):
    """On-demand fetches and caches fundamentals for uncached tickers shown in the News tab."""
    is_us = (req.market or "BR").strip().upper() == "US"
    cleaned = []
    seen = set()
    for raw in req.tickers:
        t = raw.strip().upper()
        if not t:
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
        fiis = [t for t in cleaned if t[:-3].endswith("11")]
        stocks = [t for t in cleaned if not t[:-3].endswith("11")]
        if stocks:
            fetch_many_stocks(stocks, is_us_reit=False, fetch_fn=fetch_stock_metrics)
        if fiis:
            fetch_many_reits(fiis, fetch_fn=fetch_reit_metrics)

    return {"status": "ok", "fetched": len(cleaned), "tickers": cleaned}

class CacheConfigRequest(BaseModel):
    hours: int

@router.post("/cache/config")
async def update_cache_config(req: CacheConfigRequest):
    update_cache_expiration(req.hours)
    return {"status": "success", "cache_hours": req.hours}

@router.post("/cache/clear")
async def clear_cache():
    ParsedMetricsCache.delete().execute()
    return {"status": "success", "message": "Cache cleared"}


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
