"""Group positioned text into columns and lines without mixing panels."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from labelguard.schemas import Block


@dataclass
class Column:
    x0: float
    x1: float
    blocks: list[Block] = field(default_factory=list)

    @property
    def lines(self) -> list[str]:
        return lines_from_blocks(self.blocks)


def lines_from_blocks(blocks: list[Block]) -> list[str]:
    if not blocks:
        return []
    ordered = sorted(blocks, key=lambda block: (block.y0, block.x0))
    grouped: list[dict] = []
    for block in ordered:
        height = max(4.0, block.y1 - block.y0)
        if grouped and abs(block.y0 - grouped[-1]["y"]) <= height * 0.6:
            grouped[-1]["parts"].append(block)
            grouped[-1]["y"] = min(grouped[-1]["y"], block.y0)
        else:
            grouped.append({"y": block.y0, "parts": [block]})
    lines = []
    for group in grouped:
        parts = sorted(group["parts"], key=lambda block: block.x0)
        text = " ".join(part.text.strip() for part in parts if part.text.strip())
        if text:
            lines.append(text)
    return lines


def cluster_columns(blocks: list[Block], page_width: float, gap_ratio: float = 0.08) -> list[Column]:
    """Place blocks into side-by-side columns. Reading each column separately avoids mixing them."""
    gap = max(12.0, page_width * gap_ratio)
    columns: list[Column] = []
    for block in sorted(blocks, key=lambda item: (item.x0, item.y0)):
        if not block.text.strip():
            continue
        best: Column | None = None
        best_overlap = 0.0
        for column in columns:
            overlap = min(block.x1, column.x1) - max(block.x0, column.x0)
            if overlap > best_overlap:
                best = column
                best_overlap = overlap
        if best is not None and best_overlap > 0:
            _add(best, block)
            continue
        nearest: Column | None = None
        nearest_distance: float | None = None
        for column in columns:
            distance = block.x0 - column.x1
            if -gap <= distance <= gap and (nearest_distance is None or abs(distance) < nearest_distance):
                nearest = column
                nearest_distance = abs(distance)
        if nearest is not None:
            _add(nearest, block)
        else:
            columns.append(Column(block.x0, block.x1, [block]))
    columns.sort(key=lambda column: column.x0)
    return columns


def _present_text(text: str) -> str:
    parts = text.split()
    if len(parts) >= 3 and sum(1 for part in parts if len(part) <= 2) / len(parts) >= 0.5:
        text = "".join(parts)
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z]):([A-Za-z])", r"\1: \2", text)
    text = re.sub(r"([A-Za-z])(\d)", r"\1 \2", text)
    text = re.sub(r"(\d)([A-Za-z])", r"\1 \2", text)
    return re.sub(r"\s+", " ", text).strip()


def _add(column: Column, block: Block) -> None:
    column.blocks.append(block)
    column.x0 = min(column.x0, block.x0)
    column.x1 = max(column.x1, block.x1)


def blocks_from_chars(chars: list[dict], page_width: float, page_number: int, source: str = "native") -> list[Block]:
    """Turn character boxes into word blocks, splitting a wide horizontal gap into separate blocks."""
    usable = [char for char in chars if char.get("ch") and not str(char["ch"]).isspace()]
    if not usable:
        return []
    heights = [char["y1"] - char["y0"] for char in usable if char["y1"] > char["y0"]]
    widths = [char["x1"] - char["x0"] for char in usable if char["x1"] > char["x0"]]
    median_h = sorted(heights)[len(heights) // 2] if heights else 8.0
    median_w = sorted(widths)[len(widths) // 2] if widths else 4.0
    median_h = max(median_h, 2.0)
    median_w = max(median_w, 1.5)
    lines: list[dict] = []
    for char in sorted(usable, key=lambda item: (item["y0"], item["x0"])):
        center = (char["y0"] + char["y1"]) / 2
        best = None
        best_distance = None
        for line in lines:
            distance = abs(center - line["y"])
            if distance <= median_h * 0.7 and (best_distance is None or distance < best_distance):
                best = line
                best_distance = distance
        if best is None:
            lines.append({"y": center, "chars": [char]})
        else:
            best["chars"].append(char)
            best["y"] = sum((item["y0"] + item["y1"]) / 2 for item in best["chars"]) / len(best["chars"])
    lines.sort(key=lambda line: line["y"])
    column_gap = min(max(median_w * 2.6, median_h * 1.15, 6.0), max(page_width * 0.08, 6.0))
    word_gap = max(median_w * 0.55, 1.2)
    blocks: list[Block] = []
    for line in lines:
        ordered = sorted(line["chars"], key=lambda item: item["x0"])
        segments: list[list[dict]] = [[ordered[0]]]
        for previous, char in zip(ordered, ordered[1:]):
            if char["x0"] - previous["x1"] > column_gap:
                segments.append([char])
            else:
                segments[-1].append(char)
        for segment in segments:
            words: list[list[dict]] = [[segment[0]]]
            for previous, char in zip(segment, segment[1:]):
                if char["x0"] - previous["x1"] > word_gap:
                    words.append([char])
                else:
                    words[-1].append(char)
            text = _present_text(" ".join("".join(item["ch"] for item in word) for word in words))
            if not text:
                continue
            blocks.append(
                Block(
                    text=text,
                    x0=min(item["x0"] for item in segment),
                    y0=min(item["y0"] for item in segment),
                    x1=max(item["x1"] for item in segment),
                    y1=max(item["y1"] for item in segment),
                    page=page_number,
                    confidence=1.0,
                    source=source,
                )
            )
    return blocks
