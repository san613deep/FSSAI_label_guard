"""Rule readiness reports blockers and does not create a legal verdict."""

import copy

from shared.schemas import ApplicabilityStatus, BoundingBox, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.evidence import EvidenceLinkStatus
from modules.compliance_engine.fact_resolution import ResolutionStatus
from modules.compliance_engine.rule_readiness import ReadinessStatus, evaluate_rule_readiness


def _element(element_id, element_type, text, panel="primary", page=None, bbox=None):
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name=panel,
        source_page=page,
        bounding_box=None if bbox is None else BoundingBox(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3]),
    )


def _label(**overrides):
    values = {
        "label_id": "LABEL-37",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _nutrition():
    return {"nutrition_tables": [{
        "column_count": 4,
        "header_row_count": 1,
        "status": "ok",
        "page_number": 2,
        "bbox": [1, 2, 30, 40],
        "rows": [
            ["Nutrients", "Per 100 g", "Per Serving", "*% RDA Per Serving"],
            ["Energy", "20 kcal", "2 kcal", "0.10%"],
        ],
    }]}


def _ready_label():
    return _label(
        product_name="Daily Nutrient Capsules",
        elements=[
            _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E", page=1, bbox=[5, 6, 70, 20]),
        ],
    )


def _rule(result, rule_id):
    return next(item for item in result.rules if item.rule_id == rule_id)


def _fact(rule, fact_id):
    return next(item for item in rule.required_facts if item.fact_id == fact_id)


def _codes(rule):
    return {blocker.code for blocker in rule.blockers}


def test_resolved_available_facts_remain_blocked_by_known_gaps():
    result = evaluate_rule_readiness(_ready_label(), _nutrition(), product_category="Health Supplement")
    assert result.applicability_status == ApplicabilityStatus.IN_SCOPE
    assert result.violation_findings == []
    food_name = _rule(result, "deficiency-food-name")
    ingredients = _rule(result, "deficiency-ingredient-list")
    nutrition = _rule(result, "deficiency-nutrition-information")
    assert food_name.readiness_status == ReadinessStatus.BLOCKED
    assert _fact(food_name, "product_name").status == ResolutionStatus.RESOLVED
    assert _fact(food_name, "true_nature").status == ResolutionStatus.UNAVAILABLE
    assert _fact(food_name, "front_of_pack").status == ResolutionStatus.UNAVAILABLE
    assert food_name.evidence_status == EvidenceLinkStatus.LINKED
    assert food_name.registry_id == "provision:fssai-labelling-display-original:0369"
    assert food_name.original_provision_id == "fssai-labelling-display-original:0369"
    assert "true_nature_unresolved" in _codes(food_name)
    assert "front_of_pack_unavailable" in _codes(food_name)
    assert _fact(ingredients, "ingredient_declaration").status == ResolutionStatus.RESOLVED
    assert _fact(ingredients, "single_ingredient_exemption").status == ResolutionStatus.UNAVAILABLE
    assert _fact(nutrition, "structured_nutrition_rows").status == ResolutionStatus.RESOLVED
    assert _fact(nutrition, "specified_nutrient_declaration").status == ResolutionStatus.UNAVAILABLE
    assert all(item.readiness_status == ReadinessStatus.BLOCKED for item in result.rules)


def test_missing_product_name_is_unavailable():
    result = evaluate_rule_readiness(_label(), product_category="nutraceutical")
    food_name = _rule(result, "deficiency-food-name")
    assert _fact(food_name, "product_name").status == ResolutionStatus.UNAVAILABLE
    assert "product_name_unavailable" in _codes(food_name)
    assert food_name.readiness_status == ReadinessStatus.BLOCKED
    assert result.violation_findings == []


def test_ambiguous_product_name_is_not_resolved():
    result = evaluate_rule_readiness(_label(elements=[
        _element("a", "text", "Prime Sea Buckthorn"),
        _element("b", "text", "Daily Capsules"),
    ]), product_category="health supplement")
    food_name = _rule(result, "deficiency-food-name")
    assert _fact(food_name, "product_name").status == ResolutionStatus.AMBIGUOUS
    assert "product_name_ambiguous" in _codes(food_name)
    assert food_name.readiness_status == ReadinessStatus.BLOCKED


def test_missing_ingredient_declaration_is_unavailable():
    result = evaluate_rule_readiness(
        _label(product_name="Daily Nutrient Capsules"),
        product_category="health supplement",
    )
    ingredients = _rule(result, "deficiency-ingredient-list")
    assert _fact(ingredients, "ingredient_declaration").status == ResolutionStatus.UNAVAILABLE
    assert "ingredient_declaration_unavailable" in _codes(ingredients)
    assert ingredients.readiness_status == ReadinessStatus.BLOCKED


def test_ambiguous_ingredient_declaration_is_not_counted_as_resolved():
    result = evaluate_rule_readiness(_label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("ing-1", "ingredients", "honey and lemon")],
    ), product_category="health supplement")
    ingredients = _rule(result, "deficiency-ingredient-list")
    assert _fact(ingredients, "ingredient_declaration").status == ResolutionStatus.AMBIGUOUS
    assert "ingredient_declaration_ambiguous" in _codes(ingredients)
    assert ingredients.readiness_status == ReadinessStatus.BLOCKED


def test_flattened_nutrition_is_unavailable():
    result = evaluate_rule_readiness(_label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("nut-1", "nutrition_table", "Energy | 20 kcal | 10 kcal")],
    ), product_category="health supplement")
    nutrition = _rule(result, "deficiency-nutrition-information")
    assert _fact(nutrition, "structured_nutrition_rows").status == ResolutionStatus.UNAVAILABLE
    assert "nutrition_structure_unavailable" in _codes(nutrition)
    assert nutrition.readiness_status == ReadinessStatus.BLOCKED


def test_unknown_category_blocks_every_rule():
    result = evaluate_rule_readiness(_ready_label(), _nutrition())
    assert result.applicability_status == ApplicabilityStatus.UNKNOWN
    assert result.product_category is None
    assert result.violation_findings == []
    assert all(item.readiness_status == ReadinessStatus.BLOCKED for item in result.rules)
    assert all("category_unknown" in _codes(item) for item in result.rules)


def test_out_of_scope_category_is_not_applicable():
    result = evaluate_rule_readiness(_ready_label(), _nutrition(), product_category="biscuit")
    assert result.applicability_status == ApplicabilityStatus.OUT_OF_SCOPE
    assert all(item.readiness_status == ReadinessStatus.NOT_APPLICABLE for item in result.rules)
    assert all(item.applicability_status == ApplicabilityStatus.OUT_OF_SCOPE for item in result.rules)
    assert all("category_out_of_scope" in _codes(item) for item in result.rules)
    assert result.violation_findings == []


def test_missing_registry_does_not_invent_a_provision(tmp_path):
    result = evaluate_rule_readiness(
        _ready_label(),
        _nutrition(),
        product_category="health supplement",
        registry_path=tmp_path / "missing-registry",
    )
    assert result.violation_findings == []
    assert all(item.evidence_status == EvidenceLinkStatus.REGISTRY_UNAVAILABLE for item in result.rules)
    assert all(item.registry_id is None for item in result.rules)
    assert all(item.original_provision_id is None for item in result.rules)
    assert all("registry_unavailable" in _codes(item) for item in result.rules)
    assert all(item.readiness_status == ReadinessStatus.BLOCKED for item in result.rules)


def test_not_verified_evidence_is_preserved_without_a_verdict():
    result = evaluate_rule_readiness(_ready_label(), _nutrition(), product_category="health supplement")
    food_name = _rule(result, "deficiency-food-name")
    verification = next(blocker for blocker in food_name.blockers if blocker.code == "legal_verification_not_verified")
    assert food_name.legal_verification == "not_verified"
    assert food_name.evidence_status == EvidenceLinkStatus.LINKED
    assert verification.blocks_evaluation is False
    assert verification.blocks_finding is True
    assert "not_verified" in verification.reason
    assert result.violation_findings == []
    assert all(item.readiness_status != ReadinessStatus.READY_FOR_FUTURE_EVALUATION for item in result.rules)


def test_single_ingredient_exemption_stays_unresolved():
    result = evaluate_rule_readiness(_label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("ing-1", "ingredients", "Sea buckthorn oil")],
    ), product_category="health supplement")
    ingredients = _rule(result, "deficiency-ingredient-list")
    assert _fact(ingredients, "ingredient_declaration").status == ResolutionStatus.RESOLVED
    assert _fact(ingredients, "single_ingredient_exemption").status == ResolutionStatus.UNAVAILABLE
    assert "single_ingredient_exemption_unresolved" in _codes(ingredients)
    exemption = next(blocker for blocker in ingredients.blockers if blocker.code == "single_ingredient_exemption_unresolved")
    assert exemption.blocks_evaluation is True
    assert ingredients.readiness_status == ReadinessStatus.BLOCKED
    assert result.violation_findings == []


def test_repeated_evaluation_is_deterministic_and_does_not_mutate_inputs():
    extraction = _nutrition()
    label = _ready_label()
    before_label = label.model_dump()
    before_extraction = copy.deepcopy(extraction)
    first = evaluate_rule_readiness(label, extraction, product_category="health supplement")
    second = evaluate_rule_readiness(label, extraction, product_category="health supplement")
    assert label.model_dump() == before_label
    assert extraction == before_extraction
    assert first.model_dump() == second.model_dump()
    assert len(first.rules) == len({item.rule_id for item in first.rules})
    assert first.violation_findings == []
