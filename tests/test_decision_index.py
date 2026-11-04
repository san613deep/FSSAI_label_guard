"""The index names one current decision. Older decision files stay unchanged."""

import json

import pytest
from pydantic import ValidationError

from modules.compliance_engine.decision_index import current_decision, load_index
from modules.compliance_engine.legal_decisions import (
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
    load_decision,
    record_decision,
)
from modules.knowledge_base.provision_registry import project_root


FIXTURE = project_root() / "tests" / "fixtures" / "curated_legal"


def _decision(decision_id, **overrides):
    registry_id = overrides.pop("registry_id", SYNTHETIC_REGISTRY_ID)
    values = {
        "decision_id": decision_id,
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "decision_status": DecisionStatus.ACCEPTED,
        "decision_type": DecisionType.EVIDENCE_REVIEW,
        "reviewer": "test-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": f"Recorded {decision_id}.",
        "source_evidence": [SourceEvidence(
            evidence_role=EvidenceRole.ORIGINAL_GAZETTE,
            registry_id=registry_id,
            source_document_id="test-gazette",
            page_start=1,
            page_end=1,
        )],
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def test_fixture_index_resolves_the_current_synthetic_decision():
    decision = current_decision(SYNTHETIC_REGISTRY_ID, FIXTURE)
    assert decision is not None
    assert decision.decision_id == "decision-synthetic-0001"
    prior = load_decision(FIXTURE / "decisions" / "decision-synthetic-prior.json")
    assert prior.decision_status == DecisionStatus.ACCEPTED
    assert prior.decision_id != decision.decision_id


def test_supersession_keeps_the_prior_file_and_moves_the_index(tmp_path):
    prior = record_decision(tmp_path, _decision("decision-a", reviewed_at="2026-11-03T00:00:00Z"))
    prior_bytes = prior.read_bytes()
    record_decision(tmp_path, _decision(
        "decision-b",
        reviewed_at="2026-11-04T00:00:00Z",
        superseded_decision_id="decision-a",
        eligible_for_assessment=True,
        finding_permitted=True,
        audit_notes="Test-only condition. The required fact is resolved for this fixture.",
    ))
    assert prior.read_bytes() == prior_bytes
    assert load_decision(prior).decision_status == DecisionStatus.ACCEPTED
    current = current_decision(SYNTHETIC_REGISTRY_ID, tmp_path)
    assert current.decision_id == "decision-b"
    assert current.superseded_decision_id == "decision-a"
    assert current_decision("provision:missing:0001", tmp_path) is None
    audit = json.loads((tmp_path / "audit" / "audit-decision-b.json").read_text(encoding="utf-8"))
    assert audit["event_type"] == "decision_superseded"
    assert audit["prior_decision_id"] == "decision-a"


def test_a_superseded_index_entry_is_not_current(tmp_path):
    record_decision(tmp_path, _decision("decision-a"))
    record_decision(tmp_path, _decision(
        "decision-b",
        superseded_decision_id="decision-a",
    ))
    index_path = tmp_path / "decision_index.json"
    index_path.write_text(json.dumps({
        "entries": [{"registry_id": SYNTHETIC_REGISTRY_ID, "decision_id": "decision-a"}],
    }), encoding="utf-8")
    assert current_decision(SYNTHETIC_REGISTRY_ID, tmp_path) is None


def test_two_current_entries_for_one_provision_fail(tmp_path):
    path = tmp_path / "decision_index.json"
    path.write_text(json.dumps({
        "entries": [
            {"registry_id": SYNTHETIC_REGISTRY_ID, "decision_id": "decision-a"},
            {"registry_id": SYNTHETIC_REGISTRY_ID, "decision_id": "decision-b"},
        ],
    }), encoding="utf-8")
    with pytest.raises(ValidationError, match="More than one current decision"):
        load_index(tmp_path)


def test_a_missing_decision_file_returns_none(tmp_path):
    (tmp_path / "decision_index.json").write_text(json.dumps({
        "entries": [{"registry_id": SYNTHETIC_REGISTRY_ID, "decision_id": "decision-missing"}],
    }), encoding="utf-8")
    assert current_decision(SYNTHETIC_REGISTRY_ID, tmp_path) is None
