"""Module 3.4 assessments do not create legal violations."""

from shared.schemas import ComplianceStatus, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.checks import CheckResult
from modules.compliance_engine.compliance_checks import evaluate_compliance_checks
from modules.compliance_engine.evidence import EvidenceLinkStatus
from modules.compliance_engine.label_interpretation import IngredientClassification


def _element(element_id, element_type, text, panel="primary"):
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name=panel,
    )


def _label(**overrides):
    values = {
        "label_id": "LABEL-34",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _check(result, rule_id):
    return next(item for item in result.checks if item.rule_id == rule_id)


def test_confirmed_product_name_is_review_required():
    result = evaluate_compliance_checks(_label(product_name="Daily Nutrient Capsules"))
    item = _check(result, "labelling-food-name-present")
    assert item.check_result == CheckResult.REVIEW_REQUIRED
    assert item.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert item.registry_id == "provision:fssai-labelling-display-original:0369"
    assert item.original_provision_id == "fssai-labelling-display-original:0369"
    assert "true nature" in item.reason
    assert result.violation_findings == []


def test_unavailable_product_name_is_not_verifiable():
    result = evaluate_compliance_checks(_label(elements=[
        _element("a", "text", "Prime Sea Buckthorn"),
        _element("b", "text", "Daily Capsules"),
        _element("c", "text", "PANTONE 186 C", panel="secondary"),
    ]))
    item = _check(result, "labelling-food-name-present")
    assert item.check_result == CheckResult.NOT_VERIFIABLE
    assert item.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert item.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_ingredient_declaration_available_is_review_required():
    result = evaluate_compliance_checks(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil"),
    ]))
    item = _check(result, "labelling-ingredient-list-present")
    assert item.check_result == CheckResult.REVIEW_REQUIRED
    assert item.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert item.registry_id == "provision:fssai-labelling-display-original:0373"
    assert result.violation_findings == []


def test_missing_ingredient_declaration_is_not_verifiable():
    result = evaluate_compliance_checks(_label())
    item = _check(result, "labelling-ingredient-list-present")
    assert item.check_result == CheckResult.NOT_VERIFIABLE
    assert item.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert item.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_multiple_ingredients_are_not_a_legal_exemption():
    result = evaluate_compliance_checks(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E"),
    ]))
    item = _check(result, "labelling-ingredient-list-present")
    assert item.check_result == CheckResult.REVIEW_REQUIRED
    assert item.compliance_status != ComplianceStatus.NOT_APPLICABLE
    assert IngredientClassification.SINGLE.value in item.reason
    assert "exemption" in item.reason
    assert result.violation_findings == []


def test_structured_nutrition_is_review_required():
    result = evaluate_compliance_checks(
        _label(),
        extraction_data={"nutrition_tables": [{
            "title": "Nutrition Information",
            "column_count": 2,
            "status": "ok",
            "rows": [["Nutrient", "Per 100 g"], ["Energy", "20 kcal"]],
        }]},
    )
    item = _check(result, "labelling-nutrition-information-present")
    assert item.check_result == CheckResult.REVIEW_REQUIRED
    assert item.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert "completeness" in item.reason
    assert result.violation_findings == []


def test_flattened_nutrition_is_not_verifiable():
    result = evaluate_compliance_checks(_label(elements=[
        _element("nut-1", "nutrition_table", "Energy | 20 kcal | 10 kcal"),
    ]))
    item = _check(result, "labelling-nutrition-information-present")
    assert item.check_result == CheckResult.NOT_VERIFIABLE
    assert item.compliance_status == ComplianceStatus.NOT_VERIFIABLE
    assert result.violation_findings == []


def test_missing_registry_does_not_create_a_violation(tmp_path):
    result = evaluate_compliance_checks(
        _label(product_name="Daily Nutrient Capsules"),
        registry_path=tmp_path / "missing-registry",
    )
    assert result.violation_findings == []
    assert all(item.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE for item in result.checks)
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.checks)
    assert all(item.registry_id is None for item in result.checks)


def test_not_verified_evidence_does_not_create_a_violation():
    result = evaluate_compliance_checks(_label(product_name="Daily Nutrient Capsules"))
    food_name = _check(result, "labelling-food-name-present")
    assert food_name.legal_verification == "not_verified"
    assert food_name.evidence_status == EvidenceLinkStatus.LINKED
    assert food_name.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert result.violation_findings == []
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.checks)
