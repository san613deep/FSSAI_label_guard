"""Read a label with the box reader, Tesseract, and the vision model, then keep one result.

The box reader is the base. Tesseract and vision add a fact only when that fact
is missing. An amount the box reader already captured is left as it is.
"""

from __future__ import annotations

import re
from pathlib import Path

from labelguard.extraction.layout import layout_regions
from labelguard.extraction.ocr import OcrUnavailable, ocr_image
from labelguard.extraction.pdf_inspect import inspect_pdf as render_pages
from labelguard.extraction.pipeline import guess_product_name
from labelguard.extraction.tables import parse_nutrition_rows
from labelguard.extraction.vision import regions_from_vision_payload
from labelguard.llm.ollama import OllamaError, parse_json_object
from labelguard.report.extraction_sheet import _manufacturer_address
from labelguard.schemas import ExtractedLabel, Region

_UNITS = {"kcal", "kj", "g", "mg", "mcg", "µg", "ug", "ml", "iu"}
_HEADER = re.compile(
    r"^(?:per|serving|capsule|tablet|sachet|nutrients?|rda|value|approx(?:imate)?|qty|quantity|information|facts|bdl)$",
    re.I,
)
_MASS = {"g": 1000.0, "mg": 1.0, "mcg": 0.001, "µg": 0.001, "ug": 0.001}


def combine_label(
    pdf_path: Path,
    job_dir: Path,
    on_status,
    client=None,
    vision_model: str | None = None,
    product_name_hint: str = "",
) -> ExtractedLabel:
    """Return one label, with each source supplying only what the others missed."""
    on_status("extract", "Reading the label with the box reader")
    base = _box_label(pdf_path, job_dir)
    document = _saved_reconstruction(job_dir)
    pages = _pages(pdf_path, job_dir)
    extras: list[Region] = []
    warnings: list[str] = []
    words: list = []
    vision_sections: list[dict] = []
    vision_reads: list[dict] = []
    for page in pages:
        if page.image_path is None:
            continue
        on_status("ocr", f"Running Tesseract on page {page.number}")
        try:
            blocks = ocr_image(page.image_path)
            for block in blocks:
                block.page = page.number
            words.extend(blocks)
            regions, _artwork = layout_regions(
                blocks,
                page.width,
                page_number=page.number,
                source="tesseract",
                confidence=0.7,
            )
            extras.extend(region for region in regions if not region.is_artwork)
        except OcrUnavailable as exc:
            warnings.append(str(exc))
        if client is None or not vision_model:
            continue
        on_status("vision", f"Reading the label area on page {page.number}")
        try:
            from labelguard.extraction.vision import vision_page_image

            raw = client.chat(
                vision_model,
                _vision_prompt(product_name_hint),
                images=[vision_page_image(page.image_path, document, page.number, (page.width, page.height))],
                json_mode=True,
                num_predict=2048,
                timeout=300,
            )
            from labelguard.extraction.vision import load_vision_payload

            payload, warning = load_vision_payload(raw, page.number)
            if warning:
                warnings.append(warning)
                on_status("vision", warning)
            from labelguard.extraction.structure import sections_from_vision_payload
            from labelguard.extraction.vision import ground_vision_section

            vision_sections.append(
                ground_vision_section(
                    sections_from_vision_payload(payload),
                    base.consumer_text if base is not None else "",
                )
            )
            reader_text = " ".join((base.consumer_text if base is not None else "").split()).lower()
            for region in regions_from_vision_payload(payload, page.number):
                if region.is_artwork or region.content_type in {"nutrition", "manufacturer", "licence"}:
                    continue
                region.nutrition_rows = []
                quoted = " ".join(region.text.split())
                if not quoted or quoted.lower() not in reader_text:
                    continue
                extras.append(region)
            vision_reads.append(payload)
        except OllamaError as exc:
            warnings.append(f"Page {page.number} was not read by the local vision model: {exc}")
    label = fill_gaps(base, extras)
    if document is not None:
        from labelguard.extraction.reader_adapter import apply_product_name_hint

        apply_product_name_hint(label, document, product_name_hint)
    vision_tables, vision_warnings = _rda_tables(document, pages, client, vision_model, on_status)
    warnings.extend(vision_warnings)
    from labelguard.extraction.field_sources import apply_field_sources

    apply_field_sources(label, document, words, vision_tables)
    from labelguard.extraction.structure import build_structured_summary

    label.structured_summary = build_structured_summary(
        label,
        vision=_merged_vision(vision_sections),
        ocr_regions=[region for region in extras if region.source == "tesseract"],
    )
    label.warnings = _unique(list(label.warnings) + warnings)
    # Hints only. They are not regions, so the compliance checks do not read them.
    label._vision_sections = list(vision_sections)
    label._vision_reads = vision_reads
    label.source_name = label.source_name or pdf_path.name
    if not label.page_count:
        label.page_count = len(pages)
    return label


def fill_gaps(base: ExtractedLabel | None, extras: list[Region]) -> ExtractedLabel:
    """Keep the base label and add facts that only another source captured."""
    label = base or ExtractedLabel()
    regions = list(label.regions)
    present = _nutrient_keys(regions)
    added: dict[str, dict] = {}
    for region in extras:
        if region.is_artwork:
            continue
        for row in _rows_of(region):
            key = _nutrient_key(str(row.get("nutrient") or ""))
            if not key or key in present or not _plausible_row(row):
                continue
            current = added.get(key)
            added[key] = row if current is None else _smaller(current, row)
    if added:
        lines = ["Nutritional information"]
        rows = []
        for row in added.values():
            rows.append(row)
            unit = f" {row['unit']}" if row.get("unit") else ""
            lines.append(f"{row['nutrient']} | {row['amount']}{unit}")
        regions.append(
            Region(
                content_type="nutrition",
                text="\n".join(lines),
                source="gap-fill",
                confidence=0.6,
                nutrition_rows=rows,
            )
        )
    text = "\n".join(region.text for region in regions if region.text)
    if not _usable_name(label.product_name):
        label.product_name = _name_from(extras)
    if not _manufacturer_address(text):
        regions.extend(_regions_of(extras, "manufacturer"))
        text = "\n".join(region.text for region in regions if region.text)
    if not _has_type(regions, "veg_mark"):
        regions.extend(_regions_of(extras, "veg_mark"))
    if not _net_quantity(text):
        regions.extend(_regions_of(extras, "net_quantity"))
    if not re.search(r"(?<!\d)(\d{14})(?!\d)", text):
        regions.extend(_regions_of(extras, "licence"))
    if not re.search(r"%\s*RDA|RDA not established|\*\*", text, re.I):
        regions.extend(_footnote_regions(extras))
    if not _has_type(regions, "ingredients"):
        regions.extend(_regions_of(extras, "ingredients"))
    label.regions = regions
    _promote_reader_spans(label)
    return label


def _box_label(pdf_path: Path, job_dir: Path) -> ExtractedLabel | None:
    from labelguard.reader_pipeline import read_label

    from labelguard.extraction.pdf_inspect import UnreadablePdf

    try:
        return read_label(pdf_path, job_dir)
    except UnreadablePdf:
        if Path(pdf_path).is_file():
            raise
        return None
    except Exception:
        return None


def _pages(pdf_path: Path, job_dir: Path):
    from labelguard.extraction.pdf_inspect import UnreadablePdf

    try:
        return render_pages(pdf_path, job_dir / "pages")
    except UnreadablePdf:
        if Path(pdf_path).is_file():
            raise
        return []
    except Exception:
        return []


def _merged_vision(sections: list[dict]) -> dict:
    from labelguard.extraction.structure import build_structured_summary

    merged = build_structured_summary(ExtractedLabel())
    for item in sections:
        from labelguard.extraction.structure import _fill_gaps

        _fill_gaps(merged, item)
    return merged


def _vision_prompt(hint: str = "") -> str:
    from labelguard.extraction.vision import PROMPT

    cleaned = " ".join((hint or "").split())
    if not cleaned:
        return PROMPT
    return (
        PROMPT
        + f'\nThe product name is "{cleaned}". The face where that name is printed in the largest type is the front. Set that face\'s panel to front.\n'
    )


def _rda_tables(document, pages, client, vision_model, on_status) -> tuple[list[dict], list[str]]:
    """Ask the vision model to read each nutrition table's separate percent columns."""
    if client is None or not vision_model or not document:
        return [], []
    from labelguard.extraction.field_sources import nutrition_table_image, vision_table_prompt

    tables: list[dict] = []
    warnings: list[str] = []
    page_by_number = {page.number: page for page in pages}
    for page in document.get("pages") or []:
        page_number = int(page.get("page_number") or 1)
        rendered = page_by_number.get(page_number)
        if rendered is None or rendered.image_path is None:
            continue
        for table in page.get("tables") or []:
            bbox = table.get("bbox") or []
            if len(bbox) != 4:
                continue
            on_status("vision", f"Reading the nutrition columns on page {page_number}")
            try:
                raw = client.chat(
                    vision_model,
                    vision_table_prompt(),
                    images=[
                        nutrition_table_image(
                            rendered.image_path,
                            [float(value) for value in bbox],
                            (rendered.width, rendered.height),
                        )
                    ],
                    json_mode=True,
                    num_predict=800,
                )
                payload = parse_json_object(raw) or {}
                if payload.get("rows"):
                    tables.append(payload)
            except OllamaError as exc:
                warnings.append(f"Nutrition columns on page {page_number} were not read by the vision model: {exc}")
    return tables, warnings


def _saved_reconstruction(job_dir: Path) -> dict | None:
    import json

    path = Path(job_dir) / "reconstruction.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _promote_reader_spans(label: ExtractedLabel) -> None:
    """If a heading was read but not typed, take that span from the box reader text."""
    text = " ".join(label.consumer_text.split())
    if not text:
        return
    if not _has_type(label.regions, "ingredients"):
        _add_span(
            label,
            "ingredients",
            r"Ingredients?\s*:?\s*(.+?)(?=Duration of Use|Recommended Usage|Not for medicinal|Nutritional Information|Marketed by|Manufactured by|$)",
            text,
        )
    if not _has_type(label.regions, "usage"):
        matches = list(re.finditer(r"Recommended Usage(?: Level)?\s*:\s*[^.]{0,100}", text, re.I))
        usage = next(
            (match for match in matches if re.search(r"\b(?:tablet|capsule|daily|day|twice)\b", match.group(0), re.I)),
            None,
        )
        if usage is None and matches:
            usage = matches[-1]
        if usage is None:
            usage = re.search(r"Duration of (?:Use|Usage)\s*:?\s*.{0,140}", text, re.I)
        if usage:
            _add_span(label, "usage", re.escape(usage.group(0)), text)
    if not _has_type(label.regions, "manufacturer"):
        _add_span(
            label,
            "manufacturer",
            r"((?:Manufactured|Marketed)\s+by\s*:?\s*.{0,260}?)(?=\s+For Complaints|\s+Lic\.|\s+Contact us|$)",
            text,
        )


def _add_span(label: ExtractedLabel, content_type: str, pattern: str, text: str) -> None:
    match = re.search(pattern, text, re.I)
    if not match:
        return
    body = " ".join((match.group(1) if match.lastindex else match.group(0)).split()).strip(" .")
    if len(body) < 3:
        return
    label.regions.append(
        Region(content_type=content_type, text=body, source="pdf_reader", confidence=0.9)
    )


def _rows_of(region: Region) -> list[dict]:
    if region.nutrition_rows:
        return list(region.nutrition_rows)
    if region.content_type != "nutrition":
        return []
    return parse_nutrition_rows(region.text.splitlines())


def _nutrient_keys(regions: list[Region]) -> set[str]:
    keys = set()
    for region in regions:
        for row in region.nutrition_rows:
            key = _nutrient_key(str(row.get("nutrient") or ""))
            if key:
                keys.add(key)
    return keys


def _nutrient_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _plausible_row(row: dict) -> bool:
    name = re.sub(r"\s+", " ", str(row.get("nutrient") or "")).strip(" ^")
    unit = str(row.get("unit") or "").lower().replace("μ", "µ")
    if unit == "µg":
        unit = "ug"
    if not name or _HEADER.fullmatch(name) or not re.search(r"[A-Za-z]", name):
        return False
    if unit not in _UNITS:
        return False
    try:
        float(str(row.get("amount") or ""))
    except ValueError:
        return False
    return True


def _smaller(left: dict, right: dict) -> dict:
    left_value = _comparable(left)
    right_value = _comparable(right)
    if left_value is None or right_value is None or left_value[0] != right_value[0]:
        return left
    return right if right_value[1] < left_value[1] else left


def _comparable(row: dict) -> tuple[str, float] | None:
    try:
        amount = float(str(row.get("amount") or ""))
    except ValueError:
        return None
    unit = str(row.get("unit") or "").lower().replace("μ", "µ")
    if unit in {"kcal", "kj"}:
        return unit, amount
    if unit in _MASS:
        return "mass", amount * _MASS[unit]
    return None


def _usable_name(name: str) -> bool:
    text = " ".join((name or "").split())
    letters = [char for char in text if char.isalpha()]
    if not 3 <= len(letters) <= 60:
        return False
    if re.search(r"\b(nutrients?|nutritional information|nutrition facts|not for medicinal use)\b", text, re.I):
        return False
    return True


def _name_from(regions: list[Region]) -> str:
    for region in regions:
        if region.is_artwork or region.content_type != "product_name":
            continue
        line = region.text.splitlines()[0].strip() if region.text.strip() else ""
        match = re.match(r"^product name\s*[:\-]\s*(.+)$", line, re.I)
        candidate = (match.group(1) if match else line).strip()
        if _usable_name(candidate):
            return candidate
    guessed = guess_product_name([region for region in regions if not region.is_artwork])
    return guessed if _usable_name(guessed) else ""


def _regions_of(regions: list[Region], content_type: str) -> list[Region]:
    return [
        region
        for region in regions
        if not region.is_artwork and region.content_type == content_type and region.text.strip()
    ]


def _footnote_regions(regions: list[Region]) -> list[Region]:
    found = []
    for region in regions:
        if region.is_artwork or not region.text.strip():
            continue
        if re.search(r"%\s*RDA|RDA not established|\*\*", region.text, re.I):
            found.append(region)
            break
    return found


def _has_type(regions: list[Region], content_type: str) -> bool:
    return any(region.content_type == content_type and region.text.strip() for region in regions)


def _net_quantity(text: str) -> str:
    match = re.search(r"net\s+(?:quantity|qty|wt|weight|content)", text, re.I)
    return match.group(0) if match else ""


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for item in items:
        key = re.sub(r"\s+", " ", item).strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(re.sub(r"\s+", " ", item).strip())
    return unique
