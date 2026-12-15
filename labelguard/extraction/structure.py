"""One structured summary per label, with each visual region kept in its own section."""

from __future__ import annotations

import re

from labelguard.schemas import ExtractedLabel, Region

SECTIONS = (
    "product_identity",
    "nutrition",
    "ingredients",
    "fssai_declarations",
    "claims",
    "other",
)

# Visual blocks the vision model is asked to separate, and the summary section each one fills.
SEGMENT_SECTION = {
    "header": "product_identity",
    "product_name": "product_identity",
    "product_name_block": "product_identity",
    "brand": "product_identity",
    "net_quantity": "product_identity",
    "veg_mark": "product_identity",
    "nutrition": "nutrition",
    "nutrition_facts": "nutrition",
    "nutrition_facts_table": "nutrition",
    "ingredients": "ingredients",
    "ingredients_block": "ingredients",
    "fssai": "fssai_declarations",
    "licence": "fssai_declarations",
    "license": "fssai_declarations",
    "fssai_declarations": "fssai_declarations",
    "manufacturer": "fssai_declarations",
    "declarations": "fssai_declarations",
    "claims": "claims",
    "claim": "claims",
    "barcode": "other",
    "barcode_area": "other",
    "usage": "other",
    "warning": "other",
    "warnings": "other",
    "storage": "other",
    "consumer_care": "other",
    "other": "other",
}


def empty_summary() -> dict:
    return {
        "product_identity": {
            "product_name": "",
            "brand": "",
            "net_quantity": "",
            "veg_mark": "",
        },
        "nutrition": {"rows": [], "footnote": ""},
        "ingredients": "",
        "fssai_declarations": {
            "licences": "",
            "manufacturer": "",
            "address": "",
            "marketed_by": "",
        },
        "claims": [],
        "other": {
            "usage": "",
            "warnings": "",
            "storage": "",
            "consumer_care": "",
            "barcode": "",
        },
    }


def sections_from_vision_payload(payload: dict) -> dict:
    """Group a vision response into the six summary sections.

    Accepts either a ``sections`` object or an ordered ``segments`` list.
    Each segment stays in one section. Text from different visual blocks is not joined
    into a single paragraph.
    """
    summary = empty_summary()
    sections = payload.get("sections")
    if isinstance(sections, dict):
        _merge_section_object(summary, sections)
    for segment in _ordered_segments(payload):
        _place_segment(summary, segment)
    return summary


def build_structured_summary(
    label: ExtractedLabel,
    vision: dict | None = None,
    ocr_regions: list[Region] | None = None,
) -> dict:
    """Box reader first, then a missing field from vision, then from Tesseract."""
    summary = empty_summary()
    _from_label(summary, label)
    if vision:
        _fill_gaps(summary, vision)
    if ocr_regions:
        _fill_gaps(summary, _sections_from_ocr(ocr_regions))
    return summary


def structured_rows(summary: dict) -> list[tuple[str, str, str, str]]:
    """Flat rows that keep each section together for the extraction sheet."""
    found = "extracted, no difference"
    rows: list[tuple[str, str, str, str]] = []
    identity = summary.get("product_identity") or {}
    for key in ("product_name", "brand", "net_quantity", "veg_mark"):
        value = str(identity.get(key) or "").strip()
        if value:
            rows.append((f"Product identity / {key.replace('_', ' ')}", value, "", found))
    nutrition = summary.get("nutrition") or {}
    for item in nutrition.get("rows") or []:
        if not isinstance(item, dict):
            continue
        nutrient = str(item.get("nutrient") or "").strip()
        amount = " ".join(
            part
            for part in (str(item.get("amount") or "").strip(), str(item.get("unit") or "").strip())
            if part
        )
        if nutrient and amount:
            rows.append(("Nutrition facts", f"{nutrient}: {amount}", "", found))
    footnote = str(nutrition.get("footnote") or "").strip()
    if footnote:
        rows.append(("Nutrition facts / footnote", footnote, "", found))
    ingredients = str(summary.get("ingredients") or "").strip()
    if ingredients:
        rows.append(("Ingredients", ingredients, "", found))
    declarations = summary.get("fssai_declarations") or {}
    for key in ("licences", "manufacturer", "address", "marketed_by"):
        value = str(declarations.get(key) or "").strip()
        if value:
            rows.append((f"FSSAI declarations / {key.replace('_', ' ')}", value, "", found))
    for claim in summary.get("claims") or []:
        text = str(claim).strip()
        if text:
            rows.append(("Claims", text, "", found))
    other = summary.get("other") or {}
    for key in ("usage", "warnings", "storage", "consumer_care", "barcode"):
        value = str(other.get(key) or "").strip()
        if value:
            rows.append((f"Other / {key.replace('_', ' ')}", value, "", found))
    return rows


def _from_label(summary: dict, label: ExtractedLabel) -> None:
    summary["product_identity"]["product_name"] = label.product_name
    summary["product_identity"]["veg_mark"] = label.text_for("veg_mark")
    summary["product_identity"]["net_quantity"] = label.text_for("net_quantity")
    summary["ingredients"] = label.text_for("ingredients")
    summary["fssai_declarations"]["licences"] = label.text_for("licence")
    summary["fssai_declarations"]["manufacturer"] = label.text_for("manufacturer")
    summary["other"]["usage"] = label.text_for("usage")
    summary["other"]["warnings"] = label.text_for("warning")
    summary["other"]["consumer_care"] = label.text_for("consumer_care")
    rows = []
    for region in label.consumer_regions:
        for item in region.nutrition_rows:
            if item.get("nutrient") and item.get("amount"):
                rows.append(
                    {
                        "nutrient": item.get("nutrient"),
                        "amount": item.get("amount"),
                        "unit": item.get("unit") or "",
                        "rda": item.get("rda") or "",
                        "rda_columns": item.get("rda_columns") or [],
                    }
                )
    summary["nutrition"]["rows"] = rows
    for region in label.consumer_regions:
        if region.panel == "footnote" and region.text.strip():
            summary["nutrition"]["footnote"] = " ".join(region.text.split())
            break
        if region.content_type == "claims" and region.text.strip():
            summary["claims"].append(" ".join(region.text.split()))


def _fill_gaps(base: dict, extra: dict) -> None:
    for key, value in (extra.get("product_identity") or {}).items():
        if key in base["product_identity"] and not str(base["product_identity"][key]).strip() and str(value).strip():
            base["product_identity"][key] = " ".join(str(value).split())
    if not base["nutrition"]["rows"]:
        rows = []
        for item in (extra.get("nutrition") or {}).get("rows") or []:
            if isinstance(item, dict) and str(item.get("nutrient") or "").strip():
                rows.append(item)
        base["nutrition"]["rows"] = rows
    if not base["nutrition"]["footnote"]:
        base["nutrition"]["footnote"] = " ".join(str((extra.get("nutrition") or {}).get("footnote") or "").split())
    if not str(base["ingredients"]).strip():
        base["ingredients"] = " ".join(str(extra.get("ingredients") or "").split())
    for key, value in (extra.get("fssai_declarations") or {}).items():
        if key in base["fssai_declarations"] and not str(base["fssai_declarations"][key]).strip() and str(value).strip():
            base["fssai_declarations"][key] = " ".join(str(value).split())
    if not base["claims"]:
        base["claims"] = [str(item).strip() for item in (extra.get("claims") or []) if str(item).strip()]
    for key, value in (extra.get("other") or {}).items():
        if key in base["other"] and not str(base["other"][key]).strip() and str(value).strip():
            base["other"][key] = " ".join(str(value).split())


def _sections_from_ocr(regions: list[Region]) -> dict:
    summary = empty_summary()
    for region in regions:
        if region.is_artwork or not region.text.strip():
            continue
        text = " ".join(region.text.split())
        kind = region.content_type
        if kind == "product_name" and not summary["product_identity"]["product_name"]:
            summary["product_identity"]["product_name"] = text.splitlines()[0].strip()
        elif kind == "net_quantity":
            summary["product_identity"]["net_quantity"] = text
        elif kind == "veg_mark":
            summary["product_identity"]["veg_mark"] = text
        elif kind == "ingredients":
            summary["ingredients"] = text
        elif kind == "licence":
            summary["fssai_declarations"]["licences"] = text
        elif kind == "manufacturer":
            summary["fssai_declarations"]["manufacturer"] = text
        elif kind == "claims":
            summary["claims"].append(text)
        elif kind == "usage":
            summary["other"]["usage"] = text
        elif kind == "warning":
            summary["other"]["warnings"] = text
        elif kind == "consumer_care":
            summary["other"]["consumer_care"] = text
    return summary


def _ordered_segments(payload: dict) -> list[dict]:
    segments = [item for item in (payload.get("segments") or []) if isinstance(item, dict)]

    def order(item: dict) -> tuple:
        try:
            rank = int(item.get("order") or 0)
        except (TypeError, ValueError):
            rank = 0
        return (rank, str(item.get("region") or ""))

    return sorted(segments, key=order)


def _place_segment(summary: dict, segment: dict) -> None:
    from labelguard.extraction.vision import canonical_region_name

    region = canonical_region_name(str(segment.get("region") or segment.get("content_type") or ""))
    section = SEGMENT_SECTION.get(region, "other")
    text = " ".join(str(segment.get("text") or "").split())
    if section == "product_identity":
        if region in {"product_name", "product_name_block", "header"} and text and not summary["product_identity"]["product_name"]:
            summary["product_identity"]["product_name"] = text.split(".")[0].strip() or text
        elif region == "brand" and text:
            summary["product_identity"]["brand"] = text
        elif region == "net_quantity" and text:
            summary["product_identity"]["net_quantity"] = text
        elif region == "veg_mark" and text:
            summary["product_identity"]["veg_mark"] = text
        elif text and not summary["product_identity"]["product_name"]:
            summary["product_identity"]["product_name"] = text
    elif section == "nutrition":
        rows = segment.get("rows") or []
        if rows and not summary["nutrition"]["rows"]:
            summary["nutrition"]["rows"] = [item for item in rows if isinstance(item, dict)]
        footnote = " ".join(str(segment.get("footnote") or "").split())
        if footnote:
            summary["nutrition"]["footnote"] = footnote
    elif section == "ingredients" and text and not summary["ingredients"]:
        summary["ingredients"] = text
    elif section == "fssai_declarations" and text:
        if region in {"licence", "license"}:
            summary["fssai_declarations"]["licences"] = text
        elif region == "manufacturer":
            summary["fssai_declarations"]["manufacturer"] = text
        elif not summary["fssai_declarations"]["licences"]:
            summary["fssai_declarations"]["licences"] = text
    elif section == "claims" and text:
        summary["claims"].append(text)
    elif text:
        slot = {
            "barcode": "barcode",
            "barcode_area": "barcode",
            "usage": "usage",
            "warning": "warnings",
            "warnings": "warnings",
            "storage": "storage",
            "consumer_care": "consumer_care",
        }.get(region, "")
        if slot and not summary["other"][slot]:
            summary["other"][slot] = text


def _merge_section_object(summary: dict, sections: dict) -> None:
    _fill_gaps(summary, sections)
    # A sections object may also carry values the gap fill treats as already present
    # only when the target is empty, which is what we want here.
    identity = sections.get("product_identity")
    if isinstance(identity, dict):
        for key in summary["product_identity"]:
            if not summary["product_identity"][key] and identity.get(key):
                summary["product_identity"][key] = " ".join(str(identity[key]).split())
