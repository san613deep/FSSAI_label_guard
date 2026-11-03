"""Convert a label-extraction result into the shared ExtractedLabel schema.

The adapter copies extracted wording. It does not score compliance and it does
not build a ComplianceReport.
"""

from __future__ import annotations

import re
from pathlib import Path

from shared.schemas import BoundingBox, ExtractedLabel, ExtractedLabelElement


def to_extracted_label(result: dict, *, label_id: str | None = None, file_name: str | None = None) -> ExtractedLabel:
    """Map Phase 5.1 content onto ExtractedLabel.

    Ingredients, nutrition tables, and other tables keep their own elements so
    column boundaries are not folded into a paragraph. Primary and secondary
    reading-order lines are included with their panel name. A table already
    represented by a structured element is not copied again from the reading order.
    """
    source_name = file_name or result.get("source_file") or "unknown.pdf"
    elements: list[ExtractedLabelElement] = []

    for index, item in enumerate(result.get("ingredients") or [], start=1):
        elements.append(_element(
            f"{_safe_id(label_id, source_name)}:ingredients:{index}",
            item.get("text") or "",
            "ingredients",
            "primary",
            item.get("bbox"),
            item.get("page_number"),
        ))

    for index, table in enumerate(result.get("nutrition_tables") or [], start=1):
        elements.append(_table_element(
            f"{_safe_id(label_id, source_name)}:nutrition:{index}",
            table,
            "nutrition_table",
        ))

    for index, table in enumerate(result.get("other_tables") or [], start=1):
        elements.append(_table_element(
            f"{_safe_id(label_id, source_name)}:other-table:{index}",
            table,
            "other_table",
        ))

    resolved_id = _safe_id(label_id, source_name)
    elements.extend(_reading_elements(result.get("primary_label_content") or [], resolved_id, "primary"))
    elements.extend(_reading_elements(result.get("secondary_content") or [], resolved_id, "secondary"))

    return ExtractedLabel(
        label_id=resolved_id,
        file_name=source_name,
        elements=elements,
    )


def _safe_id(label_id: str | None, source_name: str) -> str:
    if label_id:
        return label_id
    stem = Path(source_name).stem
    slug = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-").lower() or "label"
    return f"label-{slug}"


def _reading_elements(items, label_id: str, panel_name: str) -> list[ExtractedLabelElement]:
    elements = []
    for index, item in enumerate(items, start=1):
        content_type = item.get("content_type") or "text"
        if content_type in {"nutrition_table", "other_table"}:
            continue
        page = item.get("page_number")
        order = item.get("reading_order", index)
        elements.append(_element(
            f"{label_id}:{panel_name}:{page}:{order}",
            item.get("text") or "",
            content_type,
            panel_name,
            item.get("bbox"),
            page,
        ))
    return elements


def _table_element(element_id: str, table: dict, element_type: str) -> ExtractedLabelElement:
    lines = []
    title = (table.get("title") or "").strip()
    if title:
        lines.append(title)
    for row in table.get("rows") or []:
        lines.append(" | ".join("" if cell is None else str(cell) for cell in row))
    for note in table.get("notes") or []:
        lines.append(str(note))
    return _element(
        element_id,
        "\n".join(lines),
        element_type,
        "primary",
        table.get("bbox"),
        table.get("page_number"),
    )


def _element(element_id, text, element_type, panel_name, bbox, page) -> ExtractedLabelElement:
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name=panel_name,
        bounding_box=_bbox(bbox),
        source_page=_page(page),
    )


def _bbox(value):
    if not value or len(value) != 4:
        return None
    x0, y0, x1, y1 = value
    return BoundingBox(x0=float(x0), y0=float(y0), x1=float(x1), y1=float(y1))


def _page(value):
    if value in (None, ""):
        return None
    return int(value)
