"""Read only dates and numbers the Gazette text states explicitly."""

from __future__ import annotations

import re
from datetime import date


MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
}

DATELINE_RE = re.compile(
    r"New Delhi,\s+the\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,\s+\d{4})",
    re.IGNORECASE,
)
FORCE_DATE_RE = re.compile(
    r"shall come into force(?:\s+on|\s+from)?\s+the\s+"
    r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+\d{4})",
    re.IGNORECASE,
)
FORCE_PUBLICATION_RE = re.compile(
    r"shall come into force (?:on|from) the date of (?:their |its )?publication",
    re.IGNORECASE,
)
GSR_RE = re.compile(r"G\.?\s*S\.?\s*R\.?\s*([0-9]+(?:\s*\([A-Za-z]\))?)", re.IGNORECASE)
FILE_NO_RE = re.compile(
    r"(?:File\s+No\.|F\.?\s*No\.)\s*([A-Z0-9][A-Z0-9./()\-]{5,})",
    re.IGNORECASE,
)


def parse_gazette_identity(text: str) -> dict:
    """Return publication and effective dates only from explicit Gazette phrases.

    A date supplied by the caller from an FSSAI listing column is not an input.
    """
    datelines = _unique(DATELINE_RE.findall(text or ""))
    force_dates = _unique(FORCE_DATE_RE.findall(text or ""))
    comes_into_force_on_publication = FORCE_PUBLICATION_RE.search(text or "") is not None
    unresolved = []

    publication_date = None
    publication_evidence = None
    if len(datelines) == 1:
        publication_date = _iso(datelines[0])
        publication_evidence = f"New Delhi, the {datelines[0]}"
        if publication_date is None:
            unresolved.append("publication_dateline_could_not_be_read")
    elif len(datelines) > 1:
        unresolved.append("multiple_new_delhi_datelines")

    effective_date = None
    effective_evidence = None
    if force_dates and comes_into_force_on_publication:
        unresolved.append("effective_date_has_both_a_stated_date_and_publication")
    elif len(force_dates) == 1:
        effective_date = _iso(force_dates[0])
        effective_evidence = f"shall come into force on the {force_dates[0]}"
        if effective_date is None:
            unresolved.append("effective_date_could_not_be_read")
    elif len(force_dates) > 1:
        unresolved.append("multiple_commencement_dates")
    elif comes_into_force_on_publication and publication_date:
        effective_date = publication_date
        effective_evidence = "shall come into force on the date of publication"
    elif comes_into_force_on_publication:
        unresolved.append("commences_on_publication_but_publication_date_is_not_explicit")

    notification_number, notification_evidence = _notification_number(text or "")
    return {
        "publication_date": publication_date,
        "publication_evidence": publication_evidence,
        "effective_date": effective_date,
        "effective_evidence": effective_evidence,
        "regulation_number": notification_number,
        "regulation_number_evidence": notification_evidence,
        "unresolved": unresolved,
    }


def _notification_number(text: str) -> tuple[str | None, str | None]:
    head = text[:2500]
    gsr = GSR_RE.search(head)
    if gsr:
        value = re.sub(r"\s+", "", gsr.group(1))
        return f"G.S.R. {value}", gsr.group(0)
    file_numbers = FILE_NO_RE.findall(head)
    if len(file_numbers) == 1:
        return file_numbers[0].rstrip(".,;"), f"F. No. {file_numbers[0].rstrip('.,;')}"
    if len(file_numbers) > 1:
        return None, None
    return None, None


def _unique(values: list[str]) -> list[str]:
    seen = []
    for value in values:
        cleaned = re.sub(r"\s+", " ", value).strip().rstrip(",")
        if cleaned not in seen:
            seen.append(cleaned)
    return seen


def _iso(value: str) -> str | None:
    match = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})", value)
    if not match:
        return None
    month = MONTHS.get(match.group(2).lower())
    if month is None:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(1))).isoformat()
    except ValueError:
        return None
