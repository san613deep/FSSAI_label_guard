"""User-facing review results.

A completed assessment can have zero findings. That outcome is reported in
words. It is not stored as a boolean claim that the label is legally compliant.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from modules.compliance_engine.assessment import ComplianceAssessment
from modules.compliance_engine.assessment_report import AssessmentReport
from modules.compliance_engine.rule_packet_evaluator import CuratedRuleAssessment

from .jobs import JobNotFound, JobStateError, JobStatus, ReviewJob, artifact_path, get_job


NOTICE = "A finding count of zero is not a legal compliance verdict."

_ATTENTION_STATUSES = {"review_observation", "human_review_required"}
_NOTE_STATUSES = {"missing_evidence", "unresolved_fact_or_exemption"}


class ExtractionCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_count: int
    ingredient_count: int
    nutrition_table_count: int
    review_flag_count: int


class ReviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    original_filename: str
    status: JobStatus
    uploaded_at: str
    processing_started_at: str | None = None
    finished_at: str | None = None
    extraction: ExtractionCounts
    warnings: list[str] = Field(default_factory=list)
    applicability: str
    assessment_version: str
    finding_count: int
    high_count: int
    moderate_count: int
    low_count: int
    notes: list[str] = Field(default_factory=list)
    headlines: list[str]
    notice: str
    workbook_url: str


def build_review_result(
    job: ReviewJob,
    extraction: dict,
    assessment: ComplianceAssessment,
    curated: CuratedRuleAssessment,
    report: AssessmentReport,
) -> ReviewResult:
    """Map stored pipeline objects onto the application result."""
    warnings = _warnings(extraction, assessment)
    finding_count = len(curated.findings)
    review_required = bool(assessment.summary.review_required_checks) or any(
        item.observation_status in _ATTENTION_STATUSES for item in report.observations
    )
    return ReviewResult(
        job_id=job.job_id,
        original_filename=job.original_filename,
        status=job.status,
        uploaded_at=job.uploaded_at,
        processing_started_at=job.processing_started_at,
        finished_at=job.finished_at,
        extraction=_counts(extraction),
        warnings=warnings,
        applicability=assessment.applicability.applicability_status.value,
        assessment_version=assessment.assessment_version,
        finding_count=finding_count,
        high_count=report.high_count,
        moderate_count=report.moderate_count,
        low_count=report.low_count,
        notes=_notes(assessment, report),
        headlines=review_headlines(
            applicability=assessment.applicability.applicability_status.value,
            review_flag_count=int(extraction.get("review_flag_count") or 0),
            warnings=warnings,
            review_required=review_required,
            finding_count=finding_count,
        ),
        notice=NOTICE,
        workbook_url=f"/jobs/{job.job_id}/workbook",
    )


def review_headlines(
    *,
    applicability: str,
    review_flag_count: int,
    warnings: list[str],
    review_required: bool,
    finding_count: int,
) -> list[str]:
    """Assemble the user-facing lines in the required order."""
    headlines = ["Assessment completed"]
    if applicability == "unknown" or review_flag_count > 0 or warnings:
        headlines.append("Insufficient information")
    if review_required:
        headlines.append("Review required")
    if finding_count == 0:
        headlines.append("No enforceable finding produced")
    return headlines


def get_result(job_id: str, jobs_root: Path | None = None) -> ReviewResult:
    """Load the result for a completed job."""
    job = get_job(job_id, jobs_root)
    if job.status != JobStatus.COMPLETED:
        raise JobStateError("The review result is available after the job is completed.")
    try:
        extraction = json.loads(artifact_path(job_id, "extraction.json", jobs_root).read_text(encoding="utf-8"))
        assessment = ComplianceAssessment.model_validate_json(
            artifact_path(job_id, "assessment.json", jobs_root).read_text(encoding="utf-8")
        )
        curated = CuratedRuleAssessment.model_validate_json(
            artifact_path(job_id, "curated.json", jobs_root).read_text(encoding="utf-8")
        )
        report = AssessmentReport.model_validate_json(
            artifact_path(job_id, "report.json", jobs_root).read_text(encoding="utf-8")
        )
    except FileNotFoundError as error:
        raise JobNotFound(f"Review job {job_id} has no completed result.") from error
    return build_review_result(job, extraction, assessment, curated, report)


def _counts(extraction: dict) -> ExtractionCounts:
    return ExtractionCounts(
        page_count=int(extraction.get("page_count") or 0),
        ingredient_count=len(extraction.get("ingredients") or []),
        nutrition_table_count=len(extraction.get("nutrition_tables") or []),
        review_flag_count=int(extraction.get("review_flag_count") or 0),
    )


def _warnings(extraction: dict, assessment: ComplianceAssessment) -> list[str]:
    warnings = list(assessment.facts.warnings)
    for item in extraction.get("review") or []:
        if item.get("status") != "needs_review":
            continue
        detail = item.get("detail") or item.get("review_note") or ""
        text = f"{item.get('check') or 'Extraction'}: {detail}".strip()
        if text not in warnings:
            warnings.append(text)
    return warnings


def _notes(assessment: ComplianceAssessment, report: AssessmentReport) -> list[str]:
    notes = []
    for item in report.observations:
        if item.observation_status in _NOTE_STATUSES:
            notes.append(f"{item.observation_status}: {item.label_element}")
    resolution = assessment.fact_resolution
    for label, status in (
        ("Product name", resolution.product_name.resolution.value),
        ("Ingredients", resolution.ingredients.resolution.value),
        ("Nutrition", resolution.nutrition.structure_resolution.value),
    ):
        if status in {"unavailable", "ambiguous"}:
            notes.append(f"{label} resolution is {status}.")
    return notes
