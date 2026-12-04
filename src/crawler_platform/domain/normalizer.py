"""Entity normalization for luxury watch titles, references, prices, and bilingual metadata."""

import hashlib
import html
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from crawler_platform.domain.schemas import NormalizedWatch, RawWatchItem

# Canonical luxury watch brand dictionary (English -> Chinese)
BRAND_DICT: dict[str, str] = {
    "Audemars Piguet": "爱彼",
    "A. Lange & Sohne": "朗格",
    "Blancpain": "宝珀",
    "Breguet": "宝玑",
    "Breitling": "百年灵",
    "Bulgari": "宝格丽",
    "Cartier": "卡地亚",
    "Chopard": "萧邦",
    "F.P. Journe": "尊纳",
    "Girard-Perregaux": "芝柏",
    "Glashutte Original": "格拉苏蒂原创",
    "Grand Seiko": "冠蓝狮",
    "H. Moser & Cie": "亨利慕时",
    "Heuer": "豪雅",
    "Hublot": "宇舶",
    "IWC": "万国",
    "Jaeger-LeCoultre": "积家",
    "Longines": "浪琴",
    "MB&F": "MB&F",
    "Omega": "欧米茄",
    "Panerai": "沛纳海",
    "Patek Philippe": "百达翡丽",
    "Piaget": "伯爵",
    "Richard Mille": "理查米尔",
    "Rolex": "劳力士",
    "Seiko": "精工",
    "TAG Heuer": "泰格豪雅",
    "Tudor": "帝舵",
    "Ulysse Nardin": "雅典表",
    "Universal Geneve": "宇宙",
    "Vacheron Constantin": "江诗丹顿",
    "Zenith": "真力时",
}

BRAND_ALIASES: dict[str, str] = {
    "h moser cie": "H. Moser & Cie",
    "h.moser & cie.": "H. Moser & Cie",
    "h. moser & cie.": "H. Moser & Cie",
    "jaeger lecoultre": "Jaeger-LeCoultre",
    "jlc": "Jaeger-LeCoultre",
    "mbf": "MB&F",
    "mb&f": "MB&F",
    "tag heuer": "TAG Heuer",
    "ap": "Audemars Piguet",
    "patek": "Patek Philippe",
    "a. lange & söhne": "A. Lange & Sohne",
    "universal genève": "Universal Geneve",
    "f.p.journe": "F.P. Journe",
    "fp journe": "F.P. Journe",
}

SERIES_KEYWORDS: tuple[str, ...] = (
    "Royal Oak Offshore",
    "Royal Oak",
    "Code 11.59",
    "GMT-Master II",
    "GMT-Master",
    "Submariner Date",
    "Submariner No Date",
    "Submariner",
    "Cosmograph Daytona",
    "Daytona",
    "Day-Date",
    "Datejust",
    "Sea-Dweller",
    "Deepsea",
    "Sky-Dweller",
    "Yacht-Master",
    "Explorer II",
    "Explorer",
    "Oyster Perpetual",
    "Air-King",
    "Milgauss",
    "Speedmaster",
    "Seamaster",
    "Constellation",
    "De Ville",
    "Santos de Cartier",
    "Santos",
    "Tank",
    "Panthere",
    "Ballon Bleu",
    "Nautilus",
    "Aquanaut",
    "Calatrava",
    "Black Bay",
    "Pelagos",
    "Overseas",
    "Historiques 222",
    "Luminor",
    "Radiomir",
    "Reverso",
    "Fifty Fathoms",
    "Chronomaster",
    "Navitimer",
    "Monaco",
    "Carrera",
)

# Common luxury watch reference patterns
_REF_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Explicit "Ref. 16710" / "Reference 116500LN"
    re.compile(r"\b(?:Ref\.?|Reference)\s*[:#]?\s*([A-Z0-9][A-Z0-9.\-/]{2,20})\b", re.IGNORECASE),
    # Omega dot-separated refs: 310.30.42.50.01.001 or 210.30.42.20.03.001
    re.compile(r"\b(\d{3}\.\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{3})\b"),
    # AP refs: 15500ST.OO.1220ST.01 or 26331ST
    re.compile(r"\b(\d{5}[A-Z]{2}(?:\.[A-Z0-9]{2,6}){0,3})\b"),
    # Cartier / Tudor / modern alphanumeric refs: WSSA0039, M79030N-0001, PAM01312
    re.compile(r"\b((?:WSSA|WSTA|CRW|PAM|IW|SBG[A-Z]|M\d{5})[A-Z0-9\-]{2,14})\b"),
    # Rolex 5-6 digit refs with optional letter suffix: 126710BLRO, 116500LN, 16610LV, 124270
    re.compile(r"\b(1[0-9]{4,5}[A-Z]{0,5}|2[0-9]{5}[A-Z]{0,4}|[5-9][0-9]{3,4}[A-Z]{0,3})\b"),
)

_YEAR_PATTERN = re.compile(r"\b(19[4-9]\d|20[0-2]\d)\b")
_CASE_SIZE_PATTERN = re.compile(r"\b([2-5]\d)\s?mm\b", re.IGNORECASE)
_PRICE_CLEAN_PATTERN = re.compile(r"[^0-9.\-]")


def compute_payload_hash(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash of a raw JSON payload."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_price(raw_price: str | int | float | Decimal | None) -> Decimal | None:
    """Parse dealer price strings (e.g. '$14,950.00', '14950') into Decimal."""
    if raw_price is None:
        return None
    if isinstance(raw_price, Decimal):
        return raw_price.quantize(Decimal("0.01")) if raw_price > 0 else None
    if isinstance(raw_price, (int, float)):
        val = Decimal(str(raw_price))
        return val.quantize(Decimal("0.01")) if val > 0 else None

    text = raw_price.strip()
    if not text or any(word in text.lower() for word in ("inquire", "sold", "por", "n/a")):
        return None

    cleaned = _PRICE_CLEAN_PATTERN.sub("", text)
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    return val.quantize(Decimal("0.01")) if val > 0 else None


def normalize_brand(title: str, raw_brand: str | None = None) -> tuple[str, str | None]:
    """Extract canonical English brand name and Chinese mapping."""
    candidates = [raw_brand or "", title]
    for text in candidates:
        lowered = text.lower().strip()
        if not lowered:
            continue
        # Longest brand names first to prevent partial matches (e.g. Grand Seiko vs Seiko)
        for canonical in sorted(BRAND_DICT.keys(), key=len, reverse=True):
            if canonical.lower() in lowered:
                return canonical, BRAND_DICT[canonical]
        for alias, canonical in BRAND_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", lowered):
                return canonical, BRAND_DICT.get(canonical)

    fallback = (raw_brand or "Unknown").strip() or "Unknown"
    return fallback, BRAND_DICT.get(fallback)


def extract_series(title: str) -> str | None:
    """Identify watch model series from title."""
    lowered = title.lower()
    for series in SERIES_KEYWORDS:
        if series.lower() in lowered:
            return series
    return None


def extract_reference(title: str, description: str | None = None) -> str | None:
    """Extract manufacturer reference number (Ref.) from title or description."""
    for text in (title, description or ""):
        if not text:
            continue
        for pattern in _REF_PATTERNS:
            match = pattern.search(text)
            if match:
                ref = match.group(1).strip().rstrip(".,;:")
                # Avoid mistaking a standalone 4-digit year (e.g., 2024) for a reference
                if re.fullmatch(r"(19\d{2}|20\d{2})", ref):
                    continue
                return ref.upper()
    return None


def extract_year(title: str) -> int | None:
    """Extract latest valid production year from title."""
    matches = _YEAR_PATTERN.findall(title)
    if not matches:
        return None
    return max(int(y) for y in matches)


def extract_case_size_mm(title: str, description: str | None = None) -> int | None:
    """Extract case diameter in millimeters (25mm - 55mm)."""
    for text in (title, description or ""):
        if not text:
            continue
        match = _CASE_SIZE_PATTERN.search(text)
        if match:
            size = int(match.group(1))
            if 25 <= size <= 55:
                return size
    return None


def extract_condition_and_accessories(
    title: str, description: str | None = None
) -> tuple[str | None, bool | None]:
    """Infer condition label and whether box/papers (full set) are included."""
    combined = f"{title} {description or ''}".lower()

    condition: str | None = None
    if any(k in combined for k in ("unworn", "brand new", "nos", "new old stock")):
        condition = "unworn"
    elif "mint" in combined:
        condition = "mint"
    elif "excellent" in combined:
        condition = "excellent"
    elif "vintage" in combined:
        condition = "vintage"
    elif "pre-owned" in combined or "used" in combined:
        condition = "pre_owned"

    has_box_papers: bool | None = None
    if any(
        k in combined
        for k in ("box and papers", "box & papers", "full set", "complete set", "– complete")
    ):
        has_box_papers = True
    elif any(k in combined for k in ("watch only", "no box", "no papers")):
        has_box_papers = False

    return condition, has_box_papers


def normalize_watch_item(item: RawWatchItem) -> NormalizedWatch:
    """Convert a validated RawWatchItem into a canonical NormalizedWatch."""
    clean_title = html.unescape(item.title).strip()
    clean_desc = html.unescape(item.description).strip() if item.description else None

    brand, brand_zh = normalize_brand(clean_title, item.raw_brand)
    series = extract_series(clean_title)
    reference_no = extract_reference(clean_title, clean_desc)
    year = extract_year(clean_title)
    case_size_mm = extract_case_size_mm(clean_title, clean_desc)
    condition, has_box_papers = extract_condition_and_accessories(clean_title, clean_desc)
    price_amount = parse_price(item.raw_price)

    primary_image = item.primary_image_url or (item.image_urls[0] if item.image_urls else None)
    payload_for_hash = item.raw_payload or item.model_dump(mode="json")

    return NormalizedWatch(
        source=item.source,
        external_id=item.external_id,
        product_url=item.product_url,
        title=clean_title,
        brand=brand,
        brand_zh=brand_zh,
        series=series,
        reference_no=reference_no,
        case_size_mm=case_size_mm,
        production_year=year,
        condition=condition,
        has_box_papers=has_box_papers,
        price_amount=price_amount,
        currency=item.currency,
        status=item.status,
        primary_image_url=primary_image,
        image_urls=item.image_urls,
        payload_hash=compute_payload_hash(payload_for_hash),
        source_modified_at=item.source_modified_at,
    )
