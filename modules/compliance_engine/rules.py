"""Explicit applicability rules for the initial product scope.

These records say which label fields a later check would need. They do not
encode FSSAI legal requirements, and none of them is implemented as a
compliance decision.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class EvidenceRetrievalCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str
    retrieval_field: str = "source_document_id"
    legal_verification: str = "not_verified"
    registry_id: str | None = None
    original_provision_id: str | None = None


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    name: str
    description: str
    applicable_product_scope: tuple[str, ...]
    required_fields: tuple[str, ...]
    evidence_reference: EvidenceRetrievalCriteria
    implemented: bool = False


# Exact category text, after case folding and whitespace collapse.
# A label is in scope only when its category is one of these strings.
CATEGORY_ALIASES: dict[str, str] = {
    "health supplement": "health_supplement",
    "health supplements": "health_supplement",
    "nutraceutical": "nutraceutical",
    "nutraceuticals": "nutraceutical",
    "nutraceutical product": "nutraceutical",
    "nutraceutical products": "nutraceutical",
    "food for special dietary use": "food_for_special_dietary_use",
    "food for special medical purpose": "food_for_special_medical_purpose",
    "functional food": "functional_food",
    "novel food": "novel_food",
}

IN_SCOPE_CATEGORIES: tuple[str, ...] = tuple(dict.fromkeys(CATEGORY_ALIASES.values()))

_HEALTH_SUPPLEMENT_EVIDENCE = EvidenceRetrievalCriteria(
    document_id="fssai-health-supplements-original",
)

RULES: tuple[Rule, ...] = (
    Rule(
        rule_id="hs-product-name-present",
        name="Product name is available",
        description=(
            "Records whether the extracted label has a product name. "
            "This placeholder does not state an FSSAI requirement and does not decide compliance."
        ),
        applicable_product_scope=IN_SCOPE_CATEGORIES,
        required_fields=("product_name",),
        evidence_reference=_HEALTH_SUPPLEMENT_EVIDENCE,
    ),
    Rule(
        rule_id="hs-ingredients-present",
        name="Ingredients element is available",
        description=(
            "Records whether extraction produced an ingredients element with text. "
            "This placeholder does not state an FSSAI requirement and does not decide compliance."
        ),
        applicable_product_scope=IN_SCOPE_CATEGORIES,
        required_fields=("ingredients",),
        evidence_reference=_HEALTH_SUPPLEMENT_EVIDENCE,
    ),
    Rule(
        rule_id="hs-nutrition-table-present",
        name="Nutrition table element is available",
        description=(
            "Records whether extraction produced a nutrition table element with text. "
            "This placeholder does not state an FSSAI requirement and does not decide compliance."
        ),
        applicable_product_scope=IN_SCOPE_CATEGORIES,
        required_fields=("nutrition_table",),
        evidence_reference=_HEALTH_SUPPLEMENT_EVIDENCE,
    ),
)


def normalize_category(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def canonical_category(value: str | None) -> str | None:
    return CATEGORY_ALIASES.get(normalize_category(value))
