"""
Materiality and instrument classification for B3 market news headlines.

All functions are pure, fast, and accent-insensitive.
"""
import re
from typing import Optional

from .news_parser import normalize_name

_MATERIAL_KEYWORDS = (
    "FATO RELEVANTE",
    "RECUPERACAO JUDICIAL",
    "FUSAO",
    "INCORPORACAO",
    "AQUISICAO",
    "ALIENACAO DE PARTICIPACAO",
    "OFERTA PUBLICA",
    "RECOMPRA",
    "FOLLOW ON",
    "MUDANCA DE CONTROLE",
    "REBAIXAMENTO",
    "RATING",
    "CISAO",
    "FECHAMENTO DE CAPITAL",
    "OPA",
)

_PROVENTOS_KEYWORDS = (
    "AVISO AOS ACIONISTAS",
    "AVISO AOS COTISTAS",
    "AVISO AOS DEBENTURISTAS",
    "DIVIDENDO",
    "JUROS SOBRE CAPITAL",
    "JUROS SOBRE O CAPITAL",
    "JCP",
    "RENDIMENTO",
    "PROVENTO",
    "BONIFICACAO",
    "DESDOBRAMENTO",
    "GRUPAMENTO",
    "AMORTIZACAO",
)

_ROUTINE_KEYWORDS = (
    "DADOS DIARIOS",
    "INFORME MENSAL",
    "INFORME TRIMESTRAL",
    "RELATORIO GERENCIAL",
    "POSICAO INDIVIDUAL",
    "VM POSICAO",
    "ESTATUTO",
    "EDITAL",
    "PROPOSTA DA ADMINISTRACAO",
    "PROPOSTA AGE",
    "PROPOSTA AGO",
    "SUMARIO",
    "DEMONSTRACOES FINANCEIRAS",
    "CALENDARIO DE EVENTOS",
    "OUTROS COMUNICADOS AO MERCADO",
    "COMUNICADO AO MERCADO",
    "ATA",
)

_BDR_ASSET_RE = re.compile(r"^[A-Z][0-9][A-Z0-9]{2}$")
_CRI_CRA_RE = re.compile(r"\b(CRI|CRA|DEBENTURE|DEBENTURES)\b")
_ETF_RE = re.compile(r"\b(ETF|FUNDO DE INDICE|ISHARES|VANGUARD|INVESCO|BLACKROCK|SPDR|NASDAQ|MSCI|TREASURY|BITCOIN|HASH11)\b")
_BDR_TITLE_RE = re.compile(r"\b(BDR|DRN|INC|CORP|PLC|LTD|TRUST|SHARES|HOLDINGS)\b")
_FII_RE = re.compile(r"\b(FII|FIAGRO|FI INFRA|FDO INV IMOB|FUNDO IMOBILIARIO)\b")


def _contains_keyword(haystack: str, keyword: str) -> bool:
    if len(keyword) <= 3:
        return re.search(rf"\b{re.escape(keyword)}\b", haystack) is not None
    return keyword in haystack


def classify_category(news_type: Optional[str], title: str = "") -> str:
    """
    Classifies a B3 announcement into one of:
      - 'material'   (Fato Relevante, M&A, OPA, buybacks, RJ, etc.)
      - 'proventos'  (Dividends, JCP, Aviso aos Acionistas/Cotistas, splits)
      - 'routine'    (ATAs, daily/monthly/quarterly reports, BDR notices, etc.)
      - 'other'      (anything else)
    """
    primary = normalize_name(news_type or "")
    full = normalize_name(f"{news_type or ''} {title or ''}")

    for kw in _MATERIAL_KEYWORDS:
        if _contains_keyword(primary, kw) or _contains_keyword(full, kw):
            return "material"

    for kw in _PROVENTOS_KEYWORDS:
        if _contains_keyword(primary, kw) or _contains_keyword(full, kw):
            return "proventos"

    for kw in _ROUTINE_KEYWORDS:
        if _contains_keyword(primary, kw) or _contains_keyword(full, kw):
            return "routine"

    return "other"


def classify_instrument(asset: Optional[str], title: str = "") -> str:
    """
    Tags the instrument class of a B3 filing:
      'bdr' | 'cri_cra' | 'etf' | 'fii' | 'stock'
    """
    norm_title = normalize_name(title)
    norm_asset = (asset or "").strip().upper()

    if norm_asset and _BDR_ASSET_RE.match(norm_asset):
        return "bdr"
    if _CRI_CRA_RE.search(norm_title):
        return "cri_cra"
    if _ETF_RE.search(norm_title) or "ETF" in norm_title:
        return "etf"
    if _FII_RE.search(norm_title):
        return "fii"
    if _BDR_TITLE_RE.search(norm_title):
        return "bdr"
    return "stock"


def extract_ticker_root(ticker: str) -> str:
    """
    Normalizes any B3 ticker or root into its 4-char uppercase root.
    Examples: 'PETR4.SA' -> 'PETR', 'HGLG11.SA' -> 'HGLG', 'dirr' -> 'DIRR'.
    """
    cleaned = (ticker or "").strip().upper()
    if cleaned.endswith(".SA"):
        cleaned = cleaned[:-3]
    # Strip trailing share-class digits (e.g. 3, 4, 11, 34) when length > 4
    m = re.match(r"^([A-Z][A-Z0-9]{3})\d{1,2}$", cleaned)
    if m:
        return m.group(1)
    return cleaned
