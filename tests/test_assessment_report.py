"""The report keeps observation status separate from the nine review columns."""

from datetime import datetime, timezone

from modules.compliance_engine.assessment_report import build_assessment_report
from modules.compliance_engine.rule_packet_evaluator import (
    CuratedFinding,
    CuratedRuleAssessment,
    EvaluationOutcome,
    PacketEvaluation,
)


def _evaluation(title, block_kind, **overrides):
    values = {
        "packet_id": f"{title}--1",
        "rule_id": title,
        "title": title,
        "version": "1",
        "outcome": EvaluationOutcome.CONDITION_MET,
        "block_kind": block_kind,
        "registry_id": "provision:test-synthetic-verified:0001",
        "original_provision_id": "test-synthetic-verified:0001",
        "source_document_id": "test-gazette",
        "source_document_name": "Test Gazette",
        "provision_number": "1",
        "legal_verification": "not_verified",
        "source_url": "https://example.test/synthetic",
        "existing_declaration": "Daily Nutrient Capsules",
        "observation_text": f"Observation for {title}.",
        "risk_category": "Low",
    }
    values.update(overrides)
    return PacketEvaluation(**values)


def _assessment(evaluations, findings=None):
    return CuratedRuleAssessment(
        label_id="LABEL-M5",
        file_name="sample.pdf",
        product_name="Daily Nutrient Capsules",
        product_category="Health Supplement",
        extraction_timestamp=datetime(2026, 11, 4, tzinfo=timezone.utc),
        limitations=["Registry record provision:missing:0001 was not found and was not marked verified."],
        evaluations=evaluations,
        findings=findings or [],
    )


def test_observation_statuses_map_to_the_nine_columns():
    finding = CuratedFinding(
        finding_id="finding-confirmed--1-LABEL-M5",
        rule_id="confirmed",
        packet_id="confirmed--1",
        label_id="LABEL-M5",
        description="The synthetic condition matched.",
        suggested_wording="Keep the curated name.",
    )
    evaluations = [
        _evaluation(
            "confirmed",
            "finding_created",
            outcome=EvaluationOutcome.CONDITION_MET,
            finding=finding,
            risk_category="High",
            priority_text="Confirm the synthetic condition.",
            suggested_wording="Keep the curated name.",
        ),
        _evaluation("reviewed", "condition_met", risk_category="Moderate"),
        _evaluation("missing", "missing_link", outcome=EvaluationOutcome.NOT_VERIFIABLE, source_document_id=None, source_url=None, risk_category=None),
        _evaluation("unresolved", "unresolved_fact", outcome=EvaluationOutcome.EVALUATION_BLOCKED, risk_category=None),
        _evaluation("artwork", "human_review", outcome=EvaluationOutcome.REVIEW_REQUIRED, risk_category="Low"),
        _evaluation("skipped", "out_of_scope", outcome=EvaluationOutcome.NOT_APPLICABLE),
        _evaluation("clear", "condition_not_met", outcome=EvaluationOutcome.CONDITION_NOT_MET),
    ]
    report = build_assessment_report(_assessment(evaluations, [finding]))
    by_title = {item.label_element: item for item in report.observations}
    assert set(by_title) == {"confirmed", "reviewed", "missing", "unresolved", "artwork"}
    assert by_title["confirmed"].observation_status == "confirmed_finding"
    assert by_title["confirmed"].deficiency_observed.startswith("Confirmed finding:")
    assert by_title["confirmed"].suggested_wording == "Keep the curated name."
    assert by_title["reviewed"].observation_status == "review_observation"
    assert by_title["reviewed"].deficiency_observed.startswith("Review observation:")
    assert by_title["reviewed"].suggested_wording == "No curated wording is available."
    assert by_title["missing"].observation_status == "missing_evidence"
    assert by_title["missing"].applicable_provision.startswith("No provision was linked")
    assert by_title["unresolved"].observation_status == "unresolved_fact_or_exemption"
    assert by_title["unresolved"].risk_category == "Not assigned"
    assert by_title["artwork"].observation_status == "human_review_required"
    assert "not_verified" in by_title["confirmed"].applicable_provision
    assert report.high_count == 1
    assert report.moderate_count == 1
    assert report.low_count == 1
    assert report.summary_rows[3].details == "1"
    assert report.summary_rows[4].details == "1"
    assert report.summary_rows[5].details == "1"
    assert report.summary_rows[6].details == "1. Confirm the synthetic condition."
    assert [row.details for row in report.summary_rows if row.item == "Official reference"] == [
        "https://example.test/synthetic",
    ]
    assert all("Quercetin" not in item.label_element for item in report.observations)


def test_an_empty_assessment_does_not_copy_the_sample_topics():
    report = build_assessment_report(_assessment([]))
    assert report.observations == []
    assert report.high_count == report.moderate_count == report.low_count == 0
    assert report.product_name == "Daily Nutrient Capsules"
    items = {row.item: row.details for row in report.summary_rows if row.item != "Official reference"}
    assert items["Review scope"] == "No source document was linked."
    assert items["Immediate priorities"] == "No high-risk observation was produced."
    assert report.summary_rows[-1].details == "No source URL is stored on the linked evidence."
    joined = " ".join(row.details for row in report.summary_rows)
    assert "Liposomal" not in joined
    assert "Quercetin" not in joined
