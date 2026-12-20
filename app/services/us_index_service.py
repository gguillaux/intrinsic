"""
US Market Index Composition Service.

Fetches real daily index constituents and weights from free, official public
sources with zero API keys:
  - State Street SPDR daily holdings XLSX (`ssga.com`): DJI, SP500, SPYV, SPYG,
    MDY, SPSM, SLYV, SDY, SPYD, RWR (US REITs), XLRE, and SPDR Sector indices.
  - Nasdaq official JSON API (`api.nasdaq.com`): NDX (Nasdaq-100).

Results are cached in SQLite (`IndexComposition`) for 24 hours on demand.
"""
import datetime
import io
import logging
import re
from typing import Any, Dict, List, Tuple

import openpyxl
import requests

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import IndexComposition

logger = logging.getLogger(__name__)

_SSGA_URL = "https://www.ssga.com/us/en/intermediary/etfs/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{etf}.xlsx"
_NASDAQ100_URL = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_TICKER_VALID_RE = re.compile(r"^[A-Z]{1,5}(?:-[A-Z])?$")

# US Index registry: code -> {etf (or 'NASDAQ100'), target_tab, label}
US_INDEX_REGISTRY: Dict[str, Dict[str, str]] = {
    "DJI":   {"source": "ssga", "etf": "dia",  "target_tab": "us-stocks", "label": "Dow Jones 30 (DIA)"},
    "NDX":   {"source": "nasdaq", "etf": "ndx", "target_tab": "us-stocks", "label": "Nasdaq-100"},
    "SP500": {"source": "ssga", "etf": "spy",  "target_tab": "us-stocks", "label": "S&P 500 (SPY)"},
    "SPYV":  {"source": "ssga", "etf": "spyv", "target_tab": "us-stocks", "label": "S&P 500 Value (SPYV)"},
    "SPYG":  {"source": "ssga", "etf": "spyg", "target_tab": "us-stocks", "label": "S&P 500 Growth (SPYG)"},
    "MDY":   {"source": "ssga", "etf": "mdy",  "target_tab": "us-stocks", "label": "S&P 400 MidCap (MDY)"},
    "SPSM":  {"source": "ssga", "etf": "spsm", "target_tab": "us-stocks", "label": "S&P 600 SmallCap (SPSM)"},
    "SLYV":  {"source": "ssga", "etf": "slyv", "target_tab": "us-stocks", "label": "S&P 600 SmallCap Value (SLYV)"},
    "SDY":   {"source": "ssga", "etf": "sdy",  "target_tab": "us-stocks", "label": "S&P Dividend Aristocrats (SDY)"},
    "SPYD":  {"source": "ssga", "etf": "spyd", "target_tab": "us-stocks", "label": "S&P 500 High Dividend (SPYD)"},
    "RWR":   {"source": "ssga", "etf": "rwr",  "target_tab": "us-reits",  "label": "Dow Jones US REITs (RWR)"},
    "XLRE":  {"source": "ssga", "etf": "xlre", "target_tab": "us-reits",  "label": "S&P Real Estate (XLRE)"},
    "XLF":   {"source": "ssga", "etf": "xlf",  "target_tab": "us-stocks", "label": "US Financials (XLF)"},
    "XLK":   {"source": "ssga", "etf": "xlk",  "target_tab": "us-stocks", "label": "US Technology (XLK)"},
    "XLE":   {"source": "ssga", "etf": "xle",  "target_tab": "us-stocks", "label": "US Energy (XLE)"},
    "XLU":   {"source": "ssga", "etf": "xlu",  "target_tab": "us-stocks", "label": "US Utilities (XLU)"},
    "XLV":   {"source": "ssga", "etf": "xlv",  "target_tab": "us-stocks", "label": "US Healthcare (XLV)"},
    "XLP":   {"source": "ssga", "etf": "xlp",  "target_tab": "us-stocks", "label": "US Consumer Staples (XLP)"},
    "XLI":   {"source": "ssga", "etf": "xli",  "target_tab": "us-stocks", "label": "US Industrials (XLI)"},
}


def is_us_index(name: str) -> bool:
    return (name or "").strip().upper() in US_INDEX_REGISTRY


def _clean_us_symbol(raw: Any) -> str:
    s = str(raw or "").strip().upper().replace(".", "-")
    if s in ("-", "USD", "CASH", "N/A", ""):
        return ""
    if not _TICKER_VALID_RE.match(s):
        return ""
    return s


def parse_ssga_xlsx_bytes(content: bytes) -> List[Tuple[str, float]]:
    """Pure parser for State Street SPDR daily holdings XLSX -> `[(ticker, weight_pct)]`."""
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    ticker_idx = None
    weight_idx = None
    parsed: List[Tuple[str, float]] = []
    seen = set()

    for row in ws.iter_rows(values_only=True):
        if ticker_idx is None:
            lowered = [str(c or "").strip().lower() for c in row]
            if "ticker" in lowered and "weight" in lowered:
                ticker_idx = lowered.index("ticker")
                weight_idx = lowered.index("weight")
            continue

        if len(row) <= max(ticker_idx, weight_idx):
            continue
        sym = _clean_us_symbol(row[ticker_idx])
        if not sym or sym in seen:
            continue
        try:
            weight = float(row[weight_idx])
        except (ValueError, TypeError):
            continue
        if weight <= 0:
            continue
        seen.add(sym)
        parsed.append((sym, round(weight, 4)))

    wb.close()
    parsed.sort(key=lambda x: x[1], reverse=True)
    return parsed


def parse_nasdaq100_json(payload: Dict[str, Any]) -> List[Tuple[str, float]]:
    """Pure parser for Nasdaq-100 official API JSON -> market-cap weighted `[(ticker, weight_pct)]`."""
    rows = (payload or {}).get("data", {}).get("data", {}).get("rows") or []
    caps: List[Tuple[str, float]] = []
    seen = set()
    for r in rows:
        sym = _clean_us_symbol(r.get("symbol"))
        if not sym or sym in seen:
            continue
        raw_cap = str(r.get("marketCap") or "0").replace(",", "").replace("$", "").strip()
        try:
            cap = float(raw_cap)
        except ValueError:
            cap = 0.0
        seen.add(sym)
        caps.append((sym, max(cap, 0.0)))

    total_cap = sum(c for _, c in caps)
    if total_cap <= 0:
        eq = round(100.0 / len(caps), 4) if caps else 0.0
        return [(s, eq) for s, _ in caps]

    weighted = [(s, round((c / total_cap) * 100.0, 4)) for s, c in caps]
    weighted.sort(key=lambda x: x[1], reverse=True)
    return weighted


def fetch_us_index_from_api(index_name: str) -> List[Tuple[str, float]]:
    code = (index_name or "").strip().upper()
    meta = US_INDEX_REGISTRY.get(code)
    if not meta:
        return []
    if meta["source"] == "nasdaq":
        resp = requests.get(
            _NASDAQ100_URL,
            headers={**_HEADERS, "Accept": "application/json"},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        return parse_nasdaq100_json(resp.json())

    url = _SSGA_URL.format(etf=meta["etf"])
    resp = requests.get(url, headers=_HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    return parse_ssga_xlsx_bytes(resp.content)


def get_us_index_composition(index_name: str, force_refresh: bool = False) -> List[dict]:
    """Returns cached US index constituents, refreshing from SSGA/Nasdaq if stale (>24h)."""
    code = (index_name or "").strip().upper()
    if code not in US_INDEX_REGISTRY:
        return []

    now = datetime.datetime.now()
    threshold = now - datetime.timedelta(hours=24)

    latest = (
        IndexComposition.select(IndexComposition.last_updated)
        .where(IndexComposition.index_name == code)
        .order_by(IndexComposition.last_updated.desc())
        .first()
    )
    existing_count = IndexComposition.select().where(IndexComposition.index_name == code).count()

    if force_refresh or not latest or latest.last_updated < threshold or existing_count == 0:
        try:
            constituents = fetch_us_index_from_api(code)
            if constituents:
                with db.atomic():
                    IndexComposition.delete().where(IndexComposition.index_name == code).execute()
                    records = [
                        {
                            "index_name": code,
                            "ticker": ticker,
                            "weight": weight,
                            "last_updated": now,
                        }
                        for ticker, weight in constituents
                    ]
                    for i in range(0, len(records), 500):
                        IndexComposition.insert_many(records[i : i + 500]).execute()
                logger.info("Stored %d constituents for US index %s", len(constituents), code)
        except Exception as e:
            logger.warning("US index fetch failed for %s: %s", code, e)

    return list(
        IndexComposition.select()
        .where(IndexComposition.index_name == code)
        .order_by(IndexComposition.weight.desc())
        .dicts()
    )
