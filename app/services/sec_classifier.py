"""
Pure classification for SEC EDGAR filings (8-K item codes, 10-Q/10-K, 13D/13G, 4, 6-K).
"""
from typing import Dict, List, Optional, Tuple

# Human-readable labels for SEC Form 8-K item numbers
ITEM_8K_LABELS: Dict[str, str] = {
    "1.01": "Material Agreement",
    "1.02": "Agreement Termination",
    "1.03": "Bankruptcy",
    "1.05": "Cybersecurity Incident",
    "2.01": "M&A / Acquisition",
    "2.02": "Earnings Results",
    "2.03": "Financial Obligation",
    "2.04": "Triggering Event",
    "2.05": "Restructuring",
    "2.06": "Impairment",
    "3.01": "Delisting Notice",
    "3.02": "Unregistered Equity Sale",
    "3.03": "Shareholder Rights Mod",
    "4.01": "Auditor Change",
    "4.02": "Accounting Restatement",
    "5.01": "Change of Control",
    "5.02": "Exec / Director Change",
    "5.03": "Bylaws Amendment",
    "5.07": "Shareholder Vote",
    "7.01": "Reg FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Exhibits",
}

MATERIAL_8K_ITEMS = {
    "1.01", "1.02", "1.03", "1.05",
    "2.01", "2.02", "2.04", "2.05", "2.06",
    "3.01", "4.01", "4.02", "5.01", "5.02",
}

_MATERIAL_FORMS = {
    "6-K", "SC 13D", "SC 13D/A", "SC TO-T", "SC TO-I", "SC 14D9",
    "S-3", "S-3ASR", "424B5", "424B4", "424B2", "F-3",
}

_ROUTINE_FORMS = {
    "10-Q", "10-Q/A", "10-K", "10-K/A", "20-F", "40-F",
    "DEF 14A", "DEFA14A", "PRE 14A", "SC 13G", "SC 13G/A",
    "S-8", "11-K", "3", "4", "4/A", "5", "144", "SD",
}


def format_8k_items(items_str: Optional[str]) -> str:
    """Formats comma-separated 8-K item codes into a compact label (e.g. '2.02 Earnings Results')."""
    if not items_str:
        return ""
    codes = [c.strip() for c in items_str.split(",") if c.strip()]
    # Prefer informative items over boilerplate 9.01
    primary = [c for c in codes if c != "9.01"] or codes
    labels: List[str] = []
    for code in primary[:2]:
        lbl = ITEM_8K_LABELS.get(code)
        labels.append(f"{code} {lbl}" if lbl else code)
    return " · ".join(labels)


def classify_sec_filing(
    form_type: str,
    items: Optional[str] = None,
    description: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Classifies an SEC filing into `(category, readable_news_type)`.

    Categories match the B3 News Feed taxonomy:
      'material' | 'proventos' | 'routine' | 'other'
    """
    form = (form_type or "").strip().upper()
    desc_upper = (description or "").upper()
    item_codes = {c.strip() for c in (items or "").split(",") if c.strip()}

    if form in ("8-K", "8-K/A"):
        label = format_8k_items(items)
        news_type = f"{form} ({label})" if label else form
        if "DIVIDEND" in desc_upper and "8.01" in item_codes:
            return "proventos", news_type
        if item_codes & MATERIAL_8K_ITEMS:
            return "material", news_type
        if item_codes and item_codes <= {"7.01", "8.01", "9.01"}:
            return "routine", news_type
        return "material", news_type

    if form in _MATERIAL_FORMS or form.startswith("424B"):
        return "material", form

    if form in ("4", "4/A"):
        return "routine", "Form 4 (Insider)"

    if form in _ROUTINE_FORMS:
        return "routine", form

    return "other", form or "SEC Filing"
