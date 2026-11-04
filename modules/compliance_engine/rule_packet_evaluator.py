"""Evaluate explicitly curated rule packets through a fixed gate sequence.

A later gate cannot pass after an earlier gate fails. condition_met records
that a curated expression matched. It creates a finding only when the packet
and the Module 4 decision both permit one.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ExtractedLabel

from .decision_index import current_decision
from .evidence import EvidenceLinkStatus, RuleEvidence, load_registry, resolve_evidence
from .fact_resolution import LabelFactResolution
from .legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS, ReviewerDecision, non_enforceable_reasons
from .rule_fact_requirements import RuleFactResult, resolve_rule_facts
from .rule_packets import (
    RulePacket,
    load_packet_index,
    load_rule_packet,
    load_rule_packets,
    packet_store_layout,
    superseded_packet_ids,
)
from .rules import EvidenceRetrievalCriteria, canonical_category
from .verification_gates import GateResult, evaluate_gates
from .verified_assessment import VerifiedAssessment, run_verified_assessment


class EvaluationOutcome(str, Enum):
    NOT_APPLICABLE = "not_applicable"
    NOT_VERIFIABLE = "not_verifiable"
    REVIEW_REQUIRED = "review_required"
    EVALUATION_BLOCKED = "evaluation_blocked"
    CONDITION_NOT_MET = "condition_not_met"
    CONDITION_MET = "condition_met"


class GateStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate: str
    passed: bool
    reason: str


class CuratedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    rule_id: str
    packet_id: str
    label_id: str
    description: str
    suggested_wording: str | None = None
    registry_id: str | None = None
    original_provision_id: str | None = None
    source_document_id: str | None = None
    source_url: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    legal_verification: str | None = None


class PacketEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str | None = None
    rule_id: str | None = None
    title: str | None = None
    version: str | None = None
    packet_status: str | None = None
    registry_id: str | None = None
    original_provision_id: str | None = None
    source_document_id: str | None = None
    source_document_name: str | None = None
    provision_number: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    source_url: str | None = None
    legal_verification: str | None = None
    outcome: EvaluationOutcome
    block_kind: str
    gates: list[GateStep] = Field(default_factory=list)
    fact_results: list[RuleFactResult] = Field(default_factory=list)
    finding: CuratedFinding | None = None
    reasons: list[str] = Field(default_factory=list)
    risk_category: str | None = None
    risk_rationale: str | None = None
    observation_text: str | None = None
    suggested_wording: str | None = None
    evidence_required: str | None = None
    priority_text: str | None = None
    human_review_required: bool = False
    existing_declaration: str | None = None


class CuratedRuleAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    file_name: str
    product_name: str | None = None
    product_category: str | None = None
    extraction_timestamp: datetime
    limitations: list[str] = Field(default_factory=list)
    verified: VerifiedAssessment | None = None
    evaluations: list[PacketEvaluation] = Field(default_factory=list)
    findings: list[CuratedFinding] = Field(default_factory=list)


_GATE_ORDER = (
    "packet_exists",
    "packet_current",
    "evidence_linked",
    "reviewer_decision_exists",
    "decision_accepted",
    "eligible_for_assessment",
    "applicability_resolved",
    "required_facts_resolved",
    "exemptions_resolved",
    "blockers_resolved",
    "condition_evaluated",
    "finding_permitted",
)


def evaluate_rule_packets(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    registry_path: Path | None = None,
    curated_legal_path: Path | None = None,
    rule_packet_path: Path | None = None,
) -> CuratedRuleAssessment:
    """Run Module 4, then evaluate only the current curated packets."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("evaluate_rule_packets expects an ExtractedLabel")
    verified = run_verified_assessment(
        label,
        extraction_data,
        product_category,
        registry_path,
        curated_legal_path,
    )
    layout = packet_store_layout(rule_packet_path)
    index = load_packet_index(layout.root)
    stored = load_rule_packets(layout.root)
    replaced = superseded_packet_ids(stored)
    registry, load_error = load_registry(registry_path)
    category, category_known = _category(product_category, label)
    blocked = set(non_enforceable_reasons(curated_legal_path))
    evaluations = []
    for entry in index.entries:
        path = layout.packets / entry.rule_id / f"{entry.version}.json"
        packet = load_rule_packet(path) if path.is_file() else None
        current = packet is not None and packet.packet_id not in replaced and packet.packet_id == entry.packet_id
        decision = None
        if packet is not None and current:
            found = current_decision(packet.registry_id, curated_legal_path)
            if found is not None and found.decision_id in packet.reviewer_decision_ids:
                decision = found
        evidence = _evidence(packet, registry, load_error) if packet is not None else None
        facts = (
            resolve_rule_facts(packet.required_facts, verified.module3.fact_resolution, category)
            if packet is not None
            else []
        )
        decision_gate = evaluate_gates(
            decision,
            current_decision_id=decision.decision_id if decision is not None else None,
            superseded=False,
            non_enforceable_ids=blocked,
        )
        evaluations.append(trace_rule_packet(
            packet,
            label_id=label.label_id,
            current=current,
            evidence=evidence,
            decision=decision,
            decision_gate=decision_gate,
            category=category,
            category_known=category_known,
            fact_results=facts,
            non_enforceable_ids=blocked,
        ))
    findings = [item.finding for item in evaluations if item.finding is not None]
    return CuratedRuleAssessment(
        label_id=label.label_id,
        file_name=label.file_name,
        product_name=label.product_name,
        product_category=product_category or label.product_category,
        extraction_timestamp=label.extraction_timestamp,
        limitations=list(verified.limitations),
        verified=verified,
        evaluations=evaluations,
        findings=findings,
    )


def trace_rule_packet(
    packet: RulePacket | None,
    *,
    label_id: str,
    current: bool,
    evidence: RuleEvidence | None,
    decision: ReviewerDecision | None,
    decision_gate: GateResult | None,
    category: str | None,
    category_known: bool,
    fact_results: list[RuleFactResult],
    non_enforceable_ids: set[str] | None = None,
) -> PacketEvaluation:
    """Apply the gate sequence to one packet without reading a store."""
    blocked = non_enforceable_ids if non_enforceable_ids is not None else set(NON_ENFORCEABLE_REGISTRY_IDS)
    steps: list[GateStep] = []
    outcome = EvaluationOutcome.EVALUATION_BLOCKED
    block_kind = "missing_packet"
    finding = None
    stopped = False

    def add(gate: str, passed: bool, reason: str) -> bool:
        steps.append(GateStep(gate=gate, passed=passed, reason=reason))
        return passed

    if not add("packet_exists", packet is not None, "A rule packet is available." if packet else "No rule packet is available."):
        stopped = True
        block_kind = "missing_packet"
    elif not add("packet_current", current, "The packet is the current version." if current else "The packet is not the current version."):
        stopped = True
        block_kind = "not_current"
    else:
        linked = _linked(packet, evidence)
        if not add("evidence_linked", linked, "Exact registry evidence is linked." if linked else "Exact registry evidence is not linked."):
            stopped = True
            outcome = EvaluationOutcome.NOT_VERIFIABLE
            block_kind = "missing_link"
        elif decision is None or decision_gate is None:
            add("reviewer_decision_exists", False, "No current reviewer decision named by the packet is available.")
            stopped = True
            block_kind = "missing_decision"
        elif not add("reviewer_decision_exists", True, "The current reviewer decision named by the packet is available."):
            stopped = True
        elif not decision_gate.decision_accepted:
            add("decision_accepted", False, "The reviewer decision is not accepted.")
            stopped = True
            block_kind = "rejected_decision" if decision.decision_status.value == "rejected" else "missing_decision"
        elif not add("decision_accepted", True, "The reviewer decision is accepted."):
            stopped = True
        else:
            eligible = packet.eligible_for_assessment and decision_gate.eligible_for_assessment
            if not add(
                "eligible_for_assessment",
                eligible,
                "The packet and the decision are eligible for assessment." if eligible else "The packet or the decision is not eligible for assessment.",
            ):
                stopped = True
                block_kind = "not_eligible"
            elif not category_known:
                add("applicability_resolved", False, "The product category is unknown.")
                stopped = True
                outcome = EvaluationOutcome.NOT_VERIFIABLE
                block_kind = "category_unknown"
            elif category in packet.applicability.not_applicable_categories or category not in packet.applicability.applicable_categories:
                add("applicability_resolved", True, "The product category is outside this packet's scope.")
                stopped = True
                outcome = EvaluationOutcome.NOT_APPLICABLE
                block_kind = "out_of_scope"
            elif not add("applicability_resolved", True, "The product category is inside this packet's scope."):
                stopped = True
            elif any(item.blocking_reason for item in fact_results):
                add("required_facts_resolved", False, "A required fact is unresolved or ambiguous.")
                stopped = True
                block_kind = "unresolved_fact"
            elif not add("required_facts_resolved", True, "The required facts are resolved."):
                stopped = True
            else:
                exemption_kind = _exemption_kind(packet)
                if exemption_kind == "applies":
                    add("exemptions_resolved", True, "A curated exemption applies, so the rule is not applicable.")
                    stopped = True
                    outcome = EvaluationOutcome.NOT_APPLICABLE
                    block_kind = "out_of_scope"
                elif exemption_kind == "unresolved":
                    add("exemptions_resolved", False, "A curated exemption, proviso, or dependency is unresolved.")
                    stopped = True
                    block_kind = "unresolved_exemption"
                elif not add("exemptions_resolved", True, "Curated exemptions, provisos, and dependencies are resolved."):
                    stopped = True
                elif packet.human_review_required or _human_blocker(packet):
                    add("blockers_resolved", False, "The packet requires human review.")
                    stopped = True
                    outcome = EvaluationOutcome.REVIEW_REQUIRED
                    block_kind = "human_review"
                elif _plain_blocker(packet):
                    add("blockers_resolved", False, "A curated blocker is unresolved.")
                    stopped = True
                    block_kind = "unresolved_exemption"
                elif not add("blockers_resolved", True, "Curated blockers are resolved."):
                    stopped = True
                else:
                    matched, condition_reason = _condition(packet, fact_results)
                    if matched is None:
                        add("condition_evaluated", False, condition_reason)
                        stopped = True
                        outcome = EvaluationOutcome.EVALUATION_BLOCKED
                        block_kind = "not_eligible"
                    elif not matched:
                        add("condition_evaluated", True, condition_reason)
                        add("finding_permitted", False, "The curated condition did not match.")
                        outcome = EvaluationOutcome.CONDITION_NOT_MET
                        block_kind = "condition_not_met"
                    else:
                        add("condition_evaluated", True, condition_reason)
                        outcome = EvaluationOutcome.CONDITION_MET
                        block_kind = "condition_met"
                        permitted = _finding_permitted(packet, decision_gate, blocked) and packet.finding_when == "condition_met"
                        add(
                            "finding_permitted",
                            permitted,
                            "Finding permission was reached." if permitted else "Finding permission was not granted.",
                        )
                        if permitted:
                            finding = _finding(packet, evidence, label_id)
                            block_kind = "finding_created"
    if stopped:
        _close_remaining(steps)
    reasons = [step.reason for step in steps if not step.passed]
    if finding is not None:
        reasons.append("A curated finding was recorded. The workbook remains a presentation of the assessment.")
    return _evaluation(packet, evidence, outcome, block_kind, steps, fact_results, finding, reasons)


def _evaluation(packet, evidence, outcome, block_kind, steps, fact_results, finding, reasons) -> PacketEvaluation:
    declaration = _declaration(fact_results)
    return PacketEvaluation(
        packet_id=None if packet is None else packet.packet_id,
        rule_id=None if packet is None else packet.rule_id,
        title=None if packet is None else packet.title,
        version=None if packet is None else packet.version,
        packet_status=None if packet is None else packet.status.value,
        registry_id=None if packet is None else packet.registry_id,
        original_provision_id=None if packet is None else packet.original_provision_id,
        source_document_id=None if packet is None else packet.source_document_id,
        source_document_name=None if evidence is None else evidence.source_document_name,
        provision_number=None if packet is None else packet.provision_number,
        pdf_page_start=None if evidence is None else evidence.pdf_page_start,
        pdf_page_end=None if evidence is None else evidence.pdf_page_end,
        source_url=None if evidence is None else evidence.source_url,
        legal_verification=None if evidence is None else evidence.legal_verification,
        outcome=outcome,
        block_kind=block_kind,
        gates=steps,
        fact_results=fact_results,
        finding=finding,
        reasons=reasons,
        risk_category=None if packet is None or packet.risk_category is None else packet.risk_category.value,
        risk_rationale=None if packet is None else packet.risk_rationale,
        observation_text=None if packet is None else packet.observation_text,
        suggested_wording=None if packet is None else packet.suggested_wording,
        evidence_required=None if packet is None else packet.evidence_required,
        priority_text=None if packet is None else packet.priority_text,
        human_review_required=False if packet is None else packet.human_review_required,
        existing_declaration=declaration,
    )


def _close_remaining(steps: list[GateStep]) -> None:
    seen = {step.gate for step in steps}
    for gate in _GATE_ORDER:
        if gate not in seen:
            steps.append(GateStep(gate=gate, passed=False, reason="An earlier gate did not pass."))


def _linked(packet: RulePacket, evidence: RuleEvidence | None) -> bool:
    return bool(
        evidence is not None
        and evidence.evidence_status == EvidenceLinkStatus.LINKED
        and evidence.registry_id == packet.registry_id
        and evidence.original_provision_id == packet.original_provision_id
        and evidence.source_document_id == packet.source_document_id
    )


def _exemption_kind(packet: RulePacket) -> str:
    rows = [
        item for item in [*packet.exemptions, *packet.related_context]
        if item.reference_role.value in {"exemption", "proviso", "dependency"}
    ]
    if any(item.resolution_status.value == "resolved_applies" for item in rows):
        return "applies"
    if any(item.resolution_status.value == "unresolved" for item in rows):
        return "unresolved"
    return "clear"


def _human_blocker(packet: RulePacket) -> bool:
    return any(
        blocker.requires_human_review and blocker.resolution_status.value == "unresolved"
        for blocker in packet.blockers
    )


def _plain_blocker(packet: RulePacket) -> bool:
    return any(
        blocker.resolution_status.value == "unresolved" and not blocker.requires_human_review
        for blocker in packet.blockers
    )


def _condition(packet: RulePacket, fact_results: list[RuleFactResult]) -> tuple[bool | None, str]:
    condition = packet.condition
    if condition is None:
        return None, "No curated condition is available."
    match = next((item for item in fact_results if item.fact_name == condition.fact_name), None)
    if match is None or match.blocking_reason:
        return None, "The condition fact is not resolved."
    if condition.condition_kind == "fact_status_is":
        matched = match.state == condition.expected_status
    else:
        matched = str(match.value) == condition.expected_value
    if matched:
        return True, "The curated condition matched."
    return False, "The curated condition did not match."


def _finding_permitted(packet: RulePacket, decision_gate: GateResult, blocked: set[str]) -> bool:
    return bool(
        packet.finding_permitted
        and decision_gate.finding_permitted
        and packet.registry_id not in blocked
        and packet.registry_id not in NON_ENFORCEABLE_REGISTRY_IDS
    )


def _finding(packet: RulePacket, evidence: RuleEvidence | None, label_id: str) -> CuratedFinding:
    description = packet.observation_text or "The curated condition matched."
    return CuratedFinding(
        finding_id=f"finding-{packet.packet_id}-{label_id}",
        rule_id=packet.rule_id,
        packet_id=packet.packet_id,
        label_id=label_id,
        description=description,
        suggested_wording=packet.suggested_wording,
        registry_id=packet.registry_id,
        original_provision_id=packet.original_provision_id,
        source_document_id=packet.source_document_id,
        source_url=None if evidence is None else evidence.source_url,
        pdf_page_start=None if evidence is None else evidence.pdf_page_start,
        pdf_page_end=None if evidence is None else evidence.pdf_page_end,
        legal_verification=None if evidence is None else evidence.legal_verification,
    )


def _declaration(fact_results: list[RuleFactResult]) -> str:
    for item in fact_results:
        if item.state == "resolved" and item.value is not None:
            return str(item.value)
    return "Not available on the extracted label"


def _category(product_category: str | None, label: ExtractedLabel) -> tuple[str | None, bool]:
    raw = product_category if product_category is not None else label.product_category
    if raw is None or not str(raw).strip():
        return None, False
    category = canonical_category(raw)
    return category, category is not None


def _evidence(packet: RulePacket, registry, load_error: str | None) -> RuleEvidence:
    criteria = EvidenceRetrievalCriteria(
        document_id=packet.source_document_id,
        registry_id=packet.registry_id,
        original_provision_id=packet.original_provision_id,
    )
    return resolve_evidence(packet.rule_id, criteria, registry, load_error)
