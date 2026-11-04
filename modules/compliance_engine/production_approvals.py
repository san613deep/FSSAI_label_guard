"""Human production-review decisions stored apart from customer assessment.

approved_for_controlled_activation means a human has accepted the current
ready promotion assessment for a future activation process. It does not
enable a rule, verify a provision, or remove a limitation.
"""

from __future__ import annotations

import json
import re
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from modules.knowledge_base.provision_registry import project_root

from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    default_curated_legal_path,
)
from .rule_candidates import default_curated_rule_packet_path
from .rule_promotion import (
    ReadinessStatus,
    default_promotion_root,
    get_current_promotion_assessment,
)
from .rule_reviews import default_reviews_root
from .rule_testing import default_testing_root


_TOKEN = re.compile(r"^[A-Za-z0-9._:-]+$")
_IDENTITY = ("assessment_id", "target_id", "registry_id", "rule_id", "packet_id")
_REQUIRED_IDENTITY = {"assessment_id", "target_id"}
_CLOSED_FLAGS = ("eligible_for_assessment", "finding_permitted", "production_enabled")
_ALLOWED = {
    "pending_production_review": {"approved_for_controlled_activation", "rejected"},
    "approved_for_controlled_activation": {"archived"},
    "rejected": {"archived"},
    "archived": {"pending_production_review"},
}


class ApprovalRejected(ValueError):
    """The production approval could not be stored."""


class ApprovalNotFound(LookupError):
    """No production approval file exists for this id."""


class ApprovalStatus(str, Enum):
    PENDING_PRODUCTION_REVIEW = "pending_production_review"
    APPROVED_FOR_CONTROLLED_ACTIVATION = "approved_for_controlled_activation"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class ProductionApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_id: str
    target_id: str
    registry_id: str | None = None
    rule_id: str | None = None
    packet_id: str | None = None
    promotion_assessment_id: str
    approval_status: ApprovalStatus
    approver: str
    approved_at: str
    reason: str
    notes: str = ""
    copied_limitations: list[str] = Field(default_factory=list)
    unresolved_items: list[str] = Field(default_factory=list)
    prior_approval_id: str | None = None
    eligible_for_assessment: bool = False
    finding_permitted: bool = False
    production_enabled: bool = False
    legal_verification: str = "not_verified"

    @model_validator(mode="after")
    def permissions_stay_closed(self):
        self.eligible_for_assessment = False
        self.finding_permitted = False
        self.production_enabled = False
        self.legal_verification = "not_verified"
        return self


class ProductionAuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    action: str
    approval_id: str
    target_id: str
    actor: str
    recorded_at: str
    previous_status: ApprovalStatus | None = None
    new_status: ApprovalStatus
    reason: str
    prior_approval_id: str | None = None
    promotion_assessment_id: str


class _IndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    approval_id: str


class _ApprovalIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[_IndexEntry] = Field(default_factory=list)


def default_approvals_root() -> Path:
    return project_root() / "data" / "production_approvals"


def create_production_review(
    approval: ProductionApproval,
    *,
    approvals_root: Path | None = None,
    promotion_root: Path | None = None,
) -> ProductionApproval:
    """Store the first pending review for a ready promotion assessment."""
    root = _root(approvals_root)
    _validate_identity(approval)
    if approval.approval_status != ApprovalStatus.PENDING_PRODUCTION_REVIEW or approval.prior_approval_id is not None:
        raise ApprovalRejected("The first production review must be pending and have no prior approval.")
    if _current(root, approval.target_id) is not None:
        raise ApprovalRejected(f"A current production approval already exists for {approval.target_id}.")
    assessment = _ready_assessment(approval, promotion_root, root)
    _require_kept(assessment.copied_limitations, approval.copied_limitations, "copied limitations")
    _require_kept(assessment.unresolved_items, approval.unresolved_items, "unresolved items")
    _persist(root, approval, previous=None)
    return approval


def transition_production_approval(
    approval: ProductionApproval,
    *,
    approvals_root: Path | None = None,
    promotion_root: Path | None = None,
) -> ProductionApproval:
    """Store a new approval that follows the current one. The current file is not edited."""
    root = _root(approvals_root)
    _validate_identity(approval)
    current = _current(root, approval.target_id)
    if current is None:
        raise ApprovalRejected(f"No current production approval exists for {approval.target_id}.")
    if approval.approval_id == current.approval_id:
        raise ApprovalRejected("A transition needs a new approval id.")
    if approval.prior_approval_id != current.approval_id:
        raise ApprovalRejected("The new approval must link to the current approval.")
    if (
        approval.target_id != current.target_id
        or approval.registry_id != current.registry_id
        or approval.rule_id != current.rule_id
        or approval.packet_id != current.packet_id
        or approval.promotion_assessment_id != current.promotion_assessment_id
    ):
        raise ApprovalRejected("The successor must keep the same target and promotion assessment.")
    _require_kept(current.copied_limitations, approval.copied_limitations, "copied limitations")
    _require_kept(current.unresolved_items, approval.unresolved_items, "unresolved items")
    allowed = _ALLOWED.get(current.approval_status.value, set())
    if approval.approval_status.value not in allowed:
        raise ApprovalRejected(
            f"An approval cannot move from {current.approval_status.value} to {approval.approval_status.value}."
        )
    if approval.approval_status in {
        ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION,
        ApprovalStatus.PENDING_PRODUCTION_REVIEW,
    }:
        assessment = _ready_assessment(approval, promotion_root, root)
        _require_kept(assessment.copied_limitations, approval.copied_limitations, "copied limitations")
        _require_kept(assessment.unresolved_items, approval.unresolved_items, "unresolved items")
    _persist(root, approval, previous=current.approval_status)
    return approval


def get_production_approval(approval_id: str, *, approvals_root: Path | None = None) -> ProductionApproval:
    """Load one stored production approval."""
    path = _root(approvals_root) / "approvals" / f"{approval_id}.json"
    if not path.is_file():
        raise ApprovalNotFound(f"Production approval {approval_id} was not found.")
    return ProductionApproval.model_validate_json(path.read_text(encoding="utf-8"))


def get_current_production_approval(
    target_id: str,
    *,
    approvals_root: Path | None = None,
) -> ProductionApproval | None:
    """Return the indexed approval, or none when it is absent."""
    return _current(_root(approvals_root), target_id)


def list_production_approvals(
    target_id: str | None = None,
    *,
    approvals_root: Path | None = None,
) -> list[ProductionApproval]:
    """Return stored approvals, optionally limited to one target."""
    root = _root(approvals_root)
    _load_index(root)
    directory = root / "approvals"
    if not directory.is_dir():
        return []
    approvals = [
        ProductionApproval.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]
    if target_id is not None:
        approvals = [item for item in approvals if item.target_id == target_id]
    return sorted(approvals, key=lambda item: item.approval_id)


def _ready_assessment(approval: ProductionApproval, promotion_root: Path | None, approvals_root: Path):
    promotion = Path(promotion_root) if promotion_root is not None else default_promotion_root()
    try:
        current = get_current_promotion_assessment(approval.target_id, promotion_root=promotion)
    except ValidationError as error:
        raise ApprovalRejected("The promotion assessment identity is malformed.") from error
    if current is None:
        raise ApprovalRejected(f"No current promotion assessment exists for {approval.target_id}.")
    path = promotion / "assessments" / f"{current.assessment_id}.json"
    if not path.is_file():
        raise ApprovalRejected("The current promotion assessment file is missing.")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ApprovalRejected("The promotion assessment could not be read.") from error
    _check_raw(raw, current)
    if current.readiness_status != ReadinessStatus.READY_FOR_PROMOTION_REVIEW:
        raise ApprovalRejected("The current promotion assessment is not ready for promotion review.")
    if approval.promotion_assessment_id != current.assessment_id:
        raise ApprovalRejected("The approval must name the current promotion assessment.")
    if (
        approval.target_id != current.target_id
        or approval.registry_id != current.registry_id
        or approval.rule_id != current.rule_id
        or approval.packet_id != current.packet_id
    ):
        raise ApprovalRejected("The approval identity must match the stored promotion assessment.")
    if approval.target_id in NON_ENFORCEABLE_REGISTRY_IDS or approval.registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        raise ApprovalRejected("This provision is non-enforceable and cannot enter production review.")
    _reject_synthetic(approval.target_id, approval.registry_id, approvals_root)
    return current


def _check_raw(raw: dict, assessment) -> None:
    if not isinstance(raw, dict):
        raise ApprovalRejected("The promotion assessment identity is malformed.")
    if "verified" in raw:
        raise ApprovalRejected("The promotion assessment cannot carry a verified key.")
    for flag in _CLOSED_FLAGS:
        if raw.get(flag) is True:
            raise ApprovalRejected("The promotion assessment permission flags are not closed.")
    if raw.get("legal_verification", "not_verified") != "not_verified":
        raise ApprovalRejected("The promotion assessment legal verification is not not_verified.")
    for field in _IDENTITY:
        if field not in raw:
            raise ApprovalRejected("The promotion assessment identity is malformed.")
        raw_value = raw[field]
        model_value = getattr(assessment, field)
        if field in _REQUIRED_IDENTITY:
            if not isinstance(raw_value, str) or raw_value != model_value:
                raise ApprovalRejected("The promotion assessment identity is malformed.")
        elif raw_value is not None and not isinstance(raw_value, str):
            raise ApprovalRejected("The promotion assessment identity is malformed.")
        elif raw_value != model_value:
            raise ApprovalRejected("The promotion assessment identity is malformed.")


def _persist(root: Path, approval: ProductionApproval, *, previous: ApprovalStatus | None) -> None:
    event = ProductionAuditEvent(
        event_id=f"audit-{approval.approval_id}",
        action=_action(previous, approval.approval_status),
        approval_id=approval.approval_id,
        target_id=approval.target_id,
        actor=approval.approver,
        recorded_at=approval.approved_at,
        previous_status=previous,
        new_status=approval.approval_status,
        reason=approval.reason,
        prior_approval_id=approval.prior_approval_id,
        promotion_assessment_id=approval.promotion_assessment_id,
    )
    record_path = root / "approvals" / f"{approval.approval_id}.json"
    audit_path = root / "audit" / f"audit-{approval.approval_id}.json"
    _create_new(record_path, approval.model_dump_json(indent=2) + "\n")
    try:
        _create_new(audit_path, event.model_dump_json(indent=2) + "\n")
    except ApprovalRejected:
        raise
    index = _load_index(root)
    entries = [entry for entry in index.entries if entry.target_id != approval.target_id]
    entries.append(_IndexEntry(target_id=approval.target_id, approval_id=approval.approval_id))
    _write_index(root, _ApprovalIndex(entries=entries))


def _action(previous: ApprovalStatus | None, new: ApprovalStatus) -> str:
    if previous is None and new == ApprovalStatus.PENDING_PRODUCTION_REVIEW:
        return "production_review_created"
    if previous == ApprovalStatus.ARCHIVED and new == ApprovalStatus.PENDING_PRODUCTION_REVIEW:
        return "production_review_created"
    if new == ApprovalStatus.APPROVED_FOR_CONTROLLED_ACTIVATION:
        return "production_activation_approved"
    if new == ApprovalStatus.REJECTED:
        return "production_activation_rejected"
    if new == ApprovalStatus.ARCHIVED:
        return "production_approval_archived"
    raise ApprovalRejected(f"An approval cannot move from {previous} to {new.value}.")


def _require_kept(required: list[str], offered: list[str], label: str) -> None:
    missing = [item for item in required if item not in offered]
    if missing:
        raise ApprovalRejected(f"A production approval cannot drop {label}.")


def _validate_identity(approval: ProductionApproval) -> None:
    if not _TOKEN.fullmatch(approval.approval_id):
        raise ApprovalRejected("The approval id contains characters that are not allowed.")
    if not approval.approver.strip() or not approval.approved_at.strip() or not approval.reason.strip() or not approval.target_id.strip():
        raise ApprovalRejected("A production approval needs a target, approver, reason, and timestamp.")


def _reject_synthetic(target_id: str, registry_id: str | None, root: Path) -> None:
    if SYNTHETIC_REGISTRY_ID not in {target_id, registry_id}:
        return
    default = default_approvals_root().resolve()
    if root == default or default in root.parents:
        raise ApprovalRejected("A synthetic provision cannot enter the production approval store.")


def _current(root: Path, target_id: str) -> ProductionApproval | None:
    for entry in _load_index(root).entries:
        if entry.target_id == target_id:
            path = root / "approvals" / f"{entry.approval_id}.json"
            if not path.is_file():
                return None
            return ProductionApproval.model_validate_json(path.read_text(encoding="utf-8"))
    return None


def _load_index(root: Path) -> _ApprovalIndex:
    path = root / "approval_index.json"
    if not path.is_file():
        return _ApprovalIndex()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        entries = payload.get("entries", [])
        seen = set()
        for entry in entries:
            target_id = entry.get("target_id")
            if target_id in seen:
                raise ApprovalRejected(f"More than one current approval is indexed for {target_id}.")
            seen.add(target_id)
        return _ApprovalIndex.model_validate(payload)
    except ApprovalRejected:
        raise
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise ApprovalRejected("The approval index could not be read.") from error


def _write_index(root: Path, index: _ApprovalIndex) -> None:
    seen = set()
    for entry in index.entries:
        if entry.target_id in seen:
            raise ApprovalRejected(f"More than one current approval is indexed for {entry.target_id}.")
        seen.add(entry.target_id)
    path = root / "approval_index.json"
    temporary = root / "approval_index.json.tmp"
    temporary.write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _create_new(path: Path, text: str) -> None:
    _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise ApprovalRejected(f"{path.name} already exists and cannot be edited.") from error


def _root(approvals_root: Path | None) -> Path:
    root = Path(approvals_root) if approvals_root is not None else default_approvals_root()
    resolved = _guard(root)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _guard(path: Path) -> Path:
    resolved = path.resolve()
    for protected in _protected_roots():
        protected_resolved = protected.resolve()
        if resolved == protected_resolved or protected_resolved in resolved.parents:
            raise ApprovalRejected("Production approvals cannot be written into a regulatory, review, testing, or promotion store.")
    return resolved


def _protected_roots() -> tuple[Path, ...]:
    return (
        project_root() / "data" / "verified_provisions",
        default_curated_legal_path(),
        default_curated_rule_packet_path(),
        default_reviews_root(),
        default_testing_root(),
        default_promotion_root(),
    )
