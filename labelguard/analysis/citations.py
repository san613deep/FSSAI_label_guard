"""Keep only provision ids that were actually retrieved."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CitationFilter:
    ids: list[str]
    rejected: list[str]
    note: str

    @property
    def needs_verification(self) -> bool:
        return bool(self.rejected) or not self.ids


def filter_provision_ids(requested: list[str], allowed: set[str]) -> CitationFilter:
    ids: list[str] = []
    rejected: list[str] = []
    for item in requested:
        token = str(item).strip()
        if not token:
            continue
        if token in allowed and token not in ids:
            ids.append(token)
        elif token not in allowed and token not in rejected:
            rejected.append(token)
    if rejected and ids:
        note = "Verification required: a draft citation was not in the retrieved provisions and was removed."
    elif rejected or (requested and not ids):
        note = "Verification required. The draft cited a provision that was not retrieved."
    else:
        note = ""
    return CitationFilter(ids=ids, rejected=rejected, note=note)
