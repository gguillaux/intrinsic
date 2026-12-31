"""
SEC EDGAR data provider (free, official JSON APIs).

Endpoints used:
  - Ticker <-> CIK map:  https://www.sec.gov/files/company_tickers.json
  - Company submissions: https://data.sec.gov/submissions/CIK{cik:010d}.json

Rate limit: SEC enforces <= 10 req/sec and requires a descriptive User-Agent
header (`SEC_USER_AGENT` env var). We use an 8 req/sec token bucket with
exponential backoff on 429/503.
"""
import datetime
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import SecCompany

logger = logging.getLogger(__name__)

SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

_ET_TZ = ZoneInfo("America/New_York")
_COMPANY_SYNC_DAYS = 7
_SUBMISSIONS_TTL_SECONDS = 900.0  # 15 minutes
_SUBMISSIONS_CACHE_MAX = 256

_RATE_LOCK = threading.Lock()
_MIN_INTERVAL = 1.0 / 8.0  # 8 req/sec max (safely under SEC's 10 req/sec cap)
_LAST_REQ_TS = 0.0

_SUBMISSIONS_CACHE: Dict[str, Tuple[List[Dict[str, Any]], float]] = {}
_SUBMISSIONS_LOCK = threading.Lock()


def _prune_submissions_cache(now: float) -> None:
    expired = [k for k, (_, ts) in _SUBMISSIONS_CACHE.items() if (now - ts) >= _SUBMISSIONS_TTL_SECONDS]
    for k in expired:
        _SUBMISSIONS_CACHE.pop(k, None)
    if len(_SUBMISSIONS_CACHE) >= _SUBMISSIONS_CACHE_MAX:
        overflow = len(_SUBMISSIONS_CACHE) - _SUBMISSIONS_CACHE_MAX + 1
        oldest = sorted(_SUBMISSIONS_CACHE.keys(), key=lambda k: _SUBMISSIONS_CACHE[k][1])[:overflow]
        for k in oldest:
            _SUBMISSIONS_CACHE.pop(k, None)


def get_sec_user_agent() -> str:
    return os.getenv("SEC_USER_AGENT", "IntrinsicValuation/3.0 (contact@intrinsic.app)").strip()


def _sec_headers() -> Dict[str, str]:
    return {
        "User-Agent": get_sec_user_agent(),
        "Accept-Encoding": "gzip, deflate",
        "Accept": "application/json",
    }


def _rate_limited_get(url: str, timeout: int = REQUEST_TIMEOUT, max_retries: int = 2) -> requests.Response:
    """Performs an HTTP GET respecting SEC's 10 req/sec limit with backoff on 429/503."""
    global _LAST_REQ_TS
    for attempt in range(max_retries + 1):
        with _RATE_LOCK:
            now = time.monotonic()
            wait = _MIN_INTERVAL - (now - _LAST_REQ_TS)
            if wait > 0:
                time.sleep(wait)
            _LAST_REQ_TS = time.monotonic()

        resp = requests.get(url, headers=_sec_headers(), timeout=timeout)
        if resp.status_code in (429, 503) and attempt < max_retries:
            time.sleep(0.5 * (2 ** attempt))
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError(f"SEC request failed after retries: {url}")


def normalize_us_ticker(ticker: str) -> str:
    """Normalizes US tickers (e.g. 'brk.b' -> 'BRK-B', strips whitespace)."""
    return (ticker or "").strip().upper().replace(".", "-")


def pad_cik(cik: Any) -> str:
    digits = "".join(ch for ch in str(cik) if ch.isdigit())
    return digits.zfill(10)


def sync_sec_companies(force: bool = False) -> int:
    """Downloads SEC's official ticker->CIK map into `SecCompany` (weekly TTL)."""
    if not force:
        latest = SecCompany.select(SecCompany.updated_at).order_by(SecCompany.updated_at.desc()).first()
        if latest and (datetime.datetime.now() - latest.updated_at) < datetime.timedelta(days=_COMPANY_SYNC_DAYS):
            return 0

    try:
        resp = _rate_limited_get(SEC_COMPANY_TICKERS_URL)
        payload = resp.json()
    except Exception as e:
        logger.warning("Failed to sync SEC company_tickers.json: %s", e)
        return 0

    now = datetime.datetime.now()
    records: List[Dict[str, Any]] = []
    seen_ciks = set()
    for entry in (payload.values() if isinstance(payload, dict) else []):
        cik = pad_cik(entry.get("cik_str", ""))
        ticker = normalize_us_ticker(entry.get("ticker", ""))
        name = (entry.get("title") or ticker).strip()
        if not cik or not ticker or cik in seen_ciks:
            continue
        seen_ciks.add(cik)
        records.append({
            "cik": cik,
            "ticker": ticker,
            "name": name,
            "exchange": None,
            "updated_at": now,
        })

    if not records:
        return 0

    try:
        with db.atomic():
            for i in range(0, len(records), 500):
                SecCompany.insert_many(records[i : i + 500]).on_conflict_replace().execute()
        logger.info("Synced %d SEC companies into SecCompany", len(records))
        return len(records)
    except Exception as e:
        logger.warning("SecCompany upsert failed: %s", e)
        return 0


def lookup_sec_company(ticker: str) -> Optional[Dict[str, str]]:
    """Looks up `{cik, ticker, name}` for a US ticker, syncing once if table is empty."""
    norm = normalize_us_ticker(ticker)
    if not norm:
        return None
    if SecCompany.select().count() == 0:
        sync_sec_companies()

    row = SecCompany.get_or_none(SecCompany.ticker == norm)
    if not row and "-" in norm:
        row = SecCompany.get_or_none(SecCompany.ticker == norm.replace("-", ""))
    if not row:
        return None
    return {"cik": row.cik, "ticker": row.ticker, "name": row.name}


def build_filing_url(cik: str, accession_number: str, primary_document: str) -> str:
    """Constructs the direct SEC Archives URL to a filing's primary document."""
    cik_int = str(int(cik))
    acc_clean = accession_number.replace("-", "")
    if primary_document:
        return f"{SEC_ARCHIVES_BASE}/{cik_int}/{acc_clean}/{primary_document}"
    return f"{SEC_ARCHIVES_BASE}/{cik_int}/{acc_clean}/{accession_number}-index.htm"


def _parse_acceptance_et(acceptance_dt: str, filing_date: str) -> datetime.datetime:
    """Converts SEC ISO UTC acceptanceDateTime to naive US/Eastern wall-clock time."""
    if acceptance_dt:
        try:
            iso = acceptance_dt.replace("Z", "+00:00")
            dt_utc = datetime.datetime.fromisoformat(iso)
            if dt_utc.tzinfo is not None:
                return dt_utc.astimezone(_ET_TZ).replace(tzinfo=None)
            return dt_utc
        except ValueError:
            pass
    if filing_date:
        try:
            return datetime.datetime.strptime(filing_date[:10], "%Y-%m-%d").replace(hour=16, minute=5)
        except ValueError:
            pass
    return datetime.datetime.now(_ET_TZ).replace(tzinfo=None)


def parse_submissions_json(payload: Dict[str, Any], ticker: str, cik: str) -> List[Dict[str, Any]]:
    """
    Pure parser for `data.sec.gov/submissions/CIK{cik}.json`.
    Returns normalized filing dicts from `filings.recent`.
    """
    recent = (payload or {}).get("filings", {}).get("recent", {})
    forms = recent.get("form") or []
    filing_dates = recent.get("filingDate") or []
    accept_dts = recent.get("acceptanceDateTime") or []
    accessions = recent.get("accessionNumber") or []
    primary_docs = recent.get("primaryDocument") or []
    primary_descs = recent.get("primaryDocDescription") or []
    items_list = recent.get("items") or []
    company_name = (payload or {}).get("name") or ticker

    filings: List[Dict[str, Any]] = []
    n = min(len(forms), len(accessions))
    for i in range(n):
        form = str(forms[i] or "").strip().upper()
        accession = str(accessions[i] or "").strip()
        if not form or not accession:
            continue
        fdate = str(filing_dates[i] or "") if i < len(filing_dates) else ""
        acc_dt = str(accept_dts[i] or "") if i < len(accept_dts) else ""
        pdoc = str(primary_docs[i] or "") if i < len(primary_docs) else ""
        pdesc = str(primary_descs[i] or "") if i < len(primary_descs) else ""
        raw_items = items_list[i] if i < len(items_list) else []
        if isinstance(raw_items, list):
            items_str = ",".join(str(x).strip() for x in raw_items if str(x).strip())
        else:
            items_str = str(raw_items or "").strip()

        filings.append({
            "cik": pad_cik(cik),
            "ticker": normalize_us_ticker(ticker),
            "company": company_name,
            "form_type": form,
            "items": items_str or None,
            "description": pdesc or None,
            "accession": accession,
            "filing_date": fdate,
            "published_at": _parse_acceptance_et(acc_dt, fdate),
            "link": build_filing_url(pad_cik(cik), accession, pdoc),
        })
    return filings


def fetch_company_submissions(cik: str, ticker: str, use_cache: bool = True) -> List[Dict[str, Any]]:
    """Fetches recent SEC filings for a CIK with a 15-minute in-memory cache."""
    padded = pad_cik(cik)
    now = time.time()
    if use_cache:
        with _SUBMISSIONS_LOCK:
            cached = _SUBMISSIONS_CACHE.get(padded)
            if cached and (now - cached[1]) < _SUBMISSIONS_TTL_SECONDS:
                return cached[0]

    url = SEC_SUBMISSIONS_URL.format(cik=padded)
    try:
        resp = _rate_limited_get(url)
        filings = parse_submissions_json(resp.json(), ticker=ticker, cik=padded)
    except Exception as e:
        logger.warning("SEC submissions fetch failed for %s (CIK %s): %s", ticker, padded, e)
        return []

    with _SUBMISSIONS_LOCK:
        _prune_submissions_cache(now)
        _SUBMISSIONS_CACHE[padded] = (filings, now)
    return filings


def reset_sec_cache() -> None:
    """Test helper."""
    with _SUBMISSIONS_LOCK:
        _SUBMISSIONS_CACHE.clear()
