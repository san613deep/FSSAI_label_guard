"""Classify compendium text without merging it into Gazette provisions.

Source lines are copied. Numbers that are not printed are left null.
No provision is marked legally verified.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..parse_provisions import collect_lines, group_rows
from .extract import disclaimer_for, guard_output_dir


PARSING_METHOD = "compendium_structure_v1"
LEGAL_VERIFICATION = "not_verified"

CHAPTER_RE = re.compile(r"^CHAPTER\s*[-–—]?\s*([IVXLCDM]+|\d+)\b", re.IGNORECASE)
PART_RE = re.compile(r"^PART\s+([IVXLCDM]+|\d+)\b", re.IGNORECASE)
SCHEDULE_RE = re.compile(r"^(THE\s+[A-Z]+\s+)?SCHEDULE\b", re.IGNORECASE)
APPENDIX_RE = re.compile(r"^(APPENDIX|ANNEXURE|ANNEX)\b", re.IGNORECASE)
REGULATION_RE = re.compile(r"^(\d{1,3}[A-Z]?)\.\s+(\S.*)$")
DECIMAL_RE = re.compile(r"^(?:\d+\[)?(\d+(?:\.\d+)+)\s*[:.\-–—]?\s*(\S.*)$")
BRACKET_CLAUSE_RE = re.compile(r"^\d+\[(\(\d+[A-Za-z]?\))\s*(.*)$")
CLAUSE_RE = re.compile(r"^\((\d{1,3}[A-Za-z]?|[a-zA-Z]|[ivxlcdm]{1,6})\)\s*(.*)$", re.IGNORECASE)
DEFINITION_RE = re.compile(r"[“\"']([^”\"']+)[”\"']\s+means\b")
TABLE_CAPTION_RE = re.compile(r"^Table\s+(\d+[A-Z]?)\b", re.IGNORECASE)
HEADER_CELL_RE = re.compile(r"^\(\d+\)$")
SI_NO_RE = re.compile(r"^S[Il1]\.?\s*No\.?$", re.IGNORECASE)
PAGE_NUMBER_RE = re.compile(r"^\d{1,3}$")
VERSION_COMPACT_RE = re.compile(
    r"Version[-–—]?(?:[IVXLCDM]+|\d+)\(\d{2}\.\d{2}\.\d{4}\)",
    re.IGNORECASE,
)
AMENDMENT_ENTRY_RE = re.compile(r"^\d{1,3}\.\s+.*\bdated\b", re.IGNORECASE)


def default_provision_dir() -> Path:
    return guard_output_dir(
        Path(__file__).resolve().parents[3]
        / "data"
        / "regulatory_processed"
        / "compendium"
        / "provisions"
    )


def classify_extraction(
    extraction: dict,
    *,
    output_dir: Path | None = None,
) -> dict:
    """Classify one extracted compendium. Gazette provision files are not written."""
    document_id = extraction["document_id"]
    classifier = CompendiumClassifier(
        document_id=document_id,
        parent_document_id=extraction.get("parent_document_id"),
        amendment_list=document_id.endswith("amendment-number-reference"),
    )
    for row in group_rows(collect_lines(extraction)):
        classifier.consume(row)
    classifier.finish()

    result = {
        "schema_version": 1,
        "parser": "modules.regulatory_ingestion.compendium.classify",
        "parsing_method": PARSING_METHOD,
        "document_role": "reference_document",
        "legal_instrument": False,
        "legal_verification": LEGAL_VERIFICATION,
        "legal_verification_note": (
            "Classification only segments compendium text. "
            "A match with Gazette wording would still not verify that either text is in force."
        ),
        "document_id": document_id,
        "document_name": extraction.get("document_name"),
        "parent_document_id": extraction.get("parent_document_id"),
        "original_filename": extraction.get("original_filename"),
        "source_url": extraction.get("source_url"),
        "source_checksum_sha256": extraction.get("checksum_sha256"),
        "version_label": extraction.get("version_label"),
        "disclaimer": extraction.get("disclaimer") or disclaimer_for(document_id),
        "disclaimer_in_pdf": extraction.get("disclaimer_in_pdf"),
        "pdf_page_numbering": (
            "1-based PDF page numbers copied from the compendium extraction. "
            "Printed page numbers inside the text are not used."
        ),
        "warnings": classifier.document_warnings(),
        "summary": classifier.summary(),
        "provisions": classifier.provisions,
    }
    if output_dir is not None:
        destination = guard_output_dir(output_dir)
        _write_json(destination / f"{document_id}.json", result)
        result["output_path"] = (destination / f"{document_id}.json").resolve().as_posix()
    return result


class CompendiumClassifier:
    def __init__(self, *, document_id: str, parent_document_id: str | None, amendment_list: bool):
        self.document_id = document_id
        self.parent_document_id = parent_document_id
        self.amendment_list = amendment_list
        self.provisions: list[dict] = []
        self.stack: list[dict] = []
        self.sequence = 0
        self.table: dict | None = None
        self.table_mode: str | None = None
        self.last_table_row: dict | None = None
        self.open_unclassified: dict | None = None
        self.unclassified_reason: str | None = None

    def consume(self, row: dict) -> None:
        kind = row["kind"]
        if kind == "encoding_problem":
            self._unclassified(row, "encoding_problem_flagged_for_review")
            return
        if kind == "hindi":
            self._unclassified(row, "hindi_text_flagged_for_review")
            return
        if kind in {"image", "symbol"}:
            self._unclassified(row, f"{kind}_flagged_for_review")
            return
        if kind == "other" and not (_is_table_header(row) or self.table_mode == "data"):
            self._unclassified(row, "other_text_flagged_for_review")
            return

        stripped = row["stripped"]
        if _is_version_heading(stripped) or PAGE_NUMBER_RE.fullmatch(stripped):
            self._close_table()
            self._close_unclassified()
            self._open(row, "heading", level=5, warning="running_header")
            return
        if _contains_disclaimer(stripped):
            self._close_table()
            self._close_unclassified()
            self._open(row, "disclaimer", level=5)
            return
        if self.amendment_list and AMENDMENT_ENTRY_RE.match(stripped):
            self._close_table()
            self._close_unclassified()
            self._open(row, "amendment_reference_entry", level=20, printed=_printed_prefix(stripped))
            return

        if self.table_mode == "data" and not _ends_table(stripped):
            self._close_unclassified()
            self._add_table_row(row)
            return
        if self.table_mode and _ends_table(stripped):
            self._close_table()

        marker = self._marker(row)
        if marker is None:
            if self.stack and self.stack[-1]["provision_type"] not in {"heading", "disclaimer"}:
                self._close_unclassified()
                self._append(self.stack[-1], row)
            else:
                self._unclassified(row, "unmatched_compendium_text")
            return

        self._close_unclassified()
        if marker["type"] == "table":
            self._open_table(row, marker)
            return
        self._open(
            row,
            marker["type"],
            level=marker["level"],
            printed=marker.get("printed"),
            term=marker.get("term"),
            warning=marker.get("warning"),
        )

    def finish(self) -> None:
        self._close_table()
        self._close_unclassified()

    def summary(self) -> dict:
        counts: dict[str, int] = {}
        review = {
            "encoding_problem_provisions": 0,
            "hindi_provisions": 0,
            "uncertain_table_alignment": 0,
            "unclassified_provisions": 0,
        }
        for provision in self.provisions:
            kind = provision["provision_type"]
            counts[kind] = counts.get(kind, 0) + 1
            warnings = set(provision["warnings"])
            if "encoding_problem_flagged_for_review" in warnings:
                review["encoding_problem_provisions"] += 1
            if "hindi_text_flagged_for_review" in warnings:
                review["hindi_provisions"] += 1
            if "uncertain_table_alignment" in warnings:
                review["uncertain_table_alignment"] += 1
            if kind == "unclassified":
                review["unclassified_provisions"] += 1
        return {
            "provision_count": len(self.provisions),
            "provision_counts_by_type": counts,
            "review_flags": review,
            "legal_verification": LEGAL_VERIFICATION,
        }

    def document_warnings(self) -> list[str]:
        warnings = [
            "reference_document_not_a_legal_instrument",
            "parsed_text_is_not_legally_verified",
        ]
        review = self.summary()["review_flags"]
        if review["encoding_problem_provisions"] or review["hindi_provisions"]:
            warnings.append("hindi_or_encoding_text_flagged_for_review")
        if review["uncertain_table_alignment"]:
            warnings.append("table_alignment_flagged_for_review")
        return warnings

    def _marker(self, row: dict) -> dict | None:
        stripped = row["stripped"]
        chapter = CHAPTER_RE.match(stripped)
        if chapter:
            return {"type": "heading", "level": 10, "printed": chapter.group(1)}
        part = PART_RE.match(stripped)
        if part:
            return {"type": "heading", "level": 10, "printed": part.group(1)}
        if APPENDIX_RE.match(stripped) and not stripped.endswith((",", ";")):
            printed = stripped.split()[1] if len(stripped.split()) > 1 else None
            return {"type": "appendix", "level": 10, "printed": printed}
        if SCHEDULE_RE.match(stripped) and not stripped.endswith((",", ";", ".")):
            return {"type": "schedule", "level": 10, "printed": _printed_suffix(stripped)}
        caption = TABLE_CAPTION_RE.match(stripped)
        if caption:
            return {"type": "table", "level": 25, "printed": caption.group(1)}
        if _is_table_header(row) and self._inside("regulation", "schedule", "appendix", "heading"):
            return {"type": "table", "level": 25, "printed": None, "header": True}
        definition = _definition_marker(stripped)
        if definition and self._inside("regulation", "schedule", "appendix", "heading", "clause"):
            return {"type": "definition", "level": 35, "printed": definition[0], "term": definition[1]}
        decimal = DECIMAL_RE.match(stripped)
        if decimal and row["x0"] < 180 and _looks_like_regulation(decimal.group(2)):
            kind = "heading" if _is_title_remainder(decimal.group(2)) else "regulation"
            return {"type": kind, "level": 18 if kind == "heading" else 20, "printed": decimal.group(1)}
        regulation = REGULATION_RE.match(stripped)
        if regulation and row["x0"] < 140 and _looks_like_regulation(regulation.group(2)):
            if self._inside("schedule", "appendix", "table"):
                return None
            return {"type": "regulation", "level": 20, "printed": regulation.group(1)}
        bracket_clause = BRACKET_CLAUSE_RE.match(stripped)
        if bracket_clause and self._inside("regulation", "schedule", "appendix", "heading", "definition"):
            printed = bracket_clause.group(1).strip("()")
            if " means " in f" {stripped.lower()} ":
                return {"type": "definition", "level": 35, "printed": printed, "term": _term_before_means(stripped)}
            return {"type": "clause", "level": 40, "printed": printed}
        clause = CLAUSE_RE.match(stripped)
        if clause and row["x0"] < 180 and self._inside("regulation", "schedule", "appendix", "heading", "definition"):
            if " means " in f" {stripped.lower()} ":
                return {"type": "definition", "level": 35, "printed": clause.group(1), "term": _term_before_means(stripped)}
            return {"type": "clause", "level": 40, "printed": clause.group(1)}
        if _is_short_heading(stripped):
            return {"type": "heading", "level": 15, "printed": None, "warning": "heading_from_capitalisation"}
        return None

    def _inside(self, *types: str) -> bool:
        return any(item["provision_type"] in types for item in self.stack)

    def _open(self, row, provision_type, *, level, printed=None, term=None, warning=None) -> None:
        self._pop_to(level)
        parent = self.stack[-1] if self.stack else None
        provision = self._new(provision_type, row, parent=parent, level=level, printed=printed, term=term)
        if warning:
            provision["warnings"].append(warning)
        self.provisions.append(provision)
        self._append(provision, row)
        self.stack.append(provision)

    def _open_table(self, row, marker) -> None:
        self._pop_to(25)
        parent = self.stack[-1] if self.stack else None
        provision = self._new("table", row, parent=parent, level=25, printed=marker.get("printed"))
        provision["warnings"].append("uncertain_table_alignment")
        provision["columns"] = []
        provision["rows"] = []
        self.provisions.append(provision)
        self.stack.append(provision)
        self.table = provision
        self.last_table_row = None
        self.table_mode = "data"
        if marker.get("header") or _is_table_header(row):
            self._set_columns(row)
            self._add_table_row(row, row_kind="header")
        else:
            self._append(provision, row)

    def _set_columns(self, row) -> None:
        self.table["columns"] = [
            {"column_index": index, "header_text": line["text"], "x0": line["x0"]}
            for index, line in enumerate(row["lines"], start=1)
        ]

    def _add_table_row(self, row, row_kind: str = "data") -> None:
        cells = [
            {
                "column_index": index,
                "text": line["text"],
                "bbox": line["bbox"],
                "x0": line["x0"],
                "pdf_page_number": line["pdf_page_number"],
            }
            for index, line in enumerate(row["lines"], start=1)
        ]
        if row_kind == "header" and not self.table["columns"]:
            self._set_columns(row)
        self.table["rows"].append({
            "row_kind": row_kind,
            "pdf_page_number": row["pdf_page_number"],
            "cells": cells,
        })
        self.last_table_row = self.table["rows"][-1]
        self._append(self.table, row)

    def _close_table(self) -> None:
        if self.table and self.table in self.stack:
            self.stack.remove(self.table)
        self.table = None
        self.table_mode = None
        self.last_table_row = None

    def _unclassified(self, row, reason: str) -> None:
        if self.open_unclassified is None or self.unclassified_reason != reason:
            self._close_unclassified()
            provision = self._new("unclassified", row, parent=None, level=None)
            provision["warnings"].append(reason)
            self.provisions.append(provision)
            self.open_unclassified = provision
            self.unclassified_reason = reason
        self._append(self.open_unclassified, row)

    def _close_unclassified(self) -> None:
        self.open_unclassified = None
        self.unclassified_reason = None

    def _append(self, provision: dict, row: dict) -> None:
        provision["text"] = f"{provision['text']}\n{row['text']}" if provision["text"] else row["text"]
        for line in row["lines"]:
            provision["source_lines"].append({
                "pdf_page_number": line["pdf_page_number"],
                "bbox": line["bbox"],
                "text": line["text"],
                "block_reading_order": line["block_reading_order"],
                "line_reading_order": line["line_reading_order"],
            })
        pages = [item["pdf_page_number"] for item in provision["source_lines"]]
        provision["pdf_page_start"] = min(pages)
        provision["pdf_page_end"] = max(pages)

    def _new(self, provision_type, row, *, parent, level, printed=None, term=None) -> dict:
        self.sequence += 1
        return {
            "provision_id": f"{self.document_id}:{self.sequence:04d}",
            "document_id": self.document_id,
            "parent_document_id": self.parent_document_id,
            "parent_provision_id": parent["provision_id"] if parent else None,
            "provision_type": provision_type,
            "printed_number": printed,
            "term": term,
            "text": "",
            "document_role": "reference_document",
            "legal_instrument": False,
            "legal_verification": LEGAL_VERIFICATION,
            "parsing_method": PARSING_METHOD,
            "warnings": [],
            "hierarchy_level": level,
            "pdf_page_start": row["pdf_page_number"],
            "pdf_page_end": row["pdf_page_number"],
            "source_lines": [],
        }

    def _pop_to(self, level: int) -> None:
        while self.stack and (self.stack[-1]["hierarchy_level"] or 0) >= level:
            self.stack.pop()


def _is_version_heading(stripped: str) -> bool:
    compact = re.sub(r"\s+", "", stripped)
    compact = re.sub(r"^\d+\|", "", compact)
    return VERSION_COMPACT_RE.search(compact) is not None


def _contains_disclaimer(stripped: str) -> bool:
    lowered = stripped.lower()
    return (
        "can't be considered a legal document" in lowered
        or "cannot be considered a legal document" in lowered
    )


def _is_table_header(row: dict) -> bool:
    cells = [" ".join(line["text"].split()) for line in row["lines"]]
    numbered = sum(1 for cell in cells if HEADER_CELL_RE.fullmatch(cell))
    if numbered >= 3:
        return True
    return any(SI_NO_RE.fullmatch(cell) for cell in cells) and len(cells) >= 2


def _ends_table(stripped: str) -> bool:
    if CHAPTER_RE.match(stripped) or PART_RE.match(stripped) or APPENDIX_RE.match(stripped):
        return True
    if SCHEDULE_RE.match(stripped) or TABLE_CAPTION_RE.match(stripped):
        return True
    decimal = DECIMAL_RE.match(stripped)
    if decimal and _looks_like_regulation(decimal.group(2)):
        return True
    regulation = REGULATION_RE.match(stripped)
    return bool(regulation and _looks_like_regulation(regulation.group(2)) and len(regulation.group(2).split()) >= 4)


def _looks_like_regulation(remainder: str) -> bool:
    letters = sum(character.isalpha() for character in remainder)
    digits = sum(character.isdigit() for character in remainder)
    return letters >= 4 and letters >= digits


def _definition_marker(stripped: str) -> tuple[str | None, str] | None:
    match = DEFINITION_RE.search(stripped)
    if not match:
        return None
    clause = CLAUSE_RE.match(stripped)
    printed = clause.group(1) if clause else None
    return printed, match.group(1)


def _is_title_remainder(remainder: str) -> bool:
    words = remainder.split()
    if not 1 <= len(words) <= 8:
        return False
    if any(character in remainder for character in ",:;()-"):
        return False
    return remainder[:1].isupper()


def _term_before_means(stripped: str) -> str | None:
    match = re.search(r"^(?:\d+\[)?(?:\([^)]+\)\s*)?(.+?)\s+means\b", stripped, re.IGNORECASE)
    if not match:
        return None
    term = match.group(1).strip(" -:[")
    return term or None


def _is_short_heading(stripped: str) -> bool:
    words = stripped.split()
    if not 1 <= len(words) <= 8 or len(stripped) > 80:
        return False
    if any(character.isdigit() for character in stripped):
        return False
    return stripped.upper() == stripped and any(character.isalpha() for character in stripped)


def _printed_prefix(stripped: str) -> str | None:
    match = re.match(r"^(\d{1,3})\.", stripped)
    return match.group(1) if match else None


def _printed_suffix(stripped: str) -> str | None:
    parts = stripped.replace("–", " ").replace("—", " ").split()
    if len(parts) >= 2 and parts[-1].isalnum():
        return parts[-1]
    return None


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
