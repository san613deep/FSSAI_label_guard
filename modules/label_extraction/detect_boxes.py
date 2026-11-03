"""Phase 2: render PDF pages and detect candidate bordered regions with OpenCV.

This is visual candidate detection, not semantic section recognition. It works
best for boxes/tables with visible horizontal and vertical borders.
"""

import argparse
import json
from pathlib import Path

import cv2
import fitz
import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def fit_columns(ws):
    for cells in ws.columns:
        letter = get_column_letter(cells[0].column)
        longest = max((len(str(c.value or "")) for c in cells), default=10)
        ws.column_dimensions[letter].width = min(max(longest + 2, 12), 48)


def detect_page_regions(page, page_number, output_dir, dpi=200, min_area_ratio=0.00015):
    """Render one page, detect line-connected rectangular candidates, save images."""
    scale = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        image = cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    else:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # Adaptive threshold copes better than a single global threshold with uneven scans.
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12
    )

    # Morphological kernels isolate long horizontal and vertical strokes.
    horizontal_length = max(20, width // 35)
    vertical_length = max(20, height // 35)
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (horizontal_length, 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, vertical_length))
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    line_map = cv2.bitwise_or(horizontal, vertical)

    # Join small gaps in border lines before contour detection.
    close_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    line_map = cv2.morphologyEx(line_map, cv2.MORPH_CLOSE, close_kernel, iterations=2)

    contours, hierarchy = cv2.findContours(line_map, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    page_area = width * height
    min_area = page_area * min_area_ratio
    candidates = []

    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = w * h
        if w < 30 or h < 18 or area < min_area:
            continue
        # Ignore a contour that is effectively the entire page frame.
        if w > width * 0.98 and h > height * 0.98:
            continue
        # Require evidence of both orientations; this avoids many isolated rules.
        roi_h = horizontal[y:min(y + h, height), x:min(x + w, width)]
        roi_v = vertical[y:min(y + h, height), x:min(x + w, width)]
        h_pixels = int(cv2.countNonZero(roi_h))
        v_pixels = int(cv2.countNonZero(roi_v))
        if h_pixels < max(12, w * 0.08) or v_pixels < max(12, h * 0.08):
            continue
        candidates.append((x, y, w, h, area, h_pixels, v_pixels))

    # Remove exact/near duplicate rectangles while keeping nested boxes (e.g. table cells).
    candidates.sort(key=lambda item: item[4], reverse=True)
    kept = []
    for candidate in candidates:
        x, y, w, h = candidate[:4]
        duplicate = False
        for other in kept:
            ox, oy, ow, oh = other[:4]
            intersection_w = max(0, min(x + w, ox + ow) - max(x, ox))
            intersection_h = max(0, min(y + h, oy + oh) - max(y, oy))
            intersection = intersection_w * intersection_h
            smaller = min(w * h, ow * oh)
            if smaller and intersection / smaller > 0.96 and abs((w * h) - (ow * oh)) / max(w * h, ow * oh) < 0.04:
                duplicate = True
                break
        if not duplicate:
            kept.append(candidate)

    # Sort in reading order: top-to-bottom, then left-to-right.
    kept.sort(key=lambda item: (item[1], item[0]))
    regions = []
    overlay = image.copy()
    for index, (x, y, w, h, area, h_pixels, v_pixels) in enumerate(kept, start=1):
        # Convert pixel coordinates to PDF points for easy comparison with Phase 1.
        px_to_pt = 72.0 / dpi
        region = {
            "region_id": f"P{page_number:03d}_BOX_{index:03d}",
            "page_number": page_number,
            "bbox_pixels": [int(x), int(y), int(x + w), int(y + h)],
            "bbox_pdf_points": [round(x * px_to_pt, 2), round(y * px_to_pt, 2),
                                round((x + w) * px_to_pt, 2), round((y + h) * px_to_pt, 2)],
            "width_pixels": int(w),
            "height_pixels": int(h),
            "area_pixels": int(area),
            "horizontal_line_pixels": int(h_pixels),
            "vertical_line_pixels": int(v_pixels),
            "detection_type": "bordered_region_candidate",
        }
        regions.append(region)
        cv2.rectangle(overlay, (x, y), (x + w, y + h), (0, 0, 255), 2)
        label_y = max(18, y - 5)
        cv2.putText(overlay, f"{index}", (x + 3, label_y), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (255, 0, 0), 2, cv2.LINE_AA)

    prefix = f"page_{page_number:03d}"
    cv2.imwrite(str(output_dir / f"{prefix}_render.png"), image)
    cv2.imwrite(str(output_dir / f"{prefix}_threshold.png"), binary)
    cv2.imwrite(str(output_dir / f"{prefix}_line_map.png"), line_map)
    cv2.imwrite(str(output_dir / f"{prefix}_detected_boxes.png"), overlay)

    return {
        "page_number": page_number,
        "page_width_pdf_points": round(page.rect.width, 2),
        "page_height_pdf_points": round(page.rect.height, 2),
        "render_width_pixels": width,
        "render_height_pixels": height,
        "dpi": dpi,
        "candidate_region_count": len(regions),
        "regions": regions,
        "images": {
            "render": f"{prefix}_render.png",
            "threshold": f"{prefix}_threshold.png",
            "line_map": f"{prefix}_line_map.png",
            "detected_boxes": f"{prefix}_detected_boxes.png",
        },
    }


def export_excel(data, path):
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Property", "Value"])
    summary.append(["Source file", data["source_file"]])
    summary.append(["Page count", data["page_count"]])
    summary.append(["Detection method", data["method"]])
    summary.append(["Total candidate regions", data["total_candidate_regions"]])
    summary.append(["Important limitation", "Candidates are visual bordered regions, not confirmed semantic sections."])

    ws = wb.create_sheet("Detected Regions")
    ws.append(["Page", "Region ID", "X0 px", "Y0 px", "X1 px", "Y1 px",
               "X0 pt", "Y0 pt", "X1 pt", "Y1 pt", "Width px", "Height px", "Area px"])
    for page in data["pages"]:
        for region in page["regions"]:
            x0, y0, x1, y1 = region["bbox_pixels"]
            px0, py0, px1, py1 = region["bbox_pdf_points"]
            ws.append([page["page_number"], region["region_id"], x0, y0, x1, y1,
                       px0, py0, px1, py1, region["width_pixels"],
                       region["height_pixels"], region["area_pixels"]])

    fill = PatternFill("solid", fgColor="1F4E78")
    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = fill
        fit_columns(sheet)
    wb.save(path)


def main():
    parser = argparse.ArgumentParser(description="Detect candidate bordered regions in PDF pages using OpenCV.")
    parser.add_argument("pdf", help="Path to the PDF file")
    parser.add_argument("--output", default="output", help="Output folder")
    parser.add_argument("--dpi", type=int, default=200, help="PDF render resolution (default: 200)")
    parser.add_argument("--min-area-ratio", type=float, default=0.00015,
                        help="Minimum candidate area as a fraction of page area")
    args = parser.parse_args()

    pdf_path = Path(args.pdf).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        raise SystemExit(f"Please provide an existing PDF file: {pdf_path}")
    if args.dpi < 72 or args.dpi > 600:
        raise SystemExit("DPI must be between 72 and 600.")
    if not 0 < args.min_area_ratio < 1:
        raise SystemExit("--min-area-ratio must be greater than 0 and less than 1.")
    output_dir.mkdir(parents=True, exist_ok=True)

    document = fitz.open(pdf_path)
    if document.is_encrypted:
        raise SystemExit("This PDF is password-protected. Unlock it before processing.")

    pages = [detect_page_regions(page, i + 1, output_dir, args.dpi, args.min_area_ratio)
             for i, page in enumerate(document)]
    document.close()

    total = sum(page["candidate_region_count"] for page in pages)
    result = {
        "source_file": pdf_path.name,
        "page_count": len(pages),
        "method": "PyMuPDF rendering + OpenCV adaptive threshold + morphological line detection + contours",
        "total_candidate_regions": total,
        "important_note": "Detected regions are visual candidates. OpenCV does not determine their meaning or guarantee every content section has a border.",
        "pages": pages,
    }
    json_path = output_dir / f"{pdf_path.stem}_boxes.json"
    excel_path = output_dir / f"{pdf_path.stem}_boxes.xlsx"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    export_excel(result, excel_path)

    print("\nPhase 2 visual detection complete.")
    print(f"Pages processed: {len(pages)}")
    for page in pages:
        print(f"Page {page['page_number']}: {page['candidate_region_count']} candidate regions")
        print(f"  Preview: {output_dir / page['images']['detected_boxes']}")
    print(f"Total candidate regions: {total}")
    print(f"JSON: {json_path}")
    print(f"Excel: {excel_path}")
    print("Note: review the overlay images; these are candidates, not semantic sections.")


if __name__ == "__main__":
    main()
