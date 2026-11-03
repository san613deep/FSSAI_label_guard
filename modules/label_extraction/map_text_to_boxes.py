"""Phase 3: map Phase 1 native text blocks to Phase 2 visual region candidates.

This is geometric association, not semantic understanding. A text block may
have multiple candidate region associations; one primary region is selected
using centre containment and then smallest-area preference.
"""

import argparse
import json
from pathlib import Path

import cv2
import fitz
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

if __package__:
    from .extract_pdf import extract_pdf
    from .detect_boxes import detect_page_regions
else:
    from extract_pdf import extract_pdf
    from detect_boxes import detect_page_regions


def area(bbox):
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def intersection_area(a, b):
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def center_inside(inner, outer):
    cx = (inner[0] + inner[2]) / 2
    cy = (inner[1] + inner[3]) / 2
    return outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def map_page(text_page, visual_page, min_overlap_ratio=0.15):
    """Associate text blocks with visual regions using PDF-point coordinates."""
    regions = visual_page["regions"]
    mapped_regions = []
    block_results = []

    for block in text_page["text_blocks"]:
        text_bbox = block["bbox"]
        text_area = area(text_bbox)
        candidates = []

        for region in regions:
            region_bbox = region["bbox_pdf_points"]
            overlap = intersection_area(text_bbox, region_bbox)
            overlap_ratio = overlap / text_area if text_area else 0.0
            is_center_inside = center_inside(text_bbox, region_bbox)
            if is_center_inside or overlap_ratio >= min_overlap_ratio:
                candidates.append({
                    "region_id": region["region_id"],
                    "overlap_area": round(overlap, 3),
                    "text_overlap_ratio": round(overlap_ratio, 4),
                    "center_inside": is_center_inside,
                    "region_area": area(region_bbox),
                })

        # Prefer the smallest candidate containing the text centre. If none
        # contains the centre, prefer the candidate covering the most text.
        containing = [c for c in candidates if c["center_inside"]]
        if containing:
            primary = min(containing, key=lambda c: c["region_area"])
            assignment_method = "center_inside_smallest_region"
        elif candidates:
            primary = max(candidates, key=lambda c: c["text_overlap_ratio"])
            assignment_method = "maximum_text_overlap"
        else:
            primary = None
            assignment_method = "unmatched"

        block_results.append({
            "block_id": block["block_id"],
            "text": block["text"],
            "bbox": text_bbox,
            "primary_region_id": primary["region_id"] if primary else None,
            "assignment_method": assignment_method,
            "candidate_region_ids": [c["region_id"] for c in candidates],
            "candidate_details": candidates,
        })

    by_id = {r["region_id"]: r for r in regions}
    for region in regions:
        region_blocks = [b for b in block_results if region["region_id"] in b["candidate_region_ids"]]
        primary_blocks = [b for b in block_results if b["primary_region_id"] == region["region_id"]]
        mapped_regions.append({
            **region,
            "associated_text_block_ids": [b["block_id"] for b in region_blocks],
            "primary_text_block_ids": [b["block_id"] for b in primary_blocks],
            "associated_text": "\n".join(b["text"] for b in primary_blocks),
        })

    return {
        "page_number": text_page["page_number"],
        "candidate_region_count": len(regions),
        "text_block_count": len(block_results),
        "mapped_text_block_count": sum(bool(b["primary_region_id"]) for b in block_results),
        "unmatched_text_block_count": sum(not b["primary_region_id"] for b in block_results),
        "regions": mapped_regions,
        "text_blocks": block_results,
    }


def style_workbook(wb):
    header_fill = PatternFill("solid", fgColor="1F4E78")
    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        for cells in ws.columns:
            letter = get_column_letter(cells[0].column)
            longest = max((len(str(c.value or "")) for c in cells), default=10)
            ws.column_dimensions[letter].width = min(max(longest + 2, 12), 55)


def export_excel(data, path):
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Property", "Value"])
    summary.append(["Source file", data["source_file"]])
    summary.append(["Pages", data["page_count"]])
    summary.append(["Candidate visual regions", data["total_candidate_regions"]])
    summary.append(["Mapped text blocks", data["total_mapped_text_blocks"]])
    summary.append(["Unmatched text blocks", data["total_unmatched_text_blocks"]])
    summary.append(["Mapping method", data["mapping_method"]])
    summary.append(["Limitation", data["important_note"]])

    regions_ws = wb.create_sheet("Region Text")
    regions_ws.append(["Page", "Region ID", "X0", "Y0", "X1", "Y1", "Associated block IDs", "Primary block IDs", "Extracted text"])
    blocks_ws = wb.create_sheet("Text Block Mapping")
    blocks_ws.append(["Page", "Block ID", "Primary Region", "Assignment Method", "Candidate Regions", "Text", "X0", "Y0", "X1", "Y1"])
    unmatched_ws = wb.create_sheet("Unmatched Blocks")
    unmatched_ws.append(["Page", "Block ID", "Text", "X0", "Y0", "X1", "Y1"])

    for page in data["pages"]:
        for region in page["regions"]:
            x0, y0, x1, y1 = region["bbox_pdf_points"]
            regions_ws.append([page["page_number"], region["region_id"], x0, y0, x1, y1,
                               ", ".join(map(str, region["associated_text_block_ids"])),
                               ", ".join(map(str, region["primary_text_block_ids"])), region["associated_text"]])
        for block in page["text_blocks"]:
            x0, y0, x1, y1 = block["bbox"]
            blocks_ws.append([page["page_number"], block["block_id"], block["primary_region_id"],
                              block["assignment_method"], ", ".join(block["candidate_region_ids"]),
                              block["text"], x0, y0, x1, y1])
            if block["primary_region_id"] is None:
                unmatched_ws.append([page["page_number"], block["block_id"], block["text"], x0, y0, x1, y1])

    style_workbook(wb)
    wb.save(path)


def main():
    parser = argparse.ArgumentParser(description="Map extracted PDF text blocks to detected visual regions.")
    parser.add_argument("pdf", help="Input PDF path")
    parser.add_argument("--output", default="output", help="Output folder")
    parser.add_argument("--dpi", type=int, default=200, help="Render DPI (72-600)")
    parser.add_argument("--min-overlap", type=float, default=0.15,
                        help="Minimum fraction of text block area overlapping a region (0-1)")
    args = parser.parse_args()

    pdf_path = Path(args.pdf).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        raise SystemExit(f"Please provide an existing PDF file: {pdf_path}")
    if not 72 <= args.dpi <= 600:
        raise SystemExit("DPI must be between 72 and 600.")
    if not 0 <= args.min_overlap <= 1:
        raise SystemExit("--min-overlap must be between 0 and 1.")
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Reading PDF: {pdf_path.name}")
    text_data = extract_pdf(pdf_path)
    document = fitz.open(pdf_path)
    visual_pages = [detect_page_regions(page, i + 1, output_dir, args.dpi)
                    for i, page in enumerate(document)]
    document.close()

    pages = []
    for text_page, visual_page in zip(text_data["pages"], visual_pages):
        mapped_page = map_page(text_page, visual_page, args.min_overlap)

        # Create a diagnostic overlay showing text-block rectangles on top of
        # the Phase 2 detected-box image. Coordinates are PDF points -> pixels.
        page_number = text_page["page_number"]
        overlay_path = output_dir / f"page_{page_number:03d}_text_mapping.png"
        base_image_path = output_dir / visual_page["images"]["detected_boxes"]
        overlay = cv2.imread(str(base_image_path))
        if overlay is not None:
            scale = args.dpi / 72.0
            for block in mapped_page["text_blocks"]:
                x0, y0, x1, y1 = block["bbox"]
                p0 = (int(round(x0 * scale)), int(round(y0 * scale)))
                p1 = (int(round(x1 * scale)), int(round(y1 * scale)))
                matched = block["primary_region_id"] is not None
                color = (0, 180, 0) if matched else (0, 0, 255)
                cv2.rectangle(overlay, p0, p1, color, 1)
                cv2.circle(overlay, (int((p0[0] + p1[0]) / 2), int((p0[1] + p1[1]) / 2)), 3, color, -1)
            cv2.imwrite(str(overlay_path), overlay)
            mapped_page["mapping_overlay"] = overlay_path.name
        else:
            mapped_page["mapping_overlay"] = None
        pages.append(mapped_page)

    total_regions = sum(p["candidate_region_count"] for p in pages)
    total_mapped = sum(p["mapped_text_block_count"] for p in pages)
    total_unmatched = sum(p["unmatched_text_block_count"] for p in pages)
    result = {
        "source_file": pdf_path.name,
        "page_count": text_data["page_count"],
        "mapping_method": "PDF-point bounding-box intersection and text-centre containment",
        "minimum_text_overlap_ratio": args.min_overlap,
        "total_candidate_regions": total_regions,
        "total_mapped_text_blocks": total_mapped,
        "total_unmatched_text_blocks": total_unmatched,
        "important_note": "Geometric association only. A mapped region is not guaranteed to be a semantic section. Nested regions can share candidate associations; each text block has at most one primary region.",
        "pages": pages,
    }

    json_path = output_dir / f"{pdf_path.stem}_mapped.json"
    excel_path = output_dir / f"{pdf_path.stem}_mapped.xlsx"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    export_excel(result, excel_path)

    print("\nPhase 3 mapping complete.")
    print(f"Pages: {result['page_count']}")
    print(f"Visual candidate regions: {total_regions}")
    print(f"Mapped text blocks: {total_mapped}")
    print(f"Unmatched text blocks: {total_unmatched}")
    print(f"JSON: {json_path}")
    print(f"Excel: {excel_path}")
    print("Review the Unmatched Blocks sheet and overlay images; geometric matches need visual validation.")


if __name__ == "__main__":
    main()
