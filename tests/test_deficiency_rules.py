"""Module 3.5 does not turn unresolved provisions into legal violations."""

from shared.schemas import ComplianceStatus, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.checks import CheckResult
from modules.compliance_engine.compliance_checks import evaluate_compliance_checks
from modules.compliance_engine.deficiency_evaluator import (
    _ConditionDecision,
    _can_create_finding,
    _finding,
    evaluate_deficiency_rules,
)
from modules.compliance_engine.deficiency_rules import DEFICIENCY_RULES, DeficiencyRule
from modules.compliance_engine.evidence import EvidenceLinkStatus, RuleEvidence


def _element(element_id, element_type, text):
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name="primary",
    )


def _label(**overrides):
    values = {
        "label_id": "LABEL-35",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _evaluation(result, rule_id):
    return next(item for item in result.evaluations if item.rule_id == rule_id)


def test_disabled_rule_does_not_create_a_violation():
    result = evaluate_deficiency_rules(_label(product_name="Daily Nutrient Capsules"))
    assert DEFICIENCY_RULES
    assert all(rule.enabled is False for rule in DEFICIENCY_RULES)
    assert all(rule.finding_permitted is False for rule in DEFICIENCY_RULES)
    assert result.violation_findings == []
    assert all(item.finding is None for item in result.evaluations)
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.evaluations)


def test_missing_extraction_data_does_not_create_a_violation():
    result = evaluate_deficiency_rules(_label())
    assert result.violation_findings == []
    assert {item.rule_id for item in result.evaluations} == {rule.rule_id for rule in DEFICIENCY_RULES}
    assert all(item.check_result == CheckResult.NOT_VERIFIABLE for item in result.evaluations)
    assert all(item.compliance_status == ComplianceStatus.NOT_VERIFIABLE for item in result.evaluations)


def test_unresolved_exemption_does_not_create_a_violation():
    result = evaluate_deficiency_rules(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E"),
    ]))
    item = _evaluation(result, "deficiency-ingredient-list")
    assert item.check_result == CheckResult.REVIEW_REQUIRED
    assert item.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert "single ingredient" in item.reason
    assert "legal_exemption_applied remains false" in item.reason
    assert item.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_missing_registry_reference_is_not_a_violation(tmp_path):
    result = evaluate_deficiency_rules(
        _label(product_name="Daily Nutrient Capsules"),
        registry_path=tmp_path / "missing-registry",
    )
    assert result.violation_findings == []
    assert all(item.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE for item in result.evaluations)
    assert all(item.registry_id is None for item in result.evaluations)
    assert all(item.compliance_status != ComplianceStatus.NON_COMPLIANT for item in result.evaluations)


def test_not_verified_evidence_does_not_create_a_legal_violation():
    result = evaluate_deficiency_rules(_label(product_name="Daily Nutrient Capsules"))
    food_name = _evaluation(result, "deficiency-food-name")
    assert food_name.legal_verification == "not_verified"
    assert food_name.evidence_status == EvidenceLinkStatus.LINKED
    assert food_name.compliance_status == ComplianceStatus.REVIEW_REQUIRED
    assert food_name.compliance_status != ComplianceStatus.NON_COMPLIANT
    assert result.violation_findings == []


def test_exact_evidence_reference_is_preserved():
    result = evaluate_deficiency_rules(_label(product_name="Daily Nutrient Capsules"))
    expected = {
        "deficiency-food-name": ("provision:fssai-labelling-display-original:0369", "fssai-labelling-display-original:0369", "1"),
        "deficiency-ingredient-list": ("provision:fssai-labelling-display-original:0373", "fssai-labelling-display-original:0373", "2"),
        "deficiency-nutrition-information": ("provision:fssai-labelling-display-original:0434", "fssai-labelling-display-original:0434", "b"),
    }
    assert set(expected) == {item.rule_id for item in result.evaluations}
    for item in result.evaluations:
        registry_id, original_id, number = expected[item.rule_id]
        assert item.registry_id == registry_id
        assert item.original_provision_id == original_id
        assert item.provision_number == number
        assert item.source_document_id == "fssai-labelling-display-original"
        assert item.source_document_name
        assert item.provision_text
        assert item.legal_verification == "not_verified"


def test_current_catalog_creates_no_finding_and_enabling_a_flag_is_not_enough():
    assert enabled_rules() == ()
    label = _label(product_name="Daily Nutrient Capsules")
    catalog = evaluate_deficiency_rules(label)
    assert catalog.violation_findings == []

    food_name = next(rule for rule in DEFICIENCY_RULES if rule.rule_id == "deficiency-food-name")
    enabled = DeficiencyRule.model_validate({**food_name.model_dump(), "enabled": True, "finding_permitted": True, "disabled_reason": None})
    forced = evaluate_deficiency_rules(label, rules=(enabled,))
    assert forced.violation_findings == []
    assert forced.evaluations[0].legal_verification == "not_verified"
    assert forced.evaluations[0].compliance_status != ComplianceStatus.NON_COMPLIANT
    assert "true nature" in forced.evaluations[0].reason


def test_verified_and_fully_resolved_condition_has_one_traceable_finding():
    rule = DeficiencyRule.model_validate({
        **DEFICIENCY_RULES[0].model_dump(),
        "enabled": True,
        "finding_permitted": True,
        "disabled_reason": None,
    })
    evidence = RuleEvidence(
        rule_id=rule.rule_id,
        evidence_status=EvidenceLinkStatus.LINKED,
        registry_id=rule.registry_id,
        original_provision_id=rule.original_provision_id,
        source_document_id=rule.source_document_id,
        provision_number="1",
        provision_text="(1) The Name of Food: Every package of food shall carry name of the food.",
        pdf_page_start=30,
        legal_verification="verified",
        reason="Test evidence only. The registry was not changed.",
    )
    unresolved = _ConditionDecision(outcome="deficient", facts_available=True, exemptions_resolved=True, reason="Condition met.")
    blocked = evidence.model_copy(update={"legal_verification": "not_verified"})
    assert _can_create_finding(rule, blocked, unresolved) is False
    assert _finding(rule, label_id="LABEL-35", evidence=blocked, decision=unresolved) is None

    first = _finding(rule, label_id="LABEL-35", evidence=evidence, decision=unresolved)
    second = _finding(rule, label_id="LABEL-35", evidence=evidence, decision=unresolved)
    assert first is not None and second is not None
    assert first.finding_id == second.finding_id == "deficiency:LABEL-35:deficiency-food-name"
    assert first.rule_id == rule.rule_id
    assert first.compliance_status == ComplianceStatus.NON_COMPLIANT
    assert first.evidence[0].provision_id == rule.original_provision_id
    assert first.evidence[0].verification_status == "verified"


def test_repeated_evaluation_is_deterministic():
    label = _label(elements=[_element("ing-1", "ingredients", "Sea buckthorn oil")])
    first = evaluate_deficiency_rules(label)
    second = evaluate_deficiency_rules(label)
    assert first.model_dump() == second.model_dump()
    assert len(first.violation_findings) == len({item.finding_id for item in first.violation_findings})
    assert len(first.evaluations) == len({item.rule_id for item in first.evaluations})


def test_module_34_behavior_remains_unchanged():
    label = _label(product_name="Daily Nutrient Capsules")
    before = evaluate_compliance_checks(label).model_dump()
    evaluate_deficiency_rules(label)
    after = evaluate_compliance_checks(label).model_dump()
    assert before == after
    assert before["violation_findings"] == []


def enabled_rules():
    return tuple(rule for rule in DEFICIENCY_RULES if rule.enabled)
