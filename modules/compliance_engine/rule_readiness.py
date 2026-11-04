"""Decide whether a deficiency rule has the information a later evaluation would need.

The gate reuses applicability, registry evidence, and resolved label facts.
It does not create a finding or a legal verdict. A structurally ready rule can
still be blocked from a deficiency finding while its provision is not_verified.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ApplicabilityStatus, ComplianceFinding, ExtractedLabel

from .analyzer import analyze
from .deficiency_rules import DEFICIENCY_RULES, DeficiencyRule
from .evidence import EvidenceLinkStatus, RuleEvidence, load_registry, resolve_evidence
from .fact_resolution import LabelFactResolution, ResolutionStatus, resolve_label_facts
from .rules import EvidenceRetrievalCriteria


class ReadinessStatus(str, Enum):
    READY_FOR_FUTURE_EVALUATION = "ready_for_future_evaluation"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


class RequiredFactReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_id: str
    status: ResolutionStatus
    reason: str


class ReadinessBlocker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    reason: str
    blocks_evaluation: bool
    blocks_finding: bool


class RuleReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    readiness_status: ReadinessStatus
    applicability_status: ApplicabilityStatus
    evidence_status: EvidenceLinkStatus
    legal_verification: str | None = None
    required_facts: list[RequiredFactReadiness] = Field(default_factory=list)
    blockers: list[ReadinessBlocker] = Field(default_factory=list)
    registry_id: str | None = None
    original_provision_id: str | None = None
    source_document_id: str | None = None


class RuleReadinessResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    applicability_status: ApplicabilityStatus
    product_category: str | None = None
    scope_reason: str
    rules: list[RuleReadiness] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)


_EVIDENCE_BLOCKERS = {
    EvidenceLinkStatus.PROVISION_NOT_LINKED: (
        "provision_not_linked",
        "No exact provision is linked, so the rule cannot be evaluated.",
    ),
    EvidenceLinkStatus.REFERENCE_NOT_FOUND: (
        "provision_reference_not_found",
        "The rule's provision reference was not found in the registry.",
    ),
    EvidenceLinkStatus.REGISTRY_UNAVAILABLE: (
        "registry_unavailable",
        "The provision registry is missing or unreadable.",
    ),
    EvidenceLinkStatus.AMBIGUOUS_PROVISION_LINK: (
        "ambiguous_provision_link",
        "More than one registry record matches the provision reference.",
    ),
}


def evaluate_rule_readiness(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    registry_path: Path | None = None,
) -> RuleReadinessResult:
    """Assess readiness for each curated deficiency rule."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_rule_readiness expects an ExtractedLabel")
    applicability = analyze(label, product_category=product_category)
    resolution = resolve_label_facts(label, extraction_data)
    index, load_error = load_registry(registry_path)
    rules = [
        _rule_readiness(rule, applicability, resolution, index, load_error)
        for rule in DEFICIENCY_RULES
    ]
    return RuleReadinessResult(
        label_id=label.label_id,
        applicability_status=applicability.applicability_status,
        product_category=applicability.product_category,
        scope_reason=applicability.scope_reason,
        rules=rules,
        violation_findings=[],
    )


def _rule_readiness(rule: DeficiencyRule, applicability, resolution: LabelFactResolution, index, load_error) -> RuleReadiness:
    evidence = _evidence(rule, index, load_error)
    rule_applicability = _rule_applicability(rule, applicability)
    facts = [_required_fact(fact_id, resolution) for fact_id in rule.required_facts]
    blockers = _blockers(rule, rule_applicability, evidence, facts)
    return RuleReadiness(
        rule_id=rule.rule_id,
        readiness_status=_status(rule_applicability, evidence, facts, blockers),
        applicability_status=rule_applicability,
        evidence_status=evidence.evidence_status,
        legal_verification=evidence.legal_verification,
        required_facts=facts,
        blockers=blockers,
        registry_id=evidence.registry_id,
        original_provision_id=evidence.original_provision_id,
        source_document_id=evidence.source_document_id,
    )


def _evidence(rule: DeficiencyRule, index, load_error: str | None) -> RuleEvidence:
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


def _rule_applicability(rule: DeficiencyRule, applicability) -> ApplicabilityStatus:
    status = applicability.applicability_status
    if status == ApplicabilityStatus.OUT_OF_SCOPE:
        return ApplicabilityStatus.OUT_OF_SCOPE
    if status == ApplicabilityStatus.UNKNOWN:
        return ApplicabilityStatus.UNKNOWN
    category = applicability.product_category
    if category not in rule.applicable_product_scope:
        return ApplicabilityStatus.OUT_OF_SCOPE
    return ApplicabilityStatus.IN_SCOPE


def _required_fact(fact_id: str, resolution: LabelFactResolution) -> RequiredFactReadiness:
    status, reason = _FACT_STATUS.get(fact_id, _unknown_fact)(resolution)
    return RequiredFactReadiness(fact_id=fact_id, status=status, reason=reason)


def _blockers(rule: DeficiencyRule, applicability, evidence: RuleEvidence, facts: list[RequiredFactReadiness]) -> list[ReadinessBlocker]:
    blockers = []
    if applicability == ApplicabilityStatus.UNKNOWN:
        blockers.append(_blocker(
            "category_unknown",
            "No product category was supplied, and none was taken from the extracted label.",
            blocks_evaluation=True,
        ))
    elif applicability == ApplicabilityStatus.OUT_OF_SCOPE:
        blockers.append(_blocker(
            "category_out_of_scope",
            "The product category is outside this rule's scope.",
            blocks_evaluation=True,
        ))
    if evidence.evidence_status != EvidenceLinkStatus.LINKED:
        code, reason = _EVIDENCE_BLOCKERS.get(
            evidence.evidence_status,
            ("provision_reference_not_found", evidence.reason),
        )
        blockers.append(_blocker(code, reason, blocks_evaluation=True))
    elif evidence.legal_verification != "verified":
        blockers.append(_blocker(
            "legal_verification_not_verified",
            "The linked provision remains not_verified. This blocks a deficiency finding and does not verify the provision.",
            blocks_evaluation=False,
            blocks_finding=True,
        ))
    if not rule.finding_permitted:
        blockers.append(_blocker(
            "deficiency_finding_not_enabled",
            "The rule is not enabled to create a deficiency finding.",
            blocks_evaluation=False,
            blocks_finding=True,
        ))
    for fact in facts:
        blocker = _FACT_BLOCKERS.get((fact.fact_id, fact.status))
        if blocker is not None:
            blockers.append(_blocker(blocker[0], blocker[1], blocks_evaluation=True))
    return blockers


def _status(applicability, evidence: RuleEvidence, facts, blockers: list[ReadinessBlocker]) -> ReadinessStatus:
    if applicability == ApplicabilityStatus.OUT_OF_SCOPE:
        return ReadinessStatus.NOT_APPLICABLE
    if any(blocker.blocks_evaluation for blocker in blockers):
        return ReadinessStatus.BLOCKED
    if evidence.evidence_status != EvidenceLinkStatus.LINKED:
        return ReadinessStatus.BLOCKED
    if any(fact.status != ResolutionStatus.RESOLVED for fact in facts):
        return ReadinessStatus.BLOCKED
    return ReadinessStatus.READY_FOR_FUTURE_EVALUATION


def _blocker(code: str, reason: str, *, blocks_evaluation: bool, blocks_finding: bool = True) -> ReadinessBlocker:
    return ReadinessBlocker(
        code=code,
        reason=reason,
        blocks_evaluation=blocks_evaluation,
        blocks_finding=blocks_finding,
    )


def _product_name(resolution: LabelFactResolution):
    status = resolution.product_name.resolution
    if status == ResolutionStatus.RESOLVED:
        return status, "The product name is confirmed."
    if status == ResolutionStatus.AMBIGUOUS:
        return status, "The product name is present but not confirmed."
    return status, "No unambiguous product name is available."


def _true_nature(resolution: LabelFactResolution):
    return ResolutionStatus.UNAVAILABLE, "The extracted name does not establish the true nature of the food."


def _front_of_pack(resolution: LabelFactResolution):
    status = resolution.product_name.front_of_pack_resolution
    if status == ResolutionStatus.RESOLVED:
        return status, "Front-of-pack placement was supplied on the product-name fact."
    return ResolutionStatus.UNAVAILABLE, "Front-of-pack placement cannot be determined from the available name facts."


def _ingredient_declaration(resolution: LabelFactResolution):
    status = resolution.ingredients.resolution
    if status == ResolutionStatus.RESOLVED:
        return status, "The ingredient declaration has a known top-level item count."
    if status == ResolutionStatus.AMBIGUOUS:
        return status, "An ingredient declaration is present, but its structure is ambiguous."
    return status, "No ingredient declaration is available."


def _single_ingredient_exemption(resolution: LabelFactResolution):
    if resolution.ingredients.legal_exemption_applied:
        return ResolutionStatus.RESOLVED, "The interpretation explicitly applied the single-ingredient exemption."
    return ResolutionStatus.UNAVAILABLE, "The single-ingredient exemption is unresolved. legal_exemption_applied remains false."


def _structured_nutrition(resolution: LabelFactResolution):
    status = resolution.nutrition.structure_resolution
    if status == ResolutionStatus.RESOLVED:
        return status, "A structured nutrition table with identified headers is available."
    if status == ResolutionStatus.AMBIGUOUS:
        return status, "A nutrition grid is present, but its structure is incomplete."
    return status, "Structured nutrition rows are unavailable."


def _specified_nutrients(resolution: LabelFactResolution):
    return (
        ResolutionStatus.UNAVAILABLE,
        "Header flags do not establish the specified nutrient declaration.",
    )


def _unknown_fact(resolution: LabelFactResolution):
    return ResolutionStatus.UNAVAILABLE, "This required fact has no readiness resolver."


_FACT_STATUS = {
    "product_name": _product_name,
    "true_nature": _true_nature,
    "front_of_pack": _front_of_pack,
    "ingredient_declaration": _ingredient_declaration,
    "single_ingredient_exemption": _single_ingredient_exemption,
    "structured_nutrition_rows": _structured_nutrition,
    "specified_nutrient_declaration": _specified_nutrients,
}

_FACT_BLOCKERS = {
    ("product_name", ResolutionStatus.UNAVAILABLE): (
        "product_name_unavailable",
        "The product name required by the rule is unavailable.",
    ),
    ("product_name", ResolutionStatus.AMBIGUOUS): (
        "product_name_ambiguous",
        "The product name required by the rule is ambiguous.",
    ),
    ("true_nature", ResolutionStatus.UNAVAILABLE): (
        "true_nature_unresolved",
        "The true nature of the food cannot be established from the extracted name.",
    ),
    ("true_nature", ResolutionStatus.AMBIGUOUS): (
        "true_nature_unresolved",
        "The true nature of the food is not reliably resolved.",
    ),
    ("front_of_pack", ResolutionStatus.UNAVAILABLE): (
        "front_of_pack_unavailable",
        "Front-of-pack placement is unavailable.",
    ),
    ("front_of_pack", ResolutionStatus.AMBIGUOUS): (
        "front_of_pack_unavailable",
        "Front-of-pack placement is ambiguous.",
    ),
    ("ingredient_declaration", ResolutionStatus.UNAVAILABLE): (
        "ingredient_declaration_unavailable",
        "The ingredient declaration is unavailable.",
    ),
    ("ingredient_declaration", ResolutionStatus.AMBIGUOUS): (
        "ingredient_declaration_ambiguous",
        "The ingredient declaration is ambiguous.",
    ),
    ("single_ingredient_exemption", ResolutionStatus.UNAVAILABLE): (
        "single_ingredient_exemption_unresolved",
        "The single-ingredient exemption remains unresolved.",
    ),
    ("single_ingredient_exemption", ResolutionStatus.AMBIGUOUS): (
        "single_ingredient_exemption_unresolved",
        "The single-ingredient exemption is ambiguous.",
    ),
    ("structured_nutrition_rows", ResolutionStatus.UNAVAILABLE): (
        "nutrition_structure_unavailable",
        "Structured nutrition rows are unavailable.",
    ),
    ("structured_nutrition_rows", ResolutionStatus.AMBIGUOUS): (
        "nutrition_structure_incomplete",
        "The nutrition table structure is incomplete.",
    ),
    ("specified_nutrient_declaration", ResolutionStatus.UNAVAILABLE): (
        "specified_nutrient_declaration_unresolved",
        "The specified nutrient declaration cannot be established.",
    ),
    ("specified_nutrient_declaration", ResolutionStatus.AMBIGUOUS): (
        "specified_nutrient_declaration_unresolved",
        "The specified nutrient declaration is ambiguous.",
    ),
}
