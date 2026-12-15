"""Pick a source for each field instead of keeping one reader's whole text.

The box reader keeps the structure and the amounts it already read. A vision
read of the nutrition table assigns percent-RDA values to separate columns.
Tesseract word positions cut an address away from nutrition text in another column.
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from labelguard.schemas import Block, ExtractedLabel, Region

_PLACE = re.compile(
    r"\b(plot|road|area|phase|street|floor|industrial|nagar|district|dist\.)\b",
    re.I,
)
_NUTRIENT_NOISE = re.compile(r"\b(kcal|kj|mg|mcg|carbohydrate|sodium|protein)\b|\d+\s*%", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def apply_field_sources(
    label: ExtractedLabel,
    document: dict | None,
    words: list[Block],
    vision_tables: list[dict] | None = None,
) -> None:
    """Fill address and separate RDA columns from the source that reads them best."""
    label.regions.extend(address_regions(words, document))
    _mark_footnote(label)
    chosen = _vision_rda(document or {}, vision_tables or [])
    if not chosen:
        chosen = _word_rda(document or {}, words)
    _write_rda_columns(label, chosen)


def address_regions(words: list[Block], document: dict | None = None) -> list[Region]:
    """Keep manufacturer lines that sit in the same column, away from the nutrition table."""
    regions: list[Region] = []
    pages: dict[int, list[Block]] = {}
    for word in words:
        if word.text.strip():
            pages.setdefault(word.page, []).append(word)
    for page, page_words in pages.items():
        column = _manufacturer_column(page_words)
        if not column:
            continue
        text = _box_column_text(document, page, column) or " ".join(
            line
            for _y, line, _x in column
            if not re.fullmatch(r"\d+(?:\.\d+)?\s*mm", line.replace(" ", ""), flags=re.I)
        )
        address = _between(text, r"Manufactured\s+by:", r"Marketed\s+by|FSSAI|Lic\.", drop_name=True)
        marketed = _between(text, r"Marketed\s+by:", r"Made\s+in\s+India|Lic\.|Contact\s+us|FSSAI|fssai")
        if address and _PLACE.search(address) and not _NUTRIENT_NOISE.search(address):
            regions.append(
                Region(
                    content_type="manufacturer",
                    text=address,
                    page=page,
                    panel="address",
                    source="tesseract",
                    confidence=0.8,
                )
            )
        if marketed and not _NUTRIENT_NOISE.search(marketed):
            regions.append(
                Region(
                    content_type="manufacturer",
                    text=marketed,
                    page=page,
                    panel="marketed",
                    source="tesseract",
                    confidence=0.8,
                )
            )
    return regions


def nutrition_table_image(image_path: Path, bbox: list[float], page_size: tuple[float, float]) -> str:
    """Crop the nutrition table so the vision model sees its columns and nothing else."""
    from labelguard.extraction.vision import image_base64

    image = Image.open(image_path)
    width, height = page_size
    scale_x = image.width / max(width, 1)
    scale_y = image.height / max(height, 1)
    pad = 8
    left = max(0, int((bbox[0] - pad) * scale_x))
    top = max(0, int((bbox[1] - pad) * scale_y))
    right = min(image.width, int((bbox[2] + pad) * scale_x))
    bottom = min(image.height, int((bbox[3] + 28) * scale_y))
    crop = image.crop((left, top, right, bottom))
    destination = image_path.with_name(f"{image_path.stem}_nutrition.jpg")
    crop.save(destination, format="JPEG", quality=85)
    return image_base64(destination, max_edge=768)


def vision_table_prompt() -> str:
    return (
        "This image is one nutrition table. Return JSON only, with this shape:\n"
        '{"rows":[{"nutrient":"Energy","columns":[{"name":"In Children (7-9 years)","rda":"**"},'
        '{"name":"In Adults (18 years & Above)","rda":"0.61%"}]}]}\n'
        "Keep every percent-RDA column separate. Copy ** when that is what the cell shows. "
        "Do not merge two percent columns into one value. Do not include per 100 g or per serving amounts. "
        "Copy only values you can see."
    )


def _manufacturer_column(words: list[Block]) -> list[tuple[float, str]]:
    origin = next((word for word in words if re.search(r"^manufactured$", word.text, re.I) or re.search(r"manufactured", word.text, re.I)), None)
    if origin is None:
        return []
    column_words = [word for word in words if abs(word.x0 - origin.x0) <= 160]
    lines = _lines(column_words)
    start = next((index for index, (_y, text, _x) in enumerate(lines) if re.search(r"manufactured\s+by", text, re.I)), None)
    if start is None:
        return []
    anchor = lines[start][2]
    chosen: list[tuple[float, str]] = []
    previous_y = lines[start][0]
    for y, text, x in lines[start:]:
        if y - previous_y > 22 and chosen:
            break
        previous_y = y
        if abs(x - anchor) > 80:
            continue
        if re.search(r"\b(ingredients|nutritional information|per\s+100)\b", text, re.I):
            break
        chosen.append((y, text, x))
    return chosen


def _lines(words: list[Block]) -> list[tuple[float, str, float]]:
    ordered = sorted(words, key=lambda word: (word.y0, word.x0))
    groups: list[list[Block]] = []
    for word in ordered:
        if groups and abs(word.y0 - groups[-1][0].y0) <= 3.5:
            groups[-1].append(word)
        else:
            groups.append([word])
    lines = []
    for group in groups:
        group.sort(key=lambda word: word.x0)
        lines.append((group[0].y0, " ".join(word.text for word in group), group[0].x0))
    return lines


def _between(text: str, start: str, stop: str, drop_name: bool = False) -> str:
    match = re.search(start + r"\s*(.+?)(?:\s*(?:" + stop + r")|$)", text, re.I)
    if match is None:
        return ""
    body = re.sub(r"\s+", " ", match.group(1)).strip(" ,.;")
    if drop_name:
        body = re.sub(r"^[^,]{2,80},\s*", "", body, count=1)
    return body.strip(" ,.;")


def _mark_footnote(label: ExtractedLabel) -> None:
    pattern = re.compile(
        r"recommended dietary allowance|RDAs not established|adequate intake|labelling and display|within limit|sedentary",
        re.I,
    )
    for region in label.regions:
        text = " ".join(region.text.split())
        if "kcal" in text.lower() or len(text) > 400 or not pattern.search(text):
            continue
        region.panel = "footnote"


def _box_column_text(document: dict | None, page_number: int, column: list[tuple[float, str]]) -> str:
    """Use the box reader's own lines when they sit in the column Tesseract located."""
    if not document or not column:
        return ""
    top = min(y for y, _line, _x in column) - 4
    bottom = max(y for y, _line, _x in column) + 8
    left = min(x for _y, _line, x in column) - 20
    right = left + 230
    lines = []
    for page in document.get("pages") or []:
        if int(page.get("page_number") or 1) != page_number:
            continue
        blocks = sorted(page.get("text_blocks") or [], key=lambda block: int(block.get("reading_order") or 0))
        for block in blocks:
            if str(block.get("classification") or "") in {"ARTWORK_APPROVAL_HEADER", "ARTWORK", "FOIL_LEGEND", "DIELINE"}:
                continue
            bbox = block.get("bbox") or []
            if len(bbox) != 4:
                continue
            center_x = (float(bbox[0]) + float(bbox[2])) / 2
            center_y = (float(bbox[1]) + float(bbox[3])) / 2
            if not (left <= center_x <= right and top <= center_y <= bottom):
                continue
            text = " ".join(str(block.get("normalized_text") or "").split())
            if not text or _NUTRIENT_NOISE.search(text) or re.fullmatch(r"\d+(?:\.\d+)?\s*mm", text.replace(" ", ""), flags=re.I):
                continue
            lines.append(text)
    return " ".join(lines)


def _vision_rda(document: dict, tables: list[dict]) -> dict[str, list[dict]]:
    raw_cells = _raw_rda_cells(document)
    chosen: dict[str, list[dict]] = {}
    for table in tables:
        for item in table.get("rows") or []:
            if not isinstance(item, dict):
                continue
            key = _match_key(str(item.get("nutrient") or ""), raw_cells)
            raw = raw_cells.get(key, "")
            columns = _assign_columns(item.get("columns") or [], raw)
            if len({column["column"] for column in columns}) >= 2:
                chosen[key] = columns
    return chosen if len(chosen) >= 4 else {}


def _assign_columns(columns: list, raw: str) -> list[dict]:
    pool = _cell_tokens(raw)
    assigned = []
    for column in columns[:2]:
        if not isinstance(column, dict):
            continue
        name = " ".join(str(column.get("name") or "").split())
        if not name:
            continue
        value = _rda_token(str(column.get("rda") or ""))
        if value and value in pool:
            pool.remove(value)
        else:
            value = ""
        assigned.append({"column": name, "value": value})
    for column in assigned:
        if not column["value"] and pool:
            column["value"] = pool.pop(0)
    return [column for column in assigned if column["value"]]


def _cell_tokens(raw: str) -> list[str]:
    tokens = ["**"] * raw.count("**")
    tokens.extend(f"{match.group(1)}%" for match in _PERCENT.finditer(raw))
    return tokens


def _match_key(name: str, cells: dict[str, str]) -> str:
    key = _key(name)
    if key in cells:
        return key
    for candidate in cells:
        if candidate.startswith(key) or key.startswith(candidate):
            return candidate
    return ""


def _word_rda(document: dict, words: list[Block]) -> dict[str, list[dict]]:
    chosen: dict[str, list[dict]] = {}
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        page_words = [word for word in words if word.page == page_number]
        for table in page.get("tables") or []:
            bbox = table.get("bbox") or []
            if len(bbox) != 4:
                continue
            inside = [word for word in page_words if _inside(word, bbox)]
            bands = _rda_bands(inside)
            if len(bands) < 2:
                continue
            for row in table.get("rows") or []:
                cells = row.get("cells") or []
                nutrient = _cell_text(cells, 0)
                key = _key(nutrient)
                y = _row_y(cells)
                if not key or y is None:
                    continue
                columns = []
                for name, center in bands:
                    text = " ".join(
                        word.text
                        for word in sorted(inside, key=lambda item: item.x0)
                        if abs(((word.y0 + word.y1) / 2) - y) <= 4 and abs(((word.x0 + word.x1) / 2) - center) <= 16
                    )
                    value = _rda_token(text)
                    if value:
                        columns.append({"column": name, "value": value})
                if len(columns) >= 2:
                    chosen[key] = columns[:2]
    return chosen if len(chosen) >= 4 else {}


def _write_rda_columns(label: ExtractedLabel, chosen: dict[str, list[dict]]) -> None:
    if not chosen:
        return
    for region in label.regions:
        for row in region.nutrition_rows:
            columns = chosen.get(_key(str(row.get("nutrient") or "")))
            if columns:
                row["rda_columns"] = columns


def _raw_rda_cells(document: dict) -> dict[str, str]:
    found: dict[str, str] = {}
    for page in document.get("pages") or []:
        for table in page.get("tables") or []:
            columns = [str(column).lower() for column in table.get("columns") or []]
            rda_at = next((index for index, column in enumerate(columns) if "rda" in column or "%" in column), None)
            if rda_at is None:
                continue
            for row in table.get("rows") or []:
                cells = row.get("cells") or []
                if not cells:
                    continue
                nutrient = _cell_text(cells, 0)
                raw = _cell_text(cells, rda_at)
                key = _key(nutrient)
                if key and raw:
                    found[key] = raw
    return found


def _rda_bands(words: list[Block]) -> list[tuple[str, float]]:
    headers = [word for word in words if re.search(r"child|adult", word.text, re.I)]
    if len(headers) < 2:
        return []
    headers.sort(key=lambda word: word.x0)
    bands = []
    for word in headers:
        center = (word.x0 + word.x1) / 2
        name = _header_name(words, center)
        bands.append((name, center))
    return bands[:2]


def _header_name(words: list[Block], center: float) -> str:
    near = [
        word
        for word in words
        if abs(((word.x0 + word.x1) / 2) - center) <= 18 and re.search(r"[A-Za-z]", word.text)
    ]
    near.sort(key=lambda word: (word.y0, word.x0))
    text = " ".join(word.text for word in near[:6])
    text = re.sub(r"\s+", " ", text).strip()
    return text or "RDA"


def _token_in_cell(value: str, raw: str) -> bool:
    if value == "**":
        return "**" in raw or "*" in raw
    return value.rstrip("%") in raw


def _rda_token(text: str) -> str:
    cleaned = " ".join(text.split())
    if "**" in cleaned:
        percent = _PERCENT.search(cleaned)
        if percent and cleaned.find("**") < cleaned.find(percent.group(0)):
            return "**"
        if not percent:
            return "**"
    match = _PERCENT.search(cleaned)
    if match:
        return f"{match.group(1)}%"
    return ""


def _cell_text(cells: list, index: int) -> str:
    if index >= len(cells):
        return ""
    cell = cells[index]
    if isinstance(cell, dict):
        return " ".join(str(cell.get("text") or "").split())
    return " ".join(str(cell).split())


def _row_y(cells: list) -> float | None:
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        bbox = cell.get("bbox") or []
        if len(bbox) == 4:
            return (float(bbox[1]) + float(bbox[3])) / 2
    return None


def _inside(word: Block, bbox: list[float]) -> bool:
    center_x = (word.x0 + word.x1) / 2
    center_y = (word.y0 + word.y1) / 2
    return bbox[0] - 4 <= center_x <= bbox[2] + 4 and bbox[1] - 4 <= center_y <= bbox[3] + 30


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())
