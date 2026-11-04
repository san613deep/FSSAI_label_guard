"""Retrieve registry provisions by id, document, provision number, or keyword.

Search reads the registry JSON. It does not call a model or rank by similarity.
"""

from __future__ import annotations

import json
from pathlib import Path


class RegistryIndex:
    def __init__(self, provisions: list[dict], evidence: list[dict] | None = None):
        self.provisions = list(provisions)
        self.evidence = list(evidence or [])
        self._by_registry_id = {}
        self._by_provision_id: dict[str, list[dict]] = {}
        for record in self.provisions:
            self._by_registry_id[record["registry_id"]] = record
            original = record.get("original_provision_id")
            if original:
                self._by_provision_id.setdefault(original, []).append(record)

    def get(self, registry_id: str) -> dict | None:
        return self._by_registry_id.get(registry_id)

    def find_by_provision_id(self, provision_id: str) -> list[dict]:
        return list(self._by_provision_id.get(provision_id, []))

    def find_by_document_id(self, document_id: str) -> list[dict]:
        return [record for record in self.provisions if record.get("source_document_id") == document_id]

    def find_by_provision_number(self, provision_number: str, document_id: str | None = None) -> list[dict]:
        if provision_number is None:
            return []
        wanted = str(provision_number)
        return [
            record
            for record in self.provisions
            if record.get("provision_number") is not None
            and str(record["provision_number"]) == wanted
            and (document_id is None or record.get("source_document_id") == document_id)
        ]

    def search(self, keyword: str, document_id: str | None = None) -> list[dict]:
        needle = " ".join((keyword or "").split()).casefold()
        if not needle:
            return []
        hits = []
        for record in self.provisions:
            if document_id and record.get("source_document_id") != document_id:
                continue
            text = " ".join((record.get("text") or "").split()).casefold()
            if needle in text:
                hits.append(record)
        return hits

    def find_evidence(self, *, evidence_type: str | None = None, document_id: str | None = None) -> list[dict]:
        hits = []
        for record in self.evidence:
            if evidence_type and record.get("evidence_type") != evidence_type:
                continue
            if document_id and record.get("source_document_id") != document_id:
                continue
            hits.append(record)
        return hits


def load_index(directory: Path) -> RegistryIndex:
    directory = Path(directory)
    provisions = json.loads((directory / "provision_registry.json").read_text(encoding="utf-8"))["records"]
    evidence = json.loads((directory / "evidence_registry.json").read_text(encoding="utf-8"))["records"]
    return RegistryIndex(provisions, evidence)
