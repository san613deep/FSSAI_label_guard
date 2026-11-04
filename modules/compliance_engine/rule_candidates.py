"""Read-only discovery of provisions that may later be curated.

Classification uses stored registry fields and an explicit context file.
It does not decide that a provision is enforceable and it does not write
the evidence registry, reviewer decisions, or rule packets.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import project_root


class CandidateStatus(str, Enum):
    CANDIDATE_FOR_REVIEW = "candidate_for_review"
    REQUIRES_ADDITIONAL_FACTS = "requires_additional_facts"
    REQUIRES_RELATED_PROVISIONS = "requires_related_provisions"
    HUMAN_REVIEW_ONLY = "human_review_only"
    NOT_SUITABLE_FOR_AUTOMATION = "not_suitable_for_automation"


class CandidateContextEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_id: str
    candidate_status: CandidateStatus
    required_facts: list[str] = Field(default_factory=list)
    related_provisions: list[str] = Field(default_factory=list)
    reason: str


class RuleCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    registry_id: str
    original_provision_id: str | None = None
    source_document_id: str | None = None
    provision_number: str | None = None
    provision_text: str | None = None
    legal_verification: str | None = None
    evidence_availability: str
    related_provisions: list[str] = Field(default_factory=list)
    required_facts: list[str] = Field(default_factory=list)
    candidate_status: CandidateStatus
    reason: str
    enforceable: bool = False
    finding_permitted: bool = False

    @model_validator(mode="after")
    def never_enforceable(self):
        self.enforceable = False
        self.finding_permitted = False
        return self


def default_curated_rule_packet_path() -> Path:
    return project_root() / "data" / "curated_rule_packets"


def load_candidate_context(path: Path | None = None) -> dict[str, CandidateContextEntry]:
    source = path or (default_curated_rule_packet_path() / "candidate_context.json")
    if not source.is_file():
        return {}
    payload = json.loads(source.read_text(encoding="utf-8"))
    entries = [CandidateContextEntry.model_validate(item) for item in payload.get("entries") or []]
    return {entry.registry_id: entry for entry in entries}


def discover_rule_candidates(
    records: list[dict],
    candidate_context: dict[str, CandidateContextEntry] | None = None,
) -> list[RuleCandidate]:
    """Classify provision records. The registry is not opened or written here."""
    context = candidate_context if candidate_context is not None else load_candidate_context()
    candidates = []
    for record in records:
        registry_id = record.get("registry_id")
        if not registry_id:
            continue
        candidates.append(_classify(record, context.get(registry_id)))
    return sorted(candidates, key=lambda item: item.registry_id)


def _classify(record: dict, overlay: CandidateContextEntry | None) -> RuleCandidate:
    text = record.get("text")
    empty = text is None or not str(text).strip()
    if empty:
        status = CandidateStatus.NOT_SUITABLE_FOR_AUTOMATION
        reason = "The provision text is empty. This candidate is not suitable for automation and is not enforceable."
        facts: list[str] = []
        related: list[str] = []
    elif overlay is not None:
        status = overlay.candidate_status
        reason = overlay.reason
        facts = list(overlay.required_facts)
        related = list(overlay.related_provisions)
    elif record.get("is_reference_evidence") or record.get("evidence_type") == "compendium_reference":
        status = CandidateStatus.HUMAN_REVIEW_ONLY
        reason = "Compendium reference evidence is not original gazette evidence. This candidate is not enforceable."
        facts = []
        related = []
    elif record.get("conflicts") or record.get("related_amendments") or record.get("unresolved_status"):
        status = CandidateStatus.REQUIRES_RELATED_PROVISIONS
        reason = "The record has unresolved conflicts, amendments, or status. This candidate is not enforceable."
        facts = []
        related = []
    else:
        status = CandidateStatus.CANDIDATE_FOR_REVIEW
        reason = "Stored legal verification was copied unchanged. This candidate is not enforceable."
        facts = []
        related = []
    number = record.get("provision_number")
    return RuleCandidate(
        candidate_id=f"candidate:{record['registry_id']}",
        registry_id=record["registry_id"],
        original_provision_id=record.get("original_provision_id"),
        source_document_id=record.get("source_document_id"),
        provision_number=None if number is None else str(number),
        provision_text=None if text is None else str(text),
        legal_verification=record.get("legal_verification"),
        evidence_availability=_evidence_availability(record),
        related_provisions=related,
        required_facts=facts,
        candidate_status=status,
        reason=reason,
    )


def _evidence_availability(record: dict) -> str:
    if record.get("is_reference_evidence") or record.get("evidence_type") == "compendium_reference":
        return "compendium_reference"
    if record.get("evidence_type") == "gazette_provision":
        return "gazette_provision"
    return "missing"
