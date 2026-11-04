"""Controlled testing for a rule that is approved for testing.

A passing run means the observed outcome matched the expected outcome.
It does not verify a provision, permit a finding, or enable a production packet.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.knowledge_base.provision_registry import project_root
from shared.schemas import ExtractedLabel

from .fact_resolution import resolve_label_facts
from .legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    default_curated_legal_path,
)
from .rule_candidates import default_curated_rule_packet_path
from .rule_fact_requirements import resolve_rule_facts
from .rule_onboarding import AuditDisposition
from .rule_packets import RulePacket
from .rule_reviews import ReviewStatus, ReviewTargetKind, get_current_review
from .rules import canonical_category


_TOKEN = re.compile(r"^[A-Za-z0-9._:-]+$")
_CONDITIONS = {"fact_status_is", "fact_value_equals"}
_TESTING_EVIDENCE = {"testing evidence available", "no testing evidence"}


class TestRejected(ValueError):
    """The test case or run could not be stored."""


class TestNotFound(LookupError):
    """No test case or run file exists for this id."""


class ExpectedOutcome(str, Enum):
    MATCH = "match"
    NO_MATCH = "no_match"
    UNRESOLVED = "unresolved"
    BLOCKED = "blocked"


class ObservedOutcome(str, Enum):
    MATCH = "match"
    NO_MATCH = "no_match"
    UNRESOLVED = "unresolved"
    BLOCKED = "blocked"


class RunResult(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNRESOLVED = "unresolved"
    ERROR = "error"


class FixtureKind(str, Enum):
    CONTROLLED = "controlled"
    SYNTHETIC = "synthetic"


class RuleTestCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    fixture_kind: FixtureKind
    target_kind: ReviewTargetKind
    target_id: str
    registry_id: str
    rule_id: str | None = None
    packet_id: str | None = None
    label: ExtractedLabel
    extraction_data: dict | None = None
    proposal: RulePacket | None = None
    expected_outcome: ExpectedOutcome
    expected_reason: str
    known_limitations: list[str] = Field(default_factory=list)
    created_by: str
    created_at: str


class RuleTestRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    case_id: str
    target_id: str
    registry_id: str
    review_id: str
    review_status: ReviewStatus
    executed_at: str
    observed_outcome: ObservedOutcome | None = None
    expected_outcome: ExpectedOutcome
    result: RunResult
    expectation_met: bool
    reasons: list[str] = Field(default_factory=list)
    unresolved_reasons: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    copied_limitations: list[str] = Field(default_factory=list)
    source_label_id: str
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
        if self.result == RunResult.ERROR:
            if self.observed_outcome is not None or self.expectation_met:
                raise ValueError("An error run has no observed outcome and does not meet the expectation.")
        elif self.observed_outcome is None:
            raise ValueError("A scored run needs an observed outcome.")
        return self


class TestAuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    action: str
    case_id: str
    run_id: str | None = None
    actor: str
    recorded_at: str
    reason: str


class ValidationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    review_status: ReviewStatus | None = None
    review_id: str | None = None
    case_count: int = 0
    passed_count: int = 0
    failed_count: int = 0
    blocked_count: int = 0
    unresolved_count: int = 0
    error_count: int = 0
    limitations: list[str] = Field(default_factory=list)
    testing_evidence: str = "no testing evidence"
    eligible_for_assessment: bool = False
    finding_permitted: bool = False
    production_enabled: bool = False

    @model_validator(mode="after")
    def permissions_stay_closed(self):
        self.eligible_for_assessment = False
        self.finding_permitted = False
        self.production_enabled = False
        if self.testing_evidence not in _TESTING_EVIDENCE:
            raise ValueError("The testing evidence phrase is not recognized.")
        return self


class _TestIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cases: list[str] = Field(default_factory=list)
    runs: list[str] = Field(default_factory=list)


def default_testing_root() -> Path:
    return project_root() / "data" / "rule_testing"


def record_rule_test_case(
    case: RuleTestCase,
    *,
    testing_root: Path | None = None,
    reviews_root: Path | None = None,
) -> RuleTestCase:
    """Store one immutable test case after the current review is accepted for testing."""
    root = _root(testing_root)
    review = _accepted_review(case, reviews_root)
    _validate_case(case, review, root)
    event = TestAuditEvent(
        event_id=f"audit-{case.case_id}",
        action="case_recorded",
        case_id=case.case_id,
        actor=case.created_by,
        recorded_at=case.created_at,
        reason=case.expected_reason,
    )
    _persist(
        root,
        root / "test_cases" / f"{case.case_id}.json",
        case.model_dump_json(indent=2) + "\n",
        root / "audit" / f"audit-{case.case_id}.json",
        event.model_dump_json(indent=2) + "\n",
        case_id=case.case_id,
    )
    return case


def run_rule_test_case(
    case_id: str,
    run_id: str,
    *,
    testing_root: Path | None = None,
    reviews_root: Path | None = None,
) -> RuleTestRun:
    """Score one stored case into a new run. An existing run file is not edited."""
    root = _root(testing_root)
    case = get_rule_test_case(case_id, testing_root=root)
    review = _accepted_review(case, reviews_root)
    _validate_case(case, review, root)
    _validate_token(run_id, "run id")
    run_path = root / "test_runs" / f"{run_id}.json"
    audit_path = root / "audit" / f"audit-{run_id}.json"
    if run_path.exists() or audit_path.exists():
        raise TestRejected(f"{run_id} already exists and cannot be edited.")
    try:
        observed, reasons, unresolved, blocking = _classify_observation(case)
    except TestRejected:
        raise
    except Exception as error:
        message = f"{type(error).__name__}: {error}"
        run = _run_record(
            case,
            review,
            run_id,
            observed=None,
            result=RunResult.ERROR,
            expectation_met=False,
            reasons=[message],
            unresolved=[],
            blocking=[],
        )
        return _store_run(root, run)
    result, met = _score(observed, case.expected_outcome)
    run = _run_record(
        case,
        review,
        run_id,
        observed=observed,
        result=result,
        expectation_met=met,
        reasons=reasons,
        unresolved=unresolved,
        blocking=blocking,
    )
    return _store_run(root, run)


def run_rule_test_suite(
    target_id: str,
    run_ids: dict[str, str],
    *,
    testing_root: Path | None = None,
    reviews_root: Path | None = None,
) -> list[RuleTestRun]:
    """Run every stored case for one target. Each run id is new."""
    root = _root(testing_root)
    cases = list_rule_test_cases(target_id, testing_root=root)
    if not cases:
        raise TestRejected(f"No stored test cases exist for {target_id}.")
    case_ids = {case.case_id for case in cases}
    if set(run_ids) != case_ids:
        raise TestRejected("The suite run ids must match the stored cases.")
    chosen = [run_ids[case.case_id] for case in cases]
    if len(chosen) != len(set(chosen)):
        raise TestRejected("Each suite run needs its own id.")
    for run_id in chosen:
        _validate_token(run_id, "run id")
        if (root / "test_runs" / f"{run_id}.json").exists() or (root / "audit" / f"audit-{run_id}.json").exists():
            raise TestRejected(f"{run_id} already exists and cannot be edited.")
    return [
        run_rule_test_case(case.case_id, run_ids[case.case_id], testing_root=root, reviews_root=reviews_root)
        for case in cases
    ]


def get_rule_test_case(case_id: str, *, testing_root: Path | None = None) -> RuleTestCase:
    """Load one stored test case."""
    path = _root(testing_root) / "test_cases" / f"{case_id}.json"
    if not path.is_file():
        raise TestNotFound(f"Test case {case_id} was not found.")
    return RuleTestCase.model_validate_json(path.read_text(encoding="utf-8"))


def list_rule_test_cases(
    target_id: str | None = None,
    *,
    testing_root: Path | None = None,
) -> list[RuleTestCase]:
    """Return stored test cases, optionally limited to one target."""
    root = _root(testing_root)
    _load_index(root)
    directory = root / "test_cases"
    if not directory.is_dir():
        return []
    cases = [
        RuleTestCase.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]
    if target_id is not None:
        cases = [case for case in cases if case.target_id == target_id]
    return sorted(cases, key=lambda case: case.case_id)


def get_rule_test_run(run_id: str, *, testing_root: Path | None = None) -> RuleTestRun:
    """Load one stored test run."""
    path = _root(testing_root) / "test_runs" / f"{run_id}.json"
    if not path.is_file():
        raise TestNotFound(f"Test run {run_id} was not found.")
    return RuleTestRun.model_validate_json(path.read_text(encoding="utf-8"))


def list_rule_test_runs(
    case_id: str | None = None,
    target_id: str | None = None,
    *,
    testing_root: Path | None = None,
) -> list[RuleTestRun]:
    """Return stored runs, optionally limited to one case or target."""
    root = _root(testing_root)
    _load_index(root)
    directory = root / "test_runs"
    if not directory.is_dir():
        return []
    runs = [
        RuleTestRun.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]
    if case_id is not None:
        runs = [run for run in runs if run.case_id == case_id]
    if target_id is not None:
        runs = [run for run in runs if run.target_id == target_id]
    return sorted(runs, key=lambda run: run.run_id)


def get_validation_summary(
    target_id: str,
    *,
    testing_root: Path | None = None,
    reviews_root: Path | None = None,
) -> ValidationSummary:
    """Count stored runs. A count does not make the target ready for production."""
    cases = list_rule_test_cases(target_id, testing_root=testing_root)
    runs = list_rule_test_runs(target_id=target_id, testing_root=testing_root)
    review = get_current_review(target_id, reviews_root=reviews_root)
    return ValidationSummary(
        target_id=target_id,
        review_status=None if review is None else review.lifecycle_status,
        review_id=None if review is None else review.review_id,
        case_count=len(cases),
        passed_count=sum(run.result == RunResult.PASSED for run in runs),
        failed_count=sum(run.result == RunResult.FAILED for run in runs),
        blocked_count=sum(run.result == RunResult.BLOCKED for run in runs),
        unresolved_count=sum(run.result == RunResult.UNRESOLVED for run in runs),
        error_count=sum(run.result == RunResult.ERROR for run in runs),
        limitations=[] if review is None else list(review.copied_limitations),
        testing_evidence="testing evidence available" if runs else "no testing evidence",
    )


def _classify_observation(
    case: RuleTestCase,
) -> tuple[ObservedOutcome, list[str], list[str], list[str]]:
    proposal = case.proposal
    if proposal is not None and proposal.condition is not None:
        kind = proposal.condition.condition_kind
        if kind not in _CONDITIONS:
            reason = f"Module 9 does not support condition type '{kind}'."
            return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    if proposal is not None and (proposal.human_review_required or _human_blocker(proposal)):
        reason = "The proposal requires human review."
        return ObservedOutcome.BLOCKED, [reason], [], [reason]
    if proposal is None or proposal.condition is None:
        reason = "No controlled condition is available."
        return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    category, category_known = _category(case.label)
    applicable = proposal.applicability.applicable_categories
    if applicable and not category_known:
        reason = "The product category is unknown."
        return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    if applicable and category not in applicable:
        reason = "The product category is outside this proposal's scope."
        return ObservedOutcome.NO_MATCH, [reason], [], []
    resolution = resolve_label_facts(case.label, case.extraction_data)
    facts = resolve_rule_facts(proposal.required_facts, resolution, category)
    blocked_fact = next((item for item in facts if item.blocking_reason), None)
    if blocked_fact is not None:
        reason = blocked_fact.blocking_reason or "A required fact is unresolved."
        return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    if _unresolved_exemption(proposal):
        reason = "A proposal exemption, proviso, or dependency is unresolved."
        return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    condition = proposal.condition
    match = next((item for item in facts if item.fact_name == condition.fact_name), None)
    if match is None:
        reason = "The condition fact is not resolved."
        return ObservedOutcome.UNRESOLVED, [reason], [reason], []
    if condition.condition_kind == "fact_status_is":
        agreed = match.state == condition.expected_status
    else:
        agreed = str(match.value) == condition.expected_value
    if agreed:
        return ObservedOutcome.MATCH, ["The controlled condition matched."], [], []
    return ObservedOutcome.NO_MATCH, ["The controlled condition did not match."], [], []


def _score(observed: ObservedOutcome, expected: ExpectedOutcome) -> tuple[RunResult, bool]:
    if observed in {ObservedOutcome.MATCH, ObservedOutcome.NO_MATCH}:
        met = observed.value == expected.value
        return (RunResult.PASSED if met else RunResult.FAILED), met
    if observed == ObservedOutcome.UNRESOLVED:
        return RunResult.UNRESOLVED, expected == ExpectedOutcome.UNRESOLVED
    return RunResult.BLOCKED, expected == ExpectedOutcome.BLOCKED


def _accepted_review(case: RuleTestCase, reviews_root: Path | None):
    review = get_current_review(case.target_id, reviews_root=reviews_root)
    if review is None:
        raise TestRejected(f"No current review exists for {case.target_id}.")
    if review.lifecycle_status != ReviewStatus.APPROVED_FOR_TESTING:
        raise TestRejected("The current review is not approved for testing.")
    if review.candidate_disposition != AuditDisposition.SUITABLE_FOR_FURTHER_REVIEW:
        raise TestRejected("The stored candidate disposition is not suitable for testing.")
    if case.registry_id in NON_ENFORCEABLE_REGISTRY_IDS or review.registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        raise TestRejected("This provision is non-enforceable and cannot enter rule testing.")
    if case.target_kind != review.target_kind:
        raise TestRejected("The test target kind does not match the current review.")
    if case.target_kind == ReviewTargetKind.CANDIDATE:
        if not (case.target_id == case.registry_id == review.target_id == review.registry_id):
            raise TestRejected("A candidate test must use the reviewed registry id.")
    elif case.target_kind == ReviewTargetKind.PACKET:
        if not (case.target_id == case.packet_id == review.target_id == review.packet_id):
            raise TestRejected("A packet test must use the reviewed packet id.")
        if case.registry_id != review.registry_id:
            raise TestRejected("A packet test must use the reviewed registry id.")
    else:
        raise TestRejected("The test target kind is not supported.")
    missing = [item for item in review.copied_limitations if item not in case.known_limitations]
    if missing:
        raise TestRejected("A test case cannot drop copied limitations.")
    proposal = case.proposal
    if proposal is not None:
        if proposal.registry_id != case.registry_id:
            raise TestRejected("The proposal must use the reviewed registry id.")
        if proposal.eligible_for_assessment or proposal.finding_permitted:
            raise TestRejected("A test proposal cannot enable assessment or a finding.")
    return review


def _validate_case(case: RuleTestCase, review, root: Path) -> None:
    del review
    _validate_token(case.case_id, "case id")
    if not case.created_by.strip() or not case.created_at.strip() or not case.expected_reason.strip():
        raise TestRejected("A test case needs a creator, timestamp, and expected reason.")
    synthetic = case.registry_id == SYNTHETIC_REGISTRY_ID
    default_root = default_testing_root().resolve()
    in_production_store = root == default_root or default_root in root.parents
    if case.fixture_kind == FixtureKind.SYNTHETIC:
        if not synthetic:
            raise TestRejected("A synthetic fixture must use the synthetic registry id.")
        if in_production_store:
            raise TestRejected("A synthetic fixture cannot enter the production testing store.")
    elif synthetic:
        raise TestRejected("A controlled test cannot use the synthetic registry id.")


def _run_record(case, review, run_id, *, observed, result, expectation_met, reasons, unresolved, blocking) -> RuleTestRun:
    return RuleTestRun(
        run_id=run_id,
        case_id=case.case_id,
        target_id=case.target_id,
        registry_id=case.registry_id,
        review_id=review.review_id,
        review_status=review.lifecycle_status,
        executed_at=_now(),
        observed_outcome=observed,
        expected_outcome=case.expected_outcome,
        result=result,
        expectation_met=expectation_met,
        reasons=reasons,
        unresolved_reasons=unresolved,
        blocking_reasons=blocking,
        copied_limitations=list(review.copied_limitations),
        source_label_id=case.label.label_id,
    )


def _store_run(root: Path, run: RuleTestRun) -> RuleTestRun:
    event = TestAuditEvent(
        event_id=f"audit-{run.run_id}",
        action="run_recorded",
        case_id=run.case_id,
        run_id=run.run_id,
        actor=run.review_id,
        recorded_at=run.executed_at,
        reason=run.reasons[0] if run.reasons else run.result.value,
    )
    _persist(
        root,
        root / "test_runs" / f"{run.run_id}.json",
        run.model_dump_json(indent=2) + "\n",
        root / "audit" / f"audit-{run.run_id}.json",
        event.model_dump_json(indent=2) + "\n",
        run_id=run.run_id,
    )
    return run


def _persist(root: Path, record_path: Path, record_text: str, audit_path: Path, audit_text: str, *, case_id: str | None = None, run_id: str | None = None) -> None:
    _create_new(record_path, record_text)
    try:
        _create_new(audit_path, audit_text)
    except TestRejected:
        raise
    index = _load_index(root)
    if case_id is not None:
        index.cases.append(case_id)
    if run_id is not None:
        index.runs.append(run_id)
    _write_index(root, index)


def _human_blocker(proposal: RulePacket) -> bool:
    return any(
        blocker.requires_human_review and blocker.resolution_status.value == "unresolved"
        for blocker in proposal.blockers
    )


def _unresolved_exemption(proposal: RulePacket) -> bool:
    rows = [
        item for item in [*proposal.exemptions, *proposal.related_context]
        if item.reference_role.value in {"exemption", "proviso", "dependency"}
    ]
    return any(item.resolution_status.value == "unresolved" for item in rows)


def _category(label: ExtractedLabel) -> tuple[str | None, bool]:
    category = canonical_category(label.product_category)
    return category, category is not None


def _validate_token(value: str, label: str) -> None:
    if not _TOKEN.fullmatch(value):
        raise TestRejected(f"The {label} contains characters that are not allowed.")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_index(root: Path) -> _TestIndex:
    path = root / "test_index.json"
    if not path.is_file():
        return _TestIndex()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        cases = payload.get("cases", [])
        runs = payload.get("runs", [])
        if len(cases) != len(set(cases)) or len(runs) != len(set(runs)):
            raise TestRejected("The test index has a duplicate id.")
        return _TestIndex.model_validate(payload)
    except TestRejected:
        raise
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise TestRejected("The test index could not be read.") from error


def _write_index(root: Path, index: _TestIndex) -> None:
    if len(index.cases) != len(set(index.cases)) or len(index.runs) != len(set(index.runs)):
        raise TestRejected("The test index has a duplicate id.")
    path = root / "test_index.json"
    temporary = root / "test_index.json.tmp"
    temporary.write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _create_new(path: Path, text: str) -> None:
    _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise TestRejected(f"{path.name} already exists and cannot be edited.") from error


def _root(testing_root: Path | None) -> Path:
    root = Path(testing_root) if testing_root is not None else default_testing_root()
    resolved = _guard(root)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _guard(path: Path) -> Path:
    resolved = path.resolve()
    for protected in _protected_roots():
        protected_resolved = protected.resolve()
        if resolved == protected_resolved or protected_resolved in resolved.parents:
            raise TestRejected("Rule testing cannot be written into a regulatory or review store.")
    return resolved


def _protected_roots() -> tuple[Path, ...]:
    return (
        project_root() / "data" / "verified_provisions",
        default_curated_legal_path(),
        default_curated_rule_packet_path(),
        project_root() / "data" / "rule_reviews",
    )
