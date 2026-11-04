"""A production approval stays outside the customer assessment path."""

import hashlib
import inspect
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from modules.compliance_engine import production_approvals
from modules.compliance_engine.assessment import ASSESSMENT_VERSION, run_compliance_assessment
from modules.compliance_engine.legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS, SYNTHETIC_REGISTRY_ID
from modules.compliance_engine.production_approvals import (
    ApprovalStatus,
    ProductionApproval,
    create_production_review,
    default_approvals_root,
    transition_production_approval,
)
from modules.compliance_engine.rule_onboarding import AuditDisposition, CandidateAudit
from modules.compliance_engine.rule_packets import (
    FactRequirement,
    PacketCondition,
    PacketEvidenceReference,
    PacketStatus,
    RulePacket,
)
from modules.compliance_engine.rule_promotion import (
    EvidenceSnapshot,
    PromotionReadinessAssessment,
    ReadinessStatus,
    assess_rule_promotion_readiness,
    default_promotion_root,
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
    RuleTestCase,
    default_testing_root,
    record_rule_test_case,
    run_rule_test_case,
)
from modules.compliance_engine.rule_candidates import CandidateStatus
from modules.compliance_engine.rule_packet_evaluator import evaluate_rule_packets
from modules.compliance_engine.verified_assessment import run_verified_assessment
from modules.knowledge_base.provision_registry import project_root
from modules.review_app.api import create_app
from shared.schemas import ExtractedLabel
import modules.compliance_engine.assessment as assessment_module
import modules.compliance_engine.rule_packet_evaluator as evaluator_module
import modules.compliance_engine.verified_assessment as verified_module
import modules.review_app.api as review_api


TARGET = "provision:test-labelling:0504"
LIMITS = ["lot_or_batch_identifier has no resolver"]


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


def _ready(tmp_path):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    promotion = tmp_path / "promotion"
    create_rule_review(_review("review-1"), _audit(), reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    transition_rule_review(_review("review-2", ReviewStatus.UNDER_REVIEW, prior_review_id=current.review_id), reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    transition_rule_review(
        _review("review-3", ReviewStatus.APPROVED_FOR_TESTING, prior_review_id=current.review_id),
        reviews_root=reviews,
    )
    case = RuleTestCase(
        case_id="case-pass",
        fixture_kind=FixtureKind.CONTROLLED,
        target_kind=ReviewTargetKind.CANDIDATE,
        target_id=TARGET,
        registry_id=TARGET,
        label=ExtractedLabel(label_id="LABEL-M11", file_name="sample.pdf", product_name="Daily Nutrient Capsules"),
        proposal=RulePacket(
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
            condition=PacketCondition(condition_kind="fact_status_is", fact_name="product_name", expected_status="resolved"),
            created_by="human-reviewer",
            created_at="2026-11-04T00:00:00Z",
        ),
        expected_outcome=ExpectedOutcome.MATCH,
        expected_reason="The controlled name is present.",
        known_limitations=list(LIMITS),
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
    )
    record_rule_test_case(case, testing_root=testing, reviews_root=reviews)
    run_rule_test_case("case-pass", "run-pass", testing_root=testing, reviews_root=reviews)
    ready = assess_rule_promotion_readiness(
        TARGET,
        assessment_id="promo-ready",
        assessor="human-assessor",
        reviewed_at="2026-11-04T01:00:00Z",
        promotion_root=promotion,
        reviews_root=reviews,
        testing_root=testing,
    )
    return promotion, ready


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
        root / "data" / "rule_promotion" / "promotion_index.json",
    )
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def _store_tree(path: Path):
    if not path.exists():
        return {}
    return {
        item.relative_to(path).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in path.rglob("*")
        if item.is_file()
    }


def test_production_approval_does_not_enter_the_customer_path(tmp_path, monkeypatch):
    before = _hashes()
    default_index = (default_approvals_root() / "approval_index.json").read_bytes()
    default_tree = _store_tree(default_approvals_root())
    source = inspect.getsource(production_approvals)
    for name in (
        "record_decision",
        "record_rule_packet",
        "commit_rule_packet",
        "evaluate_gates",
        "evaluate_rule_packets",
        "run_compliance_assessment",
        "ComplianceFinding",
        "CuratedFinding",
    ):
        assert name not in source
    for module in (review_api, assessment_module, verified_module, evaluator_module):
        text = inspect.getsource(module)
        assert "production_approvals" not in text
        assert "approved_for_controlled_activation" not in text

    promotion, ready = _ready(tmp_path)
    assert ready.readiness_status == ReadinessStatus.READY_FOR_PROMOTION_REVIEW
    approvals = tmp_path / "approvals"
    pending = create_production_review(
        _approval(ready, "approval-1"),
        approvals_root=approvals,
        promotion_root=promotion,
    )
    approved = transition_production_approval(
        _approval(ready, "approval-2", ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION, prior_approval_id=pending.approval_id),
        approvals_root=approvals,
        promotion_root=promotion,
    )
    assert approved.copied_limitations == ready.copied_limitations
    assert approved.unresolved_items == ready.unresolved_items
    assert approved.eligible_for_assessment is False
    assert approved.finding_permitted is False
    assert approved.production_enabled is False
    assert approved.legal_verification == "not_verified"
    stored = (approvals / "approvals" / "approval-2.json").read_text(encoding="utf-8")
    assert "ComplianceFinding" not in stored
    assert "CuratedFinding" not in stored
    assert '"verified"' not in stored
    approved_bytes = (approvals / "approvals" / "approval-2.json").read_bytes()

    for registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        forged_promotion = tmp_path / f"promo-{registry_id[-4:]}"
        assessment = PromotionReadinessAssessment(
            assessment_id=f"promo-{registry_id[-4:]}",
            target_id=registry_id,
            registry_id=registry_id,
            reviewed_at="2026-11-04T00:00:00Z",
            assessor="human-assessor",
            evidence_snapshot=EvidenceSnapshot(),
            readiness_status=ReadinessStatus.READY_FOR_PROMOTION_REVIEW,
            readiness_reasons=["A forged file claims readiness."],
            testing_evidence="no testing evidence",
        )
        (forged_promotion / "assessments").mkdir(parents=True)
        (forged_promotion / "assessments" / f"{assessment.assessment_id}.json").write_text(
            assessment.model_dump_json(),
            encoding="utf-8",
        )
        (forged_promotion / "promotion_index.json").write_text(
            json.dumps({"entries": [{"target_id": registry_id, "assessment_id": assessment.assessment_id}]}),
            encoding="utf-8",
        )
        with pytest.raises(Exception):
            create_production_review(
                _approval(assessment, f"blocked-{registry_id[-4:]}"),
                approvals_root=tmp_path / f"approvals-{registry_id[-4:]}",
                promotion_root=forged_promotion,
            )

    synthetic = PromotionReadinessAssessment(
        assessment_id="promo-synthetic",
        target_id=SYNTHETIC_REGISTRY_ID,
        registry_id=SYNTHETIC_REGISTRY_ID,
        reviewed_at="2026-11-04T00:00:00Z",
        assessor="human-assessor",
        evidence_snapshot=EvidenceSnapshot(),
        readiness_status=ReadinessStatus.READY_FOR_PROMOTION_REVIEW,
        readiness_reasons=["A synthetic fixture is ready only in a temporary store."],
        testing_evidence="no testing evidence",
    )
    synthetic_promotion = tmp_path / "synthetic-promotion"
    (synthetic_promotion / "assessments").mkdir(parents=True)
    (synthetic_promotion / "assessments" / "promo-synthetic.json").write_text(synthetic.model_dump_json(), encoding="utf-8")
    (synthetic_promotion / "promotion_index.json").write_text(
        json.dumps({"entries": [{"target_id": SYNTHETIC_REGISTRY_ID, "assessment_id": "promo-synthetic"}]}),
        encoding="utf-8",
    )
    create_production_review(
        _approval(synthetic, "synthetic-approval"),
        approvals_root=tmp_path / "synthetic-approvals",
        promotion_root=synthetic_promotion,
    )
    with pytest.raises(Exception, match="synthetic"):
        create_production_review(
            _approval(synthetic, "synthetic-production"),
            approvals_root=default_approvals_root(),
            promotion_root=synthetic_promotion,
        )
    assert (default_approvals_root() / "approval_index.json").read_bytes() == default_index

    def refuse_approval_access(*args, **kwargs):
        raise AssertionError("The customer path read a production approval.")

    monkeypatch.setattr(production_approvals, "get_production_approval", refuse_approval_access)
    monkeypatch.setattr(production_approvals, "get_current_production_approval", refuse_approval_access)
    monkeypatch.setattr(production_approvals, "list_production_approvals", refuse_approval_access)
    monkeypatch.setattr(production_approvals, "default_approvals_root", refuse_approval_access)
    label = ExtractedLabel(label_id="LABEL-CUSTOMER", file_name="sample.pdf", product_name="Daily Nutrient Capsules")
    missing = tmp_path / "missing-registry"
    customer = run_compliance_assessment(label, registry_path=missing)
    verified = run_verified_assessment(label, registry_path=missing, curated_legal_path=tmp_path / "empty-legal")
    packets = evaluate_rule_packets(
        label,
        registry_path=missing,
        curated_legal_path=tmp_path / "empty-legal",
        rule_packet_path=tmp_path / "empty-packets",
    )
    client = TestClient(create_app(tmp_path / "jobs"))
    pdf = (project_root() / "tests" / "fixtures" / "labels" / "Fibre  New Jar.pdf").read_bytes()
    created = client.post("/jobs", files={"file": ("label.pdf", pdf, "application/pdf")})
    assert created.status_code == 201
    job_id = created.json()["job_id"]
    ran = client.post(f"/jobs/{job_id}/run")
    assert ran.status_code == 200
    result = client.get(f"/jobs/{job_id}/result")
    assert result.status_code == 200
    assert result.json()["assessment_version"] == "3.8"
    assert customer.assessment_version == ASSESSMENT_VERSION
    assert customer.violation_findings == []
    assert verified.violation_findings == []
    assert verified.module3.assessment_version == "3.8"
    assert packets.findings == []
    assert all(gate.eligible_for_assessment is False and gate.finding_permitted is False for gate in verified.gate_results)
    assert (approvals / "approvals" / "approval-2.json").read_bytes() == approved_bytes
    assert _hashes() == before
    assert _store_tree(default_approvals_root()) == default_tree
    assert json.loads((default_reviews_root() / "review_index.json").read_text(encoding="utf-8")) == {"entries": []}
    assert json.loads((default_testing_root() / "test_index.json").read_text(encoding="utf-8")) == {"cases": [], "runs": []}
    assert json.loads((default_promotion_root() / "promotion_index.json").read_text(encoding="utf-8")) == {"entries": []}
    assert json.loads(default_index) == {"entries": []}
