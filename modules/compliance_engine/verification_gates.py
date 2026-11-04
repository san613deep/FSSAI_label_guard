"""Decide whether a reviewer decision may be used in an assessment.

Acceptance, eligibility, and finding permission are separate. None of them
changes the evidence registry or creates a compliance finding.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    EvidenceRole,
    ReviewerDecision,
)


class GateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str | None = None
    decision_id: str | None = None
    evidence_available: bool
    reviewer_decision_available: bool
    decision_accepted: bool
    eligible_for_assessment: bool
    finding_permitted: bool
    reasons: list[str] = Field(default_factory=list)


def evaluate_gates(
    decision: ReviewerDecision | None,
    *,
    current_decision_id: str | None,
    superseded: bool,
    non_enforceable_ids: set[str],
) -> GateResult:
    if decision is None:
        return GateResult(
            evidence_available=False,
            reviewer_decision_available=False,
            decision_accepted=False,
            eligible_for_assessment=False,
            finding_permitted=False,
            reasons=["No reviewer decision is available."],
        )
    reasons = []
    exact = decision.registry_id == f"provision:{decision.original_provision_id}"
    gazette = any(
        item.evidence_role == EvidenceRole.ORIGINAL_GAZETTE and item.registry_id == decision.registry_id
        for item in decision.source_evidence
    )
    evidence_available = exact and gazette
    if not exact:
        reasons.append("The registry id and original provision id do not identify one provision.")
    if not gazette:
        reasons.append("Original gazette evidence for the exact provision is missing.")
    reviewer_decision_available = evidence_available
    if not evidence_available:
        reasons.append("A reviewer decision file exists, but the evidence gate is not satisfied.")
    accepted = decision.decision_status == DecisionStatus.ACCEPTED
    decision_accepted = reviewer_decision_available and accepted
    if evidence_available and not accepted:
        reasons.append(f"The decision status is {decision.decision_status.value}.")
    is_current = current_decision_id == decision.decision_id
    if decision_accepted and not is_current:
        reasons.append("The decision is not the current decision for this provision.")
    if superseded:
        reasons.append("The decision has been superseded.")
    eligible = decision_accepted and is_current and not superseded and decision.eligible_for_assessment
    if decision_accepted and is_current and not superseded and not decision.eligible_for_assessment:
        reasons.append("The decision is not marked eligible for assessment.")
    blocked = decision.registry_id in non_enforceable_ids
    if eligible and blocked:
        reasons.append(NON_ENFORCEABLE_REGISTRY_IDS.get(
            decision.registry_id,
            "This provision is explicitly non-enforceable.",
        ))
    test_condition_resolved = decision.registry_id == SYNTHETIC_REGISTRY_ID
    if eligible and not blocked and not decision.finding_permitted:
        reasons.append("The decision does not permit a finding.")
    if eligible and not blocked and decision.finding_permitted and not test_condition_resolved:
        reasons.append("No production rule is bound, so finding permission has no production path.")
    finding_permitted = (
        eligible and decision.finding_permitted and not blocked and test_condition_resolved
    )
    if finding_permitted:
        reasons.append("Finding permission was reached. This version does not create a compliance finding.")
    return GateResult(
        registry_id=decision.registry_id,
        decision_id=decision.decision_id,
        evidence_available=evidence_available,
        reviewer_decision_available=reviewer_decision_available,
        decision_accepted=decision_accepted,
        eligible_for_assessment=eligible,
        finding_permitted=finding_permitted,
        reasons=reasons,
    )
