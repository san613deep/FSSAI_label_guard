"""Read provision-registry evidence for a rule without choosing a provision.

The lookup uses the Module 2.5 index. It does not write registry files, apply
amendments, or decide which wording is operative.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from modules.knowledge_base.provision_registry import default_output_dir
from modules.knowledge_base.retrieval import RegistryIndex, load_index

from .rules import EvidenceRetrievalCriteria


class EvidenceLinkStatus(str, Enum):
    LINKED = "linked"
    PROVISION_NOT_LINKED = "provision_not_linked"
    REFERENCE_NOT_FOUND = "reference_not_found"
    REGISTRY_UNAVAILABLE = "registry_unavailable"
    AMBIGUOUS_PROVISION_LINK = "ambiguous_provision_link"


class RuleEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    evidence_status: EvidenceLinkStatus
    registry_id: str | None = None
    original_provision_id: str | None = None
    source_document_id: str | None = None
    source_document_name: str | None = None
    provision_number: str | None = None
    provision_type: str | None = None
    provision_text: str | None = None
    pdf_page_start: int | None = None
    pdf_page_end: int | None = None
    source_url: str | None = None
    local_source_path: str | None = None
    checksum_sha256: str | None = None
    evidence_type: str | None = None
    legal_verification: str | None = None
    reason: str


def default_registry_path() -> Path:
    return default_output_dir()


def load_registry(registry_path: Path | None = None) -> tuple[RegistryIndex | None, str | None]:
    """Load the existing registry. A missing or unreadable directory returns an error string."""
    path = Path(registry_path) if registry_path is not None else default_registry_path()
    if not path.is_dir():
        return None, "The provision registry directory is missing."
    try:
        return load_index(path), None
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None, "The provision registry could not be read."


def resolve_evidence(rule_id: str, criteria: EvidenceRetrievalCriteria, index: RegistryIndex | None, load_error: str | None = None) -> RuleEvidence:
    if index is None:
        return _empty(
            rule_id,
            EvidenceLinkStatus.REGISTRY_UNAVAILABLE,
            load_error or "The provision registry is unavailable.",
        )
    if criteria.registry_id or criteria.original_provision_id:
        return _resolve_exact(rule_id, criteria, index)
    records = index.find_by_document_id(criteria.document_id)
    if not records:
        return _empty(
            rule_id,
            EvidenceLinkStatus.REFERENCE_NOT_FOUND,
            f"Source document {criteria.document_id!r} has no provisions in the registry.",
        )
    return RuleEvidence(
        rule_id=rule_id,
        evidence_status=EvidenceLinkStatus.PROVISION_NOT_LINKED,
        source_document_id=criteria.document_id,
        source_document_name=_unique(records, "source_document_name"),
        source_url=_unique(records, "source_url"),
        local_source_path=_unique(records, "local_source_path"),
        checksum_sha256=_unique(records, "checksum_sha256"),
        evidence_type=_unique(records, "evidence_type"),
        legal_verification=_unique(records, "legal_verification"),
        reason=(
            f"Source document {criteria.document_id} is in the registry. "
            "No exact provision is linked, so no provision was selected."
        ),
    )


def _resolve_exact(rule_id: str, criteria: EvidenceRetrievalCriteria, index: RegistryIndex) -> RuleEvidence:
    if criteria.registry_id and criteria.original_provision_id:
        by_registry = index.get(criteria.registry_id)
        by_provision = [
            record for record in index.find_by_provision_id(criteria.original_provision_id)
            if record.get("registry_id") == criteria.registry_id
        ]
        if by_registry is None or not by_provision:
            return _empty(
                rule_id,
                EvidenceLinkStatus.REFERENCE_NOT_FOUND,
                "The registry id and original provision id do not identify one registry record.",
            )
        return _from_record(rule_id, criteria, by_registry)
    if criteria.registry_id:
        record = index.get(criteria.registry_id)
        if record is None:
            return _empty(
                rule_id,
                EvidenceLinkStatus.REFERENCE_NOT_FOUND,
                f"Registry id {criteria.registry_id!r} was not found.",
            )
        return _from_record(rule_id, criteria, record)
    matches = index.find_by_provision_id(criteria.original_provision_id or "")
    if len(matches) == 1:
        return _from_record(rule_id, criteria, matches[0])
    if not matches:
        return _empty(
            rule_id,
            EvidenceLinkStatus.REFERENCE_NOT_FOUND,
            f"Original provision id {criteria.original_provision_id!r} was not found.",
        )
    return _empty(
        rule_id,
        EvidenceLinkStatus.AMBIGUOUS_PROVISION_LINK,
        "More than one registry record uses this original provision id. No record was selected.",
    )


def _from_record(rule_id: str, criteria: EvidenceRetrievalCriteria, record: dict) -> RuleEvidence:
    if record.get("source_document_id") != criteria.document_id:
        return _empty(
            rule_id,
            EvidenceLinkStatus.REFERENCE_NOT_FOUND,
            "The provision record belongs to a different source document than the rule reference.",
        )
    return RuleEvidence(
        rule_id=rule_id,
        evidence_status=EvidenceLinkStatus.LINKED,
        registry_id=record.get("registry_id"),
        original_provision_id=record.get("original_provision_id"),
        source_document_id=record.get("source_document_id"),
        source_document_name=record.get("source_document_name"),
        provision_number=_text_or_none(record.get("provision_number")),
        provision_type=record.get("provision_type"),
        provision_text=record.get("text"),
        pdf_page_start=record.get("pdf_page_start"),
        pdf_page_end=record.get("pdf_page_end"),
        source_url=record.get("source_url"),
        local_source_path=record.get("local_source_path"),
        checksum_sha256=record.get("checksum_sha256"),
        evidence_type=record.get("evidence_type"),
        legal_verification=record.get("legal_verification"),
        reason="The linked registry record was found. Its stored legal verification status was copied unchanged.",
    )


def _empty(rule_id: str, status: EvidenceLinkStatus, reason: str) -> RuleEvidence:
    return RuleEvidence(rule_id=rule_id, evidence_status=status, reason=reason)


def _unique(records: list[dict], key: str):
    values = {record.get(key) for record in records if record.get(key) is not None}
    if len(values) == 1:
        return values.pop()
    return None


def _text_or_none(value):
    if value is None:
        return None
    return str(value)
