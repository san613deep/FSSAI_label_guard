"""Read positioned text from a local PDF and render page images."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

import re

from labelguard.extraction.columns import blocks_from_chars
from labelguard.extraction.ocr import OcrUnavailable, ocr_text
from labelguard.schemas import Block

RENDER_SCALE = 2.0
UNREADABLE = "This file is not a readable PDF. Export the label as a PDF and upload that file again."


class UnreadablePdf(Exception):
    """The file is missing, truncated, or not a PDF any reader can open."""


def open_pdf(path: Path):
    """Open a PDF, or raise UnreadablePdf for any label file that is not a real document."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size < 8:
        raise UnreadablePdf(UNREADABLE)
    with path.open("rb") as handle:
        header = handle.read(5)
    if not header.startswith(b"%PDF"):
        raise UnreadablePdf(UNREADABLE)
    try:
        document = pdfium.PdfDocument(str(path))
        if len(document) < 1:
            document.close()
            raise UnreadablePdf(UNREADABLE)
    except UnreadablePdf:
        raise
    except Exception as exc:
        raise UnreadablePdf(UNREADABLE) from exc
    return document


@dataclass
class PageText:
    number: int
    width: float
    height: float
    blocks: list[Block] = field(default_factory=list)
    image_path: Path | None = None


def inspect_pdf(path: Path, image_dir: Path | None = None) -> list[PageText]:
    document = open_pdf(path)
    pages: list[PageText] = []
    try:
        for index in range(len(document)):
            page = document[index]
            text_page = page.get_textpage()
            bitmap = None
            try:
                width = float(page.get_width())
                height = float(page.get_height())
                chars = _chars(text_page, height)
                image_path = None
                if image_dir is not None:
                    image_dir.mkdir(parents=True, exist_ok=True)
                    bitmap = page.render(scale=RENDER_SCALE)
                    image = bitmap.to_pil()
                    image_path = image_dir / f"page_{index + 1:03d}.jpg"
                    image.convert("RGB").save(image_path, format="JPEG", quality=85)
                pages.append(
                    PageText(
                        number=index + 1,
                        width=width,
                        height=height,
                        blocks=blocks_from_chars(chars, width, index + 1),
                        image_path=image_path,
                    )
                )
            finally:
                text_page.close()
                if bitmap is not None:
                    bitmap.close()
                page.close()
    finally:
        document.close()
    return pages


def read_source_pages(path: Path) -> list[tuple[int, str]]:
    """Read regulation text. A scanned PDF is OCR'd locally and non-English pages are left out."""
    pages = page_plain_text(path)
    if sum(len(text.strip()) for _, text in pages) >= 800:
        return pages
    return _ocr_scanned_pdf(path)


def _ocr_scanned_pdf(path: Path) -> list[tuple[int, str]]:
    document = open_pdf(path)
    pages: list[tuple[int, str]] = []
    try:
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=2.0)
            try:
                text = ocr_text(bitmap.to_pil().convert("RGB"))
            except OcrUnavailable:
                bitmap.close()
                page.close()
                raise
            bitmap.close()
            page.close()
            if _english_enough(text):
                pages.append((index + 1, text))
    finally:
        document.close()
    return pages


def _english_enough(text: str) -> bool:
    words = re.findall(r"[A-Za-z']+", text.lower())
    if len(words) < 40:
        return False
    hints = {"the", "of", "and", "shall", "for", "to", "in", "on", "by", "or", "be", "a"}
    hits = sum(1 for word in words if word in hints)
    return hits / len(words) >= 0.12


def page_plain_text(path: Path) -> list[tuple[int, str]]:
    """Return (page number, text) for regulatory PDFs. No images are rendered."""
    document = open_pdf(path)
    pages: list[tuple[int, str]] = []
    try:
        for index in range(len(document)):
            page = document[index]
            text_page = page.get_textpage()
            try:
                count = text_page.count_chars()
                text = text_page.get_text_range(0, count) if count else ""
                pages.append((index + 1, text or ""))
            finally:
                text_page.close()
                page.close()
    finally:
        document.close()
    return pages


def _chars(text_page, page_height: float) -> list[dict]:
    count = text_page.count_chars()
    chars: list[dict] = []
    for index in range(count):
        try:
            fragment = text_page.get_text_range(index, 1) or ""
        except Exception:
            continue
        if not fragment or fragment.isspace():
            continue
        try:
            left, bottom, right, top = text_page.get_charbox(index)
        except Exception:
            continue
        if right <= left or top <= bottom:
            continue
        chars.append(
            {
                "ch": fragment,
                "x0": float(left),
                "x1": float(right),
                "y0": float(page_height - top),
                "y1": float(page_height - bottom),
            }
        )
    return chars
