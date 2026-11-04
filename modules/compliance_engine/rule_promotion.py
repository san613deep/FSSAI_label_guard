"""Readiness for a future human production-review decision.

ready_for_promotion_review means the governance and testing record can be
presented to a later human decision. It does not enable a rule.
"""

from __future__ import annotations

import json
import re
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import project_root

from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    default_curated_legal_path,
)
from .rule_candidates import default_curated_rule_packet_path
from .rule_onboarding import AuditDisposition
from .rule_reviews import ReviewStatus, get_current_review
from .rule_testing import RunResult, default_testing_root, list_rule_test_cases, list_rule_test_runs


_TOKEN = re.compile(r"^[A-Za-z0-9._:-]+$")
_TESTING_EVIDENCE = {"testing evidence available", "no testing evidence"}
_UNCHANGED = "This is a reassessment of unchanged evidence."
_LIMITATIONS_REMAIN = "Inherited limitations remain visible and are not resolved."


class PromotionRejected(ValueError):
    """The promotion assessment could not be stored."""


class PromotionNotFound(LookupError):
    """No promotion assessment file exists for this id."""


class ReadinessStatus(str, Enum):
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    BLOCKED = "blocked"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    READY_FOR_PROMOTION_REVIEW = "ready_for_promotion_review"


class EvidenceRunSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    result: RunResult


class EvidenceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str | None = None
    test_case_ids: list[str] = Field(default_factory=list)
    test_run_ids: list[str] = Field(default_factory=list)
    run_results: list[EvidenceRunSnapshot] = Field(default_factory=list)


class PromotionReadinessAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment_id: str
    target_id: str
    registry_id: str | None = None
    rule_id: str | None = None
    packet_id: str | None = None
    reviewed_at: str
    assessor: str
    review_id: str | None = None
    review_status: ReviewStatus | None = None
    candidate_disposition: AuditDisposition | None = None
    evidence_snapshot: EvidenceSnapshot
    test_case_count: int = 0
    test_run_count: int = 0
    passed_count: int = 0
    failed_count: int = 0
    blocked_count: int = 0
    unresolved_count: int = 0
    error_count: int = 0
    readiness_status: ReadinessStatus
    readiness_reasons: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    unresolved_items: list[str] = Field(default_factory=list)
    copied_limitations: list[str] = Field(default_factory=list)
    testing_evidence: str = "no testing evidence"
    prior_assessment_id: str | None = None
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
        if self.testing_evidence not in _TESTING_EVIDENCE:
            raise ValueError("The testing evidence phrase is not recognized.")
        return self


class PromotionAuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    action: str
    assessment_id: str
    target_id: str
    actor: str
    recorded_at: str
    readiness_status: ReadinessStatus
    reason: str
    prior_assessment_id: str | None = None


class _IndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    assessment_id: str


class _PromotionIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[_IndexEntry] = Field(default_factory=list)


def default_promotion_root() -> Path:
    return project_root() / "data" / "rule_promotion"


def assess_rule_promotion_readiness(
    target_id: str,
    *,
    assessment_id: str,
    assessor: str,
    reviewed_at: str,
    promotion_root: Path | None = None,
    reviews_root: Path | None = None,
    testing_root: Path | None = None,
) -> PromotionReadinessAssessment:
    """Read the current review and stored runs, then store one new assessment."""
    root = _root(promotion_root)
    _validate_token(assessment_id, "assessment id")
    if not assessor.strip() or not reviewed_at.strip() or not target_id.strip():
        raise PromotionRejected("An assessment needs a target, assessor, and timestamp.")
    review = get_current_review(target_id, reviews_root=reviews_root)
    cases = list_rule_test_cases(target_id, testing_root=testing_root)
    runs = list_rule_test_runs(target_id=target_id, testing_root=testing_root)
    previous = _current(root, target_id)
    _reject_synthetic(target_id, None if review is None else review.registry_id, root)
    snapshot = _snapshot(review, cases, runs)
    limitations = _limitations(previous, review, cases, runs)
    status, reasons = _status(target_id, review, cases, runs)
    if previous is not None and _same_evidence(previous.evidence_snapshot, snapshot):
        reasons.append(_UNCHANGED)
    assessment = PromotionReadinessAssessment(
        assessment_id=assessment_id,
        target_id=target_id,
        registry_id=None if review is None else review.registry_id,
        rule_id=None if review is None else review.rule_id,
        packet_id=None if review is None else review.packet_id,
        reviewed_at=reviewed_at,
        assessor=assessor,
        review_id=None if review is None else review.review_id,
        review_status=None if review is None else review.lifecycle_status,
        candidate_disposition=None if review is None else review.candidate_disposition,
        evidence_snapshot=snapshot,
        test_case_count=len(cases),
        test_run_count=len(runs),
        passed_count=sum(run.result == RunResult.PASSED for run in runs),
        failed_count=sum(run.result == RunResult.FAILED for run in runs),
        blocked_count=sum(run.result == RunResult.BLOCKED for run in runs),
        unresolved_count=sum(run.result == RunResult.UNRESOLVED for run in runs),
        error_count=sum(run.result == RunResult.ERROR for run in runs),
        readiness_status=status,
        readiness_reasons=reasons,
        blockers=_blockers(target_id, review, runs),
        unresolved_items=_unresolved_items(review, runs),
        copied_limitations=limitations,
        testing_evidence="testing evidence available" if runs else "no testing evidence",
        prior_assessment_id=None if previous is None else previous.assessment_id,
    )
    event = PromotionAuditEvent(
        event_id=f"audit-{assessment.assessment_id}",
        action="promotion_assessed",
        assessment_id=assessment.assessment_id,
        target_id=assessment.target_id,
        actor=assessor,
        recorded_at=reviewed_at,
        readiness_status=assessment.readiness_status,
        reason=assessment.readiness_reasons[0],
        prior_assessment_id=assessment.prior_assessment_id,
    )
    _persist(root, assessment, event)
    return assessment


def get_promotion_assessment(
    assessment_id: str,
    *,
    promotion_root: Path | None = None,
) -> PromotionReadinessAssessment:
    """Load one stored promotion assessment."""
    path = _root(promotion_root) / "assessments" / f"{assessment_id}.json"
    if not path.is_file():
        raise PromotionNotFound(f"Promotion assessment {assessment_id} was not found.")
    return PromotionReadinessAssessment.model_validate_json(path.read_text(encoding="utf-8"))


def get_current_promotion_assessment(
    target_id: str,
    *,
    promotion_root: Path | None = None,
) -> PromotionReadinessAssessment | None:
    """Return the indexed assessment, or none when it is absent."""
    return _current(_root(promotion_root), target_id)


def list_promotion_assessments(
    target_id: str | None = None,
    *,
    promotion_root: Path | None = None,
) -> list[PromotionReadinessAssessment]:
    """Return stored assessments, optionally limited to one target."""
    root = _root(promotion_root)
    _load_index(root)
    directory = root / "assessments"
    if not directory.is_dir():
        return []
    assessments = [
        PromotionReadinessAssessment.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]
    if target_id is not None:
        assessments = [item for item in assessments if item.target_id == target_id]
    return sorted(assessments, key=lambda item: item.assessment_id)


def _status(target_id, review, cases, runs) -> tuple[ReadinessStatus, list[str]]:
    registry_id = None if review is None else review.registry_id
    if target_id in NON_ENFORCEABLE_REGISTRY_IDS or registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        blocked_id = registry_id if registry_id in NON_ENFORCEABLE_REGISTRY_IDS else target_id
        return ReadinessStatus.BLOCKED, [NON_ENFORCEABLE_REGISTRY_IDS[blocked_id]]
    if review is None:
        return ReadinessStatus.INSUFFICIENT_EVIDENCE, ["No current review exists."]
    if review.candidate_disposition == AuditDisposition.BLOCKED or review.lifecycle_status == ReviewStatus.REJECTED:
        return ReadinessStatus.BLOCKED, ["The current review is blocked or rejected."]
    if review.candidate_disposition in {None, AuditDisposition.INSUFFICIENT_EVIDENCE}:
        return ReadinessStatus.INSUFFICIENT_EVIDENCE, ["The stored candidate disposition does not support promotion review."]
    if (
        review.candidate_disposition == AuditDisposition.REQUIRES_HUMAN_LEGAL_REVIEW
        or review.lifecycle_status in {
            ReviewStatus.DRAFT,
            ReviewStatus.UNDER_REVIEW,
            ReviewStatus.NEEDS_INFORMATION,
            ReviewStatus.ARCHIVED,
        }
    ):
        return ReadinessStatus.NEEDS_HUMAN_REVIEW, ["The current review still requires a human review decision."]
    if review.missing_information:
        return ReadinessStatus.NEEDS_HUMAN_REVIEW, ["The current review still records missing information."]
    if any(run.result == RunResult.ERROR for run in runs):
        return ReadinessStatus.BLOCKED, ["A controlled test run has result error."]
    if any(run.result == RunResult.FAILED for run in runs):
        return ReadinessStatus.BLOCKED, ["A controlled test run failed."]
    if any(run.result == RunResult.BLOCKED for run in runs):
        return ReadinessStatus.BLOCKED, ["A controlled test run is blocked."]
    if any(run.result == RunResult.UNRESOLVED for run in runs):
        return ReadinessStatus.NEEDS_HUMAN_REVIEW, ["A controlled test run is unresolved."]
    missing = []
    if not cases:
        missing.append("no_test_cases")
    if not runs:
        missing.append("no_test_runs")
    run_cases = {run.case_id for run in runs}
    if any(case.case_id not in run_cases for case in cases):
        missing.append("test_case_not_run")
    if missing:
        return ReadinessStatus.INSUFFICIENT_EVIDENCE, missing
    return ReadinessStatus.READY_FOR_PROMOTION_REVIEW, [
        "The governance and controlled-testing checks are satisfied.",
        _LIMITATIONS_REMAIN,
    ]


def _blockers(target_id, review, runs) -> list[str]:
    reasons = []
    registry_id = None if review is None else review.registry_id
    for candidate in (target_id, registry_id):
        if candidate in NON_ENFORCEABLE_REGISTRY_IDS and NON_ENFORCEABLE_REGISTRY_IDS[candidate] not in reasons:
            reasons.append(NON_ENFORCEABLE_REGISTRY_IDS[candidate])
    if review is not None and (
        review.candidate_disposition == AuditDisposition.BLOCKED or review.lifecycle_status == ReviewStatus.REJECTED
    ):
        reasons.append("The current review is blocked or rejected.")
    if any(run.result == RunResult.ERROR for run in runs):
        reasons.append("A controlled test run has result error.")
    if any(run.result == RunResult.FAILED for run in runs):
        reasons.append("A controlled test run failed.")
    if any(run.result == RunResult.BLOCKED for run in runs):
        reasons.append("A controlled test run is blocked.")
    return reasons


def _unresolved_items(review, runs) -> list[str]:
    items = [] if review is None else list(review.missing_information)
    for run in runs:
        if run.result == RunResult.UNRESOLVED:
            items.extend(run.unresolved_reasons or [run.run_id])
    return _union([items])


def _snapshot(review, cases, runs) -> EvidenceSnapshot:
    ordered_runs = sorted(runs, key=lambda run: run.run_id)
    return EvidenceSnapshot(
        review_id=None if review is None else review.review_id,
        test_case_ids=sorted(case.case_id for case in cases),
        test_run_ids=[run.run_id for run in ordered_runs],
        run_results=[EvidenceRunSnapshot(run_id=run.run_id, result=run.result) for run in ordered_runs],
    )


def _limitations(previous, review, cases, runs) -> list[str]:
    groups = []
    if previous is not None:
        groups.append(previous.copied_limitations)
    if review is not None:
        groups.append(review.copied_limitations)
    groups.extend(case.known_limitations for case in sorted(cases, key=lambda case: case.case_id))
    groups.extend(run.copied_limitations for run in sorted(runs, key=lambda run: run.run_id))
    return _union(groups)


def _union(groups) -> list[str]:
    ordered = []
    seen = set()
    for group in groups:
        for item in group:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
    return ordered


def _same_evidence(previous: EvidenceSnapshot, current: EvidenceSnapshot) -> bool:
    return previous.review_id == current.review_id and set(previous.test_run_ids) == set(current.test_run_ids)


def _persist(root: Path, assessment: PromotionReadinessAssessment, event: PromotionAuditEvent) -> None:
    record_path = root / "assessments" / f"{assessment.assessment_id}.json"
    audit_path = root / "audit" / f"audit-{assessment.assessment_id}.json"
    _create_new(record_path, assessment.model_dump_json(indent=2) + "\n")
    try:
        _create_new(audit_path, event.model_dump_json(indent=2) + "\n")
    except PromotionRejected:
        raise
    index = _load_index(root)
    entries = [
        entry for entry in index.entries if entry.target_id != assessment.target_id
    ]
    entries.append(_IndexEntry(target_id=assessment.target_id, assessment_id=assessment.assessment_id))
    _write_index(root, _PromotionIndex(entries=entries))


def _current(root: Path, target_id: str) -> PromotionReadinessAssessment | None:
    for entry in _load_index(root).entries:
        if entry.target_id == target_id:
            path = root / "assessments" / f"{entry.assessment_id}.json"
            if not path.is_file():
                return None
            return PromotionReadinessAssessment.model_validate_json(path.read_text(encoding="utf-8"))
    return None


def _reject_synthetic(target_id: str, registry_id: str | None, root: Path) -> None:
    if SYNTHETIC_REGISTRY_ID not in {target_id, registry_id}:
        return
    default = default_promotion_root().resolve()
    if root == default or default in root.parents:
        raise PromotionRejected("A synthetic provision cannot enter the production promotion store.")


def _validate_token(value: str, label: str) -> None:
    if not _TOKEN.fullmatch(value):
        raise PromotionRejected(f"The {label} contains characters that are not allowed.")


def _load_index(root: Path) -> _PromotionIndex:
    path = root / "promotion_index.json"
    if not path.is_file():
        return _PromotionIndex()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        entries = payload.get("entries", [])
        seen = set()
        for entry in entries:
            target_id = entry.get("target_id")
            if target_id in seen:
                raise PromotionRejected(f"More than one current assessment is indexed for {target_id}.")
            seen.add(target_id)
        return _PromotionIndex.model_validate(payload)
    except PromotionRejected:
        raise
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise PromotionRejected("The promotion index could not be read.") from error


def _write_index(root: Path, index: _PromotionIndex) -> None:
    seen = set()
    for entry in index.entries:
        if entry.target_id in seen:
            raise PromotionRejected(f"More than one current assessment is indexed for {entry.target_id}.")
        seen.add(entry.target_id)
    path = root / "promotion_index.json"
    temporary = root / "promotion_index.json.tmp"
    temporary.write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _create_new(path: Path, text: str) -> None:
    _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise PromotionRejected(f"{path.name} already exists and cannot be edited.") from error


def _root(promotion_root: Path | None) -> Path:
    root = Path(promotion_root) if promotion_root is not None else default_promotion_root()
    resolved = _guard(root)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _guard(path: Path) -> Path:
    resolved = path.resolve()
    for protected in _protected_roots():
        protected_resolved = protected.resolve()
        if resolved == protected_resolved or protected_resolved in resolved.parents:
            raise PromotionRejected("Promotion assessments cannot be written into a regulatory, review, or testing store.")
    return resolved


def _protected_roots() -> tuple[Path, ...]:
    return (
        project_root() / "data" / "verified_provisions",
        default_curated_legal_path(),
        default_curated_rule_packet_path(),
        project_root() / "data" / "rule_reviews",
        default_testing_root(),
    )
