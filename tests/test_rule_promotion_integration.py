"""A ready promotion assessment does not enter the customer assessment path."""

import hashlib
import inspect
import json

import pytest

from modules.compliance_engine import rule_promotion
from modules.compliance_engine.assessment import ASSESSMENT_VERSION, run_compliance_assessment
from modules.compliance_engine.legal_decisions import SYNTHETIC_ORIGINAL_PROVISION_ID, SYNTHETIC_REGISTRY_ID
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
    default_reviews_root,
    get_current_review,
    transition_rule_review,
)
from modules.compliance_engine.rule_testing import (
    ExpectedOutcome,
    FixtureKind,
    ObservedOutcome,
    RuleTestCase,
    RuleTestRun,
    RunResult,
    default_testing_root,
    record_rule_test_case,
    run_rule_test_case,
)
from modules.compliance_engine.rule_promotion import (
    ReadinessStatus,
    assess_rule_promotion_readiness,
    default_promotion_root,
)
from modules.compliance_engine.verified_assessment import run_verified_assessment
from modules.knowledge_base.provision_registry import project_root
from shared.schemas import ExtractedLabel
import modules.compliance_engine.assessment as assessment_module
import modules.compliance_engine.rule_packet_evaluator as evaluator_module
import modules.compliance_engine.verified_assessment as verified_module
import modules.review_app.api as review_api


NON_ENFORCEABLE_IDS = (
    "provision:fssai-labelling-display-original:0369",
    "provision:fssai-labelling-display-original:0373",
    "provision:fssai-labelling-display-original:0434",
)
PACKET_ID = "synthetic-rule--1"
GAPS = ["lot_or_batch_identifier has no resolver"]


def _audit(registry_id, disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW):
    return CandidateAudit(
        registry_id=registry_id,
        candidate_status=CandidateStatus.CANDIDATE_FOR_REVIEW,
        disposition=disposition,
        reason="The audit recorded this disposition.",
    )


def _review(review_id, registry_id, status=ReviewStatus.DRAFT, **overrides):
    values = {
        "review_id": review_id,
        "target_kind": ReviewTargetKind.PACKET,
        "target_id": PACKET_ID,
        "registry_id": registry_id,
        "rule_id": "synthetic-rule",
        "packet_id": PACKET_ID,
        "lifecycle_status": status,
        "candidate_disposition": AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
        "reviewer": "human-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "The reviewer recorded this step.",
        "copied_limitations": list(GAPS),
        "prior_review_id": None,
    }
    values.update(overrides)
    return RuleReview(**values)


def _approve(reviews):
    audit = _audit(SYNTHETIC_REGISTRY_ID)
    create_rule_review(_review("synthetic-1", SYNTHETIC_REGISTRY_ID), audit, reviews_root=reviews)
    current = get_current_review(PACKET_ID, reviews_root=reviews)
    transition_rule_review(
        _review("synthetic-2", SYNTHETIC_REGISTRY_ID, ReviewStatus.UNDER_REVIEW, prior_review_id=current.review_id),
        reviews_root=reviews,
    )
    current = get_current_review(PACKET_ID, reviews_root=reviews)
    return transition_rule_review(
        _review("synthetic-3", SYNTHETIC_REGISTRY_ID, ReviewStatus.APPROVED_FOR_TESTING, prior_review_id=current.review_id),
        reviews_root=reviews,
    )


def _case():
    return RuleTestCase(
        case_id="synthetic-case",
        fixture_kind=FixtureKind.SYNTHETIC,
        target_kind=ReviewTargetKind.PACKET,
        target_id=PACKET_ID,
        registry_id=SYNTHETIC_REGISTRY_ID,
        rule_id="synthetic-rule",
        packet_id=PACKET_ID,
        label=ExtractedLabel(label_id="LABEL-SYNTHETIC", file_name="sample.pdf", product_name="Daily Nutrient Capsules"),
        proposal=RulePacket(
            packet_id=PACKET_ID,
            rule_id="synthetic-rule",
            title="synthetic-rule",
            description="A synthetic test proposal.",
            version="1",
            status=PacketStatus.DRAFT,
            registry_id=SYNTHETIC_REGISTRY_ID,
            original_provision_id=SYNTHETIC_ORIGINAL_PROVISION_ID,
            source_document_id="test-synthetic-verified",
            evidence_references=[PacketEvidenceReference(evidence_role="original_gazette", registry_id=SYNTHETIC_REGISTRY_ID)],
            required_facts=[FactRequirement(fact_name="product_name")],
            condition=PacketCondition(condition_kind="fact_status_is", fact_name="product_name", expected_status="resolved"),
            created_by="human-reviewer",
            created_at="2026-11-04T00:00:00Z",
        ),
        expected_outcome=ExpectedOutcome.MATCH,
        expected_reason="The synthetic name is present.",
        known_limitations=list(GAPS),
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
    )


def _hashes():
    root = project_root()
    paths = (
        root / "data" / "verified_provisions" / "registry_summary.json",
        root / "data" / "verified_provisions" / "provision_registry.json",
        root / "data" / "verified_provisions" / "evidence_registry.json",
        root / "data" / "curated_legal" / "decision_index.json",
        root / "data" / "curated_rule_packets" / "rule_index.json",
        root / "data" / "rule_reviews" / "review_index.json",
        root / "data" / "rule_testing" / "test_index.json",
    )
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def _passed_run(registry_id):
    return RuleTestRun(
        run_id="passed-run",
        case_id="passed-case",
        target_id=registry_id,
        registry_id=registry_id,
        review_id="forged-1",
        review_status=ReviewStatus.APPROVED_FOR_TESTING,
        executed_at="2026-11-04T00:00:00Z",
        observed_outcome=ObservedOutcome.MATCH,
        expected_outcome=ExpectedOutcome.MATCH,
        result=RunResult.PASSED,
        expectation_met=True,
        copied_limitations=list(GAPS),
        source_label_id="LABEL-FORGED",
    )


def _store_passed_run(testing, registry_id):
    (testing / "test_cases").mkdir(parents=True)
    (testing / "test_runs").mkdir(parents=True)
    case = RuleTestCase(
        case_id="passed-case",
        fixture_kind=FixtureKind.CONTROLLED,
        target_kind=ReviewTargetKind.CANDIDATE,
        target_id=registry_id,
        registry_id=registry_id,
        label=ExtractedLabel(label_id="LABEL-FORGED", file_name="sample.pdf", product_name="Daily Nutrient Capsules"),
        expected_outcome=ExpectedOutcome.MATCH,
        expected_reason="A forged run must not create readiness for a blocked provision.",
        known_limitations=list(GAPS),
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
    )
    (testing / "test_cases" / "passed-case.json").write_text(case.model_dump_json(), encoding="utf-8")
    (testing / "test_runs" / "passed-run.json").write_text(_passed_run(registry_id).model_dump_json(), encoding="utf-8")


def _forged_review(reviews, registry_id, disposition):
    (reviews / "reviews").mkdir(parents=True)
    review = RuleReview(
        review_id="forged-1",
        target_kind=ReviewTargetKind.CANDIDATE,
        target_id=registry_id,
        registry_id=registry_id,
        lifecycle_status=ReviewStatus.APPROVED_FOR_TESTING,
        candidate_disposition=disposition,
        reviewer="human-reviewer",
        reviewed_at="2026-11-04T00:00:00Z",
        reason="The file was forged for the test.",
        copied_limitations=list(GAPS),
    )
    (reviews / "reviews" / "forged-1.json").write_text(review.model_dump_json(), encoding="utf-8")
    (reviews / "review_index.json").write_text(
        json.dumps({"entries": [{"target_id": registry_id, "review_id": "forged-1"}]}),
        encoding="utf-8",
    )


def test_promotion_readiness_stays_outside_the_customer_path(tmp_path, monkeypatch):
    before = _hashes()
    source = inspect.getsource(rule_promotion)
    for name in (
        "record_decision",
        "record_rule_packet",
        "commit_rule_packet",
        "evaluate_gates",
        "evaluate_rule_packets",
        "ComplianceFinding",
        "CuratedFinding",
    ):
        assert name not in source
    for module in (review_api, assessment_module, verified_module, evaluator_module):
        text = inspect.getsource(module)
        assert "rule_promotion" not in text
        assert "ready_for_promotion_review" not in text

    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    promotion = tmp_path / "promotion"
    _approve(reviews)
    record_rule_test_case(_case(), testing_root=testing, reviews_root=reviews)
    run_rule_test_case("synthetic-case", "synthetic-run", testing_root=testing, reviews_root=reviews)
    ready = assess_rule_promotion_readiness(
        PACKET_ID,
        assessment_id="synthetic-ready",
        assessor="human-assessor",
        reviewed_at="2026-11-04T01:00:00Z",
        promotion_root=promotion,
        reviews_root=reviews,
        testing_root=testing,
    )
    assert ready.readiness_status == ReadinessStatus.READY_FOR_PROMOTION_REVIEW
    assert ready.eligible_for_assessment is False
    assert ready.finding_permitted is False
    assert ready.production_enabled is False
    assert ready.legal_verification == "not_verified"
    ready_bytes = (promotion / "assessments" / "synthetic-ready.json").read_bytes()

    for disposition, expected in (
        (AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW, ReadinessStatus.NEEDS_HUMAN_REVIEW),
        (AuditDisposition.BLOCKED, ReadinessStatus.BLOCKED),
        (AuditDisposition.INSUFFICIENT_EVIDENCE, ReadinessStatus.INSUFFICIENT_EVIDENCE),
    ):
        registry_id = f"provision:test-labelling:{disposition.value[:8]}"
        forged_reviews = tmp_path / f"reviews-{disposition.value}"
        _forged_review(forged_reviews, registry_id, disposition)
        assessed = assess_rule_promotion_readiness(
            registry_id,
            assessment_id=f"forged-{disposition.value}",
            assessor="human-assessor",
            reviewed_at="2026-11-04T01:00:00Z",
            promotion_root=promotion,
            reviews_root=forged_reviews,
            testing_root=tmp_path / f"testing-{disposition.value}",
        )
        assert assessed.readiness_status == expected
        assert assessed.readiness_status != ReadinessStatus.READY_FOR_PROMOTION_REVIEW

    for registry_id in NON_ENFORCEABLE_IDS:
        forged_reviews = tmp_path / f"blocked-{registry_id[-4:]}"
        forged_testing = tmp_path / f"runs-{registry_id[-4:]}"
        _forged_review(forged_reviews, registry_id, AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW)
        _store_passed_run(forged_testing, registry_id)
        assessed = assess_rule_promotion_readiness(
            registry_id,
            assessment_id=f"nonenforceable-{registry_id[-4:]}",
            assessor="human-assessor",
            reviewed_at="2026-11-04T01:00:00Z",
            promotion_root=promotion,
            reviews_root=forged_reviews,
            testing_root=forged_testing,
        )
        assert assessed.readiness_status == ReadinessStatus.BLOCKED
        assert assessed.passed_count == 1

    with pytest.raises(Exception, match="synthetic"):
        assess_rule_promotion_readiness(
            PACKET_ID,
            assessment_id="synthetic-production",
            assessor="human-assessor",
            reviewed_at="2026-11-04T01:00:00Z",
            reviews_root=reviews,
            testing_root=testing,
        )

    def refuse_promotion_read(*args, **kwargs):
        raise AssertionError("The customer path read a promotion assessment.")

    monkeypatch.setattr(rule_promotion, "get_promotion_assessment", refuse_promotion_read)
    monkeypatch.setattr(rule_promotion, "get_current_promotion_assessment", refuse_promotion_read)
    monkeypatch.setattr(rule_promotion, "list_promotion_assessments", refuse_promotion_read)
    label = ExtractedLabel(label_id="LABEL-CUSTOMER", file_name="sample.pdf", product_name="Daily Nutrient Capsules")
    missing_registry = tmp_path / "missing-registry"
    customer = run_compliance_assessment(label, registry_path=missing_registry)
    verified = run_verified_assessment(
        label,
        registry_path=missing_registry,
        curated_legal_path=tmp_path / "empty-legal",
    )
    assert customer.assessment_version == "3.8"
    assert customer.violation_findings == []
    assert verified.module3.assessment_version == ASSESSMENT_VERSION
    assert verified.violation_findings == []
    assert all(gate.eligible_for_assessment is False and gate.finding_permitted is False for gate in verified.gate_results)
    assert (promotion / "assessments" / "synthetic-ready.json").read_bytes() == ready_bytes
    assert _hashes() == before
    assert json.loads((default_reviews_root() / "review_index.json").read_text(encoding="utf-8")) == {"entries": []}
    assert json.loads((default_testing_root() / "test_index.json").read_text(encoding="utf-8")) == {"cases": [], "runs": []}
    assert json.loads((default_promotion_root() / "promotion_index.json").read_text(encoding="utf-8")) == {"entries": []}
