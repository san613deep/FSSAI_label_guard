"""Tesseract OCR with word boxes, used when the PDF text layer is thin."""

from __future__ import annotations

from pathlib import Path

import pytesseract
from PIL import Image
from pytesseract import Output

from labelguard.config import tesseract_cmd
from labelguard.schemas import Block

DEFAULT_SCALE = 2.0


class OcrUnavailable(RuntimeError):
    pass


def ocr_text(image) -> str:
    command = tesseract_cmd()
    if command != "tesseract" and not Path(command).exists():
        raise OcrUnavailable(f"Tesseract was not found at {command}.")
    pytesseract.pytesseract.tesseract_cmd = command
    try:
        return pytesseract.image_to_string(image, lang="eng") or ""
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract is not installed or is not on PATH.") from exc


def ocr_image(path: Path, *, scale: float = DEFAULT_SCALE) -> list[Block]:
    command = tesseract_cmd()
    if command != "tesseract" and not Path(command).exists():
        raise OcrUnavailable(f"Tesseract was not found at {command}.")
    pytesseract.pytesseract.tesseract_cmd = command
    try:
        image = Image.open(path)
        data = pytesseract.image_to_data(image, output_type=Output.DICT, lang="eng")
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract is not installed or is not on PATH.") from exc
    blocks: list[Block] = []
    total = len(data.get("text", []))
    for index in range(total):
        text = (data["text"][index] or "").strip()
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError):
            confidence = -1
        if not text or confidence < 0:
            continue
        blocks.append(
            Block(
                text=text,
                x0=float(data["left"][index]) / scale,
                y0=float(data["top"][index]) / scale,
                x1=float(data["left"][index] + data["width"][index]) / scale,
                y1=float(data["top"][index] + data["height"][index]) / scale,
                confidence=confidence / 100 if confidence > 1 else confidence,
                source="tesseract",
            )
        )
    return blocks
