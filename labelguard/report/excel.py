"""Write the compliance workbook, including a record of what was extracted."""

from __future__ import annotations

import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from labelguard.config import RISK_GUIDE_PATH
from labelguard.report.extraction_sheet import extraction_rows
from labelguard.schemas import ExtractedLabel, Finding, ReviewSummary

EXTRACTION_HEADERS = ["Field", "Value", "Source page", "Status"]
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufeff\ufffe\uffff]")


def plain_text(value) -> str:
    """Drop characters that are illegal in an Excel XML file."""
    if value is None:
        return ""
    return _ILLEGAL_XML.sub("", str(value))

HEADERS = [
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

RISK_FILLS = {
    "High": "F4C7C3",
    "Moderate": "FCE4B3",
    "Low": "D9EAD3",
}
HEADER_FILL = PatternFill("solid", fgColor="1F6B4A")
HEADER_FONT = Font(color="FFFFFF", bold=True, name="Calibri", size=11)
BODY_FONT = Font(name="Calibri", size=11)
WRAP = Alignment(wrap_text=True, vertical="top")
THIN = Border(
    left=Side(style="thin", color="D9D3C7"),
    right=Side(style="thin", color="D9D3C7"),
    top=Side(style="thin", color="D9D3C7"),
    bottom=Side(style="thin", color="D9D3C7"),
)


def load_risk_guide(path: Path | None = None) -> dict:
    return json.loads((path or RISK_GUIDE_PATH).read_text(encoding="utf-8"))


def write_workbook(
    path: Path,
    summary: ReviewSummary,
    risk_guide: dict | None = None,
    label: ExtractedLabel | None = None,
) -> Path:
    guide = risk_guide or load_risk_guide()
    workbook = Workbook()
    _deficiency_sheet(workbook.active, summary.findings)
    _risk_sheet(workbook.create_sheet("Risk Guide"), guide)
    _summary_sheet(workbook.create_sheet("Executive Summary"), summary, guide)
    _extraction_sheet(workbook.create_sheet("Extraction Summary"), summary, label)
    if label is not None and label.grammar_flags:
        _language_sheet(workbook.create_sheet("Language flags"), label.grammar_flags)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def _deficiency_sheet(sheet, findings: list[Finding]) -> None:
    sheet.title = "Deficiency Review"
    sheet.append(HEADERS)
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    for finding in findings:
        sheet.append(
            [
                plain_text(finding.label_element),
                plain_text(finding.applicable_regulation),
                plain_text(finding.existing_declaration),
                plain_text(finding.deficiency),
                plain_text(finding.suggested_wording),
                plain_text(finding.corrective_action),
                plain_text(finding.risk_category),
                plain_text(finding.rationale),
                plain_text(finding.reference),
            ]
        )
        fill = PatternFill("solid", fgColor=RISK_FILLS.get(finding.risk_category, "FFFFFF"))
        row = sheet.max_row
        for cell in sheet[row]:
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = THIN
        sheet.cell(row, 7).fill = fill
    sheet.auto_filter.ref = f"A1:I{max(sheet.max_row, 1)}"
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 30
    for index, width in enumerate((28, 42, 36, 42, 42, 40, 16, 46, 46), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.oddHeader.left.text = "FSSAI label compliance review"
    sheet.oddFooter.left.text = "Potential deficiencies for human review. Not a certificate of compliance."
    sheet.oddFooter.right.text = "Page &P of &N"
    sheet.print_title_rows = "1:1"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_margins.left = 0.4
    sheet.page_margins.right = 0.4
    sheet.page_margins.top = 0.6
    sheet.page_margins.bottom = 0.6


def _risk_sheet(sheet, guide: dict) -> None:
    sheet.append(["Risk Category / Note", "Definition", "Action"])
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    for key in ("High", "Moderate", "Low", "Limitation"):
        item = guide.get(key) or {}
        sheet.append([item.get("title") or key, item.get("definition") or "", item.get("action") or item.get("examples") or ""])
        row = sheet.max_row
        for cell in sheet[row]:
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = THIN
        if key in RISK_FILLS:
            sheet.cell(row, 1).fill = PatternFill("solid", fgColor=RISK_FILLS[key])
    for index, width in enumerate((24, 70, 85), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 22
    for row in range(2, 5):
        sheet.row_dimensions[row].height = 48
    sheet.freeze_panes = "A2"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.oddHeader.left.text = "Risk guide"
    sheet.print_title_rows = "1:1"


def _extraction_sheet(sheet, summary: ReviewSummary, label: ExtractedLabel | None) -> None:
    sheet.append(EXTRACTION_HEADERS)
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    for field, value, page, status in extraction_rows(label, summary.product_name):
        sheet.append([field, value, page, status])
        row = sheet.max_row
        for cell in sheet[row]:
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = THIN
    sheet.auto_filter.ref = f"A1:D{max(sheet.max_row, 1)}"
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 22
    for index, width in enumerate((34, 88, 16, 28), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.oddHeader.left.text = "Extracted label text"
    sheet.oddFooter.right.text = "Page &P of &N"
    sheet.print_title_rows = "1:1"


def _language_sheet(sheet, flags: list[dict]) -> None:
    sheet.append(["Text", "Issue", "Note"])
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    for item in flags:
        sheet.append(
            [
                plain_text(item.get("text")),
                plain_text(item.get("issue")),
                plain_text(item.get("note")),
            ]
        )
        row = sheet.max_row
        for cell in sheet[row]:
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = THIN
    for index, width in enumerate((60, 16, 60), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:C{max(sheet.max_row, 1)}"


def _summary_sheet(sheet, summary: ReviewSummary, guide: dict) -> None:
    sheet["A1"] = "Item"
    sheet["B1"] = "Details"
    for cell in sheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    highs = [finding for finding in summary.findings if finding.risk_category == "High"]
    priorities = "; ".join(finding.label_element for finding in highs[:5]) or "None."
    scope = "; ".join(summary.regulations_reviewed) or "Labelling and Display Regulations, 2020; Health Supplements and Nutraceuticals Regulations, 2016; Advertising and Claims Regulations, 2018."
    rows = [
        ("Product", summary.product_name or "Not identified"),
        ("Review scope", scope),
        ("Review basis", "Label text extracted on this computer. This is not a legal opinion, and a passed item is not listed."),
        ("High risk observations", summary.count("High")),
        ("Moderate risk observations", summary.count("Moderate")),
        ("Low risk observations", summary.count("Low")),
        ("Immediate priorities", priorities),
    ]
    for offset, (label, value) in enumerate(rows, start=2):
        sheet.cell(offset, 1, label).font = Font(name="Calibri", bold=True, size=11)
        sheet.cell(offset, 2, value).font = BODY_FONT
        sheet.cell(offset, 2).alignment = WRAP
    note_row = 10
    sheet.cell(note_row, 1, "Note").font = Font(name="Calibri", bold=True, size=11)
    sheet.cell(note_row + 1, 1, summary.disclaimer).alignment = WRAP
    sheet.merge_cells(start_row=note_row + 1, start_column=1, end_row=note_row + 3, end_column=2)
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["B"].width = 120
    sheet.row_dimensions[note_row + 1].height = 48
    sheet.freeze_panes = "A2"
    _ = guide
    sheet.page_setup.orientation = "portrait"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.oddFooter.left.text = "Potential deficiencies for human review. Not a certificate of compliance."
    sheet.oddFooter.right.text = "Page &P of &N"
    _ = guide
