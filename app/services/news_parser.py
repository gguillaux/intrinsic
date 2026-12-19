"""
B3 news headline parser.

Typical B3 "Plantão de Notícias" headlines:
    PAGUE MENOS (PGMN-NM) - Fato Relevante - 17/12/26
    RAIZEN (RAIZ-N2) - Outros Comunicados ao Mercado - 17/12/26
    BRAZE INC (B1ZE) - Outros Comunicados ao Mercado - 18/12/26
    CANAL SEC (CASC) CRI E:191 S:1(s) Comunicado ao mercado - 18/12/2026
    HAPVIDA (HAPV-NM) - Outros Comunicados ao Mercado - 04/05/26 (C)

Resolution strategy (cheap -> fallback):
  1. Regex: first parenthesised group shaped like a B3 ticker root, with an
     optional listing-segment suffix (NM, N1, N2, MA, MB, ...).
  2. Alias map: company name -> ticker, learned from every headline that DID
     contain a ticker (so "DIRECIONAL" without a code resolves to DIRR once any
     past headline had "DIRECIONAL (DIRR-NM)").
"""
import re
import threading
import unicodedata
from typing import Dict, Iterable, Optional

# Ticker root: 4 alphanumerics starting with a letter (PGMN, B1ZE, K1YS, W2EX),
# optionally followed by share-class digits (PETR4, TAEE11), optionally a
# listing-segment suffix (-NM, -N1, -N2, -MA, -MB, -DR3 ...).
_TICKER_RE = re.compile(
    r"\(\s*([A-Z][A-Z0-9]{3})(\d{1,2})?(?:\s*-\s*([A-Z0-9]{1,4}))?\s*\)"
)
_DATE_TAIL_RE = re.compile(r"\s*-?\s*\d{2}/\d{2}/\d{2,4}(\s+\d{2}:\d{2})?.*$")

_aliases: Dict[str, str] = {}
_lock = threading.Lock()


def normalize_name(name: str) -> str:
    """Upper-case, strip accents and punctuation, collapse whitespace."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Z0-9 ]+", " ", s.upper())
    return re.sub(r"\s+", " ", s).strip()


def extract_ticker(title: str):
    """Returns (ticker_root, segment, match) or (None, None, None)."""
    m = _TICKER_RE.search(title or "")
    if not m:
        return None, None, None
    return m.group(1), m.group(3), m


def learn_aliases(titles: Iterable[str]) -> None:
    """Learns company-name -> ticker pairs from headlines that contain a ticker."""
    learned = {}
    for t in titles:
        ticker, _, m = extract_ticker(t)
        if ticker:
            company = normalize_name(t[: m.start()])
            if company:
                learned[company] = ticker
    with _lock:
        _aliases.update(learned)


def resolve_alias(company: str) -> Optional[str]:
    """Exact normalized match, then longest known alias that prefixes the text."""
    key = normalize_name(company)
    if not key:
        return None
    with _lock:
        if key in _aliases:
            return _aliases[key]
        best = None
        for alias, ticker in _aliases.items():
            # whole-word prefix match, e.g. "VRGLINHAS AEREAS" vs alias "VRGLINHAS"
            if len(alias) >= 4 and (key == alias or key.startswith(alias + " ")):
                if best is None or len(alias) > len(best[0]):
                    best = (alias, ticker)
        return best[1] if best else None


def parse_headline(title: str) -> Dict[str, Optional[str]]:
    """Parses a B3 headline into asset, segment, company and news type."""
    title = (title or "").strip()
    ticker, segment, m = extract_ticker(title)

    if m:
        company = title[: m.start()].strip(" -")
        rest = title[m.end():].strip()
    else:
        parts = title.split(" - ", 1)
        company = parts[0].strip()
        rest = parts[1] if len(parts) > 1 else ""

    rest = rest.lstrip("- ").strip()
    # Drop a leading CNPJ (e.g. "62.236.181/0001-07 - Fato Relevante")
    rest = re.sub(r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\s*-?\s*", "", rest).strip()
    if not m:
        company = re.sub(r"\s*\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\s*$", "", company).strip()
    # Detect and drop "(C)" correction markers and trailing dates from the type
    is_correction = bool(re.search(r"\(\s*C\s*\)\s*$", rest))
    rest = re.sub(r"\(\s*C\s*\)\s*$", "", rest).strip()
    news_type = _DATE_TAIL_RE.sub("", rest).strip(" -") or None

    source = "regex" if ticker else None
    if not ticker:
        ticker = resolve_alias(company)
        source = "alias" if ticker else None

    return {
        "asset": ticker,
        "segment": segment,
        "company": company or None,
        "news_type": news_type,
        "asset_source": source,
        "is_correction": is_correction,
    }


def reset_aliases() -> None:
    """Test helper."""
    with _lock:
        _aliases.clear()
