"""The Module 3 assessment reports existing layer results without a new verdict."""

import copy

from shared.schemas import ApplicabilityStatus, BoundingBox, ComplianceStatus, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.assessment import ASSESSMENT_VERSION, run_compliance_assessment
from modules.compliance_engine.checks import CheckResult
from modules.compliance_engine.evidence import EvidenceLinkStatus
from modules.compliance_engine.rule_readiness import ReadinessStatus


def _element(element_id, element_type, text):
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name="primary",
        source_page=1,
        bounding_box=BoundingBox(x0=1, y0=2, x1=30, y1=10),
    )


def _label(**overrides):
    values = {
        "label_id": "LABEL-38",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _nutrition():
    return {"nutrition_tables": [{
        "column_count": 2,
        "header_row_count": 1,
        "status": "ok",
        "page_number": 2,
        "bbox": [1, 2, 30, 40],
        "rows": [["Nutrient", "Per 100 g"], ["Energy", "20 kcal"]],
    }]}


def _populated():
    return _label(
        product_name="Daily Nutrient Capsules",
        elements=[
            _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E"),
            _element("nut-1", "nutrition_table", "Nutrient | Per 100 g\nEnergy | 20 kcal"),
        ],
    )


def test_in_scope_label_collects_each_layer():
    assessment = run_compliance_assessment(_populated(), _nutrition(), product_category="Health Supplement")
    assert assessment.assessment_version == ASSESSMENT_VERSION
    assert assessment.label_id == "LABEL-38"
    assert assessment.file_name == "sample.pdf"
    assert assessment.summary.applicability_status == ApplicabilityStatus.IN_SCOPE
    assert assessment.summary.selected_rules == [
        "hs-product-name-present",
        "hs-ingredients-present",
        "hs-nutrition-table-present",
    ]
    assert assessment.summary.not_verifiable_rules == []
    assert "labelling-food-name-present" in assessment.summary.review_required_checks
    assert assessment.interpretation.product_name.text == "Daily Nutrient Capsules"
    assert assessment.facts.product_name.present is True
    assert assessment.fact_resolution.product_name.present is True
    assert assessment.facts.nutrition.structured_table_available is True
    assert assessment.violation_findings == []
    assert assessment.summary.violation_finding_count == 0


def test_unknown_category_is_not_verifiable():
    assessment = run_compliance_assessment(_populated(), _nutrition())
    assert assessment.summary.applicability_status == ApplicabilityStatus.UNKNOWN
    assert assessment.summary.selected_rules == []
    assert set(assessment.summary.not_verifiable_rules) == {
        "hs-product-name-present",
        "hs-ingredients-present",
        "hs-nutrition-table-present",
    }
    assert all(status == ReadinessStatus.BLOCKED for status in assessment.summary.readiness_by_rule.values())
    assert assessment.violation_findings == []


def test_out_of_scope_category_is_not_applicable():
    assessment = run_compliance_assessment(_populated(), _nutrition(), product_category="biscuit")
    assert assessment.summary.applicability_status == ApplicabilityStatus.OUT_OF_SCOPE
    assert assessment.summary.selected_rules == []
    assert assessment.summary.review_required_checks == []
    assert all(check.check_result == CheckResult.NOT_APPLICABLE for check in assessment.compliance_checks.checks)
    assert all(status == ReadinessStatus.NOT_APPLICABLE for status in assessment.summary.readiness_by_rule.values())
    assert assessment.summary.blocked_rules == []
    assert assessment.violation_findings == []


def test_missing_extraction_data_leaves_nutrition_unstructured():
    assessment = run_compliance_assessment(
        _label(product_name="Daily Nutrient Capsules"),
        product_category="health supplement",
    )
    assert assessment.facts.nutrition.structured_table_available is False
    assert assessment.fact_resolution.nutrition.structured_table_available is False
    assert "labelling-nutrition-information-present" in assessment.summary.not_verifiable_checks
    assert assessment.summary.violation_finding_count == 0


def test_missing_registry_is_reported_without_a_provision(tmp_path):
    assessment = run_compliance_assessment(
        _populated(),
        _nutrition(),
        product_category="health supplement",
        registry_path=tmp_path / "missing-registry",
    )
    assert all(
        item.evidence.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE
        for item in assessment.rule_evidence.evaluations
    )
    assert all(
        item.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE
        for item in assessment.compliance_checks.checks
    )
    assert all(item.legal_verification is None for item in assessment.rule_readiness.rules)
    assert assessment.violation_findings == []
    assert assessment.summary.violation_finding_count == 0


def test_repeated_assessment_is_deterministic_and_does_not_mutate_inputs():
    extraction = _nutrition()
    label = _populated()
    before_label = label.model_dump()
    before_extraction = copy.deepcopy(extraction)
    first = run_compliance_assessment(label, extraction, product_category="health supplement")
    second = run_compliance_assessment(label, extraction, product_category="health supplement")
    assert label.model_dump() == before_label
    assert extraction == before_extraction
    assert first.model_dump() == second.model_dump()


def test_not_verified_status_is_preserved():
    assessment = run_compliance_assessment(_populated(), _nutrition(), product_category="health supplement")
    food_name = next(check for check in assessment.compliance_checks.checks if check.rule_id == "labelling-food-name-present")
    readiness = next(rule for rule in assessment.rule_readiness.rules if rule.rule_id == "deficiency-food-name")
    assert food_name.legal_verification == "not_verified"
    assert food_name.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert readiness.legal_verification == "not_verified"
    assert food_name.compliance_status not in {ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT}
    assert assessment.violation_findings == []


def test_orchestrator_does_not_invent_violation_findings():
    assessment = run_compliance_assessment(_populated(), _nutrition(), product_category="health supplement")
    layer_findings = (
        assessment.applicability.violation_findings
        + assessment.rule_evidence.violation_findings
        + assessment.compliance_checks.violation_findings
        + assessment.deficiency_evaluation.violation_findings
        + assessment.rule_readiness.violation_findings
    )
    assert layer_findings == []
    assert assessment.violation_findings == []
    assert assessment.summary.violation_finding_count == 0


def test_summary_aggregates_readiness_blockers():
    assessment = run_compliance_assessment(_populated(), _nutrition(), product_category="health supplement")
    expected = [
        (rule.rule_id, [blocker.code for blocker in rule.blockers])
        for rule in assessment.rule_readiness.rules
        if rule.readiness_status == ReadinessStatus.BLOCKED
    ]
    actual = [(item.rule_id, item.blockers) for item in assessment.summary.blocked_rules]
    assert actual == expected
    assert [item[0] for item in expected] == [
        "deficiency-food-name",
        "deficiency-ingredient-list",
        "deficiency-nutrition-information",
    ]
    assert "true_nature_unresolved" in assessment.summary.blocked_rules[0].blockers
    assert "legal_verification_not_verified" in assessment.summary.blocked_rules[0].blockers
    assert "single_ingredient_exemption_unresolved" in assessment.summary.blocked_rules[1].blockers
    assert "specified_nutrient_declaration_unresolved" in assessment.summary.blocked_rules[2].blockers
