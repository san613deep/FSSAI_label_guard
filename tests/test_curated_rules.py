"""Curated structural checks linked only to explicit registry provisions."""

from shared.schemas import ComplianceStatus, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.checks import (
    CheckResult,
    element_present,
    evaluate_curated_rules,
    field_present,
    text_present,
)
from modules.compliance_engine.curated_rules import CURATED_RULES, enabled_curated_rules
from modules.compliance_engine.evidence import EvidenceLinkStatus, load_registry
from modules.knowledge_base.provision_registry import default_output_dir


def _label(**overrides) -> ExtractedLabel:
    values = {
        "label_id": "LABEL-HS-1",
        "file_name": "health-supplement.pdf",
        "product_name": "Daily Nutrient Capsules",
        "product_category": None,
        "elements": [
            ExtractedLabelElement(element_id="ingredients-1", extracted_text="Vitamin C, zinc", element_type="ingredients"),
            ExtractedLabelElement(element_id="nutrition-1", extracted_text="Energy | 20 kcal", element_type="nutrition_table"),
        ],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def test_curated_rules_are_deterministic_and_unique():
    assert [rule.rule_id for rule in CURATED_RULES] == [rule.rule_id for rule in CURATED_RULES]
    assert len({rule.rule_id for rule in CURATED_RULES}) == len(CURATED_RULES)
    first = evaluate_curated_rules(_label(), product_category="Health Supplement")
    second = evaluate_curated_rules(_label(), product_category="Health Supplement")
    assert first.model_dump() == second.model_dump()


def test_every_enabled_rule_has_an_explicit_provision_reference():
    enabled = enabled_curated_rules()
    assert enabled
    assert all(rule.enabled for rule in enabled)
    assert all(rule.registry_id and rule.original_provision_id for rule in enabled)
    assert all(rule.legal_verification_requirement == "verified" for rule in enabled)


def test_enabled_rule_retrieves_the_linked_registry_record():
    rule = enabled_curated_rules()[0]
    index, error = load_registry()
    assert error is None and index is not None
    record = index.get(rule.registry_id)
    assert record is not None
    assert record["original_provision_id"] == rule.original_provision_id
    result = evaluate_curated_rules(_label(), product_category="Health Supplement")
    evaluation = result.evaluations[0]
    assert evaluation.rule_id == rule.rule_id
    assert evaluation.evidence_status == EvidenceLinkStatus.LINKED
    assert evaluation.registry_id == record["registry_id"]
    assert evaluation.original_provision_id == record["original_provision_id"]
    assert evaluation.source_document_id == record["source_document_id"]
    assert evaluation.provision_number == (None if record["provision_number"] is None else str(record["provision_number"]))
    assert evaluation.provision_text == record["text"]
    assert evaluation.pdf_page_start == record["pdf_page_start"]
    assert evaluation.pdf_page_end == record["pdf_page_end"]
    assert evaluation.source_url == record["source_url"]
    assert evaluation.legal_verification == record["legal_verification"]


def test_missing_registry_reference_is_not_verifiable():
    rule = enabled_curated_rules()[0].model_copy(update={
        "registry_id": "provision:not-in-the-registry",
        "original_provision_id": "fssai-labelling-display-original:missing",
    })
    result = evaluate_curated_rules(_label(), product_category="Health Supplement", rules=(rule,))
    evaluation = result.evaluations[0]
    assert evaluation.evidence_status == EvidenceLinkStatus.REFERENCE_NOT_FOUND
    assert evaluation.check_result == CheckResult.NOT_VERIFIABLE
    assert evaluation.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert evaluation.provision_text is None
    assert result.violation_findings == []


def test_missing_label_field_is_not_a_violation():
    result = evaluate_curated_rules(_label(product_name=None), product_category="Health Supplement")
    evaluation = result.evaluations[0]
    assert evaluation.check_result == CheckResult.NOT_VERIFIABLE
    assert evaluation.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert evaluation.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_not_verified_evidence_stays_review_required():
    summary = (default_output_dir() / "registry_summary.json").read_bytes()
    result = evaluate_curated_rules(_label(), product_category="Health Supplement")
    assert (default_output_dir() / "registry_summary.json").read_bytes() == summary
    evaluation = result.evaluations[0]
    assert evaluation.legal_verification == "not_verified"
    assert evaluation.check_result == CheckResult.REVIEW_REQUIRED
    assert evaluation.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert evaluation.compliance_status != ComplianceStatus.COMPLIANT
    assert result.violation_findings == []


def test_out_of_scope_rule_is_not_applicable():
    result = evaluate_curated_rules(_label(), product_category="Packaged drinking water")
    evaluation = result.evaluations[0]
    assert result.applicability_status.value == "out_of_scope"
    assert evaluation.check_result == CheckResult.NOT_APPLICABLE
    assert evaluation.compliance_status == ComplianceStatus.NOT_APPLICABLE
    assert result.violation_findings == []


def test_structural_checks_read_only_extracted_fields():
    label = _label(product_name="Daily Nutrient Capsules")
    assert field_present(label, "product_name") is True
    assert field_present(_label(product_name="  "), "product_name") is False
    assert element_present(label, "ingredients") is True
    assert element_present(_label(elements=[]), "ingredients") is False
    assert text_present(label, "vitamin c") is True
    assert text_present(label, "") is False
    disabled = [rule for rule in CURATED_RULES if not rule.enabled]
    assert len(disabled) == 2
    assert all(rule.disabled_reason for rule in disabled)
    assert all(rule.registry_id and rule.original_provision_id for rule in disabled)
