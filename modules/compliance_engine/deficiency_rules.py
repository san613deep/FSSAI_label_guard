"""Curated deficiency rules.

A rule can create a finding only when it is enabled, names one exact provision,
and its condition can be evaluated without guessing. A provision reference alone
does not enable a rule. None of the current provisions meets that bar.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, model_validator

from .rules import IN_SCOPE_CATEGORIES


class DeficiencyRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    title: str
    enabled: bool
    source_document_id: str
    registry_id: str | None = None
    original_provision_id: str | None = None
    required_facts: tuple[str, ...]
    applicability_conditions: tuple[str, ...]
    applicable_product_scope: tuple[str, ...] = IN_SCOPE_CATEGORIES
    condition_id: str
    assessment_rule_id: str
    finding_permitted: bool
    disabled_reason: str | None = None

    @model_validator(mode="after")
    def require_support_before_a_finding(self):
        if self.enabled and not (self.registry_id or self.original_provision_id):
            raise ValueError(f"{self.rule_id} is enabled without an exact provision reference")
        if not self.enabled and not self.disabled_reason:
            raise ValueError(f"{self.rule_id} is disabled without a reason")
        if self.finding_permitted and not self.enabled:
            raise ValueError(f"{self.rule_id} permits a finding while the rule is disabled")
        return self


DEFICIENCY_RULES: tuple[DeficiencyRule, ...] = (
    DeficiencyRule(
        rule_id="deficiency-food-name",
        title="Food name deficiency",
        enabled=False,
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0369",
        original_provision_id="fssai-labelling-display-original:0369",
        required_facts=("product_name", "true_nature", "front_of_pack"),
        applicability_conditions=(
            "category_in_initial_scope_or_unknown",
            "true_nature_decided",
            "front_of_pack_decided",
        ),
        condition_id="food_name",
        assessment_rule_id="labelling-food-name-present",
        finding_permitted=False,
        disabled_reason=(
            "Provision (1) requires every package to carry the name of the food, indicating the true nature of the food, "
            "on the front of the pack. The extracted name does not decide true nature or front-of-pack placement, "
            "and a missing or ambiguous name is not a proven absence. The provision is not_verified."
        ),
    ),
    DeficiencyRule(
        rule_id="deficiency-ingredient-list",
        title="Ingredient list deficiency",
        enabled=False,
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0373",
        original_provision_id="fssai-labelling-display-original:0373",
        required_facts=("ingredient_declaration", "single_ingredient_exemption"),
        applicability_conditions=(
            "category_in_initial_scope_or_unknown",
            "single_ingredient_exemption_resolved",
        ),
        condition_id="ingredient_list",
        assessment_rule_id="labelling-ingredient-list-present",
        finding_permitted=False,
        disabled_reason=(
            "Provision (2) says a list of ingredients shall be declared except for single ingredient foods. "
            "The current interpretation cannot resolve that exemption, so a missing declaration is not a violation."
        ),
    ),
    DeficiencyRule(
        rule_id="deficiency-nutrition-information",
        title="Nutrition information deficiency",
        enabled=False,
        source_document_id="fssai-labelling-display-original",
        registry_id="provision:fssai-labelling-display-original:0434",
        original_provision_id="fssai-labelling-display-original:0434",
        required_facts=("structured_nutrition_rows", "specified_nutrient_declaration"),
        applicability_conditions=(
            "category_in_initial_scope_or_unknown",
            "nutrient_basis_and_rda_decided",
        ),
        condition_id="nutrition_information",
        assessment_rule_id="labelling-nutrition-information-present",
        finding_permitted=False,
        disabled_reason=(
            "Provision (b) requires nutritional information per 100 g or 100 ml or per single consumption pack "
            "and per serve percentage contribution to the stated RDA, containing the nutrients the clause lists. "
            "A table's presence does not prove that declaration, and missing structured rows do not prove it is absent. "
            "The provision is not_verified."
        ),
    ),
)


def enabled_deficiency_rules() -> tuple[DeficiencyRule, ...]:
    return tuple(rule for rule in DEFICIENCY_RULES if rule.enabled)
