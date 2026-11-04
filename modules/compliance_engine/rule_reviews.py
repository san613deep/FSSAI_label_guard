"""Immutable human review of rule candidates and packets.

A review status is a workflow marker. It does not verify a provision, permit
a finding, or enable a production rule packet.
"""

from __future__ import annotations

import json
import re
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import project_root

from .legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS, default_curated_legal_path
from .rule_candidates import default_curated_rule_packet_path
from .rule_onboarding import AuditDisposition, CandidateAudit


_TOKEN = re.compile(r"^[A-Za-z0-9._:-]+$")

_ALLOWED = {
    "draft": {"under_review"},
    "under_review": {"needs_information", "approved_for_testing", "rejected"},
    "needs_information": {"under_review"},
    "approved_for_testing": {"archived"},
    "rejected": {"archived"},
    "archived": {"draft"},
}

_OPENABLE = {
    AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW,
    AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW,
}


class ReviewRejected(ValueError):
    """The review could not be stored or the transition is not allowed."""


class ReviewNotFound(LookupError):
    """No review file exists for this id."""


class ReviewStatus(str, Enum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    NEEDS_INFORMATION = "needs_information"
    APPROVED_FOR_TESTING = "approved_for_testing"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class ReviewTargetKind(str, Enum):
    CANDIDATE = "candidate"
    PACKET = "packet"


class RuleReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str
    target_kind: ReviewTargetKind
    target_id: str
    registry_id: str | None = None
    rule_id: str | None = None
    packet_id: str | None = None
    lifecycle_status: ReviewStatus
    candidate_disposition: AuditDisposition | None = None
    reviewer: str
    reviewed_at: str
    reason: str
    notes: str = ""
    missing_information: list[str] = Field(default_factory=list)
    copied_limitations: list[str] = Field(default_factory=list)
    prior_review_id: str | None = None


class ReviewAuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    action: str
    review_id: str
    previous_status: ReviewStatus | None = None
    new_status: ReviewStatus
    actor: str
    reviewed_at: str
    reason: str
    prior_review_id: str | None = None


class PacketReviewStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    review_status: ReviewStatus | None = None
    has_current_review: bool = False
    review_id: str | None = None
    approved_for_testing: bool = False
    blockers: list[str] = Field(default_factory=list)
    eligible_for_assessment: bool = False
    finding_permitted: bool = False
    production_enabled: bool = False

    @model_validator(mode="after")
    def permissions_stay_closed(self):
        self.eligible_for_assessment = False
        self.finding_permitted = False
        self.production_enabled = False
        return self


class _IndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    review_id: str


class _ReviewIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[_IndexEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def one_current_review_per_target(self):
        seen = set()
        for entry in self.entries:
            if entry.target_id in seen:
                raise ReviewRejected(f"More than one current review is indexed for {entry.target_id}.")
            seen.add(entry.target_id)
        return self


def default_reviews_root() -> Path:
    return project_root() / "data" / "rule_reviews"


def create_rule_review(
    review: RuleReview,
    audit: CandidateAudit | None = None,
    *,
    reviews_root: Path | None = None,
) -> RuleReview:
    """Store the first draft for a target. An existing review file is not edited."""
    root = _root(reviews_root)
    _validate_identity(review)
    if review.lifecycle_status != ReviewStatus.DRAFT or review.prior_review_id is not None:
        raise ReviewRejected("The first review must be a draft with no prior review.")
    _validate_target(review, audit)
    _reject_non_enforceable(review.registry_id)
    if _current_id(root, review.target_id) is not None:
        raise ReviewRejected(f"A current review already exists for {review.target_id}.")
    index = _load_index(root)
    index.entries.append(_IndexEntry(target_id=review.target_id, review_id=review.review_id))
    return _persist(root, review, previous=None, entries=index.entries)


def transition_rule_review(review: RuleReview, *, reviews_root: Path | None = None) -> RuleReview:
    """Store a new review that follows the current one. The current file is not edited."""
    root = _root(reviews_root)
    _validate_identity(review)
    current = get_current_review(review.target_id, reviews_root=root)
    if current is None:
        raise ReviewRejected(f"No current review exists for {review.target_id}.")
    if review.review_id == current.review_id:
        raise ReviewRejected("A transition needs a new review id.")
    if review.prior_review_id != current.review_id:
        raise ReviewRejected("The new review must link to the current review.")
    if (
        review.target_kind != current.target_kind
        or review.target_id != current.target_id
        or review.registry_id != current.registry_id
        or review.candidate_disposition != current.candidate_disposition
    ):
        raise ReviewRejected("The successor must keep the same target and candidate disposition.")
    missing = [item for item in current.copied_limitations if item not in review.copied_limitations]
    if missing:
        raise ReviewRejected("A successor cannot drop copied limitations.")
    allowed = _ALLOWED.get(current.lifecycle_status.value, set())
    if review.lifecycle_status.value not in allowed:
        raise ReviewRejected(
            f"A review cannot move from {current.lifecycle_status.value} to {review.lifecycle_status.value}."
        )
    if review.lifecycle_status == ReviewStatus.APPROVED_FOR_TESTING:
        _reject_non_enforceable(review.registry_id)
        if review.candidate_disposition != AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW:
            raise ReviewRejected("Only a suitable candidate disposition can be approved for testing.")
    entries = []
    for entry in _load_index(root).entries:
        if entry.target_id == review.target_id:
            entries.append(_IndexEntry(target_id=review.target_id, review_id=review.review_id))
        else:
            entries.append(entry)
    return _persist(root, review, previous=current.lifecycle_status, entries=entries)


def get_rule_review(review_id: str, *, reviews_root: Path | None = None) -> RuleReview:
    """Load one stored review."""
    path = _root(reviews_root) / "reviews" / f"{review_id}.json"
    if not path.is_file():
        raise ReviewNotFound(f"Review {review_id} was not found.")
    return RuleReview.model_validate_json(path.read_text(encoding="utf-8"))


def get_current_review(target_id: str, *, reviews_root: Path | None = None) -> RuleReview | None:
    """Return the indexed review, or none when it is absent."""
    root = _root(reviews_root)
    review_id = _current_id(root, target_id)
    if review_id is None:
        return None
    path = root / "reviews" / f"{review_id}.json"
    if not path.is_file():
        return None
    return RuleReview.model_validate_json(path.read_text(encoding="utf-8"))


def list_rule_reviews(
    status: ReviewStatus | None = None,
    *,
    reviews_root: Path | None = None,
) -> list[RuleReview]:
    """Return stored reviews, optionally limited to one lifecycle status."""
    directory = _root(reviews_root) / "reviews"
    if not directory.is_dir():
        return []
    reviews = [
        RuleReview.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]
    if status is not None:
        reviews = [item for item in reviews if item.lifecycle_status == status]
    return sorted(reviews, key=lambda item: item.review_id)


def get_packet_review_status(packet_id: str, *, reviews_root: Path | None = None) -> PacketReviewStatus:
    """Report the workflow status of a packet. Assessment gates stay closed."""
    current = get_current_review(packet_id, reviews_root=reviews_root)
    if current is None or current.target_kind != ReviewTargetKind.PACKET:
        return PacketReviewStatus(packet_id=packet_id)
    return PacketReviewStatus(
        packet_id=packet_id,
        review_status=current.lifecycle_status,
        has_current_review=True,
        review_id=current.review_id,
        approved_for_testing=current.lifecycle_status == ReviewStatus.APPROVED_FOR_TESTING,
        blockers=list(current.copied_limitations),
    )


def _persist(
    root: Path,
    review: RuleReview,
    *,
    previous: ReviewStatus | None,
    entries: list[_IndexEntry],
) -> RuleReview:
    review_path = root / "reviews" / f"{review.review_id}.json"
    audit_path = root / "audit" / f"audit-{review.review_id}.json"
    _create_new(review_path, review.model_dump_json(indent=2) + "\n")
    event = _event(review, previous)
    try:
        _create_new(audit_path, event.model_dump_json(indent=2) + "\n")
    except ReviewRejected:
        raise
    _write_index(root, entries)
    return review


def _event(review: RuleReview, previous: ReviewStatus | None) -> ReviewAuditEvent:
    return ReviewAuditEvent(
        event_id=f"audit-{review.review_id}",
        action=_action(previous, review.lifecycle_status),
        review_id=review.review_id,
        previous_status=previous,
        new_status=review.lifecycle_status,
        actor=review.reviewer,
        reviewed_at=review.reviewed_at,
        reason=review.reason,
        prior_review_id=review.prior_review_id,
    )


def _action(previous: ReviewStatus | None, new: ReviewStatus) -> str:
    if previous is None and new == ReviewStatus.DRAFT:
        return "review_created"
    if previous == ReviewStatus.ARCHIVED and new == ReviewStatus.DRAFT:
        return "review_created"
    if previous == ReviewStatus.DRAFT and new == ReviewStatus.UNDER_REVIEW:
        return "review_started"
    if previous == ReviewStatus.UNDER_REVIEW and new == ReviewStatus.NEEDS_INFORMATION:
        return "information_requested"
    if previous == ReviewStatus.NEEDS_INFORMATION and new == ReviewStatus.UNDER_REVIEW:
        return "review_resumed"
    if new == ReviewStatus.APPROVED_FOR_TESTING:
        return "review_approved_for_testing"
    if new == ReviewStatus.REJECTED:
        return "review_rejected"
    if new == ReviewStatus.ARCHIVED:
        return "review_archived"
    raise ReviewRejected(f"A review cannot move from {previous} to {new.value}.")


def _validate_identity(review: RuleReview) -> None:
    if not _TOKEN.fullmatch(review.review_id):
        raise ReviewRejected("The review id contains characters that are not allowed.")
    if not review.reviewer.strip() or not review.reason.strip() or not review.target_id.strip() or not review.reviewed_at.strip():
        raise ReviewRejected("A review needs a target, reviewer, reason, and timestamp.")


def _validate_target(review: RuleReview, audit: CandidateAudit | None) -> None:
    if review.target_kind == ReviewTargetKind.CANDIDATE:
        if review.target_id != review.registry_id:
            raise ReviewRejected("A candidate review target must be its registry id.")
        if audit is None:
            raise ReviewRejected("A candidate review requires a candidate audit.")
    elif review.target_kind == ReviewTargetKind.PACKET:
        if review.target_id != review.packet_id:
            raise ReviewRejected("A packet review target must be its packet id.")
    else:
        raise ReviewRejected("The review target kind is not supported.")
    if audit is None:
        if review.candidate_disposition is not None:
            raise ReviewRejected("A review without an audit cannot store a candidate disposition.")
        return
    if review.registry_id != audit.registry_id:
        raise ReviewRejected("The audit must describe the same registry id.")
    if review.candidate_disposition != audit.disposition:
        raise ReviewRejected("The stored candidate disposition must match the audit.")
    if audit.disposition not in _OPENABLE:
        raise ReviewRejected(f"A {audit.disposition.value} candidate cannot enter review.")


def _reject_non_enforceable(registry_id: str | None) -> None:
    if registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        raise ReviewRejected("This provision is non-enforceable and cannot enter rule review.")


def _current_id(root: Path, target_id: str) -> str | None:
    for entry in _load_index(root).entries:
        if entry.target_id == target_id:
            return entry.review_id
    return None


def _load_index(root: Path) -> _ReviewIndex:
    path = root / "review_index.json"
    if not path.is_file():
        return _ReviewIndex()
    try:
        return _ReviewIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except ReviewRejected:
        raise
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise ReviewRejected("The review index could not be read.") from error


def _write_index(root: Path, entries: list[_IndexEntry]) -> None:
    index = _ReviewIndex(entries=entries)
    path = root / "review_index.json"
    temporary = root / "review_index.json.tmp"
    temporary.write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _create_new(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise ReviewRejected(f"{path.name} already exists and cannot be edited.") from error


def _root(reviews_root: Path | None) -> Path:
    root = Path(reviews_root) if reviews_root is not None else default_reviews_root()
    resolved = root.resolve()
    forbidden = (
        project_root() / "data" / "verified_provisions",
        default_curated_legal_path(),
        default_curated_rule_packet_path(),
    )
    for protected in forbidden:
        protected_resolved = protected.resolve()
        if resolved == protected_resolved or protected_resolved in resolved.parents:
            raise ReviewRejected("Rule reviews cannot be written into a regulatory store.")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved
