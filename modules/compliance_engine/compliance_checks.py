"""Assess food name, ingredients, and nutrition from Module 3.3.

Statuses come from the interpretation. Curated provision links are attached
when a rule already names one. Missing text and not_verified evidence do not
become violation findings.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ApplicabilityStatus, ComplianceFinding, ComplianceStatus, ExtractedLabel

from .analyzer import analyze
from .checks import CheckResult, CuratedRuleEvaluation, _evidence_for, _result
from .curated_rules import CURATED_RULES
from .evidence import load_registry
from .label_interpretation import IngredientClassification, NameStatus, interpret_label


class ComplianceCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    applicability_status: ApplicabilityStatus
    checks: list[CuratedRuleEvaluation] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


def evaluate_compliance_checks(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    *,
    registry_path: Path | None = None,
) -> ComplianceCheckResult:
    """Run the initial name, ingredient, and nutrition assessments."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_compliance_checks expects an ExtractedLabel")
    applicability = analyze(label, product_category=product_category)
    interpretation = interpret_label(label, extraction_data)
    index, load_error = load_registry(registry_path)
    checks = [
        _assess(rule, interpretation, applicability.applicability_status, index, load_error)
        for rule in CURATED_RULES
    ]
    return ComplianceCheckResult(
        label_id=label.label_id,
        applicability_status=applicability.applicability_status,
        checks=checks,
        violation_findings=[],
    )


def _assess(rule, interpretation, scope, index, load_error) -> CuratedRuleEvaluation:
    evidence = _evidence_for(rule, index, load_error)
    if scope == ApplicabilityStatus.OUT_OF_SCOPE:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_APPLICABLE,
            ComplianceStatus.NOT_APPLICABLE,
            "The product category is outside the initial scope. The check was not applied.",
        )
    if rule.rule_id == "labelling-food-name-present":
        return _food_name(rule, evidence, interpretation.product_name.status)
    if rule.rule_id == "labelling-ingredient-list-present":
        return _ingredients(rule, evidence, interpretation)
    if rule.rule_id == "labelling-nutrition-information-present":
        return _nutrition(rule, evidence, interpretation.nutrition.structured_rows_available and bool(interpretation.nutrition.tables))
    return _result(
        rule,
        evidence,
        CheckResult.NOT_VERIFIABLE,
        ComplianceStatus.NOT_VERIFIABLE,
        "This curated rule has no Module 3.4 assessment.",
    )


def _food_name(rule, evidence, status: NameStatus) -> CuratedRuleEvaluation:
    if status in {NameStatus.CONFIRMED, NameStatus.CANDIDATE}:
        return _result(
            rule,
            evidence,
            CheckResult.REVIEW_REQUIRED,
            ComplianceStatus.REVIEW_REQUIRED,
            "A product name was extracted or one candidate was found. "
            "This does not decide whether the name indicates the true nature of the food or appears on the front of the pack.",
        )
    return _result(
        rule,
        evidence,
        CheckResult.NOT_VERIFIABLE,
        ComplianceStatus.NOT_VERIFIABLE,
        "No unambiguous product name was available. The absence was not recorded as a violation.",
    )


def _ingredients(rule, evidence, interpretation) -> CuratedRuleEvaluation:
    available = any(item.original_text.strip() for item in interpretation.ingredients.declarations)
    if not available:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_VERIFIABLE,
            ComplianceStatus.NOT_VERIFIABLE,
            "No ingredient declaration was extracted. The absence was not recorded as a violation.",
        )
    classification = interpretation.ingredients.classification
    return _result(
        rule,
        evidence,
        CheckResult.REVIEW_REQUIRED,
        ComplianceStatus.REVIEW_REQUIRED,
        "An ingredient declaration was extracted "
        f"({classification.value}). {IngredientClassification.SINGLE.value} is not applied as a legal exemption.",
    )


def _nutrition(rule, evidence, structured: bool) -> CuratedRuleEvaluation:
    if structured:
        return _result(
            rule,
            evidence,
            CheckResult.REVIEW_REQUIRED,
            ComplianceStatus.REVIEW_REQUIRED,
            "Structured nutrition rows were extracted. Nutrient completeness was not decided.",
        )
    return _result(
        rule,
        evidence,
        CheckResult.NOT_VERIFIABLE,
        ComplianceStatus.NOT_VERIFIABLE,
        "Structured nutrition rows were unavailable. Flattened text was not reconstructed and was not recorded as a violation.",
    )
