"""Regulatory PDFs read from the local library for the first version."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceDocument:
    id: str
    regulation_name: str
    relative_path: str
    role: str
    categories: tuple[str, ...]
    section_filter: frozenset[int] | None = None


SOURCES: tuple[SourceDocument, ...] = (
    SourceDocument(
        id="labelling-compendium",
        regulation_name="Food Safety and Standards (Labelling and Display) Regulations, 2020",
        relative_path=r"03_FSSAI_Regulations\03_Labelling_Display\Labelling_and_Display_Compendium.pdf",
        role="operative",
        categories=("all",),
    ),
    SourceDocument(
        id="labelling-2020",
        regulation_name="Food Safety and Standards (Labelling and Display) Regulations, 2020",
        relative_path=r"03_FSSAI_Regulations\03_Labelling_Display\Labelling_and_Display_Regulations_2020.pdf",
        role="source_reference",
        categories=("all",),
    ),
    SourceDocument(
        id="claims-compendium",
        regulation_name="Food Safety and Standards (Advertising and Claims) Regulations, 2018",
        relative_path=r"03_FSSAI_Regulations\04_Advertising_Claims\Advertising_Claims_Compendium.pdf",
        role="operative",
        categories=("all",),
    ),
    SourceDocument(
        id="nutraceutical-compendium",
        regulation_name="Food Safety and Standards (Health Supplements, Nutraceuticals, Food for Special Dietary Use, Food for Special Medical Purpose, Functional Food and Novel Food) Regulations, 2016",
        relative_path=r"03_FSSAI_Regulations\02_Health_Supplements_Nutraceuticals\Health_Supplements_Nutraceuticals_Compendium.pdf",
        role="operative",
        categories=("health_supplement", "nutraceutical", "food_for_special_dietary_use"),
    ),
    SourceDocument(
        id="lm-packaged-commodities",
        regulation_name="Legal Metrology (Packaged Commodities) Rules, 2011",
        relative_path=r"09_Legal_Metrology\02_Packaged_Commodities_Rules\01_Principal_Rules\Legal_Metrology_Packaged_Commodities_Rules_2011.pdf",
        role="operative",
        categories=("all",),
    ),
    SourceDocument(
        id="fss-act-2006",
        regulation_name="Food Safety and Standards Act, 2006",
        relative_path=r"01_FSSAI_Act\Food_Safety_and_Standards_Act_2006.pdf",
        role="operative",
        categories=("all",),
        section_filter=frozenset({23, 24}),
    ),
)
