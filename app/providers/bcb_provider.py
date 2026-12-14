"""
Banco Central do Brasil (BCB) SGS macro data provider.

Fetches live Brazilian macroeconomic indicators:
  - 432:   Selic target rate (% p.a.)
  - 4389:  CDI annualized rate (% p.a.)
  - 13522: IPCA 12-month accumulated inflation (%)

Results are cached for 24 hours in SQLite (`ParsedMetricsCache` under key
`__MACRO_BCB__`). On failure, falls back to `app/config.py` defaults with
`is_fallback=True`.
"""
import datetime
import json
import logging
from typing import Any, Dict, Optional, Tuple

import requests

from ..config import DEFAULT_SELIC_RATE, REQUEST_TIMEOUT
from ..models import ParsedMetricsCache

logger = logging.getLogger(__name__)

BCB_SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series_id}/dados/ultimos/1?formato=json"
BCB_SERIES = {
    "selic": 432,
    "cdi": 4389,
    "ipca_12m": 13522,
}
MACRO_CACHE_KEY = "__MACRO_BCB__"
MACRO_CACHE_HOURS = 24


def _fetch_sgs_latest(series_id: int, timeout: int = REQUEST_TIMEOUT) -> Tuple[Optional[float], Optional[str]]:
    """Fetches the most recent (value, date) from a BCB SGS series."""
    url = BCB_SGS_URL.format(series_id=series_id)
    resp = requests.get(url, timeout=timeout, headers={"Accept": "application/json"})
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, list) or not payload:
        return None, None
    latest = payload[-1]
    raw_val = latest.get("valor")
    raw_date = latest.get("data")
    if raw_val is None:
        return None, raw_date
    return round(float(str(raw_val).replace(",", ".")), 4), raw_date


def _read_macro_cache() -> Optional[Dict[str, Any]]:
    try:
        record = ParsedMetricsCache.get_or_none(ParsedMetricsCache.ticker == MACRO_CACHE_KEY)
        if not record:
            return None
        age = datetime.datetime.now() - record.last_updated
        if age < datetime.timedelta(hours=MACRO_CACHE_HOURS):
            return json.loads(record.data)
    except Exception as e:
        logger.debug("Macro cache read skipped: %s", e)
    return None


def _write_macro_cache(payload: Dict[str, Any]) -> None:
    try:
        now = datetime.datetime.now()
        serialized = json.dumps(payload)
        record = ParsedMetricsCache.get_or_none(ParsedMetricsCache.ticker == MACRO_CACHE_KEY)
        if record:
            record.data = serialized
            record.last_updated = now
            record.save()
        else:
            ParsedMetricsCache.create(ticker=MACRO_CACHE_KEY, data=serialized, last_updated=now)
    except Exception as e:
        logger.debug("Macro cache write skipped: %s", e)


def get_macro_rates(use_cache: bool = True) -> Dict[str, Any]:
    """
    Returns live Brazilian macro rates from BCB SGS, cached for 24 hours.
    Falls back to `config.py` defaults if BCB is unreachable.
    """
    if use_cache:
        cached = _read_macro_cache()
        if cached is not None:
            return cached

    selic: Optional[float] = None
    cdi: Optional[float] = None
    ipca_12m: Optional[float] = None
    as_of: Optional[str] = None

    for field, series_id in BCB_SERIES.items():
        try:
            val, dt = _fetch_sgs_latest(series_id)
            if val is not None:
                if field == "selic":
                    selic = val
                elif field == "cdi":
                    cdi = val
                elif field == "ipca_12m":
                    ipca_12m = val
                if dt and (as_of is None or field == "selic"):
                    as_of = dt
        except Exception as e:
            logger.warning("BCB SGS fetch failed for %s (series %s): %s", field, series_id, e)

    is_fallback = selic is None
    result = {
        "selic": selic if selic is not None else DEFAULT_SELIC_RATE,
        "cdi": cdi,
        "ipca_12m": ipca_12m,
        "as_of": as_of,
        "source": "fallback" if is_fallback else "bcb_sgs",
        "is_fallback": is_fallback,
    }

    if not is_fallback:
        _write_macro_cache(result)

    return result
