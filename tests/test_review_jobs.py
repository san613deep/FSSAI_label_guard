"""Review job storage, pipeline execution, and regulatory-store safety."""

import json
from pathlib import Path

import fitz
import pytest
from openpyxl import load_workbook

from modules.compliance_engine.legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS
from modules.knowledge_base.provision_registry import project_root
from modules.review_app.jobs import JobStateError, UnsafePath, UploadRejected, create_job, guarded_destination
from modules.review_app.orchestrator import run_review_job
from modules.review_app.results import NOTICE, ReviewResult, get_result
from tests.phase51_checks import FIXTURES


PDF_NAME = "Vestige Prime Sea Buckthorn.pdf"
NON_ENFORCEABLE_IDS = (
    "provision:fssai-labelling-display-original:0369",
    "provision:fssai-labelling-display-original:0373",
    "provision:fssai-labelling-display-original:0434",
)
DEFICIENCY_HEADERS = [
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


def _protected_paths():
    root = project_root()
    return (
        root / "data" / "verified_provisions" / "registry_summary.json",
        root / "data" / "verified_provisions" / "provision_registry.json",
        root / "data" / "verified_provisions" / "evidence_registry.json",
        root / "data" / "curated_legal" / "decision_index.json",
        root / "data" / "curated_rule_packets" / "rule_index.json",
    )


def _blank_pdf_bytes(path: Path) -> bytes:
    document = fitz.open()
    document.new_page()
    document.save(path)
    document.close()
    return path.read_bytes()


def test_text_upload_creates_no_job(tmp_path):
    before = list(tmp_path.iterdir())
    with pytest.raises(UploadRejected):
        create_job("notes.txt", b"not a label", tmp_path)
    assert list(tmp_path.iterdir()) == before


def test_empty_upload_creates_no_job(tmp_path):
    before = list(tmp_path.iterdir())
    with pytest.raises(UploadRejected):
        create_job("label.pdf", b"", tmp_path)
    assert list(tmp_path.iterdir()) == before


def test_unreadable_pdf_fails_without_workbook(tmp_path):
    job = create_job("broken.pdf", b"this is not a pdf", tmp_path)
    finished = run_review_job(job.job_id, tmp_path)
    assert finished.status.value == "failed"
    assert finished.status_history == ["uploaded", "processing", "failed"]
    assert finished.error_type == "LabelExtractionError"
    assert finished.error_message
    assert not (tmp_path / job.job_id / "work" / "review.xlsx").exists()
    with pytest.raises(JobStateError):
        run_review_job(job.job_id, tmp_path)


def test_artifact_destination_rejects_regulatory_store(tmp_path):
    store = project_root() / "data" / "verified_provisions"
    with pytest.raises(UnsafePath):
        guarded_destination(store / "registry_summary.json", store)


def test_one_page_pdf_completes_with_insufficient_information(tmp_path):
    body = _blank_pdf_bytes(tmp_path / "blank.pdf")
    job = create_job("blank.pdf", body, tmp_path / "jobs")
    finished = run_review_job(job.job_id, tmp_path / "jobs")
    result = get_result(job.job_id, tmp_path / "jobs")
    assert finished.status.value == "completed"
    assert result.extraction.review_flag_count > 0
    assert "Insufficient information" in result.headlines
    assert result.finding_count == 0
    assert result.notice == NOTICE
    assert "compliant" not in ReviewResult.model_fields


def test_sea_buckthorn_review_job_completes_without_a_compliance_verdict(tmp_path):
    before = {path: path.read_bytes() for path in _protected_paths()}
    source = FIXTURES / PDF_NAME
    job = create_job(PDF_NAME, source.read_bytes(), tmp_path)
    finished = run_review_job(job.job_id, tmp_path)
    result = get_result(job.job_id, tmp_path)

    assert finished.status.value == "completed"
    assert finished.status_history == ["uploaded", "processing", "completed"]
    assert result.assessment_version == "3.8"
    assert result.finding_count == 0
    assert result.notice == NOTICE
    assert result.headlines[0] == "Assessment completed"
    assert "Insufficient information" in result.headlines
    assert "No enforceable finding produced" in result.headlines
    assert "compliant" not in ReviewResult.model_fields
    assert all("compliant" not in line.lower() for line in result.headlines)

    workbook = tmp_path / job.job_id / "work" / "review.xlsx"
    assert workbook.is_file()
    assert tmp_path.resolve() in workbook.resolve().parents
    loaded = load_workbook(workbook, data_only=True)
    assert loaded.sheetnames == ["Deficiency Review", "Risk Guide", "Executive Summary"]
    assert [cell.value for cell in loaded["Deficiency Review"][1]] == DEFICIENCY_HEADERS

    work = tmp_path / job.job_id / "work"
    assessment = json.loads((work / "assessment.json").read_text(encoding="utf-8"))
    verified = json.loads((work / "verified.json").read_text(encoding="utf-8"))
    curated = json.loads((work / "curated.json").read_text(encoding="utf-8"))
    assert verified["module3"] == assessment
    assert curated["verified"]["module3"] == assessment
    assert curated["findings"] == []

    assert {path: path.read_bytes() for path in _protected_paths()} == before
    for registry_id in NON_ENFORCEABLE_IDS:
        assert registry_id in NON_ENFORCEABLE_REGISTRY_IDS
    with pytest.raises(JobStateError):
        run_review_job(job.job_id, tmp_path)
