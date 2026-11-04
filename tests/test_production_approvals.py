"""Production approval records a human decision without activating a rule."""

import json

import pytest

from modules.compliance_engine.rule_onboarding import AuditDisposition
from modules.compliance_engine.rule_promotion import (
    EvidenceSnapshot,
    PromotionReadinessAssessment,
    ReadinessStatus,
)
from modules.compliance_engine.rule_reviews import ReviewStatus
from modules.compliance_engine.production_approvals import (
    ApprovalNotFound,
    ApprovalRejected,
    ApprovalStatus,
    ProductionApproval,
    create_production_review,
    default_approvals_root,
    get_current_production_approval,
    get_production_approval,
    list_production_approvals,
    transition_production_approval,
)


TARGET = "provision:test-labelling:0504"
LIMITS = ["lot_or_batch_identifier has no resolver"]
UNRESOLVED = ["Which product categories remain unresolved?"]


def _assessment(target=TARGET, **overrides):
    values = {
        "assessment_id": "promo-1",
        "target_id": target,
        "registry_id": target,
        "rule_id": None,
        "packet_id": None,
        "reviewed_at": "2026-11-04T00:00:00Z",
        "assessor": "human-assessor",
        "review_id": "review-1",
        "review_status": ReviewStatus.APPROVED_FOR_TESTING,
        "candidate_disposition": AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
        "evidence_snapshot": EvidenceSnapshot(review_id="review-1"),
        "readiness_status": ReadinessStatus.READY_FOR_PROMOTION_REVIEW,
        "readiness_reasons": ["The governance and controlled-testing checks are satisfied."],
        "copied_limitations": list(LIMITS),
        "unresolved_items": list(UNRESOLVED),
        "testing_evidence": "testing evidence available",
    }
    values.update(overrides)
    return PromotionReadinessAssessment(**values)


def _store(promotion, assessment):
    (promotion / "assessments").mkdir(parents=True, exist_ok=True)
    path = promotion / "assessments" / f"{assessment.assessment_id}.json"
    path.write_text(assessment.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (promotion / "promotion_index.json").write_text(
        json.dumps({"entries": [{"target_id": assessment.target_id, "assessment_id": assessment.assessment_id}]}),
        encoding="utf-8",
    )
    return path


def _approval(assessment, approval_id, status=ApprovalStatus.PENDING_PRODUCTION_REVIEW, **overrides):
    values = {
        "approval_id": approval_id,
        "target_id": assessment.target_id,
        "registry_id": assessment.registry_id,
        "rule_id": assessment.rule_id,
        "packet_id": assessment.packet_id,
        "promotion_assessment_id": assessment.assessment_id,
        "approval_status": status,
        "approver": "human-approver",
        "approved_at": "2026-11-04T02:00:00Z",
        "reason": "The human recorded this production review.",
        "copied_limitations": list(assessment.copied_limitations),
        "unresolved_items": list(assessment.unresolved_items),
        "prior_approval_id": None,
    }
    values.update(overrides)
    return ProductionApproval(**values)


def _create(approval, promotion, approvals):
    return create_production_review(approval, approvals_root=approvals, promotion_root=promotion)


def test_a_ready_assessment_opens_a_pending_review_and_bad_requests_are_refused(tmp_path):
    promotion = tmp_path / "promotion"
    approvals = tmp_path / "approvals"
    assessment = _assessment()
    _store(promotion, assessment)
    pending = _create(_approval(assessment, "approval-1"), promotion, approvals)
    assert pending.approval_status == ApprovalStatus.PENDING_PRODUCTION_REVIEW
    assert pending.copied_limitations == LIMITS
    assert pending.unresolved_items == UNRESOLVED
    assert pending.eligible_for_assessment is False
    assert pending.finding_permitted is False
    assert pending.production_enabled is False
    assert pending.legal_verification == "not_verified"
    assert get_current_production_approval(TARGET, approvals_root=approvals).approval_id == "approval-1"

    for overrides in ({"approval_id": "approval-blank", "approver": " "}, {"approval_id": "approval-reason", "reason": ""}, {"approval_id": "bad id"}):
        with pytest.raises(ApprovalRejected):
            _create(_approval(assessment, **overrides), promotion, tmp_path / "other-approvals")
    with pytest.raises(ApprovalRejected):
        _create(
            _approval(assessment, "approval-direct", ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION),
            promotion,
            tmp_path / "direct",
        )
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-none"), tmp_path / "missing-promotion", tmp_path / "no-promo")
    held = _assessment(readiness_status=ReadinessStatus.NEEDS_HUMAN_REVIEW)
    held_root = tmp_path / "held-promotion"
    _store(held_root, held)
    with pytest.raises(ApprovalRejected):
        _create(_approval(held, "approval-held"), held_root, tmp_path / "held-approvals")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-forged", registry_id="provision:other"), promotion, tmp_path / "forged")
    assert get_current_production_approval("provision:missing", approvals_root=tmp_path / "empty") is None
    with pytest.raises(ApprovalNotFound):
        get_production_approval("approval-missing", approvals_root=tmp_path / "empty-lookup")


def test_malformed_promotion_files_and_closed_flags_are_refused(tmp_path):
    assessment = _assessment()
    promotion = tmp_path / "promotion"
    path = _store(promotion, assessment)
    payload = json.loads(path.read_text(encoding="utf-8"))

    missing = dict(payload)
    missing.pop("rule_id")
    path.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-missing-key"), promotion, tmp_path / "a")

    typed = dict(payload)
    typed["registry_id"] = 504
    path.write_text(json.dumps(typed), encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-type"), promotion, tmp_path / "b")

    enabled = dict(payload)
    enabled["eligible_for_assessment"] = True
    path.write_text(json.dumps(enabled), encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-flag"), promotion, tmp_path / "c")

    verified = dict(payload)
    verified["legal_verification"] = "verified"
    path.write_text(json.dumps(verified), encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-legal"), promotion, tmp_path / "d")

    marked = dict(payload)
    marked["verified"] = True
    path.write_text(json.dumps(marked), encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        _create(_approval(assessment, "approval-verified"), promotion, tmp_path / "e")


def test_transitions_keep_limitations_and_do_not_edit_the_old_file(tmp_path):
    promotion = tmp_path / "promotion"
    approvals = tmp_path / "approvals"
    assessment = _assessment()
    _store(promotion, assessment)
    _create(_approval(assessment, "approval-1"), promotion, approvals)
    original = (approvals / "approvals" / "approval-1.json").read_bytes()
    current = get_current_production_approval(TARGET, approvals_root=approvals)
    approved = transition_production_approval(
        _approval(assessment, "approval-2", ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION, prior_approval_id=current.approval_id),
        approvals_root=approvals,
        promotion_root=promotion,
    )
    assert approved.approval_status == ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION
    assert approved.prior_approval_id == "approval-1"
    assert approved.copied_limitations == LIMITS
    assert approved.unresolved_items == UNRESOLVED
    assert (approvals / "approvals" / "approval-1.json").read_bytes() == original
    stored = (approvals / "approvals" / "approval-2.json").read_text(encoding="utf-8")
    assert "lot_or_batch_identifier has no resolver" in stored
    assert "Which product categories remain unresolved?" in stored
    with pytest.raises(ApprovalRejected):
        transition_production_approval(
            _approval(assessment, "approval-drop", ApprovalStatus.ARCHIVED, prior_approval_id="approval-2", copied_limitations=[], unresolved_items=[]),
            approvals_root=approvals,
            promotion_root=promotion,
        )

    other = tmp_path / "other"
    other_promotion = tmp_path / "other-promotion"
    _store(other_promotion, assessment)
    _create(_approval(assessment, "reject-1"), other_promotion, other)
    rejected = transition_production_approval(
        _approval(assessment, "reject-2", ApprovalStatus.REJECTED, prior_approval_id="reject-1"),
        approvals_root=other,
        promotion_root=other_promotion,
    )
    archived = transition_production_approval(
        _approval(assessment, "reject-3", ApprovalStatus.ARCHIVED, prior_approval_id=rejected.approval_id),
        approvals_root=other,
        promotion_root=other_promotion,
    )
    reopened = transition_production_approval(
        _approval(assessment, "reject-4", ApprovalStatus.PENDING_PRODUCTION_REVIEW, prior_approval_id=archived.approval_id),
        approvals_root=other,
        promotion_root=other_promotion,
    )
    assert archived.approval_status == ApprovalStatus.ARCHIVED
    assert reopened.approval_status == ApprovalStatus.PENDING_PRODUCTION_REVIEW
    assert reopened.copied_limitations == LIMITS
    assert reopened.unresolved_items == UNRESOLVED
    with pytest.raises(ApprovalRejected):
        transition_production_approval(
            _approval(assessment, "approval-skip", ApprovalStatus.ARCHIVED, prior_approval_id="approval-1"),
            approvals_root=approvals,
            promotion_root=promotion,
        )
    audit = approvals / "audit" / "audit-taken.json"
    audit.write_text("{}\n", encoding="utf-8")
    with pytest.raises(ApprovalRejected):
        transition_production_approval(
            _approval(assessment, "taken", ApprovalStatus.ARCHIVED, prior_approval_id="approval-2"),
            approvals_root=approvals,
            promotion_root=promotion,
        )
    assert audit.read_text(encoding="utf-8") == "{}\n"
    assert "taken" not in (approvals / "approval_index.json").read_text(encoding="utf-8")
    (approvals / "approval_index.json").write_text(
        json.dumps({"entries": [
            {"target_id": TARGET, "approval_id": "approval-2"},
            {"target_id": TARGET, "approval_id": "approval-9"},
        ]}),
        encoding="utf-8",
    )
    with pytest.raises(ApprovalRejected):
        get_current_production_approval(TARGET, approvals_root=approvals)
    assert list_production_approvals(approvals_root=tmp_path / "unused") == []
    assert default_approvals_root().joinpath("approval_index.json").read_text(encoding="utf-8").strip() in {
        '{"entries": []}',
        '{\n  "entries": []\n}',
    }
