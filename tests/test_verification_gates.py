"""Acceptance, eligibility, and finding permission are separate gates."""

from modules.compliance_engine.legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
)
from modules.compliance_engine.verification_gates import evaluate_gates


BLOCKED = set(NON_ENFORCEABLE_REGISTRY_IDS)


def _evidence(role, registry_id):
    return SourceEvidence(
        evidence_role=role,
        registry_id=registry_id,
        source_document_id="test-document",
        page_start=1,
        page_end=1,
    )


def _decision(registry_id=SYNTHETIC_REGISTRY_ID, **overrides):
    values = {
        "decision_id": "decision-synthetic-0001",
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "decision_status": DecisionStatus.ACCEPTED,
        "decision_type": DecisionType.ASSESSMENT_ELIGIBILITY,
        "reviewer": "test-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "Gate fixture.",
        "source_evidence": [_evidence(EvidenceRole.ORIGINAL_GAZETTE, registry_id)],
        "eligible_for_assessment": True,
        "finding_permitted": True,
        "audit_notes": "Test-only condition. The required fact is resolved for this fixture.",
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def _open(decision):
    return evaluate_gates(
        decision,
        current_decision_id=decision.decision_id,
        superseded=False,
        non_enforceable_ids=BLOCKED,
    )


def test_a_missing_decision_opens_no_gate():
    result = evaluate_gates(None, current_decision_id=None, superseded=False, non_enforceable_ids=BLOCKED)
    assert result.reviewer_decision_available is False
    assert result.evidence_available is False
    assert result.decision_accepted is False
    assert result.eligible_for_assessment is False
    assert result.finding_permitted is False
    assert result.reasons == ["No reviewer decision is available."]


def test_compendium_or_amendment_evidence_does_not_open_the_gazette_gate():
    compendium = _decision(source_evidence=[
        _evidence(EvidenceRole.COMPENDIUM_REFERENCE, SYNTHETIC_REGISTRY_ID),
    ], related_amendment_ids=["amendment:test-1"])
    result = _open(compendium)
    assert result.evidence_available is False
    assert result.reviewer_decision_available is False
    assert result.eligible_for_assessment is False
    assert result.finding_permitted is False
    amendment_only = _decision(source_evidence=[
        _evidence(EvidenceRole.AMENDMENT_EVIDENCE, SYNTHETIC_REGISTRY_ID),
    ])
    assert _open(amendment_only).evidence_available is False


def test_unaccepted_statuses_are_not_eligible():
    for status in (
        DecisionStatus.PENDING_REVIEW,
        DecisionStatus.REJECTED,
        DecisionStatus.NEEDS_ADDITIONAL_REVIEW,
        DecisionStatus.SUPERSEDED,
    ):
        result = _open(_decision(decision_status=status))
        assert result.decision_accepted is False
        assert result.eligible_for_assessment is False
        assert result.finding_permitted is False


def test_acceptance_does_not_grant_eligibility_or_a_finding():
    ineligible = _open(_decision(eligible_for_assessment=False, finding_permitted=False))
    assert ineligible.decision_accepted is True
    assert ineligible.eligible_for_assessment is False
    assert ineligible.finding_permitted is False
    eligible = _open(_decision(finding_permitted=False))
    assert eligible.eligible_for_assessment is True
    assert eligible.finding_permitted is False


def test_synthetic_permission_does_not_extend_to_a_production_clause():
    permitted = _open(_decision())
    assert permitted.finding_permitted is True
    assert permitted.decision_id == "decision-synthetic-0001"
    assert permitted.registry_id == SYNTHETIC_REGISTRY_ID
    assert any("does not create a compliance finding" in reason for reason in permitted.reasons)
    for registry_id, reason in NON_ENFORCEABLE_REGISTRY_IDS.items():
        result = _open(_decision(
            decision_id=f"decision-{registry_id[-4:]}",
            registry_id=registry_id,
        ))
        assert result.eligible_for_assessment is True
        assert result.finding_permitted is False
        assert reason in result.reasons


def test_a_superseded_or_non_current_decision_cannot_permit_a_finding():
    decision = _decision()
    superseded = evaluate_gates(
        decision,
        current_decision_id=None,
        superseded=True,
        non_enforceable_ids=BLOCKED,
    )
    assert superseded.decision_accepted is True
    assert superseded.eligible_for_assessment is False
    assert superseded.finding_permitted is False
    stale = evaluate_gates(
        decision,
        current_decision_id="decision-later",
        superseded=False,
        non_enforceable_ids=BLOCKED,
    )
    assert stale.eligible_for_assessment is False
    assert stale.finding_permitted is False
