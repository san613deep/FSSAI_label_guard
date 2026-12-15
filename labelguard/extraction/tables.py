"""Keep nutrition-table rows together while leaving other panels in their own columns."""

from __future__ import annotations

import re

from labelguard.schemas import Block

NUTRITION_HEADING = re.compile(
    r"\b(nutritional information|nutrition information|nutrition facts|nutrients?)\b",
    re.I,
)
SECTION_HEADING = re.compile(
    r"^(ingredients?|manufactured by|manufactured for|marketed by|packed by|imported by|"
    r"m\.?\s*r\.?\s*p\.?|maximum retail price|net (?:qty|quantity|wt|weight)|"
    r"recommended usage|directions for use|warning|caution|allergen|batch|lot no|"
    r"consumer care|customer care|storage|best before)\b",
    re.I,
)
UNIT = r"(?:kcal|kj|mcg|µg|ug|mg|g|ml|iu|%)"


def split_nutrition(blocks: list[Block], page_width: float) -> tuple[list[str], list[Block]]:
    """Return nutrition row strings and the blocks that sit outside the table."""
    heading = _heading_block(blocks)
    if heading is None:
        return [], list(blocks)
    next_y = _next_section_y(blocks, heading)
    table_blocks = _table_blocks(blocks, heading, next_y, page_width)
    table_ids = {id(block) for block in table_blocks}
    others = [block for block in blocks if id(block) not in table_ids]
    return _rows(table_blocks), others


CONTINUATION = re.compile(
    r"^(?:resin|rhizome|fruit|leaf|root|bark|seed|flower|gum|oil|powder|extract|standardized)\b",
    re.I,
)


def is_name_continuation(name: str) -> bool:
    """A wrapped second line of a botanical or ingredient name, not a new nutrient."""
    stripped = name.strip(" ^:-")
    if not stripped:
        return False
    if stripped[:1].islower():
        return True
    return bool(CONTINUATION.match(stripped))


def parse_nutrition_rows(lines: list[str]) -> list[dict]:
    rows = []
    pending_name = ""
    for raw in lines:
        line = re.sub(r"\s+", " ", raw).strip(" |-")
        if not line:
            continue
        if NUTRITION_HEADING.search(line) and not re.search(r"\d", line):
            continue
        parts = [part.strip() for part in re.split(r"\s{2,}|\|", raw) if part.strip()]
        if len(parts) >= 2:
            name = parts[0]
            rest = " ".join(parts[1:])
        else:
            match = re.match(r"^([A-Za-z][A-Za-z0-9 \-\(\)\/,&%^]{1,70}?)\s+(\d.*)$", line)
            if not match:
                if not re.search(r"\d", line) and not NUTRITION_HEADING.search(line):
                    pending_name = f"{pending_name} {line}".strip()
                continue
            name, rest = match.group(1).strip(" ^"), match.group(2).strip()
        name = re.sub(r"\s+", " ", name).strip(" ^:-")
        if len(name) < 2 or not re.search(r"[A-Za-z]", name):
            continue
        if NUTRITION_HEADING.fullmatch(name):
            continue
        numbers = list(re.finditer(rf"(\d+(?:\.\d+)?)(?:\s*({UNIT}))?", rest, re.I))
        numbers = [item for item in numbers if item.group(1)]
        if not numbers:
            if not NUTRITION_HEADING.search(name):
                pending_name = f"{pending_name} {name}".strip()
            continue
        if pending_name and is_name_continuation(name):
            name = f"{pending_name} {name}".strip()
        pending_name = ""
        if len(name) > 70:
            continue
        if " " not in name and len(name) > 22:
            continue
        amount = numbers[0].group(1)
        unit = (numbers[0].group(2) or "").lower()
        rda_match = re.search(r"(\d+(?:\.\d+)?)\s*%", rest)
        rda = rda_match.group(1) if rda_match else ""
        if not rda and len(numbers) >= 2 and (numbers[1].group(2) or "").lower() in {"", "%"}:
            rda = numbers[1].group(1)
        if rda and amount == rda and unit in {"", "%"}:
            unit = "%"
        rows.append({"nutrient": name, "amount": amount, "unit": unit, "rda": rda})
    return rows


def _heading_block(blocks: list[Block]) -> Block | None:
    candidates = [block for block in blocks if NUTRITION_HEADING.search(block.text)]
    if not candidates:
        return None
    return sorted(candidates, key=lambda block: (block.y0, block.x0))[0]


def _next_section_y(blocks: list[Block], heading: Block) -> float:
    below = [
        block.y0
        for block in blocks
        if block.y0 > heading.y1 + 1
        and SECTION_HEADING.search(block.text.strip())
        and block.x0 <= heading.x1 + 30
        and block.x1 >= heading.x0 - 12
    ]
    if below:
        return min(below)
    return max((block.y1 for block in blocks), default=heading.y1) + 1


def _table_blocks(blocks: list[Block], heading: Block, next_y: float, page_width: float) -> list[Block]:
    pool = [
        block
        for block in blocks
        if heading.y0 - 1 <= block.y0 < next_y and not SECTION_HEADING.search(block.text.strip())
    ]
    right_limit = heading.x0 + max(200.0, page_width * 0.28)
    included = [
        block
        for block in pool
        if _table_cell(block) and block.x1 >= heading.x0 - 8 and block.x0 <= right_limit
    ]
    changed = True
    while changed:
        changed = False
        edge = max((block.x1 for block in included), default=heading.x1)
        for block in pool:
            if block in included or not _table_cell(block):
                continue
            same_row = any(abs(block.y0 - kept.y0) <= 8 for kept in included)
            if same_row and 0 <= block.x0 - edge <= 40:
                included.append(block)
                changed = True
    if heading not in included:
        included.append(heading)
    return included


def _table_cell(block: Block) -> bool:
    words = block.text.split()
    if len(words) >= 5:
        return False
    letters = sum(character.isalpha() for character in block.text)
    if letters > 24 and " " not in block.text.strip():
        return False
    return True


def _rows(blocks: list[Block]) -> list[str]:
    if not blocks:
        return []
    ordered = sorted(blocks, key=lambda block: (block.y0, block.x0))
    grouped: list[dict] = []
    for block in ordered:
        height = max(4.0, block.y1 - block.y0)
        if grouped and abs(block.y0 - grouped[-1]["y"]) <= height * 0.65:
            grouped[-1]["parts"].append(block)
        else:
            grouped.append({"y": block.y0, "parts": [block]})
    lines = []
    for group in grouped:
        parts = sorted(group["parts"], key=lambda block: block.x0)
        text = " | ".join(part.text.strip() for part in parts if part.text.strip())
        if text:
            lines.append(text)
    return lines
