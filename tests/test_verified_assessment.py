"""Verified assessment keeps the Module 3.8 result and creates no finding."""

import json

from shared.schemas import ComplianceFinding, ExtractedLabel
from modules.compliance_engine.assessment import ASSESSMENT_VERSION, run_compliance_assessment
from modules.compliance_engine.deficiency_rules import DEFICIENCY_RULES
from modules.compliance_engine.legal_decisions import (
    NON_ENFORCEABLE_REGISTRY_IDS,
    SYNTHETIC_REGISTRY_ID,
    DecisionStatus,
    DecisionType,
    EvidenceRole,
    ReviewerDecision,
    SourceEvidence,
    default_curated_legal_path,
    record_decision,
)
from modules.compliance_engine.verified_assessment import run_verified_assessment
from modules.knowledge_base.provision_registry import default_output_dir, project_root


FIXTURE = project_root() / "tests" / "fixtures" / "curated_legal"


def _label():
    return ExtractedLabel(label_id="LABEL-M4", file_name="sample.pdf", product_name="Daily Nutrient Capsules")


def _decision(decision_id, registry_id, **overrides):
    values = {
        "decision_id": decision_id,
        "registry_id": registry_id,
        "original_provision_id": registry_id.removeprefix("provision:"),
        "decision_status": DecisionStatus.ACCEPTED,
        "decision_type": DecisionType.ASSESSMENT_ELIGIBILITY,
        "reviewer": "test-reviewer",
        "reviewed_at": "2026-11-04T00:00:00Z",
        "reason": f"Review of {registry_id}.",
        "source_evidence": [SourceEvidence(
            evidence_role=EvidenceRole.ORIGINAL_GAZETTE,
            registry_id=registry_id,
            source_document_id="test-gazette",
            page_start=1,
            page_end=1,
        )],
        "eligible_for_assessment": True,
        "finding_permitted": True,
        "audit_notes": "Test-only condition. The required fact is resolved for this fixture.",
    }
    values.update(overrides)
    return ReviewerDecision(**values)


def test_fixture_permission_creates_no_finding_and_preserves_module3():
    summary = (default_output_dir() / "registry_summary.json").read_bytes()
    label = _label()
    verified = run_verified_assessment(label, curated_legal_path=FIXTURE)
    module3 = run_compliance_assessment(label)
    synthetic = next(item for item in verified.gate_results if item.registry_id == SYNTHETIC_REGISTRY_ID)
    assert synthetic.finding_permitted is True
    assert synthetic.decision_id == "decision-synthetic-0001"
    assert synthetic.evidence_available is True
    assert any(item.evidence_role == EvidenceRole.ORIGINAL_GAZETTE for item in verified.decisions[0].source_evidence)
    assert verified.decisions[0].reviewer == "fixture-reviewer"
    assert verified.decisions[0].reviewed_at == "2026-11-04T00:00:00Z"
    assert any("does not create a compliance finding" in reason for reason in synthetic.reasons)
    assert verified.violation_findings == []
    assert all(not isinstance(item, ComplianceFinding) for item in verified.violation_findings)
    assert module3.assessment_version == ASSESSMENT_VERSION == "3.8"
    assert module3.violation_findings == []
    assert verified.module3.model_dump() == module3.model_dump()
    assert any("was not marked verified" in item for item in verified.limitations)
    assert (default_output_dir() / "registry_summary.json").read_bytes() == summary
    assert list((default_curated_legal_path() / "decisions").glob("*.json")) == []


def test_planted_production_decisions_remain_non_enforceable(tmp_path):
    for registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        record_decision(tmp_path, _decision(f"decision-{registry_id[-4:]}", registry_id))
    record_decision(tmp_path, _decision("decision-synthetic-0001", SYNTHETIC_REGISTRY_ID))
    index = json.loads((tmp_path / "decision_index.json").read_text(encoding="utf-8"))
    index["entries"].append({
        "registry_id": "provision:test-missing-file:0001",
        "decision_id": "decision-missing-file",
    })
    (tmp_path / "decision_index.json").write_text(json.dumps(index), encoding="utf-8")
    (tmp_path / "non_enforceable_provisions.json").write_text(
        (default_curated_legal_path() / "non_enforceable_provisions.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    verified = run_verified_assessment(_label(), curated_legal_path=tmp_path)
    by_id = {item.registry_id: item for item in verified.gate_results}
    assert by_id[SYNTHETIC_REGISTRY_ID].finding_permitted is True
    for registry_id in NON_ENFORCEABLE_REGISTRY_IDS:
        assert by_id[registry_id].finding_permitted is False
        assert NON_ENFORCEABLE_REGISTRY_IDS[registry_id] in by_id[registry_id].reasons
    missing = next(item for item in verified.gate_results if item.decision_id is None)
    assert missing.reviewer_decision_available is False
    assert verified.violation_findings == []
    assert verified.module3.assessment_version == "3.8"
    assert verified.module3.violation_findings == []
    assert enabled_findings(DEFICIENCY_RULES) == []


def enabled_findings(rules):
    return [rule.rule_id for rule in rules if rule.enabled or rule.finding_permitted]
