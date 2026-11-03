"""Classify extracted PDF spans without changing their text.

Devanagari that PyMuPDF returns as Latin characters stays in an
encoding-problem stream. It is not rewritten and it is not labelled as Hindi
or English.
"""

from __future__ import annotations

import re
import unicodedata


CUSTOM_ENCODED_FONT = re.compile(r"^TT[0-9A-F]{2}", re.IGNORECASE)
DEVANAGARI_FONT_MARKERS = ("devanagari", "devnagari", "chanakya", "kruti")

SCRIPT_ENGLISH = "english"
SCRIPT_HINDI = "hindi"
SCRIPT_MIXED = "mixed"
SCRIPT_OTHER = "other"
SCRIPT_ENCODING_PROBLEM = "encoding_problem"

WARNING_CONTROL = "control_or_private_use_characters"
WARNING_SYMBOL_FONT = "symbol_font_private_use"
WARNING_FONT_LATIN = "devanagari_font_decoded_as_latin"
WARNING_CUSTOM_FONT = "custom_font_decoded_without_devanagari"
SYMBOL_FONT_NAMES = {"symbol", "wingdings", "wingdings 2", "wingdings 3", "zapfdingbats"}


def _is_devanagari(character: str) -> bool:
    code = ord(character)
    return (
        0x0900 <= code <= 0x097F
        or 0xA8E0 <= code <= 0xA8FF
        or 0x1CD0 <= code <= 0x1CFF
    )


def _is_latin_letter(character: str) -> bool:
    return character.isascii() and character.isalpha()


def _problem_characters(text: str) -> list[str]:
    found = []
    for character in text:
        if character in "\n\t\r":
            continue
        code = ord(character)
        if code < 32 or code == 0xFFFD or unicodedata.category(character) == "Co":
            found.append(character)
    return found


def _is_symbol_font(font: str) -> bool:
    name = (font or "").split(",")[0].strip().lower()
    return name in SYMBOL_FONT_NAMES


def classify_span(text: str, font: str) -> tuple[str, list[str]]:
    """Return a script label and encoding warnings for one unchanged span."""
    has_devanagari = any(_is_devanagari(character) for character in text)
    has_latin = any(_is_latin_letter(character) for character in text)
    warnings: list[str] = []

    problem_characters = _problem_characters(text)
    if problem_characters:
        if _is_symbol_font(font) and all(
            unicodedata.category(character) == "Co" for character in problem_characters
        ):
            warnings.append(WARNING_SYMBOL_FONT)
        else:
            warnings.append(WARNING_CONTROL)

    font_name = font or ""
    font_lower = font_name.lower()
    devanagari_font = any(marker in font_lower for marker in DEVANAGARI_FONT_MARKERS)
    if devanagari_font and has_latin and not has_devanagari:
        warnings.append(WARNING_FONT_LATIN)
    if CUSTOM_ENCODED_FONT.match(font_name) and has_latin and not has_devanagari:
        warnings.append(WARNING_CUSTOM_FONT)

    misdecoded = WARNING_FONT_LATIN in warnings or WARNING_CUSTOM_FONT in warnings
    if misdecoded:
        script = SCRIPT_ENCODING_PROBLEM
    elif has_devanagari and has_latin:
        script = SCRIPT_MIXED
    elif has_devanagari:
        script = SCRIPT_HINDI
    elif has_latin:
        script = SCRIPT_ENGLISH
    else:
        script = SCRIPT_OTHER
    return script, warnings
