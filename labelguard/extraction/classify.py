"""Classify label lines and separate printer artwork notes from declarations."""

from __future__ import annotations

import re

from labelguard.extraction.tables import parse_nutrition_rows
from labelguard.schemas import Region

ARTWORK_PATTERNS = [
    re.compile(pattern, re.I)
    for pattern in (
        r"\bartwork approval\b",
        r"\bpantone\b",
        r"\bfoiling\b",
        r"\bvarnish\b",
        r"\bsubstrate\b",
        r"\bdieline\b",
        r"\bcutter\b",
        r"\brev(?:ision)?\s*no\b",
        r"\bcolou?rs?\s+reference\b",
        r"\bcmyk\b",
        r"\bfor printer\b",
        r"\bbleed\b",
        r"\bapproval signature\b",
        r"\bsilver foiling\b",
    )
]
PANTONE_CODE_LINE = re.compile(r"^(?:\d{3,4}\s*C\s*)+$", re.I)
DIMENSION_LINE = re.compile(r"^\d+(?:\.\d+)?\s*mm(?:\s*[x×]\s*\d+(?:\.\d+)?\s*mm)?$", re.I)
CONSUMER_HINT = re.compile(
    r"\b(ingredients?|nutritional information|nutrition information|manufactured by|"
    r"marketed by|fssai|lic\.?\s*no|net qty|net quantity|mrp|best before|allergen)\b",
    re.I,
)
PRODUCT_NAME_LINE = re.compile(r"^product name\s*[:\-]\s*(.+)$", re.I)

HEADINGS: list[tuple[str, re.Pattern[str]]] = [
    ("ingredients", re.compile(r"^ingredients?\b", re.I)),
    ("nutrition", re.compile(r"^(nutritional information|nutrition information|nutrition facts)\b", re.I)),
    ("usage", re.compile(r"^(recommended usage|directions for use|dosage|how to use|serving suggestion)\b", re.I)),
    ("warning", re.compile(r"^(warning|caution|not for medicinal use|storage)\b", re.I)),
    ("allergen", re.compile(r"^(allergen warning|allergen information|allergy information)\b", re.I)),
    ("manufacturer", re.compile(r"^(manufactured by|manufactured for|marketed by|packed by|imported by)\b", re.I)),
    ("consumer_care", re.compile(r"^(consumer care|customer care|for feedback|for complaints|contact us)\b", re.I)),
    ("net_quantity", re.compile(r"^(net (?:qty|quantity|wt|weight|content)|net content)\b", re.I)),
    ("mrp", re.compile(r"^(m\.?\s*r\.?\s*p\.?|maximum retail price)\b", re.I)),
    ("batch", re.compile(r"^(batch(?:\s*no\.?)?|lot\s*(?:no\.?|number))\b", re.I)),
    ("dates", re.compile(r"^(mfg\.?|pkd\.?|exp\.?|expiry|best before|use by|date of manufacture)\b", re.I)),
    ("licence", re.compile(r"^(fssai|lic\.?\s*no\.?)\b", re.I)),
    ("veg_mark", re.compile(r"^(vegetarian|non[-\s]?vegetarian)\b", re.I)),
]


def is_artwork_line(line: str) -> bool:
    text = line.strip()
    if not text:
        return False
    if CONSUMER_HINT.search(text) or PRODUCT_NAME_LINE.match(text):
        return False
    if DIMENSION_LINE.match(text) or PANTONE_CODE_LINE.match(text) or _dimension_code(text):
        return True
    return any(pattern.search(text) for pattern in ARTWORK_PATTERNS)


def _dimension_code(text: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", text.lower())
    if re.fullmatch(r"\d+(?:\.\d+)?mm", compact):
        return True
    if re.fullmatch(r"(?:\d{2,4}c)+", compact):
        return True
    words = re.findall(r"[A-Za-z]{4,}", text)
    if words:
        return False
    return bool(re.search(r"\d", text) and re.search(r"mm|\d\s*c", text, re.I))


def partition_artwork_lines(lines: list[str]) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    artwork: list[str] = []
    for line in lines:
        if is_artwork_line(line):
            artwork.append(line.strip())
        elif line.strip():
            kept.append(line.strip())
    return kept, artwork


def heading_type(line: str) -> str | None:
    text = line.strip()
    if PRODUCT_NAME_LINE.match(text):
        return "product_name"
    for content_type, pattern in HEADINGS:
        if pattern.search(text):
            return content_type
    return None


def classify_lines(
    lines: list[str],
    *,
    page: int,
    panel: str,
    source: str,
    allow_product_name: bool = False,
    confidence: float = 1.0,
) -> list[Region]:
    regions: list[Region] = []
    current = "product_name" if allow_product_name else "general"
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        text = "\n".join(line for line in buffer if line.strip()).strip()
        buffer = []
        if not text:
            return
        content_type = current
        letters = sum(character.isalpha() for character in text)
        if content_type == "product_name" and letters < 4:
            content_type = "general"
        rows = parse_nutrition_rows(text.splitlines()) if content_type == "nutrition" else []
        regions.append(
            Region(
                content_type=content_type,
                text=text,
                page=page,
                panel=panel,
                source=source,
                confidence=confidence,
                nutrition_rows=rows,
            )
        )

    for line in lines:
        detected = heading_type(line)
        if detected and detected != current:
            flush()
            current = detected
        elif detected is None and current == "product_name" and len(buffer) >= 4:
            flush()
            current = "general"
        buffer.append(line)
    flush()
    return regions
