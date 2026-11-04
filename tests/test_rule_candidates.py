"""Candidate discovery reads provision records and does not make them enforceable."""

from modules.compliance_engine.legal_decisions import NON_ENFORCEABLE_REGISTRY_IDS
from modules.compliance_engine.rule_candidates import (
    CandidateStatus,
    discover_rule_candidates,
    load_candidate_context,
)
from modules.knowledge_base.provision_registry import default_output_dir
from modules.knowledge_base.retrieval import load_index


def _record(**overrides):
    values = {
        "registry_id": "provision:test-gazette:0001",
        "original_provision_id": "test-gazette:0001",
        "source_document_id": "test-gazette",
        "provision_number": "1",
        "text": "A gazette provision.",
        "evidence_type": "gazette_provision",
        "is_reference_evidence": False,
        "legal_verification": "not_verified",
        "conflicts": [],
        "related_amendments": [],
        "unresolved_status": None,
        "parent_provision_id": "test-gazette:0000",
    }
    values.update(overrides)
    return values


def test_structural_classification_stays_unenforced():
    records = [
        _record(),
        _record(
            registry_id="provision:test-compendium:0001",
            original_provision_id="test-compendium:0001",
            evidence_type="compendium_reference",
            is_reference_evidence=True,
        ),
        _record(registry_id="provision:test-conflict:0001", conflicts=["kept"]),
        _record(registry_id="provision:test-empty:0001", text="  "),
    ]
    found = {item.registry_id: item for item in discover_rule_candidates(records, {})}
    gazette = found["provision:test-gazette:0001"]
    assert gazette.candidate_status == CandidateStatus.CANDIDATE_FOR_REVIEW
    assert gazette.legal_verification == "not_verified"
    assert gazette.evidence_availability == "gazette_provision"
    assert gazette.related_provisions == []
    assert gazette.enforceable is False
    assert gazette.finding_permitted is False
    assert found["provision:test-compendium:0001"].candidate_status == CandidateStatus.HUMAN_REVIEW_ONLY
    assert found["provision:test-conflict:0001"].candidate_status == CandidateStatus.REQUIRES_RELATED_PROVISIONS
    assert found["provision:test-empty:0001"].candidate_status == CandidateStatus.NOT_SUITABLE_FOR_AUTOMATION


def test_production_clauses_remain_candidates_and_unenforced():
    summary = (default_output_dir() / "registry_summary.json").read_bytes()
    index = load_index(default_output_dir())
    records = [index.get(registry_id) for registry_id in NON_ENFORCEABLE_REGISTRY_IDS]
    found = {item.registry_id: item for item in discover_rule_candidates(records, load_candidate_context())}
    food = "provision:fssai-labelling-display-original:0369"
    ingredients = "provision:fssai-labelling-display-original:0373"
    nutrition = "provision:fssai-labelling-display-original:0434"
    assert found[food].candidate_status == CandidateStatus.REQUIRES_ADDITIONAL_FACTS
    assert found[food].required_facts == ["product_name", "true_nature", "front_of_pack"]
    assert found[ingredients].candidate_status == CandidateStatus.REQUIRES_RELATED_PROVISIONS
    assert found[nutrition].candidate_status == CandidateStatus.REQUIRES_RELATED_PROVISIONS
    assert found[food].related_provisions == []
    assert found[ingredients].related_provisions == []
    assert found[nutrition].related_provisions == []
    assert all(item.enforceable is False and item.finding_permitted is False for item in found.values())
    assert all(item.legal_verification == "not_verified" for item in found.values())
    assert (default_output_dir() / "registry_summary.json").read_bytes() == summary
