"""
B3 Index Composition Service.

Fetches real daily index portfolios directly from B3's public `indexProxy` JSON
API for IBOV, IFIX, SMLL, IDIV, and IBRX (B3 code: IBXX), storing them in
SQLite (`IndexComposition`). Falls back gracefully to existing DB rows or a
small default list if B3 is unreachable.
"""
import base64
import concurrent.futures
import datetime
import json
import logging
from typing import Dict, List, Tuple

import requests

from ..config import B3_INDICES, REQUEST_TIMEOUT
from ..database import db
from ..models import IndexComposition

logger = logging.getLogger(__name__)

_B3_PORTFOLIO_URL = "https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/{payload}"
_B3_CODE_MAP = {
    "IBOV": "IBOV",
    "IFIX": "IFIX",
    "IDIV": "IDIV",
    "SMLL": "SMLL",
    "IBRA": "IBRA",
    "IBRX": "IBXX",
    "IBXL": "IBXL",
    "ICO2": "ICO2",
    "ICON": "ICON",
    "IEEX": "IEEX",
    "IFNC": "IFNC",
    "IGC": "IGCX",
    "IGCT": "IGCT",
    "IGCX": "IGCX",
    "IGNM": "IGNM",
    "IMAT": "IMAT",
    "IMOB": "IMOB",
    "INDX": "INDX",
    "ISEE": "ISEE",
    "ITAG": "ITAG",
    "IVBX": "IVBX",
    "MLCX": "MLCX",
    "UTIL": "UTIL",
}
_FALLBACK_DATA: Dict[str, List[Tuple[str, float]]] = {
    "IBOV": [("VALE3.SA", 12.5), ("ITUB4.SA", 8.2), ("PETR4.SA", 7.5), ("WEGE3.SA", 3.1), ("ABEV3.SA", 2.8)],
    "IFIX": [("HGLG11.SA", 4.1), ("KNRI11.SA", 3.2), ("MXRF11.SA", 2.5), ("XPLG11.SA", 2.1)],
    "SMLL": [("LWSA3.SA", 1.5), ("CASH3.SA", 1.2), ("TASA4.SA", 1.1)],
    "IDIV": [("BBAS3.SA", 5.5), ("TAEE11.SA", 4.2), ("EGIE3.SA", 3.8)],
    "IBRX": [("VALE3.SA", 11.0), ("ITUB4.SA", 7.8), ("PETR4.SA", 6.9)],
}


def parse_b3_portfolio_results(results: List[dict]) -> List[Tuple[str, float]]:
    """Pure parser for B3 GetPortfolioDay `results` entries -> `[(ticker.SA, weight)]`."""
    parsed: List[Tuple[str, float]] = []
    seen = set()
    for row in results or []:
        cod = str(row.get("cod") or "").strip().upper()
        if not cod or cod in seen:
            continue
        raw_part = str(row.get("part") or "0").strip().replace(".", "").replace(",", ".")
        try:
            weight = float(raw_part)
        except ValueError:
            weight = 0.0
        seen.add(cod)
        ticker = cod if cod.endswith(".SA") else f"{cod}.SA"
        parsed.append((ticker, round(weight, 4)))
    return parsed


def fetch_b3_index_from_api(index_name: str) -> List[Tuple[str, float]]:
    """Fetches all pages of a B3 index portfolio from B3's public JSON endpoint."""
    b3_code = _B3_CODE_MAP.get(index_name.upper(), index_name.upper())
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    all_rows: List[dict] = []

    for page in range(1, 5):
        params = {
            "language": "pt-br",
            "pageNumber": page,
            "pageSize": 120,
            "index": b3_code,
            "segment": "1",
        }
        b64 = base64.b64encode(json.dumps(params).encode("utf-8")).decode("ascii")
        resp = requests.get(_B3_PORTFOLIO_URL.format(payload=b64), headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        page_results = payload.get("results") or []
        all_rows.extend(page_results)
        total_pages = int((payload.get("page") or {}).get("totalPages") or 1)
        if page >= total_pages or not page_results:
            break

    return parse_b3_portfolio_results(all_rows)


def fetch_and_store_indices(force: bool = False) -> None:
    """
    Fetches real B3 index compositions (IBOV, IFIX, SMLL, IDIV, IBRX) and stores
    them in SQLite. Skips indices already refreshed in the last 24h unless `force=True`.
    """
    now = datetime.datetime.now()
    threshold = now - datetime.timedelta(hours=24)

    stale_indices: List[str] = []
    for idx_name in B3_INDICES:
        if not force:
            latest = (
                IndexComposition.select(IndexComposition.last_updated)
                .where(IndexComposition.index_name == idx_name)
                .order_by(IndexComposition.last_updated.desc())
                .first()
            )
            existing_count = IndexComposition.select().where(IndexComposition.index_name == idx_name).count()
            # Refresh if stale OR if only the tiny legacy mock (< 10 rows) is present
            if latest and latest.last_updated >= threshold and existing_count >= 10:
                continue
        stale_indices.append(idx_name)

    if not stale_indices:
        return

    fetched_map: Dict[str, List[Tuple[str, float]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(stale_indices))) as executor:
        future_to_idx = {executor.submit(fetch_b3_index_from_api, idx_name): idx_name for idx_name in stale_indices}
        for fut in concurrent.futures.as_completed(future_to_idx):
            idx_name = future_to_idx[fut]
            try:
                fetched_map[idx_name] = fut.result() or []
            except Exception as e:
                logger.warning("B3 API fetch failed for index %s: %s", idx_name, e)
                fetched_map[idx_name] = []

    for idx_name in stale_indices:
        constituents = fetched_map.get(idx_name) or []
        if not constituents:
            # Keep existing DB rows if any; otherwise seed fallback
            if IndexComposition.select().where(IndexComposition.index_name == idx_name).count() > 0:
                continue
            constituents = _FALLBACK_DATA.get(idx_name, [])

        try:
            with db.atomic():
                IndexComposition.delete().where(IndexComposition.index_name == idx_name).execute()
                records = [
                    {
                        "index_name": idx_name,
                        "ticker": ticker,
                        "weight": weight,
                        "last_updated": now,
                    }
                    for ticker, weight in constituents
                ]
                if records:
                    IndexComposition.insert_many(records).execute()
            logger.info("Stored %d real constituents for B3 index %s", len(constituents), idx_name)
        except Exception as e:
            logger.error("Failed to persist index %s: %s", idx_name, e)


def get_index_composition(index_name: str) -> List[dict]:
    """Retrieves stored composition for a given index name."""
    idx_upper = (index_name or "IBOV").upper()
    records = list(
        IndexComposition.select()
        .where(IndexComposition.index_name == idx_upper)
        .order_by(IndexComposition.weight.desc())
        .dicts()
    )
    if len(records) < 10 and idx_upper in _B3_CODE_MAP:
        fetch_and_store_indices()
        records = list(
            IndexComposition.select()
            .where(IndexComposition.index_name == idx_upper)
            .order_by(IndexComposition.weight.desc())
            .dicts()
        )
    return records
