"""Decide whether a label is in the initial scope and which rules can be selected.

The analyzer does not decide compliance. A selected rule means the category is
in scope and the required extracted fields are present. It is not a finding
that the label follows or breaks a regulation.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import (
    ApplicabilityStatus,
    CategorySource,
    ComplianceFinding,
    ComplianceStatus,
    ExtractedLabel,
    ExtractedLabelElement,
)

from .rules import RULES, Rule, canonical_category, normalize_category


class RuleAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    rule_name: str
    description: str
    implemented: bool
    applicable_product_scope: tuple[str, ...]
    required_fields: tuple[str, ...]
    compliance_status: ComplianceStatus
    reason: str
    missing_fields: list[str] = Field(default_factory=list)
    evidence_document_id: str
    evidence_retrieval_field: str
    evidence_legal_verification: str


class ApplicabilityResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    file_name: str
    applicability_status: ApplicabilityStatus
    product_category: str | None = None
    product_category_text: str | None = None
    category_source: CategorySource | None = None
    scope_reason: str
    selected_rules: list[RuleAssessment] = Field(default_factory=list)
    not_verifiable_rules: list[RuleAssessment] = Field(default_factory=list)
    not_applicable_rules: list[RuleAssessment] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


def analyze(label: ExtractedLabel, *, product_category: str | None = None) -> ApplicabilityResult:
    """Assess scope and rule readiness for one extracted label."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("analyze expects an ExtractedLabel")

    category_text, category_source = _category_text(label, product_category)
    canonical = canonical_category(category_text) if category_text else None
    if category_text is None:
        status = ApplicabilityStatus.UNKNOWN
        reason = "No product category was supplied and the extracted label has no product_category."
    elif canonical is None:
        status = ApplicabilityStatus.OUT_OF_SCOPE
        reason = (
            f"Product category {category_text!r} is outside the initial scope "
            "(health supplements, nutraceuticals, and the related categories named in that regulation)."
        )
    else:
        status = ApplicabilityStatus.IN_SCOPE
        reason = f"Product category {canonical} is inside the initial scope."

    selected: list[RuleAssessment] = []
    not_verifiable: list[RuleAssessment] = []
    not_applicable: list[RuleAssessment] = []
    for rule in RULES:
        assessment = _assess_rule(rule, label, status, canonical)
        if assessment.compliance_status == ComplianceStatus.REVIEW_REQUIRED:
            selected.append(assessment)
        elif assessment.compliance_status == ComplianceStatus.NOT_VERIFIABLE:
            not_verifiable.append(assessment)
        else:
            not_applicable.append(assessment)

    return ApplicabilityResult(
        label_id=label.label_id,
        file_name=label.file_name,
        applicability_status=status,
        product_category=canonical,
        product_category_text=category_text,
        category_source=category_source,
        scope_reason=reason,
        selected_rules=selected,
        not_verifiable_rules=not_verifiable,
        not_applicable_rules=not_applicable,
        violation_findings=[],
    )


def _category_text(label: ExtractedLabel, explicit: str | None) -> tuple[str | None, CategorySource | None]:
    if explicit is not None and normalize_category(explicit):
        return " ".join(explicit.split()), CategorySource.EXPLICIT
    extracted = label.product_category
    if extracted is not None and normalize_category(extracted):
        return " ".join(extracted.split()), CategorySource.EXTRACTED_LABEL
    return None, None


def _assess_rule(
    rule: Rule,
    label: ExtractedLabel,
    status: ApplicabilityStatus,
    canonical: str | None,
) -> RuleAssessment:
    if status == ApplicabilityStatus.UNKNOWN:
        return _assessment(
            rule,
            ComplianceStatus.NOT_VERIFIABLE,
            "Product category is unknown. This category-specific rule was not evaluated.",
            [],
        )
    if status == ApplicabilityStatus.OUT_OF_SCOPE or canonical not in rule.applicable_product_scope:
        return _assessment(
            rule,
            ComplianceStatus.NOT_APPLICABLE,
            "Product category is outside this rule's scope. The rule was not evaluated.",
            [],
        )
    missing = _missing_fields(label, rule.required_fields)
    if missing:
        names = ", ".join(missing)
        return _assessment(
            rule,
            ComplianceStatus.NOT_VERIFIABLE,
            f"Required label information is missing: {names}. The rule was not evaluated and was not failed.",
            missing,
        )
    return _assessment(
        rule,
        ComplianceStatus.REVIEW_REQUIRED,
        "Required label information is present. The rule is selected and compliance is not evaluated.",
        [],
    )


def _assessment(rule: Rule, status: ComplianceStatus, reason: str, missing: list[str]) -> RuleAssessment:
    return RuleAssessment(
        rule_id=rule.rule_id,
        rule_name=rule.name,
        description=rule.description,
        implemented=rule.implemented,
        applicable_product_scope=rule.applicable_product_scope,
        required_fields=rule.required_fields,
        compliance_status=status,
        reason=reason,
        missing_fields=missing,
        evidence_document_id=rule.evidence_reference.document_id,
        evidence_retrieval_field=rule.evidence_reference.retrieval_field,
        evidence_legal_verification=rule.evidence_reference.legal_verification,
    )


def _missing_fields(label: ExtractedLabel, required_fields: tuple[str, ...]) -> list[str]:
    missing = []
    for field_name in required_fields:
        if not _field_present(label, field_name):
            missing.append(field_name)
    return missing


def _field_present(label: ExtractedLabel, field_name: str) -> bool:
    if field_name == "product_name":
        return bool(label.product_name and label.product_name.strip())
    if field_name == "ingredients":
        return _has_element(label.elements, "ingredients")
    if field_name == "nutrition_table":
        return _has_element(label.elements, "nutrition_table")
    return False


def _has_element(elements: list[ExtractedLabelElement], element_type: str) -> bool:
    return any(
        element.element_type == element_type and bool(element.extracted_text and element.extracted_text.strip())
        for element in elements
    )
