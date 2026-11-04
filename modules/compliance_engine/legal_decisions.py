"""Immutable reviewer decisions stored outside the evidence registry.

A decision records a human review. It does not change registry legal_verification
and it does not choose operative wording.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import default_output_dir, project_root


SYNTHETIC_REGISTRY_ID = "provision:test-synthetic-verified:0001"
SYNTHETIC_ORIGINAL_PROVISION_ID = "test-synthetic-verified:0001"

NON_ENFORCEABLE_REGISTRY_IDS = {
    "provision:fssai-labelling-display-original:0369": (
        "Food-name clause 0369 remains non-enforceable. The clause requires the true nature of the food "
        "and front-of-pack placement, and later subclauses determine the lawful name."
    ),
    "provision:fssai-labelling-display-original:0373": (
        "Ingredient clause 0373 remains non-enforceable. The single-ingredient exemption is unresolved, "
        "and the declaration requirements continue into later provisions."
    ),
    "provision:fssai-labelling-display-original:0434": (
        "Nutrition clause 0434 remains non-enforceable. The provision continues into further requirements, "
        "provisos, and exemptions, including foods for special dietary uses and special medical purposes."
    ),
}


class DecisionStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    NEEDS_ADDITIONAL_REVIEW = "needs_additional_review"


class DecisionType(str, Enum):
    EVIDENCE_REVIEW = "evidence_review"
    ASSESSMENT_ELIGIBILITY = "assessment_eligibility"


class EvidenceRole(str, Enum):
    ORIGINAL_GAZETTE = "original_gazette"
    AMENDMENT_EVIDENCE = "amendment_evidence"
    COMPENDIUM_REFERENCE = "compendium_reference"
    UNRESOLVED_EVIDENCE = "unresolved_evidence"


class SourceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_role: EvidenceRole
    registry_id: str | None = None
    evidence_id: str | None = None
    source_document_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None

    @model_validator(mode="after")
    def require_a_reference(self):
        if not (self.registry_id or self.evidence_id):
            raise ValueError("Source evidence needs a registry_id or an evidence_id.")
        return self


class ReviewerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: str
    registry_id: str
    original_provision_id: str
    decision_status: DecisionStatus
    decision_type: DecisionType
    reviewer: str
    reviewed_at: str
    reason: str
    source_evidence: list[SourceEvidence] = Field(default_factory=list)
    related_amendment_ids: list[str] = Field(default_factory=list)
    superseded_decision_id: str | None = None
    eligible_for_assessment: bool = False
    finding_permitted: bool = False
    audit_notes: str | None = None

    @model_validator(mode="after")
    def one_provision(self):
        if self.registry_id != f"provision:{self.original_provision_id}":
            raise ValueError("The registry id and original provision id must identify the same provision.")
        return self


class StoreLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    root: Path
    decisions: Path
    index: Path
    audit: Path
    non_enforceable: Path


def default_curated_legal_path() -> Path:
    return project_root() / "data" / "curated_legal"


def store_layout(curated_legal_path: Path | None = None) -> StoreLayout:
    root = Path(curated_legal_path) if curated_legal_path is not None else default_curated_legal_path()
    _refuse_evidence_registry(root)
    return StoreLayout(
        root=root,
        decisions=root / "decisions",
        index=root / "decision_index.json",
        audit=root / "audit",
        non_enforceable=root / "non_enforceable_provisions.json",
    )


def load_decision(path: Path) -> ReviewerDecision:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "verified" in payload:
        raise ValueError("A reviewer decision cannot use a verified boolean.")
    return ReviewerDecision.model_validate(payload)


def non_enforceable_reasons(curated_legal_path: Path | None = None) -> dict[str, str]:
    reasons = dict(NON_ENFORCEABLE_REGISTRY_IDS)
    path = store_layout(curated_legal_path).non_enforceable
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        for item in payload.get("provisions") or []:
            registry_id = item.get("registry_id")
            reason = item.get("reason")
            if registry_id and reason:
                reasons[registry_id] = reason
    for registry_id, reason in NON_ENFORCEABLE_REGISTRY_IDS.items():
        reasons[registry_id] = reason
    return reasons


def record_decision(curated_legal_path: Path, decision: ReviewerDecision) -> Path:
    """Write a new decision file. An existing decision file is left unchanged."""
    layout = store_layout(curated_legal_path)
    _refuse_production_synthetic(layout.root, decision.registry_id)
    layout.decisions.mkdir(parents=True, exist_ok=True)
    layout.audit.mkdir(parents=True, exist_ok=True)
    destination = layout.decisions / f"{decision.decision_id}.json"
    if destination.exists():
        raise FileExistsError(f"Decision {decision.decision_id} already exists and cannot be edited in place.")
    destination.write_text(decision.model_dump_json(indent=2) + "\n", encoding="utf-8")
    _append_index(layout, decision)
    _append_audit(layout, decision)
    return destination


def _append_index(layout: StoreLayout, decision: ReviewerDecision) -> None:
    payload = {"entries": []}
    if layout.index.is_file():
        payload = json.loads(layout.index.read_text(encoding="utf-8"))
    entries = [
        item for item in payload.get("entries") or []
        if item.get("registry_id") != decision.registry_id
    ]
    entries.append({"registry_id": decision.registry_id, "decision_id": decision.decision_id})
    layout.index.write_text(json.dumps({"entries": entries}, indent=2) + "\n", encoding="utf-8")


def _append_audit(layout: StoreLayout, decision: ReviewerDecision) -> None:
    event_type = "decision_superseded" if decision.superseded_decision_id else "decision_recorded"
    event = {
        "event_id": f"audit-{decision.decision_id}",
        "event_type": event_type,
        "decision_id": decision.decision_id,
        "registry_id": decision.registry_id,
        "prior_decision_id": decision.superseded_decision_id,
        "recorded_at": decision.reviewed_at,
        "reason": decision.reason,
    }
    path = layout.audit / f"{event['event_id']}.json"
    if path.exists():
        raise FileExistsError(f"Audit event {event['event_id']} already exists.")
    path.write_text(json.dumps(event, indent=2) + "\n", encoding="utf-8")


def _refuse_evidence_registry(path: Path) -> None:
    resolved = path.resolve()
    registry = default_output_dir().resolve()
    if resolved == registry or registry in resolved.parents:
        raise ValueError("Reviewer decisions cannot be written into the evidence registry.")


def _refuse_production_synthetic(root: Path, registry_id: str) -> None:
    if registry_id != SYNTHETIC_REGISTRY_ID:
        return
    if root.resolve() == default_curated_legal_path().resolve():
        raise ValueError("The synthetic test provision cannot be written into the production decision store.")
