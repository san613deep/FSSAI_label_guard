"""Extract selectable text from regulatory PDFs, page by page.

This module reads PyMuPDF text, blocks, and coordinates. It does not interpret
clauses, apply compliance rules, call an LLM, run OCR, or write vectors. It
does not modify the source PDF or the document manifest.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import fitz  # PyMuPDF

from .text_scripts import (
    SCRIPT_ENCODING_PROBLEM,
    SCRIPT_ENGLISH,
    SCRIPT_HINDI,
    SCRIPT_MIXED,
    SCRIPT_OTHER,
    WARNING_CONTROL,
    WARNING_CUSTOM_FONT,
    WARNING_FONT_LATIN,
    WARNING_SYMBOL_FONT,
    classify_span,
)


SUSPICIOUSLY_LOW_NONSPACE_CHARACTERS = 40

PRINCIPAL_DOCUMENT_IDS = (
    "fssai-act-original",
    "fssai-health-supplements-original",
    "fssai-labelling-display-original",
    "fssai-packaging-original",
    "fssai-advertising-claims-original",
)

ADVERTISING_DOCUMENT_ID = "fssai-advertising-claims-original"
PRESS_RELEASE_SECTION = "press_release"
GAZETTE_SECTION = "gazette_notification"

TEXT_FIELD_RULES = [
    "selectable_text is the unmodified result of page.get_text('text', sort=True).",
    "Each span text is stored exactly as PyMuPDF returned it.",
    "english_text, hindi_text, mixed_text, other_text, and encoding_problem_text group those span texts by script. A newline is inserted only between source lines that contain that script.",
    "Latin text returned from a Devanagari or custom-encoded font is kept in encoding_problem_text. It is not repaired and it is not copied into hindi_text or english_text.",
    "A Symbol, Wingdings, or ZapfDingbats private-use character is preserved and reported as symbol_font_private_use. It is not replaced with a Unicode bullet.",
    "Tables, schedules, footnotes, annexures, headers, and image blocks are retained. Image bytes are not copied and no OCR is applied.",
    "pdf_page_number is the 1-based index of the page in the PDF. Printed page numbers inside the text are not used.",
]


class RegulatoryExtractionError(Exception):
    """The PDF could not be opened for selectable-text extraction."""


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_manifest_path() -> Path:
    return project_root() / "data" / "document_manifest.json"


def default_output_dir() -> Path:
    return project_root() / "data" / "regulatory_processed" / "extracted_text"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pymupdf_version() -> str:
    version = getattr(fitz, "VersionBind", None)
    if version:
        return str(version)
    version = getattr(fitz, "version", "")
    if isinstance(version, (tuple, list)) and version:
        return str(version[0])
    return str(version)


def load_manifest_records(
    manifest_path: Path | None = None,
    document_ids: tuple[str, ...] = PRINCIPAL_DOCUMENT_IDS,
) -> list[dict]:
    """Read manifest records. The manifest file is not written."""
    path = Path(manifest_path) if manifest_path else default_manifest_path()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    by_id = {record["document_id"]: record for record in manifest["documents"]}
    missing = [document_id for document_id in document_ids if document_id not in by_id]
    if missing:
        raise RegulatoryExtractionError(
            "Manifest has no record for: " + ", ".join(missing)
        )
    return [by_id[document_id] for document_id in document_ids]


def extract_principal_documents(
    manifest_path: Path | None = None,
    output_dir: Path | None = None,
    *,
    project_root_path: Path | None = None,
) -> list[dict]:
    """Extract the five acquired principal PDFs listed in the manifest."""
    root = Path(project_root_path) if project_root_path else project_root()
    records = load_manifest_records(manifest_path)
    destination = Path(output_dir) if output_dir else default_output_dir()
    extracted = []
    for record in records:
        local_file_path = record.get("local_file_path")
        if not local_file_path:
            raise RegulatoryExtractionError(
                f"{record['document_id']} has no local_file_path in the manifest."
            )
        extracted.append(
            extract_regulatory_pdf(
                root / local_file_path,
                document_id=record["document_id"],
                document_name=record.get("document_name"),
                source_url=record.get("source_url"),
                manifest_checksum_sha256=record.get("checksum_sha256"),
                local_file_path=local_file_path,
                output_dir=destination,
            )
        )
    return extracted


def extract_regulatory_pdf(
    pdf_path: Path,
    *,
    document_id: str,
    source_url: str | None = None,
    document_name: str | None = None,
    manifest_checksum_sha256: str | None = None,
    local_file_path: str | None = None,
    output_dir: Path | None = None,
) -> dict:
    """Extract one PDF and, when output_dir is set, write its JSON file."""
    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"Regulatory PDF not found: {path}")

    checksum = sha256_file(path)
    stored_path = local_file_path or path.name
    result = {
        "schema_version": 1,
        "extractor": "modules.regulatory_ingestion",
        "extraction_method": "PyMuPDF selectable text",
        "pymupdf_version": pymupdf_version(),
        "document_id": document_id,
        "document_name": document_name,
        "original_filename": path.name,
        "source_url": source_url,
        "local_file_path": stored_path.replace("\\", "/"),
        "checksum_sha256": checksum,
        "manifest_checksum_sha256": manifest_checksum_sha256,
        "checksum_matches_manifest": (
            None
            if manifest_checksum_sha256 is None
            else checksum == manifest_checksum_sha256
        ),
        "pdf_page_numbering": (
            "1-based index of the page in the original PDF. "
            "Printed page numbers inside the document are left in the text."
        ),
        "text_field_rules": list(TEXT_FIELD_RULES),
        "low_text_threshold_nonspace_characters": SUSPICIOUSLY_LOW_NONSPACE_CHARACTERS,
        "document_extraction_status": "completed",
        "error": None,
        "section_classification": "not_applicable",
        "sections": [],
        "summary": {},
        "page_count": 0,
        "pages": [],
    }

    try:
        document = fitz.open(path)
    except Exception as exc:
        result["document_extraction_status"] = "failed"
        result["error"] = f"Could not open the PDF: {exc}"
        result["summary"] = _empty_summary()
        return _finish(result, output_dir)

    try:
        if document.is_encrypted:
            result["document_extraction_status"] = "encrypted"
            result["error"] = "This PDF is password-protected. Unlock it before extraction."
            result["page_count"] = document.page_count
            result["summary"] = _empty_summary(document.page_count)
            return _finish(result, output_dir)

        pages = []
        for index, page in enumerate(document):
            pages.append(_extract_page(page, index + 1))
        result["pages"] = pages
        result["page_count"] = document.page_count
    finally:
        document.close()

    _assign_sections(result)
    result["summary"] = _summarize(result["pages"])
    if result["summary"]["failed_pages"]:
        result["document_extraction_status"] = "completed_with_page_failures"
    return _finish(result, output_dir)


def _extract_page(page, pdf_page_number: int) -> dict:
    try:
        selectable_text = page.get_text("text", sort=True) or ""
        raw = page.get_text("dict", sort=True) or {}
        blocks = [
            _convert_block(block, order)
            for order, block in enumerate(raw.get("blocks", []), start=1)
        ]
    except Exception as exc:
        return {
            "pdf_page_number": pdf_page_number,
            "page_label": None,
            "width": None,
            "height": None,
            "rotation": None,
            "section_id": None,
            "extraction_status": "failed",
            "warnings": [],
            "error": str(exc),
            "character_count": 0,
            "nonspace_character_count": 0,
            "selectable_text": "",
            "english_text": "",
            "hindi_text": "",
            "mixed_text": "",
            "other_text": "",
            "encoding_problem_text": "",
            "blocks": [],
        }

    nonspace = _nonspace_count(selectable_text)
    warnings = []
    if nonspace == 0:
        status = "empty"
    else:
        status = "extracted"
        if nonspace < SUSPICIOUSLY_LOW_NONSPACE_CHARACTERS:
            warnings.append("low_text")
    page_warnings = _page_encoding_warnings(blocks)
    warnings.extend(page_warnings)

    grouped = _group_span_text(blocks)
    return {
        "pdf_page_number": pdf_page_number,
        "page_label": page.get_label(),
        "width": _round_number(page.rect.width),
        "height": _round_number(page.rect.height),
        "rotation": page.rotation,
        "section_id": None,
        "extraction_status": status,
        "warnings": warnings,
        "error": None,
        "character_count": len(selectable_text),
        "nonspace_character_count": nonspace,
        "selectable_text": selectable_text,
        "english_text": grouped[SCRIPT_ENGLISH],
        "hindi_text": grouped[SCRIPT_HINDI],
        "mixed_text": grouped[SCRIPT_MIXED],
        "other_text": grouped[SCRIPT_OTHER],
        "encoding_problem_text": grouped[SCRIPT_ENCODING_PROBLEM],
        "blocks": blocks,
    }


def _convert_block(block: dict, reading_order: int) -> dict:
    bbox = _round_bbox(block.get("bbox", (0, 0, 0, 0)))
    if block.get("type") == 1:
        return {
            "reading_order": reading_order,
            "pdf_block_number": block.get("number"),
            "block_type": "image",
            "bbox": bbox,
            "width": block.get("width"),
            "height": block.get("height"),
            "ext": block.get("ext"),
            "colorspace": block.get("colorspace"),
            "xres": block.get("xres"),
            "yres": block.get("yres"),
            "bpc": block.get("bpc"),
            "size": block.get("size"),
            "text": "",
            "lines": [],
            "note": "Image block retained. Image bytes are not stored and no OCR was applied.",
        }

    lines = []
    for line_order, line in enumerate(block.get("lines", []), start=1):
        spans = []
        for span_order, span in enumerate(line.get("spans", []), start=1):
            text = span.get("text", "")
            font = span.get("font") or ""
            script, encoding_warnings = classify_span(text, font)
            origin = span.get("origin")
            spans.append({
                "reading_order": span_order,
                "text": text,
                "bbox": _round_bbox(span.get("bbox", (0, 0, 0, 0))),
                "origin": _round_bbox(origin) if origin else None,
                "font": font,
                "size": _round_number(span.get("size")),
                "flags": span.get("flags"),
                "color": span.get("color"),
                "script": script,
                "encoding_warnings": encoding_warnings,
            })
        lines.append({
            "reading_order": line_order,
            "bbox": _round_bbox(line.get("bbox", (0, 0, 0, 0))),
            "wmode": line.get("wmode"),
            "direction": _round_bbox(line.get("dir")) if line.get("dir") else None,
            "text": "".join(span["text"] for span in spans),
            "spans": spans,
        })

    return {
        "reading_order": reading_order,
        "pdf_block_number": block.get("number"),
        "block_type": "text",
        "bbox": bbox,
        "text": "\n".join(line["text"] for line in lines),
        "lines": lines,
    }


def _group_span_text(blocks: list[dict]) -> dict[str, str]:
    grouped = {
        SCRIPT_ENGLISH: [],
        SCRIPT_HINDI: [],
        SCRIPT_MIXED: [],
        SCRIPT_OTHER: [],
        SCRIPT_ENCODING_PROBLEM: [],
    }
    for block in blocks:
        for line in block.get("lines", []):
            for script, bucket in grouped.items():
                pieces = [
                    span["text"]
                    for span in line.get("spans", [])
                    if span.get("script") == script
                ]
                if pieces:
                    bucket.append("".join(pieces))
    return {script: "\n".join(lines) for script, lines in grouped.items()}


def _page_encoding_warnings(blocks: list[dict]) -> list[str]:
    found = set()
    for block in blocks:
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                found.update(span.get("encoding_warnings") or [])
    warnings = []
    if found.intersection({WARNING_FONT_LATIN, WARNING_CUSTOM_FONT, WARNING_CONTROL}):
        warnings.append("encoding_problem")
    if WARNING_SYMBOL_FONT in found:
        warnings.append("symbol_font_private_use")
    return warnings


def _assign_sections(result: dict) -> None:
    pages = result["pages"]
    if result["document_id"] != ADVERTISING_DOCUMENT_ID:
        result["section_classification"] = "not_applicable"
        result["sections"] = []
        return

    if len(pages) < 2 or pages[0].get("extraction_status") == "failed":
        result["section_classification"] = "unconfirmed"
        result["sections"] = []
        return

    first = pages[0].get("selectable_text") or ""
    second = pages[1].get("selectable_text") or ""
    press_release = "Press Release" in first and "Advertising and Claims" in first
    gazette_cover = "EXTRAORDINARY" in second and "PUBLISHED BY AUTHORITY" in second
    if not (press_release and gazette_cover and "Press Release" not in second):
        result["section_classification"] = "unconfirmed"
        result["sections"] = []
        return

    last_page = pages[-1]["pdf_page_number"]
    result["section_classification"] = "confirmed"
    result["sections"] = [
        {
            "section_id": PRESS_RELEASE_SECTION,
            "pdf_page_start": 1,
            "pdf_page_end": 1,
            "basis": (
                "PDF page 1 selectable text contains 'Press Release' and "
                "'Advertising and Claims'. The PDF page number is unchanged."
            ),
        },
        {
            "section_id": GAZETTE_SECTION,
            "pdf_page_start": 2,
            "pdf_page_end": last_page,
            "basis": (
                "PDF page 2 selectable text contains 'EXTRAORDINARY' and "
                "'PUBLISHED BY AUTHORITY', the Gazette cover. Following pages "
                "remain part of that notification. PDF page numbers are unchanged."
            ),
        },
    ]
    for page in pages:
        number = page["pdf_page_number"]
        page["section_id"] = PRESS_RELEASE_SECTION if number == 1 else GAZETTE_SECTION


def _summarize(pages: list[dict]) -> dict:
    summary = _empty_summary(len(pages))
    for page in pages:
        number = page["pdf_page_number"]
        status = page["extraction_status"]
        if status == "extracted":
            summary["extracted_pages"] += 1
        elif status == "empty":
            summary["empty_pages"].append(number)
        elif status == "failed":
            summary["failed_pages"].append(number)
        if "low_text" in page.get("warnings", []):
            summary["low_text_pages"].append(number)
        if "encoding_problem" in page.get("warnings", []):
            summary["encoding_warning_pages"].append(number)
        if "symbol_font_private_use" in page.get("warnings", []):
            summary["symbol_font_pages"].append(number)
    return summary


def _empty_summary(total_pages: int = 0) -> dict:
    return {
        "total_pages": total_pages,
        "extracted_pages": 0,
        "empty_pages": [],
        "low_text_pages": [],
        "encoding_warning_pages": [],
        "symbol_font_pages": [],
        "failed_pages": [],
    }


def _finish(result: dict, output_dir: Path | None) -> dict:
    if output_dir is None:
        return result
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    output_path = destination / f"{result['document_id']}.json"
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    result["output_path"] = output_path.as_posix()
    return result


def _nonspace_count(text: str) -> int:
    return len("".join(text.split()))


def _round_number(value):
    if isinstance(value, float):
        return round(value, 2)
    return value


def _round_bbox(values) -> list:
    return [_round_number(value) for value in values]


def main() -> None:
    extracted = extract_principal_documents()
    for result in extracted:
        summary = result["summary"]
        print(
            result["document_id"],
            result["page_count"],
            summary["extracted_pages"],
            len(summary["empty_pages"]),
            len(summary["encoding_warning_pages"]),
            result.get("output_path"),
        )


if __name__ == "__main__":
    main()
