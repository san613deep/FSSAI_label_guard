"""Compare amendment notifications with parent and compendium wording.

The Gazette instruction is copied. This module does not decide which wording
is in force.
"""

from __future__ import annotations

import re


LEGAL_VERIFICATION = "not_verified"
NOT_DECIDED = "not_decided"

OPERATION_PATTERNS = (
    ("replaced", re.compile(r"shall be substituted", re.IGNORECASE)),
    ("inserted", re.compile(r"shall be inserted", re.IGNORECASE)),
    ("deleted", re.compile(r"shall be omitted", re.IGNORECASE)),
    ("added", re.compile(r"shall be added", re.IGNORECASE)),
)
ORIGINAL_QUOTE_RE = re.compile(
    r"for the [^.\n]{0,80}?[\"“]([^\"”]{3,400})[\"”]",
    re.IGNORECASE,
)
NAMELY_RE = re.compile(
    r"namely\s*[:\-–—]?\s*(?:[\"“]([^\"”]{3,800})[\"”]|(.{3,800}))",
    re.IGNORECASE,
)


def reconcile_amendment_text(pages: list[dict]) -> dict:
    """Classify Gazette instructions on each PDF page.

    ``pages`` items need ``pdf_page_number`` and ``text``.
    """
    changes = []
    unresolved = []
    for page in pages:
        number = page["pdf_page_number"]
        for paragraph in _paragraphs(page.get("text") or ""):
            kinds = [name for name, pattern in OPERATION_PATTERNS if pattern.search(paragraph)]
            if not kinds:
                continue
            original = _usable_text(_first_group(ORIGINAL_QUOTE_RE, paragraph))
            amendment = _usable_text(_first_group(NAMELY_RE, paragraph))
            if len(kinds) != 1 or (
                kinds[0] in {"replaced", "inserted", "added"} and not amendment and not original
            ):
                unresolved.append({
                    "pdf_page_number": number,
                    "detected_operations": kinds,
                    "gazette_excerpt": _excerpt(paragraph),
                    "legal_verification": LEGAL_VERIFICATION,
                    "applicability": NOT_DECIDED,
                    "supersession": NOT_DECIDED,
                    "reason": "amendment instruction is ambiguous",
                })
                continue
            changes.append({
                "change_type": kinds[0],
                "pdf_page_number": number,
                "original_wording": original,
                "amendment_wording": amendment if amendment else _excerpt(paragraph),
                "gazette_excerpt": _excerpt(paragraph),
                "legal_verification": LEGAL_VERIFICATION,
                "applicability": NOT_DECIDED,
                "supersession": NOT_DECIDED,
            })
    return {
        "legal_verification": LEGAL_VERIFICATION,
        "applicability": NOT_DECIDED,
        "supersession": NOT_DECIDED,
        "changes": changes,
        "unresolved_conflicts": unresolved,
        "counts": _counts(changes, unresolved),
    }


def locate_wording(pages: list[dict], wording: str | None) -> list[int]:
    """Return 1-based PDF pages that contain the quoted wording."""
    if not wording:
        return []
    needle = " ".join(wording.split()).lower()
    if len(needle) < 12:
        return []
    found = []
    for page in pages:
        text = " ".join((page.get("text") or "").split()).lower()
        if needle in text:
            found.append(page["pdf_page_number"])
    return found


def _paragraphs(text: str) -> list[str]:
    paragraphs = []
    for chunk in re.split(r"\n\s*\n", text):
        compact = " ".join(chunk.split())
        if len(compact) >= 20:
            paragraphs.append(compact)
    if paragraphs:
        return paragraphs
    compact = " ".join(text.split())
    return [compact] if len(compact) >= 20 else []


def _first_group(pattern: re.Pattern, text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    for group in match.groups():
        if group:
            cleaned = " ".join(group.split()).strip(" ;,")
            if cleaned:
                return cleaned
    return None


def _usable_text(text: str | None) -> str | None:
    if not text:
        return None
    if sum(character.isalnum() for character in text) < 3:
        return None
    return text


def _excerpt(text: str) -> str:
    compact = " ".join(text.split())
    return compact[:500]


def _counts(changes: list[dict], unresolved: list[dict]) -> dict:
    counts = {"inserted": 0, "replaced": 0, "deleted": 0, "added": 0, "unresolved": len(unresolved)}
    for change in changes:
        counts[change["change_type"]] = counts.get(change["change_type"], 0) + 1
    return counts
