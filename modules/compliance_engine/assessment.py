"""Orchestrate the Module 3 assessment without adding a legal verdict.

Each section is the public result of an existing layer. Violation findings are
copied from those results and are not created here.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ApplicabilityStatus, ComplianceFinding, ExtractedLabel

from .analyzer import ApplicabilityResult, analyze
from .checks import CheckResult
from .compliance_checks import ComplianceCheckResult, evaluate_compliance_checks
from .deficiency_evaluator import DeficiencyEvaluationResult, evaluate_deficiency_rules
from .evaluator import EvidenceEvaluationResult, evaluate_rules
from .fact_resolution import LabelFactResolution, resolve_label_facts
from .label_facts import LabelFacts, extract_label_facts
from .label_interpretation import LabelInterpretation, interpret_label
from .rule_readiness import ReadinessStatus, RuleReadinessResult, evaluate_rule_readiness


ASSESSMENT_VERSION = "3.8"


class BlockedRuleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    blockers: list[str] = Field(default_factory=list)


class AssessmentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applicability_status: ApplicabilityStatus
    selected_rules: list[str] = Field(default_factory=list)
    not_verifiable_rules: list[str] = Field(default_factory=list)
    review_required_checks: list[str] = Field(default_factory=list)
    not_verifiable_checks: list[str] = Field(default_factory=list)
    readiness_by_rule: dict[str, ReadinessStatus] = Field(default_factory=dict)
    blocked_rules: list[BlockedRuleSummary] = Field(default_factory=list)
    violation_finding_count: int


class ComplianceAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment_version: str
    label_id: str
    file_name: str
    applicability: ApplicabilityResult
    interpretation: LabelInterpretation
    compliance_checks: ComplianceCheckResult
    facts: LabelFacts
    fact_resolution: LabelFactResolution
    rule_evidence: EvidenceEvaluationResult
    deficiency_evaluation: DeficiencyEvaluationResult
    rule_readiness: RuleReadinessResult
    summary: AssessmentSummary
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


def run_compliance_assessment(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    registry_path: Path | None = None,
) -> ComplianceAssessment:
    """Run the Module 3 layers and return one assessment."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("run_compliance_assessment expects an ExtractedLabel")
    applicability = analyze(label, product_category=product_category)
    rule_evidence = evaluate_rules(label, applicability, registry_path)
    interpretation = interpret_label(label, extraction_data)
    compliance_checks = evaluate_compliance_checks(
        label,
        extraction_data,
        product_category,
        registry_path=registry_path,
    )
    facts = extract_label_facts(label, extraction_data)
    fact_resolution = resolve_label_facts(label, extraction_data)
    deficiency_evaluation = evaluate_deficiency_rules(
        label,
        extraction_data,
        product_category,
        registry_path,
    )
    rule_readiness = evaluate_rule_readiness(
        label,
        extraction_data,
        product_category,
        registry_path,
    )
    violation_findings = _findings(
        applicability.violation_findings,
        rule_evidence.violation_findings,
        compliance_checks.violation_findings,
        deficiency_evaluation.violation_findings,
        rule_readiness.violation_findings,
    )
    return ComplianceAssessment(
        assessment_version=ASSESSMENT_VERSION,
        label_id=label.label_id,
        file_name=label.file_name,
        applicability=applicability,
        interpretation=interpretation,
        compliance_checks=compliance_checks,
        facts=facts,
        fact_resolution=fact_resolution,
        rule_evidence=rule_evidence,
        deficiency_evaluation=deficiency_evaluation,
        rule_readiness=rule_readiness,
        summary=_summary(applicability, compliance_checks, rule_readiness, len(violation_findings)),
        violation_findings=violation_findings,
    )


def _summary(applicability, checks, readiness, finding_count: int) -> AssessmentSummary:
    blocked = []
    for rule in readiness.rules:
        if rule.readiness_status != ReadinessStatus.BLOCKED:
            continue
        blocked.append(BlockedRuleSummary(
            rule_id=rule.rule_id,
            blockers=[blocker.code for blocker in rule.blockers],
        ))
    return AssessmentSummary(
        applicability_status=applicability.applicability_status,
        selected_rules=[rule.rule_id for rule in applicability.selected_rules],
        not_verifiable_rules=[rule.rule_id for rule in applicability.not_verifiable_rules],
        review_required_checks=[
            check.rule_id for check in checks.checks if check.check_result == CheckResult.REVIEW_REQUIRED
        ],
        not_verifiable_checks=[
            check.rule_id for check in checks.checks if check.check_result == CheckResult.NOT_VERIFIABLE
        ],
        readiness_by_rule={rule.rule_id: rule.readiness_status for rule in readiness.rules},
        blocked_rules=blocked,
        violation_finding_count=finding_count,
    )


def _findings(*groups: list[ComplianceFinding]) -> list[ComplianceFinding]:
    findings = []
    seen = set()
    for group in groups:
        for finding in group:
            if finding.finding_id in seen:
                continue
            seen.add(finding.finding_id)
            findings.append(finding)
    return findings
