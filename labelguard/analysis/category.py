"""Suggest a product category from the label text."""

from __future__ import annotations

import re

from labelguard.schemas import CategoryProposal, ExtractedLabel

CATEGORY_LABELS = {
    "health_supplement": "Health supplement",
    "nutraceutical": "Nutraceutical",
    "food_for_special_dietary_use": "Food for special dietary use",
    "proprietary_food": "Proprietary food",
    "general_packaged_food": "General packaged food",
    "other": "Other",
}

_RULES = (
    ("health_supplement", (r"\bhealth supplements?\b",), 0.92),
    ("nutraceutical", (r"\bnutraceuticals?\b",), 0.92),
    ("food_for_special_dietary_use", (r"\bfoods? for special dietary use\b", r"\bfsdu\b"), 0.9),
    ("proprietary_food", (r"\bproprietary foods?\b",), 0.88),
)


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category.replace("_", " ").title())


def detect_category(label: ExtractedLabel) -> CategoryProposal:
    text = label.consumer_text
    for category, patterns, confidence in _RULES:
        if confidence <= 0:
            continue
        if any(re.search(pattern, text, re.I) for pattern in patterns):
            return CategoryProposal(
                category=category,
                confidence=confidence,
                reason="The label names this product category.",
            )
    if re.search(r"\bfood categor(?:y|ies)\s+\d", text, re.I) or re.search(
        r"\b(?:natural sweetener|table-?top sweeteners?)\b", text, re.I
    ):
        return CategoryProposal(
            category="general_packaged_food",
            confidence=0.8,
            reason="The label states a food category or sweetener class.",
        )
    if re.search(r"\b(capsules?|tablets?|softgels?)\b", text, re.I) and re.search(
        r"\b(vitamin|mineral|supplement|extract|oil|protein|collagen)\b", text, re.I
    ):
        return CategoryProposal(
            category="health_supplement",
            confidence=0.55,
            reason="The label looks like a supplement, but it does not name the legal category.",
        )
    return CategoryProposal(
        category="general_packaged_food",
        confidence=0.35,
        reason="The legal category was not stated clearly on the label.",
    )
