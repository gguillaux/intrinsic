import datetime
import hmac
import json
import logging
import os
import re
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..services.data_service import (
    fetch_stock_metrics,
    fetch_reit_metrics,
    fetch_many_stocks,
    fetch_many_reits,
    update_cache_expiration,
)
from ..domain.calculations import calculate_ranking, enrich_fii_metrics, apply_magic_formula
from ..providers.bcb_provider import get_macro_rates
from ..services.index_service import fetch_and_store_indices, get_index_composition
from ..services.us_index_service import US_INDEX_REGISTRY, get_us_index_composition, is_us_index
from ..services.news_service import (
    fetch_and_store_news,
    get_ticker_news_history,
    get_watchlist_tickers,
)
from ..services.proventos_service import get_proventos_calendar, get_us_dividends_calendar
from ..services.sec_news_service import fetch_and_store_sec_news
from ..services.valuation_service import evaluate_ticker, reset_valuation_cache
from ..services.chat_service import (
    MAX_CONTEXT_PAYLOAD_BYTES,
    build_oauth_authorize_url,
    complete_oauth_callback,
    list_providers,
    refresh_google_oauth_token,
    render_oauth_popup_html,
    resolve_api_key,
    resolve_oauth_callback_url,
    stream_chat_completion,
    verify_provider_connection,
)
from ..models import ParsedMetricsCache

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
):
    """
    Evaluates the intrinsic value of any BR (.SA) or US ticker using real
    yfinance financials, live BCB macro rates, and auto-selected valuation
    strategy (Two-Stage FCFF DCF, Justified P/B for banks, or Gordon DDM for FIIs/REITs).
    """
    try:
        return evaluate_ticker(
            ticker=ticker,
            model=model,
            wacc_override=wacc,
            growth_override=growth,
            terminal_g_override=terminal_g,
        )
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
def get_us_stocks(tickers: Optional[str] = None, index: Optional[str] = None, top: int = 100):
    asset_list = parse_tickers(tickers)
    if not asset_list and index and is_us_index(index):
        comp = get_us_index_composition(index)
        safe_top = max(1, min(int(top or 100), MAX_TICKERS_PER_REQUEST))
        asset_list = [c["ticker"] for c in comp[:safe_top]]
    if not asset_list:
        asset_list = ["AAPL", "MSFT", "GOOGL"]

    results = fetch_many_stocks(asset_list, is_us_reit=False, fetch_fn=fetch_stock_metrics)
    apply_magic_formula(results)
    return calculate_ranking(results, 'stock')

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
    return enrich_fii_metrics(results, ntnb_rate=ntnb, spread=spread, selic_rate=effective_selic)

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
    apply_magic_formula(results)
    return calculate_ranking(results, 'us_reit')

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
        return get_us_dividends_calendar(tickers=us_tickers, days_back=max(days_back, 90))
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
        fiis = [t for t in cleaned if t[:-3].endswith("11")]
        stocks = [t for t in cleaned if not t[:-3].endswith("11")]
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


# --- AI Analyst Chat Endpoints ---

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=12000)


class ChatRequest(BaseModel):
    provider: str = Field(..., min_length=1, max_length=40)
    model: Optional[str] = Field(default=None, max_length=120)
    messages: List[ChatMessage] = Field(..., min_length=1, max_length=30)
    context: Optional[Dict[str, Any]] = None


class ChatVerifyRequest(BaseModel):
    provider: str = Field(..., min_length=1, max_length=40)
    model: Optional[str] = Field(default=None, max_length=120)


@router.get("/chat/providers")
def get_chat_providers():
    """Return public descriptors for supported LLM providers."""
    return {"providers": list_providers()}


@router.post("/chat/verify")
async def verify_chat_provider(
    req: ChatVerifyRequest,
    x_llm_key: Optional[str] = Header(default=None, alias="X-LLM-Key"),
):
    """Validate provider credentials against the official allowlisted endpoint."""
    try:
        api_key = resolve_api_key(req.provider, x_llm_key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e))

    try:
        return await verify_provider_connection(req.provider, req.model, api_key)
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))


class GoogleRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1, max_length=2048)


@router.get("/chat/oauth/{provider}/start")
def oauth_start(
    provider: str,
    request: Request,
    origin: str = Query(..., min_length=1, max_length=200),
):
    """Redirect a native browser popup to GitHub (Copilot) or Google (Gemini) OAuth."""
    callback_url = resolve_oauth_callback_url(
        provider, str(request.url_for("oauth_callback", provider=provider))
    )
    try:
        auth_url = build_oauth_authorize_url(provider, origin=origin, callback_url=callback_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    return RedirectResponse(auth_url, status_code=302)


@router.post("/chat/oauth/gemini/refresh")
async def oauth_gemini_refresh(req: GoogleRefreshRequest):
    """Refresh an expired Google OAuth access token using its offline refresh_token."""
    try:
        return await refresh_google_oauth_token(req.refresh_token)
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/chat/oauth/{provider}/callback", name="oauth_callback")
async def oauth_callback(
    provider: str,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    """Handle OAuth redirect inside popup and post token safely back to opener."""
    try:
        origin, payload = await complete_oauth_callback(provider, code=code, state=state, error=error)
    except ValueError as e:
        return HTMLResponse(
            f"<!DOCTYPE html><html><body style='background:#050505;color:#D94B2B;font-family:monospace;padding:2rem;'>"
            f"<p>Authentication error: {e}</p></body></html>",
            status_code=400,
            headers={"Cache-Control": "no-store"},
        )
    return HTMLResponse(
        render_oauth_popup_html(origin, payload),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/chat")
async def chat_stream(
    req: ChatRequest,
    x_llm_key: Optional[str] = Header(default=None, alias="X-LLM-Key"),
):
    """Stream normalized SSE chat completions grounded in live Intrinsic context."""
    try:
        api_key = resolve_api_key(req.provider, x_llm_key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e))

    if req.context is not None:
        raw_ctx = json.dumps(req.context, ensure_ascii=False).encode("utf-8")
        if len(raw_ctx) > MAX_CONTEXT_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Chat context payload too large.")

    msg_dicts = [{"role": m.role, "content": m.content} for m in req.messages]
    return StreamingResponse(
        stream_chat_completion(
            provider_id=req.provider,
            model=req.model,
            messages=msg_dicts,
            context=req.context,
            api_key=api_key,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
