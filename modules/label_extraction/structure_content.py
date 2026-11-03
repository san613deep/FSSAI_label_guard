"""Phase 4: turn geometrically mapped PDF text into heuristic structured content.

This module intentionally uses transparent layout heuristics, not an LLM. It
preserves source text and coordinates and labels classifications as heuristic.
"""

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import fitz

if __package__:
    from .refine_content import export_workbook
else:
    from refine_content import export_workbook


BULLET_RE = re.compile(r"^\s*(?:[•●▪◦‣*-]|\(?\d+[.)]|[a-zA-Z][.)])\s+")
KEY_VALUE_RE = re.compile(r"^\s*([^:：]{1,70})\s*[:：]\s*(.+?)\s*$")


def bbox_area(bbox):
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def group_words_into_lines(words, y_tolerance=None):
    """Group word records into visual lines using their vertical centres."""
    if not words:
        return []
    heights = [max(1.0, w["bbox"][3] - w["bbox"][1]) for w in words]
    median_height = statistics.median(heights)
    tolerance = y_tolerance if y_tolerance is not None else max(2.0, median_height * 0.55)

    ordered = sorted(words, key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0]))
    lines = []
    for word in ordered:
        y_center = (word["bbox"][1] + word["bbox"][3]) / 2
        target = None
        best_delta = None
        for line in lines:
            delta = abs(y_center - line["y_center"])
            if delta <= tolerance and (best_delta is None or delta < best_delta):
                target, best_delta = line, delta
        if target is None:
            lines.append({"y_center": y_center, "words": [word]})
        else:
            target["words"].append(word)
            target["y_center"] = sum((w["bbox"][1] + w["bbox"][3]) / 2 for w in target["words"]) / len(target["words"])

    lines.sort(key=lambda line: line["y_center"])
    output = []
    for line_index, line in enumerate(lines, start=1):
        line_words = sorted(line["words"], key=lambda w: w["bbox"][0])
        text = " ".join(w["word"] for w in line_words)
        x0 = min(w["bbox"][0] for w in line_words)
        y0 = min(w["bbox"][1] for w in line_words)
        x1 = max(w["bbox"][2] for w in line_words)
        y1 = max(w["bbox"][3] for w in line_words)
        output.append({
            "line_number": line_index,
            "text": text,
            "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
            "words": line_words,
        })
    return output


def split_line_into_cells(line_words, gap_threshold):
    """Split a visual line into likely cells when horizontal gaps are large."""
    ordered = sorted(line_words, key=lambda w: w["bbox"][0])
    if not ordered:
        return []
    groups = [[ordered[0]]]
    for word in ordered[1:]:
        previous = groups[-1][-1]
        gap = word["bbox"][0] - previous["bbox"][2]
        if gap > gap_threshold:
            groups.append([word])
        else:
            groups[-1].append(word)
    return [
        {
            "text": " ".join(w["word"] for w in group),
            "bbox": [round(min(w["bbox"][0] for w in group), 2),
                     round(min(w["bbox"][1] for w in group), 2),
                     round(max(w["bbox"][2] for w in group), 2),
                     round(max(w["bbox"][3] for w in group), 2)],
        }
        for group in groups
    ]


def detect_table(words):
    """Infer a simple table from repeated row/column alignment in word geometry."""
    if len(words) < 8:
        return None
    heights = [max(1.0, w["bbox"][3] - w["bbox"][1]) for w in words]
    median_height = statistics.median(heights)
    lines = group_words_into_lines(words, max(2.0, median_height * 0.55))
    gaps = []
    for line in lines:
        line_words = sorted(line["words"], key=lambda w: w["bbox"][0])
        for left, right in zip(line_words, line_words[1:]):
            gap = right["bbox"][0] - left["bbox"][2]
            if gap > 0:
                gaps.append(gap)
    gap_threshold = max(12.0, median_height * 2.3)
    row_cells = [split_line_into_cells(line["words"], gap_threshold) for line in lines]
    multi_cell_rows = [cells for cells in row_cells if len(cells) >= 2]
    if len(lines) < 3 or len(multi_cell_rows) < 3:
        return None
    multi_ratio = len(multi_cell_rows) / len(lines)
    if multi_ratio < 0.55:
        return None

    # Approximate columns by clustering cell left edges across rows.
    starts = sorted(cell["bbox"][0] for cells in multi_cell_rows for cell in cells)
    column_centres = []
    cluster_tolerance = max(10.0, median_height * 2.5)
    for x in starts:
        if not column_centres or abs(x - column_centres[-1]) > cluster_tolerance:
            column_centres.append(x)
        else:
            column_centres[-1] = (column_centres[-1] + x) / 2
    # Broad page regions often contain several unrelated columns of prose.
    # A simple table candidate should have a compact, repeated column layout.
    if len(column_centres) < 2 or len(column_centres) > 5:
        return None

    row_columns = []
    column_frequency = Counter()
    for cells in row_cells:
        occupied = set()
        if len(cells) >= 2:
            for cell in cells:
                x = cell["bbox"][0]
                nearest = min(range(len(column_centres)), key=lambda i: abs(column_centres[i] - x))
                if abs(column_centres[nearest] - x) <= cluster_tolerance:
                    occupied.add(nearest)
        row_columns.append(occupied)
        column_frequency.update(occupied)
    common_columns = {index for index, count in column_frequency.items() if count >= 3}
    coherent_rows = sum(len(occupied.intersection(common_columns)) >= 2 for occupied in row_columns)
    if coherent_rows < 3 or coherent_rows / len(lines) < 0.45:
        return None

    rows = []
    for row_index, cells in enumerate(row_cells, start=1):
        rows.append({"row_number": row_index, "cells": cells, "text": " | ".join(c["text"] for c in cells)})
    return {
        "row_count": len(rows),
        "column_count_estimate": len(column_centres),
        "gap_threshold_points": round(gap_threshold, 2),
        "rows": rows,
        "confidence": "heuristic_candidate",
        "note": "Columns are inferred from horizontal whitespace; verify complex or merged cells visually.",
    }


def classify_region(text, words):
    """Classify a region by transparent text/layout heuristics."""
    clean_lines = [line.strip() for line in text.splitlines() if line.strip()]
    table = detect_table(words)
    if table:
        return "table", table
    if not clean_lines:
        return "empty", None
    bullet_count = sum(bool(BULLET_RE.match(line)) for line in clean_lines)
    if bullet_count >= 2 and bullet_count / len(clean_lines) >= 0.35:
        return "list", None
    key_values = [KEY_VALUE_RE.match(line) for line in clean_lines]
    if sum(bool(match) for match in key_values) >= 2:
        return "key_value", None
    if len(clean_lines) <= 2 and len(text) <= 140 and not re.search(r"[.!?]$", text.strip()):
        return "heading_or_short_label", None
    return "paragraph_or_mixed_text", None


def build_page_structure(text_page, mapped_page):
    """Create structured sections, assigning words through their native block IDs."""
    block_by_id = {b["block_id"]: b for b in text_page["text_blocks"]}
    block_id_by_pdf_number = {b["pdf_block_number"]: b["block_id"] for b in text_page["text_blocks"]}
    region_by_id = {r["region_id"]: r for r in mapped_page["regions"]}

    # Map native words to their text block, then to that block's primary region.
    words_by_region = defaultdict(list)
    for word in text_page["words"]:
        block_id = block_id_by_pdf_number.get(word["block_number"])
        if block_id is None:
            continue
        block = next((b for b in mapped_page["text_blocks"] if b["block_id"] == block_id), None)
        if block and block["primary_region_id"]:
            words_by_region[block["primary_region_id"]].append(word)

    sections = []
    unassigned_blocks = []
    for block in mapped_page["text_blocks"]:
        if block["primary_region_id"] is None:
            unassigned_blocks.append({
                "block_id": block["block_id"], "text": block["text"], "bbox": block["bbox"]
            })

    for region in mapped_page["regions"]:
        primary_ids = region["primary_text_block_ids"]
        if not primary_ids:
            continue
        blocks = sorted((block_by_id[i] for i in primary_ids if i in block_by_id),
                        key=lambda b: (b["bbox"][1], b["bbox"][0]))
        section_text = "\n".join(b["text"] for b in blocks).strip()
        region_words = words_by_region.get(region["region_id"], [])
        content_type, table = classify_region(section_text, region_words)
        lines = group_words_into_lines(region_words)
        key_values = []
        list_items = []
        for line in section_text.splitlines():
            line = line.strip()
            match = KEY_VALUE_RE.match(line)
            if match:
                key_values.append({"key": match.group(1).strip(), "value": match.group(2).strip()})
            if BULLET_RE.match(line):
                list_items.append(BULLET_RE.sub("", line, count=1).strip())

        sections.append({
            "section_id": region["region_id"],
            "page_number": text_page["page_number"],
            "content_type": content_type,
            "classification_basis": "layout_and_text_heuristics",
            "bbox_pdf_points": region["bbox_pdf_points"],
            "source_text_block_ids": primary_ids,
            "text": section_text,
            "line_count": len(lines),
            "lines": [{"line_number": line["line_number"], "text": line["text"], "bbox": line["bbox"]} for line in lines],
            "key_values": key_values,
            "list_items": list_items,
            "table": table,
        })

    # Sort sections in approximate reading order. Keep original region IDs.
    sections.sort(key=lambda s: (s["bbox_pdf_points"][1], s["bbox_pdf_points"][0], bbox_area(s["bbox_pdf_points"])))
    return {
        "page_number": text_page["page_number"],
        "section_count": len(sections),
        "unassigned_text_block_count": len(unassigned_blocks),
        "sections": sections,
        "unassigned_text_blocks": unassigned_blocks,
    }


def export_excel(data, path):
    """Write the Phase 5.1 workbook. The name is kept for the existing CLI and app."""
    export_workbook(data, path)


def main():
    parser = argparse.ArgumentParser(description="Convert mapped PDF content into structured JSON and Excel.")
    parser.add_argument("pdf", help="Input PDF path")
    parser.add_argument("--output", default="output", help="Output folder")
    parser.add_argument("--dpi", type=int, default=200, help="Render DPI (72-600)")
    parser.add_argument("--min-overlap", type=float, default=0.15, help="Minimum text overlap ratio (0-1)")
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

    try:
        from .pipeline import LabelExtractionError, extract_label
    except ImportError:
        from pipeline import LabelExtractionError, extract_label

    print(f"Reading PDF: {pdf_path.name}")
    try:
        result = extract_label(
            pdf_path,
            dpi=args.dpi,
            min_overlap=args.min_overlap,
            output_dir=output_dir,
        )
    except LabelExtractionError as error:
        raise SystemExit(str(error))

    json_path = output_dir / f"{pdf_path.stem}_structured.json"
    excel_path = output_dir / f"{pdf_path.stem}_structured.xlsx"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    export_excel(result, excel_path)

    print("\nPhase 5.1 extraction complete.")
    print(f"Pages: {result['page_count']}")
    print(f"Structured sections: {result['total_sections']}")
    print(f"Ingredient declarations: {len(result['ingredients'])}")
    print(f"Nutrition tables: {len(result['nutrition_tables'])}")
    print(f"Other tables: {len(result['other_tables'])}")
    print(f"Review flags: {result['review_flag_count']}")
    print(f"Unassigned text blocks: {result['total_unassigned_text_blocks']}")
    print(f"JSON: {json_path}")
    print(f"Excel: {excel_path}")


if __name__ == "__main__":
    try:
        main()
    except (fitz.FileDataError, ValueError, PermissionError) as error:
        raise SystemExit(f"Could not process the PDF: {error}")
