"""Immutable curated rule packets stored outside the evidence registry.

A packet is a human-authored rule definition. Accepted status does not make
it eligible, and eligibility does not permit a finding.
"""

from __future__ import annotations

import json
import re
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import default_output_dir

from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    default_curated_legal_path,
)
from .rule_candidates import default_curated_rule_packet_path


_TOKEN = re.compile(r"^[A-Za-z0-9._:-]+$")


class PacketStatus(str, Enum):
    DRAFT = "draft"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    NEEDS_ADDITIONAL_REVIEW = "needs_additional_review"


class ReferenceRole(str, Enum):
    RELATED_PROVISION = "related_provision"
    DEFINITION = "definition"
    EXEMPTION = "exemption"
    PROVISO = "proviso"
    DEPENDENCY = "dependency"


class ResolutionState(str, Enum):
    UNRESOLVED = "unresolved"
    RESOLVED_DOES_NOT_APPLY = "resolved_does_not_apply"
    RESOLVED_APPLIES = "resolved_applies"


class RiskCategory(str, Enum):
    HIGH = "High"
    MODERATE = "Moderate"
    LOW = "Low"


class PacketEvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_role: str
    registry_id: str | None = None
    source_document_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    source_url: str | None = None

    @model_validator(mode="after")
    def require_a_reference(self):
        if not (self.registry_id or self.source_document_id):
            raise ValueError("An evidence reference needs a registry id or a source document id.")
        return self


class RelatedReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference_role: ReferenceRole
    registry_id: str | None = None
    resolution_status: ResolutionState = ResolutionState.UNRESOLVED
    reason: str


class PacketApplicability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applicable_categories: list[str] = Field(default_factory=list)
    not_applicable_categories: list[str] = Field(default_factory=list)
    condition_ids: list[str] = Field(default_factory=list)


class FactRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_name: str
    expected_status: str = "resolved"
    ambiguity_blocks: bool = True
    source_requirement: str = "fact_resolution"
    applicable_categories: list[str] | None = None


class PacketCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition_kind: str
    fact_name: str
    expected_status: str | None = None
    expected_value: str | None = None

    @model_validator(mode="after")
    def known_kind(self):
        if self.condition_kind not in {"fact_status_is", "fact_value_equals"}:
            raise ValueError("The condition kind is not supported.")
        if self.condition_kind == "fact_status_is" and not self.expected_status:
            raise ValueError("fact_status_is needs an expected status.")
        if self.condition_kind == "fact_value_equals" and self.expected_value is None:
            raise ValueError("fact_value_equals needs an expected value.")
        return self


class PacketBlocker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    reason: str
    resolution_status: ResolutionState = ResolutionState.UNRESOLVED
    requires_human_review: bool = False


class RulePacket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    rule_id: str
    title: str
    description: str
    version: str
    status: PacketStatus
    registry_id: str
    original_provision_id: str
    source_document_id: str
    provision_number: str | None = None
    evidence_references: list[PacketEvidenceReference]
    related_context: list[RelatedReference] = Field(default_factory=list)
    applicability: PacketApplicability = Field(default_factory=PacketApplicability)
    required_facts: list[FactRequirement] = Field(default_factory=list)
    exemptions: list[RelatedReference] = Field(default_factory=list)
    blockers: list[PacketBlocker] = Field(default_factory=list)
    eligible_for_assessment: bool = False
    finding_permitted: bool = False
    finding_when: str | None = None
    condition: PacketCondition | None = None
    reviewer_decision_ids: list[str] = Field(default_factory=list)
    created_by: str
    created_at: str
    superseded_packet_id: str | None = None
    audit_notes: str | None = None
    human_review_required: bool = False
    risk_category: RiskCategory | None = None
    risk_rationale: str | None = None
    observation_text: str | None = None
    suggested_wording: str | None = None
    evidence_required: str | None = None
    priority_text: str | None = None

    @model_validator(mode="after")
    def consistent_identity_and_permissions(self):
        if not _TOKEN.match(self.rule_id) or not _TOKEN.match(self.version) or not _TOKEN.match(self.packet_id):
            raise ValueError("Rule id, version, and packet id must be plain tokens.")
        if self.packet_id != f"{self.rule_id}--{self.version}":
            raise ValueError("The packet id must be the rule id and version.")
        if self.registry_id != f"provision:{self.original_provision_id}":
            raise ValueError("The registry id and original provision id must identify the same provision.")
        if not self.evidence_references:
            raise ValueError("A rule packet needs at least one evidence reference.")
        if self.finding_permitted and not self.eligible_for_assessment:
            raise ValueError("A finding cannot be permitted for a packet that is not eligible for assessment.")
        if self.finding_permitted and self.registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
            raise ValueError("This provision is non-enforceable. The packet cannot permit a finding.")
        if self.finding_when not in {None, "condition_met"}:
            raise ValueError("finding_when must be condition_met when it is set.")
        return self


class PacketStoreLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    root: Path
    packets: Path
    index: Path
    audit: Path


class PacketIndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    packet_id: str
    version: str


class PacketIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[PacketIndexEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def one_current_packet_per_rule(self):
        seen = set()
        for entry in self.entries:
            if entry.rule_id in seen:
                raise ValueError(f"More than one current packet is indexed for {entry.rule_id}.")
            seen.add(entry.rule_id)
        return self


def packet_store_layout(rule_packet_path: Path | None = None) -> PacketStoreLayout:
    root = Path(rule_packet_path) if rule_packet_path is not None else default_curated_rule_packet_path()
    _refuse_protected_store(root)
    return PacketStoreLayout(
        root=root,
        packets=root / "rule_packets",
        index=root / "rule_index.json",
        audit=root / "audit",
    )


def load_packet_index(rule_packet_path: Path | None = None) -> PacketIndex:
    path = packet_store_layout(rule_packet_path).index
    if not path.is_file():
        return PacketIndex()
    return PacketIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))


def load_rule_packet(path: Path) -> RulePacket:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "verified" in payload:
        raise ValueError("A rule packet cannot use a verified boolean.")
    return RulePacket.model_validate(payload)


def load_rule_packets(rule_packet_path: Path | None = None) -> list[RulePacket]:
    directory = packet_store_layout(rule_packet_path).packets
    if not directory.is_dir():
        return []
    return [load_rule_packet(path) for path in sorted(directory.glob("*/*.json"))]


def superseded_packet_ids(packets: list[RulePacket]) -> set[str]:
    return {packet.superseded_packet_id for packet in packets if packet.superseded_packet_id}


def record_rule_packet(rule_packet_path: Path, packet: RulePacket) -> Path:
    """Write a new packet version. An existing version file is left unchanged."""
    layout = packet_store_layout(rule_packet_path)
    _refuse_production_synthetic(layout.root, packet.registry_id)
    destination = layout.packets / packet.rule_id / f"{packet.version}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    layout.audit.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Packet {packet.packet_id} already exists and cannot be edited in place.")
    destination.write_text(packet.model_dump_json(indent=2) + "\n", encoding="utf-8")
    _append_index(layout, packet)
    _append_audit(layout, packet)
    return destination


def _append_index(layout: PacketStoreLayout, packet: RulePacket) -> None:
    payload = {"entries": []}
    if layout.index.is_file():
        payload = json.loads(layout.index.read_text(encoding="utf-8"))
    entries = [item for item in payload.get("entries") or [] if item.get("rule_id") != packet.rule_id]
    entries.append({
        "rule_id": packet.rule_id,
        "packet_id": packet.packet_id,
        "version": packet.version,
    })
    layout.index.write_text(json.dumps({"entries": entries}, indent=2) + "\n", encoding="utf-8")


def _append_audit(layout: PacketStoreLayout, packet: RulePacket) -> None:
    event_type = "packet_superseded" if packet.superseded_packet_id else "packet_recorded"
    event = {
        "event_id": f"audit-{packet.packet_id}",
        "event_type": event_type,
        "packet_id": packet.packet_id,
        "rule_id": packet.rule_id,
        "prior_packet_id": packet.superseded_packet_id,
        "recorded_at": packet.created_at,
        "reason": packet.description,
    }
    path = layout.audit / f"{event['event_id']}.json"
    if path.exists():
        raise FileExistsError(f"Audit event {event['event_id']} already exists.")
    path.write_text(json.dumps(event, indent=2) + "\n", encoding="utf-8")


def _refuse_protected_store(path: Path) -> None:
    resolved = path.resolve()
    protected = (default_output_dir().resolve(), default_curated_legal_path().resolve())
    for root in protected:
        if resolved == root or root in resolved.parents:
            raise ValueError("Rule packets cannot be written into the evidence registry or the reviewer-decision store.")


def _refuse_production_synthetic(root: Path, registry_id: str) -> None:
    if registry_id != SYNTHETIC_REGISTRY_ID:
        return
    if root.resolve() == default_curated_rule_packet_path().resolve():
        raise ValueError("The synthetic test provision cannot be written into the production rule-packet store.")
