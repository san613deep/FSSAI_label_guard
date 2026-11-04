"""Read extracted label text into a stable interpretation.

This layer does not decide compliance, change the ExtractedLabel, or rebuild
nutrition columns from flattened text.
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ExtractedLabel, ExtractedLabelElement


class NameStatus(str, Enum):
    CONFIRMED = "confirmed"
    CANDIDATE = "candidate"
    UNAVAILABLE = "unavailable"


class IngredientClassification(str, Enum):
    SINGLE = "single_ingredient_candidate"
    MULTIPLE = "multiple_ingredients_candidate"
    UNKNOWN = "unknown"


_NAME_REJECTED = re.compile(
    r"pantone|colou?r\s+reference|varnish|substrate|gold\s+foil|\bdie\b|"
    r"uv\s+coating|\bremarks?\b|final\s+approval|\bartwork\b|"
    r"brand\s+manager|category\s+manager|\bwarning\b|\ballergen\b|"
    r"\bdirections?\b|\bstorage\b|\bdosage\b|\bingredients?\b|"
    r"nutrition|net\s+quantity|\bmrp\b|\bbatch\b|\bmfg\b|best\s+before|"
    r"manufactured|marketed|not\s+for|this\s+product|\bhelps\b|\bboosts\b|"
    r"clinically|guaranteed|%\s*rda|\bapproval\b",
    re.IGNORECASE,
)
_CATEGORY_ONLY = {
    "health supplement",
    "health supplements",
    "nutraceutical",
    "nutraceuticals",
    "functional food",
    "novel food",
}
_HEADING = re.compile(
    r"^(?:ingredients?|active ingredients?|composition)\s*[:;\-–]?\s*",
    re.IGNORECASE,
)
_TRAILING_JOIN = re.compile(r"(?:,|;|&|\band\b|\bor\b)\s*$", re.IGNORECASE)


class SourceTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: str
    source_element_type: str | None = None
    source_identifier: str | None = None
    source_text: str | None = None
    page_number: int | None = None
    bbox: list[float] | None = None
    origin: str


class ProductNameInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: NameStatus
    text: str | None = None
    source: SourceTrace | None = None
    reason: str


class IngredientDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_text: str
    classification: IngredientClassification
    parts: list[str] = Field(default_factory=list)
    source: SourceTrace


class IngredientInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: IngredientClassification
    legal_exemption_applied: bool = False
    declarations: list[IngredientDeclaration] = Field(default_factory=list)
    reason: str


class NutritionTableInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    rows: list[list[str]]
    column_count: int | None = None
    header_row_count: int | None = None
    status: str | None = None
    page_number: int | None = None
    bbox: list[float] | None = None
    source: SourceTrace


class NutritionInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    structured_rows_available: bool
    tables: list[NutritionTableInterpretation] = Field(default_factory=list)
    flattened_element_count: int = 0
    reason: str


class LabelInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    product_name: ProductNameInterpretation
    ingredients: IngredientInterpretation
    nutrition: NutritionInterpretation


def interpret_label(label: ExtractedLabel, extraction_data: dict | None = None) -> LabelInterpretation:
    """Interpret one label. The label and extraction dictionary are not modified."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("interpret_label expects an ExtractedLabel")
    return LabelInterpretation(
        label_id=label.label_id,
        product_name=_product_name(label, extraction_data),
        ingredients=_ingredients(label, extraction_data),
        nutrition=_nutrition(label, extraction_data),
    )


def _product_name(label: ExtractedLabel, extraction_data: dict | None) -> ProductNameInterpretation:
    if label.product_name and label.product_name.strip():
        return ProductNameInterpretation(
            status=NameStatus.CONFIRMED,
            text=" ".join(label.product_name.split()),
            source=SourceTrace(
                source_type="extracted_field",
                source_identifier="product_name",
                source_text=label.product_name,
                origin="extracted",
            ),
            reason="The product name was taken from ExtractedLabel.product_name.",
        )
    named = [
        element for element in label.elements
        if element.element_type == "product_name" and element.extracted_text.strip() and not _rejected_name(element.extracted_text)
    ]
    if len(named) == 1:
        return _candidate_from_element(named[0], "The product name is a candidate from a product_name element.")
    if len(named) > 1:
        return _unavailable("More than one product_name element was present, so none was selected.")
    candidates = _primary_candidates(label, extraction_data)
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        return _unavailable("More than one primary text line could be a name, so none was selected.")
    return _unavailable("No product name field or conservative primary candidate was available.")


def _primary_candidates(label: ExtractedLabel, extraction_data: dict | None) -> list[ProductNameInterpretation]:
    found = []
    for element in label.elements:
        if element.panel_name != "primary" or element.element_type != "text":
            continue
        if _rejected_name(element.extracted_text):
            continue
        found.append(_candidate_from_element(element, "The product name is a candidate from one primary text line."))
    if found or not isinstance(extraction_data, dict):
        return found
    for index, item in enumerate(extraction_data.get("primary_label_content") or []):
        if not isinstance(item, dict) or item.get("content_type") not in {None, "text"}:
            continue
        text = item.get("text")
        if not isinstance(text, str) or _rejected_name(text):
            continue
        found.append(ProductNameInterpretation(
            status=NameStatus.CANDIDATE,
            text=" ".join(text.split()),
            source=SourceTrace(
                source_type="primary_label_content",
                source_element_type="text",
                source_identifier=f"primary_label_content:{index}",
                source_text=text,
                page_number=item.get("page_number") if isinstance(item.get("page_number"), int) else None,
                origin="candidate",
            ),
            reason="The product name is a candidate from one primary label line.",
        ))
    return found


def _candidate_from_element(element: ExtractedLabelElement, reason: str) -> ProductNameInterpretation:
    return ProductNameInterpretation(
        status=NameStatus.CANDIDATE,
        text=" ".join(element.extracted_text.split()),
        source=SourceTrace(
            source_type="label_element",
            source_element_type=element.element_type,
            source_identifier=element.element_id,
            source_text=element.extracted_text,
            page_number=element.source_page,
            bbox=_bbox(element),
            origin="candidate",
        ),
        reason=reason,
    )


def _unavailable(reason: str) -> ProductNameInterpretation:
    return ProductNameInterpretation(status=NameStatus.UNAVAILABLE, reason=reason)


def _rejected_name(text: str) -> bool:
    cleaned = " ".join(text.split())
    if not cleaned or len(cleaned) > 80 or cleaned.count(" ") > 8:
        return True
    if _NAME_REJECTED.search(cleaned):
        return True
    if cleaned.casefold() in _CATEGORY_ONLY:
        return True
    letters = sum(character.isalpha() for character in cleaned)
    return letters < 2


def _ingredients(label: ExtractedLabel, extraction_data: dict | None) -> IngredientInterpretation:
    declarations = []
    for element in label.elements:
        if element.element_type != "ingredients":
            continue
        extra = _matching_extraction_ingredient(element.extracted_text, extraction_data)
        classification, parts = _classify_declaration(element.extracted_text)
        declarations.append(IngredientDeclaration(
            original_text=element.extracted_text,
            classification=classification,
            parts=parts,
            source=SourceTrace(
                source_type="label_element",
                source_element_type="ingredients",
                source_identifier=element.element_id,
                source_text=element.extracted_text,
                page_number=element.source_page if element.source_page is not None else _page(extra),
                bbox=_bbox(element) or _bbox_value(extra.get("bbox") if extra else None),
                origin="extracted",
            ),
        ))
    if not declarations and isinstance(extraction_data, dict):
        for index, item in enumerate(extraction_data.get("ingredients") or []):
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            classification, parts = _classify_declaration(item["text"])
            declarations.append(IngredientDeclaration(
                original_text=item["text"],
                classification=classification,
                parts=parts,
                source=SourceTrace(
                    source_type="extraction_ingredients",
                    source_element_type="ingredients",
                    source_identifier=f"ingredients:{index}",
                    source_text=item["text"],
                    page_number=_page(item),
                    bbox=_bbox_value(item.get("bbox")),
                    origin="extracted",
                ),
            ))
    if not declarations:
        return IngredientInterpretation(
            classification=IngredientClassification.UNKNOWN,
            reason="No ingredients declaration was present.",
        )
    kinds = {item.classification for item in declarations}
    if len(kinds) == 1:
        classification = kinds.pop()
        reason = "The ingredient declaration was classified from its extracted wording."
    else:
        classification = IngredientClassification.UNKNOWN
        reason = "The ingredient declarations do not share one classification, so the result is unknown."
    return IngredientInterpretation(classification=classification, declarations=declarations, reason=reason)


def _classify_declaration(text: str) -> tuple[IngredientClassification, list[str]]:
    parts = _split_declaration(text)
    if parts is None:
        return IngredientClassification.UNKNOWN, []
    if len(parts) == 1:
        return IngredientClassification.SINGLE, parts
    return IngredientClassification.MULTIPLE, parts


def _split_declaration(text: str) -> list[str] | None:
    body = _HEADING.sub("", " ".join((text or "").split())).strip()
    if not body or _TRAILING_JOIN.search(body):
        return None
    if body.count("(") != body.count(")"):
        return None
    comma_at_root = False
    depth = 0
    for character in body:
        if character == "(":
            depth += 1
        elif character == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and character in ",;":
            comma_at_root = True
    if re.search(r"\b(?:and|or)\b", body, re.IGNORECASE) and not comma_at_root:
        return None
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    index = 0
    while index < len(body):
        if body[index] == "(":
            depth += 1
            current.append(body[index])
        elif body[index] == ")":
            depth -= 1
            current.append(body[index])
        elif depth == 0 and body[index] in ",;":
            parts.append("".join(current).strip())
            current = []
        elif depth == 0 and comma_at_root and body[index:index + 5].lower() == " and ":
            parts.append("".join(current).strip())
            current = []
            index += 5
            continue
        elif depth == 0 and comma_at_root and body[index:index + 4].lower() == " & ":
            parts.append("".join(current).strip())
            current = []
            index += 3
            continue
        else:
            current.append(body[index])
        index += 1
    parts.append("".join(current).strip())
    parts = [part for part in parts if part]
    if not parts or any(part.count("(") != part.count(")") for part in parts):
        return None
    return parts


def _nutrition(label: ExtractedLabel, extraction_data: dict | None) -> NutritionInterpretation:
    flattened = sum(1 for element in label.elements if element.element_type == "nutrition_table" and element.extracted_text.strip())
    tables = extraction_data.get("nutrition_tables") if isinstance(extraction_data, dict) else None
    if not isinstance(tables, list):
        return NutritionInterpretation(
            structured_rows_available=False,
            flattened_element_count=flattened,
            reason="Structured nutrition rows were not supplied. Flattened nutrition text was not split into columns.",
        )
    interpreted = []
    for index, table in enumerate(tables):
        if not isinstance(table, dict) or not isinstance(table.get("rows"), list):
            return NutritionInterpretation(
                structured_rows_available=False,
                flattened_element_count=flattened,
                reason="A nutrition table did not contain a row grid. Columns were not reconstructed.",
            )
        rows = []
        for row in table["rows"]:
            if not isinstance(row, list):
                return NutritionInterpretation(
                    structured_rows_available=False,
                    flattened_element_count=flattened,
                    reason="A nutrition row was not a list of cells. Columns were not reconstructed.",
                )
            rows.append(["" if cell is None else str(cell) for cell in row])
        interpreted.append(NutritionTableInterpretation(
            title=table.get("title") if isinstance(table.get("title"), str) else None,
            rows=rows,
            column_count=table.get("column_count") if isinstance(table.get("column_count"), int) else None,
            header_row_count=table.get("header_row_count") if isinstance(table.get("header_row_count"), int) else None,
            status=table.get("status") if isinstance(table.get("status"), str) else None,
            page_number=_page(table),
            bbox=_bbox_value(table.get("bbox")),
            source=SourceTrace(
                source_type="extraction_nutrition_table",
                source_element_type="nutrition_table",
                source_identifier=f"nutrition_tables:{index}",
                source_text=table.get("title") if isinstance(table.get("title"), str) else None,
                page_number=_page(table),
                bbox=_bbox_value(table.get("bbox")),
                origin="extracted",
            ),
        ))
    return NutritionInterpretation(
        structured_rows_available=True,
        tables=interpreted,
        flattened_element_count=flattened,
        reason="Nutrition rows and columns were copied from the extraction table grid.",
    )


def _matching_extraction_ingredient(text: str, extraction_data: dict | None) -> dict | None:
    if not isinstance(extraction_data, dict):
        return None
    matches = [
        item for item in extraction_data.get("ingredients") or []
        if isinstance(item, dict) and item.get("text") == text
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _bbox(element: ExtractedLabelElement) -> list[float] | None:
    box = element.bounding_box
    if box is None:
        return None
    return [box.x0, box.y0, box.x1, box.y1]


def _bbox_value(value) -> list[float] | None:
    if not isinstance(value, list) or len(value) != 4:
        return None
    if not all(isinstance(item, (int, float)) for item in value):
        return None
    return [float(item) for item in value]


def _page(item: dict | None) -> int | None:
    if not item:
        return None
    page = item.get("page_number")
    if isinstance(page, int):
        return page
    return None
