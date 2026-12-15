"""Rows for the Extraction Summary sheet. This records what was read, not compliance."""

from __future__ import annotations

import re

from labelguard.schemas import ExtractedLabel

FOUND = "extracted, no difference"
MISSING = "not found on the label"

_NAMED_FIELDS = (
    "Product name",
    "Brand",
    "Manufacturer name",
    "Manufacturer address",
    "Marketed by",
    "Ingredients",
    "Serving size",
    "Vegetarian or non-vegetarian mark",
    "FSSAI licence number",
    "Batch",
    "Lot number",
    "MRP",
    "Net quantity",
    "Allergen statement",
    "Sweetener warning",
    "Overage statement",
    "Nutrition footnote",
)


def extraction_rows(label: ExtractedLabel | None, product_name: str = "") -> list[tuple[str, str, str, str]]:
    if label is None:
        rows = [("Product name", product_name, "", FOUND if product_name else MISSING)]
        rows.extend((field, "", "", MISSING) for field in _NAMED_FIELDS if field != "Product name")
        return rows
    text = label.consumer_text
    values = {
        "Product name": label.product_name,
        "Brand": _brand(text),
        "Manufacturer name": _grab(text, r"Manufactured\s+By:\s*([^,\n|]+)"),
        "Manufacturer address": _panel_text(label, "address") or _manufacturer_address(text),
        "Marketed by": _panel_text(label, "marketed") or _grab(text, r"Marketed\s+By:\s*(.+?)(?:\||Address:|Lic\.|$)"),
        "Ingredients": _ingredients(label, text),
        "Serving size": _grab(text, r"Serving size:\s*([^\n]+)"),
        "Vegetarian or non-vegetarian mark": label.text_for("veg_mark"),
        "FSSAI licence number": _licences(label, text),
        "Batch": _coded_value(label, text, "batch", r"\bBatch(?:\s+No\.?)?\s*[:.]?\s*([A-Z0-9][A-Z0-9/-]{2,})"),
        "Lot number": _coded_value(label, text, "batch", r"\bLot(?:\s+No\.?)?\s*[:.]?\s*([A-Z0-9][A-Z0-9/-]{2,})"),
        "MRP": _coded_value(label, text, "mrp", r"\bMRP\s*[`₹Rs.]*\s*([0-9][0-9.,]*)"),
        "Net quantity": normalize_net_quantity(
            label.text_for("net_quantity") or _grab(text, r"Net\s+Quantity\s*[:.]?\s*([^\n]+)")
        ),
        "Allergen statement": label.text_for("allergen") or _grab(text, r"Allergen\s*:?\s*(.+?)(?:\||$)"),
        "Sweetener warning": _sweetener(text),
        "Overage statement": _sentence_with(text, r"overages?"),
        "Nutrition footnote": _panel_text(label, "footnote") or _sentence_with(text, r"%\s*RDA|RDA not established|\*\*"),
    }
    rows = [_row(label, field, values[field]) for field in _NAMED_FIELDS]
    rows.extend(_additive_rows(label, text))
    rows.extend(_nutrition_rows(label))
    rows.extend(_claim_rows(label, text))
    if label.structured_summary:
        from labelguard.extraction.structure import structured_rows

        rows.extend(structured_rows(label.structured_summary))
    else:
        rows.extend(_other_regions(label, values))
    if label.classified:
        from labelguard.extraction.structured_classify import classified_rows

        rows.extend(classified_rows(label.classified))
    return rows


def _row(label: ExtractedLabel, field: str, value: str) -> tuple[str, str, str, str]:
    cleaned = re.sub(r"\s+", " ", value or "").strip(" |")
    if not cleaned:
        return field, "", "", MISSING
    return field, cleaned, _page(label, cleaned), FOUND


def _page(label: ExtractedLabel, value: str) -> str:
    needle = value[:48].lower()
    for region in label.consumer_regions:
        if needle and needle in re.sub(r"\s+", " ", region.text).lower():
            return str(region.page)
    return ""


def _panel_text(label: ExtractedLabel, panel: str) -> str:
    parts = [
        " ".join(region.text.split())
        for region in label.consumer_regions
        if region.panel == panel and region.text.strip()
    ]
    return " ".join(part for part in parts if part)


def _manufacturer_address(text: str) -> str:
    labeled = _grab(text, r"Manufactured\s+By:.*?Address:\s*(.+?)(?:\||Lic\.|FSSAI|$)")
    if labeled:
        return labeled
    match = re.search(
        r"Manufactured\s+By:\s*[^,\n|]{2,80},\s*(.+?)(?:\||\bLic\.|\bFSSAI|$)",
        text,
        re.I | re.S,
    )
    if match is None:
        return ""
    candidate = re.sub(r"\s+", " ", match.group(1)).strip(" ,.|")
    has_place = re.search(
        r"\b(road|plot|area|phase|district|dist\.|street|floor|industrial|nagar)\b",
        candidate,
        re.I,
    )
    has_number = re.search(r"\d{3,}", candidate)
    if has_place and has_number:
        return candidate
    return ""


def normalize_net_quantity(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    cleaned = re.sub(
        r"^(?:net\s+(?:quantity|qty|wt\.?|weight|content)\s*[:.]?\s*)",
        "",
        cleaned,
        flags=re.I,
    ).strip()
    match = re.search(
        r"(\d+)\s+units?\s*\(?\s*(tablet|capsule|sachet|gummy|piece)s?\s*\)?",
        cleaned,
        re.I,
    )
    if match is None:
        return cleaned
    count = match.group(1)
    unit = match.group(2).lower()
    if not unit.endswith("s"):
        unit += "s"
    return f"{count} {unit}"


def _grab(text: str, pattern: str) -> str:
    match = re.search(pattern, text, re.I | re.S)
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(1)).strip(" .|")


def _brand(text: str) -> str:
    marketed = _grab(text, r"Marketed\s+By:\s*([^,\n|]+)")
    return re.split(r"\s+Address\b", marketed, maxsplit=1)[0].strip()


_INGREDIENT_STOP = re.compile(
    r"\b(?:not for medicinal|nutritional information|nutrition information|nutrition facts|"
    r"manufactured by|marketed by|packed by|duration of us\w*|warning\s*:|caution\s*:|"
    r"allergen|net\s+(?:quantity|qty|wt\.?|weight)|batch\s*no|mfg\.?\s*date|keep in a cool)\b",
    re.I,
)


def _clip_ingredients(text: str) -> str:
    """Keep the ingredient list and drop the panels that follow it in the same block."""
    body = text.strip()
    labeled = re.search(r"Ingredients\s*:\s*(.+)", body, re.I | re.S)
    if labeled:
        body = labeled.group(1)
    stop = _INGREDIENT_STOP.search(body)
    if stop:
        body = body[: stop.start()]
    return re.sub(r"\s+", " ", body).strip(" ,.;|")


def _ingredients(label: ExtractedLabel, text: str) -> str:
    listed = label.text_for("ingredients")
    if listed:
        return _clip_ingredients(listed)
    grabbed = _grab(text, r"Ingredients\s*:\s*(.+)")
    return _clip_ingredients(grabbed) if grabbed else ""


def _licences(label: ExtractedLabel, text: str) -> str:
    found = re.findall(r"(?<!\d)(\d{14})(?!\d)", f"{label.text_for('licence')}\n{text}")
    unique = []
    for number in found:
        if number not in unique:
            unique.append(number)
    return ", ".join(unique)


def _coded_value(label: ExtractedLabel, text: str, content_type: str, pattern: str) -> str:
    region_text = label.text_for(content_type)
    match = re.search(pattern, region_text or text, re.I)
    if not match:
        return ""
    value = match.group(1).strip(" .")
    if value.lower() in {"no", "number", "date", "mfg", "check", "incl"}:
        return ""
    return value


def _sweetener(text: str) -> str:
    return _sentence_with(text, r"sucralose|acesulfame|admixture of|non-caloric sweetener")


def _sentence_with(text: str, pattern: str) -> str:
    sentences = re.split(r"(?<=[.])\s+", re.sub(r"\s+", " ", text))
    kept = [sentence.strip() for sentence in sentences if re.search(pattern, sentence, re.I)]
    return " ".join(kept[:3])


def _additive_rows(label: ExtractedLabel, text: str) -> list[tuple[str, str, str, str]]:
    rows = []
    pattern = re.compile(
        r"([A-Za-z][A-Za-z /-]{2,40}?)\s*[\[(]\s*"
        r"(INS\s*\d{3,4}(?:\s*\([^)]+\))?(?:\s*(?:&|,)\s*(?:INS\s*)?\d{3,4}(?:\s*\([^)]+\))?)*)"
        r"\s*[\])]",
        re.I,
    )
    for match in pattern.finditer(text):
        function = " ".join(re.sub(r"\s+", " ", match.group(1)).strip(" ,").split()[-4:])
        codes = re.sub(r"\s+", " ", match.group(2)).strip()
        rows.append(_row(label, f"Additive {codes}", f"{function}: {codes}"))
    return rows


def _nutrition_rows(label: ExtractedLabel) -> list[tuple[str, str, str, str]]:
    rows = []
    seen = set()
    for region in label.consumer_regions:
        for item in region.nutrition_rows:
            nutrient = str(item.get("nutrient") or "").strip()
            if not nutrient or nutrient.lower() in seen:
                continue
            seen.add(nutrient.lower())
            amount = str(item.get("amount") or "").strip()
            unit = str(item.get("unit") or "").strip()
            rda = str(item.get("rda") or "").strip()
            value = " ".join(part for part in (amount, unit) if part)
            columns = item.get("rda_columns") or []
            if columns:
                value = ", ".join(part for part in (value, _rda_columns(columns)) if part)
            elif rda:
                value = f"{value}, {rda}% RDA".strip(", ")
            rows.append(("Nutrition", f"{nutrient}: {value}".strip(), str(region.page), FOUND if value else MISSING))
    return rows


def _rda_columns(columns: list[dict]) -> str:
    parts = []
    for column in columns:
        name = " ".join(str(column.get("column") or "").split())
        raw = " ".join(str(column.get("value") or "").split())
        if not name or not raw:
            continue
        if raw == "**":
            parts.append(f"{name} **")
        else:
            shown = raw if raw.endswith("%") else f"{raw}%"
            parts.append(f"{name} {shown} RDA")
    return ", ".join(parts)


def _claim_rows(label: ExtractedLabel, text: str) -> list[tuple[str, str, str, str]]:
    rows = []
    for region in label.consumer_regions:
        if region.content_type == "claims" and region.text.strip():
            rows.append(_row(label, "Claim", region.text))
    for sentence in re.split(r"(?<=[.])\s+", re.sub(r"\s+", " ", text)):
        if re.search(r"100%\s*daily|supports\s+\w+|high absorption|healthy skin|stronger immunity", sentence, re.I):
            rows.append(_row(label, "Claim", sentence))
    return _unique(rows)


def _other_regions(label: ExtractedLabel, named: dict[str, str]) -> list[tuple[str, str, str, str]]:
    used = {re.sub(r"\s+", " ", value).strip().lower() for value in named.values() if value}
    rows = []
    for region in label.consumer_regions:
        cleaned = re.sub(r"\s+", " ", region.text).strip()
        if not cleaned or cleaned.lower() in used or region.content_type in {"nutrition", "veg_mark"}:
            continue
        if any(cleaned.lower() in item or item in cleaned.lower() for item in used if len(item) > 24):
            continue
        title = region.content_type.replace("_", " ").title()
        rows.append((f"Extracted {title}", cleaned, str(region.page), FOUND))
    return rows


def _unique(rows: list[tuple[str, str, str, str]]) -> list[tuple[str, str, str, str]]:
    seen = set()
    kept = []
    for row in rows:
        key = (row[0], row[1])
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept
