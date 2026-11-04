"""Read-only rule evidence lookup against the Module 2.5 registry."""

import json
from pathlib import Path

from shared.schemas import ComplianceStatus, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.analyzer import analyze
from modules.compliance_engine.evidence import EvidenceLinkStatus, load_registry, resolve_evidence
from modules.compliance_engine.evaluator import evaluate_rules
from modules.compliance_engine.rules import RULES, EvidenceRetrievalCriteria, Rule
from modules.knowledge_base.provision_registry import default_output_dir


def _element(element_id: str, element_type: str, text: str) -> ExtractedLabelElement:
    return ExtractedLabelElement(element_id=element_id, extracted_text=text, element_type=element_type)


def _label(**overrides) -> ExtractedLabel:
    values = {
        "label_id": "LABEL-HS-1",
        "file_name": "health-supplement.pdf",
        "product_name": "Daily Nutrient Capsules",
        "product_category": None,
        "elements": [
            _element("ingredients-1", "ingredients", "Vitamin C, zinc"),
            _element("nutrition-1", "nutrition_table", "Energy | 20 kcal"),
        ],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _rule_with_reference(**criteria) -> Rule:
    base = RULES[0]
    return base.model_copy(update={"evidence_reference": EvidenceRetrievalCriteria(**criteria)})


def test_registry_evidence_loads_from_the_project_directory():
    registry_path = default_output_dir()
    assert registry_path.parts[-2:] == ("data", "verified_provisions")
    index, error = load_registry(registry_path)
    assert error is None
    assert index is not None
    assert index.find_by_document_id("fssai-health-supplements-original")


def test_selected_rule_without_a_provision_link_is_review_required():
    summary_path = default_output_dir() / "registry_summary.json"
    before = summary_path.read_bytes()
    result = evaluate_rules(
        _label(),
        analyze(_label(), product_category="Health Supplement"),
    )
    assert summary_path.read_bytes() == before
    assert result.violation_findings == []
    selected = [item for item in result.evaluations if item.rule_id == "hs-product-name-present"]
    assert len(selected) == 1
    evaluation = selected[0]
    assert evaluation.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert evaluation.evidence.evidence_status == EvidenceLinkStatus.PROVISION_NOT_LINKED
    assert evaluation.evidence.registry_id is None
    assert evaluation.evidence.original_provision_id is None
    assert evaluation.evidence.provision_number is None
    assert evaluation.evidence.provision_text is None
    assert evaluation.evidence.source_document_id == "fssai-health-supplements-original"
    assert evaluation.compliance_status != ComplianceStatus.NON_COMPLIANT


def test_existing_registry_reference_keeps_source_metadata():
    index, error = load_registry()
    assert error is None and index is not None
    record = index.find_by_document_id("fssai-health-supplements-original")[0]
    criteria = EvidenceRetrievalCriteria(
        document_id=record["source_document_id"],
        registry_id=record["registry_id"],
        original_provision_id=record["original_provision_id"],
    )
    evidence = resolve_evidence(RULES[0].rule_id, criteria, index)
    assert evidence.evidence_status == EvidenceLinkStatus.LINKED
    assert evidence.registry_id == record["registry_id"]
    assert evidence.original_provision_id == record["original_provision_id"]
    assert evidence.source_document_id == record["source_document_id"]
    assert evidence.source_document_name == record["source_document_name"]
    assert evidence.provision_number == (None if record["provision_number"] is None else str(record["provision_number"]))
    assert evidence.provision_type == record["provision_type"]
    assert evidence.provision_text == record["text"]
    assert evidence.pdf_page_start == record["pdf_page_start"]
    assert evidence.pdf_page_end == record["pdf_page_end"]
    assert evidence.source_url == record["source_url"]
    assert evidence.local_source_path == record["local_source_path"]
    assert evidence.checksum_sha256 == record["checksum_sha256"]
    assert evidence.evidence_type == record["evidence_type"]
    assert evidence.legal_verification == record["legal_verification"]
    assert evidence.legal_verification == "not_verified"


def test_missing_registry_reference_is_safe():
    index, error = load_registry()
    assert error is None and index is not None
    criteria = EvidenceRetrievalCriteria(
        document_id="fssai-health-supplements-original",
        registry_id="provision:not-in-the-registry",
    )
    evidence = resolve_evidence("hs-product-name-present", criteria, index)
    assert evidence.evidence_status == EvidenceLinkStatus.REFERENCE_NOT_FOUND
    assert evidence.provision_text is None
    assert evidence.legal_verification is None
    rule = _rule_with_reference(
        document_id="fssai-health-supplements-original",
        registry_id="provision:not-in-the-registry",
    )
    result = evaluate_rules(
        _label(),
        analyze(_label(), product_category="Health Supplement"),
        rules=(rule, RULES[1], RULES[2]),
    )
    evaluation = next(item for item in result.evaluations if item.rule_id == rule.rule_id)
    assert evaluation.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert evaluation.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_missing_registry_path_is_not_verifiable(tmp_path: Path):
    result = evaluate_rules(
        _label(),
        analyze(_label(), product_category="Health Supplement"),
        registry_path=tmp_path / "missing-registry",
    )
    assert result.violation_findings == []
    assert result.evaluations
    assert all(item.compliance_status == ComplianceStatus.NOT_VERIFIABLE for item in result.evaluations)
    assert all(item.evidence.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE for item in result.evaluations)
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.evaluations)


def test_unreadable_registry_is_not_verifiable(tmp_path: Path):
    (tmp_path / "provision_registry.json").write_text("{", encoding="utf-8")
    (tmp_path / "evidence_registry.json").write_text("{}", encoding="utf-8")
    result = evaluate_rules(
        _label(),
        analyze(_label(), product_category="Health Supplement"),
        registry_path=tmp_path,
    )
    assert all(item.compliance_status == ComplianceStatus.NOT_VERIFIABLE for item in result.evaluations)
    assert all(item.evidence.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE for item in result.evaluations)
    assert result.violation_findings == []


def test_missing_label_data_stays_not_verifiable():
    label = _label(product_name=None, elements=[])
    result = evaluate_rules(label, analyze(label, product_category="Health Supplement"))
    by_id = {item.rule_id: item for item in result.evaluations}
    assert by_id["hs-product-name-present"].compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert by_id["hs-product-name-present"].missing_fields == ["product_name"]
    assert by_id["hs-ingredients-present"].missing_fields == ["ingredients"]
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.evaluations)
    assert result.violation_findings == []


def test_not_verified_evidence_is_not_a_violation():
    index, error = load_registry()
    assert error is None and index is not None
    record = next(
        item for item in index.find_by_document_id("fssai-health-supplements-original")
        if item.get("legal_verification") == "not_verified" and item.get("text")
    )
    rule = _rule_with_reference(
        document_id=record["source_document_id"],
        original_provision_id=record["original_provision_id"],
    )
    result = evaluate_rules(
        _label(),
        analyze(_label(), product_category="Health Supplement"),
        rules=(rule, RULES[1], RULES[2]),
    )
    evaluation = next(item for item in result.evaluations if item.rule_id == rule.rule_id)
    assert evaluation.evidence.legal_verification == "not_verified"
    assert evaluation.evidence.evidence_status == EvidenceLinkStatus.LINKED
    assert evaluation.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert evaluation.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []
    assert json.loads((default_output_dir() / "registry_summary.json").read_text(encoding="utf-8"))["legal_verification"] == "not_verified"
