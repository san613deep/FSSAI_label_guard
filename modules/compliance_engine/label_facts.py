"""Read-only facts taken from an extracted label and its interpretation.

The facts cite ExtractedLabel, Module 3.3, or the original extraction grid.
They do not decide compliance, front-of-pack placement, exemptions, or
nutrient completeness.
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ExtractedLabel

from .label_interpretation import (
    IngredientClassification,
    NameStatus,
    SourceTrace,
    interpret_label,
)


class ProductNameFactStatus(str, Enum):
    CONFIRMED = "confirmed"
    CANDIDATE = "candidate"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"


class FactTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: str | None = None
    source_element_type: str | None = None
    source_identifier: str | None = None
    source_text: str | None = None
    page_number: int | None = None
    bbox: list[float] | None = None
    panel_name: str | None = None
    origin: str | None = None


class ProductNameFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool
    status: ProductNameFactStatus
    text: str | None = None
    front_of_pack: bool | None = None
    trace: FactTrace | None = None
    interpretation_reason: str
    limitations: list[str] = Field(default_factory=list)


class IngredientDeclarationFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_text: str
    parts: list[str] = Field(default_factory=list)
    top_level_item_count: int | None = None
    parsing_status: str
    ambiguous: bool
    trace: FactTrace


class IngredientFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declaration_present: bool
    declaration_count: int
    item_count: int | None = None
    structure_status: str
    legal_exemption_applied: bool
    declarations: list[IngredientDeclarationFacts] = Field(default_factory=list)
    interpretation_reason: str
    limitations: list[str] = Field(default_factory=list)


class NutritionTableFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    rows: list[list[str]]
    column_count: int | None = None
    header_row_count: int | None = None
    headers: list[list[str]] = Field(default_factory=list)
    row_labels: list[str] = Field(default_factory=list)
    per_100_g_present: bool
    per_100_ml_present: bool
    serving_basis_present: bool
    rda_present: bool
    per_100_g_headers: list[str] = Field(default_factory=list)
    per_100_ml_headers: list[str] = Field(default_factory=list)
    serving_basis_headers: list[str] = Field(default_factory=list)
    rda_headers: list[str] = Field(default_factory=list)
    status: str | None = None
    page_number: int | None = None
    bbox: list[float] | None = None
    trace: FactTrace
    limitations: list[str] = Field(default_factory=list)


class NutritionFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    structured_table_available: bool
    table_count: int
    flattened_element_count: int
    tables: list[NutritionTableFacts] = Field(default_factory=list)
    interpretation_reason: str
    limitations: list[str] = Field(default_factory=list)


class LabelFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    product_name: ProductNameFacts
    ingredients: IngredientFacts
    nutrition: NutritionFacts
    warnings: list[str] = Field(default_factory=list)


_PER_100_G = re.compile(r"\bper\s*100\s*g(?:m|rammes?|rams?)?\b", re.IGNORECASE)
_PER_100_ML = re.compile(r"\bper\s*100\s*ml\b", re.IGNORECASE)
_SERVING_BASIS = re.compile(r"\bper\s+serv(?:e|ing)\b", re.IGNORECASE)
_RDA = re.compile(r"\brda\b|recommended\s+dietary\s+allowance", re.IGNORECASE)


def extract_label_facts(label: ExtractedLabel, extraction_data: dict | None = None) -> LabelFacts:
    """Build traceable facts. The label and extraction dictionary are not modified."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("extract_label_facts expects an ExtractedLabel")
    interpretation = interpret_label(label, extraction_data)
    product_name = _product_name(label, interpretation.product_name)
    ingredients = _ingredients(label, interpretation.ingredients)
    nutrition = _nutrition(interpretation.nutrition)
    return LabelFacts(
        label_id=interpretation.label_id,
        product_name=product_name,
        ingredients=ingredients,
        nutrition=nutrition,
        warnings=_warnings(product_name, ingredients, nutrition),
    )


def _product_name(label: ExtractedLabel, interpreted) -> ProductNameFacts:
    status = _name_status(interpreted)
    text = interpreted.text if status in {ProductNameFactStatus.CONFIRMED, ProductNameFactStatus.CANDIDATE} else None
    trace = _trace(label, interpreted.source) if interpreted.source is not None and text is not None else None
    limitations = [
        "Front-of-pack placement was not determined.",
        "Whether the name indicates the true nature of the food was not determined.",
    ]
    if status == ProductNameFactStatus.CANDIDATE:
        limitations.append("The name is a candidate and was not confirmed.")
    if status in {ProductNameFactStatus.AMBIGUOUS, ProductNameFactStatus.UNAVAILABLE}:
        limitations.append(interpreted.reason)
    if trace is None or trace.page_number is None:
        limitations.append("Page was unavailable.")
    if trace is None or trace.bbox is None:
        limitations.append("Coordinates were unavailable.")
    return ProductNameFacts(
        present=text is not None,
        status=status,
        text=text,
        front_of_pack=None,
        trace=trace,
        interpretation_reason=interpreted.reason,
        limitations=limitations,
    )


def _name_status(interpreted) -> ProductNameFactStatus:
    if interpreted.status == NameStatus.CONFIRMED:
        return ProductNameFactStatus.CONFIRMED
    if interpreted.status == NameStatus.CANDIDATE:
        return ProductNameFactStatus.CANDIDATE
    if interpreted.reason.startswith("More than one"):
        return ProductNameFactStatus.AMBIGUOUS
    return ProductNameFactStatus.UNAVAILABLE


def _ingredients(label: ExtractedLabel, interpreted) -> IngredientFacts:
    declarations = []
    for item in interpreted.declarations:
        ambiguous = item.classification == IngredientClassification.UNKNOWN
        declarations.append(IngredientDeclarationFacts(
            original_text=item.original_text,
            parts=list(item.parts),
            top_level_item_count=None if ambiguous else len(item.parts),
            parsing_status=item.classification.value,
            ambiguous=ambiguous,
            trace=_trace(label, item.source),
        ))
    counts = [item.top_level_item_count for item in declarations]
    item_count = sum(counts) if declarations and all(count is not None for count in counts) else None
    limitations = [
        "A single item is a factual count only. No legal single-ingredient exemption was applied.",
    ]
    if any(item.ambiguous for item in declarations):
        limitations.append("At least one declaration could not be split into top-level items.")
    if not declarations:
        limitations.append(interpreted.reason)
    return IngredientFacts(
        declaration_present=bool(declarations),
        declaration_count=len(declarations),
        item_count=item_count,
        structure_status=interpreted.classification.value if declarations else "absent",
        legal_exemption_applied=interpreted.legal_exemption_applied,
        declarations=declarations,
        interpretation_reason=interpreted.reason,
        limitations=limitations,
    )


def _nutrition(interpreted) -> NutritionFacts:
    tables = [_nutrition_table(table) for table in interpreted.tables] if interpreted.structured_rows_available else []
    limitations = ["Nutrient completeness and legal sufficiency were not determined."]
    if not interpreted.structured_rows_available or not tables:
        limitations.append(interpreted.reason)
    return NutritionFacts(
        structured_table_available=bool(tables),
        table_count=len(tables),
        flattened_element_count=interpreted.flattened_element_count,
        tables=tables,
        interpretation_reason=interpreted.reason,
        limitations=limitations,
    )


def _nutrition_table(table) -> NutritionTableFacts:
    rows = [list(row) for row in table.rows]
    headers, header_limitation = _headers(rows, table.header_row_count)
    labels = _row_labels(rows, len(headers))
    groups = _header_groups(headers)
    limitations = list(header_limitation)
    if table.page_number is None:
        limitations.append("Page was unavailable.")
    if table.bbox is None:
        limitations.append("Coordinates were unavailable.")
    return NutritionTableFacts(
        title=table.title,
        rows=rows,
        column_count=table.column_count,
        header_row_count=table.header_row_count if headers else table.header_row_count,
        headers=headers,
        row_labels=labels,
        per_100_g_present=bool(groups["per_100_g"]),
        per_100_ml_present=bool(groups["per_100_ml"]),
        serving_basis_present=bool(groups["serving"]),
        rda_present=bool(groups["rda"]),
        per_100_g_headers=groups["per_100_g"],
        per_100_ml_headers=groups["per_100_ml"],
        serving_basis_headers=groups["serving"],
        rda_headers=groups["rda"],
        status=table.status,
        page_number=table.page_number,
        bbox=list(table.bbox) if table.bbox is not None else None,
        trace=_trace_from_source(table.source),
        limitations=limitations,
    )


def _headers(rows: list[list[str]], header_row_count: int | None) -> tuple[list[list[str]], list[str]]:
    if not isinstance(header_row_count, int) or header_row_count < 1 or header_row_count > len(rows):
        return [], ["Header rows were not identified, so basis columns were not detected."]
    return [list(row) for row in rows[:header_row_count]], []


def _row_labels(rows: list[list[str]], header_rows: int) -> list[str]:
    if header_rows < 1:
        return []
    labels = []
    for row in rows[header_rows:]:
        if row and row[0].strip():
            labels.append(row[0])
    return labels


def _header_groups(headers: list[list[str]]) -> dict[str, list[str]]:
    groups = {"per_100_g": [], "per_100_ml": [], "serving": [], "rda": []}
    seen = {key: set() for key in groups}
    for row in headers:
        for cell in row:
            normalized = " ".join(cell.split())
            if not normalized:
                continue
            matched = (
                ("per_100_g", _PER_100_G.search(normalized)),
                ("per_100_ml", _PER_100_ML.search(normalized)),
                ("serving", _SERVING_BASIS.search(normalized)),
                ("rda", _RDA.search(normalized)),
            )
            for key, found in matched:
                if found and normalized not in seen[key]:
                    seen[key].add(normalized)
                    groups[key].append(cell)
    return groups


def _trace(label: ExtractedLabel, source: SourceTrace) -> FactTrace:
    trace = _trace_from_source(source)
    if source.source_type == "label_element" and source.source_identifier:
        element = next((item for item in label.elements if item.element_id == source.source_identifier), None)
        if element is not None:
            trace.panel_name = element.panel_name
    elif source.source_type == "primary_label_content":
        trace.panel_name = "primary"
    return trace


def _trace_from_source(source: SourceTrace) -> FactTrace:
    return FactTrace(
        source_type=source.source_type,
        source_element_type=source.source_element_type,
        source_identifier=source.source_identifier,
        source_text=source.source_text,
        page_number=source.page_number,
        bbox=list(source.bbox) if source.bbox is not None else None,
        origin=source.origin,
    )


def _warnings(product_name: ProductNameFacts, ingredients: IngredientFacts, nutrition: NutritionFacts) -> list[str]:
    warnings = []
    for name, limitations in (
        ("product_name", product_name.limitations),
        ("ingredients", ingredients.limitations),
        ("nutrition", nutrition.limitations),
    ):
        warnings.extend(f"{name}: {item}" for item in limitations)
    for table in nutrition.tables:
        warnings.extend(f"nutrition_table: {item}" for item in table.limitations)
    return warnings
