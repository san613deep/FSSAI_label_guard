"""Promotion readiness reads review and test history without enabling a rule."""

import json

import pytest

from modules.compliance_engine.legal_decisions import default_curated_legal_path
from modules.compliance_engine.rule_candidates import CandidateStatus
from modules.compliance_engine.rule_onboarding import AuditDisposition, CandidateAudit
from modules.compliance_engine.rule_packets import (
    FactRequirement,
    PacketCondition,
    PacketEvidenceReference,
    PacketStatus,
    RulePacket,
)
from modules.compliance_engine.rule_reviews import (
    ReviewStatus,
    ReviewTargetKind,
    RuleReview,
    create_rule_review,
    get_current_review,
    transition_rule_review,
)
from modules.compliance_engine.rule_testing import (
    ExpectedOutcome,
    FixtureKind,
    RuleTestCase,
    record_rule_test_case,
    run_rule_test_case,
)
from modules.compliance_engine.rule_promotion import (
    ReadinessStatus,
    assess_rule_promotion_readiness,
    get_current_promotion_assessment,
    list_promotion_assessments,
)
from shared.schemas import ExtractedLabel


TARGET = "provision:test-labelling:0504"
LIMITS = ["lot_or_batch_identifier has no resolver"]
_LIMITATIONS_REMAIN = "Inherited limitations remain visible and are not resolved."
_UNCHANGED = "This is a reassessment of unchanged evidence."


def _audit():
    return CandidateAudit(
        registry_id=TARGET,
        candidate_status=CandidateStatus.CANDIDATE_FOR_REVIEW,
        disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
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


def _approve(reviews, final=ReviewStatus.APPROVED_FOR_TESTING):
    create_rule_review(_review("review-1"), _audit(), reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    transition_rule_review(
        _review("review-2", ReviewStatus.UNDER_REVIEW, prior_review_id=current.review_id),
        reviews_root=reviews,
    )
    if final == ReviewStatus.UNDER_REVIEW:
        return get_current_review(TARGET, reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    return transition_rule_review(
        _review("review-3", final, prior_review_id=current.review_id),
        reviews_root=reviews,
    )


def _label(name="Daily Nutrient Capsules"):
    return ExtractedLabel(label_id="LABEL-TEST", file_name="sample.pdf", product_name=name)


def _proposal(condition, *, human=False):
    return RulePacket(
        packet_id="fixture-rule--1",
        rule_id="fixture-rule",
        title="fixture-rule",
        description="A controlled test proposal.",
        version="1",
        status=PacketStatus.DRAFT,
        registry_id=TARGET,
        original_provision_id="test-labelling:0504",
        source_document_id="test-labelling",
        evidence_references=[PacketEvidenceReference(evidence_role="original_gazette", registry_id=TARGET)],
        required_facts=[FactRequirement(fact_name="product_name")],
        condition=condition,
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
        human_review_required=human,
    )


def _case(case_id, expected, *, label=None, condition=None, human=False):
    return RuleTestCase(
        case_id=case_id,
        fixture_kind=FixtureKind.CONTROLLED,
        target_kind=ReviewTargetKind.CANDIDATE,
        target_id=TARGET,
        registry_id=TARGET,
        label=label if label is not None else _label(),
        proposal=_proposal(
            condition or PacketCondition(condition_kind="fact_status_is", fact_name="product_name", expected_status="resolved"),
            human=human,
        ),
        expected_outcome=expected,
        expected_reason="The controlled expectation is recorded.",
        known_limitations=list(LIMITS),
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
    )


def _assess(promotion, reviews, testing, assessment_id):
    return assess_rule_promotion_readiness(
        TARGET,
        assessment_id=assessment_id,
        assessor="human-assessor",
        reviewed_at="2026-11-04T01:00:00Z",
        promotion_root=promotion,
        reviews_root=reviews,
        testing_root=testing,
    )


def test_missing_review_or_testing_evidence_is_not_ready(tmp_path):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    promotion = tmp_path / "promotion"
    missing = _assess(promotion, tmp_path / "empty-reviews", testing, "assess-missing")
    assert missing.readiness_status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert missing.review_id is None
    assert missing.evidence_snapshot.review_id is None

    _approve(reviews, ReviewStatus.UNDER_REVIEW)
    held = _assess(promotion, reviews, testing, "assess-held")
    assert held.readiness_status == ReadinessStatus.NEEDS_HUMAN_REVIEW
    assert held.readiness_status != ReadinessStatus.READY_FOR_PROMOTION_REVIEW

    approved = tmp_path / "approved-reviews"
    quiet = tmp_path / "quiet-testing"
    _approve(approved)
    empty = _assess(promotion, approved, quiet, "assess-empty")
    assert empty.readiness_status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert empty.readiness_reasons == ["no_test_cases", "no_test_runs"]

    record_rule_test_case(_case("case-idle", ExpectedOutcome.MATCH), testing_root=quiet, reviews_root=approved)
    idle = _assess(promotion, approved, quiet, "assess-idle")
    assert idle.readiness_status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "test_case_not_run" in idle.readiness_reasons
    assert "no_test_runs" in idle.readiness_reasons
    assert idle.readiness_status != ReadinessStatus.READY_FOR_PROMOTION_REVIEW


def test_a_passed_run_is_ready_and_later_evidence_needs_a_new_assessment(tmp_path, monkeypatch):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    promotion = tmp_path / "promotion"
    approved = _approve(reviews)
    record_rule_test_case(_case("case-pass", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    run_rule_test_case("case-pass", "run-pass", testing_root=testing, reviews_root=reviews)
    ready = _assess(promotion, reviews, testing, "assess-ready")
    assert ready.readiness_status == ReadinessStatus.READY_FOR_PROMOTION_REVIEW
    assert ready.copied_limitations == LIMITS
    assert _LIMITATIONS_REMAIN in ready.readiness_reasons
    assert ready.evidence_snapshot.review_id == approved.review_id
    assert ready.evidence_snapshot.test_case_ids == ["case-pass"]
    assert ready.evidence_snapshot.test_run_ids == ["run-pass"]
    assert ready.evidence_snapshot.run_results[0].result.value == "passed"
    assert ready.eligible_for_assessment is False
    assert ready.finding_permitted is False
    assert ready.production_enabled is False
    assert ready.legal_verification == "not_verified"
    original = (promotion / "assessments" / "assess-ready.json").read_bytes()

    run_rule_test_case("case-pass", "run-later", testing_root=testing, reviews_root=reviews)
    assert (promotion / "assessments" / "assess-ready.json").read_bytes() == original
    assert "run-later" not in original.decode("utf-8")

    again = _assess(promotion, reviews, testing, "assess-again")
    assert again.prior_assessment_id == "assess-ready"
    assert again.evidence_snapshot.test_run_ids == ["run-later", "run-pass"]
    assert (promotion / "assessments" / "assess-ready.json").read_bytes() == original
    assert _UNCHANGED not in again.readiness_reasons

    same = _assess(promotion, reviews, testing, "assess-same")
    assert same.prior_assessment_id == "assess-again"
    assert _UNCHANGED in same.readiness_reasons
    assert LIMITS == [item for item in same.copied_limitations if item in LIMITS]

    for folder, name, field in (
        (reviews / "reviews", f"{approved.review_id}.json", "copied_limitations"),
        (testing / "test_cases", "case-pass.json", "known_limitations"),
        (testing / "test_runs", "run-pass.json", "copied_limitations"),
        (testing / "test_runs", "run-later.json", "copied_limitations"),
    ):
        path = folder / name
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[field] = []
        path.write_text(json.dumps(payload), encoding="utf-8")
    kept = _assess(promotion, reviews, testing, "assess-kept")
    assert LIMITS[0] in kept.copied_limitations

    record_rule_test_case(
        _case(
            "case-miss",
            ExpectedOutcome.MATCH,
            condition=PacketCondition(condition_kind="fact_value_equals", fact_name="product_name", expected_value="Other Name"),
        ),
        testing_root=testing,
        reviews_root=reviews,
    )
    run_rule_test_case("case-miss", "run-miss", testing_root=testing, reviews_root=reviews)
    failed = _assess(promotion, reviews, testing, "assess-failed")
    assert failed.readiness_status == ReadinessStatus.BLOCKED
    assert failed.passed_count >= 1
    assert failed.failed_count == 1

    blocked_root = tmp_path / "blocked"
    blocked_reviews = blocked_root / "reviews"
    blocked_testing = blocked_root / "testing"
    _approve(blocked_reviews)
    record_rule_test_case(_case("case-held", ExpectedOutcome.BLOCKED, human=True), testing_root=blocked_testing, reviews_root=blocked_reviews)
    run_rule_test_case("case-held", "run-held", testing_root=blocked_testing, reviews_root=blocked_reviews)
    assert _assess(blocked_root / "promotion", blocked_reviews, blocked_testing, "assess-blocked").readiness_status == ReadinessStatus.BLOCKED

    open_root = tmp_path / "open"
    open_reviews = open_root / "reviews"
    open_testing = open_root / "testing"
    _approve(open_reviews)
    record_rule_test_case(_case("case-open", ExpectedOutcome.UNRESOLVED, label=_label(None)), testing_root=open_testing, reviews_root=open_reviews)
    run_rule_test_case("case-open", "run-open", testing_root=open_testing, reviews_root=open_reviews)
    assert _assess(open_root / "promotion", open_reviews, open_testing, "assess-open").readiness_status == ReadinessStatus.NEEDS_HUMAN_REVIEW

    def explode(label, extraction_data=None):
        raise RuntimeError("fact resolution failed")

    error_root = tmp_path / "error"
    error_reviews = error_root / "reviews"
    error_testing = error_root / "testing"
    _approve(error_reviews)
    record_rule_test_case(_case("case-error", ExpectedOutcome.MATCH), testing_root=error_testing, reviews_root=error_reviews)
    monkeypatch.setattr("modules.compliance_engine.rule_testing.resolve_label_facts", explode)
    run_rule_test_case("case-error", "run-error", testing_root=error_testing, reviews_root=error_reviews)
    assert _assess(error_root / "promotion", error_reviews, error_testing, "assess-error").readiness_status == ReadinessStatus.BLOCKED


def test_existing_promotion_files_and_protected_roots_are_refused(tmp_path):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    promotion = tmp_path / "promotion"
    _approve(reviews)
    record_rule_test_case(_case("case-pass", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    run_rule_test_case("case-pass", "run-pass", testing_root=testing, reviews_root=reviews)
    _assess(promotion, reviews, testing, "assess-ready")
    audit = promotion / "audit" / "audit-taken.json"
    audit.write_text("{}\n", encoding="utf-8")
    with pytest.raises(Exception, match="cannot be edited"):
        _assess(promotion, reviews, testing, "taken")
    assert audit.read_text(encoding="utf-8") == "{}\n"
    assert "taken" not in (promotion / "promotion_index.json").read_text(encoding="utf-8")
    with pytest.raises(Exception, match="regulatory"):
        _assess(default_curated_legal_path(), reviews, testing, "assess-protected")
    (promotion / "promotion_index.json").write_text(
        json.dumps({"entries": [
            {"target_id": TARGET, "assessment_id": "assess-ready"},
            {"target_id": TARGET, "assessment_id": "assess-other"},
        ]}),
        encoding="utf-8",
    )
    with pytest.raises(Exception, match="More than one current assessment"):
        get_current_promotion_assessment(TARGET, promotion_root=promotion)
    listed = list_promotion_assessments(promotion_root=tmp_path / "empty-promotion")
    assert listed == []
