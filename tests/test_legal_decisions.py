"""Reviewer decisions stay outside the evidence registry and cannot be edited in place."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.compliance_engine.legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
    default_curated_legal_path,
    load_decision,
    non_enforceable_reasons,
    record_decision,
)
from modules.knowledge_base.provision_registry import default_output_dir, project_root


FIXTURE = project_root() / "tests" / "fixtures" / "curated_legal"


def _decision(**overrides):
    registry_id = overrides.pop("registry_id", SYNTHETIC_REGISTRY_ID)
    values = {
        "decision_id": "decision-synthetic-0001",
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "decision_status": DecisionStatus.ACCEPTED,
        "decision_type": DecisionType.ASSESSMENT_ELIGIBILITY,
        "reviewer": "test-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": "Synthetic fixture for the verification gates.",
        "source_evidence": [SourceEvidence(
            evidence_role=EvidenceRole.ORIGINAL_GAZETTE,
            registry_id=registry_id,
            source_document_id="test-gazette",
            page_start=1,
            page_end=1,
        )],
        "audit_notes": "Test-only condition. The required fact is resolved for this fixture.",
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def test_fixture_decision_loads_without_changing_the_registry():
    summary = (default_output_dir() / "registry_summary.json").read_bytes()
    decision = load_decision(FIXTURE / "decisions" / "decision-synthetic-0001.json")
    assert decision.registry_id == SYNTHETIC_REGISTRY_ID
    assert decision.decision_status == DecisionStatus.ACCEPTED
    assert decision.eligible_for_assessment is True
    assert decision.finding_permitted is True
    assert decision.reviewer == "fixture-reviewer"
    assert decision.reviewed_at == "2026-11-04T00:00:00Z"
    assert decision.source_evidence[0].evidence_role == EvidenceRole.ORIGINAL_GAZETTE
    assert (default_output_dir() / "registry_summary.json").read_bytes() == summary


def test_status_values_are_controlled_and_verified_is_rejected(tmp_path):
    allowed = {item.value for item in DecisionStatus}
    assert allowed == {
        "pending_review",
        "accepted",
        "rejected",
        "superseded",
        "needs_additional_review",
    }
    with pytest.raises(ValidationError):
        _decision(decision_status="verified")
    payload = _decision().model_dump(mode="json")
    payload["verified"] = True
    path = tmp_path / "verified.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="verified"):
        load_decision(path)


def test_registry_id_must_match_the_original_provision():
    with pytest.raises(ValidationError):
        _decision(original_provision_id="some-other-provision:0001")


def test_accepted_does_not_imply_eligibility_or_a_finding():
    decision = _decision(eligible_for_assessment=False, finding_permitted=False)
    assert decision.decision_status == DecisionStatus.ACCEPTED
    assert decision.eligible_for_assessment is False
    assert decision.finding_permitted is False
    untouched = ReviewerDecision(
        decision_id="decision-defaults",
        registry_id="provision:test-defaults:0001",
        original_provision_id="test-defaults:0001",
        decision_status=DecisionStatus.ACCEPTED,
        decision_type=DecisionType.EVIDENCE_REVIEW,
        reviewer="test-reviewer",
        reviewed_at="2026-11-04T00:00:00Z",
        reason="Defaults stay closed.",
    )
    assert untouched.eligible_for_assessment is False
    assert untouched.finding_permitted is False


def test_production_store_starts_empty_and_keeps_three_clauses_closed():
    root = default_curated_legal_path()
    index = json.loads((root / "decision_index.json").read_text(encoding="utf-8"))
    assert index["entries"] == []
    assert list((root / "decisions").glob("*.json")) == []
    listed = {
        item["registry_id"]
        for item in json.loads((root / "non_enforceable_provisions.json").read_text(encoding="utf-8"))["provisions"]
    }
    assert set(NON_ENFORCEABLE_REGISTRY_IDS) <= listed


def test_missing_non_enforceable_file_still_blocks_the_three_clauses(tmp_path):
    reasons = non_enforceable_reasons(tmp_path)
    assert set(NON_ENFORCEABLE_REGISTRY_IDS) <= set(reasons)


def test_synthetic_decision_cannot_enter_the_production_store():
    with pytest.raises(ValueError, match="synthetic"):
        record_decision(default_curated_legal_path(), _decision())
    assert list((default_curated_legal_path() / "decisions").glob("*.json")) == []


def test_decisions_cannot_be_written_into_the_evidence_registry(tmp_path):
    with pytest.raises(ValueError, match="evidence registry"):
        record_decision(default_output_dir(), _decision())
    nested = default_output_dir() / "curated_legal"
    with pytest.raises(ValueError, match="evidence registry"):
        record_decision(nested, _decision())
    assert not list(default_output_dir().glob("decision-*.json"))


def test_an_existing_decision_file_is_not_rewritten(tmp_path):
    first = record_decision(tmp_path, _decision())
    original = first.read_bytes()
    with pytest.raises(FileExistsError):
        record_decision(tmp_path, _decision(reason="A later edit that must not replace the file."))
    assert first.read_bytes() == original
    assert json.loads(first.read_text(encoding="utf-8"))["reason"].startswith("Synthetic fixture")
