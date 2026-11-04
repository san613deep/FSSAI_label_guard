"""Onboarding audits provisions without enabling a production finding."""

import json

import pytest

from modules.compliance_engine.evidence import EvidenceLinkStatus, RuleEvidence
from modules.compliance_engine.legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
)
from modules.compliance_engine.rule_candidates import default_curated_rule_packet_path
from modules.compliance_engine.rule_fact_requirements import RuleFactResult
from modules.compliance_engine.rule_onboarding import (
    AuditDisposition,
    RuleSpecification,
    audit_records,
    build_review_package,
    build_rule_specification,
    commit_rule_packet,
    prepare_rule_packet,
)
from modules.compliance_engine.rule_packet_evaluator import trace_rule_packet
from modules.compliance_engine.rule_packets import PacketCondition, load_packet_index
from modules.compliance_engine.verification_gates import evaluate_gates
from modules.knowledge_base.provision_registry import project_root


LOT = "provision:test-labelling:0504"
NON_ENFORCEABLE_IDS = (
    "provision:fssai-labelling-display-original:0369",
    "provision:fssai-labelling-display-original:0373",
    "provision:fssai-labelling-display-original:0434",
)


def _record(registry_id, **overrides):
    record = {
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "provision_number": "9",
        "text": "A batch number or code number or lot number shall be declared on the label.",
        "provision_type": "clause",
        "source_document_id": "test-labelling",
        "evidence_type": "gazette_provision",
        "is_reference_evidence": False,
        "legal_verification": "not_verified",
        "conflicts": [],
        "related_amendments": [],
        "related_comparisons": [],
        "unresolved_status": None,
        "pdf_page_start": 35,
        "pdf_page_end": 35,
        "source_url": "https://example.test/labelling.pdf",
        "checksum_sha256": "abc",
    }
    record.update(overrides)
    return record


def _decision(registry_id=LOT, **overrides):
    values = {
        "decision_id": "decision-lot-0001",
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "decision_status": DecisionStatus.ACCEPTED,
        "decision_type": DecisionType.ASSESSMENT_ELIGIBILITY,
        "reviewer": "human-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "The reviewer recorded this decision.",
        "eligible_for_assessment": False,
        "finding_permitted": False,
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def _protected_paths():
    root = project_root()
    return (
        root / "data" / "verified_provisions" / "registry_summary.json",
        root / "data" / "verified_provisions" / "provision_registry.json",
        root / "data" / "verified_provisions" / "evidence_registry.json",
        root / "data" / "curated_legal" / "decision_index.json",
        root / "data" / "curated_rule_packets" / "rule_index.json",
    )


def test_audit_dispositions_do_not_enable_a_rule():
    suitable = _record(LOT)
    masthead = _record("provision:test-labelling:0001", provision_type="unclassified", text="EXTRAORDINARY")
    empty = _record("provision:test-labelling:0002", text="  ")
    compendium = _record(
        "provision:test-labelling:9001",
        evidence_type="compendium_reference",
        is_reference_evidence=True,
    )
    conflict = _record("provision:test-labelling:9002", conflicts=[{"kind": "preserved"}], unresolved_status="conflict_preserved")
    blocked = [_record(registry_id) for registry_id in NON_ENFORCEABLE_IDS]
    audits = {
        item.registry_id: item
        for item in audit_records([conflict, empty, suitable, masthead, compendium, *blocked])
    }
    assert [item.registry_id for item in audit_records([suitable, masthead])] == [masthead["registry_id"], LOT]
    assert audits[LOT].disposition == AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW
    assert audits[LOT].candidate_status.value == "candidate_for_review"
    assert "not_verified" in audits[LOT].reason
    assert audits[LOT].enforceable is False
    assert audits[LOT].finding_permitted is False
    assert audits[masthead["registry_id"]].disposition == AuditDisposition.INSUFFICIENT_EVIDENCE
    assert audits[masthead["registry_id"]].candidate_status.value == "candidate_for_review"
    assert audits[empty["registry_id"]].disposition == AuditDisposition.INSUFFICIENT_EVIDENCE
    assert audits[compendium["registry_id"]].disposition == AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW
    assert audits[conflict["registry_id"]].disposition == AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW
    for registry_id in NON_ENFORCEABLE_IDS:
        assert audits[registry_id].disposition == AuditDisposition.BLOCKED
        assert registry_id in NON_ENFORCEABLE_REGISTRY_IDS


def test_unknown_fact_is_a_gap_and_not_a_violation():
    record = _record(LOT)
    audit = audit_records([record])[0]
    specification = build_rule_specification(
        record,
        audit,
        required_facts=["product_name", "lot_or_batch_identifier"],
        exemptions=["provision:test-labelling:0505"],
    )
    assert specification.required_facts[0].availability == "resolver_exists"
    assert specification.fact_gaps == [specification.required_facts[1]]
    assert specification.fact_gaps[0].availability == "no_resolver"
    assert specification.exemptions == ["provision:test-labelling:0505"]
    assert "Health Supplement" not in specification.applicability_note
    assert "finding_permitted" not in RuleSpecification.model_fields
    package = build_review_package(record, audit, specification)
    assert package.checksum_sha256 == "abc"
    assert package.pdf_page_start == 35
    assert "reference evidence" in package.notice
    assert "was not upgraded" in package.notice
    assert not hasattr(package, "decision_status")


def test_packet_preparation_keeps_permissions_separate(tmp_path):
    record = _record(LOT)
    audit = audit_records([record])[0]
    specification = build_rule_specification(record, audit, required_facts=["lot_or_batch_identifier"])
    with pytest.raises(ValueError, match="decision is required"):
        prepare_rule_packet(specification, None, rule_id="rule-lot")
    rejected = prepare_rule_packet(
        specification,
        _decision(decision_status=DecisionStatus.REJECTED),
        rule_id="rule-lot",
    )
    assert rejected.status.value == "rejected"
    assert rejected.eligible_for_assessment is False
    assert rejected.finding_permitted is False
    ineligible = prepare_rule_packet(specification, _decision(), rule_id="rule-lot")
    assert ineligible.eligible_for_assessment is False
    assert ineligible.finding_permitted is False
    assert ineligible.finding_when is None
    withheld = prepare_rule_packet(
        specification,
        _decision(eligible_for_assessment=True),
        rule_id="rule-lot",
        applicable_categories=["health_supplement"],
        condition=PacketCondition(
            condition_kind="fact_status_is",
            fact_name="product_name",
            expected_status="unavailable",
        ),
    )
    assert withheld.eligible_for_assessment is True
    assert withheld.finding_permitted is False
    assert withheld.finding_when is None
    with pytest.raises(ValueError, match="not eligible"):
        prepare_rule_packet(
            specification,
            _decision(eligible_for_assessment=False, finding_permitted=True),
            rule_id="rule-lot",
        )
    with pytest.raises(ValueError, match="synthetic"):
        prepare_rule_packet(
            build_rule_specification(_record(SYNTHETIC_REGISTRY_ID), audit_records([_record(SYNTHETIC_REGISTRY_ID)])[0]),
            _decision(SYNTHETIC_REGISTRY_ID, decision_id="decision-synthetic"),
            rule_id="rule-synthetic",
        )
    with pytest.raises(ValueError, match="Production rule packets"):
        commit_rule_packet(default_curated_rule_packet_path(), withheld)
    assert load_packet_index().entries == []
    committed = commit_rule_packet(tmp_path, withheld)
    assert committed.is_file()
    assert tmp_path.resolve() != default_curated_rule_packet_path().resolve()


def test_unmet_condition_produces_no_finding_and_production_files_stay_unchanged():
    before = {path: path.read_bytes() for path in _protected_paths()}
    record = _record(LOT)
    specification = build_rule_specification(record, audit_records([record])[0])
    packet = prepare_rule_packet(
        specification,
        _decision(eligible_for_assessment=True),
        rule_id="rule-lot",
        applicable_categories=["health_supplement"],
        condition=PacketCondition(
            condition_kind="fact_status_is",
            fact_name="product_name",
            expected_status="unavailable",
        ),
    )
    decision = _decision(
        eligible_for_assessment=True,
        source_evidence=[SourceEvidence(evidence_role=EvidenceRole.ORIGINAL_GAZETTE, registry_id=LOT)],
    )
    gate = evaluate_gates(
        decision,
        current_decision_id=decision.decision_id,
        superseded=False,
        non_enforceable_ids=set(NON_ENFORCEABLE_REGISTRY_IDS),
    )
    evidence = RuleEvidence(
        rule_id=packet.rule_id,
        evidence_status=EvidenceLinkStatus.LINKED,
        registry_id=packet.registry_id,
        original_provision_id=packet.original_provision_id,
        source_document_id=packet.source_document_id,
        reason="Exact test evidence is linked.",
    )
    evaluation = trace_rule_packet(
        packet,
        label_id="label-test",
        current=True,
        evidence=evidence,
        decision=decision,
        decision_gate=gate,
        category="health_supplement",
        category_known=True,
        fact_results=[RuleFactResult(
            fact_name="product_name",
            state="resolved",
            value="Sea Buckthorn",
            expected_status="resolved",
            ambiguity_blocks=True,
        )],
    )
    assert evaluation.outcome.value == "condition_not_met"
    assert evaluation.finding is None
    assert {path: path.read_bytes() for path in _protected_paths()} == before
    assert json.loads(before[_protected_paths()[3]]) == {"entries": []}
    assert json.loads(before[_protected_paths()[4]]) == {"entries": []}
