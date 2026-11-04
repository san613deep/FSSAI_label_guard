"""Controlled rule tests record outcomes without enabling a rule."""

import json

import pytest

from modules.compliance_engine.legal_decisions import default_curated_legal_path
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
    ObservedOutcome,
    RuleTestCase,
    RunResult,
    TestNotFound as MissingTest,
    TestRejected as RejectedTest,
    _classify_observation,
    get_rule_test_run,
    get_validation_summary,
    list_rule_test_cases,
    record_rule_test_case,
    run_rule_test_case,
    run_rule_test_suite,
)
from modules.compliance_engine.rule_candidates import CandidateStatus
from shared.schemas import ExtractedLabel


TARGET = "provision:test-labelling:0504"
LIMITS = ["lot_or_batch_identifier has no resolver"]


def _audit(registry_id=TARGET, disposition=AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW):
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


def _approve(reviews):
    create_rule_review(_review("review-1"), _audit(), reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    started = _review("review-2", ReviewStatus.UNDER_REVIEW, prior_review_id=current.review_id)
    transition_rule_review(started, reviews_root=reviews)
    current = get_current_review(TARGET, reviews_root=reviews)
    approved = _review("review-3", ReviewStatus.APPROVED_FOR_TESTING, prior_review_id=current.review_id)
    return transition_rule_review(approved, reviews_root=reviews)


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
        eligible_for_assessment=False,
        finding_permitted=False,
    )


def _case(case_id, expected, *, label=None, condition=None, human=False, limitations=None):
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
        known_limitations=list(LIMITS if limitations is None else limitations),
        created_by="human-reviewer",
        created_at="2026-11-04T00:00:00Z",
    )


def test_approved_cases_record_match_mismatch_and_unresolved_without_a_finding(tmp_path):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    _approve(reviews)
    record_rule_test_case(_case("case-match", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    passed = run_rule_test_case("case-match", "run-match", testing_root=testing, reviews_root=reviews)
    assert passed.result == RunResult.PASSED
    assert passed.expectation_met is True
    assert passed.observed_outcome == ObservedOutcome.MATCH
    assert passed.copied_limitations == LIMITS
    assert passed.eligible_for_assessment is False
    assert passed.finding_permitted is False
    assert passed.production_enabled is False
    assert passed.legal_verification == "not_verified"

    record_rule_test_case(
        _case(
            "case-miss",
            ExpectedOutcome.MATCH,
            condition=PacketCondition(condition_kind="fact_value_equals", fact_name="product_name", expected_value="Other Name"),
        ),
        testing_root=testing,
        reviews_root=reviews,
    )
    failed = run_rule_test_case("case-miss", "run-miss", testing_root=testing, reviews_root=reviews)
    assert failed.result == RunResult.FAILED
    assert failed.observed_outcome == ObservedOutcome.NO_MATCH
    assert failed.expectation_met is False

    record_rule_test_case(
        _case("case-open", ExpectedOutcome.UNRESOLVED, label=_label(None)),
        testing_root=testing,
        reviews_root=reviews,
    )
    unresolved = run_rule_test_case("case-open", "run-open", testing_root=testing, reviews_root=reviews)
    assert unresolved.result == RunResult.UNRESOLVED
    assert unresolved.expectation_met is True
    assert unresolved.observed_outcome == ObservedOutcome.UNRESOLVED

    record_rule_test_case(
        _case("case-held", ExpectedOutcome.BLOCKED, human=True),
        testing_root=testing,
        reviews_root=reviews,
    )
    blocked = run_rule_test_case("case-held", "run-held", testing_root=testing, reviews_root=reviews)
    assert blocked.result == RunResult.BLOCKED
    assert blocked.expectation_met is True
    stored = (testing / "test_runs" / "run-match.json").read_text(encoding="utf-8")
    assert "CuratedFinding" not in stored
    assert "ComplianceFinding" not in stored


def test_an_unsupported_condition_stays_unresolved_and_an_error_is_one_run(tmp_path, monkeypatch):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    _approve(reviews)
    stored = record_rule_test_case(_case("case-match", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    unsupported = PacketCondition.model_construct(condition_kind="always_true", fact_name="product_name")
    values = stored.proposal.model_dump()
    values.pop("condition")
    proposal = RulePacket.model_construct(**values, condition=unsupported)
    payload = stored.model_dump()
    payload["proposal"] = proposal
    case = RuleTestCase.model_construct(**payload)
    observed, reasons, unresolved, _blocking = _classify_observation(case)
    assert observed == ObservedOutcome.UNRESOLVED
    assert reasons == ["Module 9 does not support condition type 'always_true'."]
    assert unresolved == reasons
    assert observed != ObservedOutcome.MATCH

    def explode(label, extraction_data=None):
        raise RuntimeError("fact resolution failed")

    monkeypatch.setattr("modules.compliance_engine.rule_testing.resolve_label_facts", explode)
    errored = run_rule_test_case("case-match", "run-error", testing_root=testing, reviews_root=reviews)
    assert errored.result == RunResult.ERROR
    assert errored.expectation_met is False
    assert errored.observed_outcome is None
    assert errored.reasons == ["RuntimeError: fact resolution failed"]
    text = (testing / "test_runs" / "run-error.json").read_text(encoding="utf-8")
    assert "traceback" not in text.casefold()
    assert "CuratedFinding" not in text
    original = (testing / "test_runs" / "run-error.json").read_bytes()
    with pytest.raises(RejectedTest):
        run_rule_test_case("case-match", "run-error", testing_root=testing, reviews_root=reviews)
    assert (testing / "test_runs" / "run-error.json").read_bytes() == original


def test_history_governance_and_protected_storage(tmp_path):
    reviews = tmp_path / "reviews"
    testing = tmp_path / "testing"
    _approve(reviews)
    record_rule_test_case(_case("case-match", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    record_rule_test_case(
        _case(
            "case-miss",
            ExpectedOutcome.NO_MATCH,
            condition=PacketCondition(condition_kind="fact_value_equals", fact_name="product_name", expected_value="Other Name"),
        ),
        testing_root=testing,
        reviews_root=reviews,
    )
    first = run_rule_test_case("case-match", "run-1", testing_root=testing, reviews_root=reviews)
    original = (testing / "test_runs" / "run-1.json").read_bytes()
    second = run_rule_test_case("case-match", "run-2", testing_root=testing, reviews_root=reviews)
    assert first.run_id != second.run_id
    assert (testing / "test_runs" / "run-1.json").read_bytes() == original
    runs = run_rule_test_suite(TARGET, {"case-match": "run-suite-match", "case-miss": "run-suite-miss"}, testing_root=testing, reviews_root=reviews)
    assert [item.result for item in runs] == [RunResult.PASSED, RunResult.PASSED]
    summary = get_validation_summary(TARGET, testing_root=testing, reviews_root=reviews)
    assert summary.case_count == 2
    assert summary.passed_count == 4
    assert summary.testing_evidence == "testing evidence available"
    assert summary.eligible_for_assessment is False
    assert summary.production_enabled is False

    audit_path = testing / "audit" / "audit-case-taken.json"
    audit_path.write_text("{}\n", encoding="utf-8")
    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-taken", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=reviews)
    assert audit_path.read_text(encoding="utf-8") == "{}\n"
    assert not (testing / "test_index.json").read_text(encoding="utf-8").count("case-taken")

    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-drop", ExpectedOutcome.MATCH, limitations=[]), testing_root=testing, reviews_root=reviews)
    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-absent", ExpectedOutcome.MATCH), testing_root=tmp_path / "empty-testing", reviews_root=tmp_path / "empty-reviews")

    started = tmp_path / "started-reviews"
    create_rule_review(_review("review-1"), _audit(), reviews_root=started)
    current = get_current_review(TARGET, reviews_root=started)
    transition_rule_review(_review("review-2", ReviewStatus.UNDER_REVIEW, prior_review_id=current.review_id), reviews_root=started)
    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-early", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=started)

    forged = tmp_path / "forged-reviews"
    (forged / "reviews").mkdir(parents=True)
    (forged / "reviews" / "forged-1.json").write_text(
        _review("forged-1", ReviewStatus.APPROVED_FOR_TESTING, candidate_disposition=AuditDisposition.BLOCKED).model_dump_json(),
        encoding="utf-8",
    )
    (forged / "review_index.json").write_text(
        json.dumps({"entries": [{"target_id": TARGET, "review_id": "forged-1"}]}),
        encoding="utf-8",
    )
    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-forged", ExpectedOutcome.MATCH), testing_root=testing, reviews_root=forged)

    with pytest.raises(RejectedTest):
        record_rule_test_case(_case("case-protected", ExpectedOutcome.MATCH), testing_root=default_curated_legal_path(), reviews_root=reviews)
    (testing / "test_index.json").write_text(json.dumps({"cases": ["case-match", "case-match"], "runs": []}), encoding="utf-8")
    with pytest.raises(RejectedTest):
        list_rule_test_cases(testing_root=testing)
    with pytest.raises(MissingTest):
        get_rule_test_run("run-missing", testing_root=tmp_path / "unused")
