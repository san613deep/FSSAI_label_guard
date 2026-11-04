"""Resolve Module 3.6A facts into supported, ambiguous, or unavailable information.

This layer reads extract_label_facts(). It does not extract text again and it
does not decide legal compliance, exemptions, or front-of-pack placement.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ExtractedLabel

from .label_facts import (
    FactTrace,
    IngredientFacts,
    NutritionFacts,
    NutritionTableFacts,
    ProductNameFacts,
    ProductNameFactStatus,
    extract_label_facts,
)


class ResolutionStatus(str, Enum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"


class ProductNameResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool
    status: ProductNameFactStatus
    resolution: ResolutionStatus
    text: str | None = None
    location_available: bool
    location_resolution: ResolutionStatus
    bbox_available: bool
    bbox_resolution: ResolutionStatus
    front_of_pack: bool | None = None
    front_of_pack_resolution: ResolutionStatus
    trace: FactTrace | None = None
    warnings: list[str] = Field(default_factory=list)


class IngredientDeclarationResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_text: str
    item_count: int | None = None
    resolution: ResolutionStatus
    trace: FactTrace
    warnings: list[str] = Field(default_factory=list)


class IngredientResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declaration_present: bool
    resolution: ResolutionStatus
    item_count: int | None = None
    clear: bool
    multiple_declarations: bool
    declaration_count: int
    legal_exemption_applied: bool
    declarations: list[IngredientDeclarationResolution] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class BasisResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool | None = None
    resolution: ResolutionStatus
    headers: list[str] = Field(default_factory=list)


class NutritionTableResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    structure_resolution: ResolutionStatus
    incomplete: bool
    column_count: int | None = None
    per_100_g: BasisResolution
    per_100_ml: BasisResolution
    serving_basis: BasisResolution
    rda: BasisResolution
    trace: FactTrace
    warnings: list[str] = Field(default_factory=list)


class NutritionResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    structured_table_available: bool
    structure_resolution: ResolutionStatus
    incomplete: bool
    per_100_g: BasisResolution
    per_100_ml: BasisResolution
    serving_basis: BasisResolution
    rda: BasisResolution
    table_count: int
    flattened_element_count: int
    tables: list[NutritionTableResolution] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LabelFactResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    product_name: ProductNameResolution
    ingredients: IngredientResolution
    nutrition: NutritionResolution
    warnings: list[str] = Field(default_factory=list)


def resolve_label_facts(label: ExtractedLabel, extraction_data: dict | None = None) -> LabelFactResolution:
    """Resolve facts for one label. Inputs and stored facts are not modified."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("resolve_label_facts expects an ExtractedLabel")
    facts = extract_label_facts(label, extraction_data)
    return LabelFactResolution(
        label_id=facts.label_id,
        product_name=_product_name(facts.product_name),
        ingredients=_ingredients(facts.ingredients),
        nutrition=_nutrition(facts.nutrition),
        warnings=list(facts.warnings),
    )


def _product_name(facts: ProductNameFacts) -> ProductNameResolution:
    trace = facts.trace.model_copy(deep=True) if facts.trace is not None else None
    page_available = trace is not None and trace.page_number is not None
    bbox_available = trace is not None and trace.bbox is not None
    if facts.front_of_pack is None:
        front_resolution = ResolutionStatus.UNAVAILABLE
    else:
        front_resolution = ResolutionStatus.RESOLVED
    return ProductNameResolution(
        present=facts.present,
        status=facts.status,
        resolution=_name_resolution(facts.status),
        text=facts.text,
        location_available=page_available,
        location_resolution=ResolutionStatus.RESOLVED if page_available else ResolutionStatus.UNAVAILABLE,
        bbox_available=bbox_available,
        bbox_resolution=ResolutionStatus.RESOLVED if bbox_available else ResolutionStatus.UNAVAILABLE,
        front_of_pack=facts.front_of_pack,
        front_of_pack_resolution=front_resolution,
        trace=trace,
        warnings=list(facts.limitations),
    )


def _name_resolution(status: ProductNameFactStatus) -> ResolutionStatus:
    if status == ProductNameFactStatus.CONFIRMED:
        return ResolutionStatus.RESOLVED
    if status == ProductNameFactStatus.UNAVAILABLE:
        return ResolutionStatus.UNAVAILABLE
    return ResolutionStatus.AMBIGUOUS


def _ingredients(facts: IngredientFacts) -> IngredientResolution:
    declarations = [
        IngredientDeclarationResolution(
            original_text=item.original_text,
            item_count=item.top_level_item_count,
            resolution=ResolutionStatus.AMBIGUOUS if item.ambiguous else ResolutionStatus.RESOLVED,
            trace=item.trace.model_copy(deep=True),
            warnings=list(facts.limitations) if item.ambiguous else [],
        )
        for item in facts.declarations
    ]
    if not facts.declaration_present:
        resolution = ResolutionStatus.UNAVAILABLE
    elif facts.item_count is None or any(item.ambiguous for item in facts.declarations):
        resolution = ResolutionStatus.AMBIGUOUS
    else:
        resolution = ResolutionStatus.RESOLVED
    return IngredientResolution(
        declaration_present=facts.declaration_present,
        resolution=resolution,
        item_count=facts.item_count,
        clear=resolution == ResolutionStatus.RESOLVED,
        multiple_declarations=facts.declaration_count > 1,
        declaration_count=facts.declaration_count,
        legal_exemption_applied=facts.legal_exemption_applied,
        declarations=declarations,
        warnings=list(facts.limitations),
    )


def _nutrition(facts: NutritionFacts) -> NutritionResolution:
    tables = [_nutrition_table(table) for table in facts.tables]
    if not facts.structured_table_available:
        structure = ResolutionStatus.UNAVAILABLE
        incomplete = False
    elif any(table.incomplete for table in tables):
        structure = ResolutionStatus.AMBIGUOUS
        incomplete = True
    else:
        structure = ResolutionStatus.RESOLVED
        incomplete = False
    return NutritionResolution(
        structured_table_available=facts.structured_table_available,
        structure_resolution=structure,
        incomplete=incomplete,
        per_100_g=_aggregate_basis(tables, "per_100_g"),
        per_100_ml=_aggregate_basis(tables, "per_100_ml"),
        serving_basis=_aggregate_basis(tables, "serving_basis"),
        rda=_aggregate_basis(tables, "rda"),
        table_count=len(tables),
        flattened_element_count=facts.flattened_element_count,
        tables=tables,
        warnings=list(facts.limitations),
    )


def _nutrition_table(table: NutritionTableFacts) -> NutritionTableResolution:
    identified = bool(table.headers)
    incomplete = not identified or table.column_count is None
    structure = ResolutionStatus.AMBIGUOUS if incomplete else ResolutionStatus.RESOLVED
    return NutritionTableResolution(
        structure_resolution=structure,
        incomplete=incomplete,
        column_count=table.column_count,
        per_100_g=_table_basis(identified, table.per_100_g_present, table.per_100_g_headers),
        per_100_ml=_table_basis(identified, table.per_100_ml_present, table.per_100_ml_headers),
        serving_basis=_table_basis(identified, table.serving_basis_present, table.serving_basis_headers),
        rda=_table_basis(identified, table.rda_present, table.rda_headers),
        trace=table.trace.model_copy(deep=True),
        warnings=list(table.limitations),
    )


def _table_basis(identified: bool, present: bool, headers: list[str]) -> BasisResolution:
    if not identified:
        return BasisResolution(present=None, resolution=ResolutionStatus.UNAVAILABLE, headers=[])
    return BasisResolution(
        present=present,
        resolution=ResolutionStatus.RESOLVED,
        headers=list(headers),
    )


def _aggregate_basis(tables: list[NutritionTableResolution], field_name: str) -> BasisResolution:
    identified = [getattr(table, field_name) for table in tables if getattr(table, field_name).resolution == ResolutionStatus.RESOLVED]
    if not identified:
        return BasisResolution(present=None, resolution=ResolutionStatus.UNAVAILABLE, headers=[])
    headers = []
    for basis in identified:
        for header in basis.headers:
            if header not in headers:
                headers.append(header)
    return BasisResolution(
        present=any(basis.present for basis in identified),
        resolution=ResolutionStatus.RESOLVED,
        headers=headers,
    )
