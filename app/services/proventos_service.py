"""
Proventos (Dividends, JCP, FII Rendimentos) extraction, storage, and calendar.

B3's Plantão Detail pages link to CVM PDFs rather than embedding numbers inline,
so we parse Fundamentus's structured `proventos.php` (stocks) and
`fii_proventos.php` (FIIs) tables, cache them in SQLite (`Provento`) for 24h,
and also provide a pure regex text parser (`parse_provento_text`) for pt-BR notices.
"""
import concurrent.futures
import datetime
import logging
import re
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from ..config import REQUEST_TIMEOUT
from ..database import db
from ..models import Provento
from .news_classifier import extract_ticker_root
from .news_enrichment import build_cache_by_root, pick_best_cached_ticker

logger = logging.getLogger(__name__)

_STOCK_PROVENTOS_URL = "https://www.fundamentus.com.br/proventos.php?papel={papel}"
_FII_PROVENTOS_URL = "https://www.fundamentus.com.br/fii_proventos.php?papel={papel}"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_JCP_NET_FACTOR = 0.85  # 15% IRRF on Brazilian JCP
_CACHE_HOURS = 24


def _parse_br_date(raw: str) -> Optional[str]:
    text = (raw or "").strip()
    if not text or text == "-":
        return None
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_br_float(raw: str) -> Optional[float]:
    text = (raw or "").strip().replace("R$", "").replace(" ", "")
    if not text or text == "-":
        return None
    # Handle 1.234,56 -> 1234.56
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def normalize_provento_kind(raw: str) -> str:
    upper = (raw or "").strip().upper()
    if "JCP" in upper or "JRS" in upper or "JUROS" in upper:
        return "JCP"
    if "REND" in upper:
        return "RENDIMENTO"
    if "DIV" in upper:
        return "DIVIDENDO"
    return "OTHER"


def compute_net_value(value_gross: float, kind: str) -> float:
    if kind == "JCP":
        return round(value_gross * _JCP_NET_FACTOR, 6)
    return round(value_gross, 6)


def parse_stock_proventos_html(html: str) -> List[Dict[str, Any]]:
    """Parses Fundamentus `proventos.php` table into normalized provento dicts."""
    soup = BeautifulSoup(html or "", "html.parser")
    table = soup.find("table", {"id": "resultado"})
    if not table:
        return []
    results: List[Dict[str, Any]] = []
    for tr in table.find_all("tr")[1:]:
        cols = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(cols) < 4:
            continue
        data_com = _parse_br_date(cols[0])
        raw_val = _parse_br_float(cols[1])
        kind = normalize_provento_kind(cols[2])
        pay_date = _parse_br_date(cols[3])
        qty = _parse_br_float(cols[4]) if len(cols) > 4 else 1.0
        if not data_com or raw_val is None or raw_val <= 0:
            continue
        per_share = round(raw_val / (qty if qty and qty > 0 else 1.0), 6)
        results.append({
            "kind": kind,
            "value_gross": per_share,
            "value_net": compute_net_value(per_share, kind),
            "data_com": data_com,
            "pay_date": pay_date,
        })
    return results


def parse_fii_proventos_html(html: str) -> List[Dict[str, Any]]:
    """Parses Fundamentus `fii_proventos.php` table into normalized provento dicts."""
    soup = BeautifulSoup(html or "", "html.parser")
    table = soup.find("table", {"id": "resultado"})
    if not table:
        return []
    results: List[Dict[str, Any]] = []
    for tr in table.find_all("tr")[1:]:
        cols = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(cols) < 4:
            continue
        data_com = _parse_br_date(cols[0])
        kind = normalize_provento_kind(cols[1])
        pay_date = _parse_br_date(cols[2])
        val = _parse_br_float(cols[3])
        if not data_com or val is None or val <= 0:
            continue
        gross = round(val, 6)
        results.append({
            "kind": kind,
            "value_gross": gross,
            "value_net": compute_net_value(gross, kind),
            "data_com": data_com,
            "pay_date": pay_date,
        })
    return results


def parse_provento_text(text: str) -> Optional[Dict[str, Any]]:
    """Pure regex extractor for pt-BR dividend/JCP/rendimento notice snippets."""
    if not text:
        return None
    kind = normalize_provento_kind(text)
    val_m = re.search(r"R\$\s*([0-9]+(?:\.[0-9]{3})*,[0-9]{2,6})", text)
    if not val_m:
        return None
    gross = _parse_br_float(val_m.group(1))
    if gross is None or gross <= 0:
        return None

    com_m = re.search(
        r"(?:data[- ]?com|data base|posi[çc][ãa]o acion[áa]ria)[^0-9]{0,25}(\d{2}/\d{2}/\d{2,4})",
        text,
        flags=re.IGNORECASE,
    )
    pay_m = re.search(
        r"(?:pagamento|pago em|pagto)[^0-9]{0,25}(\d{2}/\d{2}/\d{2,4})",
        text,
        flags=re.IGNORECASE,
    )
    return {
        "kind": kind,
        "value_gross": round(gross, 6),
        "value_net": compute_net_value(gross, kind),
        "data_com": _parse_br_date(com_m.group(1)) if com_m else None,
        "pay_date": _parse_br_date(pay_m.group(1)) if pay_m else None,
    }


def _fetch_single_ticker_proventos(ticker: str) -> List[Dict[str, Any]]:
    clean = ticker.strip().upper().removesuffix(".SA")
    if not clean or not re.match(r"^[A-Z0-9]{4,6}$", clean):
        return []
    is_fii = clean.endswith("11")
    url = (_FII_PROVENTOS_URL if is_fii else _STOCK_PROVENTOS_URL).format(papel=clean)
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return []
        html = resp.content.decode("latin-1", errors="replace")
        return parse_fii_proventos_html(html) if is_fii else parse_stock_proventos_html(html)
    except Exception as e:
        logger.debug("Fundamentus proventos fetch failed for %s: %s", clean, e)
        return []


def fetch_and_store_proventos(tickers: List[str], force_refresh: bool = False) -> int:
    """Fetches & caches recent proventos for the given `.SA` tickers (24h TTL)."""
    threshold = datetime.datetime.now() - datetime.timedelta(hours=_CACHE_HOURS)
    normalized: List[str] = []
    seen = set()
    for raw in tickers:
        t = raw.strip().upper()
        if not t:
            continue
        if not t.endswith(".SA"):
            t = f"{t}.SA"
        if t not in seen:
            seen.add(t)
            normalized.append(t)

    to_fetch: List[str] = []
    for t in normalized:
        if force_refresh:
            to_fetch.append(t)
            continue
        latest = (
            Provento.select(Provento.fetched_at)
            .where(Provento.ticker == t)
            .order_by(Provento.fetched_at.desc())
            .first()
        )
        if not latest or latest.fetched_at < threshold:
            to_fetch.append(t)

    if not to_fetch:
        return 0

    inserted = 0
    now = datetime.datetime.now()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(to_fetch))) as ex:
        futures = {ex.submit(_fetch_single_ticker_proventos, t): t for t in to_fetch}
        for fut in concurrent.futures.as_completed(futures):
            t = futures[fut]
            root = extract_ticker_root(t)
            try:
                items = fut.result()[:20]  # keep the 20 most recent payouts per ticker
            except Exception:
                continue
            if not items:
                continue
            records = [
                {
                    "ticker": t,
                    "asset_root": root,
                    "kind": it["kind"],
                    "value_gross": it["value_gross"],
                    "value_net": it["value_net"],
                    "data_com": it["data_com"],
                    "pay_date": it["pay_date"],
                    "source": "fundamentus",
                    "fetched_at": now,
                }
                for it in items
            ]
            try:
                with db.atomic():
                    Provento.insert_many(records).on_conflict_replace().execute()
                inserted += len(records)
            except Exception as e:
                logger.debug("Provento upsert failed for %s: %s", t, e)
    return inserted


def get_proventos_calendar(
    tickers: List[str],
    days_back: int = 30,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:
    """
    Returns recent and upcoming proventos for `tickers`, enriched with
    per-event net yield (%) against cached prices.
    """
    if not tickers:
        return []
    fetch_and_store_proventos(tickers[:30], force_refresh=force_refresh)

    norm_tickers = [t.strip().upper() if t.strip().upper().endswith(".SA") else f"{t.strip().upper()}.SA" for t in tickers if t.strip()]
    cutoff = (datetime.date.today() - datetime.timedelta(days=days_back)).isoformat()
    today_iso = datetime.date.today().isoformat()

    rows = list(
        Provento.select()
        .where(
            (Provento.ticker.in_(norm_tickers))
            & ((Provento.data_com >= cutoff) | (Provento.pay_date >= today_iso))
        )
        .order_by(Provento.data_com.desc())
        .dicts()
    )

    by_root = build_cache_by_root()
    for row in rows:
        match = pick_best_cached_ticker(row["asset_root"], by_root, {row["ticker"]})
        price = match[1].get("price") if match else None
        row["price"] = price
        row["currency"] = "BRL"
        row["yield_pct"] = round((row["value_net"] / price) * 100.0, 2) if (price and price > 0) else None
        row["is_upcoming"] = bool(row["data_com"] >= today_iso)
    return rows


_US_WITHHOLDING_NET_FACTOR = 0.70  # 30% US dividend withholding tax for non-US investors


def get_us_dividends_calendar(
    tickers: List[str],
    days_back: int = 90,
) -> List[Dict[str, Any]]:
    """
    Fetches recent & upcoming US dividends via yfinance for the given US tickers.
    Computes net payout after 30% US withholding tax (`value_net = 0.70 * gross`).
    """
    import yfinance as yf

    cleaned = list(dict.fromkeys(t.strip().upper().replace(".", "-") for t in tickers if t and t.strip()))[:25]
    if not cleaned:
        return []

    today = datetime.date.today()
    cutoff = today - datetime.timedelta(days=days_back)
    results: List[Dict[str, Any]] = []

    def _fetch_one(sym: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        try:
            tk = yf.Ticker(sym)
            info = getattr(tk, "info", {}) or {}
            price = info.get("currentPrice") or info.get("regularMarketPrice")
            seen_dates = set()

            # 1. Upcoming ex-dividend date if present in info
            ex_ts = info.get("exDividendDate")
            last_div = info.get("lastDividendValue")
            if ex_ts and last_div and float(last_div) > 0:
                ex_date = datetime.datetime.fromtimestamp(int(ex_ts), tz=datetime.timezone.utc).date()
                if ex_date >= cutoff:
                    gross = round(float(last_div), 4)
                    net = round(gross * _US_WITHHOLDING_NET_FACTOR, 4)
                    seen_dates.add(ex_date.isoformat())
                    out.append({
                        "ticker": sym,
                        "kind": "DIVIDEND (US)",
                        "value_gross": gross,
                        "value_net": net,
                        "data_com": ex_date.isoformat(),
                        "pay_date": None,
                        "price": price,
                        "currency": "USD",
                        "yield_pct": round((net / float(price)) * 100.0, 2) if (price and float(price) > 0) else None,
                        "is_upcoming": ex_date >= today,
                    })

            # 2. Recent historical dividends
            divs = getattr(tk, "dividends", None)
            if divs is not None and len(divs) > 0:
                for idx, val in divs.tail(4).items():
                    d = idx.date() if hasattr(idx, "date") else None
                    if not d or d < cutoff or d.isoformat() in seen_dates:
                        continue
                    gross = round(float(val), 4)
                    if gross <= 0:
                        continue
                    net = round(gross * _US_WITHHOLDING_NET_FACTOR, 4)
                    seen_dates.add(d.isoformat())
                    out.append({
                        "ticker": sym,
                        "kind": "DIVIDEND (US)",
                        "value_gross": gross,
                        "value_net": net,
                        "data_com": d.isoformat(),
                        "pay_date": None,
                        "price": price,
                        "currency": "USD",
                        "yield_pct": round((net / float(price)) * 100.0, 2) if (price and float(price) > 0) else None,
                        "is_upcoming": d >= today,
                    })
        except Exception as e:
            logger.debug("US dividend fetch failed for %s: %s", sym, e)
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(cleaned))) as ex:
        for batch in ex.map(_fetch_one, cleaned):
            results.extend(batch)

    results.sort(key=lambda r: r.get("data_com") or "", reverse=True)
    return results


def attach_proventos_to_news(rows: List[Dict[str, Any]]) -> None:
    """
    Zero-network lookup: for news items with `category == 'proventos'`, attaches
    the nearest cached `Provento` for that asset root within +/- 14 days.
    """
    roots = {
        extract_ticker_root(r.get("asset") or "")
        for r in rows
        if r.get("category") == "proventos" and r.get("asset")
    }
    roots.discard("")
    if not roots:
        for r in rows:
            r["provento"] = None
        return

    by_root: Dict[str, List[Dict[str, Any]]] = {}
    try:
        for p in Provento.select().where(Provento.asset_root.in_(list(roots))).dicts():
            by_root.setdefault(p["asset_root"], []).append(p)
    except Exception:
        pass

    for r in rows:
        if r.get("category") != "proventos":
            r["provento"] = None
            continue
        root = extract_ticker_root(r.get("asset") or "")
        cands = by_root.get(root) or []
        pub = r.get("published_at")
        pub_date = pub.date() if isinstance(pub, datetime.datetime) else None
        if pub_date is None and isinstance(pub, str) and len(pub) >= 10:
            try:
                pub_date = datetime.date.fromisoformat(pub[:10])
            except ValueError:
                pub_date = None
        if not cands or pub_date is None:
            r["provento"] = None
            continue

        best = None
        best_diff = 15
        for p in cands:
            try:
                com_d = datetime.date.fromisoformat(p["data_com"])
            except Exception:
                continue
            diff = abs((com_d - pub_date).days)
            if diff < best_diff:
                best_diff = diff
                best = p

        if best:
            price = (r.get("metrics") or {}).get("price")
            r["provento"] = {
                "kind": best["kind"],
                "value_gross": best["value_gross"],
                "value_net": best["value_net"],
                "data_com": best["data_com"],
                "pay_date": best["pay_date"],
                "yield_pct": round((best["value_net"] / price) * 100.0, 2) if (price and price > 0) else None,
            }
        else:
            r["provento"] = None
