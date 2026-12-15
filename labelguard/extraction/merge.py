"""Choose which extracted text is reliable enough to review."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from labelguard.schemas import Region


@dataclass
class MergeResult:
    regions: list[Region] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    artwork_notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def word_count(regions: list[Region]) -> int:
    return sum(len(region.text.split()) for region in regions if not region.is_artwork)


def merge_regions(
    *,
    native: list[Region],
    ocr: list[Region],
    vision: list[Region],
    native_artwork: list[str],
    ocr_artwork: list[str],
    native_is_strong: bool,
    page_number: int,
) -> MergeResult:
    result = MergeResult()
    result.artwork_notes.extend(_unique(native_artwork + ocr_artwork))
    for region in vision:
        if region.is_artwork and region.text.strip():
            result.artwork_notes.append(region.text.strip())
    result.artwork_notes = _unique(result.artwork_notes)

    if native_is_strong:
        result.regions = [region for region in native if not region.is_artwork]
        return result

    if ocr:
        result.regions = [region for region in ocr if not region.is_artwork]
        result.conflicts.extend(_conflicts(native, ocr, page_number))
        return result

    vision_consumer = [region for region in vision if not region.is_artwork and region.text.strip()]
    if vision_consumer:
        for region in vision_consumer:
            region.confidence = min(region.confidence, 0.45)
        result.regions = vision_consumer
        result.warnings.append(
            f"Page {page_number} had little selectable text. The text used here came from the local vision model and should be checked against the artwork."
        )
        return result

    result.regions = [region for region in native if not region.is_artwork]
    if not result.regions:
        result.warnings.append(f"Page {page_number} produced no readable consumer text.")
    return result


def _conflicts(native: list[Region], ocr: list[Region], page_number: int) -> list[str]:
    messages = []
    ocr_by_type: dict[str, list[Region]] = {}
    for region in ocr:
        if region.is_artwork or region.content_type in {"general", "product_name"}:
            continue
        ocr_by_type.setdefault(region.content_type, []).append(region)
    for region in native:
        if region.is_artwork or region.content_type not in ocr_by_type:
            continue
        other = ocr_by_type[region.content_type][0]
        if len(region.text) < 40 or len(other.text) < 40:
            continue
        if _jaccard(region.text, other.text) < 0.35:
            messages.append(
                f"Page {page_number}: the selectable text and Tesseract disagree for {region.content_type.replace('_', ' ')}."
            )
    return messages[:5]


def _jaccard(left: str, right: str) -> float:
    a = set(re.findall(r"[a-z0-9]+", left.lower()))
    b = set(re.findall(r"[a-z0-9]+", right.lower()))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        key = re.sub(r"\s+", " ", item).strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(re.sub(r"\s+", " ", item).strip())
    return unique
