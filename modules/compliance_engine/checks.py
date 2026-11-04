"""Structural label checks for curated rules.

The check looks only at ExtractedLabel fields named by the rule. A field that
is missing is not reported as a legal violation. not_verified registry evidence
stays review_required.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ApplicabilityStatus, ComplianceFinding, ComplianceStatus, ExtractedLabel

from .analyzer import analyze
from .curated_rules import CuratedRule, enabled_curated_rules
from .evidence import EvidenceLinkStatus, RuleEvidence, load_registry, resolve_evidence
from .rules import EvidenceRetrievalCriteria


class CheckResult(str, Enum):
    NO_ISSUE_DETECTED = "no_issue_detected"
    REVIEW_REQUIRED = "review_required"
    NOT_VERIFIABLE = "not_verifiable"
    NOT_APPLICABLE = "not_applicable"


class CuratedRuleEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    title: str
    check_result: CheckResult
    compliance_status: ComplianceStatus
    reason: str
    evidence_status: EvidenceLinkStatus
    registry_id: str | None = None
    original_provision_id: str | None = None
    source_document_id: str | None = None
    provision_number: str | None = None
    provision_text: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    source_url: str | None = None
    legal_verification: str | None = None
    evidence: RuleEvidence


class CuratedEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    applicability_status: ApplicabilityStatus
    evaluations: list[CuratedRuleEvaluation] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


def field_present(label: ExtractedLabel, field_name: str) -> bool:
    if field_name == "product_name":
        return bool(label.product_name and label.product_name.strip())
    return False


def element_present(label: ExtractedLabel, element_type: str) -> bool:
    return any(
        element.element_type == element_type and bool(element.extracted_text and element.extracted_text.strip())
        for element in label.elements
    )


def text_present(label: ExtractedLabel, needle: str) -> bool:
    wanted = " ".join((needle or "").split()).casefold()
    if not wanted:
        return False
    parts = [label.product_name or ""]
    parts.extend(element.extracted_text or "" for element in label.elements)
    haystack = " ".join(" ".join(part.split()) for part in parts).casefold()
    return wanted in haystack


def structural_check_passed(label: ExtractedLabel, rule: CuratedRule) -> bool:
    if rule.check_type == "field_present":
        return field_present(label, rule.check_target)
    if rule.check_type == "element_present":
        return element_present(label, rule.check_target)
    if rule.check_type == "text_present":
        return text_present(label, rule.check_target)
    return False


def evaluate_curated_rules(
    label: ExtractedLabel,
    *,
    product_category: str | None = None,
    registry_path: Path | None = None,
    rules: tuple[CuratedRule, ...] | None = None,
) -> CuratedEvaluationResult:
    """Run enabled curated rules. Registry files are only read."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_curated_rules expects an ExtractedLabel")
    selected = rules if rules is not None else enabled_curated_rules()
    applicability = analyze(label, product_category=product_category)
    index, load_error = load_registry(registry_path)
    evaluations = [
        _evaluate_one(label, rule, applicability.applicability_status, applicability.product_category, index, load_error)
        for rule in selected
    ]
    return CuratedEvaluationResult(
        label_id=label.label_id,
        applicability_status=applicability.applicability_status,
        evaluations=evaluations,
        violation_findings=[],
    )


def _evaluate_one(label, rule: CuratedRule, scope: ApplicabilityStatus, category: str | None, index, load_error: str | None) -> CuratedRuleEvaluation:
    evidence = _evidence_for(rule, index, load_error)
    if not rule.enabled:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_VERIFIABLE,
            ComplianceStatus.NOT_VERIFIABLE,
            rule.disabled_reason or "The curated rule is disabled.",
        )
    if scope == ApplicabilityStatus.OUT_OF_SCOPE or (scope == ApplicabilityStatus.IN_SCOPE and category not in rule.applicable_product_scope):
        return _result(
            rule,
            evidence,
            CheckResult.NOT_APPLICABLE,
            ComplianceStatus.NOT_APPLICABLE,
            "The product category is outside this curated rule's scope.",
        )
    if scope != ApplicabilityStatus.IN_SCOPE:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_VERIFIABLE,
            ComplianceStatus.NOT_VERIFIABLE,
            "The product category is unknown. The curated rule was not evaluated.",
        )
    if evidence.evidence_status != EvidenceLinkStatus.LINKED:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_VERIFIABLE,
            ComplianceStatus.NOT_VERIFIABLE,
            evidence.reason + " The rule was not evaluated and was not failed.",
        )
    present = structural_check_passed(label, rule)
    if not present:
        return _result(
            rule,
            evidence,
            CheckResult.NOT_VERIFIABLE,
            ComplianceStatus.NOT_VERIFIABLE,
            f"Required label information is missing: {', '.join(rule.required_fields)}. The rule was not evaluated and was not failed.",
        )
    if evidence.legal_verification != rule.legal_verification_requirement:
        return _result(
            rule,
            evidence,
            CheckResult.REVIEW_REQUIRED,
            ComplianceStatus.REVIEW_REQUIRED,
            "The required label field is present. The linked provision is not legally verified, so compliance is not decided.",
        )
    return _result(
        rule,
        evidence,
        CheckResult.NO_ISSUE_DETECTED,
        ComplianceStatus.REVIEW_REQUIRED,
        "The structural check found the required label field. This result is not a legal compliance verdict.",
    )


def _evidence_for(rule: CuratedRule, index, load_error: str | None) -> RuleEvidence:
    if not (rule.registry_id or rule.original_provision_id):
        return RuleEvidence(
            rule_id=rule.rule_id,
            evidence_status=EvidenceLinkStatus.PROVISION_NOT_LINKED,
            source_document_id=rule.source_document_id,
            reason="No exact provision is linked, so no provision was selected.",
        )
    criteria = EvidenceRetrievalCriteria(
        document_id=rule.source_document_id,
        registry_id=rule.registry_id,
        original_provision_id=rule.original_provision_id,
    )
    return resolve_evidence(rule.rule_id, criteria, index, load_error)


def _result(rule: CuratedRule, evidence: RuleEvidence, check_result: CheckResult, status: ComplianceStatus, reason: str) -> CuratedRuleEvaluation:
    return CuratedRuleEvaluation(
        rule_id=rule.rule_id,
        title=rule.title,
        check_result=check_result,
        compliance_status=status,
        reason=reason,
        evidence_status=evidence.evidence_status,
        registry_id=evidence.registry_id,
        original_provision_id=evidence.original_provision_id,
        source_document_id=evidence.source_document_id,
        provision_number=evidence.provision_number,
        provision_text=evidence.provision_text,
        pdf_page_start=evidence.pdf_page_start,
        pdf_page_end=evidence.pdf_page_end,
        source_url=evidence.source_url,
        legal_verification=evidence.legal_verification,
        evidence=evidence,
    )


# Imported so a caller can see the catalog next to the runner.
__all__ = [
    "CURATED_RULES",
    "CheckResult",
    "CuratedEvaluationResult",
    "element_present",
    "evaluate_curated_rules",
    "field_present",
    "text_present",
]
