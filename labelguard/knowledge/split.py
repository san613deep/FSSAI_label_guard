"""Split regulation text into citable provisions."""

from __future__ import annotations

import re
from dataclasses import dataclass

PAGE_HEADER = re.compile(r"^\d+\s*\|\s*version\b", re.I)
CHAPTER = re.compile(r"^CHAPTER(?:\s*[-–:]?\s*[IVXLC0-9]+)\b.{0,80}$", re.I)
SCHEDULE = re.compile(r"^SCHEDULE(?:\s*[-–:]?\s*[IVXLC0-9A-Z]+)?\s*$", re.I)
STRONG_HEADING = re.compile(r"^(\d{1,3}[A-Za-z]?)\.\s+([A-Z][^.]{2,90})\.\s*[-–—]")
LOOSE_HEADING = re.compile(r"^(\d{1,3}[A-Za-z]?)\.\s+([A-Z].+)$")
NAMED_HEADING = re.compile(
    r"^(Regulation|Rule|Section)\s+(\d{1,3}[A-Za-z]?)\.?\s+(.+)$",
    re.I,
)
TOC_LINE = re.compile(r"\.{4,}\s*\d+\s*$")


@dataclass
class RawChunk:
    provision_ref: str
    text: str
    page: int
    section_number: int | None


def split_pages(pages: list[tuple[int, str]], *, section_filter: set[int] | None = None) -> list[RawChunk]:
    cleaned = _strip_repeating_headers(pages)
    paragraphs: list[tuple[int, str]] = []
    for page_number, text in cleaned:
        paragraphs.extend((page_number, paragraph) for paragraph in _unwrap(text))

    chunks: list[RawChunk] = []
    chapter = ""
    chapter_pending = False
    current_ref = ""
    current_page = 1
    current_number: int | None = None
    body: list[str] = []

    def flush() -> None:
        text = "\n".join(part for part in body if part).strip()
        body.clear()
        if len(text) < 40 or not current_ref:
            return
        if section_filter is not None and current_number not in section_filter:
            return
        for index, part in enumerate(_window(text), start=1):
            ref = current_ref if index == 1 else f"{current_ref} (part {index})"
            chunks.append(RawChunk(ref, part, current_page, current_number))

    for page_number, paragraph in paragraphs:
        if CHAPTER.match(paragraph) or SCHEDULE.match(paragraph):
            flush()
            chapter = paragraph.strip()
            chapter_pending = True
            current_ref = ""
            continue
        if chapter and paragraph.isupper() and len(paragraph) <= 90 and not paragraph[:1].isdigit():
            chapter = f"{chapter} — {paragraph.strip()}"
            continue
        heading = _heading(paragraph, current_number, chapter_pending)
        if heading is not None:
            flush()
            number, title, _remainder = heading
            prefix = f"{chapter}, " if chapter else ""
            current_ref = f"{prefix}{number}. {title}".strip()
            current_page = page_number
            current_number = _as_int(number)
            chapter_pending = False
            body.append(paragraph)
            continue
        if current_ref:
            body.append(paragraph)
    flush()
    return chunks


def _heading(paragraph: str, last_number: int | None, chapter_pending: bool) -> tuple[str, str, str] | None:
    named = NAMED_HEADING.match(paragraph)
    if named:
        number = named.group(2)
        title, remainder = _title_and_body(named.group(3))
        if _accept(number, last_number, chapter_pending, strong=True):
            return number, title, remainder
    strong = STRONG_HEADING.match(paragraph)
    if strong and _accept(strong.group(1), last_number, chapter_pending, strong=True):
        title, remainder = _title_and_body(paragraph.split(".", 1)[1].strip())
        return strong.group(1), title, remainder
    loose = LOOSE_HEADING.match(paragraph)
    if loose and _accept(loose.group(1), last_number, chapter_pending, strong=False):
        title, remainder = _title_and_body(loose.group(2))
        return loose.group(1), title, remainder
    return None


def _accept(number: str, last_number: int | None, chapter_pending: bool, *, strong: bool) -> bool:
    value = _as_int(number)
    if value is None:
        return False
    if last_number is None:
        return value <= 5 or strong
    if value == last_number + 1:
        return True
    if chapter_pending and value == 1:
        return True
    if strong and value > last_number:
        return True
    return False


def _as_int(number: str) -> int | None:
    match = re.match(r"\d+", number)
    return int(match.group(0)) if match else None


def _title_and_body(rest: str) -> tuple[str, str]:
    rest = rest.strip()
    marked = re.match(r"(.{3,110}?)(?:\.\s*[-–—]+|—)\s*(.*)$", rest)
    if marked:
        return _clean_title(marked.group(1)), marked.group(2).strip()
    sentence = re.match(r"(.{3,90}?)\.\s+(.*)$", rest)
    if sentence:
        return _clean_title(sentence.group(1)), sentence.group(2).strip()
    if len(rest) <= 110:
        return _clean_title(rest), ""
    return _clean_title(rest[:90]), rest


def _clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip(" .:-—–")


def _window(text: str, limit: int = 1500) -> list[str]:
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[.;])\s+", text)
    windows: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) + 1 > limit:
            windows.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
        while len(current) > limit:
            windows.append(current[:limit].strip())
            current = current[limit:].strip()
    if current.strip():
        windows.append(current.strip())
    return [item for item in windows if item] or [text[:limit]]


def _strip_repeating_headers(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    counts: dict[str, int] = {}
    prepared: list[tuple[int, list[str]]] = []
    for page_number, text in pages:
        lines = [_normalise_line(line) for line in text.replace("\x0c", "\n").splitlines()]
        lines = [line for line in lines if line]
        prepared.append((page_number, lines))
        for line in set(lines):
            if len(line) >= 18:
                counts[line] = counts.get(line, 0) + 1
    threshold = max(3, int(len(pages) * 0.3))
    repeated = {line for line, count in counts.items() if count >= threshold}
    cleaned = []
    for page_number, lines in prepared:
        kept = [
            line
            for line in lines
            if line not in repeated
            and not PAGE_HEADER.match(line)
            and not TOC_LINE.search(line)
            and not re.search(r"gazette of india", line, re.I)
        ]
        cleaned.append((page_number, "\n".join(kept)))
    return cleaned


def _normalise_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.replace("\u00a0", " ")).strip()


def _unwrap(text: str) -> list[str]:
    paragraphs: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if buffer:
                paragraphs.append(buffer)
                buffer = ""
            continue
        if re.fullmatch(r"\d{1,4}", line):
            continue
        if not buffer:
            buffer = line
            continue
        if buffer.endswith("-") and line[:1].islower():
            buffer = buffer[:-1] + line
        elif (not re.search(r"[.;:]\s*$", buffer)) and line[:1].islower():
            buffer = f"{buffer} {line}"
        else:
            paragraphs.append(buffer)
            buffer = line
    if buffer:
        paragraphs.append(buffer)
    return paragraphs
