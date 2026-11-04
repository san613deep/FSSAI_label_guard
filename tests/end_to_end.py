"""Compose the existing public pipeline for one integration test.

This helper is not a production orchestrator. It only calls functions that
already extract a label, assess it, and export a review workbook.
"""

from dataclasses import dataclass
from pathlib import Path

from modules.compliance_engine.assessment import ComplianceAssessment, run_compliance_assessment
from modules.compliance_engine.assessment_report import AssessmentReport, build_assessment_report
from modules.compliance_engine.report_export import export_review_workbook
from modules.compliance_engine.rule_packet_evaluator import CuratedRuleAssessment, evaluate_rule_packets
from modules.compliance_engine.verified_assessment import VerifiedAssessment, run_verified_assessment
from modules.label_extraction import extract_label, to_extracted_label
from shared.schemas import ExtractedLabel


@dataclass
class PipelineResult:
    extraction: dict
    label: ExtractedLabel
    assessment: ComplianceAssessment
    verified: VerifiedAssessment
    curated: CuratedRuleAssessment
    report: AssessmentReport
    workbook: Path


def run_existing_pipeline(pdf_path, work_dir) -> PipelineResult:
    """Run one PDF through the current extraction, assessment, and export APIs."""
    pdf_path = Path(pdf_path)
    work_dir = Path(work_dir)
    extraction = extract_label(pdf_path, output_dir=work_dir)
    label = to_extracted_label(extraction, label_id=pdf_path.stem, file_name=pdf_path.name)
    assessment = run_compliance_assessment(label, extraction, product_category=None)
    verified = run_verified_assessment(label, extraction)
    curated = evaluate_rule_packets(label, extraction)
    report = build_assessment_report(curated)
    workbook = export_review_workbook(report, work_dir / "review.xlsx")
    return PipelineResult(
        extraction=extraction,
        label=label,
        assessment=assessment,
        verified=verified,
        curated=curated,
        report=report,
        workbook=workbook,
    )
