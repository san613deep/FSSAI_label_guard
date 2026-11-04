"""Review approval stays a workflow status and leaves production stores unchanged."""

import hashlib
import json

import pytest

from modules.compliance_engine.rule_candidates import CandidateStatus
from modules.compliance_engine.rule_onboarding import AuditDisposition, CandidateAudit, audit_records
from modules.compliance_engine.rule_reviews import (
    ReviewRejected,
    ReviewStatus,
    ReviewTargetKind,
    RuleReview,
    create_rule_review,
    default_reviews_root,
    get_current_review,
    get_packet_review_status,
    transition_rule_review,
)
from modules.knowledge_base.provision_registry import project_root


LOT = "provision:test-labelling:0504"
NON_ENFORCEABLE_IDS = (
    "provision:fssai-labelling-display-original:0369",
    "provision:fssai-labelling-display-original:0373",
    "provision:fssai-labelling-display-original:0434",
)
GAPS = ["lot_or_batch_identifier has no resolver"]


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
    }
    record.update(overrides)
    return record


def _review(review_id, audit, status=ReviewStatus.DRAFT, **overrides):
    values = {
        "review_id": review_id,
        "target_kind": ReviewTargetKind.CANDIDATE,
        "target_id": audit.registry_id,
        "registry_id": audit.registry_id,
        "lifecycle_status": status,
        "candidate_disposition": audit.disposition,
        "reviewer": "human-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "The reviewer recorded this step.",
        "copied_limitations": list(GAPS),
        "prior_review_id": None,
    }
    values.update(overrides)
    return RuleReview(**values)


def _move(root, current, review_id, status):
    return transition_rule_review(
        _review(
            review_id,
            CandidateAudit(
                registry_id=current.registry_id,
                candidate_status=CandidateStatus.CANDIDATE_FOR_REVIEW,
                disposition=current.candidate_disposition,
                reason="The successor keeps the stored disposition.",
            ),
            status,
            prior_review_id=current.review_id,
            target_kind=current.target_kind,
            target_id=current.target_id,
            packet_id=current.packet_id,
            rule_id=current.rule_id,
        ),
        reviews_root=root,
    )


def _hashes():
    root = project_root()
    paths = (
        root / "data" / "verified_provisions" / "registry_summary.json",
        root / "data" / "verified_provisions" / "provision_registry.json",
        root / "data" / "verified_provisions" / "evidence_registry.json",
        root / "data" / "curated_legal" / "decision_index.json",
        root / "data" / "curated_rule_packets" / "rule_index.json",
    )
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def test_disposition_gates_and_packet_status_do_not_enable_a_rule(tmp_path):
    before = _hashes()
    suitable = audit_records([_record(LOT)])[0]
    human = audit_records([
        _record("provision:test-labelling:9001", evidence_type="compendium_reference", is_reference_evidence=True)
    ])[0]
    blocked = audit_records([_record(NON_ENFORCEABLE_IDS[0])])[0]
    insufficient = audit_records([_record("provision:test-labelling:0002", text="  ")])[0]
    assert suitable.disposition == AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW
    assert human.disposition == AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW
    assert blocked.disposition == AuditDisposition.BLOCKED
    assert insufficient.disposition == AuditDisposition.INSUFFICIENT_EVIDENCE

    create_rule_review(_review("suitable-1", suitable), suitable, reviews_root=tmp_path)
    approved = _move(
        tmp_path,
        _move(tmp_path, get_current_review(LOT, reviews_root=tmp_path), "suitable-2", ReviewStatus.UNDER_REVIEW),
        "suitable-3",
        ReviewStatus.APPROVED_FOR_TESTING,
    )
    assert approved.copied_limitations == GAPS
    _move(tmp_path, approved, "suitable-4", ReviewStatus.ARCHIVED)

    create_rule_review(_review("human-1", human), human, reviews_root=tmp_path)
    discussing = _move(tmp_path, get_current_review(human.registry_id, reviews_root=tmp_path), "human-2", ReviewStatus.UNDER_REVIEW)
    with pytest.raises(ReviewRejected):
        _move(tmp_path, discussing, "human-3", ReviewStatus.APPROVED_FOR_TESTING)

    for audit in (blocked, insufficient):
        with pytest.raises(ReviewRejected):
            create_rule_review(_review(f"refused-{audit.registry_id[-4:]}", audit), audit, reviews_root=tmp_path)
    for registry_id in NON_ENFORCEABLE_IDS:
        override = CandidateAudit(
            registry_id=registry_id,
            candidate_status=CandidateStatus.CANDIDATE_FOR_REVIEW,
            disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
            reason="The caller tried to replace the blocked disposition.",
        )
        with pytest.raises(ReviewRejected):
            create_rule_review(_review(f"override-{registry_id[-4:]}", override), override, reviews_root=tmp_path)

    packet_id = "labelling-lot-batch-declared--1"
    packet = _review(
        "packet-1",
        suitable,
        target_kind=ReviewTargetKind.PACKET,
        target_id=packet_id,
        packet_id=packet_id,
        rule_id="labelling-lot-batch-declared",
    )
    create_rule_review(packet, suitable, reviews_root=tmp_path)
    _move(tmp_path, get_current_review(packet_id, reviews_root=tmp_path), "packet-2", ReviewStatus.UNDER_REVIEW)
    _move(tmp_path, get_current_review(packet_id, reviews_root=tmp_path), "packet-3", ReviewStatus.APPROVED_FOR_TESTING)
    status = get_packet_review_status(packet_id, reviews_root=tmp_path)
    assert status.approved_for_testing is True
    assert status.blockers == GAPS
    assert status.eligible_for_assessment is False
    assert status.finding_permitted is False
    assert status.production_enabled is False
    assert _hashes() == before
    assert json.loads((default_reviews_root() / "review_index.json").read_text(encoding="utf-8")) == {"entries": []}
