"""Parse extracted regulatory PDF text into provisions.

The parser copies source lines and coordinates. It does not rewrite wording,
invent missing numbers, check legal status, or update the document manifest.
A parsed provision is not a verified legal citation.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .extract_regulatory_pdf import (
    PRINCIPAL_DOCUMENT_IDS,
    default_manifest_path,
    load_manifest_records,
    project_root,
)


BASELINE_TOLERANCE = 3.5
PARSING_METHOD = "structural_marker_v1"
LEGAL_VERIFICATION = "not_verified"

ENCODING_WARNINGS = {
    "devanagari_font_decoded_as_latin",
    "custom_font_decoded_without_devanagari",
    "control_or_private_use_characters",
}

CHAPTER_RE = re.compile(r"^CHAPTER\s*[-–—]?\s*([IVXLCDM]+|\d+)\s*$", re.IGNORECASE)
PART_RE = re.compile(r"^PART\s+([IVXLCDM]+|\d+)\s*$", re.IGNORECASE)
SCHEDULE_RE = re.compile(
    r"^(THE\s+[A-Z]+\s+)?SCHEDULE\b(?:\s*[-–—]?\s*([IVXLCDM]+|\d+|[A-Z]{1,3}))?\s*$",
    re.IGNORECASE,
)
ANNEX_RE = re.compile(
    r"^(ANNEXURE|ANNEX)\b(?:\s*[-–—]?\s*([IVXLCDM]+|\d+|[A-Z]))?\s*$",
    re.IGNORECASE,
)
TABLE_RE = re.compile(r"^Table\s+(\d+[A-Z]?)\s*$", re.IGNORECASE)
SECTION_RE = re.compile(r"^(\d{1,3}[A-Z]?)\.\s+(\S.*)$")
NUMERIC_CLAUSE_RE = re.compile(r"^\((\d{1,3}[A-Za-z]?)\)\s*(.*)$")
LETTER_RE = re.compile(r"^\(([a-zA-Z])\)\s*(.*)$")
ROMAN_TOKEN_RE = re.compile(r"^(i{1,3}|iv|vi{0,3}|ix|xi{0,3}|x|v)$", re.IGNORECASE)
UNNUMBERED_RE = re.compile(
    r"^([A-Z][A-Za-z][^.]{2,90})\.\s*[-–—]\s*(\(\d+\).+)$"
)
EMBEDDED_CLAUSE_RE = re.compile(r"(\(\d+\).+)$")
PROVISO_RE = re.compile(
    r"^(Provided(?:\s+further)?\s+that\b|Explanation(?:\s+\d+)?\s*[:.\-–]|Note\s*:)",
    re.IGNORECASE,
)
TERM_RE = re.compile(r"^[“\"'](.+?)[”\"']\s+means\b")
SERIAL_RE = re.compile(r"^\d+\.?$")
HEADER_CELL_RE = re.compile(r"^\(\d+\)$")
SI_NO_RE = re.compile(r"^S[Il1]\.?\s*No\.?$", re.IGNORECASE)


def default_extraction_dir() -> Path:
    return project_root() / "data" / "regulatory_processed" / "extracted_text"


def default_provision_dir() -> Path:
    return project_root() / "data" / "regulatory_processed" / "provisions"


def parse_principal_documents(
    manifest_path: Path | None = None,
    extraction_dir: Path | None = None,
    output_dir: Path | None = None,
) -> list[dict]:
    """Parse the five extracted principal documents. The manifest is only read."""
    records = load_manifest_records(manifest_path or default_manifest_path())
    source_dir = Path(extraction_dir) if extraction_dir else default_extraction_dir()
    destination = Path(output_dir) if output_dir else default_provision_dir()
    parsed = []
    for record in records:
        extraction_path = source_dir / f"{record['document_id']}.json"
        extraction = json.loads(extraction_path.read_text(encoding="utf-8"))
        parsed.append(
            parse_extraction(
                extraction,
                document_type=record.get("document_type"),
                parent_document_id=record.get("parent_document_id"),
                document_name=record.get("document_name"),
                output_dir=destination,
            )
        )
    return parsed


def parse_extraction(
    extraction: dict,
    *,
    document_type: str | None = None,
    parent_document_id: str | None = None,
    document_name: str | None = None,
    output_dir: Path | None = None,
) -> dict:
    """Parse one extraction JSON object into provisions."""
    document_id = extraction["document_id"]
    numbered_type = "section" if document_type == "act" else "regulation"
    parser = ProvisionParser(
        document_id=document_id,
        parent_document_id=parent_document_id,
        numbered_type=numbered_type,
    )
    for row in group_rows(collect_lines(extraction)):
        parser.consume(row)
    parser.finish()

    result = {
        "schema_version": 1,
        "parser": "modules.regulatory_ingestion.parse_provisions",
        "parsing_method": PARSING_METHOD,
        "legal_verification": LEGAL_VERIFICATION,
        "legal_verification_note": (
            "Parsing status records how text was segmented. "
            "It is not a verification that a provision is legally in force."
        ),
        "document_id": document_id,
        "document_name": document_name if document_name is not None else extraction.get("document_name"),
        "document_type": document_type,
        "parent_document_id": parent_document_id,
        "original_filename": extraction.get("original_filename"),
        "source_url": extraction.get("source_url"),
        "source_checksum_sha256": extraction.get("checksum_sha256"),
        "pdf_page_numbering": (
            "1-based PDF page numbers copied from the extraction. "
            "Printed page numbers inside the text are not used."
        ),
        "warnings": parser.document_warnings(),
        "summary": parser.summary(),
        "provisions": parser.provisions,
    }
    if output_dir is not None:
        destination = Path(output_dir)
        destination.mkdir(parents=True, exist_ok=True)
        output_path = destination / f"{document_id}.json"
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        result["output_path"] = output_path.as_posix()
    return result


def collect_lines(extraction: dict) -> list[dict]:
    lines = []
    for page in extraction.get("pages", []):
        page_number = page["pdf_page_number"]
        section_id = page.get("section_id")
        for block in page.get("blocks", []):
            if block.get("block_type") == "image":
                lines.append({
                    "pdf_page_number": page_number,
                    "section_id": section_id,
                    "block_reading_order": block.get("reading_order"),
                    "line_reading_order": None,
                    "text": "",
                    "bbox": list(block.get("bbox") or []),
                    "x0": (block.get("bbox") or [0])[0],
                    "y0": (block.get("bbox") or [0, 0])[1],
                    "scripts": [],
                    "warnings": [],
                    "kind": "image",
                })
                continue
            for line in block.get("lines", []):
                text = line.get("text") or ""
                if text.strip() == "":
                    continue
                spans = line.get("spans") or []
                lines.append({
                    "pdf_page_number": page_number,
                    "section_id": section_id,
                    "block_reading_order": block.get("reading_order"),
                    "line_reading_order": line.get("reading_order"),
                    "text": text,
                    "bbox": list(line.get("bbox") or []),
                    "x0": (line.get("bbox") or [0])[0],
                    "y0": (line.get("bbox") or [0, 0])[1],
                    "scripts": sorted({span.get("script") for span in spans if span.get("script")}),
                    "warnings": sorted({
                        warning
                        for span in spans
                        for warning in (span.get("encoding_warnings") or [])
                    }),
                    "kind": "text",
                })
    lines.sort(key=lambda item: (item["pdf_page_number"], item["y0"], item["x0"]))
    return lines


def group_rows(lines: list[dict]) -> list[dict]:
    rows = []
    for line in lines:
        line_kind = _line_kind(line)
        if (
            rows
            and rows[-1]["pdf_page_number"] == line["pdf_page_number"]
            and rows[-1]["kind"] == line_kind
            and abs(line["y0"] - rows[-1]["y0"]) <= BASELINE_TOLERANCE
        ):
            rows[-1]["lines"].append(line)
            continue
        rows.append({
            "pdf_page_number": line["pdf_page_number"],
            "section_id": line["section_id"],
            "kind": line_kind,
            "y0": line["y0"],
            "lines": [line],
        })
    for row in rows:
        row["lines"].sort(key=lambda item: item["x0"])
        row["x0"] = min(item["x0"] for item in row["lines"])
        row["text"] = "".join(item["text"] for item in row["lines"])
        row["stripped"] = " ".join(row["text"].split())
    return rows


def _line_kind(line: dict) -> str:
    if line["kind"] == "image":
        return "image"
    warnings = set(line["warnings"])
    scripts = set(line["scripts"])
    if warnings & ENCODING_WARNINGS and "english" not in scripts and "mixed" not in scripts:
        return "encoding_problem"
    if "hindi" in scripts and "english" not in scripts and "mixed" not in scripts:
        return "hindi"
    if "english" in scripts or "mixed" in scripts:
        return "english"
    if "symbol_font_private_use" in warnings:
        return "symbol"
    return "other"


class ProvisionParser:
    def __init__(self, *, document_id: str, parent_document_id: str | None, numbered_type: str):
        self.document_id = document_id
        self.parent_document_id = parent_document_id
        self.numbered_type = numbered_type
        self.provisions: list[dict] = []
        self.stack: list[dict] = []
        self.sequence = 0
        self.open_unclassified: dict | None = None
        self.unclassified_reason: str | None = None
        self.table: dict | None = None
        self.table_mode: str | None = None
        self.last_table_row: dict | None = None
        self.last_lower_letter: str | None = None
        self.definition_context = False
        self.press_release: dict | None = None

    def consume(self, row: dict) -> None:
        if row["section_id"] == "press_release":
            self._close_table()
            if self.press_release is None:
                self._close_unclassified()
                self.press_release = self._new_provision(
                    "press_release",
                    row,
                    parsing_method="press_release_section_v1",
                    parsing_status="parsed",
                    confidence="high",
                    parent=None,
                    level=0,
                    family="press_release",
                )
                self.provisions.append(self.press_release)
            self._append_row(self.press_release, row)
            return

        kind = row["kind"]
        if kind == "encoding_problem":
            self._unclassified(row, "encoding_problem_not_verified_evidence", "not_verified_evidence")
            return
        if kind == "hindi":
            self._unclassified(row, "hindi_text_not_parsed_as_verified_evidence", "unclassified")
            return
        if kind == "image":
            self._unclassified(row, "image_without_selectable_text", "unclassified")
            return
        if kind == "symbol":
            self._unclassified(row, "symbol_font_private_use", "unclassified")
            return
        if _is_running_header(row["stripped"]):
            self._unclassified(row, "running_header", "unclassified")
            return

        if self.table_mode == "caption" and _is_table_header(row):
            self._close_unclassified()
            self._start_table_data(row)
            return
        if self.table_mode == "data" and not _ends_table(row):
            self._close_unclassified()
            self._add_table_row(row)
            return
        if self.table_mode == "caption" and not _ends_table(row):
            self._close_unclassified()
            self._append_row(self.table, row)
            return

        if self.table_mode and _ends_table(row):
            self._close_table()

        marker = self._match_marker(row)
        if marker is None:
            if self.stack:
                self._close_unclassified()
                self._append_row(self.stack[-1], row)
            else:
                self._unclassified(row, "before_or_outside_structure", "unclassified")
            return

        self._close_unclassified()
        if marker["family"] == "table":
            self._open_table(row, marker)
            return
        if self.table_mode:
            self._close_table()
        self._open_marker(row, marker)

    def finish(self) -> None:
        self._close_table()
        self._close_unclassified()

    def summary(self) -> dict:
        counts: dict[str, int] = {}
        unclassified_lines = 0
        warning_counts: dict[str, int] = {}
        for provision in self.provisions:
            counts[provision["provision_type"]] = counts.get(provision["provision_type"], 0) + 1
            if provision["provision_type"] == "unclassified":
                unclassified_lines += len(provision["source_lines"])
            for warning in provision["warnings"]:
                warning_counts[warning] = warning_counts.get(warning, 0) + 1
        return {
            "provision_count": len(self.provisions),
            "provision_counts_by_type": counts,
            "unclassified_provision_count": counts.get("unclassified", 0),
            "unclassified_text_count": unclassified_lines,
            "parsing_warnings": warning_counts,
            "legal_verification": LEGAL_VERIFICATION,
        }

    def document_warnings(self) -> list[str]:
        warnings = [
            "parsed_text_is_not_legally_verified",
        ]
        summary = self.summary()
        if summary["parsing_warnings"].get("encoding_problem_not_verified_evidence"):
            warnings.append("corrupted_text_was_not_used_as_verified_evidence")
        if summary["parsing_warnings"].get("hindi_text_not_parsed_as_verified_evidence"):
            warnings.append("hindi_text_was_retained_without_structural_parsing")
        return warnings

    def _match_marker(self, row: dict) -> dict | None:
        stripped = row["stripped"]
        if CHAPTER_RE.match(stripped):
            return {"family": "chapter", "type": "chapter", "printed": CHAPTER_RE.match(stripped).group(1), "level": 10}
        if PART_RE.match(stripped):
            return {"family": "part", "type": "part", "printed": PART_RE.match(stripped).group(1), "level": 10}
        if _is_schedule_heading(stripped, row["x0"]):
            match = SCHEDULE_RE.match(stripped)
            printed = None
            if match:
                printed = match.group(2) or (match.group(1).split()[1] if match.group(1) else None)
            return {"family": "schedule", "type": "schedule", "printed": printed, "level": 10}
        if ANNEX_RE.match(stripped):
            match = ANNEX_RE.match(stripped)
            return {"family": "annexure", "type": "annexure", "printed": match.group(2), "level": 10}
        if TABLE_RE.match(stripped):
            return {"family": "table", "type": "table", "printed": TABLE_RE.match(stripped).group(1), "level": 25}
        if _is_table_header(row) and self._inside("schedule", "section", "regulation", "chapter"):
            return {"family": "table", "type": "table", "printed": None, "level": 25, "header": True}
        if PROVISO_RE.match(stripped) and self.stack:
            return {"family": "paragraph", "type": "paragraph", "printed": None, "level": 70}
        section = SECTION_RE.match(stripped)
        if section and row["x0"] < 120 and _is_numbered_heading(section.group(2)):
            printed = section.group(1)
            if any(item["family"] == "schedule" for item in self.stack):
                return {
                    "family": "numbered_list",
                    "type": "numbered_list",
                    "printed": printed,
                    "level": 20,
                    "confidence": "medium",
                }
            return {
                "family": "numbered",
                "type": self.numbered_type,
                "printed": printed,
                "level": 20,
                "confidence": "high",
            }
        unnumbered = UNNUMBERED_RE.match(stripped)
        if unnumbered and row["x0"] < 140:
            return {
                "family": "numbered",
                "type": self.numbered_type,
                "printed": None,
                "level": 20,
                "confidence": "medium",
                "warning": "no_printed_number",
            }
        numeric = NUMERIC_CLAUSE_RE.match(stripped)
        if numeric and self._inside("section", "regulation", "schedule", "chapter") and row["x0"] < 160:
            return {"family": "clause_num", "type": "clause", "printed": numeric.group(1), "level": 30}
        roman = re.match(r"^\((i{1,3}|iv|vi{0,3}|ix|xi{0,3}|xii|xiii|xiv|xv)\)\s*(.*)$", stripped, re.IGNORECASE)
        if roman and len(roman.group(1)) > 1 and self._inside("section", "regulation", "clause", "definition", "sub_clause", "schedule"):
            return {"family": "clause_roman", "type": "sub_clause", "printed": roman.group(1), "level": 60}
        letter = LETTER_RE.match(stripped)
        if letter and self._inside("section", "regulation", "clause", "definition", "schedule"):
            token = letter.group(1)
            if token.islower() and _is_ambiguous_roman(token) and not _continues_letters(self.last_lower_letter, token):
                return {"family": "clause_roman", "type": "sub_clause", "printed": token, "level": 60, "warning": "ambiguous_marker_resolved_by_context"}
            if token.islower() and ROMAN_TOKEN_RE.match(token) and token.lower() not in {"i", "v", "x"}:
                return {"family": "clause_roman", "type": "sub_clause", "printed": token, "level": 60}
            if token.isupper():
                return {"family": "clause_upper", "type": "sub_clause", "printed": token, "level": 40}
            return {"family": "clause_lower", "type": "sub_clause", "printed": token, "level": 50}
        return None

    def _open_marker(self, row: dict, marker: dict) -> None:
        self._pop_to(marker["level"])
        parent = self.stack[-1] if self.stack else None
        warnings = [marker["warning"]] if marker.get("warning") else []
        provision_type = marker["type"]
        term = None
        method = PARSING_METHOD
        if marker["family"] in {"clause_lower", "clause_upper", "clause_num"} and self._in_definitions(parent):
            body = _body_after_marker(row["text"])
            found = TERM_RE.match(body.strip())
            if found or (marker["family"] == "clause_lower" and "means" in body):
                provision_type = "definition"
                method = "definition_means_pattern_v1"
                term = found.group(1) if found else None
        provision = self._new_provision(
            provision_type,
            row,
            parsing_method=method,
            parsing_status="parsed",
            confidence=marker.get("confidence", "high" if not marker.get("warning") else "medium"),
            parent=parent,
            level=marker["level"],
            family=marker["family"],
            printed_number=marker.get("printed"),
            term=term,
            warnings=warnings,
        )
        self.provisions.append(provision)
        self._append_row(provision, row)
        self.stack.append(provision)
        if marker["family"] == "clause_lower" and isinstance(marker.get("printed"), str) and marker["printed"].islower():
            self.last_lower_letter = marker["printed"]
        elif marker["family"] in {"numbered", "chapter", "schedule", "part"}:
            self.last_lower_letter = None
        self.definition_context = self._in_definitions(provision)
        embedded = _embedded_clause(row["text"])
        if marker["family"] == "numbered" and embedded:
            self._open_embedded_clause(row, embedded, provision)

    def _open_embedded_clause(self, row: dict, clause_text: str, parent: dict) -> None:
        printed = NUMERIC_CLAUSE_RE.match(clause_text.strip())
        provision = self._new_provision(
            "clause",
            row,
            parsing_method=PARSING_METHOD,
            parsing_status="parsed",
            confidence="high",
            parent=parent,
            level=30,
            family="clause_num",
            printed_number=printed.group(1) if printed else None,
            warnings=["embedded_clause_sliced_from_source_line"],
        )
        provision["text"] = clause_text
        self._remember_line_refs(provision, row)
        self.provisions.append(provision)
        self.stack.append(provision)

    def _open_table(self, row: dict, marker: dict) -> None:
        self._pop_to(marker["level"])
        parent = self.stack[-1] if self.stack else None
        provision = self._new_provision(
            "table",
            row,
            parsing_method="table_column_alignment_v1",
            parsing_status="parsed",
            confidence="medium",
            parent=parent,
            level=marker["level"],
            family="table",
            printed_number=marker.get("printed"),
            warnings=["table_columns_are_left_to_right_text_positions"],
        )
        provision["columns"] = []
        provision["rows"] = []
        self.provisions.append(provision)
        self.stack.append(provision)
        self.table = provision
        self.last_table_row = None
        if marker.get("header") or _is_table_header(row):
            self.table_mode = "data"
            self._start_table_data(row)
        else:
            self.table_mode = "caption"
            self._append_row(provision, row)

    def _start_table_data(self, row: dict) -> None:
        self.table_mode = "data"
        columns = []
        for index, line in enumerate(row["lines"], start=1):
            columns.append({
                "column_index": index,
                "header_text": line["text"],
                "x0": line["x0"],
            })
        self.table["columns"] = columns
        self._add_table_row(row, row_kind="header")

    def _add_table_row(self, row: dict, row_kind: str = "data") -> None:
        cells = []
        for line in row["lines"]:
            cells.append({
                "text": line["text"],
                "source_texts": [line["text"]],
                "bbox": line["bbox"],
                "x0": line["x0"],
                "pdf_page_number": line["pdf_page_number"],
            })
        if (
            row_kind == "data"
            and self.last_table_row
            and self.last_table_row["row_kind"] == "data"
            and not any(SERIAL_RE.fullmatch(" ".join(cell["text"].split())) for cell in cells)
        ):
            for cell in cells:
                target = min(self.last_table_row["cells"], key=lambda item: abs(item["x0"] - cell["x0"]))
                if abs(target["x0"] - cell["x0"]) <= 40:
                    target["source_texts"].append(cell["text"])
                    target["text"] = "\n".join(target["source_texts"])
                else:
                    self.last_table_row["cells"].append(cell)
            self.last_table_row["cells"].sort(key=lambda item: item["x0"])
            for index, cell in enumerate(self.last_table_row["cells"], start=1):
                cell["column_index"] = index
            self._append_row(self.table, row)
            return
        for index, cell in enumerate(cells, start=1):
            cell["column_index"] = index
        stored = {
            "row_kind": row_kind,
            "pdf_page_number": row["pdf_page_number"],
            "cells": cells,
        }
        self.table["rows"].append(stored)
        self.last_table_row = stored
        self._append_row(self.table, row)

    def _close_table(self) -> None:
        if self.table and self.table in self.stack:
            self.stack.remove(self.table)
        self.table = None
        self.table_mode = None
        self.last_table_row = None

    def _unclassified(self, row: dict, reason: str, status: str) -> None:
        if self.open_unclassified is None or self.unclassified_reason != reason:
            self._close_unclassified()
            parent = None
            provision = self._new_provision(
                "unclassified",
                row,
                parsing_method="unclassified_retained_v1",
                parsing_status=status,
                confidence=None,
                parent=parent,
                level=None,
                family="unclassified",
                warnings=[reason],
            )
            self.provisions.append(provision)
            self.open_unclassified = provision
            self.unclassified_reason = reason
        self._append_row(self.open_unclassified, row)

    def _close_unclassified(self) -> None:
        self.open_unclassified = None
        self.unclassified_reason = None

    def _append_row(self, provision: dict, row: dict) -> None:
        if provision["text"]:
            provision["text"] += "\n" + row["text"]
        else:
            provision["text"] = row["text"]
        self._remember_line_refs(provision, row)
        pages = [item["pdf_page_number"] for item in provision["source_lines"] if item["pdf_page_number"]]
        if pages:
            provision["pdf_page_start"] = min(pages)
            provision["pdf_page_end"] = max(pages)

    def _remember_line_refs(self, provision: dict, row: dict) -> None:
        for line in row["lines"]:
            provision["source_lines"].append({
                "pdf_page_number": line["pdf_page_number"],
                "bbox": line["bbox"],
                "text": line["text"],
                "block_reading_order": line["block_reading_order"],
                "line_reading_order": line["line_reading_order"],
            })

    def _new_provision(
        self,
        provision_type: str,
        row: dict,
        *,
        parsing_method: str,
        parsing_status: str,
        confidence: str | None,
        parent: dict | None,
        level: int | None,
        family: str,
        printed_number: str | None = None,
        term: str | None = None,
        warnings: list[str] | None = None,
    ) -> dict:
        self.sequence += 1
        return {
            "provision_id": f"{self.document_id}:{self.sequence:04d}",
            "document_id": self.document_id,
            "parent_document_id": self.parent_document_id,
            "parent_provision_id": parent["provision_id"] if parent else None,
            "provision_type": provision_type,
            "printed_number": printed_number,
            "term": term,
            "text": "",
            "parsing_method": parsing_method,
            "parsing_status": parsing_status,
            "confidence": confidence,
            "legal_verification": LEGAL_VERIFICATION,
            "warnings": list(warnings or []),
            "hierarchy_level": level,
            "family": family,
            "pdf_page_start": row["pdf_page_number"],
            "pdf_page_end": row["pdf_page_number"],
            "source_lines": [],
        }

    def _pop_to(self, level: int) -> None:
        while self.stack and (self.stack[-1]["hierarchy_level"] or 0) >= level:
            self.stack.pop()

    def _inside(self, *types: str) -> bool:
        return any(item["provision_type"] in types or item["family"] in types for item in self.stack)

    def _in_definitions(self, provision: dict | None) -> bool:
        nodes = list(self.stack)
        if provision is not None and provision not in nodes:
            nodes.append(provision)
        for node in nodes:
            if "definition" in node.get("text", "").lower() or node["provision_type"] == "definition":
                return True
        return False


def _is_numbered_heading(remainder: str) -> bool:
    words = remainder.split()
    if not words:
        return False
    if len(words) >= 2:
        return True
    return words[0][:1].isupper()


def _is_schedule_heading(stripped: str, x0: float) -> bool:
    if not SCHEDULE_RE.match(stripped):
        return False
    if stripped.endswith((";", ",", ".")) and not stripped.upper().startswith("THE "):
        return False
    if stripped.upper().startswith("SCHEDULE") or stripped.upper().startswith("THE "):
        return True
    return x0 >= 180


def _is_running_header(stripped: str) -> bool:
    if re.fullmatch(r"\d{1,3}", stripped):
        return True
    if "GAZETTE OF INDIA" in stripped:
        return True
    if re.match(r"^\[?PART III\b", stripped):
        return True
    if stripped in {"EXTRAORDINARY", "PUBLISHED BY AUTHORITY"}:
        return True
    if re.match(r"^REGD\.?\s+NO\b", stripped):
        return True
    if re.match(r"^No\.\s+\d+\]?$", stripped):
        return True
    return False


def _is_table_header(row: dict) -> bool:
    cells = [" ".join(line["text"].split()) for line in row["lines"]]
    numbered = sum(1 for cell in cells if HEADER_CELL_RE.fullmatch(cell))
    if numbered >= 3:
        return True
    return any(SI_NO_RE.fullmatch(cell) for cell in cells) and len(cells) >= 2


def _ends_table(row: dict) -> bool:
    stripped = row["stripped"]
    if CHAPTER_RE.match(stripped) or PART_RE.match(stripped) or ANNEX_RE.match(stripped):
        return True
    if _is_schedule_heading(stripped, row["x0"]):
        return True
    if TABLE_RE.match(stripped):
        return True
    if PROVISO_RE.match(stripped) and row["x0"] < 120:
        return True
    section = SECTION_RE.match(stripped)
    if section and row["x0"] < 120 and len(section.group(2).split()) >= 4:
        return True
    return False


def _embedded_clause(text: str) -> str | None:
    match = re.search(r"\.\s*[-–—]\s*(\(\d+\).+)$", text)
    if match:
        return match.group(1)
    return None


def _body_after_marker(text: str) -> str:
    match = re.match(r"^\s*\([^)]+\)\s*(.*)$", text)
    return match.group(1) if match else text


def _is_ambiguous_roman(token: str) -> bool:
    return token.lower() in {"i", "v", "x"}


def _continues_letters(previous: str | None, token: str) -> bool:
    if not previous or len(previous) != 1 or len(token) != 1:
        return False
    return ord(token.lower()) == ord(previous.lower()) + 1


def main() -> None:
    parsed = parse_principal_documents()
    for result in parsed:
        summary = result["summary"]
        print(
            result["document_id"],
            summary["provision_count"],
            summary["unclassified_text_count"],
            result.get("output_path"),
        )


if __name__ == "__main__":
    main()
