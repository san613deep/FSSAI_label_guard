"""Read a label PDF into classified consumer regions."""

from __future__ import annotations

import re
from pathlib import Path

from labelguard.extraction.layout import layout_regions
from labelguard.extraction.merge import merge_regions, word_count
from labelguard.extraction.ocr import OcrUnavailable, ocr_image
from labelguard.extraction.pdf_inspect import inspect_pdf
from labelguard.extraction.vision import PROMPT, regions_from_vision_payload
from labelguard.llm.ollama import OllamaError
from labelguard.schemas import ExtractedLabel, Region


def extract_label(pdf_path: Path, job_dir: Path, on_status, client=None, vision_model: str | None = None) -> ExtractedLabel:
    on_status("inspect", "Reading the PDF structure")
    pages = inspect_pdf(pdf_path, job_dir / "pages")
    regions: list[Region] = []
    artwork: list[str] = []
    conflicts: list[str] = []
    warnings: list[str] = []
    for page in pages:
        on_status("extract", f"Reading positioned text on page {page.number}")
        native_regions, native_artwork = layout_regions(
            page.blocks, page.width, page_number=page.number, source="native"
        )
        strong = word_count(native_regions) >= 40
        ocr_regions: list[Region] = []
        ocr_artwork: list[str] = []
        if not strong and page.image_path is not None:
            on_status("ocr", f"Running Tesseract on page {page.number}")
            try:
                ocr_blocks = ocr_image(page.image_path)
                for block in ocr_blocks:
                    block.page = page.number
                ocr_regions, ocr_artwork = layout_regions(
                    ocr_blocks,
                    page.width,
                    page_number=page.number,
                    source="tesseract",
                    confidence=0.7,
                )
            except OcrUnavailable as exc:
                warnings.append(str(exc))
        vision_regions: list[Region] = []
        if client is not None and vision_model and page.image_path is not None:
            on_status("vision", f"Reading page {page.number} with the local model")
            try:
                from labelguard.extraction.vision import load_vision_payload, vision_page_image

                document = None
                saved = job_dir / "reconstruction.json"
                if saved.is_file():
                    import json

                    try:
                        document = json.loads(saved.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        document = None
                raw = client.chat(
                    vision_model,
                    PROMPT,
                    images=[vision_page_image(page.image_path, document, page.number, (page.width, page.height))],
                    json_mode=True,
                    num_predict=2048,
                    timeout=300,
                )
                payload, warning = load_vision_payload(raw, page.number)
                if warning:
                    warnings.append(warning)
                vision_regions = [
                    region
                    for region in regions_from_vision_payload(payload, page.number)
                    if not region.is_artwork and region.content_type not in {"nutrition", "manufacturer", "licence"}
                ]
                for region in vision_regions:
                    region.nutrition_rows = []
            except OllamaError as exc:
                warnings.append(f"Page {page.number} was not read by the local vision model: {exc}")
        merged = merge_regions(
            native=native_regions,
            ocr=ocr_regions,
            vision=vision_regions,
            native_artwork=native_artwork,
            ocr_artwork=ocr_artwork,
            native_is_strong=strong,
            page_number=page.number,
        )
        regions.extend(merged.regions)
        artwork.extend(merged.artwork_notes)
        conflicts.extend(merged.conflicts)
        warnings.extend(merged.warnings)
    on_status("classify", "Classifying label regions")
    return ExtractedLabel(
        product_name=guess_product_name(regions),
        page_count=len(pages),
        regions=regions,
        conflicts=_unique(conflicts),
        artwork_notes=_unique(artwork),
        warnings=_unique(warnings),
        source_name=pdf_path.name,
    )


def guess_product_name(regions: list[Region]) -> str:
    for region in regions:
        if region.is_artwork or region.content_type != "product_name":
            continue
        for line in region.text.splitlines():
            match = re.match(r"^product name\s*[:\-]\s*(.+)$", line.strip(), re.I)
            candidate = match.group(1).strip() if match else line.strip()
            if _title_score(candidate) > 0:
                return candidate
    candidates = []
    for region in regions:
        if region.is_artwork:
            continue
        for line in region.text.splitlines():
            score = _title_score(line.strip())
            if score > 0:
                candidates.append((score, line.strip()))
    if not candidates:
        return ""
    candidates.sort(reverse=True)
    return candidates[0][1].strip(" .|•")


def _title_score(line: str) -> int:
    letters = [char for char in line if char.isalpha()]
    if not 4 <= len(letters) <= 40:
        return 0
    if len(letters) / max(len(line), 1) < 0.55:
        return 0
    uppercase = sum(1 for char in letters if char.isupper())
    score = uppercase * 10 + len(letters)
    if uppercase / len(letters) < 0.7:
        score //= 3
    if 4 <= len(letters) <= 18:
        score += 40
    if re.search(r"\b(vitamin|oil|collagen|capsule|tablet)s?\b", line, re.I):
        score += 30
    if re.search(r"\b(supports?|helps?|immunity|healthy|boosts?|clinically)\b", line, re.I):
        score //= 5
    return score


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        key = re.sub(r"\s+", " ", item).strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(re.sub(r"\s+", " ", item).strip())
    return unique
