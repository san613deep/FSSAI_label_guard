"""Coordinate label extraction without producing a compliance report.

The importable entry point is extract_label(). It runs native text extraction,
visual box detection, text-to-box mapping, heuristic region structuring, and
the Phase 5.1 ingredient and nutrition pass. Excel output stays behind a
separate call to export_workbook.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path

import fitz

if __package__:
    from .detect_boxes import detect_page_regions
    from .extract_pdf import extract_pdf
    from .map_text_to_boxes import map_page
    from .refine_content import analyze_pdf, export_workbook
    from .structure_content import build_page_structure
else:
    from detect_boxes import detect_page_regions
    from extract_pdf import extract_pdf
    from map_text_to_boxes import map_page
    from refine_content import analyze_pdf, export_workbook
    from structure_content import build_page_structure


class LabelExtractionError(Exception):
    """The PDF could not be read or is not a usable label file."""


@contextmanager
def _image_directory(output_dir):
    """Keep diagnostic page images only when the caller asks for a folder."""
    if output_dir is None:
        with tempfile.TemporaryDirectory(prefix="fssai_label_") as temporary:
            yield Path(temporary)
        return
    path = Path(output_dir).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    yield path


def extract_label(pdf_path, *, dpi=200, min_overlap=0.15, output_dir=None) -> dict:
    """Extract one label PDF into the Phase 5.1 result.

    Returns a dictionary. This function does not write Excel and does not
    build a compliance report. Pass output_dir to keep the visual-detection
    images; otherwise those images are discarded.
    """
    pdf_path = Path(pdf_path).expanduser().resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        raise LabelExtractionError(f"Please provide an existing PDF file: {pdf_path}")
    if not 72 <= dpi <= 600:
        raise LabelExtractionError("DPI must be between 72 and 600.")
    if not 0 <= min_overlap <= 1:
        raise LabelExtractionError("min_overlap must be between 0 and 1.")

    with _image_directory(output_dir) as image_dir:
        try:
            document = fitz.open(pdf_path)
        except fitz.FileDataError as error:
            raise LabelExtractionError(f"Could not read the PDF: {error}") from error
        try:
            if document.is_encrypted:
                raise LabelExtractionError(
                    "This PDF is password-protected. Unlock it before processing."
                )
            text_data = extract_pdf(pdf_path)
            mapped_pages = []
            for index, page in enumerate(document):
                visual_page = detect_page_regions(page, index + 1, image_dir, dpi)
                mapped_pages.append(visual_page)
        finally:
            document.close()

    if len(text_data["pages"]) != len(mapped_pages):
        raise LabelExtractionError(
            "Page count mismatch: "
            f"text extraction has {len(text_data['pages'])} pages and "
            f"visual detection has {len(mapped_pages)}."
        )

    pages = []
    for text_page, visual_page in zip(text_data["pages"], mapped_pages):
        mapped_page = map_page(text_page, visual_page, min_overlap)
        pages.append(build_page_structure(text_page, mapped_page))

    total_sections = sum(page["section_count"] for page in pages)
    all_sections = [section for page in pages for section in page["sections"]]
    total_key_values = sum(section["content_type"] == "key_value" for section in all_sections)
    total_unassigned = sum(page["unassigned_text_block_count"] for page in pages)
    phase51 = analyze_pdf(pdf_path)
    result = {
        "source_file": pdf_path.name,
        "page_count": text_data["page_count"],
        "phase": "5.1",
        "classification_method": (
            "Phase 5.1 uses word coordinates for table columns, keeps full ingredients declarations, "
            "and separates the product label from artwork notes. Region types remain heuristic."
        ),
        "total_sections": total_sections,
        "total_table_candidates": len(phase51["nutrition_tables"]) + len(phase51["other_tables"]),
        "total_key_value_sections": total_key_values,
        "total_unassigned_text_blocks": total_unassigned,
        "important_note": (
            "Nutrition columns come from individual word positions, so nearby values stay in separate cells. "
            "Ingredients keep their original wording and order. Remarks, colour references and approval notes "
            "are kept on the Secondary Content sheet. Check Extraction Review when a result is marked needs review."
        ),
        "pages": pages,
        **phase51,
    }
    result["source_file"] = pdf_path.name
    result["page_count"] = text_data["page_count"]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Extract structured content from a food-label PDF."
    )
    parser.add_argument("pdf", help="Input PDF path")
    parser.add_argument("--output", default="output", help="Folder for JSON and diagnostic images")
    parser.add_argument("--dpi", type=int, default=200, help="Render DPI (72-600)")
    parser.add_argument("--min-overlap", type=float, default=0.15, help="Minimum text overlap ratio (0-1)")
    parser.add_argument(
        "--excel",
        action="store_true",
        help="Also write the extraction workbook. This is not a compliance report.",
    )
    args = parser.parse_args(argv)

    output_dir = Path(args.output).expanduser().resolve()
    try:
        result = extract_label(
            args.pdf,
            dpi=args.dpi,
            min_overlap=args.min_overlap,
            output_dir=output_dir,
        )
    except FileNotFoundError as error:
        raise SystemExit(str(error))
    except LabelExtractionError as error:
        raise SystemExit(str(error))

    json_path = output_dir / f"{Path(result['source_file']).stem}_structured.json"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Pages: {result['page_count']}")
    print(f"Ingredient declarations: {len(result['ingredients'])}")
    print(f"Nutrition tables: {len(result['nutrition_tables'])}")
    print(f"Other tables: {len(result['other_tables'])}")
    print(f"Review flags: {result['review_flag_count']}")
    print(f"JSON: {json_path}")
    if args.excel:
        excel_path = output_dir / f"{Path(result['source_file']).stem}_structured.xlsx"
        export_workbook(result, excel_path)
        print(f"Excel: {excel_path}")


if __name__ == "__main__":
    main()
