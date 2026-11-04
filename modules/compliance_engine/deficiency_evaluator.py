"""Evaluate curated deficiency rules.

The evaluator reuses the Module 3.3 interpretation and the Module 3.4
assessment. It creates a finding only for an enabled rule whose exact
provision is linked, whose required facts and exemptions are resolved, and
whose stored legal verification is verified. Current evidence is not_verified,
so this layer does not assert a legal violation.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import (
    ApplicabilityStatus,
    ComplianceFinding,
    ComplianceStatus,
    DetectionStatus,
    EvidenceReference,
    ExtractedLabel,
)

from .checks import CheckResult
from .compliance_checks import evaluate_compliance_checks
from .deficiency_rules import DEFICIENCY_RULES, DeficiencyRule
from .evidence import EvidenceLinkStatus, RuleEvidence
from .label_interpretation import NameStatus, interpret_label


class DeficiencyRuleEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    enabled: bool
    finding_permitted: bool
    check_result: CheckResult
    compliance_status: ComplianceStatus
    reason: str
    evidence_status: EvidenceLinkStatus
    registry_id: str | None = None
    original_provision_id: str | None = None
    provision_number: str | None = None
    source_document_id: str | None = None
    source_document_name: str | None = None
    provision_text: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    source_url: str | None = None
    legal_verification: str | None = None
    finding: ComplianceFinding | None = None


class DeficiencyEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    applicability_status: ApplicabilityStatus
    evaluations: list[DeficiencyRuleEvaluation] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


class _ConditionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: str
    facts_available: bool
    exemptions_resolved: bool
    reason: str


def evaluate_deficiency_rules(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    registry_path: Path | None = None,
    *,
    rules: tuple[DeficiencyRule, ...] | None = None,
) -> DeficiencyEvaluationResult:
    """Assess the curated deficiency catalog for one label."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_deficiency_rules expects an ExtractedLabel")
    interpretation = interpret_label(label, extraction_data)
    assessment = evaluate_compliance_checks(
        label,
        extraction_data,
        product_category,
        registry_path=registry_path,
    )
    checks = {item.rule_id: item for item in assessment.checks}
    catalog = DEFICIENCY_RULES if rules is None else rules
    evaluations = [
        _evaluate_rule(rule, interpretation, assessment.applicability_status, checks.get(rule.assessment_rule_id))
        for rule in catalog
    ]
    return DeficiencyEvaluationResult(
        label_id=label.label_id,
        applicability_status=assessment.applicability_status,
        evaluations=evaluations,
        violation_findings=_unique_findings(evaluations),
    )


def _evaluate_rule(rule: DeficiencyRule, interpretation, scope, check) -> DeficiencyRuleEvaluation:
    evidence = check.evidence if check is not None else RuleEvidence(
        rule_id=rule.rule_id,
        evidence_status=EvidenceLinkStatus.PROVISION_NOT_LINKED,
        reason="No Module 3.4 assessment carries this provision reference. No provision was selected.",
    )
    decision = _CONDITIONS.get(rule.condition_id, _unknown_condition)(interpretation)
    finding = _finding(rule, label_id=interpretation.label_id, evidence=evidence, decision=decision)
    status, check_result = _status(scope, evidence, decision, finding)
    reason = decision.reason
    if scope == ApplicabilityStatus.OUT_OF_SCOPE:
        reason = "The product category is outside the initial scope. The deficiency rule was not applied."
    elif evidence.evidence_status != EvidenceLinkStatus.LINKED:
        reason = f"{evidence.reason} The missing reference was not recorded as a violation."
    if not rule.enabled and rule.disabled_reason:
        reason = f"{rule.disabled_reason} {reason}"
    if evidence.evidence_status == EvidenceLinkStatus.LINKED and evidence.legal_verification != "verified":
        reason = f"{reason} The linked provision remains not_verified, so this result is not a legal violation."
    return DeficiencyRuleEvaluation(
        rule_id=rule.rule_id,
        enabled=rule.enabled,
        finding_permitted=rule.finding_permitted,
        check_result=check_result,
        compliance_status=status,
        reason=reason,
        evidence_status=evidence.evidence_status,
        registry_id=evidence.registry_id,
        original_provision_id=evidence.original_provision_id,
        provision_number=evidence.provision_number,
        source_document_id=evidence.source_document_id,
        source_document_name=evidence.source_document_name,
        provision_text=evidence.provision_text,
        pdf_page_start=evidence.pdf_page_start,
        pdf_page_end=evidence.pdf_page_end,
        source_url=evidence.source_url,
        legal_verification=evidence.legal_verification,
        finding=finding,
    )


def _status(scope, evidence, decision: _ConditionDecision, finding: ComplianceFinding | None):
    if scope == ApplicabilityStatus.OUT_OF_SCOPE:
        return ComplianceStatus.NOT_APPLICABLE, CheckResult.NOT_APPLICABLE
    if evidence.evidence_status != EvidenceLinkStatus.LINKED or not decision.facts_available:
        return ComplianceStatus.NOT_VERIFIABLE, CheckResult.NOT_VERIFIABLE
    if decision.outcome == "not_deficient" and decision.exemptions_resolved:
        return ComplianceStatus.NOT_APPLICABLE, CheckResult.NOT_APPLICABLE
    if finding is not None and finding.compliance_status == ComplianceStatus.NON_COMPLIANT:
        return ComplianceStatus.NON_COMPLIANT, CheckResult.REVIEW_REQUIRED
    return ComplianceStatus.REVIEW_REQUIRED, CheckResult.REVIEW_REQUIRED


def _finding(rule: DeficiencyRule, *, label_id: str, evidence: RuleEvidence, decision: _ConditionDecision) -> ComplianceFinding | None:
    if not _can_create_finding(rule, evidence, decision):
        return None
    text = evidence.provision_text or ""
    return ComplianceFinding(
        finding_id=f"deficiency:{label_id}:{rule.rule_id}",
        label_id=label_id,
        detection_status=DetectionStatus.DETECTED,
        compliance_status=ComplianceStatus.NON_COMPLIANT,
        rule_id=rule.rule_id,
        violation_description=(
            f"{rule.title} met its curated condition. "
            f"Provision {evidence.original_provision_id} was linked and its legal verification is verified."
        ),
        correction_required=False,
        evidence=[
            EvidenceReference(
                evidence_id=evidence.registry_id or rule.rule_id,
                provision_id=evidence.original_provision_id or "",
                document_id=evidence.source_document_id or "",
                exact_legal_text=text,
                page_number=evidence.pdf_page_start,
                source_file_path=evidence.local_source_path,
                source_url=evidence.source_url,
                verification_status=evidence.legal_verification or "not_verified",
            )
        ],
        verification_notes=decision.reason,
    )


def _can_create_finding(rule: DeficiencyRule, evidence: RuleEvidence, decision: _ConditionDecision) -> bool:
    return bool(
        rule.enabled
        and rule.finding_permitted
        and decision.outcome == "deficient"
        and decision.facts_available
        and decision.exemptions_resolved
        and evidence.evidence_status == EvidenceLinkStatus.LINKED
        and evidence.registry_id
        and evidence.original_provision_id
        and evidence.legal_verification == "verified"
    )


def _unique_findings(evaluations: list[DeficiencyRuleEvaluation]) -> list[ComplianceFinding]:
    findings = []
    seen = set()
    for evaluation in evaluations:
        finding = evaluation.finding
        if finding is None or finding.finding_id in seen:
            continue
        seen.add(finding.finding_id)
        findings.append(finding)
    return findings


def _unknown_condition(interpretation) -> _ConditionDecision:
    return _ConditionDecision(
        outcome="unresolved",
        facts_available=False,
        exemptions_resolved=False,
        reason="No testable deficiency condition is registered for this rule. No finding was created.",
    )


def _food_name(interpretation) -> _ConditionDecision:
    if interpretation.product_name.status == NameStatus.UNAVAILABLE:
        return _ConditionDecision(
            outcome="unresolved",
            facts_available=False,
            exemptions_resolved=False,
            reason=(
                "No unambiguous product name was available. The name-of-food clause also requires the true nature "
                "of the food and front-of-pack placement. Those facts were not evaluated, and the absence was not recorded as a violation."
            ),
        )
    return _ConditionDecision(
        outcome="unresolved",
        facts_available=True,
        exemptions_resolved=False,
        reason=(
            "A product name was extracted. The clause still requires that name to indicate the true nature of the food "
            "and to appear on the front of the pack. Those conditions were not decided, so no deficiency was created."
        ),
    )


def _ingredients(interpretation) -> _ConditionDecision:
    available = any(item.original_text.strip() for item in interpretation.ingredients.declarations)
    if interpretation.ingredients.legal_exemption_applied is True:
        return _ConditionDecision(
            outcome="not_deficient",
            facts_available=True,
            exemptions_resolved=True,
            reason=(
                "The interpretation explicitly applied the single-ingredient exemption in the clause. "
                "No deficiency was created."
            ),
        )
    if not available:
        return _ConditionDecision(
            outcome="unresolved",
            facts_available=False,
            exemptions_resolved=False,
            reason=(
                "No ingredient declaration was extracted. The clause exempts single ingredient foods, and that exemption "
                "was not resolved. The absence was not recorded as a violation."
            ),
        )
    return _ConditionDecision(
        outcome="unresolved",
        facts_available=True,
        exemptions_resolved=False,
        reason=(
            "An ingredient declaration was extracted. The clause applies except for single ingredient foods. "
            "A single-ingredient candidate is not that exemption, and legal_exemption_applied remains false. "
            "No deficiency was created."
        ),
    )


def _nutrition(interpretation) -> _ConditionDecision:
    structured = interpretation.nutrition.structured_rows_available and bool(interpretation.nutrition.tables)
    if not structured:
        return _ConditionDecision(
            outcome="unresolved",
            facts_available=False,
            exemptions_resolved=False,
            reason=(
                "Structured nutrition rows were unavailable. The clause requires a specified nutrient declaration "
                "per 100 g or 100 ml or per consumption pack and per serve percentage of RDA. "
                "Flattened text was not treated as that declaration and was not recorded as a violation."
            ),
        )
    return _ConditionDecision(
        outcome="unresolved",
        facts_available=True,
        exemptions_resolved=False,
        reason=(
            "Structured nutrition rows were extracted. Their presence does not show that the declaration meets "
            "the nutrient, basis, and RDA conditions in the clause. No deficiency was created."
        ),
    )


_CONDITIONS = {
    "food_name": _food_name,
    "ingredient_list": _ingredients,
    "nutrition_information": _nutrition,
}
