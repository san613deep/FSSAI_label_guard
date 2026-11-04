"""Prepare a provision for human review without enabling a production finding.

The audit reads records the caller already loaded. It does not open the
evidence registry, record a reviewer decision, or commit a production packet.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    ReviewerDecision,
)
from .rule_candidates import (
    CandidateStatus,
    RuleCandidate,
    default_curated_rule_packet_path,
    discover_rule_candidates,
)
from .rule_packets import (
    PacketApplicability,
    PacketCondition,
    PacketEvidenceReference,
    PacketStatus,
    RiskCategory,
    RulePacket,
    record_rule_packet,
)


KNOWN_FACT_RESOLVERS = frozenset({
    "product_name",
    "true_nature",
    "front_of_pack",
    "ingredient_declaration",
    "single_ingredient_exemption",
    "structured_nutrition_rows",
    "specified_nutrient_declaration",
})

_STRUCTURED_TYPES = frozenset({"clause", "sub_clause", "definition"})

_PACKET_STATUS = {
    DecisionStatus.ACCEPTED: PacketStatus.ACCEPTED,
    DecisionStatus.REJECTED: PacketStatus.REJECTED,
    DecisionStatus.SUPERSEDED: PacketStatus.SUPERSEDED,
    DecisionStatus.NEEDS_ADDITIONAL_REVIEW: PacketStatus.NEEDS_ADDITIONAL_REVIEW,
    DecisionStatus.PENDING_REVIEW: PacketStatus.DRAFT,
}


class AuditDisposition(str, Enum):
    SUITABLE_FOR_FURTHER_REVIEW = "suitable_for_further_review"
    BLOCKED = "blocked"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    REQUIRES_HUMAN_LEGAL_REVIEW = "requires_human_legal_review"


class CandidateAudit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str
    candidate_status: CandidateStatus
    disposition: AuditDisposition
    reason: str
    blockers: list[str] = Field(default_factory=list)
    enforceable: bool = False
    finding_permitted: bool = False


class FactNeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_name: str
    availability: str


class RuleSpecification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str
    original_provision_id: str | None = None
    provision_number: str | None = None
    source_document_id: str | None = None
    provision_text: str | None = None
    required_facts: list[FactNeed] = Field(default_factory=list)
    applicability_note: str
    exemptions: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    fact_gaps: list[FactNeed] = Field(default_factory=list)


class ReviewPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str
    provision_text: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    source_url: str | None = None
    checksum_sha256: str | None = None
    legal_verification: str | None = None
    evidence_type: str | None = None
    related_amendments: list = Field(default_factory=list)
    conflicts: list = Field(default_factory=list)
    related_comparisons: list = Field(default_factory=list)
    disposition: AuditDisposition
    notice: str


def audit_candidate(
    record: dict,
    candidate: RuleCandidate | None,
    non_enforceable_ids: set[str],
) -> CandidateAudit:
    """Classify one record for human review. The result is not a legal verification."""
    registry_id = str(record.get("registry_id") or "")
    status = candidate.candidate_status if candidate is not None else CandidateStatus.NOT_SUITABLE_FOR_AUTOMATION
    disposition, reason, blockers = _disposition(record, registry_id, non_enforceable_ids)
    return CandidateAudit(
        registry_id=registry_id,
        candidate_status=status,
        disposition=disposition,
        reason=reason,
        blockers=blockers,
    )


def audit_records(records: list[dict], non_enforceable_ids: set[str] | None = None) -> list[CandidateAudit]:
    """Audit caller-supplied records. The evidence registry is not opened."""
    blocked = set(NON_ENFORCEABLE_REGISTRY_IDS if non_enforceable_ids is None else non_enforceable_ids)
    candidates = {item.registry_id: item for item in discover_rule_candidates(records)}
    audits = [
        audit_candidate(record, candidates.get(str(record.get("registry_id") or "")), blocked)
        for record in records
    ]
    return sorted(audits, key=lambda item: item.registry_id)


def build_rule_specification(
    record: dict,
    audit: CandidateAudit,
    *,
    required_facts: list[str] | None = None,
    exemptions: list[str] | None = None,
    dependencies: list[str] | None = None,
) -> RuleSpecification:
    """Describe the facts a later rule would need. A gap is not a violation."""
    needs = [_fact_need(name) for name in required_facts or []]
    return RuleSpecification(
        registry_id=audit.registry_id,
        original_provision_id=record.get("original_provision_id"),
        provision_number=None if record.get("provision_number") is None else str(record.get("provision_number")),
        source_document_id=record.get("source_document_id"),
        provision_text=None if record.get("text") is None else str(record.get("text")),
        required_facts=needs,
        applicability_note=(
            "Applicability is unresolved until a human sets categories. "
            f"The audit disposition is {audit.disposition.value}."
        ),
        exemptions=list(exemptions or []),
        dependencies=list(dependencies or []),
        fact_gaps=[item for item in needs if item.availability == "no_resolver"],
    )


def build_review_package(record: dict, audit: CandidateAudit, specification: RuleSpecification) -> ReviewPackage:
    """Copy stored trace fields for a human reviewer. This does not record a decision."""
    del specification
    verification = record.get("legal_verification") or "not_verified"
    return ReviewPackage(
        registry_id=audit.registry_id,
        provision_text=None if record.get("text") is None else str(record.get("text")),
        pdf_page_start=record.get("pdf_page_start"),
        pdf_page_end=record.get("pdf_page_end"),
        source_url=record.get("source_url"),
        checksum_sha256=record.get("checksum_sha256"),
        legal_verification=verification,
        evidence_type=record.get("evidence_type"),
        related_amendments=list(record.get("related_amendments") or []),
        conflicts=list(record.get("conflicts") or []),
        related_comparisons=list(record.get("related_comparisons") or []),
        disposition=audit.disposition,
        notice=(
            "Compendium comparisons are reference evidence. "
            f"Stored legal verification {verification} was not upgraded."
        ),
    )


def prepare_rule_packet(
    specification: RuleSpecification,
    decision: ReviewerDecision | None,
    *,
    rule_id: str,
    version: str = "1",
    applicable_categories: list[str] | None = None,
    not_applicable_categories: list[str] | None = None,
    risk_category: RiskCategory | None = None,
    suggested_wording: str | None = None,
    condition: PacketCondition | None = None,
) -> RulePacket:
    """Build a packet from an explicit decision. This function does not write a store."""
    if decision is None:
        raise ValueError("A reviewer decision is required before a rule packet can be prepared.")
    if decision.registry_id != specification.registry_id:
        raise ValueError("The decision and the specification must identify the same provision.")
    if decision.registry_id == SYNTHETIC_REGISTRY_ID:
        raise ValueError("The synthetic test provision cannot be prepared as a production rule.")
    if decision.finding_permitted and not decision.eligible_for_assessment:
        raise ValueError("A finding cannot be permitted when the decision is not eligible for assessment.")
    if decision.finding_permitted and decision.registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        raise ValueError("This provision is non-enforceable. The packet cannot permit a finding.")
    eligible = decision.decision_status == DecisionStatus.ACCEPTED and decision.eligible_for_assessment
    finding = eligible and decision.finding_permitted
    original = specification.original_provision_id or decision.original_provision_id
    return RulePacket(
        packet_id=f"{rule_id}--{version}",
        rule_id=rule_id,
        title=rule_id,
        description=specification.applicability_note,
        version=version,
        status=_PACKET_STATUS[decision.decision_status],
        registry_id=decision.registry_id,
        original_provision_id=original,
        source_document_id=specification.source_document_id or "unspecified-source",
        provision_number=specification.provision_number,
        evidence_references=[PacketEvidenceReference(
            evidence_role="original_gazette",
            registry_id=decision.registry_id,
            source_document_id=specification.source_document_id,
        )],
        applicability=PacketApplicability(
            applicable_categories=list(applicable_categories or []),
            not_applicable_categories=list(not_applicable_categories or []),
        ),
        required_facts=[],
        eligible_for_assessment=eligible,
        finding_permitted=finding,
        finding_when="condition_met" if finding else None,
        condition=condition,
        reviewer_decision_ids=[decision.decision_id],
        created_by=decision.reviewer,
        created_at=decision.reviewed_at,
        risk_category=risk_category,
        suggested_wording=suggested_wording,
    )


def commit_rule_packet(store_path: Path, packet: RulePacket, *, allow_production: bool = False) -> Path:
    """Write a packet through the existing store. Production remains closed by default."""
    if not allow_production and Path(store_path).resolve() == default_curated_rule_packet_path().resolve():
        raise ValueError("Production rule packets are not committed by onboarding.")
    return record_rule_packet(store_path, packet)


def _disposition(record: dict, registry_id: str, non_enforceable_ids: set[str]) -> tuple[AuditDisposition, str, list[str]]:
    text = record.get("text")
    evidence = record.get("evidence_type")
    reference = bool(record.get("is_reference_evidence") or evidence == "compendium_reference")
    if not registry_id or text is None or not str(text).strip():
        reason = "The provision identity or text is missing. This candidate is not enforceable."
        return AuditDisposition.INSUFFICIENT_EVIDENCE, reason, [reason]
    if not reference and evidence != "gazette_provision":
        reason = "Original gazette evidence is not available. This candidate is not enforceable."
        return AuditDisposition.INSUFFICIENT_EVIDENCE, reason, [reason]
    if record.get("provision_type") not in _STRUCTURED_TYPES:
        reason = "The provision type is not a clause, subclause, or definition. This candidate is not enforceable."
        return AuditDisposition.INSUFFICIENT_EVIDENCE, reason, [reason]
    if registry_id in non_enforceable_ids:
        reason = non_enforceable_ids.get(registry_id) if isinstance(non_enforceable_ids, dict) else None
        if not reason:
            reason = NON_ENFORCEABLE_REGISTRY_IDS.get(
                registry_id,
                "This provision is explicitly non-enforceable.",
            )
        return AuditDisposition.BLOCKED, reason, [reason]
    if reference:
        reason = "Compendium reference evidence is not original gazette evidence. This candidate is not enforceable."
        return AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW, reason, [reason]
    if record.get("conflicts") or record.get("related_amendments") or record.get("unresolved_status"):
        reason = "The record has unresolved conflicts, amendments, or status. This candidate is not enforceable."
        return AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW, reason, [reason]
    verification = record.get("legal_verification") or "not_verified"
    reason = (
        f"Stored legal verification is {verification}. "
        "This candidate is suitable for further review and is not enforceable."
    )
    return AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW, reason, []


def _fact_need(fact_name: str) -> FactNeed:
    if fact_name in KNOWN_FACT_RESOLVERS:
        return FactNeed(fact_name=fact_name, availability="resolver_exists")
    return FactNeed(fact_name=fact_name, availability="no_resolver")
