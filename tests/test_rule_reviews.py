"""Human review history is immutable and cannot approve a bad transition."""

import inspect
import json

import pytest
from pydantic import ValidationError

from modules.compliance_engine.legal_decisions import default_curated_legal_path
from modules.compliance_engine.rule_candidates import CandidateStatus
from modules.compliance_engine.rule_onboarding import AuditDisposition, CandidateAudit
from modules.compliance_engine.rule_reviews import (
    ReviewNotFound,
    ReviewRejected,
    ReviewStatus,
    ReviewTargetKind,
    RuleReview,
    create_rule_review,
    get_current_review,
    get_packet_review_status,
    get_rule_review,
    list_rule_reviews,
    transition_rule_review,
)

TARGET = "provision:test-labelling:0504"
LIMITS = ["lot_or_batch_identifier has no resolver"]


def _audit(disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW, registry_id=TARGET):
    return CandidateAudit(
        registry_id=registry_id,
        candidate_status=CandidateStatus.CANDIDATE_FOR_REVIEW,
        disposition=disposition,
        reason="The audit recorded this disposition.",
    )


def _review(review_id, status=ReviewStatus.DRAFT, **overrides):
    values = {
        "review_id": review_id,
        "target_kind": ReviewTargetKind.CANDIDATE,
        "target_id": TARGET,
        "registry_id": TARGET,
        "lifecycle_status": status,
        "candidate_disposition": AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
        "reviewer": "human-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "The reviewer recorded this step.",
        "copied_limitations": list(LIMITS),
        "prior_review_id": None,
    }
    values.update(overrides)
    return RuleReview(**values)


def _follow(current, review_id, status, **overrides):
    values = {
        "prior_review_id": current.review_id,
        "copied_limitations": list(current.copied_limitations),
    }
    values.update(overrides)
    return _review(review_id, status, **values)


def test_a_valid_draft_is_stored_and_incomplete_reviews_are_refused(tmp_path):
    stored = create_rule_review(_review("review-1"), _audit(), reviews_root=tmp_path)
    assert stored.lifecycle_status == ReviewStatus.DRAFT
    assert get_rule_review("review-1", reviews_root=tmp_path).copied_limitations == LIMITS
    assert get_current_review(TARGET, reviews_root=tmp_path).review_id == "review-1"
    audit = json.loads((tmp_path / "audit" / "audit-review-1.json").read_text(encoding="utf-8"))
    assert audit["action"] == "review_created"
    assert audit["previous_status"] is None
    index = json.loads((tmp_path / "review_index.json").read_text(encoding="utf-8"))
    assert index["entries"] == [{"target_id": TARGET, "review_id": "review-1"}]

    for overrides in ({"target_id": " "}, {"reviewer": ""}, {"reason": " "}):
        with pytest.raises(ReviewRejected):
            create_rule_review(_review("review-missing", **overrides), _audit(), reviews_root=tmp_path)


def test_a_caller_cannot_supply_an_audit_event():
    assert "event" not in inspect.signature(create_rule_review).parameters
    assert "event" not in inspect.signature(transition_rule_review).parameters
    with pytest.raises(ValidationError):
        RuleReview(
            review_id="review-1",
            target_kind=ReviewTargetKind.CANDIDATE,
            target_id=TARGET,
            registry_id=TARGET,
            lifecycle_status=ReviewStatus.DRAFT,
            reviewer="human-reviewer",
            reviewed_at="2026-11-04T00:00:00Z",
            reason="The reviewer recorded this step.",
            audit_event={"action": "review_approved_for_testing"},
        )


def test_each_transition_writes_a_new_review_and_leaves_the_old_file_unchanged(tmp_path):
    create_rule_review(_review("review-1"), _audit(), reviews_root=tmp_path)
    original = (tmp_path / "reviews" / "review-1.json").read_bytes()
    started = transition_rule_review(_follow(get_current_review(TARGET, reviews_root=tmp_path), "review-2", ReviewStatus.UNDER_REVIEW), reviews_root=tmp_path)
    assert (tmp_path / "reviews" / "review-1.json").read_bytes() == original
    assert started.prior_review_id == "review-1"
    asked = transition_rule_review(
        _follow(started, "review-3", ReviewStatus.NEEDS_INFORMATION, missing_information=["Which product categories are in scope?"]),
        reviews_root=tmp_path,
    )
    resumed = transition_rule_review(_follow(asked, "review-4", ReviewStatus.UNDER_REVIEW), reviews_root=tmp_path)
    approved = transition_rule_review(_follow(resumed, "review-5", ReviewStatus.APPROVED_FOR_TESTING), reviews_root=tmp_path)
    archived = transition_rule_review(_follow(approved, "review-6", ReviewStatus.ARCHIVED), reviews_root=tmp_path)
    archived_bytes = (tmp_path / "reviews" / "review-6.json").read_bytes()
    restarted = transition_rule_review(_follow(archived, "review-7", ReviewStatus.DRAFT), reviews_root=tmp_path)
    assert restarted.lifecycle_status == ReviewStatus.DRAFT
    assert restarted.prior_review_id == "review-6"
    assert restarted.copied_limitations == LIMITS
    assert (tmp_path / "reviews" / "review-6.json").read_bytes() == archived_bytes
    assert get_current_review(TARGET, reviews_root=tmp_path).review_id == "review-7"
    assert json.loads((tmp_path / "audit" / "audit-review-7.json").read_text(encoding="utf-8"))["previous_status"] == "archived"
    assert [item.review_id for item in list_rule_reviews(reviews_root=tmp_path)] == [
        "review-1",
        "review-2",
        "review-3",
        "review-4",
        "review-5",
        "review-6",
        "review-7",
    ]
    assert list_rule_reviews(ReviewStatus.APPROVED_FOR_TESTING, reviews_root=tmp_path)[0].review_id == "review-5"


def test_disallowed_transitions_and_dropped_limitations_are_refused(tmp_path):
    create_rule_review(_review("review-1"), _audit(), reviews_root=tmp_path)
    current = get_current_review(TARGET, reviews_root=tmp_path)
    with pytest.raises(ReviewRejected):
        transition_rule_review(_follow(current, "review-jump", ReviewStatus.APPROVED_FOR_TESTING), reviews_root=tmp_path)
    rejected = transition_rule_review(
        _follow(
            transition_rule_review(_follow(current, "review-2", ReviewStatus.UNDER_REVIEW), reviews_root=tmp_path),
            "review-3",
            ReviewStatus.REJECTED,
        ),
        reviews_root=tmp_path,
    )
    with pytest.raises(ReviewRejected):
        transition_rule_review(_follow(rejected, "review-back", ReviewStatus.UNDER_REVIEW), reviews_root=tmp_path)
    with pytest.raises(ReviewRejected):
        transition_rule_review(_follow(rejected, "review-drop", ReviewStatus.ARCHIVED, copied_limitations=[]), reviews_root=tmp_path)
    assert get_current_review(TARGET, reviews_root=tmp_path).review_id == "review-3"
    assert not (tmp_path / "reviews" / "review-jump.json").exists()


def test_the_index_moves_only_after_a_new_review_and_audit_exist(tmp_path):
    create_rule_review(_review("review-1"), _audit(), reviews_root=tmp_path)
    with pytest.raises(ReviewRejected):
        create_rule_review(_review("review-2"), _audit(), reviews_root=tmp_path)
    assert get_current_review(TARGET, reviews_root=tmp_path).review_id == "review-1"

    (tmp_path / "reviews" / "review-taken.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ReviewRejected):
        create_rule_review(
            _review("review-taken", target_id="provision:test-labelling:0505", registry_id="provision:test-labelling:0505"),
            _audit(registry_id="provision:test-labelling:0505"),
            reviews_root=tmp_path,
        )
    assert (tmp_path / "reviews" / "review-taken.json").read_text(encoding="utf-8") == "{}\n"

    audit_path = tmp_path / "audit" / "audit-review-audit.json"
    audit_path.write_text("{}\n", encoding="utf-8")
    other = "provision:test-labelling:0506"
    with pytest.raises(ReviewRejected):
        create_rule_review(_review("review-audit", target_id=other, registry_id=other), _audit(registry_id=other), reviews_root=tmp_path)
    assert audit_path.read_text(encoding="utf-8") == "{}\n"
    assert get_current_review(other, reviews_root=tmp_path) is None

    (tmp_path / "review_index.json").write_text(
        json.dumps({"entries": [{"target_id": TARGET, "review_id": "review-1"}, {"target_id": TARGET, "review_id": "review-2"}]}),
        encoding="utf-8",
    )
    with pytest.raises(ReviewRejected):
        get_current_review(TARGET, reviews_root=tmp_path)

    (tmp_path / "review_index.json").write_text(
        json.dumps({"entries": [{"target_id": "provision:missing", "review_id": "review-missing"}]}),
        encoding="utf-8",
    )
    assert get_current_review("provision:missing", reviews_root=tmp_path) is None
    with pytest.raises(ReviewNotFound):
        get_rule_review("review-missing", reviews_root=tmp_path)
    status = get_packet_review_status("packet-missing", reviews_root=tmp_path)
    assert status.has_current_review is False
    assert status.eligible_for_assessment is False
    assert status.finding_permitted is False
    assert status.production_enabled is False
    with pytest.raises(ReviewRejected):
        create_rule_review(_review("review-protected"), _audit(), reviews_root=default_curated_legal_path())
