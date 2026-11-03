"""Phase 1: inspect a PDF and export native text with page coordinates."""

import argparse
import json
from pathlib import Path

import fitz  # PyMuPDF
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def extract_pdf(pdf_path: Path) -> dict:
    """Extract page metadata, text blocks, and individual words from a PDF."""
    document = fitz.open(pdf_path)
    try:
        return _extract_open_pdf(document, pdf_path)
    finally:
        document.close()


def _extract_open_pdf(document, pdf_path: Path) -> dict:
    """Read text from an open document. The caller closes that document."""
    if document.is_encrypted:
        raise ValueError("This PDF is password-protected. Unlock it before processing.")

    result = {
        "source_file": pdf_path.name,
        "page_count": len(document),
        "metadata": document.metadata or {},
        "extraction_method": "PyMuPDF native text extraction",
        "pages": [],
    }

    for page_index, page in enumerate(document):
        page_number = page_index + 1
        raw_blocks = page.get_text("blocks", sort=True)
        text_blocks = []
        image_block_count = 0

        for block in raw_blocks:
            # PyMuPDF block tuple: x0, y0, x1, y1, text, block_no, block_type
            x0, y0, x1, y1, text, block_number = block[:6]
            block_type = block[6] if len(block) > 6 else 0

            if block_type == 1:
                image_block_count += 1
                continue

            clean_text = text.strip()
            if not clean_text:
                continue

            text_blocks.append({
                "block_id": len(text_blocks) + 1,
                "pdf_block_number": block_number,
                "text": clean_text,
                "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                "width": round(x1 - x0, 2),
                "height": round(y1 - y0, 2),
            })

        words = []
        for word in page.get_text("words", sort=True):
            # Word tuple: x0, y0, x1, y1, word, block_no, line_no, word_no
            x0, y0, x1, y1, word_text, block_no, line_no, word_no = word[:8]
            words.append({
                "word": word_text,
                "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                "block_number": block_no,
                "line_number": line_no,
                "word_number": word_no,
            })

        page_text = "\n".join(block["text"] for block in text_blocks)
        result["pages"].append({
            "page_number": page_number,
            "page_width": round(page.rect.width, 2),
            "page_height": round(page.rect.height, 2),
            "rotation": page.rotation,
            "text_block_count": len(text_blocks),
            "word_count": len(words),
            "image_block_count": image_block_count,
            "extraction_status": "native_text_found" if words else "no_native_text_found",
            "full_text": page_text,
            "text_blocks": text_blocks,
            "words": words,
        })

    return result


def fit_sheet_columns(ws):
    """Set readable column widths, with a safe maximum for long text."""
    for column_cells in ws.columns:
        max_length = 0
        column_letter = get_column_letter(column_cells[0].column)
        for cell in column_cells:
            value = "" if cell.value is None else str(cell.value)
            max_length = max(max_length, min(len(value), 70))
        ws.column_dimensions[column_letter].width = min(max(max_length + 2, 12), 55)


def export_excel(data: dict, excel_path: Path):
    workbook = Workbook()

    summary = workbook.active
    summary.title = "Summary"
    summary.append(["Property", "Value"])
    summary.append(["Source file", data["source_file"]])
    summary.append(["Page count", data["page_count"]])
    summary.append(["Extraction method", data["extraction_method"]])
    summary.append(["Note", "Native PDF text only. Scanned/image text may need OCR in a later phase."])

    blocks_ws = workbook.create_sheet("Text Blocks")
    blocks_ws.append(["Page", "Block ID", "PDF Block Number", "Text", "X0", "Y0", "X1", "Y1", "Width", "Height"])
    words_ws = workbook.create_sheet("Words")
    words_ws.append(["Page", "Word", "X0", "Y0", "X1", "Y1", "Block Number", "Line Number", "Word Number"])

    for page in data["pages"]:
        for block in page["text_blocks"]:
            x0, y0, x1, y1 = block["bbox"]
            blocks_ws.append([
                page["page_number"], block["block_id"], block["pdf_block_number"],
                block["text"], x0, y0, x1, y1, block["width"], block["height"]
            ])
        for word in page["words"]:
            x0, y0, x1, y1 = word["bbox"]
            words_ws.append([
                page["page_number"], word["word"], x0, y0, x1, y1,
                word["block_number"], word["line_number"], word["word_number"]
            ])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    for ws in workbook.worksheets:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        fit_sheet_columns(ws)

    workbook.save(excel_path)


def main():
    parser = argparse.ArgumentParser(
        description="Extract native PDF text, blocks, and coordinates into JSON and Excel."
    )
    parser.add_argument("pdf", help="Path to the PDF file you want to inspect")
    parser.add_argument("--output", default="output", help="Folder for JSON and Excel results")
    args = parser.parse_args()

    pdf_path = Path(args.pdf).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()

    if not pdf_path.exists() or not pdf_path.is_file():
        raise SystemExit(f"PDF file not found: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise SystemExit("Please provide a file with a .pdf extension.")

    output_dir.mkdir(parents=True, exist_ok=True)
    base_name = pdf_path.stem
    json_path = output_dir / f"{base_name}_extracted.json"
    excel_path = output_dir / f"{base_name}_extracted.xlsx"

    print(f"Reading: {pdf_path.name}")
    data = extract_pdf(pdf_path)

    with json_path.open("w", encoding="utf-8") as json_file:
        json.dump(data, json_file, ensure_ascii=False, indent=2)

    export_excel(data, excel_path)

    total_blocks = sum(page["text_block_count"] for page in data["pages"])
    total_words = sum(page["word_count"] for page in data["pages"])
    print("\nExtraction complete.")
    print(f"Pages: {data['page_count']}")
    print(f"Text blocks: {total_blocks}")
    print(f"Words: {total_words}")
    print(f"JSON: {json_path}")
    print(f"Excel: {excel_path}")
    print("Note: this phase extracts selectable/native PDF text; OCR and visual box detection come later.")


if __name__ == "__main__":
    try:
        main()
    except (fitz.FileDataError, ValueError, PermissionError) as error:
        raise SystemExit(f"Could not process the PDF: {error}")
