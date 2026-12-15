"""Turn Smart PDF Box Extractor reconstruction JSON into a LabelGuard label."""

from __future__ import annotations

import re

from labelguard.extraction.classify import classify_lines
from labelguard.extraction.pipeline import guess_product_name
from labelguard.extraction.tables import is_name_continuation
from labelguard.schemas import ExtractedLabel, Region

ARTWORK = {
    "PRODUCTION_ANNOTATION",
    "COLOUR_REFERENCE",
    "FOIL_LEGEND",
    "DIELINE",
    "ARTWORK_APPROVAL_HEADER",
    "APPROVAL_SIGNOFF_TABLE",
}
QTY = re.compile(r"(\d+(?:\.\d+)?)\s*([A-Za-zµμ%]+)?")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
NUTRITION_HEADING = re.compile(r"\bnutrition(?:al)?\s+(?:information|facts)\b", re.I)
SERVING_HEADER = re.compile(r"\bper\s+(?:serving|capsule|tablet|sachet)\b", re.I)
PER_100_HEADER = re.compile(r"\bper\s*100\b|\bper100\b|/\s*100\b", re.I)
GRID_STOP = re.compile(
    r"\b(ingredients?|manufactured|marketed|packed by|no sugar|not recommended|keep in a cool)\b",
    re.I,
)
DOSAGE_WORDS = {
    "capsule",
    "capsules",
    "tablet",
    "tablets",
    "sachet",
    "sachets",
    "softgel",
    "softgels",
    "gummy",
    "gummies",
}


def adapt_reconstruction(document: dict, product_name_hint: str = "") -> ExtractedLabel:
    regions: list[Region] = []
    artwork: list[str] = []
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        regions.extend(_block_regions(page, page_number))
        artwork.extend(_artwork(page))
        added = False
        for table in page.get("tables") or []:
            region = _nutrition_region(table, page_number)
            if region is not None:
                regions.append(region)
                added = True
        if not added:
            region = _nutrition_from_fragments(page, page_number)
            if region is not None:
                regions.append(region)
    product_name = _display_name(document) or guess_product_name(regions)
    if _looks_like_filename(product_name):
        product_name = ""
    label = ExtractedLabel(
        product_name=product_name,
        page_count=int(document.get("page_count") or len(document.get("pages") or [])),
        regions=regions,
        artwork_notes=_unique(artwork),
        source_name=str(document.get("source_file") or ""),
    )
    apply_product_name_hint(label, document, product_name_hint)
    return label


def nutrition_pairs(document: dict) -> list[dict]:
    pairs = []
    for page in document.get("pages") or []:
        for table in page.get("tables") or []:
            pairs.extend(_pairs(table))
    return pairs


def _block_regions(page: dict, page_number: int) -> list[Region]:
    regions: list[Region] = []
    for block in page.get("text_blocks") or []:
        if block.get("classification") in ARTWORK:
            continue
        text = str(block.get("normalized_text") or block.get("original_text") or "").strip()
        if not text:
            continue
        regions.extend(
            classify_lines(
                text.splitlines(),
                page=page_number,
                panel=str(block.get("panel_id") or f"page {page_number}"),
                source="pdf_reader",
                confidence=0.9,
            )
        )
    return regions


def _artwork(page: dict) -> list[str]:
    notes = []
    for block in page.get("text_blocks") or []:
        if block.get("classification") not in ARTWORK:
            continue
        text = " ".join(str(block.get("normalized_text") or "").split())
        if text:
            notes.append(text)
    return notes


def _nutrition_region(table: dict, page_number: int) -> Region | None:
    pairs = _pairs(table)
    if not pairs:
        return None
    lines = [str(table.get("heading_text") or "Nutritional information")]
    lines.extend(str(line) for line in table.get("caption") or [] if str(line).strip())
    for pair in pairs:
        unit = f" {pair['unit']}" if pair["unit"] else ""
        rda = f" | {pair['rda']}%" if pair["rda"] else ""
        lines.append(f"{pair['nutrient']} | {pair['amount']}{unit}{rda}")
    lines.extend(str(note) for note in table.get("notes") or [] if str(note).strip())
    return Region(
        content_type="nutrition",
        text="\n".join(lines),
        page=page_number,
        panel=str(table.get("panel_id") or f"page {page_number}"),
        source="pdf_reader",
        confidence=0.9,
        nutrition_rows=pairs,
    )


def _pairs(table: dict) -> list[dict]:
    columns = [str(column) for column in table.get("columns") or []]
    name_at = _column(columns, ("nutrient", "energy", "particular"))
    qty_at = _quantity_column(columns)
    rda_at = _column(columns, ("rda", "%"))
    if name_at is None:
        name_at = 0
    if qty_at is None:
        qty_at = 1 if len(columns) > 1 else None
    pairs = []
    pending = ""
    for row in table.get("rows") or []:
        cells = row.get("cells") or []
        nutrient = _cell(cells, name_at).strip(" ^")
        if len(nutrient) < 2 or not re.search(r"[A-Za-z]", nutrient):
            continue
        amount, unit = _serving_amount(cells, qty_at, _per_100_column(columns))
        if not amount:
            pending = f"{pending} {nutrient}".strip() if pending and is_name_continuation(nutrient) else nutrient
            continue
        if pending and is_name_continuation(nutrient):
            nutrient = f"{pending} {nutrient}".strip()
        pending = ""
        rda_text = _cell(cells, rda_at) if rda_at is not None else ""
        if not _rda(rda_text) and qty_at is not None and qty_at != rda_at:
            rda_text = _cell(cells, qty_at)
        pairs.append(
            {
                "nutrient": nutrient,
                "amount": amount,
                "unit": unit,
                "rda": _rda(rda_text),
            }
        )
    return pairs


def _quantity_column(columns: list[str]) -> int | None:
    """Prefer a per-serving amount when the table also has a per-100 g column.

    A serving heading still counts when the reader glued it to the RDA heading,
    as in "Per Capsule *% RDA Per Serving". A later "*% RDA Per Serving" column
    stays the RDA column because the percent marker comes first.
    """
    serving: list[int] = []
    other: list[int] = []
    per_100: list[int] = []
    for index, column in enumerate(columns):
        lowered = column.lower()
        if _serving_header(lowered):
            serving.append(index)
            continue
        if "rda" in lowered or "%" in lowered:
            continue
        if "per 100" in lowered or "per100" in lowered or "/100" in lowered:
            per_100.append(index)
        elif any(token in lowered for token in ("qty", "quantity", "amount")):
            other.append(index)
    if serving:
        return serving[0]
    if other:
        return other[0]
    if per_100:
        return per_100[0]
    return 1 if len(columns) > 1 else None


def _serving_header(lowered: str) -> bool:
    if any(token in lowered for token in ("capsule", "tablet", "sachet")):
        return True
    serving_at = lowered.find("serving")
    if serving_at < 0:
        return False
    markers = [pos for pos in (lowered.find("rda"), lowered.find("%")) if pos >= 0]
    return not markers or serving_at < min(markers)


def _per_100_column(columns: list[str]) -> int | None:
    for index, column in enumerate(columns):
        lowered = column.lower()
        if "per 100" in lowered or "per100" in lowered or "/100" in lowered:
            return index
    return None


def _serving_amount(cells: list, qty_at: int | None, per_100_at: int | None) -> tuple[str, str]:
    """Read the serving quantity, including a value that collided into the per-100 g cell."""
    serving = _measured(_cell(cells, qty_at) if qty_at is not None else "")
    if serving:
        return serving[0]
    if per_100_at is None or per_100_at == qty_at:
        return "", ""
    collided = _measured(_cell(cells, per_100_at))
    if len(collided) >= 2:
        return collided[-1]
    return "", ""


def _measured(text: str) -> list[tuple[str, str]]:
    found = []
    for match in QTY.finditer(text.replace(",", "")):
        unit = (match.group(2) or "").lower().replace("μ", "µ")
        if unit in {"%", "rda"}:
            continue
        if unit == "mcg":
            unit = "mcg"
        found.append((match.group(1), unit))
    return found


def _column(columns: list[str], needles: tuple[str, ...]) -> int | None:
    for index, column in enumerate(columns):
        lowered = column.lower()
        if any(needle in lowered for needle in needles):
            return index
    return None


def _cell(cells: list, index: int) -> str:
    if index >= len(cells):
        return ""
    cell = cells[index]
    if isinstance(cell, dict):
        return str(cell.get("text") or "").strip()
    return str(cell or "").strip()


def _qty(text: str) -> tuple[str, str]:
    match = QTY.search(text.replace(",", ""))
    if not match:
        return "", ""
    unit = (match.group(2) or "").lower().replace("μ", "µ")
    if unit == "mcg":
        unit = "mcg"
    return match.group(1), unit


def _rda(text: str) -> str:
    cleaned = text.replace(",", "").strip()
    if not cleaned or cleaned in {"-", "—", "*"}:
        return ""
    percent = re.search(r"(\d+(?:\.\d+)?)\s*%", cleaned)
    if percent:
        return percent.group(1)
    if "**" in cleaned:
        return ""
    if re.fullmatch(r"[\s*]*\d+(?:\.\d+)?[\s*]*", cleaned):
        match = NUMBER.search(cleaned)
        return match.group(0) if match else ""
    return ""


def apply_product_name_hint(label: ExtractedLabel, document: dict, hint: str) -> bool:
    """Use a caller-supplied name to choose the front face.

    The front is the face where that name is printed in the largest type.
    Returns whether a matching large line was found.
    """
    picked = _largest_hint_line(document, hint)
    if picked is None:
        return False
    page_number, text = picked
    label.product_name = text
    for region in label.regions:
        if region.page == page_number and region.text.strip().lower() == text.lower():
            region.panel = "front"
            region.content_type = "product_name"
            return True
    label.regions.insert(
        0,
        Region(
            content_type="product_name",
            text=text,
            page=page_number,
            panel="front",
            source="name_hint",
            confidence=0.95,
        ),
    )
    return True


def _largest_hint_line(document: dict, hint: str) -> tuple[int, str] | None:
    needle = " ".join(hint.lower().split())
    if not needle:
        return None
    found: list[tuple[float, int, str]] = []
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        for block in page.get("text_blocks") or []:
            if block.get("classification") in ARTWORK:
                continue
            text = " ".join(str(block.get("normalized_text") or "").split()).strip(" .")
            sizes = block.get("font_sizes") or []
            if not text or not sizes or not _line_matches_hint(text, needle):
                continue
            found.append((max(float(size) for size in sizes), page_number, text))
    if not found:
        return None
    found.sort(reverse=True)
    size, page_number, text = found[0]
    return page_number, _with_stacked_qualifier(document, page_number, text, size)


def _with_stacked_qualifier(document: dict, page_number: int, text: str, size: float) -> str:
    """Keep a short line printed directly above the hinted name, such as a form of the product."""
    chosen = None
    for page in document.get("pages") or []:
        if int(page.get("page_number") or 1) != page_number:
            continue
        for block in page.get("text_blocks") or []:
            if " ".join(str(block.get("normalized_text") or "").split()).strip(" .") == text:
                chosen = block
                break
    if chosen is None or not chosen.get("bbox") or size < 12:
        return text
    left, top, right, _bottom = [float(value) for value in chosen["bbox"]]
    qualifier = None
    for page in document.get("pages") or []:
        if int(page.get("page_number") or 1) != page_number:
            continue
        for block in page.get("text_blocks") or []:
            if block.get("classification") in ARTWORK or block is chosen:
                continue
            other = " ".join(str(block.get("normalized_text") or "").split()).strip(" .")
            sizes = block.get("font_sizes") or []
            box = block.get("bbox")
            if not other or not sizes or not box or len(other.split()) > 3:
                continue
            if re.search(r"\b(nutritional|ingredients|serving|net|batch|manufactured)\b", other, re.I):
                continue
            other_left, other_top, other_right, other_bottom = [float(value) for value in box]
            overlaps = min(right, other_right) - max(left, other_left) > 8
            stacked_above = 0 <= (top - other_bottom) <= 8
            overlapping = other_top < top and other_bottom > top - 2
            qualifier_size = max(float(item) for item in sizes)
            large_enough = qualifier_size >= 12 and qualifier_size >= size * 0.45
            stacked = stacked_above or overlapping
            if overlaps and stacked and large_enough:
                qualifier = other
    if not qualifier:
        return text
    return f"{qualifier} {text}"


def _line_matches_hint(text: str, needle: str) -> bool:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if cleaned == needle:
        return True
    words = cleaned.split()
    hint_words = needle.split()
    return needle in cleaned and len(words) <= len(hint_words) + 1


def _display_name(document: dict) -> str:
    """Use the large short lines on the pack, not a smaller claim or the file name."""
    boxes = _table_boxes(document)
    candidates = []
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        for block in page.get("text_blocks") or []:
            if block.get("classification") != "CONSUMER_LABEL":
                continue
            text = " ".join(str(block.get("normalized_text") or "").split())
            sizes = block.get("font_sizes") or []
            if not text or not sizes or not _title_line(text):
                continue
            if _inside_box(page_number, block.get("bbox"), boxes):
                continue
            candidates.append(
                (
                    page_number,
                    int(block.get("reading_order") or 0),
                    max(float(size) for size in sizes),
                    text,
                )
            )
    if not candidates:
        return ""
    largest = max(item[2] for item in candidates)
    chosen = [item for item in candidates if item[2] >= largest * 0.45]
    chosen.sort()
    names: list[str] = []
    for _page, _order, _size, text in chosen:
        if text.lower() not in {item.lower() for item in names}:
            names.append(text)
    return " ".join(names)


def _title_line(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    words = [word for word in text.split() if any(char.isalpha() for char in word)]
    if not 3 <= len(letters) <= 28 or not 1 <= len(words) <= 4:
        return False
    lowered = text.lower()
    if re.match(r"^\d", text.strip()):
        return False
    if re.search(r"\b(nutrients?|nutritional information|nutrition facts|not for medicinal use)\b", lowered):
        return False
    blocked = ("mrp", "lic", "net quantity", "batch", "supplement", "flavour", "flavor", "extract")
    if any(word in lowered for word in blocked):
        return False
    core = [word for word in words if word.lower().strip("()") not in DOSAGE_WORDS]
    if not core:
        return False
    core_letters = [char for word in core for char in word if char.isalpha()]
    if not core_letters:
        return False
    upper = sum(char.isupper() for char in core_letters) / len(core_letters)
    if upper >= 0.7:
        return True
    return all(word[:1].isupper() for word in core)


def _table_boxes(document: dict) -> list[tuple[int, list]]:
    boxes = []
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        for table in page.get("tables") or []:
            bbox = table.get("bbox")
            if bbox and len(bbox) == 4:
                boxes.append((page_number, [float(value) for value in bbox]))
    return boxes


def _inside_box(page_number: int, bbox, boxes: list[tuple[int, list]]) -> bool:
    if not bbox or len(bbox) != 4:
        return False
    cx = (float(bbox[0]) + float(bbox[2])) / 2
    cy = (float(bbox[1]) + float(bbox[3])) / 2
    for page, box in boxes:
        if page == page_number and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
            return True
    return False


def _nutrition_from_fragments(page: dict, page_number: int) -> Region | None:
    """Build a nutrition table when the reader left the facts as separate text boxes."""
    items = _fragments(page)
    if len(items) < 4:
        return None
    heading = next((item for item in items if NUTRITION_HEADING.search(item[0])), None)
    if heading is None:
        return None
    rows = _fragment_rows(items)
    header = next((row for row in rows if any(item is heading or item[0] == heading[0] for item in row["items"])), None)
    if header is None:
        return None
    headers = [
        item
        for item in sorted(header["items"], key=lambda item: item[1][0])
        if item is not heading and (SERVING_HEADER.search(item[0]) or PER_100_HEADER.search(item[0]))
    ]
    if not headers:
        return None
    columns = ["Nutrient", *[item[0] for item in headers]]
    data_rows = []
    previous_y = header["y"]
    for row in rows:
        if row["y"] <= header["y"] + 1:
            continue
        if row["y"] - previous_y > 16:
            break
        text = " ".join(item[0] for item in row["items"])
        if GRID_STOP.search(text):
            break
        cells = _grid_cells(row["items"], headers)
        if cells[0]:
            data_rows.append({"cells": [{"text": cell} for cell in cells]})
            previous_y = row["y"]
    if not data_rows:
        return None
    return _nutrition_region(
        {"heading_text": heading[0], "columns": columns, "rows": data_rows, "caption": [], "notes": []},
        page_number,
    )


def _fragments(page: dict) -> list[tuple[str, list[float]]]:
    items = []
    for block in page.get("text_blocks") or []:
        if block.get("classification") in ARTWORK:
            continue
        fragments = block.get("source_fragments") or []
        if fragments:
            for fragment in fragments:
                text = " ".join(str(fragment.get("text") or "").split())
                bbox = fragment.get("bbox")
                if text and bbox and len(bbox) == 4:
                    items.append((text, [float(value) for value in bbox]))
            continue
        text = " ".join(str(block.get("normalized_text") or block.get("original_text") or "").split())
        bbox = block.get("bbox")
        if text and bbox and len(bbox) == 4:
            items.append((text, [float(value) for value in bbox]))
    return items


def _fragment_rows(items: list[tuple[str, list[float]]]) -> list[dict]:
    ordered = sorted(items, key=lambda item: ((item[1][1] + item[1][3]) / 2, item[1][0]))
    rows: list[dict] = []
    for item in ordered:
        center = (item[1][1] + item[1][3]) / 2
        if rows and abs(center - rows[-1]["y"]) <= 3.5:
            rows[-1]["items"].append(item)
        else:
            rows.append({"y": center, "items": [item]})
    return rows


def _grid_cells(items: list[tuple[str, list[float]]], headers: list[tuple[str, list[float]]]) -> list[str]:
    ordered = sorted(items, key=lambda item: item[1][0])
    name = ""
    amounts = [""] * len(headers)
    header_x = [((box[0] + box[2]) / 2) for _text, box in headers]
    left_edge = min(box[0] for _text, box in headers)
    for text, box in ordered:
        center = (box[0] + box[2]) / 2
        if center < left_edge - 2 or not QTY.search(text):
            if re.search(r"[A-Za-z]", text) and not NUTRITION_HEADING.search(text):
                if not name:
                    name = text
                elif is_name_continuation(text):
                    name = f"{name} {text}"
            continue
        nearest = min(range(len(header_x)), key=lambda index: abs(header_x[index] - center))
        amounts[nearest] = text
    return [name, *amounts]


def _looks_like_filename(name: str) -> bool:
    return bool(re.search(r"\d{1,2}-\d{1,2}-\d{4}|_", name))


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique
