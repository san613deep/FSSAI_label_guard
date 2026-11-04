"""Run one uploaded PDF through the existing LabelGuard pipeline.

This module calls the public extraction and assessment functions. It does not
reimplement them, and it does not record reviewer decisions or rule packets.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from modules.compliance_engine.assessment import run_compliance_assessment
from modules.compliance_engine.assessment_report import build_assessment_report
from modules.compliance_engine.report_export import export_review_workbook
from modules.compliance_engine.rule_packet_evaluator import evaluate_rule_packets
from modules.compliance_engine.verified_assessment import run_verified_assessment
from modules.label_extraction import extract_label, to_extracted_label

from .jobs import (
    artifact_path,
    get_job,
    job_directory,
    mark_completed,
    mark_failed,
    mark_processing,
    write_json_artifact,
)


def run_review_job(job_id: str, jobs_root: Path | None = None):
    """Execute the pipeline for one uploaded job and return its final state."""
    job = get_job(job_id, jobs_root)
    job = mark_processing(job, jobs_root)
    directory = job_directory(job.job_id, jobs_root)
    images = directory / "work" / "images"
    workbook = artifact_path(job.job_id, "review.xlsx", jobs_root)
    try:
        extraction = extract_label(directory / "input" / "original.pdf", output_dir=images)
        _delete_images(images)
        label = to_extracted_label(
            extraction,
            label_id=job.job_id,
            file_name=job.original_filename,
        )
        assessment = run_compliance_assessment(label, extraction, product_category=None)
        verified = run_verified_assessment(label, extraction)
        curated = evaluate_rule_packets(label, extraction)
        if verified.module3.model_dump() != assessment.model_dump():
            raise RuntimeError("Module 4 did not preserve the Module 3.8 assessment.")
        if curated.verified is None or curated.verified.module3.model_dump() != assessment.model_dump():
            raise RuntimeError("Module 5 did not preserve the Module 3.8 assessment.")
        report = build_assessment_report(curated)
        write_json_artifact(job.job_id, "extraction.json", extraction, jobs_root)
        write_json_artifact(job.job_id, "assessment.json", assessment, jobs_root)
        write_json_artifact(job.job_id, "verified.json", verified, jobs_root)
        write_json_artifact(job.job_id, "curated.json", curated, jobs_root)
        write_json_artifact(job.job_id, "report.json", report, jobs_root)
        export_review_workbook(report, workbook)
        return mark_completed(job, jobs_root)
    except Exception as error:
        if workbook.is_file():
            workbook.unlink()
        return mark_failed(job, error, jobs_root)


def _delete_images(images: Path) -> None:
    if images.exists():
        shutil.rmtree(images)
