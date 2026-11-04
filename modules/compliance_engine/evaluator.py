"""Combine Module 3.1 rule readiness with read-only registry evidence.

A review_required result means the evidence is not a compliance verdict.
not_verified registry text is not treated as a violation.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ComplianceFinding, ComplianceStatus, ExtractedLabel

from .analyzer import ApplicabilityResult, _missing_fields
from .evidence import EvidenceLinkStatus, RuleEvidence, load_registry, resolve_evidence
from .rules import RULES, Rule


class RuleEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    compliance_status: ComplianceStatus
    reason: str
    missing_fields: list[str] = Field(default_factory=list)
    evidence: RuleEvidence


class EvidenceEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    evaluations: list[RuleEvaluation] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


def evaluate_rules(
    label: ExtractedLabel,
    applicability_result: ApplicabilityResult,
    registry_path: Path | None = None,
    *,
    rules: tuple[Rule, ...] | None = None,
) -> EvidenceEvaluationResult:
    """Evaluate rules selected by analyze(). Registry files are only read."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_rules expects an ExtractedLabel")
    if not isinstance(applicability_result, ApplicabilityResult):
        raise TypeError("evaluate_rules expects an ApplicabilityResult")

    index, load_error = load_registry(registry_path)
    rule_map = {rule.rule_id: rule for rule in (rules if rules is not None else RULES)}
    evaluations = [
        _evaluate_assessment(label, assessment, rule_map.get(assessment.rule_id), index, load_error)
        for assessment in (
            list(applicability_result.selected_rules)
            + list(applicability_result.not_verifiable_rules)
            + list(applicability_result.not_applicable_rules)
        )
    ]
    return EvidenceEvaluationResult(
        label_id=applicability_result.label_id,
        evaluations=evaluations,
        violation_findings=[],
    )


def _evaluate_assessment(label, assessment, rule: Rule | None, index, load_error: str | None) -> RuleEvaluation:
    if rule is None:
        evidence = RuleEvidence(
            rule_id=assessment.rule_id,
            evidence_status=EvidenceLinkStatus.REFERENCE_NOT_FOUND,
            reason=f"Rule {assessment.rule_id} has no evidence reference in the rule registry.",
        )
        return RuleEvaluation(
            rule_id=assessment.rule_id,
            compliance_status=ComplianceStatus.NOT_VERIFIABLE,
            reason=evidence.reason,
            missing_fields=list(assessment.missing_fields),
            evidence=evidence,
        )

    evidence = resolve_evidence(rule.rule_id, rule.evidence_reference, index, load_error)
    if assessment.compliance_status == ComplianceStatus.NOT_APPLICABLE:
        return RuleEvaluation(
            rule_id=rule.rule_id,
            compliance_status=ComplianceStatus.NOT_APPLICABLE,
            reason=assessment.reason,
            missing_fields=[],
            evidence=evidence,
        )

    missing = _missing_fields(label, rule.required_fields)
    if assessment.compliance_status == ComplianceStatus.NOT_VERIFIABLE or missing:
        reason = assessment.reason if assessment.missing_fields or assessment.compliance_status == ComplianceStatus.NOT_VERIFIABLE else (
            "Required label information is missing: " + ", ".join(missing) + ". The rule was not evaluated and was not failed."
        )
        return RuleEvaluation(
            rule_id=rule.rule_id,
            compliance_status=ComplianceStatus.NOT_VERIFIABLE,
            reason=reason,
            missing_fields=missing or list(assessment.missing_fields),
            evidence=evidence,
        )

    if evidence.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE:
        return RuleEvaluation(
            rule_id=rule.rule_id,
            compliance_status=ComplianceStatus.NOT_VERIFIABLE,
            reason="The provision registry is missing or unreadable. The rule was not evaluated and was not failed.",
            missing_fields=[],
            evidence=evidence,
        )
    if evidence.evidence_status == EvidenceLinkStatus.REFERENCE_NOT_FOUND:
        return RuleEvaluation(
            rule_id=rule.rule_id,
            compliance_status=ComplianceStatus.NOT_VERIFIABLE,
            reason=evidence.reason + " The rule was not evaluated and was not failed.",
            missing_fields=[],
            evidence=evidence,
        )
    return RuleEvaluation(
        rule_id=rule.rule_id,
        compliance_status=ComplianceStatus.REVIEW_REQUIRED,
        reason=evidence.reason + " Compliance is not evaluated.",
        missing_fields=[],
        evidence=evidence,
    )
