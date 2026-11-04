"""Curated rules that cite an exact registry provision.

An enabled rule names one registry record. Nothing in this catalog is selected
by searching provision text, and a not_verified provision is not treated as
legally verified.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, model_validator

from .rules import IN_SCOPE_CATEGORIES


class CuratedRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    title: str
    description: str
    source_document_id: str
    registry_id: str | None = None
    original_provision_id: str | None = None
    required_fields: tuple[str, ...]
    check_type: str
    check_target: str
    legal_verification_requirement: str = "verified"
    enabled: bool
    applicable_product_scope: tuple[str, ...] = IN_SCOPE_CATEGORIES
    disabled_reason: str | None = None

    @model_validator(mode="after")
    def require_exact_reference_when_enabled(self):
        if self.enabled and not (self.registry_id or self.original_provision_id):
            raise ValueError(f"{self.rule_id} is enabled without an exact provision reference")
        if not self.enabled and not self.disabled_reason:
            raise ValueError(f"{self.rule_id} is disabled without a reason")
        return self


CURATED_RULES: tuple[CuratedRule, ...] = (
    CuratedRule(
        rule_id="labelling-food-name-present",
        title="Extracted label has a food name",
        description=(
            "Structural check for a non-empty product name. "
            "The cited clause also requires the name to indicate the true nature of the food and to appear on the front of the pack. "
            "Those conditions are not checked. The provision remains not_verified, so this rule does not decide legal compliance."
        ),
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0369",
        original_provision_id="fssai-labelling-display-original:0369",
        required_fields=("product_name",),
        check_type="field_present",
        check_target="product_name",
        legal_verification_requirement="verified",
        enabled=True,
    ),
    CuratedRule(
        rule_id="labelling-ingredient-list-present",
        title="Extracted label has an ingredients element",
        description=(
            "Would record whether an ingredients element was extracted. "
            "The cited clause declares a list of ingredients except for single ingredient foods."
        ),
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0373",
        original_provision_id="fssai-labelling-display-original:0373",
        required_fields=("ingredients",),
        check_type="element_present",
        check_target="ingredients",
        legal_verification_requirement="verified",
        enabled=False,
        disabled_reason=(
            "The clause exempts single ingredient foods. The extracted label does not show whether that exemption applies, "
            "so an ingredients check would guess."
        ),
    ),
    CuratedRule(
        rule_id="labelling-nutrition-information-present",
        title="Extracted label has a nutrition table",
        description=(
            "Would record whether a nutrition table element was extracted. "
            "The cited clause specifies the nutrients, the basis of declaration, and the recommended dietary allowance figures to be given."
        ),
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0434",
        original_provision_id="fssai-labelling-display-original:0434",
        required_fields=("nutrition_table",),
        check_type="element_present",
        check_target="nutrition_table",
        legal_verification_requirement="verified",
        enabled=False,
        disabled_reason=(
            "The clause requires a specified nutrient declaration. A present-or-absent table check would not carry out that text, "
            "and the provision is not_verified."
        ),
    ),
)


def enabled_curated_rules() -> tuple[CuratedRule, ...]:
    return tuple(rule for rule in CURATED_RULES if rule.enabled)
