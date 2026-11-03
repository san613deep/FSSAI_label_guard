"""Phase 5.1: word-coordinate tables, full ingredients, and primary/secondary label content.

The earlier structuring pass groups words inside visual boxes and splits cells with a
wide gap. On these labels the nutrition columns sit only a few points apart, so that
gap merges separate values into one Excel cell. Ingredient lines were also joined
with nearby warnings because rotated text shares the same vertical band.

This module works from individual word positions and from PyMuPDF's own reading
lines. It keeps every line: primary label text and secondary artwork notes are
stored separately, and the full transcript is retained.
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from pathlib import Path

import fitz
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


# Words closer than this belong to the same table cell. Nutrition columns on
# these labels are often only ~2 points apart, while a normal space is under 1.3.
CELL_GAP = 1.5
# A wider gap separates side-by-side label panels (product name vs nutrition).
# Nutrient names and the first value column can sit almost 40 points apart.
PANEL_GAP = 72.0
ANCHOR_TOLERANCE = 8.0
HEADER_SNAP = 3.4

VALUE_ATOM_RE = re.compile(r"^(?:\*{1,2}|BDL|Traces|\d+(?:\.\d+)?%?)$", re.IGNORECASE)
# A quantity cell often keeps its unit in the same atom ("203.02 kcal", "0.48 g").
VALUE_START_RE = re.compile(r"^(?:\*{1,2}|BDL|Traces|\d+(?:\.\d+)?%?)\b", re.IGNORECASE)
CAPSULE_COUNT_RE = re.compile(
    r"^(?:\d+\s+)?(?:veg\.?\s*)?(?:capsules?|tablets?|softgels?|gummies|units)\b",
    re.IGNORECASE,
)
UNIT_RE = re.compile(r"^(?:kcal|cal|mg|mcg|g|kg|ml|%)$", re.IGNORECASE)
CELL_VALUE_RE = re.compile(
    r"^(?:\*{1,2}|BDL|Traces|\d+(?:\.\d+)?%?|\d+(?:\.\d+)?\s*(?:kcal|cal|mg|mcg|g|kg|ml|%))$",
    re.IGNORECASE,
)
NUTRIENT_HEADER_RE = re.compile(r"\bnutrients?\b", re.IGNORECASE)
PER_HEADER_RE = re.compile(r"\bper\b", re.IGNORECASE)
TITLE_RE = re.compile(r"nutrition(?:al)?\s+information", re.IGNORECASE)
NOTE_RE = re.compile(
    r"(\brda\b|icmr|adequate intake|below detection|not established|labell?ing|fssai)",
    re.IGNORECASE,
)
INGREDIENT_HEAD_RE = re.compile(
    r"^(?P<head>ingredients?|active ingredients?|composition|each\s+[a-z]+\s+contains)\s*[:;\-–]?\s*(?P<body>.*)$",
    re.IGNORECASE,
)
STOP_RE = re.compile(
    r"^(?:warning|allergen|directions?|instruction|storage|dosage|recommended|"
    r"serving\b|nutrition|manufactured|marketed|keep in|not for|batch\b|mfg\b|"
    r"use by|mrp\b|usp\b|net quantity|health supplement|for adults|this product|"
    r"product is|contains\b|lic\.|disclaimer|duration of|not to exceed|"
    r"suitable for|best before|%\s*\*?rda|\*+\s*%?\s*rda|other information)",
    re.IGNORECASE,
)
PRIMARY_RE = re.compile(
    r"ingredient|nutri|serving|manufactur|marketed by|health supplement|"
    r"net quantity|warning|allergen|dosage|recommended usage|batch no|"
    r"\bmrp\b|capsule|protein|carbohydrate|\benergy\b",
    re.IGNORECASE,
)
SECONDARY_RE = re.compile(
    r"pantone|colou?rs?\s+reference|varnish|substrate|gold\s+foil|\bdie\b|"
    r"uv\s+coating|without uv|\bremarks\b|final\s+approval|final\s+check|"
    r"rev(?:ision)?\s*no|\bartwork\b|category\s+manager|brand\s+manager|"
    r"technical\s+team|\(ceo\)|\bkld\b|communication|gloss\s+uv|"
    r"\bapproval\b",
    re.IGNORECASE,
)
MERGED_VALUE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:kcal|mg|mcg|g|%)|\*\*|BDL).{0,12}(?:\d+(?:\.\d+)?\s*(?:kcal|mg|mcg|g|%)|\*\*|BDL)",
    re.IGNORECASE,
)
INCOMPLETE_END_RE = re.compile(r"(?:,|;|:|/|\(|\band\b|&)\s*$", re.IGNORECASE)


def _median(values, default=4.0):
    return statistics.median(values) if values else default


def _union_bbox(boxes):
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def _x_overlap(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0]))


def _y_overlap(a, b):
    return max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def load_page_items(page):
    """Return reading lines and horizontal words, with vertical text flagged."""
    directions = {}
    lines = []
    line_id = 0
    # Word records number text blocks only. Image blocks in the dict are not counted.
    text_block_index = 0
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line_index, line in enumerate(block.get("lines") or []):
            direction = line.get("dir") or (1, 0)
            vertical = abs(direction[1]) > abs(direction[0])
            directions[(text_block_index, line_index)] = vertical
            raw = "".join(span.get("text", "") for span in line.get("spans") or [])
            text = raw.strip()
            if not text:
                continue
            x0, y0, x1, y1 = line["bbox"]
            lines.append({
                "id": line_id,
                "text": text,
                "bbox": [x0, y0, x1, y1],
                "vertical": vertical,
            })
            line_id += 1
        text_block_index += 1

    words = []
    for word in page.get_text("words"):
        x0, y0, x1, y1, text, block_no, line_no = word[:7]
        if not str(text).strip():
            continue
        vertical = directions.get((block_no, line_no))
        if vertical is None:
            height = y1 - y0
            width = max(x1 - x0, 0.1)
            vertical = height > width * 3
        words.append({
            "text": text,
            "bbox": [x0, y0, x1, y1],
            "vertical": vertical,
        })
    return lines, words


def cluster_rows(words):
    """Group horizontal words into visual rows without drifting into the next row."""
    if not words:
        return []
    heights = [max(0.5, w["bbox"][3] - w["bbox"][1]) for w in words]
    tolerance = max(1.8, _median(heights) * 0.55)
    ordered = sorted(words, key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0]))
    rows = []
    for word in ordered:
        center = (word["bbox"][1] + word["bbox"][3]) / 2
        if rows and abs(center - rows[-1]["anchor_y"]) <= tolerance:
            rows[-1]["words"].append(word)
        else:
            rows.append({"anchor_y": center, "words": [word]})
    for row in rows:
        row["words"].sort(key=lambda w: w["bbox"][0])
        row["bbox"] = _union_bbox([w["bbox"] for w in row["words"]])
        row["yc"] = _median([(w["bbox"][1] + w["bbox"][3]) / 2 for w in row["words"]])
        row["text"] = " ".join(w["text"] for w in row["words"])
    rows.sort(key=lambda row: (row["yc"], row["bbox"][0]))
    return rows


def split_atoms(words, gap=CELL_GAP):
    if not words:
        return []
    ordered = sorted(words, key=lambda w: w["bbox"][0])
    groups = [[ordered[0]]]
    for word in ordered[1:]:
        space = word["bbox"][0] - groups[-1][-1]["bbox"][2]
        if space > gap:
            groups.append([word])
        else:
            groups[-1].append(word)
    atoms = []
    for group in groups:
        atoms.append({
            "text": " ".join(w["text"] for w in group).strip(),
            "bbox": _union_bbox([w["bbox"] for w in group]),
            "words": group,
        })
    return atoms


def _row_max_gap(words):
    ordered = sorted(words, key=lambda w: w["bbox"][0])
    gaps = [b["bbox"][0] - a["bbox"][2] for a, b in zip(ordered, ordered[1:])]
    return max(gaps) if gaps else 0.0


def _is_prose_row(row):
    words = row["words"]
    if len(words) < 5:
        return False
    return _row_max_gap(words) < 3.2


def _short_label_row(row):
    text = row["text"].strip()
    if not text or len(text) > 52 or text.endswith("."):
        return False
    if re.search(r"information|usage|warning|ingredient|guideline|duration|recommended|serving size", text, re.I):
        return False
    atoms = split_atoms(row["words"])
    if any(VALUE_ATOM_RE.match(atom["text"].replace(" ", "")) or VALUE_ATOM_RE.match(atom["text"]) for atom in atoms):
        return False
    return len(row["words"]) <= 6


def _atom_is_value(text):
    token = (text or "").strip().split(" ", 1)[0]
    return bool(VALUE_START_RE.match(token))


def _has_value_atom(row):
    return any(_atom_is_value(atom["text"]) for atom in split_atoms(row["words"]))


def _value_only_row(row):
    atoms = split_atoms(row["words"])
    if not atoms or not any(_atom_is_value(atom["text"]) for atom in atoms):
        return False
    leftmost = atoms[0]["text"].strip().split(" ", 1)[0]
    return bool(VALUE_START_RE.match(leftmost) or UNIT_RE.match(leftmost))


def merge_split_nutrient_rows(rows):
    """Join a nutrient name that sits a point above its values."""
    if not rows:
        return rows
    merged = []
    index = 0
    while index < len(rows):
        current = rows[index]
        if index + 1 < len(rows):
            nxt = rows[index + 1]
            gap = nxt["yc"] - current["yc"]
            same_panel = _x_overlap(current["bbox"], nxt["bbox"]) > 0 or abs(current["bbox"][0] - nxt["bbox"][0]) < 20
            if (
                gap <= 3.6
                and same_panel
                and _short_label_row(current)
                and _value_only_row(nxt)
                and not _is_prose_row(current)
            ):
                words = current["words"] + nxt["words"]
                combined = {
                    "words": sorted(words, key=lambda w: w["bbox"][0]),
                    "anchor_y": current["anchor_y"],
                }
                combined["bbox"] = _union_bbox([w["bbox"] for w in words])
                combined["yc"] = _median([(w["bbox"][1] + w["bbox"][3]) / 2 for w in words])
                combined["text"] = " ".join(w["text"] for w in combined["words"])
                merged.append(combined)
                index += 2
                continue
        merged.append(current)
        index += 1
    return merged


def split_into_panels(rows):
    """Split a full-width row when a large horizontal gap means a different panel."""
    segments = []
    for row in rows:
        words = sorted(row["words"], key=lambda w: w["bbox"][0])
        groups = [[words[0]]]
        for word in words[1:]:
            if word["bbox"][0] - groups[-1][-1]["bbox"][2] > PANEL_GAP:
                groups.append([word])
            else:
                groups[-1].append(word)
        for group in groups:
            segment = {
                "words": group,
                "bbox": _union_bbox([w["bbox"] for w in group]),
                "yc": row["yc"],
                "text": " ".join(w["text"] for w in group),
                "anchor_y": row.get("anchor_y", row["yc"]),
            }
            segments.append(segment)

    panels = []
    for segment in segments:
        placed = None
        for panel in panels:
            overlap = _x_overlap(segment["bbox"], panel["bbox"])
            seg_width = max(1.0, segment["bbox"][2] - segment["bbox"][0])
            near_y = segment["yc"] - panel["bbox"][3] <= 18
            if near_y and (overlap >= 0.15 * seg_width or overlap > 12):
                placed = panel
                break
        if placed is None:
            panels.append({
                "bbox": segment["bbox"][:],
                "rows": [segment],
            })
        else:
            placed["rows"].append(segment)
            placed["bbox"] = _union_bbox([placed["bbox"], segment["bbox"]])
    for panel in panels:
        panel["rows"].sort(key=lambda row: (row["yc"], row["bbox"][0]))
    return panels


def _column_index(x0, anchors):
    chosen = 0
    for index, anchor in enumerate(anchors):
        if anchor <= x0 + HEADER_SNAP:
            chosen = index
        else:
            break
    return chosen


def _assign_words(words, anchors):
    # Words sitting well to the left of the nutrient-name column belong to a
    # neighbouring panel that happens to share the same row.
    left_limit = anchors[0] - 6
    words = [word for word in words if word["bbox"][0] >= left_limit]
    buckets = defaultdict(list)
    previous_column = None
    previous_right = None
    for word in sorted(words, key=lambda w: w["bbox"][0]):
        column = _column_index(word["bbox"][0], anchors)
        if previous_right is not None and word["bbox"][0] - previous_right <= CELL_GAP:
            column = previous_column
        buckets[column].append(word)
        previous_column = column
        previous_right = word["bbox"][2]
    cells = []
    for index in range(len(anchors)):
        group = buckets.get(index, [])
        group.sort(key=lambda w: w["bbox"][0])
        cells.append(" ".join(w["text"] for w in group).strip())
    return cells


def _cell_is_value(text):
    return bool(CELL_VALUE_RE.match((text or "").strip()))


def _starts_new_section(text):
    return bool(INGREDIENT_HEAD_RE.match(text.strip()) or re.match(
        r"^(?:warning|allergen|manufactured|marketed|keep in|not for|serving size|dosage|recommended usage)\b",
        text.strip(),
        re.IGNORECASE,
    ))


def _headerish_text(text):
    return bool(re.search(
        r"nutrients?|per\s*100|per\s*serving|%\s*\*?rda|rda|children|adults|serving",
        text or "",
        re.IGNORECASE,
    ))


def _is_data_cells(cells):
    if not cells or not cells[0].strip():
        return False
    if re.fullmatch(r"nutrients?", cells[0].strip(), re.IGNORECASE):
        return False
    return any(_cell_is_value(cell) for cell in cells[1:])


def _looks_like_header_cells(cells, seen_data):
    if seen_data:
        return False
    if cells and re.fullmatch(r"nutrients?", cells[0].strip(), re.IGNORECASE):
        return True
    if _is_data_cells(cells):
        return False
    joined = " ".join(cells)
    if _headerish_text(joined):
        return True
    # A subheader such as "6 g" / "In Children" sits above the first nutrient row.
    return not any(_cell_is_value(cell) for cell in cells[1:])


def _find_anchors(rows):
    name_edges = []
    value_edges = []
    for row in rows:
        if _is_prose_row(row):
            continue
        atoms = split_atoms(row["words"])
        value_atoms = [atom for atom in atoms if _atom_is_value(atom["text"])]
        if not value_atoms:
            continue
        name_atoms = [
            atom for atom in atoms
            if not _atom_is_value(atom["text"]) and not UNIT_RE.match(atom["text"].strip())
        ]
        if name_atoms:
            name_edges.append(name_atoms[0]["bbox"][0])
        for atom in value_atoms:
            value_edges.append(atom["bbox"][0])

    def cluster(edges):
        if not edges:
            return []
        edges = sorted(edges)
        groups = [[edges[0]]]
        for value in edges[1:]:
            if value - groups[-1][-1] <= ANCHOR_TOLERANCE:
                groups[-1].append(value)
            else:
                groups.append([value])
        anchors = []
        for group in groups:
            if len(group) >= 2:
                anchors.append(min(group))
        return anchors

    name_anchors = cluster(name_edges)
    value_anchors = cluster(value_edges)
    if not value_anchors:
        return []
    # One name column is enough; extra name clusters are usually indents.
    if name_anchors:
        name_anchor = min(name_anchors)
        if name_anchor < value_anchors[0] - 6:
            return [name_anchor] + value_anchors
    return value_anchors


def _share_spanning_headers(grid, header_row_count):
    """Copy a group header such as '%RDA* Per Serving' onto the next percent column."""
    for row_index in range(header_row_count):
        row = grid[row_index]
        for column in range(len(row) - 1):
            cell = row[column].strip()
            if not cell or row[column + 1].strip():
                continue
            if not re.search(r"rda|per\s+serving|per\s+100", cell, re.IGNORECASE):
                continue
            has_pair = any(
                grid[later][column].strip() and grid[later][column + 1].strip()
                for later in range(row_index + 1, header_row_count)
            )
            if has_pair:
                row[column + 1] = cell


def _nutrition_like(title, rows):
    blob = " ".join([title or ""] + [" ".join(row) for row in rows])
    return bool(re.search(r"nutri|energy|protein|carbohydrate|%\s*\*?rda|per\s*100|per\s*serving", blob, re.I))


def _build_table_from_rows(rows, header_index, page_number):
    start = header_index
    while start > 0:
        previous = rows[start - 1]
        if TITLE_RE.search(previous["text"]):
            break
        gap = rows[start]["yc"] - previous["yc"]
        if gap > 8.5 or _is_prose_row(previous):
            break
        if _headerish_text(previous["text"]) or gap <= 6.5:
            start -= 1
            continue
        break

    selected = []
    last_y = None
    for row in rows[start:]:
        if last_y is not None:
            gap = row["yc"] - last_y
            if gap > 11.5:
                break
            if _is_prose_row(row) and not _has_value_atom(row):
                break
        selected.append(row)
        last_y = row["yc"]
    if len(selected) < 3:
        return None

    # Anchors come from the value-bearing rows, not from the prose around them.
    anchors = _find_anchors(selected)
    if len(anchors) < 2:
        return None
    paired = []
    for row in selected:
        cells = _assign_words(row["words"], anchors)
        if any(cell.strip() for cell in cells):
            paired.append((row, cells))
    selected = [row for row, _cells in paired]
    grid = [cells for _row, cells in paired]
    # Drop a trailing prose fragment that landed in the grid as one long name cell.
    while grid and _is_prose_row(selected[len(grid) - 1]) and not _is_data_cells(grid[-1]):
        grid.pop()
        selected.pop()
    if len(grid) < 3:
        return None

    seen_data = False
    header_row_count = 0
    for cells in grid:
        if _looks_like_header_cells(cells, seen_data):
            header_row_count += 1
            continue
        if _is_data_cells(cells):
            seen_data = True
            continue
        if not seen_data:
            header_row_count += 1
        # Rows after the first nutrient stay in the body, including sparse ones.

    if header_row_count >= len(grid):
        header_row_count = 1 if grid else 0
    _share_spanning_headers(grid, header_row_count)
    if not any(_is_data_cells(cells) for cells in grid):
        return None

    title = ""
    if start > 0:
        candidate = rows[start - 1]
        gap = rows[start]["yc"] - candidate["yc"]
        if gap <= 14 and TITLE_RE.search(candidate["text"]):
            title = candidate["text"].strip()

    notes = []
    last_selected_y = selected[-1]["yc"]
    for row in rows:
        if row["yc"] <= last_selected_y + 1:
            continue
        if row["yc"] - last_selected_y > 28:
            break
        text = row["text"].strip()
        if _starts_new_section(text):
            break
        footnote = bool(NOTE_RE.search(text) or re.search(
            r"not to exceed|recommended daily|below detection|adequate intake",
            text,
            re.IGNORECASE,
        ))
        wrapped = bool(notes and not notes[-1].rstrip().endswith(".") and not _has_value_atom(row))
        if footnote or wrapped:
            notes.append(text)
            last_selected_y = row["yc"]
            if len(notes) >= 6:
                break
            continue
        if notes:
            break

    bbox = _union_bbox([row["bbox"] for row in selected])
    kind = "nutrition" if _nutrition_like(title, grid) or NUTRIENT_HEADER_RE.search(selected[0]["text"]) else "other"
    status = "ok"
    review_bits = []
    for cells in grid:
        for cell in cells:
            if re.search(r"per\s*100", cell, re.I) and re.search(r"per\s*serving", cell, re.I):
                status = "needs_review"
                review_bits.append(f"A header cell still contains more than one column label: {cell}")
            if _cell_is_value(cell):
                continue
            if MERGED_VALUE_RE.search(cell) and len(cell) < 80:
                status = "needs_review"
                review_bits.append(f"A cell may still combine separate values: {cell}")
    if kind == "nutrition" and len(anchors) < 3:
        status = "needs_review"
        review_bits.append("The nutrition table has fewer separated columns than a typical per-100 / per-serving layout.")

    return {
        "page_number": page_number,
        "kind": kind,
        "title": title,
        "rows": grid,
        "header_row_count": header_row_count,
        "column_count": len(anchors),
        "notes": notes,
        "bbox": [round(v, 2) for v in bbox],
        "status": status,
        "review_note": " ".join(review_bits),
    }


def extract_tables(words, page_number):
    horizontal = [word for word in words if not word["vertical"]]
    rows = merge_split_nutrient_rows(cluster_rows(horizontal))
    tables = []
    for panel in split_into_panels(rows):
        panel_rows = panel["rows"]
        for index, row in enumerate(panel_rows):
            if not (NUTRIENT_HEADER_RE.search(row["text"]) and PER_HEADER_RE.search(row["text"])):
                continue
            # Skip a header already consumed by a table built from an earlier row.
            if any(table["bbox"][1] - 2 <= row["yc"] <= table["bbox"][3] + 2 for table in tables):
                continue
            table = _build_table_from_rows(panel_rows, index, page_number)
            if table:
                tables.append(table)
    # Prefer the richer grid when two detections cover the same band.
    tables.sort(key=lambda table: (table["bbox"][1], -table["column_count"], -len(table["rows"])))
    kept = []
    for table in tables:
        if any(_y_overlap(table["bbox"], other["bbox"]) > 4 and abs(table["bbox"][0] - other["bbox"][0]) < 40 for other in kept):
            continue
        kept.append(table)
    return kept


def _incomplete_declaration(text):
    body = INGREDIENT_HEAD_RE.sub(lambda m: m.group("body"), text, count=1).strip()
    if len(body.split()) < 2:
        return True, "The ingredients heading was found but the declaration text is very short."
    if INCOMPLETE_END_RE.search(body):
        return True, "The ingredients declaration appears to stop mid-list (it ends with a comma, conjunction, or open punctuation)."
    return False, ""


def _continuation_line(previous_bbox, previous_text, line):
    if line["vertical"]:
        return False
    text = line["text"].strip()
    if not text or STOP_RE.match(text) or CAPSULE_COUNT_RE.match(text):
        return False
    if INGREDIENT_HEAD_RE.match(text) and text.lower() != previous_text.strip().lower():
        return False
    # A finished sentence is the end of the declaration. Later claims and
    # warnings stay in the label text instead of being appended.
    if previous_text.rstrip().endswith("."):
        return False
    x0, y0, x1, y1 = line["bbox"]
    px0, py0, px1, py1 = previous_bbox
    if y0 + 1.5 < py0:
        return False
    vertical_gap = y0 - py1
    line_height = max(3.0, py1 - py0)
    if vertical_gap > max(9.0, line_height * 1.9):
        return False
    same_column = abs(x0 - px0) <= 16 or (x0 >= px0 - 2 and x0 <= px0 + 22)
    close_right = -2 <= (x0 - px1) <= 28
    wrapped_token = (text[:1].islower() or text.startswith("(")) and (same_column or close_right)
    reaches_right = previous_text.rstrip().endswith((",", ";", "&", "(")) and close_right and abs(y0 - py0) < 8
    return bool(same_column or wrapped_token or reaches_right)


def extract_ingredients(lines, page_number):
    declarations = []
    used = set()
    ordered = sorted(lines, key=lambda line: (line["bbox"][1], line["bbox"][0]))
    for index, line in enumerate(ordered):
        if line["id"] in used or line["vertical"]:
            continue
        match = INGREDIENT_HEAD_RE.match(line["text"].strip())
        if not match:
            continue
        parts = [line["text"].strip()]
        bbox = line["bbox"][:]
        used.add(line["id"])
        previous_bbox = line["bbox"]
        previous_text = line["text"]
        cursor = index
        steps = 0
        while steps < 30:
            steps += 1
            followers = []
            for candidate in ordered[cursor + 1:]:
                if candidate["id"] in used:
                    continue
                if candidate["bbox"][1] + 2 < previous_bbox[1]:
                    continue
                if _continuation_line(previous_bbox, previous_text, candidate):
                    followers.append(candidate)
            if not followers:
                break
            followers.sort(key=lambda item: (item["bbox"][1], item["bbox"][0]))
            # Take only the nearest follower so a neighbouring column is not pulled in.
            nxt = followers[0]
            # Reject a follower that starts a long way to the right unless the list clearly breaks there.
            if nxt["bbox"][0] > previous_bbox[2] + 30:
                break
            parts.append(nxt["text"].strip())
            used.add(nxt["id"])
            previous_bbox = nxt["bbox"]
            previous_text = nxt["text"]
            bbox = _union_bbox([bbox, nxt["bbox"]])
            cursor = ordered.index(nxt)

        text = parts[0]
        for part in parts[1:]:
            if text.endswith("-") and part[:1].islower():
                text = text[:-1] + part
            else:
                text = text.rstrip() + " " + part.lstrip()
        incomplete, reason = _incomplete_declaration(text)
        declarations.append({
            "page_number": page_number,
            "heading": match.group("head").strip(),
            "text": text,
            "status": "needs_review" if incomplete else "complete",
            "review_note": reason,
            "bbox": [round(v, 2) for v in bbox],
        })
    return declarations


def _block_scores(text):
    primary_hits = len(PRIMARY_RE.findall(text))
    secondary_hits = len(SECONDARY_RE.findall(text))
    has_ingredients = bool(INGREDIENT_HEAD_RE.search(text))
    has_nutrition = bool(TITLE_RE.search(text) or (NUTRIENT_HEADER_RE.search(text) and PER_HEADER_RE.search(text)))
    return primary_hits, secondary_hits, has_ingredients, has_nutrition


def group_lines(lines):
    remaining = sorted(lines, key=lambda line: (line["bbox"][1], line["bbox"][0]))
    blocks = []
    used = set()
    for line in remaining:
        if line["id"] in used:
            continue
        block = [line]
        used.add(line["id"])
        growing = True
        while growing:
            growing = False
            box = _union_bbox([item["bbox"] for item in block])
            for other in remaining:
                if other["id"] in used:
                    continue
                if _line_joins_block(other, block, box):
                    block.append(other)
                    used.add(other["id"])
                    growing = True
        blocks.append(block)
    return blocks


def _line_joins_block(line, block, box):
    lb = line["bbox"]
    line_height = max(3.0, lb[3] - lb[1])
    if line["vertical"] or any(item["vertical"] for item in block):
        # Rotated lines form their own strip unless they sit on the same x band.
        if line["vertical"] and all(item["vertical"] for item in block):
            return abs(lb[0] - box[0]) < 14 and _y_overlap(lb, box) > 0
        return False
    overlap = _x_overlap(lb, box)
    width = max(1.0, lb[2] - lb[0])
    vertical_gap = lb[1] - box[3]
    if vertical_gap > max(16.0, line_height * 2.4):
        return False
    if lb[3] < box[1] - max(16.0, line_height * 2.4):
        return False
    return overlap >= 0.22 * width or overlap > 18


def classify_blocks(blocks, tables):
    """Label each text block as primary product-label content or secondary artwork."""
    scored = []
    for block in blocks:
        ordered = sorted(block, key=lambda line: (line["bbox"][1], line["bbox"][0]))
        text = "\n".join(line["text"] for line in ordered)
        box = _union_bbox([line["bbox"] for line in ordered])
        primary_hits, secondary_hits, has_ingredients, has_nutrition = _block_scores(text)
        scored.append({
            "lines": ordered,
            "text": text,
            "bbox": box,
            "primary_hits": primary_hits,
            "secondary_hits": secondary_hits,
            "has_ingredients": has_ingredients,
            "has_nutrition": has_nutrition,
            "role": None,
        })

    for block in scored:
        strong_primary = block["has_ingredients"] or block["has_nutrition"] or block["primary_hits"] >= 2
        strong_secondary = block["secondary_hits"] >= 1 and block["primary_hits"] == 0 and not strong_primary
        mixed_secondary = (
            block["secondary_hits"] > block["primary_hits"]
            and not block["has_ingredients"]
            and not block["has_nutrition"]
            and block["primary_hits"] <= 1
        )
        if strong_secondary or mixed_secondary:
            block["role"] = "secondary"
        elif strong_primary:
            block["role"] = "primary"

    primary_boxes = [block["bbox"] for block in scored if block["role"] == "primary"]
    if primary_boxes:
        label_box = _union_bbox(primary_boxes)
        label_bottom = label_box[3]
        for block in scored:
            if block["role"] is not None:
                continue
            box = block["bbox"]
            overlaps_label = _y_overlap(box, [label_box[0], label_box[1] - 8, label_box[2], label_box[3] + 8]) > 2
            beside_label = overlaps_label and box[1] <= label_bottom + 6
            if beside_label and block["secondary_hits"] == 0:
                block["role"] = "primary"
            elif box[1] > label_bottom + 12:
                block["role"] = "secondary"
            elif block["secondary_hits"] > 0:
                block["role"] = "secondary"
            else:
                block["role"] = "primary"
    else:
        for block in scored:
            if block["role"] is None:
                block["role"] = "secondary" if block["secondary_hits"] else "primary"

    # A detected nutrition table anchors its block to the primary label.
    for block in scored:
        if any(_y_overlap(block["bbox"], table["bbox"]) > 2 and _x_overlap(block["bbox"], table["bbox"]) > 8 for table in tables):
            if block["role"] != "secondary" or block["has_nutrition"] or block["has_ingredients"]:
                block["role"] = "primary"
    return scored


def _order_blocks(blocks):
    columns = []
    for block in sorted(blocks, key=lambda item: item["bbox"][0]):
        placed = None
        for column in columns:
            overlap = _x_overlap(block["bbox"], column["bbox"])
            width = max(1.0, block["bbox"][2] - block["bbox"][0])
            if overlap >= 0.2 * width:
                placed = column
                break
        if placed is None:
            columns.append({"bbox": block["bbox"][:], "blocks": [block]})
        else:
            placed["blocks"].append(block)
            placed["bbox"] = _union_bbox([placed["bbox"], block["bbox"]])
    columns.sort(key=lambda column: column["bbox"][0])
    ordered = []
    for column in columns:
        column["blocks"].sort(key=lambda block: block["bbox"][1])
        ordered.extend(column["blocks"])
    return ordered


def _line_inside_table(line, table):
    if line["vertical"]:
        return False
    center_y = (line["bbox"][1] + line["bbox"][3]) / 2
    x0, y0, x1, y1 = table["bbox"]
    if not (y0 - 1 <= center_y <= y1 + 1):
        return False
    overlap = _x_overlap(line["bbox"], table["bbox"])
    width = max(1.0, line["bbox"][2] - line["bbox"][0])
    return overlap >= 0.45 * width


def _format_table(table):
    rendered = []
    if table.get("title"):
        rendered.append(table["title"])
    for row in table["rows"]:
        rendered.append(" | ".join(row))
    return "\n".join(rendered)


def _page_reading_items(blocks, tables):
    items = []
    emitted_tables = set()
    for block in _order_blocks(blocks):
        for line in block["lines"]:
            covering = None
            for index, table in enumerate(tables):
                title = table.get("title") or ""
                if title and line["text"].strip() == title.strip() and line["bbox"][1] >= table["bbox"][1] - 16:
                    covering = index
                    break
                if _line_inside_table(line, table):
                    covering = index
                    break
            if covering is not None:
                if covering not in emitted_tables:
                    table = tables[covering]
                    items.append({
                        "role": block["role"],
                        "content_type": "nutrition_table" if table["kind"] == "nutrition" else "other_table",
                        "text": _format_table(table),
                        "bbox": table["bbox"],
                        "table_index": covering,
                    })
                    emitted_tables.add(covering)
                continue
            items.append({
                "role": block["role"],
                "content_type": "rotated_text" if line["vertical"] else "text",
                "text": line["text"],
                "bbox": [round(v, 2) for v in line["bbox"]],
            })
    # Tables whose lines were not grouped still have to appear.
    for index, table in enumerate(tables):
        if index in emitted_tables:
            continue
        items.append({
            "role": "primary",
            "content_type": "nutrition_table" if table["kind"] == "nutrition" else "other_table",
            "text": _format_table(table),
            "bbox": table["bbox"],
            "table_index": index,
        })
    return items


def _marketing_notes(lines, declarations):
    """Flag composition sentences that are not the formal ingredients declaration."""
    notes = []
    ordered = sorted(
        [line for line in lines if not line["vertical"]],
        key=lambda line: (line["bbox"][1], line["bbox"][0]),
    )
    declared = "\n".join(item["text"] for item in declarations).lower()
    pattern = re.compile(r"\bcontains\b[^.]{0,220}?\bas active ingredients?\b", re.IGNORECASE)
    for index, line in enumerate(ordered):
        if "active ingredient" not in line["text"].lower():
            continue
        window = line["text"]
        for earlier in reversed(ordered[:index]):
            if earlier["bbox"][3] < line["bbox"][1] - 16:
                break
            if abs(earlier["bbox"][0] - line["bbox"][0]) > 28:
                continue
            window = earlier["text"] + " " + window
            if re.search(r"\bcontains\b", earlier["text"], re.IGNORECASE):
                break
        match = pattern.search(window)
        if not match:
            continue
        sentence = " ".join(match.group(0).split())
        if sentence.lower() in declared or sentence in notes:
            continue
        notes.append(sentence)
    return notes


def _missing_ingredient_lines(lines, declarations):
    missing = []
    declared = "\n".join(item["text"] for item in declarations)
    for line in lines:
        if line["vertical"]:
            continue
        if re.match(r"^\s*ingredients?\s*[:;\-–]", line["text"], re.IGNORECASE):
            if line["text"].strip() not in declared:
                missing.append(line["text"].strip())
    return missing


def analyze_page(page, page_number):
    lines, words = load_page_items(page)
    tables = extract_tables(words, page_number)
    ingredients = extract_ingredients(lines, page_number)
    blocks = classify_blocks(group_lines(lines), tables)
    items = _page_reading_items(blocks, tables)

    accounted = set()
    for block in blocks:
        for line in block["lines"]:
            accounted.add(line["id"])
    review = []
    if len(accounted) != len(lines):
        review.append({
            "page_number": page_number,
            "check": "Content coverage",
            "status": "needs_review",
            "detail": f"{len(lines) - len(accounted)} text line(s) were not assigned to primary or secondary content.",
        })
    else:
        review.append({
            "page_number": page_number,
            "check": "Content coverage",
            "status": "ok",
            "detail": f"All {len(lines)} text lines are retained in primary content, secondary content, or both the transcript and a table.",
        })

    for table in tables:
        label = table["title"] or ("Nutrition table" if table["kind"] == "nutrition" else "Table")
        headers = table["rows"][:table["header_row_count"]] or table["rows"][:1]
        header_preview = " || ".join(" | ".join(row) for row in headers)
        detail = (
            f"{label}: {table['column_count']} columns, {len(table['rows'])} rows "
            f"({table['header_row_count']} header row(s)). Headers: {header_preview}"
        )
        if table["review_note"]:
            detail = detail + " " + table["review_note"]
        review.append({
            "page_number": page_number,
            "check": "Nutrition table" if table["kind"] == "nutrition" else "Other table",
            "status": table["status"],
            "detail": detail,
        })

    if any(TITLE_RE.search(line["text"]) for line in lines) and not any(table["kind"] == "nutrition" for table in tables):
        review.append({
            "page_number": page_number,
            "check": "Nutrition table",
            "status": "needs_review",
            "detail": "The page mentions nutritional information, but no separated nutrition table was built.",
        })

    for item in ingredients:
        review.append({
            "page_number": page_number,
            "check": "Ingredients",
            "status": "ok" if item["status"] == "complete" else "needs_review",
            "detail": item["review_note"] or f"Complete declaration captured ({len(item['text'])} characters).",
        })
    for text in _missing_ingredient_lines(lines, ingredients):
        review.append({
            "page_number": page_number,
            "check": "Ingredients",
            "status": "needs_review",
            "detail": "An ingredients heading was not included in the declaration: " + text,
        })
    for sentence in _marketing_notes(lines, ingredients):
        review.append({
            "page_number": page_number,
            "check": "Ingredients",
            "status": "needs_review",
            "detail": (
                "A nearby composition sentence was kept in the label text and was not merged "
                "into the ingredients declaration: " + sentence
            ),
        })

    secondary_count = sum(1 for item in items if item["role"] == "secondary")
    primary_count = sum(1 for item in items if item["role"] == "primary")
    review.append({
        "page_number": page_number,
        "check": "Primary and secondary split",
        "status": "ok",
        "detail": f"{primary_count} primary item(s) and {secondary_count} secondary item(s). Secondary artwork text is retained.",
    })

    transcript = []
    order = 1
    seen_transcript = set()
    for block in _order_blocks(blocks):
        for line in block["lines"]:
            transcript.append({
                "page_number": page_number,
                "reading_order": order,
                "content_type": "rotated_text" if line["vertical"] else "text",
                "text": line["text"],
            })
            seen_transcript.add(line["id"])
            order += 1
    for line in lines:
        if line["id"] not in seen_transcript:
            transcript.append({
                "page_number": page_number,
                "reading_order": order,
                "content_type": "rotated_text" if line["vertical"] else "text",
                "text": line["text"],
            })
            order += 1

    def pack(role):
        packed = []
        order_no = 1
        for item in items:
            if item["role"] != role:
                continue
            packed.append({
                "page_number": page_number,
                "reading_order": order_no,
                "content_type": item["content_type"],
                "text": item["text"],
            })
            order_no += 1
        return packed

    return {
        "primary_label_content": pack("primary"),
        "secondary_content": pack("secondary"),
        "ingredients": ingredients,
        "nutrition_tables": [table for table in tables if table["kind"] == "nutrition"],
        "other_tables": [table for table in tables if table["kind"] != "nutrition"],
        "all_extracted_text": transcript,
        "review": review,
        "line_count": len(lines),
    }


def analyze_pdf(pdf_path):
    """Build the Phase 5.1 content model for every page of a PDF."""
    document = fitz.open(pdf_path)
    try:
        if document.is_encrypted:
            raise ValueError("This PDF is password-protected. Unlock it before processing.")
        combined = _analyze_open_pdf(document)
    finally:
        document.close()
    return combined


def _analyze_open_pdf(document):
    combined = {
        "phase": "5.1",
        "primary_label_content": [],
        "secondary_content": [],
        "ingredients": [],
        "nutrition_tables": [],
        "other_tables": [],
        "all_extracted_text": [],
        "review": [],
    }
    for index, page in enumerate(document):
        page_result = analyze_page(page, index + 1)
        for key in ("primary_label_content", "secondary_content", "ingredients", "nutrition_tables", "other_tables", "all_extracted_text", "review"):
            combined[key].extend(page_result[key])

    if not combined["ingredients"]:
        combined["review"].insert(0, {
            "page_number": "",
            "check": "Ingredients",
            "status": "needs_review",
            "detail": "No ingredients declaration was found. Nothing was silently filled in.",
        })
    if not combined["nutrition_tables"]:
        combined["review"].insert(0, {
            "page_number": "",
            "check": "Nutrition table",
            "status": "needs_review",
            "detail": "No nutrition table was separated into columns.",
        })
    combined["review_flag_count"] = sum(item["status"] == "needs_review" for item in combined["review"])
    return combined


def _style_sheet(ws, header_fill):
    ws.freeze_panes = "A2"
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for column in ws.columns:
        letter = get_column_letter(column[0].column)
        longest = max((len(str(cell.value or "")) for cell in column), default=10)
        ws.column_dimensions[letter].width = min(max(longest + 2, 12), 42)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


def _append_table_grid(ws, tables, header_fill, band_fill):
    max_columns = max((table["column_count"] for table in tables), default=4)
    max_columns = max(max_columns, 4)
    ws.append(["Page", "Table", "Row type"] + [f"Column {i}" for i in range(1, max_columns + 1)])
    for table in tables:
        title = table["title"] or ("Nutrition table" if table["kind"] == "nutrition" else "Table")
        for index, row in enumerate(table["rows"]):
            if index < table["header_row_count"]:
                row_type = "header"
            else:
                row_type = "data"
            values = list(row) + [""] * (max_columns - len(row))
            ws.append([table["page_number"], title if index == 0 else "", row_type, *values])
            excel_row = ws.max_row
            if row_type == "header":
                for cell in ws[excel_row]:
                    cell.font = Font(bold=True)
                    cell.fill = band_fill
        for note in table.get("notes") or []:
            ws.append([table["page_number"], title, "note", note])
        if table.get("review_note"):
            ws.append([table["page_number"], title, "review", table["review_note"]])
        ws.append([""])
    _style_sheet(ws, header_fill)
    ws.column_dimensions["B"].width = 42
    ws.column_dimensions["C"].width = 14
    for index in range(4, 4 + max_columns):
        ws.column_dimensions[get_column_letter(index)].width = 28 if index == 4 else 20


def export_workbook(data, path):
    """Write the Phase 5.1 reading workbook. Every sheet keeps extracted wording."""
    workbook = Workbook()
    header_fill = PatternFill("solid", fgColor="1F4E78")
    band_fill = PatternFill("solid", fgColor="D6E3F0")
    review_fill = PatternFill("solid", fgColor="F4B183")

    primary = workbook.active
    primary.title = "Primary Label Content"
    primary.append(["Page", "Reading order", "Content type", "Extracted content"])
    for item in data.get("primary_label_content") or []:
        primary.append([item["page_number"], item["reading_order"], item["content_type"], item["text"]])

    ingredients = workbook.create_sheet("Ingredients")
    ingredients.append(["Page", "Status", "Review note", "Ingredients declaration"])
    ingredient_rows = data.get("ingredients") or []
    if not ingredient_rows:
        ingredients.append(["", "needs_review", "No ingredients declaration was found.", ""])
    for item in ingredient_rows:
        ingredients.append([item["page_number"], item["status"], item.get("review_note") or "", item["text"]])

    nutrition = workbook.create_sheet("Nutrition Tables")
    _append_table_grid(nutrition, data.get("nutrition_tables") or [], header_fill, band_fill)

    other = workbook.create_sheet("Other Tables")
    _append_table_grid(other, data.get("other_tables") or [], header_fill, band_fill)

    secondary = workbook.create_sheet("Secondary Content")
    secondary.append(["Page", "Reading order", "Content type", "Extracted content"])
    for item in data.get("secondary_content") or []:
        secondary.append([item["page_number"], item["reading_order"], item["content_type"], item["text"]])

    transcript = workbook.create_sheet("All Extracted Text")
    transcript.append(["Page", "Reading order", "Content type", "Extracted text"])
    for item in data.get("all_extracted_text") or []:
        transcript.append([item["page_number"], item["reading_order"], item["content_type"], item["text"]])

    review = workbook.create_sheet("Extraction Review")
    review.append(["Page", "Check", "Status", "Detail"])
    review.append(["", "Source file", "ok", data.get("source_file", "")])
    review.append(["", "Phase", "ok", data.get("phase", "5.1")])
    for item in data.get("review") or []:
        review.append([item.get("page_number", ""), item["check"], item["status"], item["detail"]])

    for ws in (primary, ingredients, secondary, transcript, review):
        _style_sheet(ws, header_fill)
    primary.column_dimensions["D"].width = 100
    secondary.column_dimensions["D"].width = 88
    transcript.column_dimensions["D"].width = 100
    ingredients.column_dimensions["C"].width = 55
    ingredients.column_dimensions["D"].width = 110
    review.column_dimensions["D"].width = 110

    for ws in (primary, secondary, transcript, ingredients):
        text_column = 4
        for row in ws.iter_rows(min_row=2):
            value = row[text_column - 1].value or ""
            row[text_column - 1].alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[row[0].row].height = 48 if len(str(value)) > 180 else 22
    for row in review.iter_rows(min_row=2):
        if row[2].value == "needs_review":
            for cell in row:
                cell.fill = review_fill

    if primary.max_row == 1:
        primary.append(["", "", "", "No primary label text was separated. See All Extracted Text and Extraction Review."])
    if secondary.max_row == 1:
        secondary.append(["", "", "", "No secondary artwork text was separated."])
    if nutrition.max_row == 1:
        nutrition.append(["", "", "review", "No nutrition table was separated. See Extraction Review."])
    if other.max_row == 1:
        other.append(["", "", "", "No other tables were detected."])

    workbook._sheets = [primary, ingredients, nutrition, other, secondary, transcript, review]
    workbook.active = 0
    workbook.save(path)


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Run Phase 5.1 label refinement without visual detection.")
    parser.add_argument("pdf")
    parser.add_argument("--output", default="output")
    args = parser.parse_args()
    pdf_path = Path(args.pdf).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    data = analyze_pdf(pdf_path)
    data["source_file"] = pdf_path.name
    json_path = output_dir / f"{pdf_path.stem}_phase51.json"
    excel_path = output_dir / f"{pdf_path.stem}_phase51.xlsx"
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    export_workbook(data, excel_path)
    print(f"Ingredients: {len(data['ingredients'])}")
    print(f"Nutrition tables: {len(data['nutrition_tables'])}")
    print(f"Other tables: {len(data['other_tables'])}")
    print(f"Review flags: {data['review_flag_count']}")
    for item in data["ingredients"]:
        print("---")
        print(item["status"], item["text"])
    for table in data["nutrition_tables"]:
        print("---", table["title"], table["column_count"], "cols", len(table["rows"]), "rows", table["status"])
        for row in table["rows"][:8]:
            print(" | ".join(row))
    print(json_path)
    print(excel_path)


if __name__ == "__main__":
    main()
