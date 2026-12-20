"""
SEC Form 4 XML Insider Trade parser, cluster detector, and BR <-> US ADR map.

All XML parsing and cluster-detection functions are pure and use Python's
stdlib `xml.etree.ElementTree`. Parsed Form 4 filings are cached permanently
in SQLite (`InsiderTrade`) keyed by SEC accession number.
"""
import datetime
import logging
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from ..database import db
from ..models import InsiderTrade
from ..providers.sec_provider import (
    SEC_ARCHIVES_BASE,
    _rate_limited_get,
    normalize_us_ticker,
    pad_cik,
)
from .news_classifier import extract_ticker_root

logger = logging.getLogger(__name__)

LARGE_SELL_THRESHOLD_USD = 1_000_000.0

# Major Brazilian ADRs (US ticker -> 4-char B3 root)
US_ADR_TO_BR_ROOT: Dict[str, str] = {
    "PBR": "PETR",
    "PBR-A": "PETR",
    "VALE": "VALE",
    "ITUB": "ITUB",
    "BBD": "BBDC",
    "BBDO": "BBDC",
    "BSBR": "SANB",
    "ABEV": "ABEV",
    "ERJ": "EMBR",
    "SBS": "SBSP",
    "GGB": "GGBR",
    "SID": "CSNA",
    "SUZ": "SUZB",
    "BRFS": "BRFS",
    "EBR": "ELET",
    "EBR-B": "ELET",
    "ELP": "CPLE",
    "CIG": "CMIG",
    "VIV": "VIVT",
    "TIMB": "TIMS",
    "AZUL": "AZUL",
    "BAK": "BRKM",
    "UGP": "UGPA",
    "CSAN": "CSAN",
    "LND": "AGRO",
    "NU": "ROXO",
    "XP": "XPBR",
    "STNE": "STOC",
    "PAGS": "PAGS",
}

BR_ROOT_TO_US_ADRS: Dict[str, List[str]] = {}
for _us, _br in US_ADR_TO_BR_ROOT.items():
    BR_ROOT_TO_US_ADRS.setdefault(_br, []).append(_us)


def get_linked_counterpart(symbol: str, market: str) -> Optional[Dict[str, str]]:
    """
    Returns the cross-market ADR counterpart if known:
      - market='US', symbol='PBR'  -> {'market': 'BR', 'ticker': 'PETR'}
      - market='BR', symbol='PETR' -> {'market': 'US', 'ticker': 'PBR'}
    """
    mkt = (market or "BR").strip().upper()
    if mkt == "US":
        us_sym = normalize_us_ticker(symbol)
        br_root = US_ADR_TO_BR_ROOT.get(us_sym)
        if br_root:
            return {"market": "BR", "ticker": br_root}
    else:
        br_root = extract_ticker_root(symbol)
        adrs = BR_ROOT_TO_US_ADRS.get(br_root)
        if adrs:
            return {"market": "US", "ticker": adrs[0]}
    return None


def strip_xslt_prefix(primary_doc: str) -> str:
    """
    SEC submissions JSON often returns `xslF345X05/form4.xml` as primaryDocument.
    Stripping the leading XSLT directory yields the raw XML filename `form4.xml`.
    """
    doc = (primary_doc or "").strip()
    if "/" in doc:
        return doc.rsplit("/", 1)[-1]
    return doc


def _text(elem: Optional[ET.Element], path: str) -> str:
    if elem is None:
        return ""
    found = elem.find(path)
    return (found.text or "").strip() if found is not None else ""


def _float(elem: Optional[ET.Element], path: str) -> Optional[float]:
    raw = _text(elem, path)
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


_MAX_FORM4_XML_BYTES = 2_000_000


def parse_form4_xml(xml_text: str) -> List[Dict[str, Any]]:
    """
    Pure parser for SEC Form 4 XML (`ownershipDocument`).
    Returns a list of non-derivative transaction dicts.
    """
    if not xml_text or len(xml_text) > _MAX_FORM4_XML_BYTES:
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    owner = root.find("reportingOwner")
    insider_name = _text(owner, "reportingOwnerId/rptOwnerName") or "Unknown Insider"
    title = _text(owner, "reportingOwnerRelationship/officerTitle")
    if not title:
        if _text(owner, "reportingOwnerRelationship/isDirector") in ("1", "true", "True"):
            title = "Director"
        elif _text(owner, "reportingOwnerRelationship/isTenPercentOwner") in ("1", "true", "True"):
            title = "10% Owner"
        elif _text(owner, "reportingOwnerRelationship/isOfficer") in ("1", "true", "True"):
            title = "Officer"

    # Detect Rule 10b5-1 trading plan flag at document or footnote level
    aff_10b5 = _text(root, "aff10b5One") in ("1", "true", "True")
    footnotes_text = " ".join(
        (fn.text or "") for fn in root.findall("footnotes/footnote")
    ).lower()
    is_10b5_1 = aff_10b5 or ("10b5-1" in footnotes_text)

    trades: List[Dict[str, Any]] = []
    for txn in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _text(txn, "transactionCoding/transactionCode").upper()
        if not code:
            continue
        trade_date = _text(txn, "transactionDate/value") or None
        shares = _float(txn, "transactionAmounts/transactionShares/value")
        price = _float(txn, "transactionAmounts/transactionPricePerShare/value")
        if shares is None or shares <= 0:
            continue
        value_usd = round(shares * price, 2) if (price is not None and price > 0) else None
        trades.append({
            "insider_name": insider_name,
            "insider_role": title or None,
            "transaction_code": code,
            "shares": shares,
            "price": price,
            "value_usd": value_usd,
            "trade_date": trade_date,
            "is_10b5_1": is_10b5_1,
        })
    return trades


def summarize_form4_signal(trades: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Distills a Form 4's transactions into a single high-signal summary:
      - Open-market buy (`P`) -> action='BUY'
      - Discretionary large sale (`S`, not 10b5-1, total >= $1M) -> action='LARGE_SELL'
      - Otherwise -> action='ROUTINE'
    """
    if not trades:
        return None
    buys = [t for t in trades if t.get("transaction_code") == "P"]
    if buys:
        total_val = sum(float(t.get("value_usd") or 0.0) for t in buys)
        total_shares = sum(float(t.get("shares") or 0.0) for t in buys)
        first = buys[0]
        return {
            "action": "BUY",
            "insider_name": first.get("insider_name"),
            "insider_role": first.get("insider_role"),
            "shares": round(total_shares, 2),
            "value_usd": round(total_val, 2) if total_val > 0 else None,
            "is_10b5_1": False,
        }

    disc_sells = [
        t for t in trades
        if t.get("transaction_code") == "S" and not t.get("is_10b5_1")
    ]
    if disc_sells:
        total_val = sum(float(t.get("value_usd") or 0.0) for t in disc_sells)
        total_shares = sum(float(t.get("shares") or 0.0) for t in disc_sells)
        if total_val >= LARGE_SELL_THRESHOLD_USD:
            first = disc_sells[0]
            return {
                "action": "LARGE_SELL",
                "insider_name": first.get("insider_name"),
                "insider_role": first.get("insider_role"),
                "shares": round(total_shares, 2),
                "value_usd": round(total_val, 2),
                "is_10b5_1": False,
            }

    first = trades[0]
    return {
        "action": "ROUTINE",
        "insider_name": first.get("insider_name"),
        "insider_role": first.get("insider_role"),
        "shares": round(sum(float(t.get("shares") or 0.0) for t in trades), 2),
        "value_usd": None,
        "is_10b5_1": bool(first.get("is_10b5_1")),
    }


def detect_insider_cluster(
    trades: List[Dict[str, Any]],
    window_days: int = 30,
    today: Optional[datetime.date] = None,
) -> bool:
    """
    Returns True if >= 2 distinct insiders executed open-market buys (`P`)
    within the last `window_days` days.
    """
    ref_today = today or datetime.date.today()
    cutoff = (ref_today - datetime.timedelta(days=window_days)).isoformat()
    buyers = set()
    for t in trades:
        if t.get("transaction_code") != "P":
            continue
        td = t.get("trade_date") or ""
        if td and td >= cutoff:
            name = (t.get("insider_name") or "").strip().upper()
            if name:
                buyers.add(name)
    return len(buyers) >= 2


def _xml_url_from_link(cik: str, accession: str, link: str) -> str:
    cik_int = str(int(pad_cik(cik)))
    acc_clean = accession.replace("-", "")
    filename = strip_xslt_prefix(link.rsplit("/", 1)[-1] if "/" in (link or "") else "")
    if filename.lower().endswith(".xml"):
        return f"{SEC_ARCHIVES_BASE}/{cik_int}/{acc_clean}/{filename}"
    return ""


def get_or_fetch_form4_trades(
    cik: str,
    ticker: str,
    accession: str,
    link: str,
) -> List[Dict[str, Any]]:
    """Returns cached `InsiderTrade` rows for an accession, fetching Form 4 XML once if needed."""
    cached = list(InsiderTrade.select().where(InsiderTrade.accession == accession).dicts())
    if cached:
        return cached

    xml_url = _xml_url_from_link(cik, accession, link)
    if not xml_url:
        return []
    try:
        resp = _rate_limited_get(xml_url)
        parsed = parse_form4_xml(resp.text)
    except Exception as e:
        logger.debug("Form 4 XML fetch failed for %s (%s): %s", ticker, accession, e)
        return []

    if not parsed:
        return []

    now = datetime.datetime.now()
    records = [
        {
            "accession": accession,
            "cik": pad_cik(cik),
            "ticker": normalize_us_ticker(ticker),
            "insider_name": t["insider_name"],
            "insider_role": t["insider_role"],
            "transaction_code": t["transaction_code"],
            "shares": t["shares"],
            "price": t["price"],
            "value_usd": t["value_usd"],
            "trade_date": t["trade_date"],
            "is_10b5_1": t["is_10b5_1"],
            "fetched_at": now,
        }
        for t in parsed
    ]
    try:
        with db.atomic():
            InsiderTrade.insert_many(records).on_conflict_ignore().execute()
    except Exception as e:
        logger.debug("InsiderTrade insert skipped (%s): %s", accession, e)
    return parsed


def get_ticker_insider_summary(ticker: str, days: int = 90) -> Dict[str, Any]:
    """Returns recent parsed open-market buys & cluster flag for a US ticker."""
    norm = normalize_us_ticker(ticker)
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    trades = list(
        InsiderTrade.select()
        .where((InsiderTrade.ticker == norm) & (InsiderTrade.trade_date >= cutoff))
        .order_by(InsiderTrade.trade_date.desc())
        .dicts()
    )
    buys = [t for t in trades if t.get("transaction_code") == "P"]
    return {
        "buy_count": len(buys),
        "total_buy_usd": round(sum(float(b.get("value_usd") or 0.0) for b in buys), 2),
        "insider_cluster": detect_insider_cluster(trades, window_days=30),
        "recent_buys": buys[:10],
    }
