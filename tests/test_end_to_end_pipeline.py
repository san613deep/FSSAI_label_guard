"""One real label through extraction, Modules 3.8–5, and the review workbook."""

import json

from openpyxl import load_workbook

from modules.compliance_engine.deficiency_rules import DEFICIENCY_RULES
from modules.compliance_engine.legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS, SYNTHETIC_REGISTRY_ID
from modules.knowledge_base.provision_registry import project_root
from shared.schemas import ApplicabilityStatus
from tests.end_to_end import run_existing_pipeline
from tests.phase51_checks import FIXTURES, check_sea_buckthorn


PDF_NAME = "Vestige Prime Sea Buckthorn.pdf"
SAMPLE_TOPICS = ("Quercetin eligibility", "Liposomal Vitamin C / composition")
SAMPLE_URL = "https://www.fssai.gov.in/standards/health-supplements"
OBSERVATION_STATUSES = {
    "confirmed_finding",
    "review_observation",
    "missing_evidence",
    "unresolved_fact_or_exemption",
    "human_review_required",
}
SUMMARY_ITEMS = (
    "Product",
    "Review scope",
    "Review basis",
    "High risk observations",
    "Moderate risk observations",
    "Low risk observations",
    "Immediate priorities",
    "Official reference",
)
NON_ENFORCEABLE_IDS = (
    "provision:fssai-labelling-display-original:0369",
    "provision:fssai-labelling-display-original:0373",
    "provision:fssai-labelling-display-original:0434",
)


def _protected_paths():
    root = project_root()
    return (
        root / "data" / "verified_provisions" / "registry_summary.json",
        root / "data" / "verified_provisions" / "provision_registry.json",
        root / "data" / "verified_provisions" / "evidence_registry.json",
        root / "data" / "curated_legal" / "decision_index.json",
        root / "data" / "curated_rule_packets" / "rule_index.json",
    )


def _store_files(relative: str) -> dict[str, bytes]:
    root = project_root() / relative
    return {
        item.relative_to(root).as_posix(): item.read_bytes()
        for item in root.rglob("*")
        if item.is_file()
    }


def test_sea_buckthorn_runs_through_existing_pipeline(tmp_path):
    before = {path: path.read_bytes() for path in _protected_paths()}
    legal_files = _store_files("data/curated_legal")
    packet_files = _store_files("data/curated_rule_packets")

    result = run_existing_pipeline(FIXTURES / PDF_NAME, tmp_path)
    extraction = result.extraction
    label = result.label
    assessment = result.assessment
    verified = result.verified
    curated = result.curated
    report = result.report

    check_sea_buckthorn(extraction)
    assert label.file_name == PDF_NAME
    assert label.product_name is None
    assert label.product_category is None
    ingredients = [item for item in label.elements if item.element_type == "ingredients"]
    nutrition = [item for item in label.elements if item.element_type == "nutrition_table"]
    assert len(ingredients) == 1
    assert len(nutrition) == 1
    assert ingredients[0].extracted_text == extraction["ingredients"][0]["text"]

    assert assessment.assessment_version == "3.8"
    assert assessment.applicability.applicability_status == ApplicabilityStatus.UNKNOWN
    assert assessment.applicability.product_category is None
    for field_name in (
        "applicability",
        "interpretation",
        "compliance_checks",
        "facts",
        "fact_resolution",
        "rule_evidence",
        "deficiency_evaluation",
        "rule_readiness",
        "summary",
    ):
        assert getattr(assessment, field_name) is not None
    assert assessment.violation_findings == []
    assert assessment.summary.violation_finding_count == 0
    assert DEFICIENCY_RULES
    assert all(rule.enabled is False and rule.finding_permitted is False for rule in DEFICIENCY_RULES)

    assert verified.module3.model_dump() == assessment.model_dump()
    assert verified.violation_findings == []
    assert verified.decisions == []
    assert curated.verified is not None
    assert curated.verified.module3.model_dump() == assessment.model_dump()
    assert curated.evaluations == []
    assert curated.findings == []

    assert report.observations == []
    assert report.findings == []
    assert report.high_count == report.moderate_count == report.low_count == 0
    assert {item.observation_status for item in report.observations} <= OBSERVATION_STATUSES
    assert all(item.label_element not in SAMPLE_TOPICS for item in report.observations)
    assert SYNTHETIC_REGISTRY_ID not in report.model_dump_json()
    assert report.summary_rows[0].details == "Not available"
    assert report.summary_rows[1].details == "No source document was linked."
    assert report.summary_rows[2].details == f"Extracted label {PDF_NAME}."
    assert [row.details for row in report.summary_rows[3:6]] == ["0", "0", "0"]
    assert report.summary_rows[6].details == "No high-risk observation was produced."
    assert report.summary_rows[7].item == "Official reference"
    assert report.summary_rows[7].details == "No source URL is stored on the linked evidence."
    assert SAMPLE_URL not in report.model_dump_json()
    assert [row.category for row in report.risk_guide] == ["High", "Moderate", "Low", "Important limitation"]
    assert "not an official FSSAI classification" in report.risk_guide[3].action

    for registry_id in NON_ENFORCEABLE_IDS:
        assert registry_id in NON_ENFORCEABLE_REGISTRY_IDS

    workbook = load_workbook(result.workbook, data_only=True)
    assert result.workbook == tmp_path / "review.xlsx"
    assert result.workbook.is_file()
    assert workbook.sheetnames == ["Deficiency Review", "Risk Guide", "Executive Summary"]
    deficiency = workbook["Deficiency Review"]
    risk = workbook["Risk Guide"]
    summary = workbook["Executive Summary"]
    assert deficiency.freeze_panes == risk.freeze_panes == summary.freeze_panes == "A2"
    assert [cell.value for cell in deficiency[1]] == [
        "Label Element / Topic",
        "Applicable Regulation / Provision (indicative)",
        "Existing Declaration",
        "Deficiency Observed",
        "Exact Correction / Suggested Wording",
        "Corrective Action / Evidence Required",
        "Risk Category",
        "Regulatory Justification / Risk Rationale",
        "Supporting Verification / Reference",
    ]
    body = list(deficiency.iter_rows(min_row=2, max_col=9, values_only=True))
    body = [row for row in body if any(cell is not None for cell in row)]
    assert len(body) == len(report.observations)
    for row, observation in zip(body, report.observations):
        assert row[0] == observation.label_element
        assert row[6] == observation.risk_category
    counted = {"High": 0, "Moderate": 0, "Low": 0}
    for row in body:
        if row[6] in counted:
            counted[row[6]] += 1
    assert [counted["High"], counted["Moderate"], counted["Low"]] == [
        report.high_count,
        report.moderate_count,
        report.low_count,
    ]
    assert [cell.value for cell in risk[1]] == ["Risk Category / Note", "Definition", "Action"]
    assert [risk.cell(row, 1).value for row in range(2, 6)] == [
        "High",
        "Moderate",
        "Low",
        "Important limitation",
    ]
    assert "not an official FSSAI classification" in risk.cell(5, 3).value
    assert [cell.value for cell in summary[1]] == ["Item", "Details"]
    summary_items = [summary.cell(row, 1).value for row in range(2, 10)]
    assert summary_items == list(SUMMARY_ITEMS)
    assert [summary.cell(row, 2).value for row in range(5, 8)] == [
        str(report.high_count),
        str(report.moderate_count),
        str(report.low_count),
    ]
    assert counted == {"High": 0, "Moderate": 0, "Low": 0}
    assert summary.cell(8, 2).value == "No high-risk observation was produced."
    assert summary.cell(9, 2).value == "No source URL is stored on the linked evidence."
    workbook_text = "\n".join(
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    assert SYNTHETIC_REGISTRY_ID not in workbook_text
    assert SAMPLE_URL not in workbook_text
    for topic in SAMPLE_TOPICS:
        assert topic not in workbook_text

    assert {path: path.read_bytes() for path in _protected_paths()} == before
    assert _store_files("data/curated_legal") == legal_files
    assert _store_files("data/curated_rule_packets") == packet_files
    assert json.loads(before[_protected_paths()[3]]) == {"entries": []}
    assert json.loads(before[_protected_paths()[4]]) == {"entries": []}
