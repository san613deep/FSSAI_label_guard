"""The workbook exporter presents an assessment report and does not decide compliance."""

from datetime import datetime, timezone

from openpyxl import load_workbook

from modules.compliance_engine.assessment_report import build_assessment_report
from modules.compliance_engine.report_export import DEFICIENCY_HEADERS, export_review_workbook
from modules.compliance_engine.rule_packet_evaluator import CuratedRuleAssessment, EvaluationOutcome, PacketEvaluation
from modules.knowledge_base.provision_registry import default_output_dir
from modules.compliance_engine.legal_decisions import default_curated_legal_path


def test_workbook_preserves_the_three_sheets(tmp_path):
    registry_bytes = (default_output_dir() / "registry_summary.json").read_bytes()
    legal_index = (default_curated_legal_path() / "decision_index.json").read_bytes()
    evaluation = PacketEvaluation(
        packet_id="rule-synthetic-name--1",
        rule_id="rule-synthetic-name",
        title="Synthetic product name",
        version="1",
        outcome=EvaluationOutcome.CONDITION_MET,
        block_kind="condition_met",
        registry_id="provision:test-synthetic-verified:0001",
        original_provision_id="test-synthetic-verified:0001",
        source_document_id="test-gazette",
        source_document_name="Test Gazette",
        provision_number="1",
        legal_verification="not_verified",
        source_url="https://example.test/synthetic",
        existing_declaration="Daily Nutrient Capsules",
        observation_text="The synthetic condition matched.",
        risk_category="High",
        priority_text="Confirm the synthetic condition.",
    )
    moderate = evaluation.model_copy(update={
        "packet_id": "rule-review--1",
        "rule_id": "rule-review",
        "title": "Review note",
        "block_kind": "human_review",
        "outcome": EvaluationOutcome.REVIEW_REQUIRED,
        "risk_category": "Moderate",
        "priority_text": None,
    })
    report = build_assessment_report(CuratedRuleAssessment(
        label_id="LABEL-M5",
        file_name="sample.pdf",
        product_name="Daily Nutrient Capsules",
        product_category="Health Supplement",
        extraction_timestamp=datetime(2026, 11, 4, tzinfo=timezone.utc),
        evaluations=[evaluation, moderate],
    ))
    destination = tmp_path / "review.xlsx"
    export_review_workbook(report, destination)
    workbook = load_workbook(destination)
    assert workbook.sheetnames == ["Deficiency Review", "Risk Guide", "Executive Summary"]
    deficiency = workbook["Deficiency Review"]
    assert [cell.value for cell in deficiency[1]] == list(DEFICIENCY_HEADERS)
    assert deficiency.freeze_panes == "A2"
    assert deficiency["A2"].value == "Synthetic product name"
    assert deficiency["D2"].value.startswith("Review observation:")
    assert deficiency["G2"].value == "High"
    assert deficiency["G3"].value == "Moderate"
    assert deficiency["D3"].value.startswith("Human review:")
    assert deficiency.column_dimensions["A"].width == 30
    assert deficiency.column_dimensions["E"].width == 13
    risk = workbook["Risk Guide"]
    assert [cell.value for cell in risk[1]] == ["Risk Category / Note", "Definition", "Action"]
    assert risk["A2"].value == "High"
    assert risk["A5"].value == "Important limitation"
    assert "not an official FSSAI classification" in risk["C5"].value
    summary = workbook["Executive Summary"]
    assert [cell.value for cell in summary[1]] == ["Item", "Details"]
    details = {row[0].value: row[1].value for row in summary.iter_rows(min_row=2)}
    assert details["High risk observations"] == "1"
    assert details["Moderate risk observations"] == "1"
    assert details["Low risk observations"] == "0"
    assert details["Immediate priorities"] == "1. Confirm the synthetic condition."
    assert details["Official reference"] == "https://example.test/synthetic"
    assert (default_output_dir() / "registry_summary.json").read_bytes() == registry_bytes
    assert (default_curated_legal_path() / "decision_index.json").read_bytes() == legal_index
