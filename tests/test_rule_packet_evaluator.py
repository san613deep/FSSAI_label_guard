"""Each curated-rule gate can block a finding on its own."""

import json

from shared.schemas import ExtractedLabel
from modules.compliance_engine.assessment import ASSESSMENT_VERSION
from modules.compliance_engine.evidence import EvidenceLinkStatus, RuleEvidence
from modules.compliance_engine.legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_ORIGINAL_PROVISION_ID,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
    record_decision,
)
from modules.compliance_engine.rule_candidates import default_curated_rule_packet_path
from modules.compliance_engine.rule_fact_requirements import RuleFactResult
from modules.compliance_engine.rule_packet_evaluator import EvaluationOutcome, evaluate_rule_packets, trace_rule_packet
from modules.compliance_engine.rule_packets import (
    FactRequirement,
    PacketApplicability,
    PacketCondition,
    PacketEvidenceReference,
    PacketStatus,
    ReferenceRole,
    RelatedReference,
    ResolutionState,
    RiskCategory,
    RulePacket,
    record_rule_packet,
)
from modules.compliance_engine.verification_gates import evaluate_gates
from modules.knowledge_base.provision_registry import default_output_dir


FOOD = "provision:fssai-labelling-display-original:0369"
BLOCKED = set(NON_ENFORCEABLE_REGISTRY_IDS)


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
        "source_evidence": [SourceEvidence(
            evidence_role=EvidenceRole.ORIGINAL_GAZETTE,
            registry_id=registry_id,
            source_document_id="test-gazette",
            page_start=1,
            page_end=1,
        )],
        "eligible_for_assessment": True,
        "finding_permitted": True,
        "audit_notes": "Test-only condition. The required fact is resolved for this fixture.",
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def _packet(registry_id=SYNTHETIC_REGISTRY_ID, **overrides):
    rule_id = overrides.pop("rule_id", "rule-synthetic-name")
    version = overrides.pop("version", "1")
    values = {
        "packet_id": f"{rule_id}--{version}",
        "rule_id": rule_id,
        "title": "Synthetic product name",
        "description": "Fixture packet.",
        "version": version,
        "status": PacketStatus.ACCEPTED,
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "source_document_id": "test-gazette",
        "provision_number": "1",
        "evidence_references": [PacketEvidenceReference(
            evidence_role="original_gazette",
            registry_id=registry_id,
            source_document_id="test-gazette",
        )],
        "applicability": PacketApplicability(applicable_categories=["health_supplement"]),
        "required_facts": [FactRequirement(fact_name="product_name")],
        "eligible_for_assessment": True,
        "finding_permitted": registry_id == SYNTHETIC_REGISTRY_ID,
        "finding_when": "condition_met",
        "condition": PacketCondition(
            condition_kind="fact_status_is",
            fact_name="product_name",
            expected_status="resolved",
        ),
        "reviewer_decision_ids": ["decision-synthetic-0001"],
        "created_by": "test-reviewer",
        "created_at": "2026-11-04T00:00:00Z",
        "risk_category": RiskCategory.HIGH,
        "observation_text": "The synthetic condition matched.",
        "suggested_wording": "Keep the curated name.",
    }
    values.update(overrides)
    return RulePacket(**values)


def _evidence(registry_id=SYNTHETIC_REGISTRY_ID, status=EvidenceLinkStatus.LINKED):
    return RuleEvidence(
        rule_id="rule-synthetic-name",
        evidence_status=status,
        registry_id=registry_id,
        original_provision_id=registry_id.removeprefix("provision:"),
        source_document_id="test-gazette",
        source_document_name="Test Gazette",
        provision_number="1",
        provision_text="Synthetic provision text.",
        pdf_page_start=1,
        pdf_page_end=1,
        source_url="https://example.test/synthetic",
        legal_verification="not_verified",
        reason="The linked registry record was found.",
    )


def _fact(state="resolved", blocking=None):
    return RuleFactResult(
        fact_name="product_name",
        state=state,
        value="Daily Nutrient Capsules" if state == "resolved" else None,
        expected_status="resolved",
        ambiguity_blocks=True,
        blocking_reason=blocking,
    )


def _trace(packet=None, decision=..., **overrides):
    if packet is None:
        packet = _packet()
    if decision is ...:
        decision = _decision(packet.registry_id)
    gate = None if decision is None else evaluate_gates(
        decision,
        current_decision_id=decision.decision_id,
        superseded=False,
        non_enforceable_ids=BLOCKED,
    )
    values = {
        "label_id": "LABEL-M5",
        "current": True,
        "evidence": _evidence(packet.registry_id),
        "decision": decision,
        "decision_gate": gate,
        "category": "health_supplement",
        "category_known": True,
        "fact_results": [_fact()],
        "non_enforceable_ids": BLOCKED,
    }
    values.update(overrides)
    return trace_rule_packet(packet, **values)


def test_each_closed_gate_blocks_without_a_finding():
    missing_packet = trace_rule_packet(
        None,
        label_id="LABEL-M5",
        current=False,
        evidence=None,
        decision=None,
        decision_gate=None,
        category=None,
        category_known=False,
        fact_results=[],
    )
    assert missing_packet.outcome == EvaluationOutcome.EVALUATION_BLOCKED
    assert missing_packet.gates[0].gate == "packet_exists"
    assert missing_packet.gates[0].passed is False
    assert missing_packet.finding is None

    stale = _trace(current=False)
    assert stale.block_kind == "not_current"
    assert stale.finding is None
    assert any(step.gate == "evidence_linked" and step.passed is False for step in stale.gates)

    unlinked = _trace(evidence=_evidence(status=EvidenceLinkStatus.REFERENCE_NOT_FOUND))
    assert unlinked.outcome == EvaluationOutcome.NOT_VERIFIABLE
    assert unlinked.block_kind == "missing_link"

    no_decision = _trace(decision=None, decision_gate=None)
    assert no_decision.block_kind == "missing_decision"
    assert no_decision.finding is None

    rejected = _trace(decision=_decision(decision_status=DecisionStatus.REJECTED, eligible_for_assessment=False, finding_permitted=False))
    assert rejected.block_kind == "rejected_decision"
    assert rejected.finding is None

    ineligible = _trace(packet=_packet(eligible_for_assessment=False, finding_permitted=False, finding_when=None))
    assert ineligible.block_kind == "not_eligible"

    unknown = _trace(category=None, category_known=False)
    assert unknown.outcome == EvaluationOutcome.NOT_VERIFIABLE
    assert unknown.block_kind == "category_unknown"

    outside = _trace(category="nutraceutical")
    assert outside.outcome == EvaluationOutcome.NOT_APPLICABLE
    assert outside.finding is None

    unresolved_fact = _trace(fact_results=[_fact("unavailable", "No unambiguous product name is available.")])
    assert unresolved_fact.block_kind == "unresolved_fact"
    assert unresolved_fact.finding is None

    exemption = _packet(exemptions=[RelatedReference(
        reference_role=ReferenceRole.EXEMPTION,
        reason="The exemption is still open.",
        resolution_status=ResolutionState.UNRESOLVED,
    )])
    unresolved_exemption = _trace(packet=exemption)
    assert unresolved_exemption.block_kind == "unresolved_exemption"
    assert unresolved_exemption.finding is None


def test_a_matched_condition_does_not_create_a_finding_without_permission():
    withheld = _trace(packet=_packet(finding_permitted=False))
    assert withheld.outcome == EvaluationOutcome.CONDITION_MET
    assert withheld.finding is None
    missed = _trace(packet=_packet(condition=PacketCondition(
        condition_kind="fact_status_is",
        fact_name="product_name",
        expected_status="unavailable",
    )))
    assert missed.outcome == EvaluationOutcome.CONDITION_NOT_MET
    assert missed.finding is None


def test_production_clauses_and_the_synthetic_fixture():
    created = _trace()
    assert created.outcome == EvaluationOutcome.CONDITION_MET
    assert created.finding is not None
    assert created.finding.rule_id == "rule-synthetic-name"
    assert created.finding.suggested_wording == "Keep the curated name."
    assert created.legal_verification == "not_verified"
    for registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        decision = _decision(
            registry_id,
            decision_id=f"decision-{registry_id[-4:]}",
            finding_permitted=True,
        )
        packet = _packet(
            registry_id,
            rule_id=f"rule-{registry_id[-4:]}",
            finding_permitted=False,
            reviewer_decision_ids=[decision.decision_id],
            source_document_id="test-gazette",
        )
        result = _trace(packet=packet, decision=decision, evidence=_evidence(registry_id))
        assert result.finding is None
        assert result.legal_verification == "not_verified"


def test_orchestrator_keeps_module3_and_can_record_one_synthetic_finding(tmp_path):
    summary = (default_output_dir() / "registry_summary.json").read_bytes()
    registry = tmp_path / "registry"
    registry.mkdir()
    record = {
        "registry_id": SYNTHETIC_REGISTRY_ID,
        "original_provision_id": SYNTHETIC_ORIGINAL_PROVISION_ID,
        "source_document_id": "test-gazette",
        "source_document_name": "Test Gazette",
        "provision_number": "1",
        "provision_type": "clause",
        "text": "Synthetic provision text.",
        "pdf_page_start": 1,
        "pdf_page_end": 1,
        "source_url": "https://example.test/synthetic",
        "evidence_type": "gazette_provision",
        "legal_verification": "not_verified",
    }
    (registry / "provision_registry.json").write_text(json.dumps({"records": [record]}), encoding="utf-8")
    (registry / "evidence_registry.json").write_text(json.dumps({"records": []}), encoding="utf-8")
    legal = tmp_path / "legal"
    packets = tmp_path / "packets"
    decision = _decision()
    record_decision(legal, decision)
    record_rule_packet(packets, _packet())
    label = ExtractedLabel(
        label_id="LABEL-M5",
        file_name="sample.pdf",
        product_name="Daily Nutrient Capsules",
        product_category="Health Supplement",
    )
    assessment = evaluate_rule_packets(
        label,
        registry_path=registry,
        curated_legal_path=legal,
        rule_packet_path=packets,
    )
    assert assessment.verified.module3.assessment_version == ASSESSMENT_VERSION == "3.8"
    assert assessment.verified.violation_findings == []
    assert len(assessment.findings) == 1
    assert assessment.findings[0].registry_id == SYNTHETIC_REGISTRY_ID
    assert list((default_curated_rule_packet_path() / "rule_packets").glob("*/*.json")) == []
    assert (default_output_dir() / "registry_summary.json").read_bytes() == summary
