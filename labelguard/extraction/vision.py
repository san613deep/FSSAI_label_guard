"""Ask the local vision model to describe one label page."""

from __future__ import annotations

import base64
import re
from io import BytesIO
from pathlib import Path

from PIL import Image

from labelguard.extraction.classify import is_artwork_line
from labelguard.schemas import Region

ALLOWED_TYPES = {
    "product_name",
    "ingredients",
    "nutrition",
    "claims",
    "licence",
    "net_quantity",
    "mrp",
    "batch",
    "dates",
    "manufacturer",
    "usage",
    "warning",
    "allergen",
    "veg_mark",
    "consumer_care",
    "artwork",
    "other",
    "general",
}

PROMPT = """You read one page of a food product label or its design artwork.
Separate the page into distinct visual regions. Read them in order from top to bottom, then left to right.
Do not mix text from two visual regions into one block.
Return JSON only, with this shape:
{"segments":[
  {"order":1,"region":"a short description in your own words","text":"only the words visible in this one area","rows":[],"footnote":"","is_artwork_metadata":false}
]}

Rules:
- region is your own short description of that area. Do not copy a list of names from these instructions.
- Return at most 8 segments, one for each distinct area. Do not repeat a segment, and stop when those areas are listed.
- Cover the product name, the ingredient list, directions for use, warnings, storage, the manufacturer, the marketer, and any claim sentence, when that text is visible.
- Do not spend segments on colour, size, varnish, or approval notes.
- text is only the words you can see in that area.
- Leave rows as an empty list. Do not transcribe a nutrition table. Do not invent nutrients, vitamins, minerals, or amounts.
- Leave footnote empty.
- Keep the ingredient list, directions for use, warnings, storage, the manufacturer, the marketer, and any claim sentence in separate segments.
- Dimensions, colour references, revision numbers, dielines, and approval signatures are artwork metadata. Set is_artwork_metadata to true for those.
- If a number, price, date, or licence is not clearly visible, leave it out. Do not guess.
"""


def image_base64(path: Path, max_edge: int = 1280) -> str:
    image = Image.open(path).convert("RGB")
    image.thumbnail((max_edge, max_edge))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=80)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def vision_page_image(
    image_path: Path,
    document: dict | None,
    page_number: int,
    page_size: tuple[float, float],
) -> str:
    """Send the consumer label at its own size. A full approval sheet is not shrunk to 768."""
    shot = _consumer_crop(image_path, document, page_number, page_size)
    with Image.open(shot) as image:
        edge = min(2048, max(image.size))
    return image_base64(shot, max_edge=max(edge, 1))


def _consumer_crop(
    image_path: Path,
    document: dict | None,
    page_number: int,
    page_size: tuple[float, float],
) -> Path:
    boxes = _consumer_boxes(document, page_number)
    image = Image.open(image_path).convert("RGB")
    if not boxes:
        return image_path
    page_width, page_height = page_size
    scale_x = image.width / max(page_width, 1)
    scale_y = image.height / max(page_height, 1)
    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[2] for box in boxes)
    bottom = max(box[3] for box in boxes)
    pad = 4
    crop_box = (
        max(0, int((left - pad) * scale_x)),
        max(0, int((top - pad) * scale_y)),
        min(image.width, int((right + pad) * scale_x)),
        min(image.height, int((bottom + pad) * scale_y)),
    )
    crop_width = crop_box[2] - crop_box[0]
    crop_height = crop_box[3] - crop_box[1]
    if crop_width < 40 or crop_height < 40:
        return image_path
    if crop_width > image.width * 0.92 and crop_height > image.height * 0.92:
        return image_path
    destination = image_path.with_name(f"{image_path.stem}_label.jpg")
    image.crop(crop_box).save(destination, format="JPEG", quality=90)
    return destination


def _add_box(boxes: list[tuple[float, float, float, float]], bbox) -> None:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return
    try:
        left, top, right, bottom = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return
    if right - left < 8 or bottom - top < 8:
        return
    boxes.append((left, top, right, bottom))


def _consumer_boxes(document: dict | None, page_number: int) -> list[tuple[float, float, float, float]]:
    if not document:
        return []
    boxes: list[tuple[float, float, float, float]] = []
    for page in document.get("pages") or []:
        if int(page.get("page_number") or 1) != page_number:
            continue
        for region in page.get("regions") or []:
            kind = str(region.get("classification") or "")
            if kind == "CONSUMER_LABEL" or region.get("region_id") == "consumer":
                _add_box(boxes, region.get("bbox"))
        if boxes:
            continue
        for block in page.get("text_blocks") or []:
            if block.get("classification") == "CONSUMER_LABEL":
                _add_box(boxes, block.get("bbox"))
    return boxes


def ground_vision_section(section: dict, source_text: str) -> dict:
    """Keep a vision phrase only when the box reader also has it. Amounts and addresses stay out."""
    hay = " ".join(source_text.split()).lower()

    def keep(value: str) -> str:
        text = " ".join(str(value or "").split())
        if text and text.lower() in hay:
            return text
        return ""

    section["ingredients"] = keep(str(section.get("ingredients") or ""))
    other = dict(section.get("other") or {})
    for key in ("usage", "warnings", "storage", "consumer_care"):
        other[key] = keep(str(other.get(key) or ""))
    section["other"] = other
    section["claims"] = [item for item in (keep(str(claim)) for claim in section.get("claims") or []) if item]
    section["nutrition"] = {"rows": [], "footnote": ""}
    declarations = dict(section.get("fssai_declarations") or {})
    for key in declarations:
        declarations[key] = ""
    section["fssai_declarations"] = declarations
    return section
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return
    try:
        left, top, right, bottom = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return
    if right - left < 8 or bottom - top < 8:
        return
    boxes.append((left, top, right, bottom))


def vision_reply_warning(raw: str, page_number: int) -> str | None:
    """A message when the vision reply cannot be used as-is. None when the JSON is complete."""
    _, warning = load_vision_payload(raw, page_number)
    return warning


def load_vision_payload(raw: str, page_number: int) -> tuple[dict, str | None]:
    """Return parsed segments, and a warning when the reply was empty, invalid, or cut off."""
    from labelguard.llm.ollama import parse_json_object

    payload = parse_json_object(raw)
    if isinstance(payload, dict) and (payload.get("segments") or payload.get("regions")):
        return payload, None
    recovered = _complete_segments(raw)
    if recovered:
        return {"segments": recovered}, (
            f"Page {page_number}: the vision model reply was cut off ({len(raw)} characters). "
            f"{len(recovered)} complete regions were kept."
        )
    if not (raw or "").strip():
        return {}, f"Page {page_number}: the vision model returned an empty reply. No region hints were read."
    return {}, (
        f"Page {page_number}: the vision model reply was not usable region JSON "
        f"({len(raw or '')} characters). No region hints were read."
    )


def _complete_segments(raw: str) -> list[dict]:
    """Keep finished segment objects when the model stops mid-JSON, and drop repeats."""
    import json

    start = raw.find("[")
    if start < 0:
        return []
    segments: list[dict] = []
    depth = 0
    begin: int | None = None
    for index, char in enumerate(raw[start + 1 :], start + 1):
        if char == "{":
            if depth == 0:
                begin = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and begin is not None:
                try:
                    item = json.loads(raw[begin : index + 1])
                except json.JSONDecodeError:
                    item = None
                if isinstance(item, dict) and (item.get("text") or item.get("region")):
                    segments.append(item)
                begin = None
        elif char == "]" and depth == 0:
            break
    unique: list[dict] = []
    seen: set[str] = set()
    for item in segments:
        key = " ".join(str(item.get("text") or "").split())
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique[:8]


def canonical_region_name(name: str) -> str:
    """Map a model's own description onto one known region, without trusting a copied menu."""
    from labelguard.extraction.structure import SEGMENT_SECTION

    text = re.sub(r"\s+", " ", name.strip().lower().replace("_", " ").replace("-", " "))
    if "|" in text:
        return "other"
    compact = text.replace(" ", "_")
    known = set(SEGMENT_SECTION) | {"usage", "warning", "warnings", "storage", "consumer_care", "net_quantity", "veg_mark"}
    if compact in known:
        return compact
    for needle, canonical in _REGION_WORDS:
        if needle in text:
            return canonical
    return compact or "other"


_REGION_WORDS = (
    ("ingredient", "ingredients_block"),
    ("nutrition", "nutrition_facts_table"),
    ("claim", "claims"),
    ("direction", "usage"),
    ("how to use", "usage"),
    ("dosage", "usage"),
    ("usage", "usage"),
    ("storage", "storage"),
    ("warning", "warning"),
    ("caution", "warning"),
    ("manufacturer", "manufacturer"),
    ("marketed", "manufacturer"),
    ("marketer", "manufacturer"),
    ("licence", "fssai_declarations"),
    ("license", "fssai_declarations"),
    ("fssai", "fssai_declarations"),
    ("address", "manufacturer"),
    ("barcode", "barcode_area"),
    ("batch", "barcode_area"),
    ("price", "barcode_area"),
    ("customer care", "consumer_care"),
    ("consumer care", "consumer_care"),
    ("product name", "product_name_block"),
    ("net quantity", "net_quantity"),
    ("vegetarian", "veg_mark"),
    ("header", "header"),
)


def regions_from_vision_payload(payload: dict, page_number: int) -> list[Region]:
    regions: list[Region] = []
    for segment in payload.get("segments") or []:
        if isinstance(segment, dict):
            region = _region_from_segment(segment, page_number)
            if region is not None:
                regions.append(region)
    for item in payload.get("regions") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        content_type = str(item.get("content_type") or "other")
        if content_type not in ALLOWED_TYPES:
            content_type = "other"
        artwork = bool(item.get("is_artwork_metadata")) or content_type == "artwork"
        if artwork and not _artwork_confirmed(text):
            artwork = False
            if content_type == "artwork":
                content_type = "other"
        try:
            confidence = float(item.get("confidence") or 0.4)
        except (TypeError, ValueError):
            confidence = 0.4
        panel = str(item.get("panel") or "unknown")
        if panel not in {"front", "back", "side", "unknown"}:
            panel = "unknown"
        regions.append(
            Region(
                content_type=content_type,
                text=text,
                page=page_number,
                panel=panel,
                source="vision",
                confidence=max(0.0, min(confidence, 1.0)),
                is_artwork=artwork,
            )
        )
    return regions


def _region_from_segment(segment: dict, page_number: int) -> Region | None:
    from labelguard.extraction.structure import SEGMENT_SECTION

    name = canonical_region_name(str(segment.get("region") or "other"))
    text = str(segment.get("text") or "").strip()
    rows = segment.get("rows") or []
    if not text and not rows:
        return None
    section = SEGMENT_SECTION.get(name, "other")
    content_type = {
        "product_identity": "product_name",
        "nutrition": "nutrition",
        "ingredients": "ingredients",
        "fssai_declarations": "licence",
        "claims": "claims",
    }.get(section, "other")
    if name in {"usage", "warning", "warnings", "storage", "consumer_care", "net_quantity", "veg_mark"}:
        content_type = "warning" if name == "warnings" else name
    artwork = bool(segment.get("is_artwork_metadata"))
    nutrition_rows = []
    if content_type == "nutrition":
        for item in rows:
            if not isinstance(item, dict):
                continue
            amount = str(item.get("per_serving") or item.get("amount") or "").strip()
            nutrition_rows.append(
                {
                    "nutrient": str(item.get("nutrient") or "").strip(),
                    "amount": amount,
                    "unit": str(item.get("unit") or "").strip(),
                    "rda": str(item.get("rda_adults") or item.get("rda") or "").strip(),
                }
            )
        if not text:
            text = "\n".join(
                f"{row['nutrient']} | {row['amount']}" for row in nutrition_rows if row["nutrient"]
            )
    if not text:
        return None
    return Region(
        content_type=content_type,
        text=text,
        page=page_number,
        panel=name,
        source="vision",
        confidence=0.5,
        nutrition_rows=nutrition_rows,
        is_artwork=artwork and (_artwork_confirmed(text) or content_type == "artwork"),
    )


def _artwork_confirmed(text: str) -> bool:
    return any(is_artwork_line(line) for line in text.splitlines()) or is_artwork_line(text)
