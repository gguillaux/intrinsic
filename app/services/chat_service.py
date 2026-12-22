"""
Multi-provider AI Analyst chat service with SSRF-safe allowlist, SSE streaming,
and zero-network SQLite enrichment for pinned tickers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from ..models import InsiderTrade, News, ParsedMetricsCache, Provento

logger = logging.getLogger(__name__)

# Hardcoded SSRF-safe provider allowlist (never accepts client-supplied URLs)
LLM_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "gemini": {
        "id": "gemini",
        "label": "Gemini",
        "protocol": "openai",
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "env_var": "GEMINI_API_KEY",
        "auth_type": "api_key",
        "key_url": "https://aistudio.google.com/apikey",
        "default_model": "gemini-2.5-flash",
        "models": ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-4-hydrogen", "gemini-2.0-flash"],
    },
    "claude": {
        "id": "claude",
        "label": "Claude",
        "protocol": "anthropic",
        "url": "https://api.anthropic.com/v1/messages",
        "env_var": "ANTHROPIC_API_KEY",
        "auth_type": "api_key",
        "key_url": "https://console.anthropic.com/settings/keys",
        "default_model": "claude-sonnet-4-20250514",
        "models": ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"],
    },
    "grok": {
        "id": "grok",
        "label": "Grok (xAI)",
        "protocol": "openai",
        "url": "https://api.x.ai/v1/chat/completions",
        "env_var": "XAI_API_KEY",
        "auth_type": "api_key",
        "key_url": "https://console.x.ai/",
        "default_model": "grok-3",
        "models": ["grok-3", "grok-3-mini", "grok-4"],
    },
    "copilot": {
        "id": "copilot",
        "label": "Copilot (GitHub Models)",
        "protocol": "openai",
        "url": "https://models.inference.ai.azure.com/chat/completions",
        "env_var": "GITHUB_TOKEN",
        "auth_type": "api_key",
        "key_url": "https://github.com/settings/tokens",
        "default_model": "gpt-4o",
        "models": ["gpt-4o", "gpt-4o-mini", "o3-mini"],
    },
    "openrouter": {
        "id": "openrouter",
        "label": "OpenRouter (All LLMs)",
        "protocol": "openai",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "env_var": "OPENROUTER_API_KEY",
        "auth_type": "oauth_or_key",
        "key_url": "https://openrouter.ai/keys",
        "default_model": "google/gemini-2.5-flash",
        "models": [
            "google/gemini-2.5-flash",
            "anthropic/claude-sonnet-4",
            "x-ai/grok-3",
            "openai/gpt-4o",
        ],
    },
    "openai": {
        "id": "openai",
        "label": "OpenAI",
        "protocol": "openai",
        "url": "https://api.openai.com/v1/chat/completions",
        "env_var": "OPENAI_API_KEY",
        "auth_type": "api_key",
        "key_url": "https://platform.openai.com/api-keys",
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o", "o3-mini"],
    },
    "ollama": {
        "id": "ollama",
        "label": "Ollama (Local)",
        "protocol": "openai",
        "url": "http://127.0.0.1:11434/v1/chat/completions",
        "env_var": None,
        "auth_type": "none",
        "key_url": "https://ollama.com/",
        "default_model": "llama3.1",
        "models": ["llama3.1", "qwen2.5", "mistral"],
    },
}

OPENROUTER_AUTH_EXCHANGE_URL = "https://openrouter.ai/api/v1/auth/keys"
GITHUB_OAUTH_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
GOOGLE_OAUTH_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_GEMINI_SCOPES = (
    "https://www.googleapis.com/auth/generative-language.retriever "
    "https://www.googleapis.com/auth/cloud-platform"
)

OAUTH_STATE_TTL_SECONDS = 300.0
_OAUTH_STATES: Dict[str, Dict[str, Any]] = {}
MAX_CONTEXT_CHARS = 24_000
MAX_CONTEXT_PAYLOAD_BYTES = 200_000
MAX_PINNED_TICKERS = 5
MAX_VISIBLE_ROWS = 25

_COMPACT_METRIC_KEYS = (
    "ticker", "name", "sector", "industry", "segmento", "price", "ceiling_price",
    "dividend_yield", "p_ffo", "ffo_yield", "ffo_payout", "p_fcf", "pe", "peg",
    "p_vpa", "p_a", "eps", "earnings_yield", "debt_ebit", "roic", "roe",
    "net_margin", "dy_cagr", "val_12m", "min_52w", "max_52w", "vp_cota",
    "liquidez", "vacancia", "sharpe_ratio", "final_rank", "magic_rank",
    "magic_variant", "ebit_ev", "roc_gb",
)


def _oauth_metadata(provider_id: str) -> tuple[Optional[str], bool]:
    if provider_id == "openrouter":
        return "openrouter_pkce", True
    if provider_id == "claude":
        return "openrouter_claude", True
    if provider_id == "copilot":
        configured = bool(
            os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip()
            and os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip()
        )
        return "github_oauth", configured
    if provider_id == "gemini":
        configured = bool(
            os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
            and os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        )
        return "google_oauth", configured
    return None, False


def list_providers() -> List[Dict[str, Any]]:
    """Return public metadata for supported LLM providers (no URLs or secrets)."""
    items: List[Dict[str, Any]] = []
    for cfg in LLM_PROVIDERS.values():
        env_var = cfg["env_var"]
        oauth_mode, oauth_configured = _oauth_metadata(cfg["id"])
        items.append({
            "id": cfg["id"],
            "label": cfg["label"],
            "auth_type": cfg["auth_type"],
            "key_url": cfg["key_url"],
            "default_model": cfg["default_model"],
            "models": list(cfg["models"]),
            "env_configured": bool(env_var and os.getenv(env_var, "").strip()),
            "oauth_mode": oauth_mode,
            "oauth_configured": oauth_configured,
        })
    return items


def get_provider_config(provider_id: str) -> Dict[str, Any]:
    """Return provider configuration or raise ValueError if unsupported."""
    pid = (provider_id or "").strip().lower()
    if pid not in LLM_PROVIDERS:
        raise ValueError(f"Unsupported LLM provider: {provider_id!r}")
    return LLM_PROVIDERS[pid]


def resolve_api_key(provider_id: str, header_key: Optional[str]) -> str:
    """Resolve API key from X-LLM-Key header or optional server env var."""
    cfg = get_provider_config(provider_id)
    cleaned_header = (header_key or "").strip()
    if cleaned_header:
        return cleaned_header
    env_var = cfg["env_var"]
    if env_var:
        env_val = os.getenv(env_var, "").strip()
        if env_val:
            return env_val
    if cfg["auth_type"] == "none":
        return ""
    raise PermissionError(
        f"Missing API key for {cfg['label']}. Connect in the chat drawer or set {env_var}."
    )


def sanitize_error(message: str, api_key: Optional[str] = None) -> str:
    """Redact API keys and cap error message length."""
    text = str(message or "Unknown error").strip()
    if api_key and len(api_key) >= 4:
        text = text.replace(api_key, "[REDACTED]")
    text = " ".join(text.split())
    if len(text) > 300:
        text = text[:297] + "..."
    return text


def _is_reasoning_model(model: str) -> bool:
    m = (model or "").strip().lower()
    return m.startswith(("o1", "o3", "o4")) or "/o1" in m or "/o3" in m


def _compact_metrics_dict(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {k: raw[k] for k in _COMPACT_METRIC_KEYS if k in raw and raw[k] is not None}


def enrich_pinned_tickers_from_db(tickers: List[str]) -> List[Dict[str, Any]]:
    """Zero-network SQLite lookup for up to 5 pinned tickers."""
    enriched: List[Dict[str, Any]] = []
    seen = set()
    clean_list: List[str] = []
    for raw in tickers or []:
        t = str(raw or "").strip().upper()
        if not t or t in seen:
            continue
        seen.add(t)
        clean_list.append(t)
        if len(clean_list) >= MAX_PINNED_TICKERS:
            break

    for ticker in clean_list:
        bare = ticker.replace(".SA", "")
        sa = f"{bare}.SA"
        root = bare[:4] if len(bare) >= 4 else bare
        entry: Dict[str, Any] = {"ticker": ticker}

        try:
            cache_row = (
                ParsedMetricsCache.select()
                .where(ParsedMetricsCache.ticker.in_([ticker, bare, sa]))
                .order_by(ParsedMetricsCache.last_updated.desc())
                .first()
            )
            if cache_row and cache_row.data:
                parsed = json.loads(cache_row.data)
                if isinstance(parsed, dict):
                    entry["cached_metrics"] = _compact_metrics_dict(parsed)
        except Exception as e:
            logger.debug("Chat DB cache lookup failed for %s: %s", ticker, e)

        try:
            news_rows = (
                News.select()
                .where(News.asset.in_([bare, root, ticker]))
                .order_by(News.published_at.desc())
                .limit(5)
            )
            filings = [
                {
                    "date": n.published_at.strftime("%Y-%m-%d") if n.published_at else None,
                    "type": n.news_type or n.form_type,
                    "category": n.category,
                    "title": n.title,
                }
                for n in news_rows
            ]
            if filings:
                entry["recent_filings"] = filings
        except Exception as e:
            logger.debug("Chat DB news lookup failed for %s: %s", ticker, e)

        try:
            prov_rows = (
                Provento.select()
                .where(
                    Provento.ticker.in_([ticker, bare, sa])
                    | (Provento.asset_root == root)
                )
                .order_by(Provento.data_com.desc())
                .limit(3)
            )
            proventos = [
                {
                    "kind": p.kind,
                    "value_net": p.value_net,
                    "data_com": p.data_com,
                    "pay_date": p.pay_date,
                }
                for p in prov_rows
            ]
            if proventos:
                entry["recent_proventos"] = proventos
        except Exception as e:
            logger.debug("Chat DB provento lookup failed for %s: %s", ticker, e)

        try:
            ins_rows = (
                InsiderTrade.select()
                .where(InsiderTrade.ticker.in_([bare, ticker]))
                .order_by(InsiderTrade.trade_date.desc())
                .limit(3)
            )
            insiders = [
                {
                    "insider_name": it.insider_name,
                    "insider_role": it.insider_role,
                    "transaction_code": it.transaction_code,
                    "value_usd": it.value_usd,
                    "trade_date": it.trade_date,
                }
                for it in ins_rows
            ]
            if insiders:
                entry["recent_insiders"] = insiders
        except Exception as e:
            logger.debug("Chat DB insider lookup failed for %s: %s", ticker, e)

        enriched.append(entry)
    return enriched


def _format_rows_table(rows: List[Dict[str, Any]]) -> str:
    """Format up to MAX_VISIBLE_ROWS dicts as a compact pipe-delimited table."""
    subset = [r for r in rows[:MAX_VISIBLE_ROWS] if isinstance(r, dict)]
    if not subset:
        return ""
    cols: List[str] = []
    seen = set()
    for row in subset:
        for k in row.keys():
            if k not in seen:
                seen.add(k)
                cols.append(str(k))
    header = " | ".join(cols)
    lines = [header]
    for row in subset:
        vals = []
        for c in cols:
            v = row.get(c)
            if v is None:
                vals.append("-")
            elif isinstance(v, float):
                vals.append(f"{v:.2f}")
            else:
                vals.append(str(v).replace("|", "/").replace("\n", " ")[:60])
        lines.append(" | ".join(vals))
    return "\n".join(lines)


def build_system_prompt(context: Optional[Dict[str, Any]]) -> str:
    """Build a strictly grounded financial analyst system prompt with tab context."""
    base = (
        "You are Intrinsic AI Analyst, a sharp, concise equity & real-estate research assistant "
        "embedded inside the Intrinsic valuation dashboard.\n"
        "Guidelines:\n"
        "- Ground your analysis strictly in the Intrinsic data provided below. Cite exact numbers, "
        "tickers, ranks, and dates when referencing metrics or filings.\n"
        "- If a metric is missing or null (`-`), state that it is unavailable instead of guessing.\n"
        "- Respect asset-class accounting differences: BR Stocks vs. US Stocks, Banks/Financials "
        "(prefer P/B, ROE, Justified P/B; Net Debt/EBITDA and P/FCF are less meaningful), "
        "BR FIIs (FFO Yield, P/VP, vacancy, liquidity, ceiling price), "
        "US Equity REITs (FFO Yield, P/FFO, FFO Payout, Net Debt/EBITDA), and "
        "Mortgage REITs / mREITs (high leverage, interest-rate spread risk, yield-trap warnings).\n"
        "- Keep answers structured, concise, and scannable with short Markdown tables or bullets "
        "when comparing multiple assets.\n"
        "- Note briefly that your output is informational analysis, not personalized financial advice."
    )

    if not context or not isinstance(context, dict):
        return base

    sections: List[str] = []
    tab_title = context.get("tab_title") or context.get("tab")
    if tab_title:
        sections.append(f"Active Tab: {tab_title} ({context.get('tab', '')})")
    if context.get("active_index"):
        sections.append(f"Active Index: {context['active_index']}")
    if context.get("filters"):
        sections.append(f"Active Filters: {json.dumps(context['filters'], ensure_ascii=False)}")

    pinned_raw = context.get("pinned_tickers") or []
    pinned_tickers_only: List[str] = []
    if isinstance(pinned_raw, list) and pinned_raw:
        pinned_blocks: List[str] = []
        for item in pinned_raw[:MAX_PINNED_TICKERS]:
            if isinstance(item, str):
                tk = item.strip().upper()
                if tk:
                    pinned_tickers_only.append(tk)
                    pinned_blocks.append(f"### {tk}")
            elif isinstance(item, dict) and item.get("ticker"):
                tk = str(item["ticker"]).strip().upper()
                pinned_tickers_only.append(tk)
                block_parts = [f"### {tk}"]
                if isinstance(item.get("metrics"), dict):
                    compact = _compact_metrics_dict(item["metrics"])
                    if compact:
                        block_parts.append(f"UI Metrics: {json.dumps(compact, ensure_ascii=False)}")
                if isinstance(item.get("valuation"), dict):
                    block_parts.append(
                        f"Intrinsic Valuation: {json.dumps(item['valuation'], ensure_ascii=False)}"
                    )
                pinned_blocks.append("\n".join(block_parts))

        if pinned_tickers_only:
            db_enriched = enrich_pinned_tickers_from_db(pinned_tickers_only)
            by_tk = {e["ticker"]: e for e in db_enriched}
            merged_lines: List[str] = []
            for tk, header_block in zip(pinned_tickers_only, pinned_blocks):
                parts = [header_block]
                db_info = by_tk.get(tk) or {}
                if db_info.get("cached_metrics"):
                    parts.append(
                        f"Cached DB Metrics: {json.dumps(db_info['cached_metrics'], ensure_ascii=False)}"
                    )
                if db_info.get("recent_filings"):
                    parts.append(
                        f"Recent Filings: {json.dumps(db_info['recent_filings'], ensure_ascii=False)}"
                    )
                if db_info.get("recent_proventos"):
                    parts.append(
                        f"Recent Proventos: {json.dumps(db_info['recent_proventos'], ensure_ascii=False)}"
                    )
                if db_info.get("recent_insiders"):
                    parts.append(
                        f"Recent Insider Trades: {json.dumps(db_info['recent_insiders'], ensure_ascii=False)}"
                    )
                merged_lines.append("\n".join(parts))
            sections.append("Pinned Securities:\n" + "\n\n".join(merged_lines))

    visible_rows = context.get("visible_rows")
    if isinstance(visible_rows, list) and visible_rows:
        table_txt = _format_rows_table(visible_rows)
        if table_txt:
            total_note = context.get("total_rows")
            suffix = f" (showing top {min(len(visible_rows), MAX_VISIBLE_ROWS)} of {total_note})" if total_note else ""
            sections.append(f"Visible Table Rows{suffix}:\n{table_txt}")

    if not sections:
        return base

    ctx_block = "\n\n".join(sections)
    if len(ctx_block) > MAX_CONTEXT_CHARS:
        ctx_block = ctx_block[:MAX_CONTEXT_CHARS] + "\n...[context truncated]"
    return f"{base}\n\n---\nLIVE INTRINSIC CONTEXT:\n{ctx_block}"


def parse_openai_sse_line(line: str) -> Optional[str]:
    """Extract text delta from an OpenAI-compatible SSE line."""
    raw = (line or "").strip()
    if not raw.startswith("data:"):
        return None
    payload_str = raw[5:].strip()
    if not payload_str or payload_str == "[DONE]":
        return None
    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) and content else None


def parse_anthropic_sse_line(line: str) -> Optional[str]:
    """Extract text delta from an Anthropic Messages SSE line."""
    raw = (line or "").strip()
    if not raw.startswith("data:"):
        return None
    payload_str = raw[5:].strip()
    if not payload_str or payload_str == "[DONE]":
        return None
    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        return None
    if payload.get("type") != "content_block_delta":
        return None
    delta = payload.get("delta") or {}
    if delta.get("type") == "text_delta":
        text = delta.get("text")
        return text if isinstance(text, str) and text else None
    return None


def _build_request_spec(
    provider_id: str,
    model: Optional[str],
    messages: List[Dict[str, str]],
    system_prompt: str,
    api_key: str,
    stream: bool,
    max_tokens: int,
) -> tuple[str, str, Dict[str, str], Dict[str, Any]]:
    cfg = get_provider_config(provider_id)
    resolved_model = (model or "").strip() or cfg["default_model"]
    url = cfg["url"]
    headers: Dict[str, str] = {"Content-Type": "application/json"}

    if cfg["protocol"] == "anthropic":
        headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
        payload: Dict[str, Any] = {
            "model": resolved_model,
            "system": system_prompt,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": stream,
        }
    else:
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if provider_id == "openrouter":
            headers["HTTP-Referer"] = "http://localhost:3000"
            headers["X-Title"] = "Intrinsic"
        oai_messages = [{"role": "system", "content": system_prompt}, *messages]
        payload = {
            "model": resolved_model,
            "messages": oai_messages,
            "stream": stream,
        }
        if _is_reasoning_model(resolved_model):
            payload["max_completion_tokens"] = max_tokens
        else:
            payload["max_tokens"] = max_tokens

    return cfg["protocol"], url, headers, payload


async def verify_provider_connection(
    provider_id: str,
    model: Optional[str],
    api_key: str,
) -> Dict[str, Any]:
    """Validate credentials with a minimal non-streaming request."""
    cfg = get_provider_config(provider_id)
    resolved_model = (model or "").strip() or cfg["default_model"]
    verify_max_tokens = 64 if _is_reasoning_model(resolved_model) else 16
    _, url, headers, payload = _build_request_spec(
        provider_id=provider_id,
        model=resolved_model,
        messages=[{"role": "user", "content": "ping"}],
        system_prompt="Reply OK.",
        api_key=api_key,
        stream=False,
        max_tokens=verify_max_tokens,
    )
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as e:
        raise ValueError(f"Connection failed: {sanitize_error(str(e), api_key)}") from e

    if resp.status_code >= 400:
        err_detail = sanitize_error(resp.text or f"HTTP {resp.status_code}", api_key)
        raise ValueError(f"{cfg['label']} returned HTTP {resp.status_code}: {err_detail}")

    return {"ok": True, "provider": cfg["id"], "model": resolved_model}


async def exchange_openrouter_code(code: str, code_verifier: str) -> str:
    """Exchange an OpenRouter OAuth PKCE authorization code for an API key."""
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                OPENROUTER_AUTH_EXCHANGE_URL,
                json={
                    "code": code,
                    "code_verifier": code_verifier,
                    "code_challenge_method": "S256",
                },
            )
    except httpx.HTTPError as e:
        raise ValueError(f"OpenRouter exchange failed: {sanitize_error(str(e))}") from e

    if resp.status_code >= 400:
        raise ValueError(
            f"OpenRouter exchange returned HTTP {resp.status_code}: {sanitize_error(resp.text)}"
        )

    data = resp.json()
    key = data.get("key") if isinstance(data, dict) else None
    if not key or not isinstance(key, str):
        raise ValueError("OpenRouter exchange response did not include a key.")
    return key


def _allowed_oauth_origins() -> List[str]:
    raw = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000",
    )
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def validate_oauth_origin(origin: str) -> str:
    """Ensure the popup targetOrigin is in our explicit CORS allowlist."""
    cleaned = (origin or "").strip().rstrip("/")
    if not cleaned or cleaned not in _allowed_oauth_origins():
        raise ValueError(f"Origin not allowed for OAuth popup: {origin!r}")
    return cleaned


def _normalize_oauth_provider(provider_id: str) -> str:
    pid = (provider_id or "").strip().lower()
    if pid in ("copilot", "github"):
        return "copilot"
    if pid in ("gemini", "google"):
        return "gemini"
    raise ValueError(f"Direct OAuth popup is not supported for provider: {provider_id!r}")


def _prune_expired_oauth_states() -> None:
    now = time.time()
    expired = [
        k for k, v in _OAUTH_STATES.items()
        if (now - float(v.get("created_at", 0))) > OAUTH_STATE_TTL_SECONDS
    ]
    for k in expired:
        _OAUTH_STATES.pop(k, None)


def build_oauth_authorize_url(provider_id: str, origin: str, callback_url: str) -> str:
    """Create a single-use OAuth state and return the provider's authorize URL."""
    norm = _normalize_oauth_provider(provider_id)
    valid_origin = validate_oauth_origin(origin)
    _prune_expired_oauth_states()

    if norm == "copilot":
        client_id = os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise RuntimeError(
                "GitHub OAuth is not configured. Set GITHUB_OAUTH_CLIENT_ID and "
                "GITHUB_OAUTH_CLIENT_SECRET in .env (see .env.example)."
            )
        state = secrets.token_urlsafe(32)
        _OAUTH_STATES[state] = {
            "provider": norm,
            "origin": valid_origin,
            "callback_url": callback_url,
            "created_at": time.time(),
        }
        params = {
            "client_id": client_id,
            "redirect_uri": callback_url,
            "scope": "read:user",
            "state": state,
        }
        return f"{GITHUB_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"

    client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise RuntimeError(
            "Google OAuth is not configured. Set GOOGLE_OAUTH_CLIENT_ID and "
            "GOOGLE_OAUTH_CLIENT_SECRET in .env (see .env.example)."
        )
    state = secrets.token_urlsafe(32)
    _OAUTH_STATES[state] = {
        "provider": norm,
        "origin": valid_origin,
        "callback_url": callback_url,
        "created_at": time.time(),
    }
    params = {
        "client_id": client_id,
        "redirect_uri": callback_url,
        "response_type": "code",
        "scope": GOOGLE_GEMINI_SCOPES,
        "access_type": "online",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"


async def complete_oauth_callback(
    provider_id: str,
    code: Optional[str],
    state: Optional[str],
    error: Optional[str],
) -> tuple[str, Dict[str, Any]]:
    """Validate single-use state and exchange OAuth code for an access token."""
    norm = _normalize_oauth_provider(provider_id)
    _prune_expired_oauth_states()
    if not state or state not in _OAUTH_STATES:
        raise ValueError("Invalid or expired OAuth state. Please try signing in again.")

    saved = _OAUTH_STATES.pop(state)
    if saved.get("provider") != norm:
        raise ValueError("OAuth provider mismatch.")

    origin = saved["origin"]
    callback_url = saved["callback_url"]

    if error or not code:
        return origin, {
            "type": "intrinsic-oauth-result",
            "provider": norm,
            "error": sanitize_error(error or "Authorization cancelled."),
        }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if norm == "copilot":
                resp = await client.post(
                    GITHUB_OAUTH_TOKEN_URL,
                    headers={"Accept": "application/json"},
                    data={
                        "client_id": os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip(),
                        "client_secret": os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip(),
                        "code": code,
                        "redirect_uri": callback_url,
                    },
                )
            else:
                resp = await client.post(
                    GOOGLE_OAUTH_TOKEN_URL,
                    data={
                        "client_id": os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
                        "client_secret": os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
                        "code": code,
                        "redirect_uri": callback_url,
                        "grant_type": "authorization_code",
                    },
                )
    except httpx.HTTPError as e:
        return origin, {
            "type": "intrinsic-oauth-result",
            "provider": norm,
            "error": sanitize_error(f"Token exchange failed: {e}"),
        }

    if resp.status_code >= 400:
        return origin, {
            "type": "intrinsic-oauth-result",
            "provider": norm,
            "error": sanitize_error(f"HTTP {resp.status_code}: {resp.text}"),
        }

    data = resp.json() if resp.content else {}
    token = data.get("access_token") if isinstance(data, dict) else None
    if not token or not isinstance(token, str):
        err_msg = (
            data.get("error_description") or data.get("error") or "No access token returned."
            if isinstance(data, dict)
            else "No access token returned."
        )
        return origin, {
            "type": "intrinsic-oauth-result",
            "provider": norm,
            "error": sanitize_error(str(err_msg)),
        }

    return origin, {
        "type": "intrinsic-oauth-result",
        "provider": norm,
        "key": token,
    }


def render_oauth_popup_html(origin: str, payload: Dict[str, Any]) -> str:
    """Return a self-closing HTML page that posts OAuth result to the exact opener origin."""
    payload_json = json.dumps(payload).replace("</", "<\\/")
    origin_json = json.dumps(origin)
    status_text = "Connected! Closing window..." if payload.get("key") else "Authentication finished. You can close this window."
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<title>Intrinsic Auth</title></head>"
        "<body style='background:#050505;color:#45A5AE;font-family:monospace;padding:2rem;'>"
        f"<p>{status_text}</p>"
        "<script>"
        f"try {{ if (window.opener) {{ window.opener.postMessage({payload_json}, {origin_json}); }} }} catch (e) {{}}"
        "setTimeout(function(){ window.close(); }, 150);"
        "</script></body></html>"
    )


async def stream_chat_completion(
    provider_id: str,
    model: Optional[str],
    messages: List[Dict[str, str]],
    context: Optional[Dict[str, Any]],
    api_key: str,
) -> AsyncIterator[str]:
    """Stream normalized SSE JSON frames from the selected LLM provider."""
    system_prompt = await asyncio.to_thread(build_system_prompt, context)
    protocol, url, headers, payload = _build_request_spec(
        provider_id=provider_id,
        model=model,
        messages=messages,
        system_prompt=system_prompt,
        api_key=api_key,
        stream=True,
        max_tokens=2048,
    )
    parser = parse_anthropic_sse_line if protocol == "anthropic" else parse_openai_sse_line

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    raw_body = await resp.aread()
                    err_text = sanitize_error(
                        raw_body.decode("utf-8", errors="replace"), api_key
                    )
                    yield f"data: {json.dumps({'error': f'HTTP {resp.status_code}: {err_text}'})}\n\n"
                    return

                async for line in resp.aiter_lines():
                    chunk = parser(line)
                    if chunk:
                        yield f"data: {json.dumps({'delta': chunk})}\n\n"
    except httpx.TimeoutException:
        yield f"data: {json.dumps({'error': 'Request timed out while contacting the LLM provider.'})}\n\n"
        return
    except httpx.HTTPError as e:
        yield f"data: {json.dumps({'error': sanitize_error(str(e), api_key)})}\n\n"
        return

    yield f"data: {json.dumps({'done': True})}\n\n"
