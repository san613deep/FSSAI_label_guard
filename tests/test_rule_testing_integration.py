"""Module 9 testing evidence stays outside production stores."""

import hashlib
import inspect
import json

import pytest

from modules.compliance_engine.assessment import ASSESSMENT_VERSION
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
    get_packet_review_status,
    transition_rule_review,
)
from modules.compliance_engine.rule_testing import (
    ExpectedOutcome,
    FixtureKind,
    RunResult,
    TestRejected as RejectedTest,
    default_testing_root,
    get_validation_summary,
    record_rule_test_case,
    run_rule_test_case,
)
from modules.compliance_engine import rule_testing
from modules.knowledge_base.provision_registry import project_root
from shared.schemas import ExtractedLabel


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


def _proposal():
    return RulePacket(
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
        eligible_for_assessment=False,
        finding_permitted=False,
    )


def _case():
    return rule_testing.RuleTestCase(
        case_id="synthetic-case",
        fixture_kind=FixtureKind.SYNTHETIC,
        target_kind=ReviewTargetKind.PACKET,
        target_id=PACKET_ID,
        registry_id=SYNTHETIC_REGISTRY_ID,
        rule_id="synthetic-rule",
        packet_id=PACKET_ID,
        label=ExtractedLabel(label_id="LABEL-SYNTHETIC", file_name="sample.pdf", product_name="Daily Nutrient Capsules"),
        proposal=_proposal(),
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
    )
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def _tree(path):
    if not path.exists():
        return {}
    return {
        item.relative_to(path).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in path.rglob("*")
        if item.is_file() and item.suffix != ".pdf"
    }


def test_synthetic_testing_does_not_enable_a_production_rule(tmp_path):
    before = _hashes()
    protected = {
        "legal": _tree(project_root() / "data" / "curated_legal"),
        "packets": _tree(project_root() / "data" / "curated_rule_packets"),
        "reviews": _tree(project_root() / "data" / "rule_reviews"),
        "registry": _tree(project_root() / "data" / "verified_provisions"),
        "testing": _tree(default_testing_root()),
    }
    source = inspect.getsource(rule_testing)
    for name in (
        "record_decision",
        "record_rule_packet",
        "commit_rule_packet",
        "evaluate_rule_packets",
        "run_compliance_assessment",
        "CuratedFinding",
        "ComplianceFinding",
    ):
        assert name not in source
    assert ASSESSMENT_VERSION == "3.8"

    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    approved = _approve(reviews)
    review_bytes = (reviews / "reviews" / f"{approved.review_id}.json").read_bytes()
    record_rule_test_case(_case(), testing_root=testing, reviews_root=reviews)
    passed = run_rule_test_case("synthetic-case", "synthetic-run", testing_root=testing, reviews_root=reviews)
    assert passed.result == RunResult.PASSED
    assert passed.eligible_for_assessment is False
    assert passed.finding_permitted is False
    assert passed.production_enabled is False
    assert passed.legal_verification == "not_verified"
    stored = (testing / "test_runs" / "synthetic-run.json").read_text(encoding="utf-8")
    assert "CuratedFinding" not in stored
    assert "ComplianceFinding" not in stored
    assert (reviews / "reviews" / f"{approved.review_id}.json").read_bytes() == review_bytes
    status = get_packet_review_status(PACKET_ID, reviews_root=reviews)
    assert status.approved_for_testing is True
    assert status.eligible_for_assessment is False
    assert status.finding_permitted is False
    assert status.production_enabled is False
    summary = get_validation_summary(PACKET_ID, testing_root=testing, reviews_root=reviews)
    assert summary.testing_evidence == "testing evidence available"
    assert summary.passed_count == 1
    assert summary.eligible_for_assessment is False

    human = _audit("provision:test-labelling:9001", AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW)
    human_reviews = tmp_path / "human-reviews"
    create_rule_review(
        _review("human-1", human.registry_id, target_id=human.registry_id, target_kind=ReviewTargetKind.CANDIDATE, packet_id=None, rule_id=None, candidate_disposition=human.disposition),
        human,
        reviews_root=human_reviews,
    )
    with pytest.raises(RejectedTest):
        record_rule_test_case(
            _case().model_copy(update={
                "case_id": "human-case",
                "fixture_kind": FixtureKind.CONTROLLED,
                "target_kind": ReviewTargetKind.CANDIDATE,
                "target_id": human.registry_id,
                "registry_id": human.registry_id,
                "packet_id": None,
                "proposal": None,
            }),
            testing_root=testing,
            reviews_root=human_reviews,
        )

    for disposition in (AuditDisposition.BLOCKED, AuditDisposition.INSUFFICIENT_EVIDENCE):
        audit = _audit("provision:test-labelling:0504", disposition)
        with pytest.raises(Exception):
            create_rule_review(
                _review("refused", audit.registry_id, target_id=audit.registry_id, target_kind=ReviewTargetKind.CANDIDATE, packet_id=None, candidate_disposition=disposition),
                audit,
                reviews_root=tmp_path / "refused-reviews",
            )
    for registry_id in NON_ENFORCEABLE_IDS:
        forged = tmp_path / f"forged-{registry_id[-4:]}"
        (forged / "reviews").mkdir(parents=True)
        review = _review(
            "forged-1",
            registry_id,
            ReviewStatus.APPROVED_FOR_TESTING,
            target_kind=ReviewTargetKind.CANDIDATE,
            target_id=registry_id,
            packet_id=None,
            candidate_disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
        )
        (forged / "reviews" / "forged-1.json").write_text(review.model_dump_json(), encoding="utf-8")
        (forged / "review_index.json").write_text(
            json.dumps({"entries": [{"target_id": registry_id, "review_id": "forged-1"}]}),
            encoding="utf-8",
        )
        with pytest.raises(RejectedTest):
            record_rule_test_case(
                _case().model_copy(update={
                    "case_id": f"blocked-{registry_id[-4:]}",
                    "fixture_kind": FixtureKind.CONTROLLED,
                    "target_kind": ReviewTargetKind.CANDIDATE,
                    "target_id": registry_id,
                    "registry_id": registry_id,
                    "packet_id": None,
                    "proposal": None,
                }),
                testing_root=testing,
                reviews_root=forged,
            )

    blocked_review = tmp_path / "blocked-review"
    (blocked_review / "reviews").mkdir(parents=True)
    forged_review = _review("forged-blocked", "provision:test-labelling:0504", ReviewStatus.APPROVED_FOR_TESTING, target_kind=ReviewTargetKind.CANDIDATE, target_id="provision:test-labelling:0504", packet_id=None, candidate_disposition=AuditDisposition.BLOCKED)
    (blocked_review / "reviews" / "forged-blocked.json").write_text(forged_review.model_dump_json(), encoding="utf-8")
    (blocked_review / "review_index.json").write_text(
        json.dumps({"entries": [{"target_id": "provision:test-labelling:0504", "review_id": "forged-blocked"}]}),
        encoding="utf-8",
    )
    with pytest.raises(RejectedTest):
        record_rule_test_case(
            _case().model_copy(update={
                "case_id": "forged-blocked-case",
                "fixture_kind": FixtureKind.CONTROLLED,
                "target_kind": ReviewTargetKind.CANDIDATE,
                "target_id": "provision:test-labelling:0504",
                "registry_id": "provision:test-labelling:0504",
                "packet_id": None,
                "proposal": None,
            }),
            testing_root=testing,
            reviews_root=blocked_review,
        )

    with pytest.raises(RejectedTest):
        record_rule_test_case(_case(), testing_root=default_testing_root(), reviews_root=reviews)
    assert _hashes() == before
    assert _tree(project_root() / "data" / "curated_legal") == protected["legal"]
    assert _tree(project_root() / "data" / "curated_rule_packets") == protected["packets"]
    assert _tree(project_root() / "data" / "rule_reviews") == protected["reviews"]
    assert _tree(project_root() / "data" / "verified_provisions") == protected["registry"]
    assert _tree(default_testing_root()) == protected["testing"]
    assert json.loads((default_reviews_root() / "review_index.json").read_text(encoding="utf-8")) == {"entries": []}
    assert json.loads((default_testing_root() / "test_index.json").read_text(encoding="utf-8")) == {"cases": [], "runs": []}
