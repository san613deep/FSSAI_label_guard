"""Scope, rule selection, and the absence of compliance verdicts."""

from shared.schemas import (
    ApplicabilityStatus,
    CategorySource,
    ComplianceStatus,
    ExtractedLabel,
    ExtractedLabelElement,
)
from modules.compliance_engine.analyzer import analyze
from modules.compliance_engine.rules import RULES


def _element(element_id: str, element_type: str, text: str) -> ExtractedLabelElement:
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
    )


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


def test_explicit_health_supplement_is_in_scope_and_selects_rules():
    result = analyze(_label(), product_category="Health Supplement")

    assert result.applicability_status == ApplicabilityStatus.IN_SCOPE
    assert result.product_category == "health_supplement"
    assert result.category_source == CategorySource.EXPLICIT
    assert [item.rule_id for item in result.selected_rules] == [rule.rule_id for rule in RULES]
    assert result.not_verifiable_rules == []
    assert result.not_applicable_rules == []
    assert all(item.compliance_status == ComplianceStatus.REVIEW_REQUIRED for item in result.selected_rules)
    assert all(item.implemented is False for item in result.selected_rules)
    assert all(item.evidence_legal_verification == "not_verified" for item in result.selected_rules)


def test_explicit_unsupported_category_is_out_of_scope():
    result = analyze(_label(product_category="Health Supplement"), product_category="Packaged drinking water")

    assert result.applicability_status == ApplicabilityStatus.OUT_OF_SCOPE
    assert result.product_category is None
    assert result.product_category_text == "Packaged drinking water"
    assert result.selected_rules == []
    assert result.not_verifiable_rules == []
    assert [item.rule_id for item in result.not_applicable_rules] == [rule.rule_id for rule in RULES]
    assert all(item.compliance_status == ComplianceStatus.NOT_APPLICABLE for item in result.not_applicable_rules)


def test_missing_category_does_not_evaluate_category_rules():
    label = _label(
        product_category=None,
        elements=[_element("text-1", "text", "This pack is a Health Supplement")],
    )
    result = analyze(label)

    assert result.applicability_status == ApplicabilityStatus.UNKNOWN
    assert result.product_category is None
    assert result.category_source is None
    assert result.selected_rules == []
    assert result.not_applicable_rules == []
    assert [item.rule_id for item in result.not_verifiable_rules] == [rule.rule_id for rule in RULES]
    assert all(item.compliance_status == ComplianceStatus.NOT_VERIFIABLE for item in result.not_verifiable_rules)
    assert all("unknown" in item.reason.casefold() for item in result.not_verifiable_rules)
    assert all(item.missing_fields == [] for item in result.not_verifiable_rules)


def test_extracted_category_is_used_only_from_the_category_field():
    result = analyze(_label(product_category="Nutraceutical products"))

    assert result.applicability_status == ApplicabilityStatus.IN_SCOPE
    assert result.product_category == "nutraceutical"
    assert result.category_source == CategorySource.EXTRACTED_LABEL


def test_missing_required_information_is_not_verifiable_rather_than_failed():
    result = analyze(
        _label(product_name="   ", elements=[]),
        product_category="Health supplements",
    )

    by_id = {item.rule_id: item for item in result.not_verifiable_rules}
    assert result.applicability_status == ApplicabilityStatus.IN_SCOPE
    assert result.selected_rules == []
    assert by_id["hs-product-name-present"].missing_fields == ["product_name"]
    assert by_id["hs-ingredients-present"].missing_fields == ["ingredients"]
    assert by_id["hs-nutrition-table-present"].missing_fields == ["nutrition_table"]
    assert all(item.compliance_status == ComplianceStatus.NOT_VERIFIABLE for item in result.not_verifiable_rules)
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.not_verifiable_rules)


def test_rule_selection_is_deterministic():
    label = _label(product_name=None)
    first = analyze(label, product_category="Functional food")
    second = analyze(label, product_category="Functional food")

    assert first.model_dump() == second.model_dump()
    assert [item.rule_id for item in first.selected_rules] == ["hs-ingredients-present", "hs-nutrition-table-present"]
    assert [item.rule_id for item in first.not_verifiable_rules] == ["hs-product-name-present"]


def test_analyzer_produces_no_compliance_violation():
    results = [
        analyze(_label(), product_category="Health Supplement"),
        analyze(_label(), product_category="Biscuit"),
        analyze(_label()),
        analyze(_label(product_name=None, elements=[])),
    ]
    for result in results:
        assert result.violation_findings == []
        assessments = result.selected_rules + result.not_verifiable_rules + result.not_applicable_rules
        statuses = {item.compliance_status for item in assessments}
        assert ComplianceStatus.COMPLIANT not in statuses
        assert ComplianceStatus.NON_COMPLIANT not in statuses
