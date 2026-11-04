"""Write an AssessmentReport to the sample workbook layout.

This module only presents a report. It does not load the evidence registry,
reviewer decisions, or the rule evaluator.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .assessment_report import AssessmentReport


_HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_BODY_FONT = Font(name="Calibri", size=11)
_HEADER_ALIGNMENT = Alignment(wrap_text=True, vertical="center")
_BODY_ALIGNMENT = Alignment(wrap_text=True, vertical="top")

DEFICIENCY_HEADERS = (
    "Label Element / Topic",
    "Applicable Regulation / Provision (indicative)",
    "Existing Declaration",
    "Deficiency Observed",
    "Exact Correction / Suggested Wording",
    "Corrective Action / Evidence Required",
    "Risk Category",
    "Regulatory Justification / Risk Rationale",
    "Supporting Verification / Reference",
)

_DEFICIENCY_WIDTHS = {
    "A": 30,
    "B": 42,
    "C": 35,
    "D": 48,
    "F": 46,
    "G": 16,
    "H": 48,
    "I": 40,
}


def export_review_workbook(report: AssessmentReport, destination: Path) -> Path:
    """Write the three review sheets from a completed assessment report."""
    workbook = Workbook()
    deficiency = workbook.active
    deficiency.title = "Deficiency Review"
    _write_deficiency(deficiency, report)
    risk = workbook.create_sheet("Risk Guide")
    _write_risk(risk, report)
    summary = workbook.create_sheet("Executive Summary")
    _write_summary(summary, report)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(destination)
    return destination


def _write_deficiency(worksheet, report: AssessmentReport) -> None:
    worksheet.append(DEFICIENCY_HEADERS)
    for item in report.observations:
        worksheet.append([
            item.label_element,
            item.applicable_provision,
            item.existing_declaration,
            item.deficiency_observed,
            item.suggested_wording,
            item.corrective_action,
            item.risk_category,
            item.risk_rationale,
            item.supporting_reference,
        ])
    _style(worksheet, _DEFICIENCY_WIDTHS)
    worksheet.freeze_panes = "A2"


def _write_risk(worksheet, report: AssessmentReport) -> None:
    worksheet.append(("Risk Category / Note", "Definition", "Action"))
    for row in report.risk_guide:
        worksheet.append((row.category, row.definition, row.action))
    _style(worksheet, {"A": 24, "B": 70, "C": 85})
    worksheet.freeze_panes = "A2"


def _write_summary(worksheet, report: AssessmentReport) -> None:
    worksheet.append(("Item", "Details"))
    for row in report.summary_rows:
        worksheet.append((row.item, row.details))
    _style(worksheet, {"A": 30, "B": 120})
    worksheet.freeze_panes = "A2"


def _style(worksheet, widths: dict[str, float]) -> None:
    for cell in worksheet[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = _HEADER_ALIGNMENT
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = _BODY_FONT
            cell.alignment = _BODY_ALIGNMENT
    for column, width in widths.items():
        worksheet.column_dimensions[column].width = width
