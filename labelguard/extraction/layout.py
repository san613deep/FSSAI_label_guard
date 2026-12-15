"""Build classified regions from positioned blocks."""

from __future__ import annotations

from labelguard.extraction.classify import classify_lines, partition_artwork_lines
from labelguard.extraction.columns import cluster_columns
from labelguard.extraction.tables import parse_nutrition_rows, split_nutrition
from labelguard.schemas import Block, Region


def layout_regions(
    blocks: list[Block],
    page_width: float,
    *,
    page_number: int,
    source: str,
    confidence: float = 1.0,
) -> tuple[list[Region], list[str]]:
    nutrition_lines, others = split_nutrition(blocks, page_width)
    columns = cluster_columns(others, page_width)
    regions: list[Region] = []
    artwork: list[str] = []
    for index, column in enumerate(columns):
        kept, notes = partition_artwork_lines(column.lines)
        artwork.extend(notes)
        regions.extend(
            classify_lines(
                kept,
                page=page_number,
                panel=f"page {page_number}",
                source=source,
                allow_product_name=page_number == 1 and index == 0,
                confidence=confidence,
            )
        )
    kept_nutrition, nutrition_notes = partition_artwork_lines(nutrition_lines)
    artwork.extend(nutrition_notes)
    if kept_nutrition:
        text = "\n".join(kept_nutrition)
        regions.append(
            Region(
                content_type="nutrition",
                text=text,
                page=page_number,
                panel=f"page {page_number}",
                source=source,
                confidence=confidence,
                nutrition_rows=parse_nutrition_rows(kept_nutrition),
            )
        )
    return regions, artwork
